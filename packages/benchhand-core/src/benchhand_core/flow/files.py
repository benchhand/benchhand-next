# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Confined file access for the flow engine (spec 001, FR-062).

A project file is opened only inside the project folder, and a contribution file only inside its provider's
package folder, and only when it is a regular file. The path is reached from its root one folder at a time
without following a link (spec 003, FR-063), through the record store's folder walk. A path that leaves its
root or passes through a symbolic link gives `flow.file.outside_root`, and one that names anything but a
regular file gives `flow.file.not_regular`, before any byte of it is read. A finding names the path and says
no more: no value of the file and no operating-system text.

Each read takes spec 007's work bound for its path through the record store's `byte_limit`, so a record file
past `record.max_document_bytes` (`record.max_matrix_bytes` for the matrix) gives `record.too_large`. It uses
the store's `bounded_read` on the file opened here without following a link, rather than `read_text`,
which follows one; there is no second byte cap.

STUB(bhn-bd0h): storage/paths.py's SafeRoot replaces the walk, and spec 011's roots (011, FR-065) replace the
root the caller passes.

A root is a folder's path, or a `ProjectAnchor`: the project folder opened once, whose handle every walk of
one write boundary transaction starts from (spec 003, FR-063). A walk from a path opens the folder again by
that path, so the readers outside a transaction see whatever folder the path names at the time.
"""

from __future__ import annotations

import contextlib
import errno
import hashlib
import io
import os
import stat
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from benchhand_contracts import Finding

from benchhand_core.flow.findings import NOT_REGULAR, OUTSIDE_ROOT
from benchhand_core.flow.records import safe_path
from benchhand_core.record.errors import RecordError, RecordTooLargeError, WorkLimit
from benchhand_core.record.finding import error
from benchhand_core.record.store import FolderWalk, bounded_read, byte_limit, walk_to
from benchhand_core.storage import ancestry

PATH_REFUSED = "record.path_refused"  # the record store walk's refusal of a link or a moved folder

_MESSAGES = {
    OUTSIDE_ROOT: "this path leaves its root or passes through a symbolic link",
    NOT_REGULAR: "this path names something other than a regular file",
}
_READ = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
# what a no-follow open of a link gives: ELOOP (Linux, macOS), EMLINK (FreeBSD)
_LINK_ERRNOS = frozenset({errno.ELOOP, errno.EMLINK})


class FlowFileError(Exception):
    """A path the flow engine refuses to open: `code` is `OUTSIDE_ROOT` or `NOT_REGULAR`."""

    def __init__(self, code: str, path: str) -> None:
        super().__init__(_MESSAGES[code])
        self.code = code
        self.path = path

    def finding(self) -> Finding:
        return error(self.code, safe_path(self.path), _MESSAGES[self.code])


class FileOverBoundError(Exception):
    """The file at `path` is over its caller's byte bound `max_bytes`: the read stopped at the bound, before the
    record store's own bound, and nothing of the file is given."""

    def __init__(self, path: str, max_bytes: int) -> None:
        super().__init__("this file is over its caller's byte bound")
        self.path = path
        self.max_bytes = max_bytes


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sync_chain(walk: FolderWalk) -> None:
    """Flush every folder `walk` holds to disk, from the file's own folder up to the root, so each entry the
    write made and each folder it made on the way are durable, bottom-up."""
    for fd in reversed(walk.fds):
        os.fsync(fd)


def regular_status(folder_fd: int, name: str, path: str) -> os.stat_result | None:
    """The status of `name` in `folder_fd`, not following a link; None when absent. A link or anything but a
    regular file is refused."""
    try:
        status = os.stat(name, dir_fd=folder_fd, follow_symlinks=False)
    except FileNotFoundError:
        return None
    if stat.S_ISLNK(status.st_mode):
        raise FlowFileError(OUTSIDE_ROOT, path)
    if not stat.S_ISREG(status.st_mode):
        raise FlowFileError(NOT_REGULAR, path)
    return status


def read_in(
    folder_fd: int,
    name: str,
    path: str,
    max_bytes: int | None = None,
    *,
    guard: ancestry.Held | None = None,
) -> bytes | None:
    """The bytes of the regular file `name` in the folder `folder_fd`, None when it is absent. It is read
    unbuffered under the record store's byte bound for `path`, so a file past it gives RecordTooLargeError.

    With `guard`, the chain from `/` to `folder_fd`, the file opened and that chain pass the guarded walk of an
    existing child (`ancestry.check_child`) before any byte is read: a file or folder another local user could
    change raises `ancestry.Breach`.

    With the caller's bound `max_bytes`, the read is bounded by the larger of the two, checked on the open file's
    size first and then on the read, and nothing is parsed. A file past the caller's bound gives
    FileOverBoundError, whether or not it is also past the record store's, and only a file past the record store's
    bound alone gives RecordTooLargeError."""
    if regular_status(folder_fd, name, path) is None:
        return None
    try:
        fd = os.open(name, _READ, dir_fd=folder_fd)
    except FileNotFoundError:
        return None
    except OSError as failure:
        if failure.errno in _LINK_ERRNOS:
            raise FlowFileError(OUTSIDE_ROOT, path) from None
        raise
    with io.FileIO(fd, "rb", closefd=True) as stream:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise FlowFileError(NOT_REGULAR, path)
        if guard is not None:
            ancestry.check_child(guard, fd, name)
        return _bounded(stream, path, max_bytes)


def _bounded(stream: io.FileIO, path: str, max_bytes: int | None) -> bytes:
    """`read_in`'s read of the open file `stream` under the record store's bound for `path` and the caller's."""
    record = byte_limit(path)
    if max_bytes is None:
        return bounded_read(stream, path, record)
    larger = WorkLimit(record.name, max(max_bytes, record.value), record.counted)
    try:
        data = bounded_read(stream, path, larger)
    except RecordTooLargeError:  # past the larger bound, so past both: the caller's wins
        raise FileOverBoundError(path, max_bytes) from None
    if len(data) > max_bytes:
        raise FileOverBoundError(path, max_bytes)
    if len(data) > record.value:
        raise RecordTooLargeError(path, record)
    return data


@dataclass(frozen=True)
class ProjectAnchor:
    """The project folder at `path`, reached once from `/` as `held` (spec 003, FR-063); a walk from it never
    reopens the path."""

    path: Path
    held: ancestry.Held

    @property
    def fd(self) -> int:
        return self.held.fd


Root = Path | ProjectAnchor


def root_path(root: Root) -> Path:
    return root.path if isinstance(root, ProjectAnchor) else root


@contextlib.contextmanager
def project_anchor(root: Root) -> Iterator[ProjectAnchor]:
    """`root` reached once from `/`, or the anchor it already is."""
    if isinstance(root, ProjectAnchor):
        yield root
        return
    held = ancestry.open_folder(root)
    try:
        yield ProjectAnchor(root, held)
    finally:
        held.close()


@contextlib.contextmanager
def confined_walk(root: Root, path: str, *, create: bool = True) -> Iterator[FolderWalk]:
    """The record store's no-follow walk to the folder of the relative `path` inside `root`, from the anchor's
    handle when `root` is one, with a path that leaves `root` or meets a link, at the walk or while the folders
    are held, refused as `OUTSIDE_ROOT`."""
    try:
        with walk_to(root.held if isinstance(root, ProjectAnchor) else root, path, create=create) as walk:
            yield walk
    except ValueError:  # an absolute path, or an empty, . or .. part
        raise FlowFileError(OUTSIDE_ROOT, path) from None
    except RecordError as failure:  # a link, or a file, at a folder of the path, or a folder moved while held
        if failure.code != PATH_REFUSED:
            raise
        raise FlowFileError(OUTSIDE_ROOT, path) from None


def read_confined(root: Root, path: str, *, max_bytes: int | None = None) -> bytes | None:
    """The bytes of the regular file at the relative `path` inside the folder `root`, None when it or one of
    its folders is absent. `root` is the project folder for a project file, or the provider's package folder
    for a contribution file. `max_bytes` is the caller's byte bound, as `read_in` takes it."""
    try:
        with confined_walk(root, path, create=False) as walk:
            return read_in(walk.folder, walk.name, path, max_bytes)
    except FileNotFoundError:
        return None


def read_guarded(root: Root, path: str) -> bytes | None:
    """The bytes of the regular file at the relative `path` inside `root`, as `read_confined` reads them, for the
    flow's own recovery state, a commit's files and markers: every folder of its chain from `/` and the file itself
    pass the guarded walk of an existing child on the handles opened (`ancestry.check_child`) before any byte is
    read. One another local user could change gives `AncestryUnprotectedError`, never its bytes."""
    try:
        with confined_walk(root, path, create=False) as walk:
            return read_in(walk.folder, walk.name, path, guard=walk.held)
    except FileNotFoundError:
        return None
