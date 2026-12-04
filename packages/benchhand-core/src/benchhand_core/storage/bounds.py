# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Bounded storage I/O: the budgets of a manifest parse and a tree walk, and the refusals of a full disk and a
cancellation (spec 003, FR-064; research R17, R18; plan-review S4; CWE-400, CWE-703).

`Budgets` holds research R17's byte, entry and depth budgets, read from the limit registry (research R18), and a
`CancelToken`. `read_manifest` reads a `record/bundle-manifest` document through `storage.paths`' no-follow open,
at most its byte budget plus one byte, and parses it with its generated model, as the flow commit reader does; a
manifest past its byte or entry budget gives `storage.budget_exceeded`, naming the budget, and is never parsed
or treated as absent. `walk` lists a folder below a `SafeRoot` and every folder under it, each one reached by the
root's no-follow walk from its held handle, and stops with `storage.budget_exceeded` at the first entry or level
past its budget, or with `storage.cancelled` when the token is set. `assemble` runs one operation in its own
assembly folder: an `ENOSPC` or `EDQUOT` gives `storage.disk_full`, and a cancellation, raised as
`OperationCancelled` by `Budgets.checkpoint`, gives `storage.cancelled`. Either way the assembly folder is
removed through `walk` and `SafeRoot.remove`, and nothing outside it is touched.

A finding here holds a fixed message, the budget's name and at most an errno's symbolic name: never a record
value, a host path or an operating system's error text. A path refused on the way is `storage.paths`'
`PathRefusal`, returned as it is. Any other `OSError`, an absent file included, is raised.

What this module does not guard against (single-user threat model, FR-063):

- A manifest's entries are counted after its parse: the byte budget bounds the parse's input, so an entry count
  past its budget costs at most one parse of a document within the byte budget.
- A folder's entries are listed from its held handle (`os.scandir` on `Folder.fd`, as `storage.state` lists a
  state subfolder), as `SafeRoot` has no listing of its own; each entry is then checked by `Folder.stat`, which
  refuses a link or anything but a regular file or a folder.
- `assemble` refuses an assembly folder that already exists, so it removes only a folder it made. Another
  process of this user that makes the same name between that check and the folder's creation has its folder
  taken as the operation's own; callers name an assembly folder with a random token.
- A cleanup that meets a refusal, or a cleanup past the walk's budget, stops there and reports it beside the
  refusal; what it hadn't removed stays for spec 004's start-time cleanup. An `OSError` during the cleanup is
  raised.
"""

from __future__ import annotations

import errno
import os
import stat
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace

from benchhand_contracts import Finding
from benchhand_contracts.models.common.finding_schema import Severity
from benchhand_contracts.models.record.bundle_manifest_schema import (
    BenchhandSealedBundleManifestManifestJson as BundleManifest,
)

from benchhand_core.config.limits import LimitValue
from benchhand_core.storage.limits import ENTRIES
from benchhand_core.storage.paths import Folder, PathRefusal, SafeRoot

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
    "remove_assembly",
    "walk",
]

BUDGET_EXCEEDED = "storage.budget_exceeded"
DISK_FULL = "storage.disk_full"
CANCELLED = "storage.cancelled"

MAX_MANIFEST_BYTES = "storage.max_manifest_bytes"
MAX_MANIFEST_ENTRIES = "storage.max_manifest_entries"
MAX_WALK_DEPTH = "storage.max_walk_depth"
MAX_WALK_ENTRIES = "storage.max_walk_entries"

_SUBJECT = "project storage"
_FULL_ERRNOS = frozenset({errno.ENOSPC, errno.EDQUOT})
_CHUNK = 1 << 20  # one read's most bytes; a parse never asks for more than its budget plus one byte in all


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
            cancel=cancel or CancelToken(),
        )

    def checkpoint(self) -> None:
        """Raise `OperationCancelled` if the token is set; call it between files and before each publish step."""
        if self.cancel.cancelled:
            raise OperationCancelled


@dataclass(frozen=True)
class BoundsRefusal:
    """A stop of FR-064: its finding, `storage.budget_exceeded`, `storage.disk_full` or `storage.cancelled`, and
    the finding of an assembly cleanup that didn't finish, if one didn't. Returned, never raised."""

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
    every key of `files`, `inputs` and `parts` and every item of `binaries`, is refused. One that breaks its
    contract raises pydantic's `ValidationError`; an absent one, `FileNotFoundError`."""
    fd = folder.open(name)
    if isinstance(fd, PathRefusal):
        return fd
    try:
        raw = _read_at_most(fd, budgets.max_manifest_bytes + 1)
    finally:
        os.close(fd)
    if len(raw) > budgets.max_manifest_bytes:
        return _exceeded(MAX_MANIFEST_BYTES, "manifest")
    manifest = BundleManifest.model_validate_json(raw)
    if _entries(manifest) > budgets.max_manifest_entries:
        return _exceeded(MAX_MANIFEST_ENTRIES, "manifest")
    return manifest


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


def _entries(manifest: BundleManifest) -> int:
    return sum(
        len(listed or ()) for listed in (manifest.files, manifest.inputs, manifest.parts, manifest.binaries)
    )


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
    `storage.cancelled` before the next folder. A link or anything but a regular file or a folder is refused."""
    return _Walk(root, path, budgets).run()


class _Walk:
    def __init__(self, root: SafeRoot, path: str | None, budgets: Budgets) -> None:
        self.root = root
        self.base = path
        self.budgets = budgets
        self.seen = 0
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

    def _names(self, held: Folder) -> list[str] | BoundsRefusal:
        """The folder's names from its held handle, listing no further than the entry budget."""
        names: list[str] = []
        with os.scandir(held.fd) as listing:
            for entry in listing:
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


def remove_assembly(root: SafeRoot, path: str, budgets: Budgets) -> None | PathRefusal | BoundsRefusal:
    """Remove the folder `path` of `root` and everything `walk` finds below it, each file and then each folder
    from the deepest up, through `SafeRoot.remove`. The walk keeps its budgets and ignores the token: a
    cleanup isn't cancelled. Nothing above or beside `path` is touched."""
    tree = walk(root, path, replace(budgets, cancel=CancelToken()))
    if not isinstance(tree, Tree):
        return tree
    for relative in (*tree.files, *reversed(tree.folders)):
        removed = root.remove(f"{path}/{relative}")
        if removed is not None:
            return removed
    return root.remove(path)


def assemble[T](
    root: SafeRoot, path: str, budgets: Budgets, build: Callable[[Folder, Budgets], T]
) -> T | PathRefusal | BoundsRefusal:
    """Run `build` in the new assembly folder `path` of `root`, made with its absent parents, and give what it
    gives. An `ENOSPC` or `EDQUOT` that `build` raises gives `storage.disk_full`, and an `OperationCancelled`,
    or a token set before the folder is made, `storage.cancelled`; either way the assembly folder is removed
    (`remove_assembly`) and nothing is published. A folder already at `path` raises `FileExistsError`, so the
    cleanup only ever removes a folder this call made. Any other error is raised, and the folder is left."""
    if budgets.cancel.cancelled:
        return _cancelled()
    _absent(root, path)
    held = root.folder(path, create=True)
    if isinstance(held, PathRefusal):
        return held
    try:
        with held:
            return build(held, budgets)
    except OperationCancelled:
        refusal = _cancelled()
    except OSError as error:
        full = disk_full(error)
        if full is None:
            raise
        refusal = full
    cleanup = remove_assembly(root, path, budgets)
    return replace(refusal, cleanup=None if cleanup is None else cleanup.finding)


def _absent(root: SafeRoot, path: str) -> None:
    try:
        found = root.stat(path)
    except FileNotFoundError:
        return
    if isinstance(found, PathRefusal):
        return  # the folder's own walk below refuses it again and gives the refusal
    raise FileExistsError(errno.EEXIST, "the assembly folder already exists")
