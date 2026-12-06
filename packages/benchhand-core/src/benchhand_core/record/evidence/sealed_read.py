# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Read each sealed bundle the frozen version relies on, and the ledger files the inventory holds, once and by
handle (spec 007 FR-034 to FR-039, spec 003 FR-063; bhn-xbm5).

A relied-on bundle is a bundle a ledger entry cites or a finding disposition's producer bundle. Each is opened
from the held `hw/` root without following a link, and every folder in it is held open and listed from its own
handle (`storage.paths.Folder.entries`). Membership is an exact comparison of the manifest's keys with the names
listed: no case folding and no Unicode normalisation, so a case alias or a name whose Unicode form the file
system changed is refused, never opened under another spelling. Each listed file the manifest names is opened
once from its held folder; its sha256, size and stability come from that one handle, and a file listed and then
gone, or one that changed while it was read, gives `evidence.read_changed`. Each held folder is fstat'ed before
its listing and again after the bundle's last read, and the held chain is checked still placed.

A folder identity, `(st_dev, st_ino)` from the fstat of a held handle, that two relied-on bundles share, the same
folder under two names included, refuses both before either is read. A bundle that does not verify supplies no
file state and no hash: every path inside it is withheld. The ledger files are compared exactly against the
listing of their folder; only a listed absence is optional, and any other fault refuses the inventory.

Accepted gap (G1, spec 003 FR-063): the listing and the opens are not one atomic snapshot. The folder fstats miss
a rename that lands in the same timestamp tick as the folder's previous change (HFS+ keeps times to 1 s) and a
change on a file system that does not update folder times. Only the user who owns `hw/` can rename inside it
during a read, and spec 003 places a same-user swap outside the single-user threat model.
"""

from __future__ import annotations

import errno
import hashlib
import json
import os
import posixpath
import unicodedata
from collections.abc import Iterator, Mapping, Sequence
from contextlib import ExitStack
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO, Any

from benchhand_core.record import contracts, documents
from benchhand_core.record.evidence.built import DigestRefusal, FileState
from benchhand_core.record.evidence.digest import LEDGER_FILES, MANIFEST
from benchhand_core.record.evidence.paths import SEALED_ROOT
from benchhand_core.storage.layout import ProjectLayout
from benchhand_core.storage.paths import (
    EntryKind,
    Folder,
    PathRefusal,
    ProjectAnchor,
    RootName,
    SafeRoot,
    relative_parts,
)

HASH_MISMATCH = "evidence.hash_mismatch"  # a payload's bytes differ from its manifest entry (FR-039)
NOT_REGULAR = "evidence.not_regular"  # a link, or a file that is not regular (FR-039)
BUNDLE_SEAL = (
    "evidence.bundle_seal"  # any other way the bundle does not verify: missing, unreadable, unlisted
)
READ_CHANGED = "evidence.read_changed"  # a file or folder changed or went away while it was read (FR-039)
LEDGER_UNREAD = "evidence.ledger_unread"  # a ledger file the inventory holds does not read as listed
LINKED_BUNDLE = "it lies behind a symbolic link, or a part of its path is no folder"
MOVED = "it was moved or replaced while it was read"
UNICODE_FORM = (
    "a payload's name does not match its manifest: the name's Unicode form changed on this file system; seal "
    "the bundle again from the files as stored here"
)
WITHHELD = "is in a bundle that does not verify"
VARIANT = "its name differs in case or Unicode form from the ledger file's name"
_ODD = "it holds a symbolic link, a special file or an unsafe name"
_UNLISTED_FOLDER = "a folder in it does not list"
_CHUNK = 1 << 16


@dataclass(frozen=True)
class SealFault:
    """One way a relied-on bundle does not verify: its finding code and a fixed text that quotes no name from
    disk, no host path and no OS error text."""

    code: str
    problem: str
    # UNSEALED, or MALFORMED for a manifest that does not parse, is nested too deep or breaks its contract
    refusal: DigestRefusal = DigestRefusal.UNSEALED


@dataclass(frozen=True)
class SealedBundle:
    """One relied-on bundle as read: its faults, and the state of each file read in it, keyed by project path.
    A bundle with a fault supplies no file state."""

    faults: tuple[SealFault, ...]
    files: Mapping[str, FileState] = field(default_factory=dict)


@dataclass(frozen=True)
class LedgerRead:
    """The ledger files the inventory holds: the state of each one its folder lists, or a refusal, and the fault
    of each refused one. A ledger file its folder's listing does not show is absent and in neither."""

    states: dict[str, FileState] = field(default_factory=dict)
    faults: dict[str, SealFault] = field(default_factory=dict)


def safe_name(name: str) -> bool:
    """Whether a file or folder name read from a listing can name a project path: not empty, `.` or `..`, no
    separator or NUL, and strict UTF-8 (a POSIX name that is not decodes to a lone surrogate, which no
    finding or digest can carry)."""
    if not name or name in (".", "..") or any(char in name for char in "/\\\0"):
        return False
    try:
        name.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def unread(what: str, error: OSError) -> SealFault:
    """The fault of a read that raised: missing, or unreadable with the errno's symbolic name only."""
    if isinstance(error, FileNotFoundError):
        return SealFault(BUNDLE_SEAL, f"{what} is missing")
    return SealFault(
        BUNDLE_SEAL, f"{what} does not read ({errno.errorcode.get(error.errno or 0, 'no errno')})"
    )


def bundle_parts(bundle: str) -> tuple[str, ...] | None:
    """The parts of a relied-on bundle's project path below `hw/`, by the walk's own rule; None for a path that
    is not one (a backslash is refused, as Finding.path's display rule does)."""
    parts = relative_parts(bundle) if "\\" not in bundle else None
    if not isinstance(parts, tuple) or len(parts) < 2 or parts[0] != SEALED_ROOT:
        return None
    return parts[1:]


# --- one read of one file ---------------------------------------------------------------------------------


def _chunks(stream: IO[bytes]) -> Iterator[bytes]:
    """The bytes of an open file, chunk by chunk: the seam the stability tests patch."""
    while chunk := stream.read(_CHUNK):
        yield chunk


@dataclass(frozen=True)
class _Observed:
    sha256: str
    data: bytes | None


def _unstable(before: os.stat_result, after: os.stat_result, count: int) -> bool:
    """Whether a read is not of one unchanged file (FR-039): its size, mtime or identity moved between the two
    fstats, the bytes read are not its size, or it was unlinked during the read."""
    shape = (before.st_size, before.st_mtime_ns, before.st_ino, before.st_dev)
    return count != before.st_size or after.st_nlink == 0 or shape != _shape(after)


def _shape(found: os.stat_result) -> tuple[int, int, int, int]:
    return (found.st_size, found.st_mtime_ns, found.st_ino, found.st_dev)


def _hashed(fd: int, *, keep: bool) -> tuple[os.stat_result, os.stat_result, int, Any, bytes | None]:
    with os.fdopen(fd, "rb") as stream:
        before = os.fstat(fd)
        digest, count, kept = hashlib.sha256(), 0, []
        for chunk in _chunks(stream):
            digest.update(chunk)
            count += len(chunk)
            if keep:
                kept.append(chunk)
        after = os.fstat(fd)
    return before, after, count, digest, b"".join(kept) if keep else None


def read_once(folder: Folder, name: str, what: str, *, keep: bool = False) -> _Observed | SealFault:
    """The listed file `name` in the held `folder`, opened once without following a link and hashed from that
    handle, with its bytes when `keep`; or its fault. A listed file whose open finds it gone changed while it
    was read: it is never read as absent."""
    changed = SealFault(READ_CHANGED, f"{what} changed or went away while it was read")
    try:
        fd = folder.open(name)
        if isinstance(fd, PathRefusal):
            return SealFault(NOT_REGULAR, f"{what} is a symbolic link or not a regular file")
        before, after, count, digest, data = _hashed(fd, keep=keep)
    except FileNotFoundError:
        return changed
    except OSError as error:
        return unread(what, error)
    if _unstable(before, after, count):
        return changed
    return _Observed(digest.hexdigest(), data)


# --- listing a bundle -------------------------------------------------------------------------------------


@dataclass
class _Listed:
    """One relied-on bundle, its folders held and listed: each folder with its fstat before its listing, each
    listed file's held folder, and the faults found so far."""

    bundle: str
    held: list[tuple[Folder, os.stat_result]] = field(default_factory=list)
    files: dict[str, Folder] = field(default_factory=dict)
    faults: list[SealFault] = field(default_factory=list)

    @property
    def identities(self) -> set[tuple[int, int]]:
        return {(found.st_dev, found.st_ino) for _, found in self.held}


def _list_folder(listed: _Listed, folder: Folder, prefix: str, stack: ExitStack) -> None:
    try:
        before = os.fstat(folder.fd)
        entries = folder.entries()
    except OSError as error:
        listed.faults.append(unread("it", error) if not prefix else SealFault(BUNDLE_SEAL, _UNLISTED_FOLDER))
        return
    if isinstance(entries, PathRefusal):
        listed.faults.append(SealFault(READ_CHANGED, MOVED))
        return
    listed.held.append((folder, before))
    if prefix and not entries:
        listed.faults.append(SealFault(BUNDLE_SEAL, "it holds an empty directory"))
    for name, kind in sorted(entries.items()):
        if not safe_name(name) or kind is EntryKind.other:
            listed.faults.append(SealFault(NOT_REGULAR, _ODD))
        elif kind is EntryKind.folder:
            _list_child(listed, folder, prefix, name, stack)
        else:
            listed.files[prefix + name] = folder


def _list_child(listed: _Listed, folder: Folder, prefix: str, name: str, stack: ExitStack) -> None:
    try:
        child = folder.folder(name)
    except OSError:
        listed.faults.append(SealFault(BUNDLE_SEAL, _UNLISTED_FOLDER))
        return
    if isinstance(child, PathRefusal):
        listed.faults.append(SealFault(READ_CHANGED, MOVED))
        return
    stack.enter_context(child)
    _list_folder(listed, child, f"{prefix}{name}/", stack)


def _list_bundle(sealed: SafeRoot | OSError, bundle: str, stack: ExitStack) -> _Listed:
    listed = _Listed(bundle)
    parts = bundle_parts(bundle)
    if parts is None:
        listed.faults.append(SealFault(BUNDLE_SEAL, f"it is not a normalized path inside {SEALED_ROOT}/"))
        return listed
    try:
        if isinstance(sealed, OSError):
            raise sealed
        top = sealed.folder("/".join(parts))
    except FileNotFoundError:
        listed.faults.append(SealFault(BUNDLE_SEAL, f"it has no {MANIFEST}"))
        return listed
    except OSError as error:
        listed.faults.append(unread("it", error))
        return listed
    if isinstance(top, PathRefusal):
        listed.faults.append(SealFault(NOT_REGULAR, LINKED_BUNDLE))
        return listed
    stack.enter_context(top)
    _list_folder(listed, top, "", stack)
    return listed


def _refuse_overlaps(listed: Sequence[_Listed]) -> None:
    """Refuse every relied-on bundle that shares a held folder identity with another, before either is read: a
    bundle inside another, or the same folder under two names."""
    for one in listed:
        for other in listed:
            if one is other or not one.held or not other.held or not (one.identities & other.identities):
                continue
            top, other_top = ((found.st_dev, found.st_ino) for found in (one.held[0][1], other.held[0][1]))
            if top == other_top:
                problem = "it is the folder of another relied-on bundle, under another name"
            elif top in other.identities:
                problem = "it lies inside another relied-on bundle"
            else:
                problem = "it holds another relied-on bundle"
            one.faults.append(SealFault(BUNDLE_SEAL, problem))


# --- reading a listed bundle ------------------------------------------------------------------------------


def _manifest(listed: _Listed) -> tuple[dict[str, Any] | None, str | None, SealFault | None]:
    """The bundle's manifest, read once by its listed name and parsed from those bytes, with its sha256."""
    if MANIFEST not in listed.files or listed.files[MANIFEST] is not listed.held[0][0]:
        return None, None, SealFault(BUNDLE_SEAL, f"its {MANIFEST} is missing")
    observed = read_once(listed.held[0][0], MANIFEST, f"its {MANIFEST}", keep=True)
    if isinstance(observed, SealFault):
        return None, None, observed
    try:
        data = json.loads(observed.data or b"")
    except (ValueError, RecursionError):
        return None, None, SealFault(BUNDLE_SEAL, f"its {MANIFEST} does not parse", DigestRefusal.MALFORMED)
    if contracts.violations("bundle-manifest", data):
        return (
            None,
            None,
            SealFault(BUNDLE_SEAL, f"its {MANIFEST} breaks its contract", DigestRefusal.MALFORMED),
        )
    return data, observed.sha256, None


def _membership(keys: Mapping[str, str], on_disk: set[str]) -> tuple[set[str], list[SealFault]]:
    """The keys to read, and the faults of an exact comparison of the manifest's keys with the names listed: a
    key that is no path inside the bundle, a key not listed and a listed file not keyed. A missing key whose NFC
    form is a listed name's gets the Unicode text instead; the comparison itself stays exact."""
    faults = []
    bad = {key for key in keys if key == MANIFEST or isinstance(relative_parts(key), PathRefusal)}
    if bad:
        faults.append(SealFault(BUNDLE_SEAL, "its manifest lists a path that is not inside the bundle"))
    missing = set(keys) - bad - on_disk
    extra = on_disk - set(keys)
    composed = {unicodedata.normalize("NFC", key) for key in missing}
    reformed = {name for name in extra if unicodedata.normalize("NFC", name) in composed}
    if reformed:
        faults.append(SealFault(BUNDLE_SEAL, UNICODE_FORM))
    if len(missing) > len(reformed):
        faults.append(SealFault(BUNDLE_SEAL, "a payload is missing"))
    if extra - reformed:
        faults.append(SealFault(BUNDLE_SEAL, "it holds a file its manifest does not list"))
    return set(keys) - bad - missing, faults


def _settled(held: Sequence[tuple[Folder, os.stat_result]]) -> list[SealFault]:
    """A fault unless every held folder is unchanged since its listing and still placed (cut 1)."""
    try:
        for folder, before in held:
            after = os.fstat(folder.fd)
            same = (before.st_mtime_ns, before.st_ctime_ns, before.st_ino)
            if same != (after.st_mtime_ns, after.st_ctime_ns, after.st_ino) or folder.check() is not None:
                return [SealFault(READ_CHANGED, MOVED)]
    except OSError as error:
        return [unread("it", error)]
    return []


def _read_bundle(listed: _Listed) -> SealedBundle:
    """STUB(bhn-iiwk): reads carry no size bound until FR-041's limits land in the ADR-0024 registry."""
    if listed.faults:
        return SealedBundle(tuple(dict.fromkeys(listed.faults)))
    manifest, manifest_sha, fault = _manifest(listed)
    if manifest is None or manifest_sha is None:
        return SealedBundle((fault or SealFault(BUNDLE_SEAL, f"its {MANIFEST} does not read"),))
    keys: dict[str, str] = manifest["files"]
    wanted, faults = _membership(keys, set(listed.files) - {MANIFEST})
    files = {f"{listed.bundle}/{MANIFEST}": FileState(sha256=manifest_sha)}
    for rel in sorted(wanted):
        observed = read_once(listed.files[rel], rel.rsplit("/", 1)[-1], "a payload")
        if isinstance(observed, SealFault):
            faults.append(observed)
        elif observed.sha256 != keys[rel]:
            faults.append(SealFault(HASH_MISMATCH, "a payload's sha256 differs from its manifest"))
        else:
            files[f"{listed.bundle}/{rel}"] = FileState(sha256=observed.sha256)
    faults += _settled(listed.held)
    return SealedBundle(tuple(dict.fromkeys(faults)), {} if faults else files)


def _relied_on(sealed: SafeRoot | OSError, bundles: Sequence[str]) -> dict[str, SealedBundle]:
    with ExitStack() as stack:
        listed = [_list_bundle(sealed, bundle, stack) for bundle in bundles]
        _refuse_overlaps(listed)
        return {one.bundle: _read_bundle(one) for one in listed}


# --- the ledger files -------------------------------------------------------------------------------------


def _variant(name: str, entries: Mapping[str, EntryKind]) -> bool:
    """Whether the listing shows `name` under another spelling only: a case or Unicode variant."""
    folded = unicodedata.normalize("NFC", name).casefold()
    return any(unicodedata.normalize("NFC", entry).casefold() == folded for entry in entries)


def _ledger_fault(path: str, fault: SealFault) -> SealFault:
    code = READ_CHANGED if fault.code == READ_CHANGED else LEDGER_UNREAD
    return SealFault(code, f"{path}: {fault.problem}")


def _ledger_names(folder: Folder, folder_path: str, names: Sequence[str], read: LedgerRead) -> None:
    """Each ledger file in the held `folder`, read once when its listing shows it by its exact name; refused when
    it shows it under a variant name only, as a link or as no regular file, or when the listing fails."""
    try:
        entries = folder.entries()
    except OSError as error:
        entries = unread("it", error)
    if isinstance(entries, PathRefusal):
        entries = SealFault(READ_CHANGED, MOVED)
    for name in names:
        path = f"{folder_path}/{name}"
        fault = entries if isinstance(entries, SealFault) else _ledger_entry(folder, name, entries)
        if isinstance(fault, _Observed):
            read.states[path] = FileState(sha256=fault.sha256)
        elif fault is not None:
            _refuse(read, path, fault)


def _ledger_entry(
    folder: Folder, name: str, entries: Mapping[str, EntryKind]
) -> _Observed | SealFault | None:
    """One ledger file as its folder's listing shows it: read, refused, or None when the listing does not show
    it under any spelling (a listed absence, the only optional one)."""
    if entries.get(name) is EntryKind.file:
        return read_once(folder, name, "it")
    if name in entries:
        return SealFault(NOT_REGULAR, "it is a symbolic link or not a regular file")
    if _variant(name, entries):
        return SealFault(LEDGER_UNREAD, VARIANT)
    return None


def _refuse(read: LedgerRead, path: str, fault: SealFault) -> None:
    read.states[path] = FileState(problem=fault.problem.removeprefix("it "))
    read.faults[path] = _ledger_fault(path, fault)


def _refuse_all(read: LedgerRead, paths: Sequence[str], fault: SealFault) -> None:
    for path in paths:
        _refuse(read, path, fault)


def _ledger_folders() -> dict[str, list[str]]:
    """The ledger files grouped by their folder below design/, which is "" for design/ itself."""
    grouped: dict[str, list[str]] = {}
    for path in LEDGER_FILES:
        folder, name = posixpath.split(path.removeprefix(f"{documents.DESIGN}/"))
        grouped.setdefault(folder, []).append(name)
    return grouped


def _ledger_child(top: Folder, name: str, stack: ExitStack) -> Folder | SealFault | None:
    """The held subfolder `name` of design/, None when design/'s listing does not show it under any spelling
    (every ledger file in it is absent), or the fault that refuses every ledger file in it."""
    entries = top.entries()
    if isinstance(entries, PathRefusal):
        return SealFault(READ_CHANGED, MOVED)
    if name not in entries:
        return SealFault(LEDGER_UNREAD, VARIANT) if _variant(name, entries) else None
    child = top.folder(name) if entries[name] is EntryKind.folder else None
    if not isinstance(child, Folder):
        return SealFault(NOT_REGULAR, LINKED_BUNDLE)
    return stack.enter_context(child)


def _read_ledger_folders(design: SafeRoot, read: LedgerRead, stack: ExitStack) -> None:
    top = design.folder(None)
    if isinstance(top, PathRefusal):
        _refuse_all(read, LEDGER_FILES, SealFault(NOT_REGULAR, LINKED_BUNDLE))
        return
    stack.enter_context(top)
    held = []
    for sub, names in sorted(_ledger_folders().items()):
        where = posixpath.join(documents.DESIGN, sub) if sub else documents.DESIGN
        paths = [f"{where}/{name}" for name in names]
        folder = top if not sub else _ledger_child(top, sub, stack)
        if isinstance(folder, SealFault):
            _refuse_all(read, paths, folder)
        elif folder is not None:
            held.append((folder, os.fstat(folder.fd), paths))
            _ledger_names(folder, where, names, read)
    for folder, before, paths in held:
        present = [path for path in paths if path in read.states]
        if present and _settled([(folder, before)]):
            _refuse_all(read, present, SealFault(READ_CHANGED, "it changed or went away while it was read"))


def _ledgers(design: SafeRoot | PathRefusal | OSError) -> LedgerRead:
    read = LedgerRead()
    if isinstance(design, PathRefusal):
        _refuse_all(read, LEDGER_FILES, SealFault(NOT_REGULAR, LINKED_BUNDLE))
        return read
    try:
        if isinstance(design, OSError):
            raise design
        with ExitStack() as stack:
            _read_ledger_folders(design, read, stack)
    except OSError as error:
        _refuse_all(read, LEDGER_FILES, unread("its folder", error))
    return read


# --- one read per call ------------------------------------------------------------------------------------


def read_inputs(root: Path, bundles: Sequence[str]) -> tuple[dict[str, SealedBundle], LedgerRead]:
    """Each relied-on bundle in `bundles` and the ledger files, read once through one anchor and its `hw/` and
    design/ roots. No OSError escapes: each is a fault."""
    try:
        with ProjectAnchor.open(ProjectLayout(root, legacy_record=True)) as anchor:
            return _from_anchor(anchor, bundles)
    except OSError as error:
        return {bundle: _anchor_fault(error) for bundle in bundles}, _ledgers(error)


def _anchor_fault(error: OSError) -> SealedBundle:
    if isinstance(error, FileNotFoundError):
        return SealedBundle((SealFault(BUNDLE_SEAL, f"it has no {MANIFEST}"),))
    return SealedBundle((unread("it", error),))


def _root(anchor: ProjectAnchor, name: RootName) -> SafeRoot | PathRefusal | OSError:
    try:
        return anchor.root(name)
    except OSError as error:
        return error


def _from_anchor(anchor: ProjectAnchor, bundles: Sequence[str]) -> tuple[dict[str, SealedBundle], LedgerRead]:
    sealed = _root(anchor, RootName.legacy)
    design = _root(anchor, RootName.design)
    try:
        if isinstance(sealed, PathRefusal):
            seals = {bundle: SealedBundle((SealFault(NOT_REGULAR, LINKED_BUNDLE),)) for bundle in bundles}
        else:
            seals = _relied_on(sealed, bundles)
        return seals, _ledgers(design)
    finally:
        for held in (sealed, design):
            if isinstance(held, SafeRoot):
                held.close()
