# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Root-relative, no-follow path operations: the project anchor and the allowed roots of FR-063 (spec 003,
FR-063, FR-070; research R16; CWE-22, CWE-59, CWE-367).

`ProjectAnchor` is the project folder, opened once by its path. `ProjectAnchor.root` reaches one allowed root
from that handle one part at a time, each part opened relative to the folder before it with ``O_NOFOLLOW``, so
a link at `.benchhand`, at `design`, at a root or at any part between the anchor and a root is refused like any
deeper part. The `SafeRoot` it gives holds every folder from the anchor down to the root open. Each operation on
it (`open_file`, `stat`, `create_file`, `replace`, `make_folders`, `remove`, `rename`, `link`) walks the same way
from the root's handle, checks the root's access for the path, and checks again, right before the operation and
after it, that every held folder is still the one its name points at from the anchor down, by device and inode.

Each root allows only its listed access (FR-063): `design/` is read, and written only at `product.yaml` by the
setup's handle, and at spec 001's effect targets `product.yaml`, `policy.yaml`, `decisions/` and their
`<target>.flow-prev-<DR-NNN>` set-asides (FR-070) by the flow write boundary's handle; `.benchhand/sealed/`,
`staging/` and `objects/` are read and write; `.benchhand/flow/` holds only `commits/<DR-NNN>/` and `.lock`, which
is only opened or made exclusively; `.benchhand/jobs/` only `<job-id>.fence` files; `.benchhand/logs/` the storage
logs, made exactly 0700 (FR-065); the managed handle only the two managed files; the machine handle only creates
the folders above; `hw/` is read, and only with `legacy_record`. Two roots have their own anchor. The git read
opens the `.git` entry from the project anchor (`ProjectAnchor.git_entry`), and a `gitdir:` target from its own
path (`open_git_target`). The state folder of FR-042 is `StateAnchor`, and each project's subfolder is walked
from it. The state database itself is opened by path by `storage.state`, after this walk: the one by-path
exception, allowed only by name.

`.benchhand/staging/`, when the staging root or the machine handle makes it, is made exactly 0700 through its
descriptor, as `storage.bounds` assembles only in a staging folder that is this user's and exactly 0700 (spec
003, FR-064; research R2). One that exists keeps its mode.

A folder made exactly 0700, `.benchhand/staging/`, `.benchhand/logs/`, a state folder or the assembly child of
`Folder.make_private_child`, gets its mode through its own descriptor, never by name: nowhere in `storage/` does a
`chmod`, `chown` or `utime` run by name, and nothing here reads or changes the process umask (FR-065). It is made
by `mkdir` with mode 0700, its identity taken by a no-follow `stat` right after, and opened without following a
link from its parent's held handle. Only a handle whose `fstat` shows that same folder, by device and inode, owned
by this user, empty and with no permission bit beyond 0700, while its name still points at it, gets `fchmod` to
exactly 0700, and a last `fstat` must show exactly that mode. A umask can only take bits away, so the folder is
never more open than 0700 at any point. A link swapped in is refused by the open and its target keeps its mode;
any other folder found at the name, before or after the open, is a replacement: its handle is closed and the call
is refused, and the replacement is never used, chmodded or removed. A folder made whose mode can't be set, as one
the umask left this process unable to open, or an `fchmod` or `fstat` that fails, is refused. Only an assembly
child that passed those checks through its handle is then removed again, with an `rmdir` relative to its parent,
the staging root, and only while that parent is this user's and exactly 0700, where no other user can put a
folder, and a no-follow `stat` still shows the folder made, by device and inode; `rmdir` removes only an empty
folder. Every other folder is left, as is an assembly child that fails those checks, and the finding says which,
with the errno's name.

Both anchors are reached from `/` by `storage.ancestry`'s walk, never opened by path, and every folder from `/`
down to the anchor stays held with the root. Each call here that creates, writes, replaces, removes, renames or
links a name, or sets a mode, runs inside `ancestry.mutating` with the chain of every folder it changes, both
folders for a rename or a link, so it refuses with `storage.ancestry_unprotected` below any folder another local
user could change: one owned by another user, writable by group or others without the sticky bit, or with an ACL
that grants another user write access (FR-063; ADR-0025). A folder made here is 0755 before the umask, so a
umask of 002 doesn't make storage refuse its own folders; a project folder checked out 0775 is refused with the
fix in the message.

A path is a relative POSIX path with no `..`, `.`, empty or absolute part and no NUL; a manifest key is checked
by the same rule before use. Only regular files and folders are accepted. A breach gives a `PathRefusal`, whose
finding is `storage.path_refused`: it is returned, never raised, and nothing falls back to another path. Its
message is fixed and holds at most an errno's symbolic name; its `path` names the part where the walk was
refused, relative to the project, with its control characters escaped (FR-065), and only for a part below the
project anchor. An error that is no breach, an absent file, a refused permission, a read-only or full disk, is
raised as the `OSError` of the call.

What this module does not guard against (FR-063):

- A `gitdir:` target is opened by its path, read only, and may pass through links: it is the user's choice and
  is only ever read.
- Another process of this user, or root, that moves a held folder out of its root after the last check and
  before the operation lands takes the operation with it; no other user can (`storage.ancestry`). The check
  after the operation reports it as a refusal, but a write, create, rename or removal that landed stays where it
  landed.
- A regular file is accepted by its type: a hard link to a file elsewhere on the same file system is a regular
  file. Callers that need one link only check `st_nlink`, as `storage.state` does.
- The state database's sidecars, and SQLite's own later opens by path, are `storage.state`'s boundary.
"""

from __future__ import annotations

import errno
import os
import re
import secrets
import stat
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum, StrEnum
from pathlib import Path
from types import TracebackType
from typing import Self

from benchhand_contracts import Finding, violations
from benchhand_contracts.models.common.finding_schema import Severity

from benchhand_core.storage import _entries, ancestry
from benchhand_core.storage._entries import (
    MUTATING,
    Entry,
    EntryRefused,
    Grant,
    Kind,
    Need,
    Place,
    ProvenAbsent,
    Trust,
    ViewAbsent,
)
from benchhand_core.storage.layout import ProjectLayout

__all__ = [
    "PATH_REFUSED",
    "Entry",
    "EntryRefused",
    "Folder",
    "GitFile",
    "Grant",
    "Kind",
    "Need",
    "PathRefusal",
    "ProjectAnchor",
    "ProvenAbsent",
    "RootName",
    "SafeRoot",
    "StateAnchor",
    "Trust",
    "ViewAbsent",
    "chain_entry",
    "open_git_target",
    "relative_parts",
]

PATH_REFUSED = "storage.path_refused"
_CLEANUP_FAILED = "storage.cleanup_failed"  # as `storage.bounds.CLEANUP_FAILED`, which imports this module

_SUBJECT = "project storage path"
_CONTRACTS = "https://benchhand.github.io/benchhand/contracts"
_PROJECT_PATH = f"{_CONTRACTS}/common/finding.schema.json#/$defs/ProjectPath"
_DECISION = f"{_CONTRACTS}/record/common.schema.json#/$defs/decision"
_JOB_ID = f"{_CONTRACTS}/jobs/job.schema.json#/$defs/JobId"

_CLOEXEC = os.O_CLOEXEC
# O_NONBLOCK keeps an open of a FIFO from waiting for a writer; it is cleared once the file is found regular.
_FOLDER_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_NONBLOCK | _CLOEXEC
_READ_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | _CLOEXEC
_CREATE_FLAGS = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | _CLOEXEC
_ANCHOR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | _CLOEXEC  # a `gitdir:` target's own path is the user's choice
# What a no-follow open of a link gives: ELOOP (Linux), EMLINK (FreeBSD), ENOTDIR for a folder part that is a
# link or a file; ENXIO for a FIFO or socket opened for writing.
_LINK_ERRNOS = frozenset({errno.ELOOP, errno.EMLINK, errno.ENOTDIR, errno.ENXIO})
# A folder in the project; the umask may narrow it. Not 0777: a umask of 002 would make it group-writable, a folder
# `storage.ancestry` refuses.
_FOLDER_MODE = 0o755
_PRIVATE_FOLDER = 0o700  # a state folder this module creates, exactly, whatever the umask (FR-065)
_PRIVATE_FILE = 0o600  # `replace`'s temporary file until it is renamed into place

_BAD_PATH = "is not a relative POSIX path with no empty, '.', '..' or absolute part and no NUL"
_LINKED = "is a symbolic link or not a folder"
_NOT_REGULAR = "is a symbolic link or not a regular file or folder"
_MOVED = ancestry.MOVED
_UNOPENABLE = "is a private folder this process can't open"
_REPLACED = (
    "was replaced by another folder after it was made, so its handle was closed and the other folder left"
)
_MODE_LEFT = (
    "was made but its private mode couldn't be set through its handle, and the folder was left in place"
)
_MODE_REMOVED = (
    "was made but its private mode couldn't be set through its handle, so the empty folder was removed"
)
_NO_ACCESS = "lies outside its root's access"
_NOT_A_ROOT = "is not an allowed root"
_TAKEN = "already exists"
# The operator's recovery from a folder a refused or interrupted creation left, which blocks a retry (FR-065).
_RECOVERY = " If it is an empty folder that a refused or interrupted creation left, remove that empty folder, then retry."


class RootName(StrEnum):
    """The allowed roots of FR-063, each with its access; the module docstring lists them."""

    design = "design"
    design_flow = "design-flow"
    sealed = "sealed"
    staging = "staging"
    objects = "objects"
    flow = "flow"
    jobs = "jobs"
    logs = "logs"
    managed = "managed"
    machine = "machine"
    state = "state"
    legacy = "legacy"
    git = "git"
    state_subfolder = "state-subfolder"


class _Op(Enum):
    read = "read"
    create = "create"  # an exclusive create (`O_EXCL`) of a name that is absent
    write = "write"  # a replace, or a rename's or a link's new name, which may take an existing name's place
    remove = "remove"  # a removal, or the name a rename takes away
    make_folder = "make_folder"


_WRITES = frozenset({_Op.create, _Op.write})


@dataclass(frozen=True)
class PathRefusal:
    """A breach of FR-063: the `storage.path_refused` finding, and the parts from the anchor to the part that
    was refused, empty for a path refused before any walk, with the `storage.cleanup_failed` finding of a cleanup
    after it that stopped on an error, if one did. Returned, never raised."""

    finding: Finding
    parts: tuple[str, ...]
    cleanup: Finding | None = None


# A breach unwinds a walk to the public call, which returns it as a `PathRefusal`; `storage.ancestry` raises the
# same class for an unprotected folder.
_Breach = ancestry.Breach


def _breach(
    parts: tuple[str, ...],
    why: str,
    errno_name: str | None = None,
    *,
    recovery: bool = False,
    cleanup: str | None = None,
) -> _Breach:
    """A `storage.path_refused` breach. With `recovery`, the finding gives the operator's recovery from a folder a
    refused creation left; `cleanup` is the errno name of a cleanup after the breach that failed, empty when the
    error has none."""
    breach = _Breach(parts, why, errno_name)
    breach.recovery = recovery
    breach.cleanup = cleanup
    return breach


def _refusal(breach: _Breach, in_project: bool) -> PathRefusal:
    fields: dict[str, object] = {
        "code": breach.code or PATH_REFUSED,
        "severity": Severity.error,
        "subject": _SUBJECT,
        "message": _message(breach, in_project),
    }
    shown = _escaped("/".join(breach.parts))
    if in_project and shown and not violations(_PROJECT_PATH, shown):
        fields["path"] = shown
    return PathRefusal(Finding.model_validate(fields), breach.parts, _cleanup_failed(breach.cleanup))


def _message(breach: _Breach, in_project: bool) -> str:
    """The refusal's fixed message, with at most an errno's name. A folder left outside the project is named only as
    the state directory's, as its path is a host path (FR-065). An ancestry refusal has `storage.ancestry`'s own
    message (ADR-0025)."""
    if breach.code is not None:
        return ancestry.describe(breach, "project folder" if in_project else "state folder")
    suffix = f" ({breach.errno_name})" if breach.errno_name else ""
    if not breach.recovery:
        return f"A storage path {breach.why}, so it wasn't used{suffix}."
    where = "" if in_project else " of the state directory"
    return f"A storage path{where} {breach.why}, so it wasn't used{suffix}.{_RECOVERY}"


def _cleanup_failed(name: str | None) -> Finding | None:
    """`storage.cleanup_failed` for the removal of a made folder that stopped on an error, by the errno's name only."""
    if name is None:
        return None
    suffix = f" ({name})" if name else ""
    return Finding(
        code=_CLEANUP_FAILED,
        severity=Severity.warning,
        subject=_SUBJECT,
        message=f"The assembly folder's cleanup stopped on an error, so the folder was left{suffix}.",
    )


def refusal(breach: ancestry.Breach, *, in_project: bool) -> PathRefusal:
    """The `PathRefusal` of a breach `storage.ancestry` raised in another storage module's own mutation."""
    return _refusal(breach, in_project)


def _escaped(text: str) -> str:
    """`text` with each control, format or line-separator character, such as an escape, a newline or a
    bidirectional override, each lone surrogate, and each `%`, written as the `%XX` escapes of its UTF-8 bytes (FR-065). A backslash
    escape would not do: a `ProjectPath` holds no backslash."""
    return "".join(_escape(char) for char in text)


def _escape(char: str) -> str:
    if char != "%" and unicodedata.category(char) not in ("Cc", "Cf", "Cs", "Zl", "Zp"):
        return char
    return "".join(f"%{byte:02X}" for byte in char.encode("utf-8", "surrogatepass"))


class _Guard:
    """Turns the `OSError` of a link, or of a FIFO opened for writing, at `parts` into a breach."""

    def __init__(self, parts: tuple[str, ...], why: str = _LINKED) -> None:
        self.parts = parts
        self.why = why

    def __enter__(self) -> None:
        return None

    def __exit__(
        self, kind: type[BaseException] | None, exc: BaseException | None, tb: TracebackType | None
    ) -> None:
        if isinstance(exc, OSError) and exc.errno in _LINK_ERRNOS:
            raise _Breach(self.parts, self.why, errno.errorcode.get(exc.errno)) from None


def _identity(found: os.stat_result) -> tuple[int, int]:
    return (found.st_dev, found.st_ino)


def _close(fd: int) -> None:
    try:
        os.close(fd)
    except OSError:
        pass  # another failure is on its way out, or the close of a read-only folder; that is the one to report


def _parts(path: str) -> tuple[str, ...]:
    """The parts of a relative POSIX path, or a breach: an absolute path, a NUL, or an empty, `.` or `..` part
    (`a//b` holds an empty part)."""
    if not isinstance(path, str) or not path or path.startswith("/") or "\0" in path:
        raise _Breach((), _BAD_PATH)
    parts = tuple(path.split("/"))
    if any(part in ("", ".", "..") for part in parts):
        raise _Breach((), _BAD_PATH)
    return parts


def relative_parts(key: str) -> tuple[str, ...] | PathRefusal:
    """The parts of a manifest key or any path given as data, checked by the walk's own rule before it is used
    as a path (FR-063); a key that breaks it is refused, and its finding names no path."""
    try:
        return _parts(key)
    except _Breach as breach:
        return _refusal(breach, in_project=False)


def _name(name: str) -> str:
    """One path part, or a breach."""
    parts = _parts(name)
    if len(parts) != 1:
        raise _Breach((), _BAD_PATH)
    return parts[0]


# --- the held folders -------------------------------------------------------------------------------------


@dataclass(frozen=True)
class _Create:
    mode: int
    exact: bool  # a folder this walk created gets exactly `mode`, whatever the umask (FR-065)
    private: frozenset[tuple[str, ...]] = frozenset()  # the parts from the anchor made exactly 0700 (FR-065)

    def at(self, parts: tuple[str, ...]) -> _Create:
        """How the folder at `parts`, from the anchor, is made."""
        return _Create(_PRIVATE_FOLDER, exact=True) if parts in self.private else self


def _enter(parent: int, name: str, parts: tuple[str, ...], create: _Create) -> int:
    """The folder `name` in `parent`, created when absent with `create`, opened without following a link. A
    link, a file, a FIFO or anything but a folder at `name` is a breach. The caller holds `ancestry.mutating`."""
    create = create.at(parts)
    if create.exact:
        return _enter_exact(parent, name, parts, create.mode)
    try:
        os.mkdir(name, create.mode, dir_fd=parent)
    except FileExistsError:
        pass
    return _open_folder(parent, name, parts)


def _enter_exact(parent: int, name: str, parts: tuple[str, ...], mode: int) -> int:
    """The folder `name` in `parent`, made exactly `mode` when absent and held through `_hold_made` (FR-065). A folder
    made whose mode can't be set is refused and left: nothing on this route runs `rmdir`. One that exists keeps its
    mode, and one this process can't open is refused and left alone."""
    try:
        os.mkdir(name, mode, dir_fd=parent)
    except FileExistsError:
        return _open_private(parent, name, parts)
    return _hold_made(_Made.taken(parent, name, parts, removable=False), mode)


@dataclass(frozen=True)
class _Made:
    """A folder this call just made: `name` in the held folder `parent`, `identity` its device and inode from a
    no-follow `stat` right after the `mkdir`. Only a `removable` one, an assembly child, is ever removed again."""

    parent: int
    name: str
    parts: tuple[str, ...]
    identity: tuple[int, int]
    removable: bool

    @classmethod
    def taken(cls, parent: int, name: str, parts: tuple[str, ...], *, removable: bool) -> _Made:
        """The folder `name` just made in `parent`, by a no-follow `stat`; a breach if the name is already gone."""
        # Same-owner identity is where this check stops: a same-user process counts as the user (FR-063).
        try:
            found = os.stat(name, dir_fd=parent, follow_symlinks=False)
        except FileNotFoundError:
            raise _Breach(parts, _REPLACED) from None
        return cls(parent, name, parts, _identity(found), removable)

    def placed(self) -> bool:
        """Whether `name` in `parent` still points at the folder made, by a no-follow `stat`."""
        try:
            found = os.stat(self.name, dir_fd=self.parent, follow_symlinks=False)
        except FileNotFoundError:
            return False
        return _identity(found) == self.identity


def _hold_made(made: _Made, mode: int) -> int:
    """The handle of `made`, opened from its parent's handle without following a link, once `_check_made` shows it is
    the folder made and `_set_mode` has set exactly `mode` through it (FR-065). The umask is never read or changed: a
    folder it left this process unable to open is refused like any mode that can't be set, and left, as it couldn't
    be checked through a handle (`_unset`). A handle that isn't the folder made is closed and refused, and the folder
    found is never chmodded, used or removed. The handle is closed on every error after the open."""
    try:
        fd = _open_folder(made.parent, made.name, made.parts)
    except PermissionError as error:
        raise _unset(made, error.errno, checked=False) from None
    try:
        _check_made(fd, made, mode)
        _set_mode(fd, made, mode)
    except BaseException:
        _close(fd)
        raise
    return fd


def _check_made(fd: int, made: _Made, mode: int) -> None:
    """A breach unless the folder held as `fd` is `made`: its `fstat` shows the same device and inode, a folder owned
    by this user whose permission bits are within `mode`, as a `mkdir` with `mode` leaves them whatever the umask, and
    which is empty, and its name in the parent still points at it."""
    found = os.fstat(fd)
    if not _as_made(found, made, mode) or not made.placed():
        raise _Breach(made.parts, _REPLACED)
    with os.scandir(fd) as listing:
        if next(iter(listing), None) is not None:
            raise _Breach(made.parts, _REPLACED)


def _as_made(found: os.stat_result, made: _Made, mode: int) -> bool:
    """Whether `found` could be the folder `made`, made by `mkdir` with `mode`: the same device and inode, a folder,
    this user's, and no permission bit outside `mode` (a set-group-ID bit a parent passes on is not one)."""
    same = _identity(found) == made.identity and stat.S_ISDIR(found.st_mode)
    return same and found.st_uid == os.geteuid() and not found.st_mode & 0o777 & ~mode


def _set_mode(fd: int, made: _Made, mode: int) -> None:
    """`fchmod` of `made`, held as `fd` and checked, to exactly `mode`, then a last `fstat` that must show exactly
    `mode`; `_unset` if either call fails or the mode differs."""
    try:
        os.fchmod(fd, mode)
        left = stat.S_IMODE(os.fstat(fd).st_mode)
    except OSError as error:
        raise _unset(made, error.errno, checked=True) from None
    if left != mode:
        raise _unset(made, None, checked=True)


def _unset(made: _Made, code: int | None, *, checked: bool) -> _Breach:
    """The breach for `made`, whose mode couldn't be set, `code` the errno of the step that failed, if any. A
    removable one `checked` through its handle (`_check_made`) is removed again by `_remove_made`; every other is
    left. The finding says whether the folder was removed or left, and an `OSError` of that removal is kept beside
    it by its errno's name (`storage.cleanup_failed`), never in its place."""
    shown = errno.errorcode.get(code) if code is not None else None
    if not (made.removable and checked):
        return _Breach(made.parts, _MODE_LEFT, shown)
    try:
        removed = _remove_made(made)
    except OSError as error:
        return _breach(made.parts, _MODE_LEFT, shown, cleanup=errno.errorcode.get(error.errno or 0, ""))
    return _Breach(made.parts, _MODE_REMOVED if removed else _MODE_LEFT, shown)


def _remove_made(made: _Made) -> bool:
    """Whether the assembly child `made` was removed: by `rmdir` relative to its parent, which follows no link and
    removes only an empty folder, and only while `fstat` shows the parent this user's and exactly 0700 and a
    no-follow `stat` shows the folder made, by device and inode. A check that fails leaves it; an `rmdir` or `stat`
    that fails leaves it and raises its `OSError`."""
    if not (_private_to_me(made.parent) and made.placed()):
        return False
    # Same-owner identity is where this check stops: a same-user process counts as the user (FR-063).
    os.rmdir(made.name, dir_fd=made.parent)
    return True


def _private_to_me(folder: int) -> bool:
    """Whether the folder held as `folder` is this user's and exactly 0700, so no other user can swap a name in it."""
    found = os.fstat(folder)
    return found.st_uid == os.geteuid() and stat.S_IMODE(found.st_mode) == _PRIVATE_FOLDER


def _open_private(parent: int, name: str, parts: tuple[str, ...]) -> int:
    try:
        return _open_folder(parent, name, parts)
    except PermissionError as error:
        raise _breach(parts, _UNOPENABLE, errno.errorcode.get(error.errno or 0), recovery=True) from None


def _make_private_child(parent: int, name: str, parts: tuple[str, ...]) -> int:
    """A new folder `name` in `parent`, the staging root, made by an exclusive `mkdir` with mode 0700 and held through
    `_hold_made`: its exact mode is set through the handle of the folder made, and one whose mode can't be set is
    removed again only by `_remove_made`. A replacement found at the name is refused and never adopted. An
    existing name is refused with the operator's recovery, as a folder a refused creation left blocks a retry."""
    try:
        os.mkdir(name, _PRIVATE_FOLDER, dir_fd=parent)
    except FileExistsError:
        raise _breach(parts, _TAKEN, recovery=True) from None
    return _hold_made(_Made.taken(parent, name, parts, removable=True), _PRIVATE_FOLDER)


def _open_folder(parent: int, name: str, parts: tuple[str, ...]) -> int:
    with _Guard(parts):
        return os.open(name, _FOLDER_FLAGS, dir_fd=parent)


class _Chain:
    """Folders held open from an anchor down: `fds[i + 1]` is `names[i]` in `fds[i]`. `parts` is the anchor's
    parts before `names`, for findings. The fds from `owned` on are this chain's to close, and `above`, the folders
    from `/` down to the anchor's parent, too when `owned` is 0."""

    def __init__(
        self,
        fds: tuple[int, ...],
        names: tuple[str, ...],
        prefix: tuple[str, ...],
        owned: int,
        above: ancestry.Above,
    ) -> None:
        self.fds = fds
        self.names = names
        self.prefix = prefix
        self.owned = owned
        self.above = above

    @property
    def fd(self) -> int:
        return self.fds[-1]

    @property
    def held(self) -> ancestry.Held:
        """Every folder from `/` down to this chain's last, for `ancestry.mutating`."""
        return self.above.join(self.fds, self.names)

    def extend(self, names: tuple[str, ...], create: _Create | None) -> _Chain:
        """A chain that borrows this one's folders and holds `names` below them. With `create`, the folders held
        so far are checked still placed and protected (`ancestry.mutating`) before each part is made, and the whole
        chain again before it is given, so a held folder moved away is refused and nothing is made where it went
        (CWE-367)."""
        fds = list(self.fds)
        try:
            for index, name in enumerate(names):
                parts = (*self.prefix, *self.names, *names[: index + 1])
                if create is None:
                    fds.append(_open_folder(fds[-1], name, parts))
                    continue
                so_far = _Chain(tuple(fds), (*self.names, *names[:index]), self.prefix, len(fds), self.above)
                so_far.check()
                with ancestry.mutating(so_far.held):
                    fds.append(_enter(fds[-1], name, parts, create))
            chain = _Chain(tuple(fds), (*self.names, *names), self.prefix, len(self.fds), self.above)
            if create is not None:
                chain.check()
        except BaseException:
            for fd in fds[len(self.fds) :]:
                _close(fd)
            raise
        return chain

    def check(self) -> None:
        """A breach unless every held folder is still the one its name points at, from the anchor down."""
        for index, (parent, name, held) in enumerate(
            zip(self.fds[:-1], self.names, self.fds[1:], strict=True)
        ):
            try:
                placed: os.stat_result | None = os.stat(name, dir_fd=parent, follow_symlinks=False)
            except FileNotFoundError:
                placed = None
            if placed is None or _identity(placed) != _identity(os.fstat(held)):
                raise _Breach((*self.prefix, *self.names[: index + 1]), _MOVED)

    def close(self) -> None:
        for fd in reversed(self.fds[self.owned :]):
            _close(fd)
        if self.owned == 0:
            self.above.close()


# --- each root's access (FR-063, FR-070) -----------------------------------------------------------------

_MACHINE_FOLDERS = frozenset({"sealed", "staging", "objects", "flow", "jobs", "logs"})
_MANAGED_FILES = frozenset({".gitignore", ".gitattributes"})
_STATE_FILES = frozenset({"state.sqlite", "state.sqlite-wal", "state.sqlite-shm", "state.sqlite-journal"})
_FLOW_TARGETS = frozenset({"product.yaml", "policy.yaml"})
_SET_ASIDE = re.compile(r"(?P<target>product\.yaml|policy\.yaml)\.flow-prev-(?P<decision>.+)")
_FENCE = re.compile(r"(?P<job>.+)\.fence")


def _matches(schema: str, value: str) -> bool:
    return not violations(schema, value)


def _anything(op: _Op, parts: tuple[str, ...]) -> bool:
    return True


def _read_only(op: _Op, parts: tuple[str, ...]) -> bool:
    return op is _Op.read


def _design(op: _Op, parts: tuple[str, ...]) -> bool:
    """The storage setup writes only `design/product.yaml` (FR-066), and removes nothing."""
    return op is _Op.read or (op in _WRITES and parts == ("product.yaml",))


def _design_flow(op: _Op, parts: tuple[str, ...]) -> bool:
    """Spec 001's flow write boundary: its effect targets and their set-asides (FR-070)."""
    if op is _Op.read or parts[0] == "decisions":
        return True
    if op is _Op.make_folder or len(parts) != 1:
        return False
    aside = _SET_ASIDE.fullmatch(parts[0])
    return parts[0] in _FLOW_TARGETS or (aside is not None and _matches(_DECISION, aside["decision"]))


def _flow(op: _Op, parts: tuple[str, ...]) -> bool:
    """`commits/<DR-NNN>/` and `.lock` only (FR-070). `.lock` is only opened or made with `O_EXCL`: a lock
    holder keeps its lock on the file it opened, so a `.lock` removed, replaced or renamed onto would let a later
    caller take a second lock on the new file.

    STUB(bhn-mzy7): where a flow commit is assembled before its no-replace publish has no source yet, so
    only these names are allowed."""
    if parts == (".lock",):
        return op in (_Op.read, _Op.create)
    return parts[0] == "commits" and (len(parts) == 1 or _matches(_DECISION, parts[1]))


def _jobs(op: _Op, parts: tuple[str, ...]) -> bool:
    """Spec 004's `<job-id>.fence` files only (FR-063; spec 004 `6ff18a37`)."""
    fence = _FENCE.fullmatch(parts[0]) if len(parts) == 1 else None
    return op is not _Op.make_folder and fence is not None and _matches(_JOB_ID, fence["job"])


def _managed(op: _Op, parts: tuple[str, ...]) -> bool:
    """The two managed files (FR-026)."""
    return op is not _Op.make_folder and len(parts) == 1 and parts[0] in _MANAGED_FILES


def _machine(op: _Op, parts: tuple[str, ...]) -> bool:
    """`.benchhand/` itself: only to create the folders above."""
    return op is _Op.make_folder and len(parts) == 1 and parts[0] in _MACHINE_FOLDERS


def _state(op: _Op, parts: tuple[str, ...]) -> bool:
    """`state.sqlite` and its sidecars, allowed only by name (FR-063)."""
    return op is not _Op.make_folder and len(parts) == 1 and parts[0] in _STATE_FILES


def _state_subfolder(op: _Op, parts: tuple[str, ...]) -> bool:
    """A state subfolder's database files and its `project` file (FR-042)."""
    return _state(op, parts) or (op is not _Op.make_folder and parts == ("project",))


# STUB(bhn-r2s0): the storage log files have no list of names yet, so `logs/` allows any name below it.
_ACCESS: dict[RootName, Callable[[_Op, tuple[str, ...]], bool]] = {
    RootName.design: _design,
    RootName.design_flow: _design_flow,
    RootName.sealed: _anything,
    RootName.staging: _anything,
    RootName.objects: _anything,
    RootName.flow: _flow,
    RootName.jobs: _jobs,
    RootName.logs: _anything,
    RootName.managed: _managed,
    RootName.machine: _machine,
    RootName.state: _state,
    RootName.legacy: _read_only,
    RootName.git: _read_only,
    RootName.state_subfolder: _state_subfolder,
}

# The roots whose folders a walk from the anchor may create; `hw/` and `.git` are only ever read.
_CREATABLE = frozenset(set(RootName) - {RootName.legacy, RootName.git})


def _permits(root: RootName, op: _Op, parts: tuple[str, ...]) -> bool:
    """The single access predicate (`_ACCESS`): whether `root` allows `op` on `parts` below it."""
    return _ACCESS[root](op, parts)


# What each `Need` bit asks of the root's access for the entry itself (design note section 2.1).
_NEED_OPS: tuple[tuple[Need, _Op], ...] = (
    (Need.READ, _Op.read),
    (Need.REMOVE, _Op.remove),
    (Need.MOVE, _Op.remove),
    (Need.REPLACE, _Op.write),
    (Need.LINK, _Op.read),
    (Need.LOCK, _Op.write),
    (Need.STATE, _Op.write),
)
# The roots that hold user documents, read as content (type and no-follow only); every other root is storage's own.
_CONTENT_ROOTS = frozenset({RootName.design, RootName.design_flow, RootName.legacy, RootName.git})


def _root_trust(name: RootName) -> Trust:
    return Trust.CONTENT if name in _CONTENT_ROOTS else Trust.WRITER


def _ops(need: Need) -> list[_Op]:
    return [op for bit, op in _NEED_OPS if bit in need]


def _grant(place: Place, name: str, ops: Need) -> Grant:
    """The one minter of a `Grant` (C9): the caller has run `_permits` for `name` and every op in `ops`."""
    return Grant(place, name, ops, key=_entries._MINT)


def chain_entry(
    chain: ancestry.Held, name: str, kind: Kind, need: Need, trust: Trust = Trust.WRITER
) -> Entry | ProvenAbsent | ViewAbsent:
    """COMPAT (PENDING_P2B): the existing entry `name` in the last folder of a raw held `chain`, through the
    primitive, for `storage.bounds` and `storage.fences`, whose callers in `flow/` and `record/` still pass a chain
    or a descriptor. It checks every leaf as `Folder.entry` does and never authorizes a destination: a rename or a
    link needs a `Grant`, which only a `Folder` mints. Raises `EntryRefused` (a `Breach`)."""
    return _entries.acquire(Place(chain), name, kind, need, trust)


# The roots whose folders a walk from the anchor may create; `hw/` and `.git` are only ever read.
_CREATABLE = frozenset(set(RootName) - {RootName.legacy, RootName.git})
# The roots that make `.benchhand/staging/`, which is made exactly 0700 (`ProjectAnchor._made_with_staging`).
_MAKES_STAGING = frozenset({RootName.staging, RootName.machine})


def _root_path(layout: ProjectLayout, name: RootName) -> Path | None:
    """Where `name` lies under the project, None for `hw/` with `legacy_record` off."""
    paths = {
        RootName.design: layout.design,
        RootName.design_flow: layout.design,
        RootName.sealed: layout.sealed_root,
        RootName.staging: layout.staging,
        RootName.objects: layout.objects,
        RootName.flow: layout.flow,
        RootName.jobs: layout.jobs,
        RootName.logs: layout.logs,
        RootName.managed: layout.machine,
        RootName.machine: layout.machine,
        RootName.state: layout.state_database.parent,
        RootName.legacy: layout.legacy_root,
        RootName.git: layout.root / ".git",
    }
    if name not in paths:
        raise ValueError(f"{name} is not a root of the project anchor")
    return paths[name]


# --- the roots and their folders ---------------------------------------------------------------------------


class SafeRoot:
    """One allowed root, reached from its anchor without following a link, and every folder down to it held."""

    def __init__(self, name: RootName, chain: _Chain, in_project: bool, made: _Create) -> None:
        self.name = name
        self._chain = chain
        self._in_project = in_project
        self._made = made

    @property
    def fd(self) -> int:
        """The root folder's handle, open while the root is."""
        return self._chain.fd

    @property
    def held(self) -> ancestry.Held:
        """Every folder from `/` down to the root, for another storage module's `ancestry.mutating`."""
        return self._chain.held

    @property
    def parts(self) -> tuple[str, ...]:
        """The root's folder names below its anchor: the project folder for a project root, else the state folder."""
        return (*self._chain.prefix, *self._chain.names)

    def close(self) -> None:
        self._chain.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self, kind: type[BaseException] | None, exc: BaseException | None, tb: TracebackType | None
    ) -> None:
        self.close()

    def _allow(self, op: _Op, parts: tuple[str, ...]) -> None:
        if not _permits(self.name, op, parts):
            raise _Breach((*self._chain.prefix, *self._chain.names, *parts), _NO_ACCESS)

    def _refused(self, breach: _Breach) -> PathRefusal:
        return _refusal(breach, self._in_project)

    def folder(self, path: str | None = None, *, create: bool = False) -> Folder | PathRefusal:
        """The folder at `path` below the root, the root itself for None, held open with every folder above it.
        With `create`, each absent folder is made, where the root's access allows it."""
        try:
            parts = () if path is None else _parts(path)
            op = _Op.make_folder if create else _Op.read
            for index in range(len(parts)):
                self._allow(op, parts[: index + 1])
            return Folder(self, self._chain.extend(parts, self._create() if create else None), parts)
        except _Breach as breach:
            return self._refused(breach)

    def _create(self) -> _Create:
        return self._made

    def _in_parent[T](self, path: str, act: Callable[[Folder, str], T | PathRefusal]) -> T | PathRefusal:
        try:
            *folders, name = _parts(path)
        except _Breach as breach:
            return self._refused(breach)
        held = self.folder("/".join(folders) if folders else None)
        if isinstance(held, PathRefusal):
            return held
        with held:
            return act(held, name)

    def open_file(self, path: str) -> int | PathRefusal:
        """`Folder.open` of the file at `path`."""
        return self._in_parent(path, Folder.open)

    def stat(self, path: str) -> os.stat_result | PathRefusal:
        """`Folder.stat` of the entry at `path`."""
        return self._in_parent(path, Folder.stat)

    def create_file(self, path: str, mode: int = _PRIVATE_FILE) -> int | PathRefusal:
        """`Folder.create` of the file at `path`, in a folder that exists."""
        return self._in_parent(path, lambda held, name: held.create(name, mode))

    def replace(self, path: str, data: bytes) -> None | PathRefusal:
        """`Folder.replace` of the file at `path`, in a folder that exists."""
        return self._in_parent(path, lambda held, name: held.replace(name, data))

    def remove(self, path: str) -> None | PathRefusal:
        """`Folder.remove` of the entry at `path`."""
        return self._in_parent(path, Folder.remove)

    def make_folders(self, path: str) -> None | PathRefusal:
        """Every absent folder of `path`, made where the root's access allows it."""
        held = self.folder(path, create=True)
        if isinstance(held, PathRefusal):
            return held
        held.close()
        return None

    def rename(self, source: str, target: str, *, into: SafeRoot | None = None) -> None | PathRefusal:
        """`Folder.rename` of `source` to `target` below this root, or below `into`."""
        try:
            *source_folders, source_name = _parts(source)
            *target_folders, target_name = _parts(target)
        except _Breach as breach:
            return self._refused(breach)
        source_held = self.folder("/".join(source_folders) or None)
        if isinstance(source_held, PathRefusal):
            return source_held
        with source_held:
            target_held = (into or self).folder("/".join(target_folders) or None)
            if isinstance(target_held, PathRefusal):
                return target_held
            with target_held:
                return source_held.rename(source_name, target_held, target_name)


class Folder:
    """A folder below a root, held with every folder from the anchor down to it, for the life of its root.

    Each operation names one entry in it, checks the root's access for that entry, and checks the held folders
    still placed right before it and again after it."""

    def __init__(self, root: SafeRoot, chain: _Chain, parts: tuple[str, ...]) -> None:
        self.root = root
        self._chain = chain
        self.parts = parts

    @property
    def fd(self) -> int:
        return self._chain.fd

    @property
    def held(self) -> ancestry.Held:
        """Every folder from `/` down to this one, for another storage module's `ancestry.mutating`."""
        return self._chain.held

    def close(self) -> None:
        self._chain.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self, kind: type[BaseException] | None, exc: BaseException | None, tb: TracebackType | None
    ) -> None:
        self.close()

    def _entry(self, op: _Op, name: str) -> tuple[str, tuple[str, ...]]:
        """`name` as one part, allowed for `op`, with its parts from the anchor for findings."""
        part = _name(name)
        self.root._allow(op, (*self.parts, part))
        return part, (*self._chain.prefix, *self._chain.names, part)

    @property
    def _place(self) -> Place:
        return Place(self._chain.held, (*self._chain.prefix, *self._chain.names))

    def entry(
        self, name: str, kind: Kind, need: Need, trust: Trust | None = None
    ) -> Entry | ProvenAbsent | ViewAbsent | PathRefusal:
        """The existing entry `name` in this folder, checked by the primitive for `need` at `trust` (the root's own
        trust when None), or its absence: a `ProvenAbsent` only for a writer. The root's access is checked for every
        op `need` asks; a reader trust with a mutating need refuses here (C9) and again at use."""
        try:
            return self._acquire(name, kind, need, trust)
        except _Breach as breach:
            return self.root._refused(breach)

    def _acquire(
        self, name: str, kind: Kind, need: Need, trust: Trust | None = None
    ) -> Entry | ProvenAbsent | ViewAbsent:
        trust = _root_trust(self.root.name) if trust is None else trust
        part = _entries.validate_name(name, self._place.parts)
        if need & MUTATING and trust is not Trust.WRITER:
            raise EntryRefused((*self._place.parts, part), _entries.NEEDS_WRITER)
        for op in _ops(need):
            self.root._allow(op, (*self.parts, part))
        return _entries.acquire(self._place, part, kind, need, trust)

    def _grant(self, name: str, ops: Need) -> Grant:
        """A `Grant` for `name` in this folder as a destination of `ops`, after the root allowed a write of it."""
        part, _shown = self._entry(_Op.write, name)
        return _grant(self._place, part, ops)

    def sync(self) -> None | PathRefusal:
        """`fsync` this folder through a fresh read handle on the same inode, compared by identity."""
        try:
            self._chain.check()
            fd = os.open(".", _FOLDER_FLAGS, dir_fd=self.fd)
            try:
                if _identity(os.fstat(fd)) != _identity(os.fstat(self.fd)):
                    raise _Breach(self._place.parts, _REPLACED)
                os.fsync(fd)
            finally:
                _close(fd)
        except _Breach as breach:
            return self.root._refused(breach)
        return None

    def check(self) -> None | PathRefusal:
        """A refusal unless every held folder is still the one its name points at, from the anchor down."""
        try:
            self._chain.check()
        except _Breach as breach:
            return self.root._refused(breach)
        return None

    def open(self, name: str) -> int | PathRefusal:
        """The regular file `name`, opened read-only without following a link; the caller closes the handle. A
        link, a FIFO or anything but a regular file is refused before a byte is read; on a root of storage's own,
        the file also passes the writer's leaf rules (owner, no group or other write, no ACL write grant, mount)."""
        try:
            part, shown = self._entry(_Op.read, name)
            self._chain.check()
            got = self._acquire(part, Kind.FILE, Need.READ)
            if not isinstance(got, Entry):
                raise FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT))
            with got:
                fd = got.open_read()
            try:
                _regular(fd, shown)
                self._chain.check()
            except BaseException:
                _close(fd)
                raise
            return fd
        except _Breach as breach:
            return self.root._refused(breach)

    def stat(self, name: str) -> os.stat_result | PathRefusal:
        """The entry `name`, not following a link: a regular file or a folder, anything else refused."""
        try:
            part, shown = self._entry(_Op.read, name)
            self._chain.check()
            found = os.stat(part, dir_fd=self.fd, follow_symlinks=False)
            if not (stat.S_ISREG(found.st_mode) or stat.S_ISDIR(found.st_mode)):
                raise _Breach(shown, _NOT_REGULAR)
            self._chain.check()
            return found
        except _Breach as breach:
            return self.root._refused(breach)

    def create(self, name: str, mode: int = _PRIVATE_FILE) -> int | PathRefusal:
        """The new regular file `name`, created with `O_EXCL` and opened for writing; an existing name, a link
        included, gives `FileExistsError`. The caller closes the handle."""
        try:
            part, shown = self._entry(_Op.create, name)
            self._chain.check()
            with ancestry.mutating(self._chain.held), _Guard(shown, _NOT_REGULAR):
                fd = os.open(part, _CREATE_FLAGS, mode, dir_fd=self.fd)
            try:
                self._chain.check()
            except BaseException:
                _close(fd)
                raise
            return fd
        except _Breach as breach:
            return self.root._refused(breach)

    def make_folder(self, name: str) -> None | PathRefusal:
        """The folder `name`, made when absent; an existing folder is kept and anything else refused."""
        try:
            part, _shown = self._entry(_Op.make_folder, name)
            self._chain.check()
            self._chain.extend((part,), self.root._create()).close()
            self._chain.check()
        except _Breach as breach:
            return self.root._refused(breach)
        return None

    def make_private_child(self, name: str) -> Folder | PathRefusal:
        """The new folder `name` in this folder, held, only below the staging root: the root's access is checked for
        it and the held folders checked still placed before anything is made, then it is made by an exclusive
        `mkdir` with mode 0700 relative to this folder's handle, opened from that same handle without following a
        link, checked to be the folder made by device, inode and owner, and set to exactly 0700 through that handle,
        whatever the umask, which is never read (`_hold_made`). An existing name, a link included, is refused with the
        operator's recovery from a folder a refused creation left. The folder given borrows this folder's handles, so
        this folder stays open while it is held.

        Another folder found at the name after the `mkdir`, before or after the open, is refused: the handle is
        closed and that folder is never adopted, chmodded or removed. A folder made whose mode can't be set is
        refused, and the empty folder, once checked through its handle, is removed again only while its parent is
        this user's and exactly 0700 and the name still shows the folder made (FR-063, FR-065); otherwise the finding
        says it was left."""
        try:
            part, shown = self._entry(_Op.make_folder, name)
            if self.root.name is not RootName.staging:
                raise _Breach(shown, _NO_ACCESS)
            self._chain.check()
            with ancestry.mutating(self._chain.held):
                fd = _make_private_child(self.fd, part, shown)
            names = (*self._chain.names, part)
            chain = _Chain(
                (*self._chain.fds, fd), names, self._chain.prefix, len(self._chain.fds), self._chain.above
            )
            try:
                chain.check()
            except BaseException:
                _close(fd)
                raise
            return Folder(self.root, chain, (*self.parts, part))
        except _Breach as breach:
            return self.root._refused(breach)

    def replace(self, name: str, data: bytes) -> None | PathRefusal:
        """The regular file `name`, replaced by `data` through a private temporary file beside it and a rename.
        The access is checked for `name`; the temporary file is this call's own and never outlives it."""
        try:
            part, shown = self._entry(_Op.write, name)
            target = self._acquire(
                part, Kind.FILE, Need.REPLACE, Trust.WRITER
            )  # an existing target passes the leaf rules
            if isinstance(target, Entry):
                target.close()
            with ancestry.mutating(self._chain.held):
                _replace_in(self._chain, part, shown, data)
        except _Breach as breach:
            return self.root._refused(breach)
        return None

    def remove(self, name: str) -> None | PathRefusal:
        """The regular file or the empty folder `name`, removed through the primitive: the leaf passes the writer's
        rules (owner, no group or other write, no ACL write grant, same mount) and is checked still the acquired
        inode at the unlink; a link, a FIFO or anything else is refused and kept. An absent name raises
        `FileNotFoundError`."""
        try:
            self._entry(_Op.remove, name)
            self._chain.check()
            got = self._acquire(name, Kind.FILE | Kind.FOLDER, Need.REMOVE, Trust.WRITER)
            if not isinstance(got, Entry):
                raise FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT))
            with got, ancestry.mutating(self._chain.held):
                got.unlink()
            self._chain.check()
        except _Breach as breach:
            return self.root._refused(breach)
        return None

    def rename(self, name: str, target: Folder, new_name: str) -> None | PathRefusal:
        """The regular file or folder `name` renamed to `new_name` in `target`, which may lie under another root
        of the same anchor; each root's access is checked. Both folders are checked still placed right before the
        rename, so a target folder replaced after its walk is refused and nothing is moved. An existing `new_name`
        that is a link, a FIFO or anything but a regular file or a folder is refused, and both names are kept."""
        return self._move(name, target, new_name, link=False)

    def link(self, name: str, target: Folder, new_name: str) -> None | PathRefusal:
        """A hard link `new_name` in `target` to the regular file `name`; an existing `new_name` gives
        `FileExistsError`, so the link never replaces a file. The file shares its inode with what the link
        installs, so it first passes the guarded walk of an existing child (`ancestry.check_child`): one another
        local user could change is refused and never linked (PR #207 round 5)."""
        return self._move(name, target, new_name, link=True)

    def _move(self, name: str, target: Folder, new_name: str, *, link: bool) -> None | PathRefusal:
        """The rename or the link through the primitive: the source and an existing destination each pass the
        writer's leaf rules, the destination is a `Grant` of `target`, and an absent one is a writer's proof."""
        try:
            self._entry(_Op.read if link else _Op.remove, name)
            target._entry(_Op.write, new_name)
            self._chain.check()
            target._chain.check()
            if link:
                self._link(name, target, new_name)
            else:
                self._rename(name, target, new_name)
            self._chain.check()
            target._chain.check()
        except _Breach as breach:
            return self.root._refused(breach)
        return None

    def _source(self, name: str, kind: Kind, need: Need) -> Entry:
        got = self._acquire(name, kind, need, Trust.WRITER)
        if not isinstance(got, Entry):
            raise FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT))
        return got

    def _rename(self, name: str, target: Folder, new_name: str) -> None:
        with self._source(name, Kind.FILE | Kind.FOLDER, Need.MOVE) as source:
            replacing = target._acquire(new_name, Kind.FILE | Kind.FOLDER, Need.REPLACE, Trust.WRITER)
            if isinstance(replacing, ViewAbsent):  # a writer's lookup never gives one
                raise EntryRefused(replacing.parts, _entries.NOT_ABSENT)
            try:
                source.rename(target._grant(new_name, Need.MOVE | Need.REPLACE), replacing=replacing)
            finally:
                if isinstance(replacing, Entry):
                    replacing.close()

    def _link(self, name: str, target: Folder, new_name: str) -> None:
        with self._source(name, Kind.FILE, Need.LINK) as source:
            absent = target._acquire(new_name, Kind.FILE | Kind.FOLDER, Need.REPLACE, Trust.WRITER)
            if isinstance(absent, Entry):
                absent.close()
                raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST))
            source.link(target._grant(new_name, Need.LINK), absent=_entries.require_proven(absent))


def _regular(fd: int, shown: tuple[str, ...]) -> None:
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        raise _Breach(shown, _NOT_REGULAR)


def _existing(folder: int, name: str) -> os.stat_result | None:
    """The entry `name` in `folder`, not following a link, or None when it is absent."""
    try:
        return os.stat(name, dir_fd=folder, follow_symlinks=False)
    except FileNotFoundError:
        return None


def _plain_or_absent(folder: int, name: str, shown: tuple[str, ...]) -> None:
    """A breach unless `name` is absent, a regular file or a folder."""
    found = _existing(folder, name)
    if found is not None and not (stat.S_ISREG(found.st_mode) or stat.S_ISDIR(found.st_mode)):
        raise _Breach(shown, _NOT_REGULAR)


def _replace_in(chain: _Chain, name: str, shown: tuple[str, ...], data: bytes) -> None:
    """Record store's `_replace_through`, on bytes: the target must be a regular file or absent, and keeps its
    mode; the temporary file is private until the rename."""
    mode = _target_mode(chain.fd, name, shown)
    chain.check()
    temporary = f".{name}.{secrets.token_hex(8)}.tmp"
    fd = os.open(temporary, _CREATE_FLAGS, _PRIVATE_FILE, dir_fd=chain.fd)
    try:
        os.fchmod(fd, _PRIVATE_FILE)
        view = memoryview(data)
        while view:
            view = view[os.write(fd, view) :]
        chain.check()
        _target_mode(chain.fd, name, shown)
        os.fchmod(fd, 0o644 if mode is None else mode)
        os.fsync(fd)
        os.rename(temporary, name, src_dir_fd=chain.fd, dst_dir_fd=chain.fd)
    except BaseException:
        try:
            os.unlink(temporary, dir_fd=chain.fd)
        except FileNotFoundError:
            pass
        raise
    finally:
        _close(fd)
    os.fsync(chain.fd)
    chain.check()


def _target_mode(folder: int, name: str, shown: tuple[str, ...]) -> int | None:
    found = _existing(folder, name)
    if found is None:
        return None
    if not stat.S_ISREG(found.st_mode):
        raise _Breach(shown, _NOT_REGULAR)
    return stat.S_IMODE(found.st_mode)


# --- the anchors --------------------------------------------------------------------------------------------


class _Anchor:
    """A folder reached from `/` by `storage.ancestry`'s walk; every root of it is walked from its handle, and
    the folders above it are held with each root."""

    def __init__(self, held: ancestry.Held) -> None:
        self._held = held
        self.fd = held.fd

    def close(self) -> None:
        self._held.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self, kind: type[BaseException] | None, exc: BaseException | None, tb: TracebackType | None
    ) -> None:
        self.close()

    def _root(
        self, name: RootName, parts: tuple[str, ...], made: _Create, *, create: bool, in_project: bool
    ) -> SafeRoot:
        """The root at `parts`, walked from a copy of the anchor's handle that the root owns; with `create`, each
        absent folder on the way is made as `made` says, as is each folder made below the root later."""
        base = _Chain((os.dup(self.fd),), (), (), 0, ancestry.Above((), ()))
        try:
            base.above = self._held.above().dup()
            chain = base.extend(parts, made if create else None)
        except BaseException:
            base.close()
            raise
        return SafeRoot(name, _Chain(chain.fds, chain.names, (), 0, chain.above), in_project, made)


class ProjectAnchor(_Anchor):
    """The project folder, reached from `/` (FR-063)."""

    def __init__(self, held: ancestry.Held, layout: ProjectLayout) -> None:
        super().__init__(held)
        self.layout = layout

    @classmethod
    def open(cls, layout: ProjectLayout) -> ProjectAnchor:
        """The folder `layout.root`, reached from `/` (`ancestry.open_folder`); one that can't be reached raises
        its `OSError`."""
        return cls(ancestry.open_folder(layout.root), layout)

    def root(self, name: RootName, *, create: bool = False) -> SafeRoot | PathRefusal:
        """The root `name` with its access, each absent folder on the way made with `create` for a root that
        may be made. `hw/` is a root only with `legacy_record` (FR-002)."""
        where = _root_path(self.layout, name)
        try:
            if where is None:
                raise _Breach(("hw",), _NOT_A_ROOT)
            parts = where.relative_to(self.layout.root).parts
            if name in _MAKES_STAGING:
                made = self._made_with_staging()
                return self._root(name, parts, made, create=create, in_project=True)
            return self._root(
                name, parts, self._made(), create=create and name in _CREATABLE, in_project=True
            )
        except _Breach as breach:
            return _refusal(breach, in_project=True)

    def _made(self) -> _Create:
        """A project folder takes the umask, except `.benchhand/logs/`, made exactly 0700 (FR-065)."""
        logs = self.layout.logs.relative_to(self.layout.root).parts
        return _Create(_FOLDER_MODE, exact=False, private=frozenset({logs}))

    def _made_with_staging(self) -> _Create:
        """`_made`, with `.benchhand/staging/` made exactly 0700 too, for the two roots that make it: the staging
        root and the machine handle. `storage.bounds` assembles only in a staging folder that is this user's and
        exactly 0700 (spec 003, FR-064; research R2)."""
        made = self._made()
        staging = self.layout.staging.relative_to(self.layout.root).parts
        return _Create(made.mode, exact=made.exact, private=made.private | {staging})

    def git_entry(self) -> SafeRoot | GitFile | PathRefusal:
        """The `.git` entry, read only (FR-023): a folder as the `git` root, or a regular file, a worktree's
        `gitdir:` pointer, opened for reading. A link or anything else is refused; an absent `.git` raises
        `FileNotFoundError`."""
        found = os.stat(".git", dir_fd=self.fd, follow_symlinks=False)
        if stat.S_ISDIR(found.st_mode):
            return self.root(RootName.git)
        try:
            if not stat.S_ISREG(found.st_mode):
                raise _Breach((".git",), _NOT_REGULAR)
            with _Guard((".git",), _NOT_REGULAR):
                fd = os.open(".git", _READ_FLAGS, dir_fd=self.fd)
            try:
                _regular(fd, (".git",))
                os.set_blocking(fd, True)
            except BaseException:
                _close(fd)
                raise
            return GitFile(fd)
        except _Breach as breach:
            return _refusal(breach, in_project=True)


@dataclass(frozen=True)
class GitFile:
    """The `.git` file, open for reading; the caller reads its `gitdir:` line and closes it."""

    fd: int

    def close(self) -> None:
        os.close(self.fd)


def open_git_target(path: Path) -> SafeRoot | PathRefusal:
    """The folder a `.git` file's `gitdir:` line names, as a read-only `git` root anchored at its own path.

    STUB(bhn-knih): the parse of the `gitdir:` line and the check that its target is one of the two supported
    layouts are the git read's; this opens the folder it is given. A folder that can't be opened raises its
    `OSError`."""
    fd = os.open(path, _ANCHOR_FLAGS)
    with _Anchor(ancestry.Held((fd,), (), 0)) as anchor:
        return anchor._root(
            RootName.git, (), _Create(_FOLDER_MODE, exact=False), create=False, in_project=False
        )


class StateAnchor(_Anchor):
    """A state directory of FR-042, reached from `/`, outside the project. A part of it that is absent is made
    exactly 0700 through its own handle (FR-065), under `ancestry.mutating`; one that exists keeps its mode."""

    @classmethod
    def open(cls, state_dir: Path) -> StateAnchor | PathRefusal:
        """The folder `state_dir`, its absent parts made; a link met at a part this call made is refused, as is a
        part made below a folder another local user could change, and a folder on its path this process can't
        search or open, as one a refused creation left, with the operator's recovery. A folder that can't be made
        raises its `OSError`."""
        try:
            return cls(ancestry.open_folder(state_dir, make=_make_state_part))
        except _Breach as breach:
            return _refusal(breach, in_project=False)
        except _Unmade as unmade:
            raise unmade.error from None
        except PermissionError as error:
            unopenable = _breach((), _UNOPENABLE, errno.errorcode.get(error.errno or 0), recovery=True)
            return _refusal(unopenable, in_project=False)

    def subfolder(self, name: str, *, create: bool = True) -> SafeRoot | PathRefusal:
        """This project's subfolder `name` (FR-042), made exactly 0700 when absent with `create`."""
        try:
            part = _name(name)
            made = _Create(_PRIVATE_FOLDER, exact=True)
            return self._root(RootName.state_subfolder, (part,), made, create=create, in_project=False)
        except _Breach as breach:
            return _refusal(breach, in_project=False)


class _Unmade(Exception):
    """Carries the `OSError` of a state part that couldn't be made past `StateAnchor.open`'s refusal of a folder
    it can't search or open, so that error is raised as itself."""

    def __init__(self, error: OSError) -> None:
        super().__init__(error)
        self.error = error


def _make_state_part(chain: ancestry.Held, name: str) -> None:
    """`ancestry.open_folder`'s `make` for a state directory: `name` made exactly 0700 in the chain's last folder."""
    with ancestry.mutating(chain):
        try:
            _close(_enter_exact(chain.fd, name, (), _PRIVATE_FOLDER))
        except PermissionError as error:
            raise _Unmade(error) from None
