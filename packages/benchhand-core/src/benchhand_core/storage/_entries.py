# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The existing-entry primitive (spec 003, FR-063; ADR-0025; bhn-gqey.5; CWE-367, CWE-59, CWE-732).

The one place that acquires, decides the absence of, reads, unlinks, renames, links or locks an existing entry
below a storage folder. `storage/paths.py` is its only importer (the inventory scanner, rule S-1).

An entry is acquired in a held folder (`acquire`) by one name, validated as exactly one component before any
call sees it, for a `Kind` (file, folder or either), a `Need` (what the caller will do, each bit separately)
and a `Trust`:

- `WRITER`: the folder's chain must pass `ancestry.check` first; the leaf must meet the leaf rules for its need
  (owner, mode, link count, ACL, file system, and the folder's mount by `st_dev` and mount id); absence is
  `ProvenAbsent`, the only absence a writer or recovery route may act on.
- `VIEW` and `CONTENT`: readers. A chain that isn't protected is allowed (Linux), the leaf is checked for type
  and is never followed as a link, and absence is `ViewAbsent`, which no writer API accepts. Neither may hold a
  mutating need: a change needs the writer checks, at construction and again at use.

On macOS, which has no open that refuses a FIFO or a device, a file below a folder that isn't protected is
refused before any open, whatever the trust (C6); folders are still acquired with `O_SEARCH|O_DIRECTORY`, which
is race-free for type. On Linux the leaf is held by an `O_PATH` handle, which opens no object, and read through a
reopen of its `/proc/self/fd` link, compared by identity and mount.

A wrong type, a moved name, an errno other than `ENOENT`, a leaf that fails its rules and a name that isn't one
component all raise `EntryRefused`, a `Breach`, so the public call returns it as its finding; none is absence
and none is damage. Every act (unlink, rename, link) runs inside `ancestry.mutating` of each folder it changes,
after a no-follow `stat` shows the name still gives the acquired inode.
"""

from __future__ import annotations

import contextlib
import enum
import fcntl
import io
import os
import stat
import sys
from collections.abc import Callable, Iterator
from dataclasses import dataclass

from benchhand_core.storage import ancestry, bundles

__all__ = [
    "MUTATING",
    "NAME_MAX",
    "Entry",
    "EntryRefused",
    "EntryTooLarge",
    "Grant",
    "Identity",
    "Kind",
    "Need",
    "ProvenAbsent",
    "Receipt",
    "Trust",
    "ViewAbsent",
    "acquire",
    "folder_identity",
    "require_proven",
    "validate_name",
]

NAME_MAX = 255

NAME_REFUSED = "is not a single file or folder name"
NEEDS_WRITER = "would be changed by a reader; a change needs the writer checks"
UNBOUND = "was proved for another folder, name or operation, so it doesn't authorize this one"
NOT_ABSENT = "was not proved absent by a writer's checked lookup"
TOO_LARGE = "is larger than its bound"
CLOSED = "its folder was closed"
UNGRANTED = "has no authorized destination; a held folder alone never authorizes a change"


class Kind(enum.Flag):
    FILE = enum.auto()
    FOLDER = enum.auto()


class Need(enum.Flag):
    """What the caller will do with the entry; each bit is authorized and checked separately."""

    READ = enum.auto()
    REMOVE = enum.auto()
    MOVE = enum.auto()
    REPLACE = enum.auto()
    LINK = enum.auto()
    LOCK = enum.auto()
    STATE = enum.auto()


MUTATING = Need.REMOVE | Need.MOVE | Need.REPLACE | Need.LINK | Need.LOCK | Need.STATE
_DESTINATION = Need.REPLACE | Need.MOVE  # the ops an absence or an entry is proved for when it is replaced

# Linux lookups: `O_PATH` opens no object, so a FIFO or device is never opened and a link gives a handle on itself.
_PATH_ANY = getattr(os, "O_PATH", 0) | os.O_NOFOLLOW | os.O_CLOEXEC
_PATH_FOLDER = getattr(os, "O_PATH", 0) | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_DIRECTORY
# macOS opens, after a no-follow `fstatat` showed a regular file or a folder below a protected folder.
_DARWIN_FILE = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
_DARWIN_FOLDER = getattr(os, "O_SEARCH", 0) | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
# Reopens of a held inode: through its `/proc/self/fd` link (which must be followed), or by name.
_PROC_READ = os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC
_PROC_WRITE = os.O_RDWR | os.O_NONBLOCK | os.O_CLOEXEC
_NAME_READ = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
_NAME_WRITE = os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC


class Trust(enum.Enum):
    WRITER = "writer"
    VIEW = "view"
    CONTENT = "content"


Identity = tuple[int, int, object]
"""(st_dev, st_ino, mount) of a held entry; the mount is None for a reader's acquisition."""


class EntryRefused(ancestry.Breach):
    """An operational refusal of an existing entry: never absence, never damage."""


class EntryTooLarge(EntryRefused):
    """A checked read past its bound: a refusal (C2), never damage."""


@dataclass(frozen=True)
class ProvenAbsent:
    """`ENOENT` at a writer's lookup, after the folder's chain passed `ancestry.check`: bound to the anchor, the
    folder, the name and the one op it was proved for."""

    anchor: Identity
    parent: Identity
    name: str
    op: Need
    parts: tuple[str, ...]


@dataclass(frozen=True)
class ViewAbsent:
    """Absence a reader saw. No writer API accepts it (`require_proven`)."""

    parts: tuple[str, ...]


@dataclass(frozen=True)
class Receipt:
    """A bounded, root-relative record of an acquired entry; it holds no descriptor."""

    anchor: Identity
    parent: Identity
    name: str
    op: Need
    kind: Kind
    identity: Identity
    parts: tuple[str, ...]


def require_proven(absence: object) -> ProvenAbsent:
    """`absence` if it is a writer's `ProvenAbsent`; `EntryRefused` for anything else, a `ViewAbsent` included."""
    if isinstance(absence, ProvenAbsent):
        return absence
    parts = getattr(absence, "parts", ())
    raise EntryRefused(tuple(parts), NOT_ABSENT)


def validate_name(name: object, parts: tuple[str, ...] = ()) -> str:
    """`name` if it is exactly one path component; `EntryRefused` (`storage.path_refused`) before any call sees
    it otherwise: not a `str`, empty, `.` or `..`, holding `/` or NUL, or longer than `NAME_MAX` bytes."""
    if not isinstance(name, str) or name in ("", ".", ".."):
        raise EntryRefused(parts, NAME_REFUSED)
    if "/" in name or "\0" in name or len(os.fsencode(name)) > NAME_MAX:
        raise EntryRefused(parts, NAME_REFUSED)
    return name


def folder_identity(chain: ancestry.Held, index: int = -1) -> Identity:
    """The identity of the folder held at `index` of `chain`, its mount included; `EntryRefused` with
    `MOUNT_UNCHECKED` where the mount can't be told."""
    fd = chain.fds[index]
    found = os.fstat(fd)
    try:
        mount = ancestry.mount_of(fd)
    except ancestry.MountUnknown as unknown:
        raise _refused((), ancestry.MOUNT_UNCHECKED, unknown.errno_name) from None
    return (found.st_dev, found.st_ino, mount)


def _anchor_index(chain: ancestry.Held) -> int:
    return min(chain.anchor, len(chain.fds) - 1)


def _refused(parts: tuple[str, ...], why: str, errno_name: str | None = None) -> EntryRefused:
    return EntryRefused(parts, why, errno_name, code=ancestry.ANCESTRY_UNPROTECTED)


def _platform() -> str:
    return sys.platform


def _proc_fd_present() -> bool:
    """The `/proc` probe: a reopen through `/proc/self/fd` needs it mounted."""
    return os.path.isdir("/proc/self/fd")


def _rules(kind: Kind, need: Need) -> ancestry.LeafRules:
    strict = bool(need & (Need.STATE | Need.LOCK))
    return ancestry.LeafRules(
        owner_only=strict,
        private=strict and kind is Kind.FILE,
        any_acl=strict,
        single_link=strict,
    )


# --- acquisition -----------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Place:
    """A held folder: its chain, and its parts below the root, which name entries in findings."""

    chain: ancestry.Held
    parts: tuple[str, ...] = ()


_MINT = object()  # held by storage/paths.py, the only minter of a `Grant` (C9)


class Grant:
    """An authorized destination: one name in a held folder, for the destination `ops` the root's access allowed
    for it. Only `storage.paths` mints one (`paths._grant`); a raw `ancestry.Held` never authorizes a rename or a
    link (C9)."""

    __slots__ = ("name", "ops", "place")
    place: Place
    name: str
    ops: Need

    def __init__(self, place: Place, name: str, ops: Need, *, key: object) -> None:
        if key is not _MINT:
            raise TypeError("a Grant is minted only by storage.paths")
        object.__setattr__(self, "place", place)
        object.__setattr__(self, "name", validate_name(name, place.parts))
        object.__setattr__(self, "ops", ops)

    def __setattr__(self, name: str, value: object) -> None:
        raise AttributeError("a Grant is read-only")


def _granted(into: object, op: Need, parts: tuple[str, ...]) -> Grant:
    """`into` if it is a minted `Grant` holding `op`; `EntryRefused` for anything else, a raw `Held` included."""
    if not isinstance(into, Grant) or op not in into.ops:
        raise EntryRefused(parts, UNGRANTED)
    return into


@dataclass(frozen=True)
class _Request:
    place: Place
    name: str
    kind: Kind
    need: Need
    trust: Trust
    guarded: bool

    @property
    def parent(self) -> ancestry.Held:
        return self.place.chain

    @property
    def where(self) -> tuple[str, ...]:
        return (*self.place.parts, self.name)


def acquire(
    place: Place, name: str, kind: Kind, need: Need, trust: Trust
) -> Entry | ProvenAbsent | ViewAbsent:
    """The existing entry `name` in the folder `place`, checked for `need` at `trust`, or its absence. See the
    module docstring."""
    validate_name(name, place.parts)
    where = (*place.parts, name)
    if need & MUTATING and trust is not Trust.WRITER:
        raise EntryRefused(where, NEEDS_WRITER)
    parent = place.chain
    guarded = ancestry.protected(parent)
    if trust is Trust.WRITER and not guarded:
        ancestry.check(parent)  # raises the chain's own breach
    if _platform() == "darwin" and Kind.FILE in kind and not guarded:
        # Before any open, at every trust: macOS can't open a name without risking a FIFO or device (C6).
        raise _refused(where, ancestry.UNSAFE_OPEN_DARWIN)
    request = _Request(place, name, kind, need, trust, guarded)
    fd = _lookup(parent, name, kind, where)
    if fd is None:
        return _absence(request)
    try:
        return _checked(request, fd)
    except BaseException:
        ancestry._close(fd)
        raise


def _absence(request: _Request) -> ProvenAbsent | ViewAbsent:
    if request.trust is not Trust.WRITER:
        return ViewAbsent(request.where)
    parent = request.parent
    anchor = folder_identity(parent, _anchor_index(parent))
    return ProvenAbsent(anchor, folder_identity(parent), request.name, request.need, request.where)


def _lookup(parent: ancestry.Held, name: str, kind: Kind, where: tuple[str, ...]) -> int | None:
    """A handle on `name` that follows no link, None on `ENOENT`. Linux: `O_PATH`, which opens no object.
    macOS: a no-follow `fstatat` first; only a regular file or a folder is then opened."""
    if _platform() == "darwin":
        return _darwin_lookup(parent, name, kind, where)
    try:
        if kind is Kind.FOLDER:
            return os.open(name, _PATH_FOLDER, dir_fd=parent.fd)
        return os.open(name, _PATH_ANY, dir_fd=parent.fd)
    except FileNotFoundError:
        return None
    except OSError as error:
        raise EntryRefused(where, ancestry.LEAF_KIND, ancestry._errno_name(error.errno)) from None


def _darwin_lookup(parent: ancestry.Held, name: str, kind: Kind, where: tuple[str, ...]) -> int | None:
    try:
        seen = os.stat(name, dir_fd=parent.fd, follow_symlinks=False)
    except FileNotFoundError:
        return None
    except OSError as error:
        raise EntryRefused(where, ancestry.LEAF_KIND, ancestry._errno_name(error.errno)) from None
    if not _kind_ok(seen, kind):
        raise EntryRefused(where, ancestry.LEAF_KIND)
    try:
        if stat.S_ISDIR(seen.st_mode):
            fd = os.open(name, _DARWIN_FOLDER, dir_fd=parent.fd)
        else:
            fd = os.open(name, _DARWIN_FILE, dir_fd=parent.fd)
    except OSError as error:
        raise EntryRefused(where, ancestry.LEAF_KIND, ancestry._errno_name(error.errno)) from None
    held = os.fstat(fd)
    if (held.st_dev, held.st_ino) != (seen.st_dev, seen.st_ino):
        ancestry._close(fd)
        raise EntryRefused(where, ancestry.MOVED)
    return fd


def _kind_ok(found: os.stat_result, kind: Kind) -> bool:
    if stat.S_ISREG(found.st_mode):
        return Kind.FILE in kind
    if stat.S_ISDIR(found.st_mode):
        return Kind.FOLDER in kind
    return False


def _checked(request: _Request, fd: int) -> Entry:
    parent, where = request.parent, request.where
    found = os.fstat(fd)
    if not _kind_ok(found, request.kind):
        raise EntryRefused(where, ancestry.LEAF_KIND)
    _placed(parent, request.name, found, where)
    if request.trust is not Trust.WRITER:
        identity: Identity = (found.st_dev, found.st_ino, None)
        return Entry(_Held(request, fd, found, identity, None, None))
    refused = ancestry.check_leaf(parent, fd, found, _rules(request.kind, request.need))
    if refused is not None:
        raise _refused(where, *refused)
    anchor = folder_identity(parent, _anchor_index(parent))
    identity = (found.st_dev, found.st_ino, ancestry.mount_of(fd))
    return Entry(_Held(request, fd, found, identity, anchor, folder_identity(parent)))


def _placed(parent: ancestry.Held, name: str, found: os.stat_result, where: tuple[str, ...]) -> None:
    """`EntryRefused` (MOVED) unless `name` in the folder still gives the held inode, by device and inode."""
    try:
        now = os.stat(name, dir_fd=parent.fd, follow_symlinks=False)
    except OSError:
        raise EntryRefused(where, ancestry.MOVED) from None
    if (now.st_dev, now.st_ino) != (found.st_dev, found.st_ino):
        raise EntryRefused(where, ancestry.MOVED)


# --- the entry ----------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class _Held:
    request: _Request
    fd: int
    found: os.stat_result
    identity: Identity
    anchor: Identity | None
    parent_identity: Identity | None

    @property
    def parent(self) -> ancestry.Held:
        return self.request.parent

    @property
    def name(self) -> str:
        return self.request.name

    @property
    def parts(self) -> tuple[str, ...]:
        return self.request.where

    @property
    def trust(self) -> Trust:
        return self.request.trust

    @property
    def need(self) -> Need:
        return self.request.need

    @property
    def guarded(self) -> bool:
        return self.request.guarded


class Entry:
    """One acquired leaf: owns its handle, borrows its folder's chain. A context manager."""

    __slots__ = ("_closed", "_held")

    def __init__(self, held: _Held) -> None:
        object.__setattr__(self, "_held", held)
        object.__setattr__(self, "_closed", False)

    def __setattr__(self, name: str, value: object) -> None:
        raise AttributeError("an Entry is read-only")

    def __enter__(self) -> Entry:
        return self

    def __exit__(self, kind: object, value: object, traceback: object) -> None:
        self.close()

    @property
    def found(self) -> os.stat_result:
        return self._held.found

    @property
    def need(self) -> Need:
        return self._held.need

    @property
    def trust(self) -> Trust:
        return self._held.trust

    @property
    def fd(self) -> int:
        return self._held.fd

    def close(self) -> None:
        if not self._closed:
            object.__setattr__(self, "_closed", True)
            ancestry._close(self._held.fd)

    def _require(self, bit: Need) -> _Held:
        held = self._held
        if self._closed:
            raise ValueError(CLOSED)
        if bit not in held.need:
            raise TypeError(f"this entry was not acquired for {bit.name}")
        if bit & MUTATING and held.trust is not Trust.WRITER:
            raise EntryRefused(held.parts, NEEDS_WRITER)
        return held

    def receipt(self) -> Receipt:
        held = self._held
        if held.anchor is None or held.parent_identity is None:
            raise EntryRefused(held.parts, NEEDS_WRITER)
        kind = Kind.FOLDER if stat.S_ISDIR(held.found.st_mode) else Kind.FILE
        return Receipt(
            held.anchor, held.parent_identity, held.name, held.need, kind, held.identity, held.parts
        )

    # reads

    def read(self, limit: int) -> bytes:
        """At most `limit` bytes of the file; `EntryTooLarge` past it, measured on the checked handle."""
        self._require(Need.READ)
        with self.reader() as stream:
            data = stream.read(limit + 1)
        if len(data) > limit:
            raise EntryTooLarge(self._held.parts, TOO_LARGE)
        return data

    def reader(self) -> io.FileIO:
        """A blocking read handle on the same inode."""
        held = self._require(Need.READ)
        return io.FileIO(self._reopen(held, write=False), "rb", closefd=True)

    def reopen(self, access: int) -> int:
        """`STATE` only: a descriptor `access` (`O_RDONLY` or `O_RDWR`) on the same inode; the caller closes it."""
        held = self._require(Need.STATE)
        if access not in (os.O_RDONLY, os.O_RDWR):
            raise TypeError("reopen takes O_RDONLY or O_RDWR")
        return self._reopen(held, write=access == os.O_RDWR)

    def _reopen(self, held: _Held, *, write: bool) -> int:
        if _platform() == "darwin" or not _proc_fd_present():
            return self._reopen_by_name(held, write=write)
        try:
            fd = _open_again(held, f"/proc/self/fd/{held.fd}", None, write=write)
        except OSError as error:
            raise EntryRefused(
                held.parts, ancestry.ACL_UNCHECKED, ancestry._errno_name(error.errno)
            ) from None
        return self._same(held, fd)

    def _reopen_by_name(self, held: _Held, *, write: bool) -> int:
        """No `/proc`: a writer refuses on Linux (as `ACL_UNCHECKED` does); on macOS and for a reader below a
        protected folder, a no-follow open by name with an identity comparison. An unguarded reader refuses: on
        macOS for the missing no-FIFO open, on Linux for the missing `/proc`, each with its own text."""
        darwin = _platform() == "darwin"
        if not darwin and held.trust is Trust.WRITER:
            raise EntryRefused(held.parts, ancestry.ACL_UNCHECKED)
        if not held.guarded:
            raise _refused(held.parts, ancestry.UNSAFE_OPEN_DARWIN if darwin else ancestry.PROC_MISSING)
        try:
            fd = _open_again(held, held.name, held.parent.fd, write=write)
        except OSError as error:
            raise EntryRefused(held.parts, ancestry.MOVED, ancestry._errno_name(error.errno)) from None
        return self._same(held, fd)

    def _same(self, held: _Held, fd: int) -> int:
        found = os.fstat(fd)
        same = (found.st_dev, found.st_ino) == held.identity[:2] and stat.S_ISREG(found.st_mode)
        if same and held.identity[2] is not None:
            try:
                same = ancestry.mount_of(fd) == held.identity[2]
            except ancestry.MountUnknown:
                same = False
        if not same:
            ancestry._close(fd)
            raise EntryRefused(held.parts, ancestry.MOVED)
        os.set_blocking(fd, True)
        return fd

    # acts

    def unlink(self) -> None:
        """Remove the name (a folder must be empty), after it still gives the acquired inode."""
        held = self._require(Need.REMOVE)
        with ancestry.mutating(held.parent):
            _placed(held.parent, held.name, held.found, held.parts)
            try:
                if stat.S_ISDIR(held.found.st_mode):
                    os.rmdir(held.name, dir_fd=held.parent.fd)
                else:
                    os.unlink(held.name, dir_fd=held.parent.fd)
            except OSError as error:
                raise EntryRefused(held.parts, ancestry.MOVED, ancestry._errno_name(error.errno)) from None

    def rename(self, into: Grant, *, replacing: Entry | ProvenAbsent) -> None:
        """Move this entry to the granted name in the granted folder: over `replacing`, an entry acquired there
        for `REPLACE`, or never over anything when `replacing` is a writer's absence of that very name. `into` must
        be a `Grant` from `storage.paths` for `MOVE`; a raw folder chain refuses (C9)."""
        held = self._require(Need.MOVE)
        grant = _granted(into, Need.MOVE, held.parts)
        folder, name = grant.place.chain, grant.name
        _bound(folder, name, replacing, held.parts)
        with ancestry.mutating(held.parent, folder):
            _placed(held.parent, held.name, held.found, held.parts)
            if isinstance(replacing, Entry):
                target = replacing._require(Need.REPLACE)
                _placed(folder, name, target.found, target.parts)
                _act(os.rename, held, name, folder)
            else:
                bundles.rename_noreplace(held.parent, held.name, folder, name)

    def link(self, into: Grant, *, absent: ProvenAbsent) -> None:
        """A second name for this file, the granted name in the granted folder, where `absent` proved it free.
        `into` must be a `Grant` from `storage.paths` for `LINK` (C9)."""
        held = self._require(Need.LINK)
        grant = _granted(into, Need.LINK, held.parts)
        folder, name = grant.place.chain, grant.name
        _bound(folder, name, absent, held.parts)
        with ancestry.mutating(held.parent, folder):
            _placed(held.parent, held.name, held.found, held.parts)
            _act(os.link, held, name, folder)

    def open_read(self) -> int:
        """`READ`: a blocking read-only descriptor on the same inode; the caller closes it."""
        held = self._require(Need.READ)
        return self._reopen(held, write=False)

    @contextlib.contextmanager
    def lock(self, how: int) -> Iterator[None]:
        """`flock(how)` on the fence file, held for the block."""
        held = self._require(Need.LOCK)
        fd = self._reopen(held, write=False)
        try:
            fcntl.flock(fd, how)
            yield
        finally:
            ancestry._close(fd)


def _open_again(held: _Held, path: str, dir_fd: int | None, *, write: bool) -> int:
    """A new descriptor on the held inode: through its `/proc/self/fd` link (`dir_fd` None) or, by name, without
    following a link. A write handle (`STATE` only) opens under `ancestry.mutating` of the folder."""
    if dir_fd is None:
        if not write:
            return os.open(path, _PROC_READ)
        with ancestry.mutating(held.parent):
            return os.open(path, _PROC_WRITE)
    if not write:
        return os.open(path, _NAME_READ, dir_fd=dir_fd)
    with ancestry.mutating(held.parent):
        return os.open(path, _NAME_WRITE, dir_fd=dir_fd)


def _act(call: Callable[..., None], held: _Held, name: str, into: ancestry.Held) -> None:
    """`os.rename` or `os.link` of the held name to `name` in `into`; the caller holds `ancestry.mutating`."""
    extra = {"follow_symlinks": False} if call is os.link else {}
    try:
        call(held.name, name, src_dir_fd=held.parent.fd, dst_dir_fd=into.fd, **extra)
    except OSError as error:
        raise EntryRefused(held.parts, ancestry.MOVED, ancestry._errno_name(error.errno)) from None


def _bound(into: ancestry.Held, name: str, proof: Entry | ProvenAbsent, parts: tuple[str, ...]) -> None:
    """`EntryRefused` unless `proof` (an entry acquired in `into` for `REPLACE`, or a writer's absence) was proved
    for this anchor, this folder, this name and a destination op (C9)."""
    if isinstance(proof, Entry):
        bound: Receipt | ProvenAbsent = proof.receipt()
    else:
        bound = require_proven(proof)
    if bound.name != name or not bound.op & _DESTINATION:
        raise EntryRefused(parts, UNBOUND)
    if bound.parent != folder_identity(into) or bound.anchor != folder_identity(into, _anchor_index(into)):
        raise EntryRefused(parts, UNBOUND)
