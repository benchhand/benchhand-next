# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Bounded storage I/O: the budgets of a manifest parse and a tree walk, and the refusals of a full disk and a
cancellation (spec 003, FR-064; research R17, R18; plan-review S4; CWE-400, CWE-703, CWE-367, CWE-59).

`Budgets` holds research R17's byte, entry and depth budgets, read from the limit registry (research R18), and a
`CancelToken`. `read_manifest` reads a `record/bundle-manifest` document through `storage.paths`' no-follow open,
at most its byte budget plus one byte. Before its generated model parses it, a scan of the bounded bytes' JSON
tokens counts its entries, every member of `files`, `inputs` and `parts` and every item of `binaries`, without
building a value, and stops at the entry budget plus one; the scan uses only the standard library's `re` and
`json`. A manifest past its byte or entry budget gives `storage.budget_exceeded`, naming the budget, even when it
also breaks its contract, and is never parsed or treated as absent. `walk` lists a folder below a `SafeRoot` and
every folder under it, each one reached by the root's no-follow walk from its held handle, and stops with
`storage.budget_exceeded` at the first entry or level past its budget, or with `storage.cancelled` when the
token is set, checked before each folder, at each listed entry and before the walk returns. An entry whose
project-relative path (`SafeRoot.parts` and the walk's parts, joined with `/`, as `os.fsencode` bytes) is longer
than `max_path_bytes` is refused before it is stat'ed or entered, as descriptor-relative opens never meet the
OS's own limit.

`assemble` runs one operation in its own assembly folder. It makes the folder with an exclusive `mkdir`, so a
folder already at its name raises `FileExistsError` and is never taken as its own, opens it without following a
link, and holds that handle, checked against the name by device and inode, for the operation's life. An
`ENOSPC` or `EDQUOT` while the folder is made or while the operation runs gives `storage.disk_full`, an
`OperationCancelled`, raised by `Budgets.checkpoint`, gives `storage.cancelled`, and a refusal the operation
returns is given as it is. On any of these the folder is removed from its held handle: each entry is removed
relative to its folder's handle, a link with `unlinkat` as the link itself, never followed, and each folder
entered without following a link, within the walk's budgets. Before anything is removed, and again before the
folder itself goes, its name must still point at the folder this call made; a folder found in its place is
refused and nothing more is removed. The folder is renamed to a random name beside it, checked again there, and
only then removed. A cleanup that stops gives its finding beside the primary refusal, which stays the result.

A finding here holds a fixed message, the budget's name and at most an errno's symbolic name: never a record
value, a host path or an operating system's error text. A path refused on the way is `storage.paths`'
`PathRefusal`, returned as it is. Any other `OSError`, an absent file included, is raised.

What this module does not guard against (single-user threat model, FR-063):

- A folder's entries are listed from its held handle (`os.scandir` on `Folder.fd`, as `storage.state` lists a
  state subfolder), as `SafeRoot` has no listing of its own; each entry the walk meets is then checked by
  `Folder.stat`, which refuses a link or anything but a regular file or a folder. No name is resolved by path.
- The manifest's entry scan counts a key given twice each time it is given, so a manifest whose parse would
  keep fewer entries can be refused: the count never falls below the parse's.
- A cleanup past the walk's budget, or one that meets an entry moved or replaced while it ran, stops there and
  reports it beside the primary refusal; what it hadn't removed stays for spec 004's start-time cleanup. Any
  other `OSError` during the cleanup, apart from a full disk, is raised.
"""

from __future__ import annotations

import errno
import itertools
import json
import os
import re
import secrets
import stat
import threading
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from types import TracebackType

from benchhand_contracts import Finding
from benchhand_contracts.models.common.finding_schema import Severity
from benchhand_contracts.models.record.bundle_manifest_schema import (
    BenchhandSealedBundleManifestManifestJson as BundleManifest,
)

from benchhand_core.config.limits import LimitValue
from benchhand_core.storage.limits import ENTRIES
from benchhand_core.storage.paths import PATH_REFUSED, Folder, PathRefusal, SafeRoot, relative_parts

__all__ = [
    "BUDGET_EXCEEDED",
    "CANCELLED",
    "DISK_FULL",
    "BoundsRefusal",
    "Budgets",
    "CancelToken",
    "OperationCancelled",
    "Tree",
    "assemble",
    "disk_full",
    "read_manifest",
    "walk",
]

BUDGET_EXCEEDED = "storage.budget_exceeded"
DISK_FULL = "storage.disk_full"
CANCELLED = "storage.cancelled"

MAX_MANIFEST_BYTES = "storage.max_manifest_bytes"
MAX_MANIFEST_ENTRIES = "storage.max_manifest_entries"
MAX_WALK_DEPTH = "storage.max_walk_depth"
MAX_WALK_ENTRIES = "storage.max_walk_entries"
MAX_PATH_BYTES = "storage.max_path_bytes"

_SUBJECT = "project storage"
_FULL_ERRNOS = frozenset({errno.ENOSPC, errno.EDQUOT})
_CHUNK = 1 << 20  # one read's most bytes; a parse never asks for more than its budget plus one byte in all

# What a removal meets when another process changed an entry under it: gone, a link or a file where a folder was,
# a folder where a file was, or a folder that gained an entry. The cleanup stops there and reports it.
_CHANGED_ERRNOS = frozenset(
    {errno.ENOENT, errno.ELOOP, errno.EMLINK, errno.ENOTDIR, errno.EISDIR, errno.ENOTEMPTY, errno.EEXIST}
)
_FOLDER_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
_FOLDER_MODE = 0o777  # an assembly folder takes the umask, as `storage.paths` makes a project folder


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


@dataclass(frozen=True)
class BoundsRefusal:
    """A stop of FR-064: its finding, `storage.budget_exceeded`, `storage.disk_full` or `storage.cancelled`, and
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
    One that breaks its contract raises pydantic's `ValidationError`; an absent one, `FileNotFoundError`."""
    fd = folder.open(name)
    if isinstance(fd, PathRefusal):
        return fd
    try:
        raw = _read_at_most(fd, budgets.max_manifest_bytes + 1)
    finally:
        os.close(fd)
    if len(raw) > budgets.max_manifest_bytes:
        return _exceeded(MAX_MANIFEST_BYTES, "manifest")
    if _more_than(_entry_starts(raw), budgets.max_manifest_entries):
        return _exceeded(MAX_MANIFEST_ENTRIES, "manifest")
    return BundleManifest.model_validate_json(raw)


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
# One JSON token: a string with its escapes, a bracket, a colon or a comma, or a number or a literal. Whitespace
# between tokens is skipped; valid JSON has nothing else outside its strings.
_TOKEN = re.compile(rb'"(?:[^"\\]|\\.)*"|[\[\]{}:,]|[^\s"\[\]{}:,]+', re.DOTALL)
_OPEN_OBJECT, _OPEN_ARRAY, _COLON, _COMMA, _QUOTE = b'{[:,"'
_OPENS = frozenset(b"{[")
_CLOSES = frozenset(b"}]")


def _entry_starts(raw: bytes) -> Iterator[None]:
    """One item for each manifest entry in `raw`, found as it is scanned (`_EntryScan`)."""
    return _EntryScan().entries(raw)


class _EntryScan:
    """The entries of a manifest's counted keys, from its JSON tokens alone: the members of an object, and the
    items of an array, that is the value of `files`, `inputs`, `parts` or `binaries` in the top-level object.
    It keeps a level count and the kinds of the two outer levels, never a value, and a key is decoded only at
    the top level, so `"fil\\u0065s"` counts as `files`. Malformed JSON is only scanned; its parse refuses it."""

    def __init__(self) -> None:
        self.depth = 0
        self.kinds: list[int] = []  # the opening byte of the containers at levels 1 and 2
        self.pending: bytes | None = None  # the last string at level 1, a key once its colon follows
        self.key: str | None = None  # the last key at level 1
        self.counted = False  # the container at level 2 is a counted key's value

    def entries(self, raw: bytes) -> Iterator[None]:
        for token in _TOKEN.finditer(raw):
            if self._step(raw[token.start()], token):
                yield None

    def _step(self, lead: int, token: re.Match[bytes]) -> bool:
        """Whether `token`, whose first byte is `lead`, starts an entry."""
        if lead in _OPENS:
            return self._open(lead)
        if lead in _CLOSES:
            self._close()
            return False
        if lead == _COLON:
            return self._colon()
        if lead == _COMMA:
            return False
        if self.depth == 1 and lead == _QUOTE:
            self.pending = token.group()
        return self._in_counted(_OPEN_ARRAY)

    def _in_counted(self, kind: int) -> bool:
        return self.depth == 2 and self.counted and self.kinds[1] == kind

    def _open(self, lead: int) -> bool:
        entry = self._in_counted(_OPEN_ARRAY)
        self.depth += 1
        if self.depth <= 2:
            self.kinds.append(lead)
        if self.depth == 2:
            self.counted = self.key in _COUNTED
        return entry

    def _close(self) -> None:
        if 0 < self.depth <= 2:
            self.kinds.pop()
        self.depth = max(self.depth - 1, 0)

    def _colon(self) -> bool:
        if self.depth == 1:
            self.key = _decoded(self.pending)
            self.pending = None
            return False
        return self._in_counted(_OPEN_OBJECT)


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
    """Every folder and regular file below the folder `path` of `root`, the root itself for None. A folder more
    than `max_walk_depth` levels below it, or an entry past `max_walk_entries`, stops the walk with
    `storage.budget_exceeded` before it is entered or listed further; a set token stops it with
    `storage.cancelled`, checked before each folder, at each listed entry and before the walk returns. A link or
    anything but a regular file or a folder is refused."""
    return _Walk(root, path, budgets).run()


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

    def _list(
        self, relative: str | None, depth: int
    ) -> list[tuple[str | None, int]] | PathRefusal | BoundsRefusal:
        """The folders below `relative` to walk next, each file and folder recorded."""
        held = self.root.folder(_join(self.base, relative))
        if isinstance(held, PathRefusal):
            return held
        with held:
            names = self._names(held)
            if isinstance(names, BoundsRefusal):
                return names
            below: list[tuple[str | None, int]] = []
            for name in names:
                entry = name if relative is None else f"{relative}/{name}"
                if self._too_long(entry):
                    return _exceeded(MAX_PATH_BYTES, "tree walk")
                found = held.stat(name)
                if isinstance(found, PathRefusal):
                    return found
                if not stat.S_ISDIR(found.st_mode):
                    self.files.append(entry)
                    continue
                if depth + 1 > self.budgets.max_walk_depth:
                    return _exceeded(MAX_WALK_DEPTH, "tree walk")
                self.folders.append(entry)
                below.append((entry, depth + 1))
            return below

    def _too_long(self, entry: str) -> bool:
        """Whether the entry's project-relative path, its parts joined with `/` and encoded as `os.fsencode`
        does (the bytes the OS holds, a surrogate-escaped name included), is past `max_path_bytes`. Descriptor-relative
        opens never meet the OS's whole-path limit, so the walk applies it itself."""
        return len(os.fsencode("/".join((*self.lead, entry)))) > self.budgets.max_path_bytes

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
    root: SafeRoot, path: str, budgets: Budgets, build: Callable[[Folder, Budgets], T]
) -> T | PathRefusal | BoundsRefusal:
    """Run `build` in the new assembly folder `path` of `root`, made with its absent parents, and give what it
    gives. A folder already at `path` raises `FileExistsError`, and a token set before the folder is made gives
    `storage.cancelled` with nothing made. An `ENOSPC` or `EDQUOT` while the folder is made or `build` runs gives
    `storage.disk_full`, an `OperationCancelled` `storage.cancelled`, and a `PathRefusal` or `BoundsRefusal`
    that `build` returns is kept; on each of these the folder this call made is removed and nothing is published
    (`_Owned.remove`). Any other error is raised, and the folder is left."""
    if budgets.cancel.cancelled:
        return _cancelled()
    try:
        owned = _Owned.make(root, path)
    except OSError as error:
        full = disk_full(error)
        if full is None:
            raise
        return full
    if isinstance(owned, PathRefusal):
        return owned
    with owned:
        result = _build_in(owned, root, path, budgets, build)
        if not isinstance(result, (PathRefusal, BoundsRefusal)):
            return result
        return _with_cleanup(result, _cleanup(owned, budgets))


def _build_in[T](
    owned: _Owned, root: SafeRoot, path: str, budgets: Budgets, build: Callable[[Folder, Budgets], T]
) -> T | PathRefusal | BoundsRefusal:
    try:
        held = owned.hold(root, path)
        if isinstance(held, PathRefusal):
            return held
        with held:
            return build(held, budgets)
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
    """`owned.remove`, with an entry changed under it or a full disk given as its finding."""
    try:
        return owned.remove(budgets)
    except OSError as error:
        if error.errno in _CHANGED_ERRNOS:
            return _changed()
        full = disk_full(error)
        if full is None:
            raise
        return full.finding


def _identity(found: os.stat_result) -> tuple[int, int]:
    return (found.st_dev, found.st_ino)


class _Owned:
    """The assembly folder this call made: its parent folder held, its name in it, and its own handle with the
    device and inode it had when it was made. Closed with the operation; the folder itself is kept unless
    `remove` removes it."""

    def __init__(self, parent: Folder, name: str, fd: int, identity: tuple[int, int]) -> None:
        self.parent = parent
        self.name = name
        self.fd = fd
        self.identity = identity

    @classmethod
    def make(cls, root: SafeRoot, path: str) -> _Owned | PathRefusal:
        """The folder `path`, made by an exclusive `mkdir` in its parent, made with its absent parents. An
        existing name raises `FileExistsError`; a folder that isn't the one made when it is opened is refused."""
        parts = relative_parts(path)
        if isinstance(parts, PathRefusal):
            return parts
        *above, name = parts
        parent = root.folder("/".join(above) or None, create=True)
        if isinstance(parent, PathRefusal):
            return parent
        try:
            made = _make_folder(parent.fd, name)
        except BaseException:
            parent.close()
            raise
        if made is None:
            parent.close()
            return PathRefusal(_changed(), ())
        return cls(parent, name, *made)

    def hold(self, root: SafeRoot, path: str) -> Folder | PathRefusal:
        """The folder as `root`'s `Folder`, with the root's access checked for it, refused unless it is the one
        this call made."""
        held = root.folder(path, create=True)
        if isinstance(held, PathRefusal):
            return held
        if _identity(os.fstat(held.fd)) != self.identity:
            held.close()
            return PathRefusal(_changed(), ())
        return held

    def remove(self, budgets: Budgets) -> Finding | None:
        """Remove the folder and everything in it, from its held handle, within the walk's budgets. Its name is
        checked to point at this folder before anything is removed and again before it is renamed aside; the
        aside name, random, is checked again before the folder is removed. A check that fails removes nothing
        more and gives its finding, as does a budget the removal goes past."""
        changed = self._placed(self.name)
        if changed is not None:
            return changed
        stopped = _Removal(budgets).empty(self.fd, 0)
        if stopped is not None:
            return stopped
        changed = self._placed(self.name)
        if changed is not None:
            return changed
        aside = f".assembly-removing-{secrets.token_hex(16)}"
        os.rename(self.name, aside, src_dir_fd=self.parent.fd, dst_dir_fd=self.parent.fd)
        changed = self._placed(aside)
        if changed is not None:
            return changed
        os.rmdir(aside, dir_fd=self.parent.fd)
        return None

    def _placed(self, name: str) -> Finding | None:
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
            os.close(self.fd)
        finally:
            self.parent.close()

    def __enter__(self) -> _Owned:
        return self

    def __exit__(
        self, kind: type[BaseException] | None, exc: BaseException | None, tb: TracebackType | None
    ) -> None:
        self.close()


def _make_folder(parent: int, name: str) -> tuple[int, tuple[int, int]] | None:
    """The new folder `name` in `parent`, made exclusively and opened without following a link, and its device
    and inode when made; None when the folder opened isn't the one made."""
    os.mkdir(name, _FOLDER_MODE, dir_fd=parent)
    made = _identity(os.stat(name, dir_fd=parent, follow_symlinks=False))
    try:
        fd = os.open(name, _FOLDER_FLAGS, dir_fd=parent)
    except OSError as error:
        if error.errno in _CHANGED_ERRNOS:
            return None
        raise
    if _identity(os.fstat(fd)) != made:
        os.close(fd)
        return None
    return fd, made


class _Removal:
    """A bounded removal of a held folder's entries: the walk's depth and entry budgets, counted afresh."""

    def __init__(self, budgets: Budgets) -> None:
        self.budgets = budgets
        self.seen = 0

    def empty(self, fd: int, depth: int) -> Finding | None:
        """Remove every entry of the folder held as `fd`, `depth` levels below the assembly folder."""
        names = self._names(fd)
        if isinstance(names, Finding):
            return names
        for name in names:
            stopped = self._remove(fd, name, depth)
            if stopped is not None:
                return stopped
        return None

    def _names(self, fd: int) -> list[str] | Finding:
        names: list[str] = []
        with os.scandir(fd) as listing:
            for entry in listing:
                self.seen += 1
                if self.seen > self.budgets.max_walk_entries:
                    return _exceeded(MAX_WALK_ENTRIES, "cleanup").finding
                names.append(entry.name)
        return names

    def _remove(self, fd: int, name: str, depth: int) -> Finding | None:
        """Remove `name` in the folder `fd`: anything but a folder with `unlinkat`, a link as the link itself, and
        a folder, entered without following a link, emptied and then removed."""
        found = os.stat(name, dir_fd=fd, follow_symlinks=False)
        if not stat.S_ISDIR(found.st_mode):
            os.unlink(name, dir_fd=fd)
            return None
        if depth + 1 > self.budgets.max_walk_depth:
            return _exceeded(MAX_WALK_DEPTH, "cleanup").finding
        child = os.open(name, _FOLDER_FLAGS, dir_fd=fd)
        try:
            if _identity(os.fstat(child)) != _identity(found):
                return _changed()
            stopped = self.empty(child, depth + 1)
        finally:
            os.close(child)
        if stopped is not None:
            return stopped
        os.rmdir(name, dir_fd=fd)
        return None
