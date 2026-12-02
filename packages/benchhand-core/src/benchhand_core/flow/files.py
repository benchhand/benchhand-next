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

STUB(bhn-kumu): storage/paths.py's SafeRoot replaces the walk, and spec 011's roots (011, FR-065) replace the
root the caller passes.
"""

from __future__ import annotations

import contextlib
import errno
import hashlib
import os
import stat
from collections.abc import Iterator
from pathlib import Path

from benchhand_contracts import Finding

from benchhand_core.flow.records import safe_path
from benchhand_core.record.errors import RecordError
from benchhand_core.record.finding import error
from benchhand_core.record.store import FolderWalk, walk_to

OUTSIDE_ROOT = "flow.file.outside_root"
NOT_REGULAR = "flow.file.not_regular"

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


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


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


def _read_all(fd: int) -> bytes:
    chunks: list[bytes] = []
    while chunk := os.read(fd, 1 << 16):
        chunks.append(chunk)
    return b"".join(chunks)


def read_in(folder_fd: int, name: str, path: str) -> bytes | None:
    """The bytes of the regular file `name` in the folder `folder_fd`, None when it is absent."""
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
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise FlowFileError(NOT_REGULAR, path)
        return _read_all(fd)
    finally:
        os.close(fd)


@contextlib.contextmanager
def confined_walk(root: Path, path: str, *, create: bool = True) -> Iterator[FolderWalk]:
    """The record store's no-follow walk to the folder of the relative `path` inside `root`, with a path that
    leaves `root` or meets a link, at the walk or while the folders are held, refused as `OUTSIDE_ROOT`."""
    try:
        with walk_to(root, path, create=create) as walk:
            yield walk
    except ValueError:  # an absolute path, or an empty, . or .. part
        raise FlowFileError(OUTSIDE_ROOT, path) from None
    except RecordError:  # a link, or a file, at a folder of the path, or a folder moved while held
        raise FlowFileError(OUTSIDE_ROOT, path) from None


def read_confined(root: Path, path: str) -> bytes | None:
    """The bytes of the regular file at the relative `path` inside the folder `root`, None when it or one of
    its folders is absent. `root` is the project folder for a project file, or the provider's package folder
    for a contribution file."""
    try:
        with confined_walk(root, path, create=False) as walk:
            return read_in(walk.folder, walk.name, path)
    except FileNotFoundError:
        return None
