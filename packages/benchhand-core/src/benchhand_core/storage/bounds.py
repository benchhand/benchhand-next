# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Bounded storage I/O: the budgets of a manifest parse, a tree walk and an assembly, and the refusals of a full
disk and a cancellation (spec 003, FR-064; research R17, R18; plan-review S4; CWE-400, CWE-703, CWE-367, CWE-59).

`Budgets` holds research R17's byte, entry and depth budgets, read from the limit registry (research R18), and a
`CancelToken`. `read_manifest` reads a `record/bundle-manifest` document through `storage.paths`' no-follow open,
at most its byte budget plus one byte. Before its generated model parses it, one pass over the bounded bytes
counts its entries, every member of `files`, `inputs` and `parts` and every item of `binaries`, and stops at the
entry budget plus one. The pass keeps a fixed amount of state whatever the input: the nesting depth, the kinds of
the two outer containers, whether it is in a string and whether the last byte was a backslash, and of the bytes
only a top-level string short enough to be a counted key, at most 50 bytes. It skips every other string's
contents without copying them. A manifest past its byte or entry budget gives `storage.budget_exceeded`, naming
the budget, even when it also breaks its contract, and is never parsed or treated as absent. Every error its
generated model's parse gives, pydantic's `ValidationError`, a `json.JSONDecodeError`, a `UnicodeDecodeError` or
any other `ValueError`, gives `objects.manifest_unreadable` (data-model.md) with a fixed message: malformed JSON,
an unterminated string, bytes that aren't UTF-8, trailing bytes, a document that isn't an object and a break of
its contract alike. The error is dropped, never raised or chained, so no byte of the manifest reaches a finding,
a log or a traceback.

`walk` lists a folder below a `SafeRoot` and every folder under it, each one reached by the root's no-follow walk
from its held handle. It stops with `storage.budget_exceeded` at the first entry or level past its budget, and
with `storage.cancelled` when the token is set, checked before each folder, before each listed entry is counted,
before each entry is stat'ed and before the walk returns. A path whose project-relative form (`SafeRoot.parts`
and the walk's parts, joined with `/`, as `os.fsencode` bytes) is longer than `max_path_bytes` is refused before
it is opened, stat'ed or entered: the folder the walk starts at as well as each entry below it, as
descriptor-relative opens never meet the OS's own limit.

`assemble` runs one operation in a new assembly folder made directly in the project's staging folder,
`.benchhand/staging/` (research R2): the `SafeRoot` of `RootName.staging`, which its caller holds open for the
whole call. Any other root is refused with a fixed finding and nothing is made. Before anything is made, `fstat`
on the staging root's held handle must show a folder that this process's effective user owns, of mode exactly
0700, or the call is refused with a fixed finding, nothing is made and no other folder is tried; `ProjectAnchor`
makes `.benchhand/staging/` exactly 0700 when it makes it. The assembly folder's name is `.assembly-` and 32 hex
digits from `secrets.token_hex(16)`, so no other process can name it in advance. Its path is checked against
`max_path_bytes` before anything is made. It is made with an exclusive `mkdir` of mode 0700 relative to the held
staging handle and opened from that same handle without following a link (`Folder.make_private_child`); its
owner, mode, emptiness, device and inode are all taken from `fstat` on the handle opened, never from a later
lookup of its name, and it is taken as this call's own only if it is then empty, owned by `os.geteuid()` and
exactly 0700. Anything else is refused and nothing in it is used or removed. `Folder.make_private_child` sets
that exact mode through the handle of the folder it made, never reading or changing the umask, and refuses,
without adopting it, any other folder found at the name; one whose mode can't be set is refused and the empty
folder removed again, or the finding says it was left (FR-065). The build gets
the folder as an `Assembly`, whose `create` and `make_folder` refuse, before anything is made, an entry that
would put the folder past the walk's depth, entry or path budget, and whose `make_folder` refuses a path it made
as a file. An `ENOSPC` or `EDQUOT` while the folder is made or the build runs gives `storage.disk_full`, an
`OperationCancelled`, raised by `Budgets.checkpoint`, gives `storage.cancelled`, and a refusal the build returns
is given as it is. On any of these the folder is removed from its held handle: each entry relative to its
folder's handle, a link with `unlinkat` as the link itself, never followed, and each folder entered without
following a link, within the walk's budgets, which an `Assembly` never lets the folder pass. Before anything is
removed, and again before the folder itself goes, its name in the held staging folder must still point at the
folder this call holds; a folder found in its place is refused and nothing more is removed. The folder is
renamed to a random name beside it, checked again there, and only then removed. A cleanup that stops, on a
changed entry, a budget, a full disk or any other `OSError` such as `EIO`, gives its finding beside the primary
refusal, which stays the result: the cleanup's error is never raised in its place, and its finding holds a fixed
message and the errno's name only.

A finding here holds a fixed message, the budget's name and at most an errno's symbolic name: never a record
value, a host path or an operating system's error text. A path refused on the way is `storage.paths`'
`PathRefusal`, returned as it is. Any other `OSError`, an absent file included, is raised.

What this module does not guard against (single-user threat model, FR-063):

- A folder's entries are listed from its held handle (`os.scandir` on `Folder.fd`, as `storage.state` lists a
  state subfolder), as `SafeRoot` has no listing of its own; each entry the walk meets is then checked by
  `Folder.stat`, which refuses a link or anything but a regular file or a folder. No name is resolved by path.
- The manifest's entry count counts a key given twice each time it is given, so a manifest whose parse would
  keep fewer entries can be refused: the count never falls below the parse's. Once the count passes, the
  generated model parses the bounded bytes and holds what it parses.
- An entry a build makes in its folder by any route but its `Assembly`, by an `os` call or another walk of the
  root, isn't counted against the budgets. A cleanup that meets such entries past a budget, or an entry moved or
  replaced while it ran, stops there and reports it beside the primary refusal; what it hadn't removed stays for
  spec 004's start-time cleanup.
- The folder itself is removed by its random aside name, after a check by device and inode; an empty folder
  swapped in at that name between the check and the `rmdir` is removed in its place. `rmdir` removes only an
  empty folder, so no file goes with it. Only this user can put a folder there, as the staging folder is this
  user's, 0700: a race of this user's own processes, outside FR-063's model.
"""

from __future__ import annotations

import contextlib
import errno
import itertools
import json
import os
import secrets
import stat
import threading
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from types import TracebackType
from typing import Literal

from benchhand_contracts import Finding
from benchhand_contracts.models.common.finding_schema import Severity
from benchhand_contracts.models.record.bundle_manifest_schema import (
    BenchhandSealedBundleManifestManifestJson as BundleManifest,
)

from benchhand_core.config.limits import LimitValue
from benchhand_core.storage import ancestry
from benchhand_core.storage.limits import ENTRIES
from benchhand_core.storage.paths import (
    PATH_REFUSED,
    Entry,
    Folder,
    Kind,
    Need,
    PathRefusal,
    RootName,
    SafeRoot,
    chain_entry,
    refusal,
    relative_parts,
)

__all__ = [
    "ASSEMBLY_PREFIX",
    "BUDGET_EXCEEDED",
    "CANCELLED",
    "CLEANUP_FAILED",
    "DISK_FULL",
    "MANIFEST_UNREADABLE",
    "Assembly",
    "BoundsRefusal",
    "Budgets",
    "CancelToken",
    "OperationCancelled",
    "Tree",
    "WalkStopped",
    "assemble",
    "disk_full",
    "listed",
    "read_manifest",
    "remove_folder",
    "walk",
]

BUDGET_EXCEEDED = "storage.budget_exceeded"
DISK_FULL = "storage.disk_full"
CANCELLED = "storage.cancelled"
CLEANUP_FAILED = "storage.cleanup_failed"
MANIFEST_UNREADABLE = "objects.manifest_unreadable"

MAX_MANIFEST_BYTES = "storage.max_manifest_bytes"
MAX_MANIFEST_ENTRIES = "storage.max_manifest_entries"
MAX_WALK_DEPTH = "storage.max_walk_depth"
MAX_WALK_ENTRIES = "storage.max_walk_entries"
MAX_PATH_BYTES = "storage.max_path_bytes"

ASSEMBLY_PREFIX = ".assembly-"
"""An assembly folder's name before its 32 random hex digits; the dot keeps it outside the job-id pattern."""

_SUBJECT = "project storage"
_FULL_ERRNOS = frozenset({errno.ENOSPC, errno.EDQUOT})
_CHUNK = 1 << 20  # one read's most bytes; a parse never asks for more than its budget plus one byte in all

# What a removal meets when another process changed an entry under it: gone, a link or a file where a folder was,
# a folder where a file was, or a folder that gained an entry. The cleanup stops there and reports it.
_CHANGED_ERRNOS = frozenset(
    {errno.ENOENT, errno.ELOOP, errno.EMLINK, errno.ENOTDIR, errno.EISDIR, errno.ENOTEMPTY, errno.EEXIST}
)
_FOLDER_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
_PRIVATE = 0o700  # an assembly folder's mode, exactly, as `Folder.make_private_child` makes it
_FILE_MODE = 0o600  # a file an `Assembly` creates, unless its caller asks for another mode

type _Kind = Literal["file", "folder"]  # what an `Assembly` made at a path


class CancelToken:
    """A cancellation request, set once by any thread and checked between files and before each publish step."""

    def __init__(self) -> None:
        self._event = threading.Event()

    def cancel(self) -> None:
        self._event.set()

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()


class OperationCancelled(Exception):
    """Raised by `Budgets.checkpoint` once the token is set; `assemble` gives it as `storage.cancelled`."""


@dataclass(frozen=True)
class Budgets:
    """Research R17's budgets for one operation, and its cancellation token. Build it with `from_registry`."""

    max_manifest_bytes: int
    max_manifest_entries: int
    max_walk_depth: int
    max_walk_entries: int
    max_path_bytes: int
    cancel: CancelToken = field(default_factory=CancelToken, compare=False)

    @classmethod
    def from_registry(
        cls, values: Mapping[str, LimitValue] | None = None, cancel: CancelToken | None = None
    ) -> Budgets:
        """Each budget's value in force from `values`, a `resolve_limits` result's values, or else its registry
        entry's default, read on each call (research R18; ADR-0024)."""

        def value(name: str) -> int:
            return values[name].value if values is not None else ENTRIES[name].default

        return cls(
            max_manifest_bytes=value(MAX_MANIFEST_BYTES),
            max_manifest_entries=value(MAX_MANIFEST_ENTRIES),
            max_walk_depth=value(MAX_WALK_DEPTH),
            max_walk_entries=value(MAX_WALK_ENTRIES),
            max_path_bytes=value(MAX_PATH_BYTES),
            cancel=cancel or CancelToken(),
        )

    def checkpoint(self) -> None:
        """Raise `OperationCancelled` if the token is set; call it between files and before each publish step."""
        if self.cancel.cancelled:
            raise OperationCancelled

    def path_too_long(self, parts: tuple[str, ...]) -> bool:
        """Whether the project-relative path of `parts`, joined with `/` and encoded as `os.fsencode` does (the
        bytes the OS holds, a surrogate-escaped name included), is past `max_path_bytes`. Descriptor-relative
        opens never meet the OS's whole-path limit, so the walk and the assembly apply it themselves."""
        return len(os.fsencode("/".join(parts))) > self.max_path_bytes


@dataclass(frozen=True)
class BoundsRefusal:
    """A stop of FR-064: its finding, `storage.budget_exceeded`, `storage.disk_full`, `storage.cancelled` or, for a
    manifest that doesn't parse, `objects.manifest_unreadable`, and
    the finding of an assembly cleanup that didn't finish, if one didn't. A refusal an assembly's operation gave,
    a `PathRefusal` included, comes back as one when its cleanup didn't finish, its finding kept first. Returned,
    never raised."""

    finding: Finding
    cleanup: Finding | None = None


def _finding(code: str, message: str) -> Finding:
    return Finding(code=code, severity=Severity.error, subject=_SUBJECT, message=message)


def _exceeded(budget: str, what: str) -> BoundsRefusal:
    return BoundsRefusal(
        _finding(BUDGET_EXCEEDED, f"A {what} went past the budget {budget}, so it stopped there.")
    )


def _cancelled() -> BoundsRefusal:
    return BoundsRefusal(
        _finding(CANCELLED, "The operation was cancelled, so it stopped and published nothing.")
    )


def _changed() -> Finding:
    return _finding(
        PATH_REFUSED,
        "An entry of the assembly folder was moved or replaced while it was held, so the cleanup stopped there.",
    )


def _moved() -> Finding:
    return _finding(
        PATH_REFUSED,
        "An entry of a folder being removed was moved or replaced while it was held, so nothing more was removed.",
    )


def _not_made() -> Finding:
    return _finding(
        PATH_REFUSED,
        "The folder opened at the assembly folder's name wasn't empty, this user's and private, so it wasn't "
        "the one made and nothing in it was used or removed.",
    )


def _not_staging() -> Finding:
    return _finding(
        PATH_REFUSED,
        "An assembly folder is made only in the project's staging folder, so nothing was made.",
    )


def _staging_shared() -> Finding:
    return _finding(
        PATH_REFUSED,
        "The staging folder isn't a folder this user owns with mode 0700, so no assembly folder was made.",
    )


def _unreadable() -> BoundsRefusal:
    return BoundsRefusal(
        _finding(
            MANIFEST_UNREADABLE,
            "A bundle manifest wasn't valid JSON or broke its contract, so it wasn't used.",
        )
    )


def _unread(error: OSError) -> BoundsRefusal:
    """`objects.manifest_unreadable` for a read or a close that failed, naming at most the errno: the error's own
    text may hold a host path."""
    name = errno.errorcode.get(error.errno or 0)
    suffix = f" ({name})" if name else ""
    return BoundsRefusal(
        _finding(MANIFEST_UNREADABLE, f"A bundle manifest couldn't be read, so it wasn't used{suffix}.")
    )


def disk_full(error: OSError) -> BoundsRefusal | None:
    """`storage.disk_full` for an `ENOSPC` or `EDQUOT`, naming the errno; None for any other error."""
    if error.errno not in _FULL_ERRNOS:
        return None
    name = errno.errorcode[error.errno]
    return BoundsRefusal(
        _finding(
            DISK_FULL,
            f"The disk or the user's quota was full, so the operation stopped and published nothing ({name}).",
        )
    )


# --- the manifest parse ----------------------------------------------------------------------------------


def read_manifest(
    folder: Folder, name: str, budgets: Budgets
) -> BundleManifest | PathRefusal | BoundsRefusal:
    """The bundle manifest `name` in `folder`, opened without following a link and read up to
    `max_manifest_bytes` plus one byte. A manifest past that, or with more than `max_manifest_entries` entries,
    every member of `files`, `inputs` and `parts` and every item of `binaries`, is refused before it is parsed.
    One the generated model can't parse, for any reason its parse gives (malformed JSON, bytes that aren't UTF-8,
    a document that isn't an object, a break of its contract), gives `objects.manifest_unreadable` with a fixed
    message; the parse's error, which quotes the input, is dropped, never raised or chained. An `OSError` while
    the manifest is read or closed gives `objects.manifest_unreadable` too, naming at most its errno. An absent
    manifest raises `FileNotFoundError`."""
    fd = folder.open(name)
    if isinstance(fd, PathRefusal):
        return fd
    try:
        raw = _read_and_close(fd, budgets.max_manifest_bytes + 1)
    except OSError as error:
        return _unread(error)
    if len(raw) > budgets.max_manifest_bytes:
        return _exceeded(MAX_MANIFEST_BYTES, "manifest")
    if _more_than(_entry_starts(raw), budgets.max_manifest_entries):
        return _exceeded(MAX_MANIFEST_ENTRIES, "manifest")
    try:
        manifest = BundleManifest.model_validate_json(raw)
    except ValueError:  # a `ValidationError`, a JSON or a UTF-8 decode error: each one quotes the input
        return _unreadable()
    return manifest


def _read_and_close(fd: int, limit: int) -> bytes:
    """`_read_at_most` of `fd`, then its close; a read error closes it too and is the one raised."""
    try:
        raw = _read_at_most(fd, limit)
    except BaseException:
        with contextlib.suppress(OSError):
            os.close(fd)
        raise
    os.close(fd)
    return raw


def _read_at_most(fd: int, limit: int) -> bytes:
    """At most `limit` bytes of `fd`, fewer only at its end."""
    chunks: list[bytes] = []
    left = limit
    while left > 0:
        chunk = os.read(fd, min(left, _CHUNK))
        if not chunk:
            break
        chunks.append(chunk)
        left -= len(chunk)
    return b"".join(chunks)


def _more_than(items: Iterator[None], budget: int) -> bool:
    """Whether `items` holds more than `budget` items, taking no more than `budget` plus one of them."""
    return sum(1 for _ in itertools.islice(items, budget + 1)) > budget


_COUNTED = frozenset({"files", "inputs", "parts", "binaries"})
_OPEN_OBJECT, _OPEN_ARRAY, _CLOSE_ARRAY = b"{[]"
_CLOSES = frozenset(b"}]")
_COLON, _COMMA, _QUOTE, _BACKSLASH = b':,"\\'
_WHITESPACE = frozenset(b" \t\r\n")
# The longest a top-level string can be and still decode to a counted key: `binaries`, each of its eight characters
# written as a six-byte `\uXXXX` escape, between its two quotes.
_KEY_BYTES = 8 * 6 + 2


def _entry_starts(raw: bytes) -> Iterator[None]:
    """One item for each manifest entry in `raw`, found as it is scanned (`_EntryScan`)."""
    return _EntryScan().entries(raw)


class _EntryScan:
    """The entries of a manifest's counted keys, in one pass over its bytes: the members of an object, and the
    items of an array, that is the value of `files`, `inputs`, `parts` or `binaries` in the top-level object.

    Its state is fixed in size: the depth, the kind of the top-level container and of a counted container open at
    level 2, whether a counted array's next item may start, and the last top-level string while it is no longer
    than `_KEY_BYTES`, decoded only at its colon, so `"fil\\u0065s"` counts as `files`. Each string is skipped by
    `_string_end`, which copies nothing. Malformed JSON is only scanned; its parse refuses it."""

    def __init__(self) -> None:
        self.depth = 0
        self.outer = 0  # the opening byte of the container at level 1, 0 before it opens
        self.counted = 0  # the opening byte of a counted key's container while it is open at level 2, else 0
        self.expect = False  # a counted array's next item may start: after its `[` or a `,` at level 2
        self.key: bytes | None = None  # the last string at level 1, quotes included; None for a longer one
        self.name: str | None = None  # the last key at level 1, decoded at its colon

    def entries(self, raw: bytes) -> Iterator[None]:
        position, end = 0, len(raw)
        while position < end:
            byte = raw[position]
            if byte in _WHITESPACE:
                position += 1
                continue
            if self._starts_entry(byte):
                yield None
            if byte == _QUOTE:
                position = self._string(raw, position)
            else:
                self._structure(byte)
                position += 1

    def _starts_entry(self, byte: int) -> bool:
        """Whether `byte`, not whitespace, starts an entry: the colon of a member of a counted object, or the
        first byte of an item of a counted array."""
        if self.depth != 2 or self.counted == 0:
            return False
        if self.counted == _OPEN_OBJECT:
            return byte == _COLON
        if not self.expect or byte in (_COMMA, _CLOSE_ARRAY):
            return False
        self.expect = False
        return True

    def _string(self, raw: bytes, start: int) -> int:
        """The position after the string that opens at `start`; a top-level one is kept while it is short."""
        close = _string_end(raw, start)
        if self.depth == 1:
            self.key = raw[start:close] if close - start <= _KEY_BYTES else None
        return close

    def _structure(self, byte: int) -> None:
        if byte in (_OPEN_OBJECT, _OPEN_ARRAY):
            self._open(byte)
        elif byte in _CLOSES:
            self._close()
        elif byte == _COLON and self.depth == 1:
            self.name = _decoded(self.key)
            self.key = None
        elif byte == _COMMA and self.depth == 2:
            self.expect = True

    def _open(self, byte: int) -> None:
        self.depth += 1
        if self.depth == 1:
            self.outer = byte
        elif self.depth == 2:
            self.counted = byte if self.outer == _OPEN_OBJECT and self.name in _COUNTED else 0
            self.expect = True

    def _close(self) -> None:
        if self.depth == 2:
            self.counted = 0
        self.depth = max(self.depth - 1, 0)


def _string_end(raw: bytes, start: int) -> int:
    """The position after the closing quote of the string whose opening quote is at `start`, or `len(raw)` for a
    string never closed. A backslash escapes the byte after it. Each `bytes.find` starts where the last one left
    off, so the string is passed once and nothing of it is copied."""
    position = start + 1
    quote = raw.find(_QUOTE, position)
    while quote >= 0:
        escape = raw.find(_BACKSLASH, position, quote)
        if escape < 0:
            return quote + 1
        position = escape + 2
        if position > quote:
            quote = raw.find(_QUOTE, position)
    return len(raw)


def _decoded(string: bytes | None) -> str | None:
    """The JSON string token `string`, decoded; None for none, or for one that doesn't decode."""
    if string is None:
        return None
    try:
        value = json.loads(string)
    except ValueError:
        return None
    return value if isinstance(value, str) else None


# --- the tree walk ---------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Tree:
    """What a walk met below its folder, by path relative to it, in the walk's order: each folder before the
    folders under it, and each regular file as its folder is listed. Each listing's names are sorted."""

    folders: tuple[str, ...]
    files: tuple[str, ...]


def walk(root: SafeRoot, path: str | None, budgets: Budgets) -> Tree | PathRefusal | BoundsRefusal:
    """Every folder and regular file below the folder `path` of `root`, the root itself for None. A starting
    folder or an entry whose project-relative path is past `max_path_bytes`, a folder more than `max_walk_depth`
    levels below it, or an entry past `max_walk_entries`, stops the walk with `storage.budget_exceeded` before it
    is opened, entered or listed further; a set token stops it with `storage.cancelled`, checked before each
    folder, at each listed entry, before each entry is stat'ed and before the walk returns. A link or anything
    but a regular file or a folder is refused."""
    return _Walk(root, path, budgets).run()


type _Below = tuple[str, int]  # a folder to walk next: its path below the walk's folder, and its depth


class _Walk:
    def __init__(self, root: SafeRoot, path: str | None, budgets: Budgets) -> None:
        self.root = root
        self.base = path
        self.budgets = budgets
        self.seen = 0
        base = relative_parts(path) if path else ()
        # The project-relative path of a held folder, for `storage.max_path_bytes`; a bad `path` is refused on open.
        self.lead = (*root.parts, *(() if isinstance(base, PathRefusal) else base))
        self.folders: list[str] = []
        self.files: list[str] = []

    def run(self) -> Tree | PathRefusal | BoundsRefusal:
        if self.budgets.cancel.cancelled:
            return _cancelled()
        if self.budgets.path_too_long(self.lead):
            return _exceeded(MAX_PATH_BYTES, "tree walk")
        pending: list[tuple[str | None, int]] = [(None, 0)]
        while pending:
            relative, depth = pending.pop()
            if self.budgets.cancel.cancelled:
                return _cancelled()
            found = self._list(relative, depth)
            if not isinstance(found, list):
                return found
            pending.extend(reversed(found))
        if self.budgets.cancel.cancelled:
            return _cancelled()
        return Tree(tuple(self.folders), tuple(self.files))

    def _list(self, relative: str | None, depth: int) -> list[_Below] | PathRefusal | BoundsRefusal:
        """The folders below `relative` to walk next, each file and folder recorded."""
        held = self.root.folder(_join(self.base, relative))
        if isinstance(held, PathRefusal):
            return held
        with held:
            names = self._names(held)
            if isinstance(names, BoundsRefusal):
                return names
            below: list[_Below] = []
            for name in names:
                found = self._inspect(held, name if relative is None else f"{relative}/{name}", depth)
                if isinstance(found, (PathRefusal, BoundsRefusal)):
                    return found
                if found is not None:
                    below.append(found)
            return below

    def _inspect(self, held: Folder, entry: str, depth: int) -> _Below | PathRefusal | BoundsRefusal | None:
        """The folder `entry`, the last part of it in `held`, to walk next, or None for a file; recorded either
        way. The token is checked first, then the path budget, and only then is it stat'ed."""
        if self.budgets.cancel.cancelled:
            return _cancelled()
        if self.budgets.path_too_long((*self.lead, entry)):
            return _exceeded(MAX_PATH_BYTES, "tree walk")
        found = held.stat(entry.rpartition("/")[2])
        if isinstance(found, PathRefusal):
            return found
        if not stat.S_ISDIR(found.st_mode):
            self.files.append(entry)
            return None
        if depth + 1 > self.budgets.max_walk_depth:
            return _exceeded(MAX_WALK_DEPTH, "tree walk")
        self.folders.append(entry)
        return (entry, depth + 1)

    def _names(self, held: Folder) -> list[str] | BoundsRefusal:
        """The folder's names from its held handle, listing no further than the entry budget or a set token."""
        names: list[str] = []
        with os.scandir(held.fd) as listing:
            for entry in listing:
                if self.budgets.cancel.cancelled:
                    return _cancelled()
                self.seen += 1
                if self.seen > self.budgets.max_walk_entries:
                    return _exceeded(MAX_WALK_ENTRIES, "tree walk")
                names.append(entry.name)
        return sorted(names)


def _join(base: str | None, relative: str | None) -> str | None:
    if base is None or relative is None:
        return relative if base is None else base
    return f"{base}/{relative}"


# --- the assembly and its cleanup ------------------------------------------------------------------------


def assemble[T](
    root: SafeRoot, budgets: Budgets, build: Callable[[Assembly, Budgets], T]
) -> T | PathRefusal | BoundsRefusal:
    """Run `build` in a new assembly folder, `ASSEMBLY_PREFIX` and 32 random hex digits, made directly in `root`,
    which must be the staging root, `.benchhand/staging/` (research R2), held open by the caller for the whole
    call, and give what it gives. A root of any other name is refused, as is a staging root whose held handle's
    `fstat` shows anything but a folder this user owns of mode exactly 0700; a token set first gives
    `storage.cancelled`, and a folder path past `max_path_bytes` `storage.budget_exceeded`. Each of these makes
    nothing, and no other folder is tried. The folder is made by `mkdir` of mode 0700 relative to the staging
    root's held handle and opened from it without following a link; the handle opened is refused untouched unless
    its own `fstat` shows it empty, this user's and exactly 0700. An `ENOSPC` or `EDQUOT` while the folder is
    made or `build` runs gives `storage.disk_full`, an `OperationCancelled` `storage.cancelled`, and a
    `PathRefusal` or `BoundsRefusal` that `build` returns is kept; on each of these the folder this call made is
    removed from the held handles and nothing is published (`_Owned.remove`). Any other error is raised, and the
    folder is left. A finished build's folder is kept, at `Assembly.path`."""
    if budgets.cancel.cancelled:
        return _cancelled()
    if root.name is not RootName.staging:
        return PathRefusal(_not_staging(), ())
    held = root.folder()
    if isinstance(held, PathRefusal):
        return held
    try:
        owned = _Owned.make(root, held, budgets)
    except BaseException:
        held.close()
        raise
    if not isinstance(owned, _Owned):
        held.close()
        return owned
    with owned:
        result = _build_in(Assembly(root, owned, budgets), budgets, build)
        if not isinstance(result, (PathRefusal, BoundsRefusal)):
            return result
        return _with_cleanup(result, _cleanup(owned, budgets))


def _build_in[T](
    assembly: Assembly, budgets: Budgets, build: Callable[[Assembly, Budgets], T]
) -> T | PathRefusal | BoundsRefusal:
    try:
        return build(assembly, budgets)
    except OperationCancelled:
        return _cancelled()
    except OSError as error:
        full = disk_full(error)
        if full is None:
            raise
        return full


def _with_cleanup(
    primary: PathRefusal | BoundsRefusal, cleanup: Finding | None
) -> PathRefusal | BoundsRefusal:
    """`primary`, kept as the result, with the finding of a cleanup that didn't finish beside it."""
    if cleanup is None:
        return primary
    return BoundsRefusal(primary.finding, cleanup)


def _cleanup(owned: _Owned, budgets: Budgets) -> Finding | None:
    """`owned.remove`, with an entry changed under it, a folder another local user could change
    (`storage.ancestry_unprotected`), a full disk or any other `OSError` given as its finding, never raised, so the
    primary refusal stays the result."""
    try:
        return owned.remove(budgets)
    except ancestry.Breach as breach:
        return refusal(breach, in_project=True).finding
    except OSError as error:
        if error.errno in _CHANGED_ERRNOS:
            return _changed()
        full = disk_full(error)
        return full.finding if full is not None else _cleanup_failed(error)


def _cleanup_failed(error: OSError) -> Finding:
    """`storage.cleanup_failed` for a cleanup stopped by `error`: a fixed message and at most the errno's name."""
    name = errno.errorcode.get(error.errno) if error.errno is not None else None
    suffix = f" ({name})" if name else ""
    return Finding(
        code=CLEANUP_FAILED,
        severity=Severity.warning,
        subject=_SUBJECT,
        message=f"The assembly folder's cleanup stopped on an error, so what it hadn't removed was left{suffix}.",
    )


def _identity(found: os.stat_result) -> tuple[int, int]:
    return (found.st_dev, found.st_ino)


class Assembly:
    """The assembly folder an `assemble` call made and holds, given to its build. Each entry the build makes in
    it through `create` or `make_folder` is checked first against the walk's budgets: a folder no deeper than
    `max_walk_depth` levels, no more than `max_walk_entries` entries in all, and no project-relative path past
    `max_path_bytes`. An entry that would pass one is refused with `storage.budget_exceeded` and not made, so the
    folder never holds more than its cleanup, or a walk of it, can take."""

    def __init__(self, root: SafeRoot, owned: _Owned, budgets: Budgets) -> None:
        self._root = root
        self._owned = owned
        self._budgets = budgets
        self._made: dict[tuple[str, ...], _Kind] = {}

    @property
    def parts(self) -> tuple[str, ...]:
        """The assembly folder's parts below its root."""
        return self._owned.folder.parts

    @property
    def path(self) -> str:
        """The assembly folder's path below its root, for a walk of it or its publish."""
        return "/".join(self.parts)

    def create(self, path: str, mode: int = _FILE_MODE) -> int | PathRefusal | BoundsRefusal:
        """`Folder.create` of the new regular file `path` below the assembly folder, in a folder that exists; the
        caller closes the handle."""
        parts = relative_parts(path)
        if isinstance(parts, PathRefusal):
            return parts
        over = self._admit(parts, len(parts) - 1)
        if over is not None:
            return over
        made = self._in(parts, lambda held: held.create(parts[-1], mode))
        if isinstance(made, int):
            self._made[parts] = "file"
        return made

    def make_folder(self, path: str) -> None | PathRefusal | BoundsRefusal:
        """`Folder.make_folder` of the folder `path` below the assembly folder, in a folder that exists; one this
        `Assembly` made already as a folder is kept and not counted again. A path it made as a file gives the
        refusal `Folder.make_folder` gives for an existing entry that isn't a folder, and nothing is made."""
        parts = relative_parts(path)
        if isinstance(parts, PathRefusal):
            return parts
        kind = self._made.get(parts)
        if kind == "folder":
            return None
        if kind == "file":
            return self._not_a_folder(parts)
        over = self._admit(parts, len(parts))
        if over is not None:
            return over
        made = self._in(parts, lambda held: held.make_folder(parts[-1]))
        if made is None:
            self._made[parts] = "folder"
        return made

    def _not_a_folder(self, parts: tuple[str, ...]) -> PathRefusal:
        """The refusal at `parts`, a file this `Assembly` made, that `Folder.make_folder` gives for it: the root's
        no-follow open of it as a folder, which makes nothing. A folder found there instead, or nothing, was put
        by another route, and is refused as an entry changed under the assembly."""
        try:
            found = self._root.folder("/".join((*self.parts, *parts)))
        except FileNotFoundError:
            return PathRefusal(_changed(), ())
        if isinstance(found, PathRefusal):
            return found
        found.close()
        return PathRefusal(_changed(), ())

    def _admit(self, parts: tuple[str, ...], level: int) -> BoundsRefusal | None:
        """A refusal if one more entry at `parts`, in or as a folder `level` levels below the assembly folder,
        would put the folder past a budget its cleanup and a walk of it keep."""
        if len(self._made) + 1 > self._budgets.max_walk_entries:
            return _exceeded(MAX_WALK_ENTRIES, "build in an assembly folder")
        if level > self._budgets.max_walk_depth:
            return _exceeded(MAX_WALK_DEPTH, "build in an assembly folder")
        if self._budgets.path_too_long((*self._root.parts, *self.parts, *parts)):
            return _exceeded(MAX_PATH_BYTES, "build in an assembly folder")
        return None

    def _in[R](self, parts: tuple[str, ...], act: Callable[[Folder], R | PathRefusal]) -> R | PathRefusal:
        """`act` on the folder that holds `parts`: the assembly folder's own handle, or a folder below it reached
        by the root's no-follow walk and checked to pass through the assembly folder this call holds."""
        if len(parts) == 1:
            return act(self._owned.folder)
        held = self._root.folder("/".join((*self.parts, *parts[:-1])))
        if isinstance(held, PathRefusal):
            return held
        with held:
            moved = self._owned.placed(self._owned.name)
            if moved is not None:
                return PathRefusal(moved, ())
            return act(held)


class _Owned:
    """The assembly folder this call made: the folder it was made in, its name there, and its own `Folder`,
    with the device and inode `fstat` gave on that `Folder`'s handle. Closed with the operation, its parent
    with it; the folder itself is kept unless `remove` removes it."""

    def __init__(
        self,
        parent: Folder,
        name: str,
        folder: Folder,
        identity: tuple[int, int],
        mount: object | None = None,
    ) -> None:
        self.parent = parent
        self.name = name
        self.folder = folder
        self.identity = identity
        self.mount = mount  # the mount `fstat` gave at creation; None when it can't be identified

    @classmethod
    def make(cls, root: SafeRoot, parent: Folder, budgets: Budgets) -> _Owned | PathRefusal | BoundsRefusal:
        """A new assembly folder in `parent`, the staging root's own held folder, made by
        `Folder.make_private_child` once `fstat` on `parent`'s handle shows a folder this user owns of mode exactly
        0700 and the new folder's path is checked against `max_path_bytes`; taken as this call's own if `fstat` on
        its opened handle shows it empty, this user's and exactly 0700."""
        if _shared(parent.fd):
            return PathRefusal(_staging_shared(), ())
        name = f"{ASSEMBLY_PREFIX}{secrets.token_hex(16)}"
        if budgets.path_too_long((*root.parts, *parent.parts, name)):
            return _exceeded(MAX_PATH_BYTES, "assembly folder")
        try:
            made = parent.make_private_child(name)
        except OSError as error:
            full = disk_full(error)
            if full is None:
                raise
            return full
        if isinstance(made, PathRefusal):
            return _with_cleanup(made, made.cleanup)
        try:
            found = os.fstat(made.fd)
            fresh = _fresh(made.fd, found)
        except BaseException:
            made.close()
            raise
        if not fresh:
            made.close()
            return PathRefusal(_not_made(), ())
        return cls(parent, name, made, _identity(found), _mount_or_none(made.fd))

    def remove(self, budgets: Budgets) -> Finding | None:
        """Remove the folder and everything in it, from its held handle, within the walk's budgets. Its name is
        checked to point at this folder before anything is removed and again before it is renamed aside; the
        aside name, random, is checked again before the folder is removed. A check that fails removes nothing
        more and gives its finding, as does a budget the removal goes past. Each rename and removal runs under
        `ancestry.mutating` with the chain of the folder it changes, so a folder another local user could change
        stops it with `ancestry.Breach`."""
        changed = self.placed(self.name)
        if changed is not None:
            return changed
        stopped = _Removal(budgets, acting=True, owned=(self.identity, self.mount)).empty(self.folder.held, 0)
        if stopped is not None:
            return stopped
        changed = self.placed(self.name)
        if changed is not None:
            return changed
        aside = f".assembly-removing-{secrets.token_hex(16)}"
        with ancestry.mutating(self.parent.held):
            os.rename(self.name, aside, src_dir_fd=self.parent.fd, dst_dir_fd=self.parent.fd)
        changed = self.placed(aside)
        if changed is not None:
            return changed
        # Same-owner identity is where this check stops: a same-user process counts as the user (FR-063).
        with ancestry.mutating(self.parent.held):
            os.rmdir(aside, dir_fd=self.parent.fd)
        return None

    def placed(self, name: str) -> Finding | None:
        """A finding unless the parent is still placed and `name` in it is this folder, by device and inode."""
        refused = self.parent.check()
        if refused is not None:
            return refused.finding
        try:
            found = os.stat(name, dir_fd=self.parent.fd, follow_symlinks=False)
        except FileNotFoundError:
            return _changed()
        return None if _identity(found) == self.identity else _changed()

    def close(self) -> None:
        try:
            self.folder.close()
        finally:
            self.parent.close()

    def __enter__(self) -> _Owned:
        return self

    def __exit__(
        self, kind: type[BaseException] | None, exc: BaseException | None, tb: TracebackType | None
    ) -> None:
        self.close()


def _shared(fd: int) -> bool:
    """Whether the staging folder held as `fd`, by `fstat` on that handle and never by a lookup of its name, is
    anything but a folder owned by this process's effective user, of mode exactly 0700: one another user could
    write into."""
    found = os.fstat(fd)
    if not stat.S_ISDIR(found.st_mode) or found.st_uid != os.geteuid():
        return True
    return stat.S_IMODE(found.st_mode) != _PRIVATE


def _mount_or_none(fd: int) -> object | None:
    """The mount of the folder held as `fd`, or None when this system can't identify it."""
    try:
        return ancestry.mount_of(fd)
    except ancestry.MountUnknown:
        return None


def _own_assembly(fd: int, identity: tuple[int, int], mount: object | None) -> bool:
    """Whether the folder held as `fd` is still this call's own assembly folder, by `fstat` on that handle: a
    folder this user owns, exactly 0700, with no ACL grant, on the mount and with the identity it had when this
    call made it. A mount that can't be identified is never the same."""
    found = os.fstat(fd)
    if not stat.S_ISDIR(found.st_mode) or found.st_uid != os.geteuid():
        return False
    if stat.S_IMODE(found.st_mode) != _PRIVATE or _identity(found) != identity or mount is None:
        return False
    if ancestry._leaf_acl(fd, found, True) is not None:
        return False
    return _mount_or_none(fd) == mount


def _fresh(fd: int, found: os.stat_result) -> bool:
    """Whether the folder held as `fd`, with `found` its `fstat`, is one a `mkdir` of this call could have just
    made: owned by this process's effective user, exactly 0700, and empty."""
    if found.st_uid != os.geteuid() or stat.S_IMODE(found.st_mode) != _PRIVATE:
        return False
    with os.scandir(fd) as listing:
        return next(iter(listing), None) is None


_TREE = Kind.FILE | Kind.FOLDER


def _leaf(held: ancestry.Held, name: str, kind: Kind = _TREE) -> Entry | None:
    """The entry `name` in the last folder of `held`, through the primitive for `REMOVE` at writer trust, None
    when it is gone. Its no-follow identity and its full leaf check (type, owner, mode, ACL, `st_dev`, mount) run
    here; one that fails raises `EntryRefused`, an `ancestry.Breach`, and is kept (finding 1, Q13)."""
    got = chain_entry(held, name, kind, Need.REMOVE)
    return got if isinstance(got, Entry) else None


class _Removal:
    """A bounded removal of a held folder's entries: the walk's depth and entry budgets, counted afresh."""

    def __init__(
        self,
        budgets: Budgets,
        *,
        acting: bool = False,
        owned: tuple[tuple[int, int], object | None] | None = None,
    ) -> None:
        self.budgets = budgets
        self.acting = acting
        self.owned = owned
        self.seen = 0

    def empty(self, held: ancestry.Held, depth: int) -> Finding | None:
        """The act pass over one folder, a batch (Q13): `ancestry.mutating` of the folder's chain once, on the
        descriptor this pass acquired itself, then each leaf's own identity and leaf check immediately before its
        own `unlinkat` on that descriptor."""
        with ancestry.mutating(held):
            names = self._names(held.fd)
            if isinstance(names, Finding):
                return names
            for name in names:
                stopped = self._remove(held, name, depth)
                if stopped is not None:
                    return stopped
        return None

    def count(self, held: ancestry.Held, depth: int) -> Finding | None:
        """The plan pass: walk the tree below the last folder of `held` against the budgets and remove nothing.
        Each folder passes the guarded walk (`ancestry.check`) before it is listed, each entry passes its leaf
        check, each listing counts its entries as it takes them and stops at the first past `max_walk_entries`,
        and a folder past `max_walk_depth` stops it."""
        ancestry.check(held)
        names = self._names(held.fd)
        if isinstance(names, Finding):
            return names
        for name in names:
            stopped = self._count_entry(held, name, depth)
            if stopped is not None:
                return stopped
        return None

    def _count_entry(self, held: ancestry.Held, name: str, depth: int) -> Finding | None:
        entry = _leaf(held, name)
        if entry is None:
            return None
        with entry:
            if not stat.S_ISDIR(entry.found.st_mode):
                return None
            return self._descend(held, name, entry.found, depth)

    def _descend(self, held: ancestry.Held, name: str, found: os.stat_result, depth: int) -> Finding | None:
        """The folder `name`, entered without following a link and compared with `found`, walked by this pass:
        the act pass empties it (`empty`), the plan pass counts it (`count`)."""
        if depth + 1 > self.budgets.max_walk_depth:
            return _exceeded(MAX_WALK_DEPTH, "cleanup" if self.acting else "removal").finding
        child = os.open(name, _FOLDER_FLAGS, dir_fd=held.fd)
        try:
            if _identity(os.fstat(child)) != _identity(found):
                return _changed() if self.acting else _moved()
            walk = self.empty if self.acting else self.count
            return walk(held.below((child,), (name,)), depth + 1)
        finally:
            os.close(child)

    def _names(self, fd: int) -> list[str] | Finding:
        names: list[str] = []
        with os.scandir(fd) as listing:
            for entry in listing:
                self.seen += 1
                if self.seen > self.budgets.max_walk_entries:
                    return _exceeded(MAX_WALK_ENTRIES, "cleanup").finding
                names.append(entry.name)
        return names

    def _remove(self, held: ancestry.Held, name: str, depth: int) -> Finding | None:
        """Remove `name` in the last folder of `held`, its leaf check run right before its own unlink: a file by
        `unlinkat`, a folder entered without following a link, emptied as its own batch, then removed under a fresh
        `ancestry.mutating` of this folder. A link, FIFO, device or socket, and a leaf another user owns or could
        write, refuses and is kept (finding 1).

        `owned`: the identity and mount of this call's own assembly folder (`_Owned.remove`). Only in that folder,
        checked by `fstat` on the held handle (this user's, exactly 0700, no ACL grant, the identity and mount it
        had when this call made it), could only this user have put an entry (FR-063): there a leaf that isn't a
        folder is removed as its own name, a link as the link, never opened. In any other folder, a link refuses
        (ruling 3)."""
        if self.owned is not None and _own_assembly(held.fd, *self.owned):
            try:
                found = os.stat(name, dir_fd=held.fd, follow_symlinks=False)
                if not stat.S_ISDIR(found.st_mode):
                    os.unlink(name, dir_fd=held.fd)
                    return None
            except FileNotFoundError:
                return None  # a name already gone is left gone
        entry = _leaf(held, name)
        if entry is None:
            return None
        with entry:
            if not stat.S_ISDIR(entry.found.st_mode):
                entry.unlink()
                return None
            stopped = self._descend(held, name, entry.found, depth)
        if stopped is not None:
            return stopped
        return _remove_emptied(held, name)


def _remove_emptied(held: ancestry.Held, name: str) -> None:
    """The `rmdir` of an emptied folder, under a fresh `ancestry.mutating` of its parent and a fresh leaf check."""
    with ancestry.mutating(held):
        emptied = _leaf(held, name, Kind.FOLDER)
        if emptied is not None:
            with emptied:
                emptied.unlink()
    return None


class WalkStopped(Exception):
    """A bounded walk of an existing folder that stopped, `remove_folder` or `listed`: `finding` is
    `storage.budget_exceeded`, naming the budget, or `storage.path_refused` for an entry moved while it was held,
    each with a fixed message. A stop at a budget comes before anything is removed."""

    def __init__(self, finding: Finding) -> None:
        super().__init__(finding.message)
        self.finding = finding


def listed(chain: ancestry.Held, budgets: Budgets) -> list[str]:
    """The names in the last folder of `chain`, an existing folder of storage's own state, after `ancestry.check`
    of the chain: counted as they are taken, and stopped with `WalkStopped` at the first past
    `storage.max_walk_entries`, so no listing of it is unbounded. A breach raises `ancestry.Breach`."""
    ancestry.check(chain)
    names = _Removal(budgets)._names(chain.fd)
    if isinstance(names, Finding):
        raise WalkStopped(names)
    return names


def remove_folders(folder: Folder, names: tuple[str, ...], budgets: Budgets) -> None:
    """Remove the existing folders `names` in `folder` and everything in them: a read-only plan pass over every
    tree first (each folder checked before it is listed, each leaf through the primitive, the budgets counted
    across all of them), then the act pass in held-descriptor batches (Q13). A leaf that fails its rules raises
    `ancestry.Breach` before anything is removed in the plan, or at that leaf in the act, and is kept; a budget or
    an entry moved while held raises `WalkStopped`. A name already gone is left gone; a retry once the cause is
    fixed removes what is left."""
    _remove_trees(folder.held, names, budgets)


def remove_folder(chain: ancestry.Held, name: str, budgets: Budgets) -> None:
    """COMPAT (PENDING_P2B): the old signature, for `flow/commits.py` and `record/store.py`, which still hold a raw
    chain. Routed through the same primitive plan and act as `remove_folders`, never the old unguarded walk."""
    _remove_trees(chain, (name,), budgets)


def _remove_trees(chain: ancestry.Held, names: tuple[str, ...], budgets: Budgets) -> None:
    plan = _Removal(budgets)
    for name in names:
        _tree_pass(chain, name, lambda held: plan.count(held, 0))
    for name in names:
        removal = _Removal(budgets, acting=True)
        if _tree_pass(chain, name, lambda held, removal=removal: removal.empty(held, 0)):
            _remove_emptied(chain, name)


def _tree_pass(chain: ancestry.Held, name: str, walk: Callable[[ancestry.Held], Finding | None]) -> bool:
    """`walk` over the folder `name` held through the primitive; False when it is gone."""
    entry = _leaf(chain, name, Kind.FOLDER)
    if entry is None:
        return False
    with entry:
        try:
            fd = os.open(name, _FOLDER_FLAGS, dir_fd=chain.fd)
        except FileNotFoundError:
            return False
        try:
            if _identity(os.fstat(fd)) != _identity(entry.found):
                raise WalkStopped(_moved())
            stopped = walk(chain.below((fd,), (name,)))
            if stopped is not None:
                raise WalkStopped(stopped)
        finally:
            os.close(fd)
    return True
