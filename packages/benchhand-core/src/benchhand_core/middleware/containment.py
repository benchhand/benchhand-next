# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Containment of reported files (spec 011, FR-065; research R18; ADR-0026).

A tool's reported input is opened only inside an allowed root: the project folder, or a named root
(``user-config``, ``package``, ``provider``) whose folder the edge set in ``CallContext``. ``inside`` resolves the
path under a root, links followed, and refuses one that resolves outside it, as ``..`` does. ``stat`` must show
a regular file before the resolved path is opened, so a FIFO can't block the open, and ``fstat`` shows it again
on the open descriptor. A link that resolves inside a root is followed.

A refusal raises ``InputOutsideRoots`` with the finding ``chain.provenance.input_outside_roots``. Its message is
fixed and quotes no path; the finding names the path as the tool gave it in ``path`` only when that is a safe
project-relative path, and never names the resolved path. A file missing inside a root raises the
``FileNotFoundError`` of the open.

The guide reads its files through ``open_beneath`` and ``open_folder_beneath``, which walk a path below a
folder descriptor the caller holds, every part opened with ``O_NOFOLLOW``."""

from __future__ import annotations

import errno
import fcntl
import os
import stat
from contextlib import suppress
from dataclasses import dataclass
from enum import StrEnum
from io import BufferedReader, FileIO
from pathlib import Path
from typing import TYPE_CHECKING

from benchhand_contracts import violations

from benchhand_core.middleware.findings import INPUT_PATH_SUBJECT, PROVENANCE_INPUT_OUTSIDE_ROOTS
from benchhand_core.record.finding import Finding, Severity
from benchhand_core.storage.inside import PathOutsideRootError, inside

if TYPE_CHECKING:
    from benchhand_core.middleware.step import CallContext


_CLOEXEC = getattr(os, "O_CLOEXEC", 0)
_FILE_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | _CLOEXEC
_FOLDER_FLAGS = _FILE_FLAGS | os.O_DIRECTORY
_LINK_ERRNOS = frozenset({errno.ELOOP, errno.EMLINK, errno.ENOTDIR})
"""What an ``O_NOFOLLOW`` open of a link gives: ``ELOOP`` (Linux, macOS), ``EMLINK`` (FreeBSD), and
``ENOTDIR`` for a folder part that is now a link or a file."""

_OUTSIDE = "lies outside the project and every named root"
_NOT_REGULAR = "is not a regular file"
_UNREADABLE_NAME = "is empty or holds a NUL character"
_NOT_CONTAINED = "is not the contained relative path of its root"
_NOT_BENEATH = "is not a relative path of plain parts beneath its folder"
_LINKED = "is a link or lies under one"
_NO_FOLDER = "is not opened beneath a folder descriptor"
_OUTSIDE_ACTION = "Add the file to the record as a user-supplied source in design/ before a tool reads it."
_PROJECT_PATH = (
    "https://benchhand.github.io/benchhand/contracts/common/finding.schema.json#/$defs/ProjectPath"
)


class NamedRoot(StrEnum):
    """A root other than the project, named in a stamp's input (FR-065; ledger 009-M2)."""

    user_config = "user-config"
    package = "package"
    provider = "provider"


@dataclass(frozen=True)
class ContainedFile:
    """A reported file opened inside a root: its read-only handle in blocking mode, the root, and its path
    relative to that root with ``/`` separators. ``root`` is None for the project."""

    handle: BufferedReader
    root: NamedRoot | None
    path: str


class InputOutsideRoots(Exception):
    """A reported file that may not be opened; ``finding`` is its ``chain.provenance.input_outside_roots``."""

    def __init__(self, finding: Finding) -> None:
        super().__init__(finding.message)
        self.finding = finding


def open_contained(reported: str | os.PathLike[str], context: CallContext) -> ContainedFile:
    """Open ``reported`` read-only inside an allowed root of ``context``, or raise ``InputOutsideRoots``.

    A relative path is taken from the project folder, never the working folder; with no project it is
    refused. An absolute path is tried against each root in the order project, user-config, package, provider,
    and the first that holds it names it."""
    given = os.fspath(reported)
    _refuse_unreadable(given)
    absolute = os.path.isabs(given)
    for name, folder in _roots(context):
        if not absolute and name is not None:
            continue
        try:
            resolved = inside(folder, given)
        except PathOutsideRootError:
            continue
        relative = resolved.relative_to(folder.resolve()).as_posix()
        if not stat.S_ISREG(resolved.stat().st_mode):  # before any open, which a FIFO would block
            raise _refusal(given, _NOT_REGULAR)
        return ContainedFile(handle=_as_regular(_open_for_read(resolved), given), root=name, path=relative)
    raise _refusal(given, _OUTSIDE, action=_OUTSIDE_ACTION)


def _roots(context: CallContext) -> list[tuple[NamedRoot | None, Path]]:
    roots = [
        (None, context.project_root),
        (NamedRoot.user_config, context.user_config_root),
        (NamedRoot.package, context.package_root),
        (NamedRoot.provider, context.provider_root),
    ]
    return [(name, folder) for name, folder in roots if folder is not None]


def _open_for_read(path: Path) -> int:
    return os.open(path, os.O_RDONLY | os.O_NONBLOCK | _CLOEXEC)


def open_beneath(folder_fd: int, relative: str) -> BufferedReader:
    """Open the regular file ``relative`` read-only beneath the folder ``folder_fd`` holds open, or raise
    ``InputOutsideRoots``. Each part is opened relative to the one before, from ``folder_fd``, with
    ``O_NOFOLLOW``, so a part that is a link fails the open; an absolute path or a part that is empty, ``.`` or
    ``..`` is refused before anything is opened, as is a ``folder_fd`` that is negative, such as ``AT_FDCWD``, or
    that ``fstat`` does not show to be a folder. As in ``open_contained``, ``O_NONBLOCK`` keeps a FIFO from
    blocking the open, and ``fstat`` must show a regular file before it is cleared, so any other file is refused.
    ``folder_fd`` stays the caller's to close. A missing part raises the ``FileNotFoundError`` of the open."""
    parts = _beneath_folder(folder_fd, relative)
    fd = _open_beneath(folder_fd, parts, relative, _FILE_FLAGS, _LINKED)
    return _as_regular(fd, relative)


def open_folder_beneath(folder_fd: int, relative: str) -> int:
    """A descriptor of the folder ``relative`` beneath the folder ``folder_fd`` holds open, every part opened as
    in ``open_beneath``, so none is a link, and ``folder_fd`` checked as there, or ``InputOutsideRoots``. The
    caller owns the descriptor returned and keeps ``folder_fd``."""
    return _open_beneath(folder_fd, _beneath_folder(folder_fd, relative), relative, _FOLDER_FLAGS, _LINKED)


def _beneath_folder(folder_fd: int, relative: str) -> tuple[str, ...]:
    """The plain parts of ``relative``, once ``folder_fd`` is known to hold a folder open, or a refusal that
    opened nothing. A negative descriptor, ``AT_FDCWD`` among them, would start the walk from the working
    folder."""
    parts = _plain_parts(relative)
    try:
        is_folder = folder_fd >= 0 and stat.S_ISDIR(os.fstat(folder_fd).st_mode)
    except OSError as failure:
        name = errno.errorcode.get(failure.errno or 0, "OSError")
        raise _refusal(relative, f"{_NO_FOLDER} ({name})") from None
    if not is_folder:
        raise _refusal(relative, _NO_FOLDER)
    return parts


def _plain_parts(relative: str) -> tuple[str, ...]:
    """The parts of ``relative``, each a plain name, or a refusal that opened nothing."""
    _refuse_unreadable(relative)
    parts = tuple(relative.split("/"))
    if any(part in {"", ".", ".."} for part in parts):
        raise _refusal(relative, _NOT_BENEATH)
    return parts


def _as_regular(fd: int, given: str) -> BufferedReader:
    """Step 3: the handle of ``fd`` in blocking mode once ``fstat`` shows a regular file. ``fd`` is closed when
    anything fails."""
    try:
        _require_regular(fd, given)
        fcntl.fcntl(fd, fcntl.F_SETFL, fcntl.fcntl(fd, fcntl.F_GETFL) & ~os.O_NONBLOCK)
    except BaseException:
        _close_quietly(fd)
        raise
    return _adopt(fd)


def check_contained(root: NamedRoot | None, path: str, context: CallContext) -> None:
    """Apply every check of ``open_contained`` to ``path`` under ``root`` (None for the project) without reading a
    byte of it, or raise ``InputOutsideRoots``. The file is opened and closed unread. ``path`` must be exactly the
    contained relative path the open names under ``root``: an absolute or non-normal path, or one that resolves
    into another root, is refused. A file missing inside the root raises the ``FileNotFoundError`` of the
    open."""
    named = root is not None
    given = _under_named(root, path, context) if named else path
    contained = open_contained(given, context)
    contained.handle.close()
    if (contained.root, contained.path) != (root, path):
        raise _refusal("" if named else path, _NOT_CONTAINED)


def _under_named(root: NamedRoot, path: str, context: CallContext) -> str:
    folders = {
        NamedRoot.user_config: context.user_config_root,
        NamedRoot.package: context.package_root,
        NamedRoot.provider: context.provider_root,
    }
    folder = folders[root]
    if folder is None:
        raise _refusal("", _OUTSIDE, action=_OUTSIDE_ACTION)
    return os.path.join(folder.resolve(), path)


def _adopt(fd: int) -> BufferedReader:
    """A buffered reader that owns ``fd``. Until the raw file object exists, the descriptor is still ours and
    is closed on failure; from then on closing the raw object closes it, so it is never closed twice."""
    try:
        raw = FileIO(fd, "rb", closefd=True)
    except BaseException:
        _close_quietly(fd)
        raise
    try:
        return BufferedReader(raw)
    except BaseException:
        raw.close()
        raise


def _close_quietly(fd: int) -> None:
    """Close a descriptor while another failure is on its way out; that failure is the one to report."""
    with suppress(OSError):
        os.close(fd)


def _refuse_unreadable(given: str) -> None:
    if not given or "\0" in given:
        raise _refusal(given, _UNREADABLE_NAME)


def _open_beneath(root_fd: int, parts: tuple[str, ...], given: str, last_flags: int, link_reason: str) -> int:
    """Step 2: open each part relative to the folder before it, from ``root_fd``, following no link. A part that
    is a link is refused for ``link_reason``."""
    try:
        return _walk(root_fd, parts, last_flags)
    except OSError as failure:
        if failure.errno in _LINK_ERRNOS:
            raise _refusal(
                given, f"{link_reason} ({errno.errorcode.get(failure.errno, 'OSError')})"
            ) from None
        raise


def _walk(root_fd: int, parts: tuple[str, ...], last_flags: int) -> int:
    """The descriptor of the last part, opened with ``last_flags``. A folder descriptor the walk opened is closed
    on every path, and a close that fails never leaves the next descriptor open. ``root_fd`` is never closed."""
    parent = root_fd
    file_fd = -1
    try:
        for part in parts[:-1]:
            child = os.open(part, _FOLDER_FLAGS, dir_fd=parent)
            previous, parent = parent, child
            if previous != root_fd:
                os.close(previous)
        file_fd = os.open(parts[-1], last_flags, dir_fd=parent)
        last, parent = parent, root_fd
        if last != root_fd:
            os.close(last)
    except BaseException:
        if parent != root_fd:
            _close_quietly(parent)
        if file_fd >= 0:
            _close_quietly(file_fd)
        raise
    return file_fd


def _require_regular(fd: int, given: str) -> None:
    """Step 3: the opened file must be a regular file."""
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        raise _refusal(given, _NOT_REGULAR)


def _refusal(given: str, reason: str, action: str | None = None) -> InputOutsideRoots:
    """The refusal of ``given``, with a fixed message that never quotes the path (CWE-209). Its finding names
    ``given`` as its ``path`` only when it fits the finding's project-relative path rule, and otherwise names no
    file; the subject is always ``INPUT_PATH_SUBJECT``."""
    message = f"A reported input {reason}."
    path = given if not violations(_PROJECT_PATH, given) else None
    fields = {"code": PROVENANCE_INPUT_OUTSIDE_ROOTS, "severity": Severity.error.value}
    fields |= {"subject": INPUT_PATH_SUBJECT, "message": message}
    if path is not None:
        fields["path"] = path
    if action is not None:
        fields["action"] = action
    return InputOutsideRoots(Finding.model_validate(fields))
