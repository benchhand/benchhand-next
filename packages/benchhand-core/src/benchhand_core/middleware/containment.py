# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Containment of reported files (spec 011, FR-065; research R18; CWE-22, CWE-59, CWE-367).

A tool's reported input is opened only inside an allowed root: the project folder, or a named root
(``user-config``, ``package``, ``provider``) whose folder the edge set in ``CallContext``. The open has three
steps. ``os.path.realpath`` resolves the path, links followed, and the result must lie under a root. Then the
resolved path is opened one part at a time from a descriptor of the root's folder, each part relative to the one
before and with ``O_NOFOLLOW``, so a folder that changed after the check fails the open and never moves it
outside the root. ``O_NONBLOCK`` keeps a FIFO from blocking the open. Last, ``fstat`` must show a regular file,
and only then is ``O_NONBLOCK`` cleared for the reads.

A refusal raises ``InputOutsideRoots`` with the finding ``chain.provenance.input_outside_roots``. Its message is
fixed and quotes no path; the finding names the path as the tool gave it in ``path`` only when that is a safe
project-relative path, and never names the resolved path. A file missing inside a root raises the
``FileNotFoundError`` of the open.

A caller that pins its own folder, such as the guide, uses ``open_beneath`` and ``open_folder_beneath``
instead: they take a folder descriptor the caller holds and open a relative path beneath it, every part with
``O_NOFOLLOW``, so no part may be a link at all, with the same ``O_NONBLOCK`` and ``fstat`` steps. The descriptor
must be a non-negative one that ``fstat`` shows is a folder: ``AT_FDCWD`` or a file's descriptor is refused
before anything is opened, so the walk never starts from the working folder."""

from __future__ import annotations

import errno
import fcntl
import os
import re
import stat
from contextlib import ExitStack, suppress
from dataclasses import dataclass
from enum import StrEnum
from io import BufferedReader, FileIO
from pathlib import Path, PurePath
from typing import TYPE_CHECKING

from benchhand_contracts import violations

from benchhand_core.middleware.findings import INPUT_PATH_SUBJECT, PROVENANCE_INPUT_OUTSIDE_ROOTS
from benchhand_core.record.finding import Finding, Severity

if TYPE_CHECKING:
    from benchhand_core.middleware.step import CallContext


_WINDOWS_DRIVE = re.compile(r"^[A-Za-z]:")
_CLOEXEC = getattr(os, "O_CLOEXEC", 0)
_FILE_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | _CLOEXEC
_FOLDER_FLAGS = _FILE_FLAGS | os.O_DIRECTORY
_LINK_ERRNOS = frozenset({errno.ELOOP, errno.EMLINK, errno.ENOTDIR})
"""What an ``O_NOFOLLOW`` open of a link gives: ``ELOOP`` (Linux, macOS), ``EMLINK`` (FreeBSD), and
``ENOTDIR`` for a folder part that is now a link or a file."""

_OUTSIDE = "lies outside the project and every named root"
_NOT_REGULAR = "is not a regular file"
_CHANGED = "changed into a link while it was opened"
_ROOT_MOVED = "lies under a root folder that changed while it was opened"
_WINDOWS_STYLE = "is a Windows-style path"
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


@dataclass(frozen=True)
class _PinnedRoot:
    """An allowed root, opened once: the walk starts from ``fd``, never from the root's path."""

    name: NamedRoot | None
    folder: Path
    fd: int
    identity: tuple[int, int]
    """``(st_dev, st_ino)`` of the folder ``fd`` opened."""


@dataclass(frozen=True)
class _Located:
    root: _PinnedRoot
    parts: tuple[str, ...]


def open_contained(reported: str | os.PathLike[str], context: CallContext) -> ContainedFile:
    """Open ``reported`` read-only inside an allowed root of ``context``, or raise ``InputOutsideRoots``.

    A relative path is taken from the project folder, never the working folder; with no project it is
    refused. Where roots nest, the first that holds the file names it, in the order project, user-config,
    package, provider."""
    given = os.fspath(reported)
    fd, located = _open_file(given, context)
    return ContainedFile(handle=_as_regular(fd, given), root=located.root.name, path="/".join(located.parts))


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
    # Absolute, as ``_locate`` resolves a named root, so a relative folder is never taken from the project.
    return os.path.join(os.path.realpath(folder), path)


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


def _open_file(given: str, context: CallContext) -> tuple[int, _Located]:
    """Steps 1 and 2: the descriptor of the file and where it lies. Every root descriptor is closed before
    this returns, and the file's own descriptor too when anything fails, even a close."""
    fd = -1
    try:
        with ExitStack() as held_roots:
            pinned = _pin_roots(context)
            for root in pinned:
                held_roots.callback(os.close, root.fd)
            located = _locate(given, context, pinned)
            fd = _open_beneath(located.root.fd, located.parts, given, _FILE_FLAGS, _CHANGED)
    except BaseException:
        if fd >= 0:
            _close_quietly(fd)
        raise
    return fd, located


def _close_quietly(fd: int) -> None:
    """Close a descriptor while another failure is on its way out; that failure is the one to report."""
    with suppress(OSError):
        os.close(fd)


def _pin_roots(context: CallContext) -> list[_PinnedRoot]:
    """Open each allowed root once and record what it opened. A root that can't be opened holds nothing.
    When a root's ``fstat`` fails, every root pinned so far is closed before the error propagates."""
    roots = [
        (None, context.project_root),
        (NamedRoot.user_config, context.user_config_root),
        (NamedRoot.package, context.package_root),
        (NamedRoot.provider, context.provider_root),
    ]
    pinned: list[_PinnedRoot] = []
    for name, folder in roots:
        if folder is None:
            continue
        try:
            pinned.append(_pin(name, folder))
        except _Unopenable:
            continue
        except BaseException:
            for earlier in pinned:
                _close_quietly(earlier.fd)
            raise
    return pinned


class _Unopenable(Exception):
    """A root's folder could not be opened."""


def _pin(name: NamedRoot | None, folder: Path) -> _PinnedRoot:
    try:
        fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | _CLOEXEC)
    except OSError:
        raise _Unopenable from None
    try:
        return _PinnedRoot(name=name, folder=folder, fd=fd, identity=_identity(os.fstat(fd)))
    except BaseException:
        _close_quietly(fd)
        raise


def _identity(status: os.stat_result) -> tuple[int, int]:
    return (status.st_dev, status.st_ino)


def _candidate(given: str, context: CallContext) -> str:
    """The path to resolve: ``given`` itself when absolute, else ``given`` below the project folder."""
    _refuse_unreadable(given)
    if os.path.isabs(given):
        return given
    if context.project_root is not None:
        return os.path.join(context.project_root, given)
    raise _refusal(given, _OUTSIDE, action=_OUTSIDE_ACTION)


def _refuse_unreadable(given: str) -> None:
    if not given or "\0" in given:
        raise _refusal(given, _UNREADABLE_NAME)
    if "\\" in given or _WINDOWS_DRIVE.match(given):
        raise _refusal(given, _WINDOWS_STYLE)


def _locate(given: str, context: CallContext, pinned: list[_PinnedRoot]) -> _Located:
    """Step 1: the resolved path, links followed, as a pinned root and the parts below it. The root's folder
    must still be the folder that was pinned, so the parts are below the folder the walk starts from."""
    resolved = PurePath(os.path.realpath(_candidate(given, context)))
    for root in pinned:
        folder = os.path.realpath(root.folder)
        if not resolved.is_relative_to(folder):
            continue
        if not _still_pinned(folder, root):
            raise _refusal(given, _ROOT_MOVED)
        parts = resolved.relative_to(folder).parts
        if not parts:
            raise _refusal(given, _NOT_REGULAR)
        return _Located(root=root, parts=parts)
    raise _refusal(given, _OUTSIDE, action=_OUTSIDE_ACTION)


def _still_pinned(folder: str, root: _PinnedRoot) -> bool:
    try:
        return _identity(os.stat(folder)) == root.identity
    except OSError:
        return False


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
