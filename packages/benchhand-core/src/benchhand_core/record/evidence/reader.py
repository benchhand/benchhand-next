# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Read what the evidence rules need about a built version, from hw/versions/<V>/ and hw/checks/<V>/.

This is the only module of the evidence service with I/O, and it only reads. It ports the prototype's
evidence.py `build_assessment` (skills/cad-record/scripts/evidence.py at release.toml reference_commit
412b5d9, lines 1686-1715), `collect_packets` (1207-1228), `_bundle_problems` (1185-1204) and the seal check
of layout.py `verify` (837-861) and `built_version` (942-957). Phase 2's snapshot, seal and verify service
owns version directories; it can replace this reader without touching the rules.
"""

from __future__ import annotations

import errno
import hashlib
import json
import os
import posixpath
from collections.abc import Sequence
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any

from benchhand_contracts.base import ContractModel

from benchhand_core.record import contracts, documents
from benchhand_core.record.errors import RECORD_VERSION, RecordError, RecordReadError, described
from benchhand_core.record.evidence import fingerprints as fp
from benchhand_core.record.evidence.built import (
    BuiltVersion,
    ChangedSinceBuild,
    DigestRefusal,
    FileState,
    NotComputed,
    Packet,
    PacketRefusal,
    VersionDigest,
    inventory_refusal,
)
from benchhand_core.record.evidence.digest import (
    LEDGER_FILES,
    MANIFEST,
    SOURCES_DIR,
    acceptance_digest,
    acceptance_inventory,
    cited_bundles,
    cited_paths,
    disposition_bundles,
)
from benchhand_core.record.evidence.guideline_files import Layer, holds_shipped_copies
from benchhand_core.record.evidence.guideline_files import discover as discover_guidelines
from benchhand_core.record.evidence.guidelines import GuidelineCatalog, with_guideline_digests
from benchhand_core.record.evidence.path_judge import judge_all
from benchhand_core.record.evidence.paths import SEALED_ROOT, PathQuery, disposition_queries, entry_queries
from benchhand_core.record.evidence.view import RecordView, view
from benchhand_core.record.finding import Finding
from benchhand_core.record.migrate.sealed import (
    UpgradeError,
    snapshot_is_source_form,
    upgrade_packet,
    upgrade_snapshot_document,
)
from benchhand_core.record.model import MANUFACTURING_MODELS, Record, as_json
from benchhand_core.record.rules import urls
from benchhand_core.record.rules.assembly import TOO_LARGE, inventory, refuse_too_large, too_large
from benchhand_core.record.store import check_version, document_from_text, read_text
from benchhand_core.storage.layout import ProjectLayout
from benchhand_core.storage.paths import (
    Folder,
    PathRefusal,
    ProjectAnchor,
    RootName,
    SafeRoot,
    relative_parts,
)

SNAPSHOT_MANUFACTURING = ("capabilities", "materials", "selection")
PACKET_CONTRACT = "manufacturing-check-result"


class BuiltVersionError(RecordError):
    """The version is not built, or its directory fails its seal: build it again."""

    code = "evidence.version_unbuilt"


def _sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _safe_name(name: str) -> bool:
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


UNSAFE_NAME = "<a name that is no project path>"  # what a problem shows for a name _safe_name refuses


def _listed(prefix: str, name: str) -> str:
    """A listed name below `prefix` as a problem shows it: never a name _safe_name refuses."""
    return prefix + (name if _safe_name(name) else UNSAFE_NAME)


def _tree(directory: Path) -> tuple[set[str], list[str], list[str], list[str]]:
    """(regular files, links or special files or unsafe names, empty directories, folders that do not read)
    below `directory`. A folder the walk cannot list is reported, never skipped, so a seal cannot pass over
    files it never saw."""
    files: set[str] = set()
    odd: list[str] = []
    empty: list[str] = []
    unreadable: list[str] = []

    def note(error: OSError) -> None:
        where = Path(error.filename) if error.filename else directory
        rel = where.relative_to(directory).as_posix() if where.is_relative_to(directory) else "."
        unreadable.append(rel)

    for root, folders, names in os.walk(directory, onerror=note, followlinks=False):
        rel = Path(root).relative_to(directory).as_posix()
        prefix = "" if rel == "." else f"{rel}/"
        for name in list(folders):
            if (Path(root) / name).is_symlink() or not _safe_name(name):
                odd.append(_listed(prefix, name))
                folders.remove(name)
        for name in names:
            path = Path(root) / name
            if path.is_symlink() or not path.is_file() or not _safe_name(name):
                odd.append(_listed(prefix, name))
            else:
                files.add(prefix + name)
        if prefix and not folders and not names:
            empty.append(rel)
    return files, sorted(odd), sorted(empty), sorted(unreadable)


def _manifest(directory: Path) -> tuple[dict[str, Any] | None, str | None]:
    """A sealed directory's manifest.json, checked against record/bundle-manifest, or why it is none."""
    try:
        data = json.loads((directory / MANIFEST).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        return None, f"cannot read {MANIFEST}: {error}"
    found = contracts.violations("bundle-manifest", data)
    if found:
        return None, f"{MANIFEST} breaks its contract at {found[0].pointer or '/'}: {described(found[0])}"
    return data, None


def seal_problems(directory: Path) -> list[str]:
    """Problems of a sealed directory against its manifest `files`: an unreadable manifest, a link, an
    empty directory, a missing, changed or unlisted file (layout.py:837). Empty when it verifies."""
    manifest, problem = _manifest(directory)
    if manifest is None:
        return [str(problem)]
    files, odd, empty, unreadable = _tree(directory)
    problems = [f"{name}/ does not read" for name in unreadable]
    problems += [f"{name} is a link, a special file or an unsafe name" for name in odd]
    problems += [f"{name}/ is an empty directory" for name in empty]
    for name, expected in sorted(manifest["files"].items()):
        if name == MANIFEST or posixpath.normpath(name) != name or name.startswith(("/", "../")):
            problems.append(f"the manifest lists an unsafe path {name!r}")
        elif name not in files:
            problems.append(f"{name} is listed but missing")
        elif _sha256(directory / name) != expected:
            problems.append(f"{name} changed after it was sealed")
    unlisted = sorted(files - set(manifest["files"]) - {MANIFEST})
    problems += [f"{name} is not in the manifest" for name in unlisted]
    return problems


def linked_on_the_way(root: Path, path: Path) -> str | None:
    """The first symbolic link on the way from the project `root` to `path`, `path` itself included, as a
    project path; None when there is none. A seal is only as good as the directory it is read from."""
    current = root
    for part in path.relative_to(root).parts:
        current = current / part
        if current.is_symlink():
            return current.relative_to(root).as_posix()
    return None


def bundle_problems(root: Path, bundle: str) -> tuple[str, ...]:
    """Why the sealed bundle at project path `bundle` does not verify, in fixed text that names no file below it:
    the problems of bundle_faults. Empty when it verifies."""
    return tuple(fault.problem for fault in bundle_faults(root, bundle))


HASH_MISMATCH = "evidence.hash_mismatch"  # a payload's bytes differ from its manifest entry (FR-039)
NOT_REGULAR = "evidence.not_regular"  # a link, or a file that is not regular (FR-039)
BUNDLE_SEAL = (
    "evidence.bundle_seal"  # any other way the bundle does not verify: missing, unreadable, unlisted
)
_LINKED_BUNDLE = "it lies behind a symbolic link, or a part of its path is no folder"


@dataclass(frozen=True)
class SealFault:
    """One way a relied-on bundle does not verify: its finding code and a fixed text that quotes no name from
    disk, no host path and no OS error text."""

    code: str
    problem: str
    # UNSEALED, or MALFORMED for a manifest that does not parse, is nested too deep or breaks its contract
    refusal: DigestRefusal = DigestRefusal.UNSEALED


def _unread(what: str, error: OSError) -> SealFault:
    """The fault of a read that raised: missing, or unreadable with the errno's symbolic name only."""
    if isinstance(error, FileNotFoundError):
        return SealFault(BUNDLE_SEAL, f"{what} is missing")
    return SealFault(
        BUNDLE_SEAL, f"{what} does not read ({errno.errorcode.get(error.errno or 0, 'no errno')})"
    )


def _held_manifest(folder: Folder) -> tuple[dict[str, Any] | None, SealFault | None]:
    """The bundle's manifest.json, opened no-follow in its held folder and checked against record/bundle-manifest,
    or its fault: a link or a file that is not regular is refused before a byte is read."""
    try:
        fd = folder.open(MANIFEST)
        if isinstance(fd, PathRefusal):
            return None, SealFault(NOT_REGULAR, f"its {MANIFEST} is a symbolic link or not a regular file")
        with os.fdopen(fd, "rb") as stream:
            data = json.loads(stream.read())
    except OSError as error:
        return None, _unread(f"its {MANIFEST}", error)
    except (ValueError, RecursionError):
        return None, SealFault(BUNDLE_SEAL, f"its {MANIFEST} does not parse", DigestRefusal.MALFORMED)
    if contracts.violations("bundle-manifest", data):
        return None, SealFault(BUNDLE_SEAL, f"its {MANIFEST} breaks its contract", DigestRefusal.MALFORMED)
    return data, None


def _payload_fault(sealed: SafeRoot, folder: str, name: str, expected: str) -> SealFault | None:
    """The fault of one payload the manifest lists, opened no-follow part by part from the sealed root: a key
    that is no path inside the bundle, a link or a file that is not regular, a read that fails, or other bytes."""
    if name == MANIFEST or posixpath.normpath(name) != name or isinstance(relative_parts(name), PathRefusal):
        return SealFault(BUNDLE_SEAL, "its manifest lists a path that is not inside the bundle")
    try:
        fd = sealed.open_file(f"{folder}/{name}")
        if isinstance(fd, PathRefusal):
            return SealFault(
                NOT_REGULAR, "a payload is a symbolic link or not a regular file, or lies behind a link"
            )
        with os.fdopen(fd, "rb") as stream:
            actual = hashlib.file_digest(stream, "sha256").hexdigest()
    except OSError as error:
        return _unread("a payload", error)
    return (
        None
        if actual == expected
        else SealFault(HASH_MISMATCH, "a payload's sha256 differs from its manifest")
    )


def _listing_faults(directory: Path, listed: set[str]) -> list[SealFault]:
    """The faults of the bundle's listing, which names no file: a folder that does not list, a link, special file or
    unsafe name, an empty directory, or a file the manifest does not list."""
    files, odd, empty, unreadable = _tree(directory)
    faults = [SealFault(BUNDLE_SEAL, "a folder in it does not list")] if unreadable else []
    faults += (
        [SealFault(NOT_REGULAR, "it holds a symbolic link, a special file or an unsafe name")] if odd else []
    )
    faults += [SealFault(BUNDLE_SEAL, "it holds an empty directory")] if empty else []
    unlisted = files - listed - {MANIFEST}
    faults += [SealFault(BUNDLE_SEAL, "it holds a file its manifest does not list")] if unlisted else []
    return faults


def _sealed_faults(root: Path, sealed: SafeRoot, bundle: str) -> tuple[SealFault, ...]:
    folder = bundle.removeprefix(f"{SEALED_ROOT}/")
    held = sealed.folder(folder)
    if isinstance(held, PathRefusal):
        return (SealFault(NOT_REGULAR, _LINKED_BUNDLE),)
    with held:
        manifest, fault = _held_manifest(held)
    if manifest is None or fault is not None:
        return (fault or SealFault(BUNDLE_SEAL, f"its {MANIFEST} does not read"),)
    faults = [_payload_fault(sealed, folder, name, sha) for name, sha in sorted(manifest["files"].items())]
    found = [fault for fault in faults if fault is not None]
    found += _listing_faults(root / bundle, set(manifest["files"]))
    return tuple(dict.fromkeys(found))


def bundle_faults(root: Path, bundle: str) -> tuple[SealFault, ...]:
    """Why the sealed bundle at project path `bundle` does not verify (FR-039, spec 003 FR-063). Its manifest and
    each payload it lists are opened through storage.paths from the `hw/` root, each part without following a
    link, so a link, a file that is not regular or a path outside the bundle is refused before it is read; any
    OSError is a fault, never raised. Empty when it verifies."""
    if not bundle.startswith(f"{SEALED_ROOT}/") or posixpath.normpath(bundle) != bundle or "\\" in bundle:
        return (SealFault(BUNDLE_SEAL, f"it is not a normalized path inside {SEALED_ROOT}/"),)
    try:
        with ProjectAnchor.open(ProjectLayout(root, legacy_record=True)) as anchor:
            sealed = anchor.root(RootName.legacy)
            if isinstance(sealed, PathRefusal):
                return (SealFault(NOT_REGULAR, _LINKED_BUNDLE),)
            with sealed:
                return _sealed_faults(root, sealed, bundle)
    except FileNotFoundError:
        return (SealFault(BUNDLE_SEAL, f"it has no {MANIFEST}"),)
    except OSError as error:
        return (_unread("it", error),)


def _seal_findings(bundle: str, faults: Sequence[SealFault]) -> list[Finding]:
    """One finding per code of a relied-on bundle's faults, at its manifest, naming the bundle by its project path
    only (a path that is no normalized bundle path is not named)."""
    unsafe = (
        not bundle.startswith(f"{SEALED_ROOT}/") or posixpath.normpath(bundle) != bundle or "\\" in bundle
    )
    path, shown = (SEALED_ROOT, "a relied-on bundle") if unsafe else (f"{bundle}/{MANIFEST}", bundle)
    by_code: dict[str, list[str]] = {}
    for fault in faults:
        by_code.setdefault(fault.code, []).append(fault.problem)
    return [
        Finding.model_validate(
            {"code": code, "severity": "error", "path": path, "message": f"{shown}: {'; '.join(problems)}"}
        )
        for code, problems in by_code.items()
    ]


def _stale(problems: Sequence[str]) -> str:
    return f"stale: {problems[0]}" + (f" (+{len(problems) - 1} more)" if len(problems) > 1 else "")


def _bound_problem(root: Path, directory: Path, version: str, version_sha: str) -> str | None:
    """Why a check bundle is not sealed and bound to this build: a link, no result.json or manifest, a
    failed seal or another build (evidence.py:1185-1204, the seal verified before the packet is read)."""
    link = linked_on_the_way(root, directory)
    if link is not None:
        return f"{link} is a symbolic link"
    if not (directory / "result.json").is_file():
        return "it has no result.json"
    if not (directory / MANIFEST).is_file():
        return f"it has no {MANIFEST}"
    problems = seal_problems(directory)
    if problems:
        return _stale(problems)
    manifest, _ = _manifest(directory)
    if manifest is None or manifest.get("version_manifest_sha256") != version_sha:
        return f"stale: it is bound to another build of {version}"
    return None


def _collected(directory: Path) -> tuple[Any, str | None]:
    """The parsed result.json of a sealed, bound check bundle, and why it is not collected at all: it does not
    parse, or it is no required-check packet (no `expected` and `outcomes`; evidence.py:1185-1196). Only a
    collected packet enters the acceptance inventory, whatever its contract check says."""
    try:
        data = json.loads((directory / "result.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        return None, f"cannot read result.json: {error}"
    if not (isinstance(data, dict) and "expected" in data and "outcomes" in data):
        return None, "result.json is not a required-check packet: it has no expected and outcomes"
    return data, None


def _upgraded_packet(bundle: str, data: Any) -> tuple[Any, tuple[Finding, PacketRefusal] | None]:
    """The packet as record version 3, upgraded in memory when it is the prototype's (the seal was verified on
    the bytes on disk before this; nothing is written back), and why it cannot be counted: it breaks the
    manufacturing-check-result contract (packet.invalid), or breaks it even upgraded (packet.unupgradable)."""
    upgraded = upgrade_packet(data)
    found = contracts.violations("manufacturing-check-result", upgraded)
    if not found:
        return upgraded, None
    problem = (
        f"result.json breaks manufacturing-check-result at {found[0].pointer or '/'}: {described(found[0])}"
    )
    if upgraded is data:
        return data, _refused(bundle, problem, PacketRefusal.INVALID)
    shown = (
        f"result.json is record_version {data['record_version']}; upgraded in memory to {RECORD_VERSION}, "
    )
    return data, _refused(bundle, shown + problem.removeprefix("result.json "), PacketRefusal.UNUPGRADABLE)


def _packet_invalid(bundle: str, message: str, code: str) -> Finding:
    data = {"code": code, "severity": "error", "path": f"{bundle}/result.json"}
    return Finding.model_validate({**data, "message": f"{bundle}: {message}"})


def _refused(bundle: str, message: str, refusal: PacketRefusal) -> tuple[Finding, PacketRefusal]:
    """The finding of a check bundle the reader refuses, with how it refuses: every finding the reader gives
    a packet comes from here, so each carries a PacketRefusal and none leaves the inventory complete."""
    return _packet_invalid(bundle, message, refusal.code), refusal


def _bundle_refusal(
    root: Path, directory: Path, bundle: str, version: str, version_sha: str
) -> tuple[Any, bool, tuple[Finding, PacketRefusal] | None]:
    """One check bundle's packet, whether it joins the inventory (sealed, bound and a required-check packet,
    valid or not), and its refusal when it is not counted."""
    problem = _bound_problem(root, directory, version, version_sha)
    if problem is not None:
        return None, False, _refused(bundle, problem, PacketRefusal.UNSEALED)
    data, problem = _collected(directory)
    if problem is not None:
        return None, False, _refused(bundle, problem, PacketRefusal.UNREAD)
    data, refusal = _upgraded_packet(bundle, data)
    return data, True, refusal


def _collect(
    root: Path, version: str, version_sha: str
) -> tuple[tuple[Packet, ...], tuple[Finding, ...], tuple[str, ...], tuple[PacketRefusal, ...]]:
    """collect_packets, with one PacketRefusal per packet finding. A checks folder that is a link or no
    directory is refused, never read as holding no packets."""
    checks = f"{SEALED_ROOT}/checks/{version}"
    folder = root / checks
    link = linked_on_the_way(root, folder) if folder.exists() or folder.is_symlink() else None
    if link is not None or _checks_refused(root, version):
        shown = (
            f"{link} is a symbolic link"
            if link is not None
            else "the checks folder is a link or no directory"
        )
        finding, refusal = _refused(checks, shown, PacketRefusal.CHECKS_FOLDER)
        return (), (finding,), (), (refusal,)
    packets, findings, bound, refusals = [], [], [], []
    for directory in sorted(folder.iterdir()) if folder.is_dir() else []:
        if not _safe_name(directory.name):
            # No project path names it (Finding.path refuses a backslash, I-JSON a lone surrogate): refused at the
            # checks folder, unread and unnamed.
            refused = _refused(
                checks, "a bundle folder has a name that is no project path", PacketRefusal.UNSAFE_NAME
            )
        else:
            bundle = f"{checks}/{directory.name}"
            data, joins, refused = _bundle_refusal(root, directory, bundle, version, version_sha)
            bound += [bundle] if joins else []
            if refused is None:
                packets.append(Packet(bundle, _sha256(directory / MANIFEST), data))
        if refused is not None:
            findings.append(refused[0])
            refusals.append(refused[1])
    return tuple(packets), tuple(findings), tuple(bound), tuple(refusals)


def _url_warnings(packets: Sequence[Packet]) -> tuple[Finding, ...]:
    """The `record.url_credentials` warnings of the packets collected: the rule of validate, at one more boundary.
    A warning names the packet's result.json and a pointer, never the URL."""
    return tuple(
        finding
        for packet in packets
        for finding in urls.check_document(PACKET_CONTRACT, f"{packet.bundle}/result.json", packet.data)
    )


def collect_packets(
    root: Path, version: str, version_sha: str
) -> tuple[tuple[Packet, ...], tuple[Finding, ...], tuple[str, ...]]:
    """The packets sealed for `version` under hw/checks/<V>/<S>/result.json, and a packet.invalid finding for
    each bundle that is behind a link, has no result.json, is unreadable, no packet, unsealed, stale or bound
    to another build (evidence.py:1207). The prototype skips a bundle without result.json; here a damaged
    packet cannot disappear that way. Also returns every sealed, bound bundle holding a collected packet,
    which the inventory holds whether or not the packet meets its contract."""
    packets, findings, bound, _ = _collect(root, version, version_sha)
    return packets, findings, bound


def _snapshot_document(
    snapshot: Path, rel: str, contract: str, model: type[ContractModel], *, upgrade: bool = False
) -> Any:
    """One document of a sealed snapshot, upgraded in memory by migrate's rules when the snapshot was built
    at the prototype's record version. RecordReadError when the rules cannot upgrade it."""
    text = read_text(snapshot, rel)
    if upgrade:
        try:
            text = upgrade_snapshot_document(rel, text)
        except UpgradeError as failure:
            raise RecordReadError(rel, str(failure)) from failure
    return document_from_text(documents.DocumentSpec(rel, contract, "yaml", model), text)


def read_snapshot(snapshot: Path, current: Record) -> Record:
    """The record a version was built from (hw/versions/<V>/record/), with the current ledgers and
    decisions, which a snapshot does not hold. A snapshot built at the prototype's record_version is upgraded
    in memory by migrate's rules, document by document. RecordError when a document does not read or
    cannot be upgraded."""
    product_spec = documents.PRODUCT
    upgrade = snapshot_is_source_form(read_text(snapshot, "product.yaml"))
    document = partial(_snapshot_document, snapshot, upgrade=upgrade)
    product_data = document("product.yaml", product_spec.contract, product_spec.model)
    check_version(f"{snapshot}/product.yaml", product_data.model_dump(mode="json", by_alias=True))
    parts = {}
    for path in sorted((snapshot / "parts").glob("*/part.yaml")):
        rel = f"parts/{path.parent.name}/part.yaml"
        parts[path.parent.name] = document(rel, "part", documents.part("X").model)
    ledgers = [name for name in ("evidence", "findings") if name in current.manufacturing]
    manufacturing = {name: current.manufacturing[name] for name in ledgers}
    for name in SNAPSHOT_MANUFACTURING:
        if (snapshot / "manufacturing" / f"{name}.yaml").is_file():
            manufacturing[name] = document(
                f"manufacturing/{name}.yaml", f"manufacturing-{name}", MANUFACTURING_MODELS[name]
            )
    return Record(
        product=product_data,
        requirements=document("requirements.yaml", "requirements", documents.REQUIREMENTS.model),
        interfaces=document("interfaces.yaml", "interfaces", documents.INTERFACES.model),
        assembly=document("assembly.yaml", "assembly", documents.ASSEMBLY.model),
        bom=[],
        verification=[],
        parts=parts,
        decisions=current.decisions,
        manufacturing=manufacturing,
    )


def current_geometry(design: Path) -> dict[str, str | None]:
    """PN -> sha256 of each current design/parts/<PN>/model.py (impact.py:698)."""
    return {
        path.parent.name: _sha256(path)
        for path in sorted((design / "parts").glob("*/model.py"))
        if path.is_file() and not path.is_symlink()
    }


def version_geometry(manifest: dict[str, Any]) -> dict[str, str | None]:
    """PN -> sha256 of the model source a version built, from its manifest `parts` (impact.py:690)."""
    return {pn: entry.get("source_sha256") for pn, entry in (manifest.get("parts") or {}).items()}


@dataclass(frozen=True)
class _Sides:
    """The built and the current record's geometry and guideline catalogs, which staleness compares."""

    built_geometry: dict[str, str | None]
    geometry: dict[str, str | None]
    built_guidelines: GuidelineCatalog
    guidelines: GuidelineCatalog


def _staleness(
    snapshot: Path, current: Record, sides: _Sides, catalog_missing: bool
) -> tuple[ChangedSinceBuild | NotComputed, frozenset[str]]:
    """What changed between the built record and the current one (evidence.py:1695-1698), guideline sets
    included (manufacturing_intent.py:1235 reads a snapshot's own copies only), and the subjects a missing
    shipped catalog affects. Those count as changed in `source` even when every hash matches: without the
    catalog the current record cannot show it resolves the sets the build did."""
    current_view = with_guideline_digests(view(current), sides.guidelines)
    placed_now = inventory(current.assembly, current.parts)[0]
    affected = (
        fp.guideline_subjects(current_view, placed_now, sides.geometry) if catalog_missing else frozenset()
    )
    if not snapshot.is_dir():
        return NotComputed(f"the version has no record snapshot at {snapshot}"), affected
    try:
        built = read_snapshot(snapshot, current)
    except RecordError as error:
        return NotComputed(f"the record snapshot does not read: {error.path}: {error.message}"), affected
    refusal = too_large(as_json(built.assembly))
    if refusal is not None:
        # FR-055: no inventory or fingerprint is formed over a snapshot past the size budget.
        return NotComputed(f"the record snapshot is refused: {TOO_LARGE}: {refusal.message}"), affected
    built_view = with_guideline_digests(view(built), sides.built_guidelines)
    placed_before = inventory(built.assembly, built.parts)[0]
    if catalog_missing:
        affected |= fp.guideline_subjects(built_view, placed_before, sides.built_geometry)
    before = fp.subject_fingerprints(built_view, placed_before, sides.built_geometry)
    after = fp.subject_fingerprints(current_view, placed_now, sides.geometry)
    changed = fp.changed_domains(before, after)
    for key in affected:
        shown = {*changed.get(key, ()), "source"}
        changed[key] = tuple(domain for domain in fp.DOMAINS if domain in shown)
    return ChangedSinceBuild(changed), affected


MISSING = "is missing"


def file_state(root: Path, path: str) -> FileState:
    """The sha256 of the regular file at the project path `path`, or why it cannot be read: an unnormalized
    or escaping path, a link anywhere on the way, a missing file or one that does not read, with its errno's
    symbolic name only (evidence.py:1261)."""
    inside = path.startswith((f"{documents.DESIGN}/", f"{SEALED_ROOT}/"))
    if not inside or "\\" in path or posixpath.normpath(path) != path:
        return FileState(problem=f"is not a normalized path inside {documents.DESIGN}/ or {SEALED_ROOT}/")
    current = root
    for part in path.split("/"):
        current = current / part
        if current.is_symlink():
            return FileState(problem="lies behind or is a symbolic link")
    if not current.is_file():
        return FileState(problem=MISSING)
    try:
        return FileState(sha256=_sha256(current))
    except OSError as error:  # a file that does not read is refused, never raised past the assessment
        return FileState(problem=_unread("it", error).problem.removeprefix("it "))


def _raise_unless_missing(error: OSError) -> None:
    """os.walk's onerror for a walk that fails closed: a folder that does not read stops it; a folder that does
    not exist (the sources directory, or one removed during the walk) holds nothing."""
    if not isinstance(error, FileNotFoundError):
        raise error


def _sources(root: Path, *, strict: bool = False) -> list[str]:
    """Every file below the sources directory, and each link there, which the inventory refuses; the
    directory itself when it is a link, even an empty one (evidence.py:1306-1313). `strict` raises OSError for a
    folder that does not read, which the default walk skips."""
    if linked_on_the_way(root, root / SOURCES_DIR) is not None:
        return [SOURCES_DIR]
    found = []
    onerror = _raise_unless_missing if strict else None
    for directory, folders, names in os.walk(root / SOURCES_DIR, onerror=onerror, followlinks=False):
        rel = Path(directory).relative_to(root).as_posix()
        found += [f"{rel}/{name}" for name in folders + names if (Path(directory) / name).is_symlink()]
        found += [f"{rel}/{name}" for name in names]
    return found


def ledger_queries(record: RecordView) -> set[PathQuery]:
    """Every path the evidence and findings ledgers cite, structured or in prose."""
    found: set[PathQuery] = set()
    for entry in record.evidence:
        found |= entry_queries(entry)
    for disposition in record.dispositions:
        found |= disposition_queries(disposition)
    return found


def _sealed_manifest(root: Path, version: str) -> str:
    """The sha256 of built `version`'s manifest.json. BuiltVersionError when it lies behind a link, is not
    built or fails its seal."""
    folder = root / SEALED_ROOT / "versions" / version
    link = linked_on_the_way(root, folder) if folder.exists() or folder.is_symlink() else None
    if link is not None:
        message = f"{link} is a symbolic link; a seal read through it proves nothing"
        raise BuiltVersionError(f"hw/versions/{version}", message)
    if not (folder / MANIFEST).is_file():
        raise BuiltVersionError(f"hw/versions/{version}/{MANIFEST}", f"{version} is not a built version")
    problems = seal_problems(folder)
    if problems:
        raise BuiltVersionError(
            f"hw/versions/{version}/{MANIFEST}", f"{version}: {_stale(problems)}; build a new version"
        )
    return _sha256(folder / MANIFEST)


def _acceptance_files(
    root: Path, record: RecordView, bound: Sequence[str], *, strict: bool = False
) -> dict[str, FileState]:
    """The state of every file the acceptance inventory and the ledger entries cite, beside the ledger files
    that exist and every file below the sources directory (`strict` as _sources)."""
    wanted = cited_paths(record, bound) | set(LEDGER_FILES) | set(_sources(root, strict=strict))
    files = {path: file_state(root, path) for path in sorted(wanted)}
    return {
        path: state
        for path, state in files.items()
        if path not in LEDGER_FILES or state.problem != MISSING  # a linked ledger file stays, to be refused
    }


def cited_bundle_seals(root: Path, record: RecordView) -> dict[str, tuple[str, ...]]:
    """Each bundle a ledger entry of `record` cites, with why it fails its seal (empty when it verifies)."""
    return {path: bundle_problems(root, path) for path in cited_bundles(record)}


def _checks_refused(root: Path, version: str) -> bool:
    """Whether hw/checks or hw/checks/<V> is a link, even a dangling one, or exists as no directory: either
    would read as holding no packets."""
    hw = root / SEALED_ROOT
    parts = (hw / "checks", hw / "checks" / version)
    return any(part.is_symlink() or (part.exists() and not part.is_dir()) for part in parts)


def _verified_inputs(
    root: Path, record: RecordView, version: str, version_sha: str
) -> tuple[
    tuple[Packet, ...],
    tuple[Finding, ...],
    tuple[str, ...],
    tuple[DigestRefusal, ...],
    dict[str, tuple[SealFault, ...]],
]:
    """The version's packets, their findings and bound bundles, one DigestRefusal per inventory input that does
    not verify, and each relied-on bundle's seal faults: each check bundle collection refuses, and each fault's
    refusal (UNSEALED, or MALFORMED for a manifest that does not parse) with its findings (evidence.hash_mismatch, evidence.not_regular or evidence.bundle_seal) for each relied-on bundle
    (a ledger entry's or a finding disposition's) that fails its seal. read_built_version and version_digest both
    read the inputs here, each relied-on bundle once, and inventory_refusal judges them for both."""
    packets, found, bound, refused = _collect(root, version, version_sha)
    findings = list(found)
    refusals = [refusal.refusal for refusal in refused]
    relied_on = cited_bundles(record) | disposition_bundles(record)
    seals = {path: bundle_faults(root, path) for path in sorted(relied_on)}
    for path, faults in seals.items():
        if faults:
            findings += _seal_findings(path, faults)
            refusals += [fault.refusal for fault in faults]
    return packets, tuple(findings), bound, tuple(refusals), seals


def _version_digest(root: Path, record: RecordView, version: str) -> VersionDigest:
    """Fails closed wherever the assessment's reading drops or skips an input: a relied-on bundle (a ledger entry's
    or a finding disposition's) that fails its seal, a check bundle collection refuses, a checks folder that is a
    link or no directory, an unreadable sources folder (OSError) and an inventory path that does not read."""
    manifest_sha = _sealed_manifest(root, version)
    packets, _, bound, refusals, _ = _verified_inputs(root, record, version, manifest_sha)
    refused = inventory_refusal(refusals)
    if refused is not None:
        return VersionDigest(refusal=refused)
    found, _ = acceptance_inventory(record, bound, _acceptance_files(root, record, bound, strict=True))
    if found is None:
        return VersionDigest(refusal=DigestRefusal.UNFORMED)
    return VersionDigest(digest=acceptance_digest(found))


def version_digest(root: Path, record: Record, version: str) -> VersionDigest:
    """The acceptance digest (evidence_sha256) of built `version` for `record`, the current record of the project
    at `root`: the inventory and digest `assess` forms, read with no git (FR-013). The ledger path refusals that
    git decides stay the assessment's. No digest is formed when a relied-on bundle (one a ledger entry cites, or a
    check bundle of the version) fails its seal, when packet collection refuses a check bundle, when the inventory
    cannot be formed, or when a file does not read, does not parse or is nested too deep (FR-026): the refusal says
    which, and no partial digest is formed.
    BuiltVersionError as read_built_version; AssemblyTooLargeError, before anything is read, past the size budget
    (FR-055)."""
    refuse_too_large(as_json(record.assembly))
    try:
        return _version_digest(root, view(record), version)
    except OSError:
        return VersionDigest(refusal=DigestRefusal.UNFORMED)
    except (ValueError, RecursionError):
        return VersionDigest(refusal=DigestRefusal.MALFORMED)


def read_built_version(
    root: Path, record: Record, version: str, *, shipped_guidelines: Path | None
) -> BuiltVersion:
    """What the evidence of `record` (the current record of the project at `root`) reads about built
    `version`. BuiltVersionError when it is not built or its directory fails its seal. AssemblyTooLargeError,
    before anything is read, when `record` is past the size budget (FR-055); a snapshot past it leaves the
    staleness not computed, with the refusal as its reason.

    `shipped_guidelines` is the directory of the shipped guideline sets the project's own sets override;
    None reads the project's sets only, so a build that resolved shipped sets reads as changed (stale, with
    guideline.catalog_missing), never as unchanged. TODO: the shipped sets become a benchhand package asset
    when the guideline catalog is ported (docs/design-plan.md, open items); until then the caller names
    the directory."""
    refuse_too_large(as_json(record.assembly))
    folder = root / SEALED_ROOT / "versions" / version
    manifest_sha = _sealed_manifest(root, version)
    manifest, _ = _manifest(folder)
    assert manifest is not None
    geometry = current_geometry(root / documents.DESIGN)
    packets, packet_findings, bound, digest_refusals, seals = _verified_inputs(
        root, view(record), version, manifest_sha
    )
    files = _acceptance_files(root, view(record), bound)
    bundles = {path: tuple(fault.problem for fault in seals[path]) for path in cited_bundles(view(record))}
    verdicts = judge_all(root, ledger_queries(view(record)))
    layers = [Layer(root / documents.GUIDELINES_DIR, documents.GUIDELINES_DIR)]
    shipped = [Layer(shipped_guidelines, "shipped", shipped=True)] if shipped_guidelines is not None else []
    layers += shipped
    guidelines = discover_guidelines(layers)
    snapshot_guidelines = folder / "record" / documents.GUIDELINES_DIR.removeprefix(f"{documents.DESIGN}/")
    sides = _Sides(
        version_geometry(manifest),
        geometry,
        discover_guidelines([Layer(snapshot_guidelines, copies=True)]),
        guidelines,
    )
    catalog_missing = holds_shipped_copies(snapshot_guidelines) and not guidelines.has_shipped
    staleness, affected = _staleness(folder / "record", record, sides, catalog_missing)
    return BuiltVersion(
        label=version,
        manifest_sha256=manifest_sha,
        staleness=staleness,
        packets=packets,
        packet_findings=packet_findings,
        packet_warnings=_url_warnings(packets),
        bound_bundles=bound,
        digest_refusals=digest_refusals,
        current_geometry=geometry,
        files=files,
        bundle_seals=bundles,
        path_verdicts=verdicts,
        guidelines=guidelines,
        guideline_catalog_missing=catalog_missing,
        catalog_missing_subjects=affected,
    )
