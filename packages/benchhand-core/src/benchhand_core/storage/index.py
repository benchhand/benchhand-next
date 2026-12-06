# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Git's index, read as a file and never through git (spec 003, FR-063, FR-071; bhn-gqey.4, invariants 1, 2 and 6;
CWE-400, CWE-693).

Every git command that reads a repository's index can write it: git 2.34 to 2.50 refresh a split index's shared
part on every read (read-cache.c `read_index_from` calls `freshen_shared_index`), and a reader with a racily
clean entry hashes the file through its clean filter (`ie_match_stat` calls `ce_modified_check_fs`). So the
tracking check reads `<git_dir>/index` itself, once, through `storage.plain` (no link followed, a regular file,
at most `INDEX_FILE_LIMIT` bytes), and parses the one snapshot. Every later question about the index (an
entry's blob, mode, stage and flags, the `.gitattributes` it holds, the stale verdict) reads this snapshot.

The format is git's `Documentation/gitformat-index.txt` (`Documentation/technical/index-format.txt` before git
2.40), read as read-cache.c reads it (git 2.34.1 line numbers, the floor; 2.39 and later agree):

- A 12-byte header: `DIRC`, a version 2, 3 or 4 (`verify_hdr` l.1779, `INDEX_FORMAT_LB`/`UB` in cache.h), and
  the number of entries. The file is at least the header and a trailer long (`do_read_index` l.2263).
- Each entry (`create_from_disk` l.1840): ctime and mtime (seconds, nanoseconds), dev, ino, mode, uid, gid and
  size (32 bits each), the object id (`hash_size` bytes), and 16 bits of flags: assume-valid `0x8000`, extended
  `0x4000`, the stage `0x3000` and the name length `0x0FFF`. An extended entry has 16 more bits, of which only
  skip-worktree `0x4000` and intent-to-add `0x2000` are known; any other bit makes git die (l.1871), and is
  unreadable here. In versions 2 and 3 the name follows, NUL-terminated; a length of `0xFFF` means "up to the
  NUL" (l.1894). The entry is padded to `(40 + hash_size + flag bytes + name length + 8) & ~7` bytes
  (`align_flex_name`, l.1766). In version 4 a varint (varint.c `decode_varint`) says how many bytes to strip
  from the end of the previous name; the bytes kept and a NUL-terminated suffix make the name, with no
  padding (l.1883). Stripping more than the previous name holds makes git die (l.1887), and is unreadable.
  Here a name must also end at its NUL exactly where its length says, and hold no NUL itself: the stricter side.
- Entries are ordered by name, bytes compared, and a name may repeat only at rising stages above 0
  (`check_ce_order` l.1931); anything else is unreadable.
- Extensions follow, each a 4-byte signature and a 32-bit length, up to the trailer (`load_index_extensions`
  l.2047). `link` is a split index (`SplitIndex`, never followed). `sdir` marks a sparse index: its entries are
  read as any other, a sparse-directory entry (mode `040000`, its name ending in `/`, skip-worktree) included, and
  `Index.sparse` says it was there; the check refuses only a path it needs that lies under such an entry (bhn-gqey.4
  final round, P2-3). Every other signature whose first byte is an uppercase letter
  is optional, so git skips it ("ignoring %.4s extension", `read_index_extension` l.1834), and so does this
  reader, unread: `TREE`, `REUC`, `UNTR` (the untracked cache), `FSMN` (fsmonitor), `EOIE`, `IEOT`. Any other
  signature makes git refuse the index (l.1832), and is unreadable. An extension past the trailer, or bytes
  left over before it, is unreadable.
- The trailer is the hash of everything before it (sha1, or sha256 in a sha256 repository). All zeroes is
  accepted: `index.skipHash` (git 2.40 and later, set by `feature.manyFiles`) writes it, and git checks the
  trailer only under fsck (`verify_index_checksum`, l.1791). Any other mismatch is unreadable.

Every count and length is checked against the bytes before it is used, so no entry count or name length can
make the reader allocate more than the file holds. A file past the limit, or one that isn't a regular file, is
`storage.repository.Unread` with `storage.plain`'s reason; a malformed one is `Unread` with one of this module's
fixed reasons. No path or byte of the file reaches a reason.

Index parser: reuse (quality-code-policy). dulwich 1.2.22 (PyPI, Apache-2.0 OR GPL-2.0-or-later) reads versions
2 to 4, sha256 and the zero trailer, but not as this check must judge them: its extension loop stops quietly at
the first signature that isn't four uppercase letters, so `link` and `sdir` are never named, and a truncated
extension ends the loop with no error (`dulwich/index.py`, `read_index_dict_with_version`); it accepts any
extended flag bit, reads only `0xFFF` bytes of a longer version 2 or 3 name (`read_cache_entry`), checks no entry
order, and opens the file with no size bound, following a link. Each would need the checks this module makes
again, around a runtime dependency (urllib3, Rust extensions in 64 wheels) the owner would have to approve, so
the parser stays here.

The bound (ADR-0024; spec 003's limits table, research R18). STUB(bhn-mol-9jv.9): spec 009's registry has no
entry for it yet; that task swaps the constant for its registry entry, as for `storage.plain`'s bound.

| Bound | Constant | Default | Ceiling |
|---|---|---|---|
| bytes of the index file the check reads | `INDEX_FILE_LIMIT` | 64 MiB | 1 GiB |
"""

from __future__ import annotations

import hashlib
import struct
from dataclasses import dataclass
from pathlib import Path

from benchhand_core.storage.plain import PlainRefused, read_plain
from benchhand_core.storage.repository import Unread

__all__ = [
    "BAD_CHECKSUM",
    "BAD_ENTRY",
    "BAD_EXTENSION",
    "BAD_HEADER",
    "INDEX_FILE_LIMIT",
    "SPARSE_DIRECTORY_MODE",
    "UNORDERED",
    "Entry",
    "Index",
    "SplitIndex",
    "parse_index",
    "read_index",
]

# STUB(bhn-mol-9jv.9): the bytes of the index file the check reads; default 64 MiB (about 600,000 entries),
# ceiling 1 GiB. Spec 009's registry has no entry for it yet (ADR-0024).
INDEX_FILE_LIMIT = 64 * 1024 * 1024

BAD_HEADER = "its header isn't one git writes"
BAD_ENTRY = "an entry is malformed or runs past the end of the file"
UNORDERED = "its entries are out of order"
BAD_EXTENSION = "an extension is malformed or one git doesn't know"
BAD_CHECKSUM = "its checksum doesn't match"

_NAME = "index"
_HEADER = struct.Struct(">4sLL")
_STAT = struct.Struct(">10L")  # ctime s/ns, mtime s/ns, dev, ino, mode, uid, gid, size
_FLAGS = struct.Struct(">H")
_EXTENSION = struct.Struct(">4sL")
_SIGNATURE = b"DIRC"
_VERSIONS = frozenset({2, 3, 4})
_ASSUME_VALID = 0x8000
_EXTENDED = 0x4000
_STAGE = 0x3000
_NAME_MASK = 0x0FFF
_SKIP_WORKTREE = 0x4000
_INTENT_TO_ADD = 0x2000
_KNOWN_EXTENDED = _SKIP_WORKTREE | _INTENT_TO_ADD
_LINK = b"link"
_SPARSE = b"sdir"
_HASHES = {20: "sha1", 32: "sha256"}
# A sparse index's directory entry (cache.h `S_IFDIR`), standing for every path below it.
SPARSE_DIRECTORY_MODE = 0o040000


class SplitIndex(Exception):
    """The index is split (`link` extension): its entries are partly in a shared file, which git rewrites as it
    reads it. The check refuses it and follows nothing."""


@dataclass(frozen=True)
class Entry:
    """One index entry: its `name` from the top of the working tree (bytes as git holds them), `stage`, `mode`,
    object id `oid` (hex), the low 32 bits of the file's `size` and the seconds of its `mtime` and `ctime` as git
    recorded them, and its flags."""

    name: bytes
    stage: int
    mode: int
    oid: str
    size: int
    mtime: int
    ctime: int
    assume_valid: bool = False
    skip_worktree: bool = False
    intent_to_add: bool = False


@dataclass(frozen=True)
class Index:
    """The entries of one snapshot of the index, in git's order; none when the repository has no index yet.
    `sparse` when it is a sparse index (`sdir`), whose sparse-directory entries stand for every path below them."""

    version: int
    entries: tuple[Entry, ...]
    sparse: bool = False

    def sparse_directories(self) -> tuple[bytes, ...]:
        """The names of the sparse-directory entries (mode `040000`, ending in `/`), each from the top of the working
        tree; none outside a sparse index."""
        if not self.sparse:
            return ()
        return tuple(entry.name for entry in self.entries if entry.mode == SPARSE_DIRECTORY_MODE)


def _unread(reason: str) -> Unread:
    return Unread(_NAME, reason)


class _Reader:
    """The bytes of the index without its trailer, read forwards; every read is bounded by them."""

    def __init__(self, data: bytes, hash_size: int) -> None:
        self.raw = data
        self.data = memoryview(data)
        self.end = len(data) - hash_size
        self.at = 0
        self.hash_size = hash_size

    def take(self, size: int) -> memoryview:
        if size < 0 or self.at + size > self.end:
            raise _unread(BAD_ENTRY)
        found = self.data[self.at : self.at + size]
        self.at += size
        return found

    def varint(self) -> int:
        """git's varint.c `decode_varint`: 7 bits a byte, the high bit continues, each continuation adds one."""
        byte = self.take(1)[0]
        value = byte & 0x7F
        while byte & 0x80:
            byte = self.take(1)[0]
            value = ((value + 1) << 7) | (byte & 0x7F)
            if value >= 1 << 64:
                raise _unread(BAD_ENTRY)
        return value

    def until_nul(self) -> bytes:
        found = self.raw.find(b"\0", self.at, self.end)
        if found < 0:
            raise _unread(BAD_ENTRY)
        return bytes(self.take(found + 1 - self.at)[:-1])


def _flags(reader: _Reader, version: int) -> tuple[int, int]:
    """The entry's flags and its extended flags (0 when it has none)."""
    (flags,) = _FLAGS.unpack(reader.take(_FLAGS.size))
    if not flags & _EXTENDED:
        return flags, 0
    if version < 3:
        raise _unread(BAD_ENTRY)
    (extended,) = _FLAGS.unpack(reader.take(_FLAGS.size))
    if extended & ~_KNOWN_EXTENDED:
        raise _unread(BAD_ENTRY)
    return flags, extended


def _named(name: bytes, length: int) -> bytes:
    """`name`, once its length agrees with the length field (`0xFFF`: at least that long) and it holds no NUL."""
    if b"\0" in name or (len(name) != length if length < _NAME_MASK else len(name) < _NAME_MASK):
        raise _unread(BAD_ENTRY)
    return name


def _name(reader: _Reader, version: int, length: int, previous: bytes) -> bytes:
    if version == 4:
        strip = reader.varint()
        if strip > len(previous):
            raise _unread(BAD_ENTRY)
        return _named(previous[: len(previous) - strip] + reader.until_nul(), length)
    return _named(reader.until_nul(), length)


def _entry(reader: _Reader, version: int, previous: bytes) -> Entry:
    start = reader.at
    ctime, _, mtime, _, _, _, mode, _, _, size = _STAT.unpack(reader.take(_STAT.size))
    oid = reader.take(reader.hash_size).hex()
    flags, extended = _flags(reader, version)
    name = _name(reader, version, flags & _NAME_MASK, previous)
    if version < 4:  # `align_flex_name`: the bytes read so far, less the NUL, plus 8, rounded down to 8
        padded = (reader.at - start - 1 + 8) & ~7
        reader.take(start + padded - reader.at)
    return Entry(
        name,
        (flags & _STAGE) >> 12,
        mode,
        oid,
        size,
        mtime,
        ctime,
        assume_valid=bool(flags & _ASSUME_VALID),
        skip_worktree=bool(extended & _SKIP_WORKTREE),
        intent_to_add=bool(extended & _INTENT_TO_ADD),
    )


def _ordered(entries: list[Entry]) -> None:
    """read-cache.c `check_ce_order`: names rise, and a name repeats only at rising stages above 0."""
    for before, after in zip(entries, entries[1:], strict=False):
        if before.name > after.name:
            raise _unread(UNORDERED)
        if before.name == after.name and (before.stage == 0 or before.stage > after.stage):
            raise _unread(UNORDERED)


def _extensions(reader: _Reader) -> bool:
    """Each extension up to the trailer: `link` is a split index; `sdir` marks a sparse one, and whether it was there
    is returned; an optional one (its first byte an uppercase letter) is skipped unread; any other, an overrun or a
    leftover byte is unreadable."""
    sparse = False
    while reader.at < reader.end:
        if reader.end - reader.at < _EXTENSION.size:
            raise _unread(BAD_EXTENSION)
        signature, size = _EXTENSION.unpack(reader.take(_EXTENSION.size))
        if signature == _LINK:
            raise SplitIndex
        sparse = sparse or signature == _SPARSE
        if (
            not (ord("A") <= signature[0] <= ord("Z") or signature == _SPARSE)
            or size > reader.end - reader.at
        ):
            raise _unread(BAD_EXTENSION)
        reader.at += size
    return sparse


def _checksum(data: bytes, hash_size: int) -> None:
    trailer = data[len(data) - hash_size :]
    if trailer == bytes(hash_size):
        return  # index.skipHash
    if hashlib.new(_HASHES[hash_size], data[: len(data) - hash_size]).digest() != trailer:
        raise _unread(BAD_CHECKSUM)


def parse_index(data: bytes, hash_size: int) -> Index:
    """The entries of the index file `data` of a repository whose object ids are `hash_size` bytes (20 for sha1,
    32 for sha256). A split index is `SplitIndex`; anything git wouldn't read as it is, or that this reader
    doesn't, is `Unread`."""
    if hash_size not in _HASHES:
        raise ValueError("an object id is 20 or 32 bytes")
    if len(data) < _HEADER.size + hash_size:
        raise _unread(BAD_HEADER)
    signature, version, count = _HEADER.unpack_from(data)
    if signature != _SIGNATURE or version not in _VERSIONS:
        raise _unread(BAD_HEADER)
    _checksum(data, hash_size)
    reader = _Reader(data, hash_size)
    reader.at = _HEADER.size
    if count * (_STAT.size + hash_size + _FLAGS.size + 1) > reader.end - reader.at:
        raise _unread(BAD_ENTRY)  # more entries than the bytes could hold
    entries: list[Entry] = []
    previous = b""
    for _ in range(count):
        entries.append(_entry(reader, version, previous))
        previous = entries[-1].name
    sparse = _extensions(reader)  # first: a split index's own entries need not be ordered
    _ordered(entries)
    return Index(version, tuple(entries), sparse)


def read_index(git_dir: Path, hash_size: int) -> Index:
    """One snapshot of `<git_dir>/index`, read through `storage.plain` up to `INDEX_FILE_LIMIT` bytes and parsed;
    no entries when there is no index yet. One that can't be read as a plain file is `Unread` with
    `storage.plain`'s reason."""
    try:
        data = read_plain(git_dir / _NAME, limit=INDEX_FILE_LIMIT)
    except PlainRefused as refused:
        raise _unread(refused.reason) from None
    if data is None:
        return Index(2, ())
    return parse_index(data, hash_size)
