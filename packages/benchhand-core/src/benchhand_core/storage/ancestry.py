# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Protected ancestry: storage changes nothing below a folder that another local user could change (spec 003,
FR-063; research R16; ADR-0025; CWE-367, CWE-59, CWE-732).

The attacker is another local user who isn't root. A folder is protected when it is owned by this process's
effective user or by root, isn't writable by group or others (unless it has the sticky bit and the folder held
in it is this user's or root's; the folder written in gets no such exception), and carries no access-control
list that grants another user or a group write access. Once a folder is protected, only its owner can change its
owner, mode or ACL, and no other user can rename, remove or replace an entry in it, so a chain of protected
folders from `/` stays where it was checked, as far as any other user is concerned.

`open_folder` reaches a folder from `/` one part at a time, each part opened relative to the folder before it
without following a link. A link met on the way is read relative to its held folder and resolved the same way:
an absolute target restarts from `/`, `..` pops the held stack, so the stack is always the physical chain. Each
folder looked in is checked before its entry is trusted, and the first one that isn't protected is recorded on
the `Held` chain the walk gives: a read still works, and every mutation through that chain refuses. Past
`MAX_LINK_HOPS` links the walk fails with `ELOOP`, as the kernel's own lookup does. With `make`, an absent part
is made through the callback and opened again. Each folder above the last is held search-only where the platform
has the flag (Linux `O_PATH`, macOS `O_SEARCH`), so one the user can search but not read is reached and checked
like any other, never skipped; where it has neither, such a folder fails its open and the walk raises.

`mutating` is the choke point. Every call in `storage/` and in `record/store.py` that creates, writes, replaces,
removes, renames or links a name, or changes a mode, runs lexically inside `with ancestry.mutating(...)`; a
rename or a link passes both folders' chains (tests/storage/test_ancestry_choke.py proves it). On entry, every
folder of each chain, from `/` down to the folder written in, is checked: `fstat` of the held descriptor first,
then its ACL, then a no-follow `stat` that the next folder's name in it still gives the held next folder. A
breach raises `Breach` with `ANCESTRY_UNPROTECTED`, or `storage.path_refused` for a folder moved while held, and
the caller returns it as its finding: nothing falls back and nothing is written.

The ACL check refuses wherever absence can't be established:

- Linux: the file-system type comes from `fstatfs`; only ext2/3/4, XFS, Btrfs and tmpfs are listed, local file
  systems whose only ACL model is POSIX ACLs, checked by the kernel. Any other type (NFS, SMB, FUSE, 9p, Ceph,
  ZFS, overlayfs, vfat, an unknown one) refuses. `system.posix_acl_access` and `system.posix_acl_default` are
  parsed as whole ACLs (version 2; the owner, owning-group and other entries once each; a mask with any named
  entry; a header with no entries refuses); an entry for a named user other than the folder's owner, the owning
  group, a named group or others that carries the write bit refuses, as does a value that doesn't parse.
  `system.nfs4_acl` present refuses, unparsed. A POSIX ACL name is absent only on `ENODATA`; `ENOTSUP` or
  `EOPNOTSUPP` there (ACLs off at mount) refuses. The NFSv4 name has no handler on a listed file system, so its
  `ENOTSUP` proves that namespace absent. Any other errno refuses with its name, `EBADF` included. The xattrs are
  read through the handle's `/proc/self/fd` magic link, which must stat as the handle does; without it the query
  refuses.
- macOS: the file system must be local APFS or HFS+, not mounted `noowners` (`MNT_IGNORE_OWNERSHIP`, which shows
  every account as the owner). `acl_get_fd_np`, on the walk's own `O_SEARCH` handle (the folder is never opened
  again), with `ENOENT` means no ACL; any other failure, `EBADF` and `EACCES` included, refuses. Each entry's tag, permission set and qualifier must read; an allow entry that grants a
  write-like right to anyone but the folder's owner refuses, and a deny entry, which only takes rights away, is
  accepted (lead ruling 1, 2026-12-05). Inherited entries are checked as direct ones.
- Any other platform, a C library or symbol that won't load, or a failed `fstatfs`, refuses.

A finding's message is fixed (`describe`): it names the reason and its fix and at most an errno's symbolic
name, never a host path or the OS's text; a folder above the anchor is named only as such.
"""

from __future__ import annotations

import contextlib
import ctypes
import errno
import functools
import os
import platform
import stat
import struct
import sys
from collections import deque
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Any

__all__ = [
    "ANCESTRY_UNPROTECTED",
    "MAX_LINK_HOPS",
    "Above",
    "Breach",
    "Held",
    "LeafRules",
    "MountUnknown",
    "check",
    "check_child",
    "check_leaf",
    "describe",
    "make_folder",
    "mount_of",
    "mutating",
    "open_folder",
    "protected",
    "same_mount",
    "statx_mount",
]

ANCESTRY_UNPROTECTED = "storage.ancestry_unprotected"

MAX_LINK_HOPS = 40
"""Linux's own `MAXSYMLINKS`: the most links one path lookup follows before it fails with `ELOOP`."""

MOVED = "was moved or replaced while it was held"
OWNED = "is owned by another user; give it to this user or to root"
SHARED = (
    "is writable by group or others without the sticky bit; remove group and other write from the project "
    "folder and its parents"
)
STICKY = "has the sticky bit, but the folder held in it isn't this user's or root's"
WRITTEN_SHARED = (
    "is writable by group or others and is the folder written in; remove group and other write from it"
)
ACL_GRANTS = (
    "has an access-control list entry that grants another user or a group write access; remove that entry"
)
ACL_UNREADABLE = (
    "has an access-control list entry that can't be read, so its grants can't be checked; remove the "
    "access-control list"
)
ACL_UNCHECKED = "has an access-control list that can't be checked on this platform"
FS_UNLISTED = (
    "is on a file system that isn't listed (an unlisted file system, overlayfs included), so the absence of an "
    "access-control list can't be established; use a folder on a local ext4, XFS, Btrfs, tmpfs, APFS or HFS+ "
    "file system"
)
OWNERS_IGNORED = (
    "is on a file system mounted to ignore ownership, so every account counts as its owner; mount it without "
    "noowners, or use a folder on another volume"
)
# Leaves (bhn-gqey.5): the rules an existing entry meets before storage reads, replaces, removes, renames, links
# or locks it.
ACL_ANY = "has an access-control list entry that grants another user or a group access; remove that entry"
LEAF_SHARED = "is writable by group or others; remove group and other write from it"
LEAF_PRIVATE = "may be read or written by group or others; remove every group and other permission from it"
LEAF_LINKED = "has more than one hard link; remove its other names"
LEAF_KIND = "is a link, FIFO, device or socket, or not the kind of entry expected there; remove it"
_LEAF_REASONS = frozenset({LEAF_SHARED, LEAF_PRIVATE, LEAF_LINKED, LEAF_KIND})
MOUNT_UNCHECKED = (
    "is on a mount this system can't identify (statx with STATX_MNT_ID, Linux 5.8 or later, is needed), so a "
    "mount placed below it can't be ruled out"
)
MOUNT_CROSSED = (
    "is on another mount or device than the folder that holds it; storage acts only within one mount"
)
UNSAFE_OPEN_DARWIN = (
    "is a file below a folder another local user could change, and macOS has no open that refuses a FIFO or "
    "device; remove group and other write, and any access-control list grant, from the folders above it"
)
PROC_MISSING = (
    "is a file below a folder another local user could change, and /proc isn't mounted, so the checked file "
    "can't be reopened safely; mount /proc, or run benchhand inside its container"
)

_FOLDER_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
# The walk's open of each folder it passes: search-only where the platform has the flag (Linux `O_PATH`, macOS
# `O_SEARCH`), so a folder the user can search but not read is still reached and checked, never skipped; plain
# `O_RDONLY` elsewhere, where such a folder fails the open and the walk raises its `OSError`.
_SEARCH_ONLY = getattr(os, "O_PATH", 0) or getattr(os, "O_SEARCH", 0)
_WALK_FLAGS = (_SEARCH_ONLY or os.O_RDONLY) | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
# What a no-follow open of a folder part that is a link gives: ELOOP (Linux, macOS), EMLINK (FreeBSD), ENOTDIR.
_LINK_ERRNOS = frozenset({errno.ELOOP, errno.EMLINK, errno.ENOTDIR})
_GROUP_OR_OTHER_WRITE = stat.S_IWGRP | stat.S_IWOTH
_NEW_FOLDER = 0o755  # a folder `make_folder` makes; the umask may narrow it, never widen it


class Breach(Exception):
    """A refusal that unwinds to the public call, which returns it as its finding: the parts below the anchor of
    the folder refused (none for one above it), the fixed reason and at most an errno's name. `code` is None for
    `storage.path_refused`, `ANCESTRY_UNPROTECTED` for an unprotected folder. `recovery` and `cleanup` start
    unset; `storage.paths` sets them on its own breaches: with `recovery`, a `storage.path_refused` finding gives the
    operator's recovery from a folder a refused creation left, and `cleanup` is the errno name of a cleanup after the
    breach that failed, empty when the error has none."""

    def __init__(
        self,
        parts: tuple[str, ...],
        why: str,
        errno_name: str | None = None,
        *,
        code: str | None = None,
        above: bool = False,
    ) -> None:
        super().__init__(why)
        self.parts = parts
        self.why = why
        self.errno_name = errno_name
        self.code = code
        self.above = above
        self.recovery = False
        self.cleanup: str | None = None


def describe(breach: Breach, anchor: str) -> str:
    """The fixed message of an ancestry refusal, `anchor` naming the anchor folder ("project folder")."""
    if breach.above:
        where = f"A folder above the {anchor}"
    elif breach.parts:
        where = "A storage entry" if breach.why in _LEAF_REASONS else "A storage folder"
    else:
        where = f"The {anchor}"
    suffix = f" ({breach.errno_name})" if breach.errno_name else ""
    return f"{where} {breach.why}, so storage changed nothing below it{suffix}."


@dataclass(frozen=True)
class Held:
    """Folders held open from `/` down: `fds[i + 1]` is `names[i]` in `fds[i]`, `fds[anchor]` the anchor (the
    project folder or the state directory; `len(fds)` when every folder lies above it). `lookup` is the first
    folder the walk from `/` looked in that wasn't protected, refused by every mutation. A `Held` owns nothing;
    the walk or the chain that opened its descriptors closes them."""

    fds: tuple[int, ...]
    names: tuple[str, ...]
    anchor: int
    lookup: Breach | None = field(default=None, compare=False)

    @property
    def fd(self) -> int:
        return self.fds[-1]

    def below(self, fds: tuple[int, ...], names: tuple[str, ...]) -> Held:
        """This chain with `fds`, the folders `names`, held below its last folder."""
        return Held((*self.fds, *fds), (*self.names, *names), self.anchor, self.lookup)

    def above(self) -> Above:
        """The folders above this chain's last one, which becomes an anchor."""
        return Above(self.fds[:-1], self.names, self.lookup)

    def close(self) -> None:
        """Close every descriptor: only for the owner of all of them, the walk's caller."""
        for fd in reversed(self.fds):
            _close(fd)


@dataclass(frozen=True)
class Above:
    """The folders held from `/` down to an anchor's parent; `names[-1]` is the anchor's name in it."""

    fds: tuple[int, ...]
    names: tuple[str, ...]
    lookup: Breach | None = field(default=None, compare=False)

    def join(self, fds: tuple[int, ...], names: tuple[str, ...]) -> Held:
        """The whole chain, with `fds[0]` the anchor and `names` the folders held below it."""
        return Held((*self.fds, *fds), (*self.names, *names), len(self.fds), self.lookup)

    def dup(self) -> Above:
        """A copy whose descriptors are its own, for a root that outlives its anchor."""
        fds: list[int] = []
        try:
            for fd in self.fds:
                fds.append(os.dup(fd))
        except BaseException:
            for fd in fds:
                _close(fd)
            raise
        return Above(tuple(fds), self.names, self.lookup)

    def close(self) -> None:
        for fd in reversed(self.fds):
            _close(fd)


def _close(fd: int) -> None:
    with contextlib.suppress(OSError):
        os.close(fd)


def _errno_name(code: int | None) -> str | None:
    return errno.errorcode.get(code or 0)


# --- the choke point ----------------------------------------------------------------------------------------


@contextlib.contextmanager
def mutating(*chains: Held) -> Iterator[None]:
    """Check every chain (`check`) before the block runs; a breach raises and the block doesn't run. A rename or
    a link passes both folders' chains."""
    if not chains:
        raise ValueError("a mutation names the chain of each folder it changes")
    for chain in chains:
        check(chain)
    yield


def check(chain: Held) -> None:
    """A `Breach` unless every folder of `chain`, from `/` down, is protected and still placed: its `fstat`, its
    ACL, then the next folder's name in it, in that order, so each entry is trusted only once its folder is."""
    if chain.lookup is not None:
        raise chain.lookup
    found = [os.fstat(fd) for fd in chain.fds]
    for index, fd in enumerate(chain.fds):
        below = found[index + 1] if index + 1 < len(found) else None
        refused = _protection(fd, found[index], None if below is None else below.st_uid)
        if refused is not None:
            raise _breach(chain, index, *refused)
        if below is not None:
            _placed(chain, index, below)


def check_child(chain: Held, fd: int, name: str) -> Held:
    """The guarded walk of an EXISTING child (PR #207 round 5): `chain` with the entry `name`, held as `fd` (a folder
    or a file, opened without following a link), below its last folder, after `check` of the whole of it: every
    folder from `/` down, then the child's own owner, mode, ACL and mount, and that `name` in its folder still gives
    `fd`, by device and inode. Every route that reads, replays, installs from, unlinks in or prunes a child that it
    didn't just make calls this on the child, and on each folder and file nested in it, before any byte of it is
    read, installed or unlinked: a child another local user could change raises `Breach` with
    `ANCESTRY_UNPROTECTED` and is never skipped. The chain borrows `fd`; the caller closes it."""
    child = chain.below((fd,), (name,))
    check(child)
    return child


def _breach(chain: Held, index: int, why: str, errno_name: str | None) -> Breach:
    above = index < chain.anchor
    parts = () if above else chain.names[chain.anchor : index]
    return Breach(parts, why, errno_name, code=ANCESTRY_UNPROTECTED, above=above)


def _placed(chain: Held, index: int, below: os.stat_result) -> None:
    """A breach unless the name of the folder held below `index` still gives it, by device and inode."""
    try:
        placed: os.stat_result | None = os.stat(
            chain.names[index], dir_fd=chain.fds[index], follow_symlinks=False
        )
    except FileNotFoundError:
        placed = None
    if placed is None or (placed.st_dev, placed.st_ino) != (below.st_dev, below.st_ino):
        above = index + 1 < chain.anchor
        raise Breach(() if above else chain.names[chain.anchor : index + 1], MOVED, above=above)


def _protection(fd: int, found: os.stat_result, next_owner: int | None) -> tuple[str, str | None] | None:
    """Why the folder held as `fd`, `found` its `fstat`, isn't protected, with an errno name; None if it is.
    `next_owner` is the owner of the entry held or looked up in it, None for the folder written in."""
    why = _mode_reason(found, next_owner)
    if why is not None:
        return (why, None)
    return _acl_reason(fd, found)


def _mode_reason(found: os.stat_result, next_owner: int | None) -> str | None:
    trusted = (os.geteuid(), 0)
    if found.st_uid not in trusted:
        return OWNED
    if not found.st_mode & _GROUP_OR_OTHER_WRITE:
        return None
    if not found.st_mode & stat.S_ISVTX:
        return SHARED
    if next_owner is None:
        return WRITTEN_SHARED
    return None if next_owner in trusted else STICKY


def _platform() -> str:
    return sys.platform


def _acl_reason(fd: int, found: os.stat_result) -> tuple[str, str | None] | None:
    system = _platform()
    if system == "linux":
        return _linux_acl(fd, found)
    if system == "darwin":
        return _darwin_acl(fd, found)
    return (ACL_UNCHECKED, None)


# --- the walk from `/` --------------------------------------------------------------------------------------


def open_folder(path: str | os.PathLike[str], make: Callable[[Held, str], None] | None = None) -> Held:
    """The folder at `path`, made absolute against the working folder, reached from `/` without following a
    link at any part (links are resolved by the walk itself). With `make`, an absent part is made by
    `make(chain, name)`, `chain` the folders held so far, and opened again. The caller owns and closes every
    descriptor (`Held.close`). A part that can't be opened raises its `OSError`.

    Every folder above the last is held search-only where the platform allows it (`_WALK_FLAGS`): its mode,
    owner, mount and ACL are checked through that handle like any other (`check`), so a folder the user can
    search but not read is reached and checked, never skipped. The last folder is opened again for reading
    through its own handle, as `.`, so it stays the folder the walk checked; one that can't be read raises that
    open's `OSError`."""
    walk = _Walk(make)
    try:
        walk.follow(os.path.join(os.getcwd(), os.fspath(path)))
        walk.readable()
    except BaseException:
        walk.close()
        raise
    return walk.held(len(walk.fds) - 1)


def make_folder(chain: Held, name: str) -> None:
    """`open_folder`'s `make` for a plain folder: `name` made in the chain's last folder, mode 0755 narrowed by
    the umask, after the choke point; one that exists already is kept."""
    with mutating(chain):
        try:
            os.mkdir(name, _NEW_FOLDER, dir_fd=chain.fd)
        except FileExistsError:
            pass  # made by another call since the walk looked; the walk opens it next


class _Walk:
    def __init__(self, make: Callable[[Held, str], None] | None) -> None:
        self.make = make
        self.fds: list[int] = []
        self.names: list[str] = []
        self.lookup: Breach | None = None
        self.hops = 0

    def held(self, anchor: int) -> Held:
        return Held(tuple(self.fds), tuple(self.names), anchor, self.lookup)

    def close(self) -> None:
        for fd in reversed(self.fds):
            _close(fd)

    def follow(self, path: str) -> None:
        self.fds.append(os.open("/", _WALK_FLAGS))
        pending = deque(path.split("/"))
        while pending:
            part = pending.popleft()
            if part in ("", "."):
                continue
            if part == "..":
                self._up()
                continue
            target = self._step(part)
            if target is not None:
                self._link(target, pending)

    def readable(self) -> None:
        """Replace the last held folder's search-only handle by one opened for reading through it, as `.`."""
        if not _SEARCH_ONLY:
            return
        fd = os.open(".", _FOLDER_FLAGS, dir_fd=self.fds[-1])
        _close(self.fds[-1])
        self.fds[-1] = fd

    def _up(self) -> None:
        """`..`: the held folder's own parent, the one below it on the stack; `/` stays `/`."""
        if len(self.fds) > 1:
            _close(self.fds.pop())
            self.names.pop()

    def _link(self, target: str, pending: deque[str]) -> None:
        self.hops += 1
        if self.hops > MAX_LINK_HOPS:
            raise OSError(errno.ELOOP, "too many levels of symbolic links")
        if target.startswith("/"):
            while len(self.fds) > 1:
                self._up()
        pending.extendleft(reversed(target.split("/")))

    def _step(self, part: str) -> str | None:
        """Enter `part` of the last held folder; for a link there, give its target instead."""
        parent = self.fds[-1]
        try:
            fd = self._open(parent, part)
        except OSError as error:
            if error.errno not in _LINK_ERRNOS:
                raise
            found = os.stat(part, dir_fd=parent, follow_symlinks=False)
            if not stat.S_ISLNK(found.st_mode):
                raise
            self._looked_in(found.st_uid)
            return os.readlink(part, dir_fd=parent)
        try:
            self._looked_in(os.fstat(fd).st_uid)
        except BaseException:
            _close(fd)
            raise
        self.fds.append(fd)
        self.names.append(part)
        return None

    def _open(self, parent: int, part: str) -> int:
        try:
            return os.open(part, _WALK_FLAGS, dir_fd=parent)
        except FileNotFoundError:
            if self.make is None:
                raise
        self.make(self.held(len(self.fds)), part)
        return os.open(part, _WALK_FLAGS, dir_fd=parent)

    def _looked_in(self, owner: int) -> None:
        """Record the last held folder if it isn't protected, `owner` owning the entry just found in it."""
        if self.lookup is not None:
            return
        fd = self.fds[-1]
        refused = _protection(fd, os.fstat(fd), owner)
        if refused is not None:
            self.lookup = Breach((), *refused, code=ANCESTRY_UNPROTECTED, above=True)


# --- Linux: the file-system type and the ACL xattrs -----------------------------------------------------------

# ext2/3/4, XFS, Btrfs and tmpfs: local file systems whose only ACL model is POSIX ACLs.
_LINUX_LISTED = frozenset({0xEF53, 0x58465342, 0x9123683E, 0x01021994})
_POSIX_ACLS = ("system.posix_acl_access", "system.posix_acl_default")
_NFS4_ACL = "system.nfs4_acl"
# Proven absence, per name. A POSIX ACL name is absent only on `ENODATA`: `ENOTSUP` or `EOPNOTSUPP` there means
# the query is unavailable (ACLs off at mount, a kernel without them), which refuses. The NFSv4 name has no
# handler on a listed file system, whose only ACL model is POSIX ACLs, so `ENOTSUP` proves its namespace absent.
_POSIX_ABSENT = frozenset({errno.ENODATA})
_NFS4_ABSENT = frozenset({errno.ENODATA, errno.ENOTSUP, errno.EOPNOTSUPP})
_STATFS_BYTES = 512  # more than any `struct statfs`; `f_type` is its first field, a `long`
_ACL_VERSION = 2
_USER_OBJ, _USER, _GROUP_OBJ, _GROUP, _MASK, _OTHER = 0x01, 0x02, 0x04, 0x08, 0x10, 0x20
_TAGS = frozenset({_USER_OBJ, _USER, _GROUP_OBJ, _GROUP, _MASK, _OTHER})
_ONCE = (_USER_OBJ, _GROUP_OBJ, _OTHER)  # a valid POSIX ACL holds each exactly once
_ACL_WRITE = 0x02
_ACL_PERMS = 0o7  # read, write and execute: the only bits an entry's permission field holds
_ACL_UNDEFINED_ID = 0xFFFFFFFF  # the id of an unnamed entry (USER_OBJ, GROUP_OBJ, MASK, OTHER)
_ACL_MAX_BYTES = 65536  # XATTR_SIZE_MAX


@functools.cache
def _libc() -> ctypes.CDLL | None:
    try:
        return ctypes.CDLL(None, use_errno=True)
    except OSError:
        return None


def _linux_fs_type(fd: int) -> int | str:
    """The file-system magic of the folder held as `fd`, by `fstatfs`, or the errno name of a call that failed
    or isn't there."""
    libc = _libc()
    function = getattr(libc, "fstatfs", None) if libc is not None else None
    if function is None:
        return "ENOSYS"
    buffer = ctypes.create_string_buffer(_STATFS_BYTES)
    ctypes.set_errno(0)
    if function(ctypes.c_int(fd), buffer) != 0:
        return _errno_name(ctypes.get_errno()) or "EIO"
    return ctypes.c_ulong.from_buffer(buffer).value & 0xFFFFFFFF


def _linux_acl(fd: int, found: os.stat_result, *, any_grant: bool = False) -> tuple[str, str | None] | None:
    """Why the entry held as `fd` fails the ACL rule: a write-like grant to anyone but its owner, or with
    `any_grant` (state files and fences) a grant of any access at all."""
    kind = _linux_fs_type(fd)
    if isinstance(kind, str):
        return (ACL_UNCHECKED, kind)
    if kind not in _LINUX_LISTED:
        return (FS_UNLISTED, None)
    target = _proc_target(fd, found)
    if isinstance(target, tuple):
        return target
    for name in (*_POSIX_ACLS, _NFS4_ACL):
        try:
            value = os.getxattr(target, name)
        except OSError as error:
            if error.errno in (_NFS4_ABSENT if name == _NFS4_ACL else _POSIX_ABSENT):
                continue
            return (ACL_UNCHECKED, _errno_name(error.errno))
        why = _xattr_reason(name, value, found, any_grant=any_grant)
        if why is not None:
            return (why, None)
    return None


def _xattr_reason(name: str, value: bytes, found: os.stat_result, *, any_grant: bool) -> str | None:
    if name == _NFS4_ACL:
        return ACL_UNREADABLE
    if name == _POSIX_ACLS[1] and not stat.S_ISDIR(found.st_mode):
        return ACL_UNREADABLE  # the kernel keeps a default ACL on folders only
    return _posix_acl(value, found.st_uid, any_grant=any_grant)


def _proc_target(fd: int, found: os.stat_result) -> str | tuple[str, str | None]:
    """The path the ACL xattrs of the folder held as `fd` are read through: its `/proc/self/fd` magic link, as a
    search-only (`O_PATH`) handle can't be read with `fgetxattr` (`EBADF`). `getxattr` follows that link, which
    gives the very inode the handle holds, not a path lookup; `lgetxattr` would read the link itself. The link must
    stat as `found`, by device and inode, else the query refuses: no `/proc`, or a `/proc` that isn't the kernel's,
    never counts as no ACL."""
    target = f"/proc/self/fd/{fd}"
    try:
        linked = os.stat(target)
    except OSError as error:
        return (ACL_UNCHECKED, _errno_name(error.errno) or "EIO")
    if (linked.st_dev, linked.st_ino) != (found.st_dev, found.st_ino):
        return (ACL_UNCHECKED, None)
    return target


def _posix_acl(value: bytes, owner: int, *, any_grant: bool = False) -> str | None:
    """Why the POSIX ACL xattr `value` refuses: it doesn't parse as a whole ACL (`_posix_shape`), or an entry other
    than the owner's grants write (with `any_grant`, any access at all). The mask isn't trusted to cancel a
    grant."""
    entries = _posix_shape(value)
    if entries is None:
        return ACL_UNREADABLE
    granted = _ACL_PERMS if any_grant else _ACL_WRITE
    for tag, perm, ident in entries:
        if perm & granted and tag not in (_USER_OBJ, _MASK) and not (tag == _USER and ident == owner):
            return ACL_ANY if any_grant else ACL_GRANTS
    return None


def _posix_shape(value: bytes) -> list[tuple[int, int, int]] | None:
    """The entries of `value`, None unless it is a whole POSIX ACL as the kernel stores one: version 2, a size of
    the header and whole 8-byte entries, known tags, permission bits within `0o7`, the owner, owning-group and other
    entries exactly once each, at most one mask, and a mask whenever a named user or group entry is present. A
    header with no entries is no ACL the kernel writes, so it refuses."""
    if len(value) < 4 or (len(value) - 4) % 8:
        return None
    if struct.unpack_from("<I", value)[0] != _ACL_VERSION:
        return None
    entries = list(struct.iter_unpack("<HHI", value[4:]))
    if any(perm & ~_ACL_PERMS for _tag, perm, _ident in entries):
        return None
    tags = [tag for tag, _perm, _ident in entries]
    if any(tag not in _TAGS for tag in tags) or any(tags.count(tag) != 1 for tag in _ONCE):
        return None
    named = _USER in tags or _GROUP in tags
    if tags.count(_MASK) > 1 or (named and _MASK not in tags):
        return None
    if not _posix_ordered(entries):
        return None
    return entries


def _posix_ordered(entries: list[tuple[int, int, int]]) -> bool:
    """The kernel's own `posix_acl_valid` order (fs/posix_acl.c): tags in `USER_OBJ, USER*, GROUP_OBJ, GROUP*,
    [MASK], OTHER` order, at least three entries and at most `_ACL_MAX_BYTES`, an unnamed entry carrying the
    undefined id and a named one never, and the named ids of a tag strictly ascending, so never repeated."""
    if len(entries) < len(_ONCE) or 4 + 8 * len(entries) > _ACL_MAX_BYTES:
        return False
    previous: tuple[int, int] | None = None
    for tag, _perm, ident in entries:
        named = tag in (_USER, _GROUP)
        if named == (ident == _ACL_UNDEFINED_ID):
            return False
        key = (tag, ident if named else 0)
        if previous is not None and key <= previous:
            return False
        previous = key
    return True


# --- macOS: libSystem's ACL calls, through ctypes -------------------------------------------------------------

_DARWIN_LISTED = frozenset({b"apfs", b"hfs"})
_MNT_LOCAL = 0x00001000
# `noowners`: every file shows the effective user as its owner, so owner-only modes keep no other account out.
_MNT_IGNORE_OWNERSHIP = 0x00200000
_ACL_TYPE_EXTENDED = 0x00000100
_ACL_FIRST_ENTRY, _ACL_NEXT_ENTRY = 0, -1
_ACL_EXTENDED_ALLOW, _ACL_EXTENDED_DENY = 1, 2
_ACL_MAX_ENTRIES = 128  # sys/acl.h
_ID_TYPE_UID = 0
# ACL_WRITE_DATA/ADD_FILE, ACL_DELETE, ACL_APPEND_DATA/ADD_SUBDIRECTORY, ACL_DELETE_CHILD, ACL_WRITE_ATTRIBUTES,
# ACL_WRITE_EXTATTRIBUTES, ACL_WRITE_SECURITY, ACL_CHANGE_OWNER
_DARWIN_WRITES = (1 << 2, 1 << 4, 1 << 5, 1 << 6, 1 << 8, 1 << 10, 1 << 12, 1 << 13)


class _DarwinStatfs(ctypes.Structure):
    """macOS's `struct statfs` with 64-bit inodes."""

    _fields_ = [
        ("f_bsize", ctypes.c_uint32),
        ("f_iosize", ctypes.c_int32),
        ("f_blocks", ctypes.c_uint64),
        ("f_bfree", ctypes.c_uint64),
        ("f_bavail", ctypes.c_uint64),
        ("f_files", ctypes.c_uint64),
        ("f_ffree", ctypes.c_uint64),
        ("f_fsid", ctypes.c_int32 * 2),
        ("f_owner", ctypes.c_uint32),
        ("f_type", ctypes.c_uint32),
        ("f_flags", ctypes.c_uint32),
        ("f_fssubtype", ctypes.c_uint32),
        ("f_fstypename", ctypes.c_char * 16),
        ("f_mntonname", ctypes.c_char * 1024),
        ("f_mntfromname", ctypes.c_char * 1024),
        ("f_flags_ext", ctypes.c_uint32),
        ("f_reserved", ctypes.c_uint32 * 7),
    ]


@dataclass(frozen=True)
class _LibSystem:
    """The libSystem calls the macOS probe makes: the seam a test replaces through `_darwin`."""

    fstatfs: Callable[..., int]
    acl_get_fd_np: Callable[..., int | None]
    acl_get_entry: Callable[..., int]
    acl_get_tag_type: Callable[..., int]
    acl_get_permset: Callable[..., int]
    acl_get_perm_np: Callable[..., int]
    acl_get_qualifier: Callable[..., int | None]
    mbr_uuid_to_id: Callable[..., int]
    acl_free: Callable[..., int]


def _typed(library: ctypes.CDLL, name: str, result: Any, *arguments: Any) -> Any:
    function = library[name]
    function.restype = result
    function.argtypes = list(arguments)
    return function


@functools.cache
def _darwin() -> _LibSystem | None:
    """libSystem's calls, typed; None where it or any call is absent, and the probe then refuses."""
    try:
        library = ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True)
        fstatfs = "fstatfs$INODE64" if platform.machine() == "x86_64" else "fstatfs"
        pointer, integer = ctypes.c_void_p, ctypes.c_int
        return _LibSystem(
            fstatfs=_typed(library, fstatfs, integer, integer, ctypes.POINTER(_DarwinStatfs)),
            acl_get_fd_np=_typed(library, "acl_get_fd_np", pointer, integer, integer),
            acl_get_entry=_typed(
                library, "acl_get_entry", integer, pointer, integer, ctypes.POINTER(pointer)
            ),
            acl_get_tag_type=_typed(library, "acl_get_tag_type", integer, pointer, ctypes.POINTER(integer)),
            acl_get_permset=_typed(library, "acl_get_permset", integer, pointer, ctypes.POINTER(pointer)),
            acl_get_perm_np=_typed(library, "acl_get_perm_np", integer, pointer, integer),
            acl_get_qualifier=_typed(library, "acl_get_qualifier", pointer, pointer),
            mbr_uuid_to_id=_typed(
                library,
                "mbr_uuid_to_id",
                integer,
                pointer,
                ctypes.POINTER(ctypes.c_uint32),
                ctypes.POINTER(integer),
            ),
            acl_free=_typed(library, "acl_free", integer, pointer),
        )
    except (OSError, AttributeError):
        return None


def _darwin_acl(fd: int, found: os.stat_result, *, any_grant: bool = False) -> tuple[str, str | None] | None:
    library = _darwin()
    if library is None:
        return (ACL_UNCHECKED, None)
    unlisted = _darwin_unlisted(library, fd)
    if unlisted is not None:
        return unlisted
    # The ACL is read through `fd`, the walk's own handle (`O_SEARCH` on a folder that can only be searched):
    # `acl_get_fd_np` needs no read access, and the folder is never opened again, by path or otherwise.
    return _darwin_extended(library, fd, found, any_grant=any_grant)


def _darwin_extended(
    library: _LibSystem, fd: int, found: os.stat_result, *, any_grant: bool = False
) -> tuple[str, str | None] | None:
    ctypes.set_errno(0)
    acl = library.acl_get_fd_np(fd, _ACL_TYPE_EXTENDED)
    if not acl:
        code = ctypes.get_errno()
        return None if code == errno.ENOENT else (ACL_UNCHECKED, _errno_name(code) or "EIO")
    try:
        why = _darwin_entries(library, acl, found.st_uid, any_grant=any_grant)
    finally:
        library.acl_free(acl)
    return None if why is None else (why, None)


def _darwin_unlisted(library: _LibSystem, fd: int) -> tuple[str, str | None] | None:
    info = _DarwinStatfs()
    ctypes.set_errno(0)
    if library.fstatfs(fd, ctypes.pointer(info)) != 0:
        return (ACL_UNCHECKED, _errno_name(ctypes.get_errno()) or "EIO")
    if info.f_fstypename not in _DARWIN_LISTED or not info.f_flags & _MNT_LOCAL:
        return (FS_UNLISTED, None)
    if info.f_flags & _MNT_IGNORE_OWNERSHIP:
        return (OWNERS_IGNORED, None)
    return None


def _darwin_entries(library: _LibSystem, acl: int, owner: int, *, any_grant: bool = False) -> str | None:
    """Why the ACL `acl` refuses, entry by entry; `acl_get_entry`'s `EINVAL` past the last entry ends it. A
    repeated (tag, id type, id) refuses: no ACL the system writes holds one, and its meaning would rest on order."""
    entry = ctypes.c_void_p()
    which = _ACL_FIRST_ENTRY
    seen: set[tuple[int, int, int]] = set()
    for _ in range(_ACL_MAX_ENTRIES + 1):
        ctypes.set_errno(0)
        if library.acl_get_entry(acl, which, ctypes.pointer(entry)) != 0:
            return None if ctypes.get_errno() == errno.EINVAL else ACL_UNREADABLE
        which = _ACL_NEXT_ENTRY
        why = _darwin_entry(library, entry, owner, seen, any_grant=any_grant)
        if why is not None:
            return why
    return ACL_UNREADABLE


def _darwin_entry(
    library: _LibSystem,
    entry: ctypes.c_void_p,
    owner: int,
    seen: set[tuple[int, int, int]],
    *,
    any_grant: bool = False,
) -> str | None:
    tag = ctypes.c_int()
    permset = ctypes.c_void_p()
    if library.acl_get_tag_type(entry, ctypes.pointer(tag)) != 0:
        return ACL_UNREADABLE
    if tag.value not in (_ACL_EXTENDED_ALLOW, _ACL_EXTENDED_DENY):
        return ACL_UNREADABLE
    if library.acl_get_permset(entry, ctypes.pointer(permset)) != 0:
        return ACL_UNREADABLE
    principal = _darwin_principal(library, entry)
    if principal is None or (tag.value, *principal) in seen:
        return ACL_UNREADABLE
    seen.add((tag.value, *principal))
    if tag.value == _ACL_EXTENDED_DENY:
        return None
    if any_grant and principal != (_ID_TYPE_UID, owner):
        return ACL_ANY
    return _darwin_grants(library, permset, principal == (_ID_TYPE_UID, owner))


def _darwin_principal(library: _LibSystem, entry: ctypes.c_void_p) -> tuple[int, int] | None:
    """The entry's qualifier as (id type, id), None if it can't be read."""
    qualifier = library.acl_get_qualifier(entry)
    if not qualifier:
        return None
    try:
        ident = ctypes.c_uint32()
        kind = ctypes.c_int()
        if library.mbr_uuid_to_id(qualifier, ctypes.pointer(ident), ctypes.pointer(kind)) != 0:
            return None
        return (kind.value, ident.value)
    finally:
        library.acl_free(qualifier)


def _darwin_grants(library: _LibSystem, permset: ctypes.c_void_p, owner: bool) -> str | None:
    for permission in _DARWIN_WRITES:
        held = library.acl_get_perm_np(permset, permission)
        if held < 0:
            return ACL_UNREADABLE
        if held and not owner:
            return ACL_GRANTS
    return None


# --- leaves and mounts (bhn-gqey.5) -------------------------------------------------------------------------

STATX_MNT_ID = 0x00001000  # include/uapi/linux/stat.h
AT_EMPTY_PATH = 0x1000  # include/uapi/linux/fcntl.h


class _StatxTimestamp(ctypes.Structure):
    _fields_ = [("tv_sec", ctypes.c_int64), ("tv_nsec", ctypes.c_uint32), ("_reserved", ctypes.c_int32)]


class _Statx(ctypes.Structure):
    """Linux's `struct statx`, the whole uapi layout (include/uapi/linux/stat.h): 256 bytes, `stx_mnt_id` at
    `0x90`. tests/storage/test_entries.py pins its size and offsets."""

    _fields_ = [
        ("stx_mask", ctypes.c_uint32),
        ("stx_blksize", ctypes.c_uint32),
        ("stx_attributes", ctypes.c_uint64),
        ("stx_nlink", ctypes.c_uint32),
        ("stx_uid", ctypes.c_uint32),
        ("stx_gid", ctypes.c_uint32),
        ("stx_mode", ctypes.c_uint16),
        ("_spare0", ctypes.c_uint16),
        ("stx_ino", ctypes.c_uint64),
        ("stx_size", ctypes.c_uint64),
        ("stx_blocks", ctypes.c_uint64),
        ("stx_attributes_mask", ctypes.c_uint64),
        ("stx_atime", _StatxTimestamp),
        ("stx_btime", _StatxTimestamp),
        ("stx_ctime", _StatxTimestamp),
        ("stx_mtime", _StatxTimestamp),
        ("stx_rdev_major", ctypes.c_uint32),
        ("stx_rdev_minor", ctypes.c_uint32),
        ("stx_dev_major", ctypes.c_uint32),
        ("stx_dev_minor", ctypes.c_uint32),
        ("stx_mnt_id", ctypes.c_uint64),
        ("stx_dio_mem_align", ctypes.c_uint32),
        ("stx_dio_offset_align", ctypes.c_uint32),
        ("_spare3", ctypes.c_uint64 * 12),
    ]


class MountUnknown(Exception):
    """The mount of a descriptor can't be identified: `errno_name` is the failed call's errno name, or None."""

    def __init__(self, errno_name: str | None) -> None:
        super().__init__(errno_name)
        self.errno_name = errno_name


def _statx_libc() -> Any:
    """The C library `statx` is looked up in: the seam T-C5sym replaces with one that lacks it."""
    return _libc()


def statx_mount(fd: int) -> int:
    """The mount id of the file held as `fd` (any type, an `O_PATH` handle included): `statx(fd, "",
    AT_EMPTY_PATH, STATX_MNT_ID)` through ctypes, the call the project's Python floor (3.12) has no wrapper for.
    `MountUnknown` when the C library has no `statx`, the call fails, or the kernel doesn't return the mount id
    (before Linux 5.8): no check is possible, so it never counts as the same mount."""
    libc = _statx_libc()
    function = getattr(libc, "statx", None) if libc is not None else None
    if function is None:
        raise MountUnknown("ENOSYS")
    found = _Statx()
    ctypes.set_errno(0)
    if function(
        ctypes.c_int(fd), b"", ctypes.c_int(AT_EMPTY_PATH), ctypes.c_uint(STATX_MNT_ID), ctypes.byref(found)
    ):
        raise MountUnknown(_errno_name(ctypes.get_errno()) or "EIO")
    if not found.stx_mask & STATX_MNT_ID:
        raise MountUnknown(None)
    return int(found.stx_mnt_id)


def _darwin_mount(fd: int) -> tuple[int, int, bytes]:
    """The mount of the file held as `fd` on macOS: `fstatfs`'s `f_fsid` words and `f_mntonname`."""
    library = _darwin()
    if library is None:
        raise MountUnknown(None)
    info = _DarwinStatfs()
    ctypes.set_errno(0)
    if library.fstatfs(fd, ctypes.pointer(info)) != 0:
        raise MountUnknown(_errno_name(ctypes.get_errno()) or "EIO")
    return (int(info.f_fsid[0]), int(info.f_fsid[1]), bytes(info.f_mntonname))


def mount_of(fd: int) -> object:
    """The mount instance of the file held as `fd`, comparable for equality; `MountUnknown` where it can't be
    told (any platform but Linux and macOS included)."""
    system = _platform()
    if system == "linux":
        return statx_mount(fd)
    if system == "darwin":
        return _darwin_mount(fd)
    raise MountUnknown(None)


def same_mount(
    parent_fd: int, parent: os.stat_result, fd: int, found: os.stat_result
) -> tuple[str, str | None] | None:
    """Why the entry held as `fd` isn't on its folder's mount, None if it is. `st_dev` is compared as well as the
    mount: a Btrfs subvolume shares the mount and has its own device, and a same-device bind mount is the
    reverse."""
    if parent.st_dev != found.st_dev:
        return (MOUNT_CROSSED, None)
    try:
        above, here = mount_of(parent_fd), mount_of(fd)
    except MountUnknown as unknown:
        return (MOUNT_UNCHECKED, unknown.errno_name)
    return None if above == here else (MOUNT_CROSSED, None)


def protected(chain: Held) -> bool:
    """Whether `check` passes on `chain`, without raising: the readers' test of the folder they read in."""
    try:
        check(chain)
    except Breach:
        return False
    return True


@dataclass(frozen=True)
class LeafRules:
    """What an existing leaf must meet. `owner_only`: owned by this user (root not accepted); `private`: no group
    or other bit at all, else no group or other write; `any_acl`: no ACL entry grants another principal any access,
    else none grants write; `single_link`: exactly one hard link (for files)."""

    owner_only: bool = False
    private: bool = False
    any_acl: bool = False
    single_link: bool = False


def check_leaf(
    chain: Held, fd: int, found: os.stat_result, rules: LeafRules
) -> tuple[str, str | None] | None:
    """Why the existing entry held as `fd`, `found` its `fstat`, in the last folder of `chain` fails the leaf
    rules, None if it passes: owner, mode, link count, file system and ACL, then its mount against the folder's.
    The caller has run `check(chain)` first."""
    why = _leaf_mode(found, rules)
    if why is not None:
        return (why, None)
    acl = _leaf_acl(fd, found, rules.any_acl)
    if acl is not None:
        return acl
    return same_mount(chain.fd, os.fstat(chain.fd), fd, found)


def _leaf_mode(found: os.stat_result, rules: LeafRules) -> str | None:
    if found.st_uid not in ((os.geteuid(),) if rules.owner_only else (os.geteuid(), 0)):
        return OWNED
    if rules.private and found.st_mode & 0o077:
        return LEAF_PRIVATE
    if found.st_mode & _GROUP_OR_OTHER_WRITE:
        return LEAF_SHARED
    if rules.single_link and not stat.S_ISDIR(found.st_mode) and found.st_nlink != 1:
        return LEAF_LINKED
    return None


def _leaf_acl(fd: int, found: os.stat_result, any_grant: bool) -> tuple[str, str | None] | None:
    system = _platform()
    if system == "linux":
        return _linux_acl(fd, found, any_grant=any_grant)
    if system == "darwin":
        return _darwin_acl(fd, found, any_grant=any_grant)
    return (ACL_UNCHECKED, None)
