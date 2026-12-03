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
``FileNotFoundError`` of the open."""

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
    try:
        _require_regular(fd, given)
        fcntl.fcntl(fd, fcntl.F_SETFL, fcntl.fcntl(fd, fcntl.F_GETFL) & ~os.O_NONBLOCK)
    except BaseException:
        _close_quietly(fd)
        raise
    return ContainedFile(handle=_adopt(fd), root=located.root.name, path="/".join(located.parts))


def check_contained(root: NamedRoot | None, path: str, context: CallContext) -> os.stat_result:
    """Apply every check of ``open_contained`` to ``path`` under ``root`` (None for the project) without reading a
    byte of it, or raise ``InputOutsideRoots``. The file is opened and closed unread, and the ``fstat`` of the
    descriptor the walk opened is returned. ``path`` must be exactly the contained relative path the open names
    under ``root``: an absolute or non-normal path, or one that resolves into another root, is refused. A file
    missing inside the root raises the ``FileNotFoundError`` of the open."""
    named = root is not None
    given = _under_named(root, path, context) if named else path
    contained = open_contained(given, context)
    with contained.handle as handle:
        status = os.fstat(handle.fileno())
    if (contained.root, contained.path) != (root, path):
        raise _refusal("" if named else path, _NOT_CONTAINED)
    return status


def contained_place(reported: str | os.PathLike[str], context: CallContext) -> tuple[NamedRoot | None, str]:
    """The root (None for the project) and the contained relative path ``open_contained`` names for ``reported``,
    the pair ``check_contained`` takes. A link is resolved, and where roots nest the first that holds the file
    names it. The file is opened and closed unread; a refusal raises ``InputOutsideRoots``."""
    contained = open_contained(reported, context)
    contained.handle.close()
    return contained.root, contained.path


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
            fd = _open_beneath(located, given)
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
    if not given or "\0" in given:
        raise _refusal(given, _UNREADABLE_NAME)
    if "\\" in given or _WINDOWS_DRIVE.match(given):
        raise _refusal(given, _WINDOWS_STYLE)
    if os.path.isabs(given):
        return given
    if context.project_root is not None:
        return os.path.join(context.project_root, given)
    raise _refusal(given, _OUTSIDE, action=_OUTSIDE_ACTION)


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


def _open_beneath(located: _Located, given: str) -> int:
    """Step 2: open each part relative to the folder before it, from the pinned root, following no link."""
    try:
        return _walk(located)
    except OSError as failure:
        if failure.errno in _LINK_ERRNOS:
            raise _refusal(given, f"{_CHANGED} ({errno.errorcode.get(failure.errno, 'OSError')})") from None
        raise


def _walk(located: _Located) -> int:
    """The descriptor of the last part. A folder descriptor the walk opened is closed on every path, and a
    close that fails never leaves the next descriptor open."""
    root_fd = located.root.fd
    parent = root_fd
    file_fd = -1
    try:
        for part in located.parts[:-1]:
            child = os.open(part, _FOLDER_FLAGS, dir_fd=parent)
            previous, parent = parent, child
            if previous != root_fd:
                os.close(previous)
        file_fd = os.open(located.parts[-1], _FILE_FLAGS, dir_fd=parent)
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
