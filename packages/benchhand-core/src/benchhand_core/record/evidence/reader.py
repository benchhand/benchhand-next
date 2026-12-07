# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Read what the evidence rules need about a built version, from hw/versions/<V>/ and hw/checks/<V>/.

This is the only module of the evidence service with I/O, and it only reads. It ports the prototype's
evidence.py `build_assessment` (skills/cad-record/scripts/evidence.py at release.toml reference_commit
412b5d9, lines 1686-1715), `collect_packets` (1207-1228), `_bundle_problems` (1185-1204) and `built_version`
(layout.py 942-957). It reads each manifest and cited file once, through `inside` and the fixed read cap, and
does not re-hash a sealed directory against its manifest: that is `version.verify`'s, and the acceptance digest
still catches a change to cited evidence between freeze and release (ADR-0026). The manifest digest an approval
binds (#205) and the acceptance digest stay separate. Phase 2's snapshot, seal and verify service owns version
directories; it can replace this reader without touching the rules.
"""

from __future__ import annotations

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
    VersionDigest,
)
from benchhand_core.record.evidence.digest import (
    LEDGER_FILES,
    MANIFEST,
    SOURCES_DIR,
    acceptance_digest,
    acceptance_inventory,
    cited_paths,
)
from benchhand_core.record.evidence.guideline_files import Layer, holds_shipped_copies
from benchhand_core.record.evidence.guideline_files import discover as discover_guidelines
from benchhand_core.record.evidence.guidelines import GuidelineCatalog, with_guideline_digests
from benchhand_core.record.evidence.names import UNSAFE_PROBLEM, safe_name
from benchhand_core.record.evidence.path_judge import judge_all
from benchhand_core.record.evidence.paths import SEALED_ROOT, PathQuery, disposition_queries, entry_queries
from benchhand_core.record.evidence.view import RecordView, view
from benchhand_core.record.finding import Finding
from benchhand_core.record.formats import MAX_TEXT_BYTES
from benchhand_core.record.migrate.sealed import (
    UpgradeError,
    snapshot_is_source_form,
    upgrade_packet,
    upgrade_snapshot_document,
)
from benchhand_core.record.model import MANUFACTURING_MODELS, Record, as_json
from benchhand_core.record.rules.assembly import TOO_LARGE, inventory, refuse_too_large, too_large
from benchhand_core.record.store import check_version, document_from_text, read_text
from benchhand_core.storage.inside import (
    FileOverCapError,
    NotRegularFileError,
    PathOutsideRootError,
    inside,
    read_regular,
    sha256_regular,
)

SNAPSHOT_MANUFACTURING = ("capabilities", "materials", "selection")


class BuiltVersionError(RecordError):
    """The version is not built, or its manifest does not read: build it again."""

    code = "evidence.version_unbuilt"


def _read(root: Path, rel: str) -> bytes:
    """The bytes of the project file `rel`, read once through the fixed text cap. `inside` refuses a path that
    resolves outside `root`; a link that resolves inside it is followed."""
    return read_regular(inside(root, rel), MAX_TEXT_BYTES)


@dataclass(frozen=True)
class _Manifest:
    """A manifest.json read once: its parsed data and the sha256 of the bytes it was parsed from."""

    data: dict[str, Any]
    sha256: str


def _manifest(root: Path, directory: str) -> tuple[_Manifest | None, str | None]:
    """The manifest.json of the sealed project directory `directory`, checked against record/bundle-manifest, or
    why it is none. It is read once, and its files are not re-hashed (a changed seal is `version.verify`'s)."""
    try:
        raw = _read(root, f"{directory}/{MANIFEST}")
        data = json.loads(raw.decode("utf-8"))
    except (OSError, ValueError) as error:
        return None, f"cannot read {MANIFEST}: {error}"
    found = contracts.violations("bundle-manifest", data)
    if found:
        return None, f"{MANIFEST} breaks its contract at {found[0].pointer or '/'}: {described(found[0])}"
    return _Manifest(data, hashlib.sha256(raw).hexdigest()), None


def _bound(root: Path, bundle: str, version: str, version_sha: str) -> tuple[_Manifest | None, str | None]:
    """A check bundle's manifest, and why the bundle is not bound to this build: no result.json or manifest, a
    manifest that does not read, or another build (evidence.py:1185-1204)."""
    directory = root / bundle
    if not (directory / "result.json").is_file():
        return None, "it has no result.json"
    if not (directory / MANIFEST).is_file():
        return None, f"it has no {MANIFEST}"
    manifest, problem = _manifest(root, bundle)
    if manifest is not None and manifest.data.get("version_manifest_sha256") != version_sha:
        return None, f"stale: it is bound to another build of {version}"
    return manifest, problem


def _collected(root: Path, bundle: str) -> tuple[Any, str | None, bool]:
    """The parsed result.json of a bound check bundle, why it is not collected at all, and whether that is because
    it does not read (an OSError, a file past the text cap included, or a link out of the project). Otherwise it
    does not parse, or it is no required-check packet (no `expected` and `outcomes`; evidence.py:1185-1196). Only
    a collected packet enters the acceptance inventory, whatever its contract check says."""
    try:
        raw = _read(root, f"{bundle}/result.json")
    except (OSError, PathOutsideRootError) as error:
        return None, f"cannot read result.json: {error}", True
    try:
        data = json.loads(raw.decode("utf-8"))
    except ValueError as error:
        return None, f"cannot read result.json: {error}", False
    if not (isinstance(data, dict) and "expected" in data and "outcomes" in data):
        return None, "result.json is not a required-check packet: it has no expected and outcomes", False
    return data, None, False


def _upgraded_packet(bundle: str, data: Any) -> tuple[Any, Finding | None]:
    """The packet as record version 3, upgraded in memory when it is the prototype's (nothing is written back),
    and why it cannot be counted: it breaks the manufacturing-check-result contract (packet.invalid), or breaks it even upgraded (packet.unupgradable)."""
    upgraded = upgrade_packet(data)
    found = contracts.violations("manufacturing-check-result", upgraded)
    if not found:
        return upgraded, None
    problem = (
        f"result.json breaks manufacturing-check-result at {found[0].pointer or '/'}: {described(found[0])}"
    )
    if upgraded is data:
        return data, _packet_invalid(bundle, problem)
    shown = (
        f"result.json is record_version {data['record_version']}; upgraded in memory to {RECORD_VERSION}, "
    )
    return data, _packet_invalid(bundle, shown + problem.removeprefix("result.json "), "packet.unupgradable")


def _packet_invalid(bundle: str, message: str, code: str = "packet.invalid") -> Finding:
    data = {"code": code, "severity": "error", "path": f"{bundle}/result.json"}
    return Finding.model_validate({**data, "message": f"{bundle}: {message}"})


def _bundle_folders(root: Path, checks: str) -> tuple[list[Path], str | None]:
    """The bundle folders below the project folder `checks`, listed only once it resolves inside the project, or
    why it is refused and nothing below it is read."""
    try:
        folder = inside(root, checks)
    except PathOutsideRootError:
        return [], "resolves outside the project"
    except OSError as error:
        return [], f"cannot be resolved: {error}"
    try:
        return sorted(folder.iterdir()), None
    except FileNotFoundError:
        return [], None  # an absent checks folder holds no packets
    except NotADirectoryError:
        return [], "is not a folder"
    except OSError as error:
        return [], f"cannot be listed: {error}"


def _collect(
    root: Path, version: str, version_sha: str
) -> tuple[
    tuple[Packet, ...], tuple[Finding, ...], tuple[str, ...], tuple[DigestRefusal, ...], tuple[str, ...]
]:
    """collect_packets, with one typed refusal per packet finding: UNSEALED for a checks folder that resolves
    outside the project, a bundle with no result.json or manifest, a manifest that does not read or a bundle bound
    to another build; MALFORMED for a result.json that does not read or parse, is no packet, or breaks its
    contract."""
    checks = f"{SEALED_ROOT}/checks/{version}"
    packets, findings, bound, refusals, unread = [], [], [], [], []
    folders, refused = _bundle_folders(root, checks)
    if refused is not None:
        message = f"{checks}: {refused}; no packet is read from it"
        found = {"code": "packet.invalid", "severity": "error", "path": checks, "message": message}
        findings.append(Finding.model_validate(found))
        refusals.append(DigestRefusal.UNSEALED)
        unread.append(checks)
    for directory in folders:
        bundle = f"{checks}/{directory.name}"
        manifest, problem = _bound(root, bundle, version, version_sha)
        data: Any = None
        kind, not_read = DigestRefusal.UNSEALED, manifest is None
        if manifest is not None:
            data, problem, not_read = _collected(root, bundle)
            kind = DigestRefusal.MALFORMED
        if manifest is None or problem is not None:
            findings.append(_packet_invalid(bundle, str(problem)))
            refusals.append(kind)
            unread += [f"{bundle}/result.json"] if not_read else []
            continue
        bound.append(bundle)
        data, refusal = _upgraded_packet(bundle, data)
        if refusal is not None:
            findings.append(refusal)
            refusals.append(DigestRefusal.MALFORMED)
            continue
        packets.append(Packet(bundle, manifest.sha256, data))
    return tuple(packets), tuple(findings), tuple(bound), tuple(refusals), tuple(unread)


def collect_packets(
    root: Path, version: str, version_sha: str
) -> tuple[tuple[Packet, ...], tuple[Finding, ...], tuple[str, ...], tuple[str, ...]]:
    """The packets sealed for `version` under hw/checks/<V>/<S>/result.json, and a packet.invalid finding for
    each bundle that has no result.json or manifest, is unreadable, no packet or bound to another build (evidence.py:1207). The prototype skips a bundle without result.json; here a damaged
    packet cannot disappear that way. Also returns every sealed, bound bundle holding a collected packet,
    which the inventory holds whether or not the packet meets its contract, and the paths of the findings for
    the bundles it did not bind or whose result.json does not read."""
    packets, findings, bound, _, unread = _collect(root, version, version_sha)
    return packets, findings, bound, unread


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


def current_geometry(root: Path) -> dict[str, str | None]:
    """PN -> sha256 of each current design/parts/<PN>/model.py that reads as a regular file (impact.py:698)."""
    found = {}
    for path in sorted((root / documents.DESIGN / "parts").glob("*/model.py")):
        state = file_state(root, path.relative_to(root).as_posix())
        if state.sha256 is not None:
            found[path.parent.name] = state.sha256
    return found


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
# The placeholder path of a refused name. A real file with this exact name would be shadowed by it: accepted
# gap (ADR-0026), only a crafted name can trigger it.
UNSAFE_SOURCE = f"{SOURCES_DIR}/<a source name that is not valid UTF-8>"


_TEXT_CAPPED = (MANIFEST, "result.json")
"""The file names the reader parses as text: wherever they are cited, they are read through the text cap."""


def _sha256(target: Path) -> str:
    """The sha256 of the regular file `target`: a manifest or result.json read once through the text cap, so a
    file collection refuses never enters the inventory; any other file streamed."""
    if target.name in _TEXT_CAPPED:
        return hashlib.sha256(read_regular(target, MAX_TEXT_BYTES)).hexdigest()
    return sha256_regular(target)


def file_state(root: Path, path: str) -> FileState:
    """The sha256 of the regular file at the project path `path`, or why it cannot be read: an unnormalized
    path, one that resolves outside the project, a file that is not regular, a manifest or result.json past the
    text cap, or a missing one (evidence.py:1261). The file is read once, through `inside`; a link that resolves
    inside the project is followed."""
    inside_record = path.startswith((f"{documents.DESIGN}/", f"{SEALED_ROOT}/"))
    if not inside_record or "\\" in path or posixpath.normpath(path) != path:
        return FileState(problem=f"is not a normalized path inside {documents.DESIGN}/ or {SEALED_ROOT}/")
    try:
        return FileState(sha256=_sha256(inside(root, path)))
    except (FileNotFoundError, NotADirectoryError):
        return FileState(problem=MISSING)
    except PathOutsideRootError:
        return FileState(problem="resolves outside the project")
    except NotRegularFileError:
        return FileState(problem="is not a regular file")
    except FileOverCapError as error:
        return FileState(problem=f"is larger than {error.cap} bytes")
    except OSError:
        return FileState(problem="does not read")


def _raise_unless_missing(error: OSError) -> None:
    """os.walk's onerror for a walk that fails closed: a folder that does not read stops it; a folder that does
    not exist (the sources directory, or one removed during the walk) holds nothing."""
    if not isinstance(error, FileNotFoundError):
        raise error


def _sources(root: Path, *, strict: bool = False) -> tuple[list[str], bool]:
    """(every file below the sources directory (evidence.py:1306-1313), whether the walk met an unsafe name). `strict`
    raises OSError for a folder that does not read, which the default walk skips. A sources directory that
    resolves outside the project, or can't be resolved, is not listed: it is itself the one path returned,
    which the inventory then refuses. A file or folder whose name `safe_name` refuses is not listed or entered;
    the walk reports it, and `_acceptance_files` records `UNSAFE_SOURCE`, which the inventory refuses."""
    try:
        inside(root, SOURCES_DIR)
    except (PathOutsideRootError, OSError):
        return [SOURCES_DIR], False
    onerror = _raise_unless_missing if strict else None
    found: list[str] = []
    unsafe = False
    for directory, folders, names in os.walk(root / SOURCES_DIR, onerror=onerror, followlinks=False):
        rel = Path(directory).relative_to(root).as_posix()
        refused = [name for name in (*folders, *names) if not safe_name(name)]
        folders[:] = [name for name in folders if safe_name(name)]
        found += [f"{rel}/{name}" for name in names if safe_name(name)]
        unsafe = unsafe or bool(refused)
    return found, unsafe


def ledger_queries(record: RecordView) -> set[PathQuery]:
    """Every path the evidence and findings ledgers cite, structured or in prose."""
    found: set[PathQuery] = set()
    for entry in record.evidence:
        found |= entry_queries(entry)
    for disposition in record.dispositions:
        found |= disposition_queries(disposition)
    return found


def _sealed_manifest(root: Path, version: str) -> _Manifest:
    """The manifest.json of built `version`, read once. BuiltVersionError when it is not built or its manifest
    does not read."""
    rel = f"{SEALED_ROOT}/versions/{version}"
    where = f"hw/versions/{version}/{MANIFEST}"
    if not (root / rel / MANIFEST).is_file():
        raise BuiltVersionError(where, f"{version} is not a built version")
    manifest, problem = _manifest(root, rel)
    if manifest is None:
        raise BuiltVersionError(where, f"{version}: {problem}; build a new version")
    return manifest


def _acceptance_files(
    root: Path, record: RecordView, bound: Sequence[str], *, strict: bool = False
) -> dict[str, FileState]:
    """The state of every file the acceptance inventory and the ledger entries cite, beside the ledger files
    that exist and every file below the sources directory (`strict` as _sources)."""
    sources, unsafe = _sources(root, strict=strict)
    wanted = cited_paths(record, bound) | set(LEDGER_FILES) | set(sources)
    files = {path: file_state(root, path) for path in sorted(wanted)}
    if unsafe:
        files[UNSAFE_SOURCE] = FileState(problem=UNSAFE_PROBLEM)
    return {
        path: state
        for path, state in files.items()
        if path not in LEDGER_FILES or state.problem != MISSING  # a ledger file that is absent is not cited
    }


def _checks_refused(root: Path, version: str) -> bool:
    """Whether hw/checks or hw/checks/<V> exists as no directory: it would read as holding no packets."""
    hw = root / SEALED_ROOT
    return any(part.exists() and not part.is_dir() for part in (hw / "checks", hw / "checks" / version))


def _version_digest(root: Path, record: RecordView, version: str) -> VersionDigest:
    """Fails closed wherever the assessment's reading drops or skips an input: a check bundle collection refuses,
    a checks folder that is no directory, an unreadable sources folder (OSError) and an inventory path that does
    not read. A missing cited file is named in the refusal, a check file the ledger cites included: a refused
    check bundle doesn't stop the other citations being read. Each file is read once; no seal is re-hashed."""
    manifest = _sealed_manifest(root, version)
    if _checks_refused(root, version):
        return VersionDigest(refusal=DigestRefusal.UNSEALED)
    _, _, bound, refusals, _ = _collect(root, version, manifest.sha256)
    files = _acceptance_files(root, record, bound, strict=True)
    found, _ = acceptance_inventory(record, bound, files)
    missing = tuple(sorted(path for path, state in files.items() if state.problem == MISSING))
    if refusals:
        refused = DigestRefusal.MALFORMED if DigestRefusal.MALFORMED in refusals else DigestRefusal.UNSEALED
        return VersionDigest(refusal=refused, missing=missing)
    if found is None:
        return VersionDigest(refusal=DigestRefusal.UNFORMED, missing=missing)
    return VersionDigest(digest=acceptance_digest(found))


def version_digest(root: Path, record: Record, version: str) -> VersionDigest:
    """The acceptance digest (evidence_sha256) of built `version` for `record`, the current record of the project
    at `root`: the inventory and digest `assess` forms, read with no git (FR-013). The ledger path refusals that
    git decides stay the assessment's. No digest is formed when packet collection refuses a check bundle, when the inventory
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


def _snapshot(root: Path, version: str) -> tuple[Path | None, str]:
    """The record snapshot folder of built `version`, resolved inside the project; or None, and why, when it
    resolves outside the project or can't be resolved, so nothing is read from it."""
    rel = f"{SEALED_ROOT}/versions/{version}/record"
    try:
        return inside(root, rel), ""
    except PathOutsideRootError:
        return None, f"the record snapshot {rel} resolves outside the project"
    except OSError as error:
        return None, f"the record snapshot {rel} cannot be resolved: {error}"


def read_built_version(
    root: Path, record: Record, version: str, *, shipped_guidelines: Path | None
) -> BuiltVersion:
    """What the evidence of `record` (the current record of the project at `root`) reads about built
    `version`. BuiltVersionError when it is not built or its manifest does not read. AssemblyTooLargeError,
    before anything is read, when `record` is past the size budget (FR-055); a snapshot past it, or one that
    resolves outside the project, leaves the staleness not computed, with the refusal as its reason.

    `shipped_guidelines` is the directory of the shipped guideline sets the project's own sets override;
    None reads the project's sets only, so a build that resolved shipped sets reads as changed (stale, with
    guideline.catalog_missing), never as unchanged. TODO: the shipped sets become a benchhand package asset
    when the guideline catalog is ported (docs/design-plan.md, open items); until then the caller names
    the directory."""
    refuse_too_large(as_json(record.assembly))
    manifest = _sealed_manifest(root, version)
    geometry = current_geometry(root)
    packets, packet_findings, bound, unread = collect_packets(root, version, manifest.sha256)
    files = _acceptance_files(root, view(record), bound)
    verdicts = judge_all(root, ledger_queries(view(record)))
    layers = [Layer(root / documents.GUIDELINES_DIR, documents.GUIDELINES_DIR)]
    shipped = [Layer(shipped_guidelines, "shipped", shipped=True)] if shipped_guidelines is not None else []
    layers += shipped
    guidelines = discover_guidelines(layers)
    snapshot, refused = _snapshot(root, version)
    staleness: ChangedSinceBuild | NotComputed = NotComputed(refused)
    catalog_missing, affected = False, frozenset[str]()
    if snapshot is not None:
        snapshot_guidelines = snapshot / documents.GUIDELINES_DIR.removeprefix(f"{documents.DESIGN}/")
        sides = _Sides(
            version_geometry(manifest.data),
            geometry,
            discover_guidelines([Layer(snapshot_guidelines, copies=True)]),
            guidelines,
        )
        catalog_missing = holds_shipped_copies(snapshot_guidelines) and not guidelines.has_shipped
        staleness, affected = _staleness(snapshot, record, sides, catalog_missing)
    return BuiltVersion(
        label=version,
        manifest_sha256=manifest.sha256,
        staleness=staleness,
        packets=packets,
        packet_findings=packet_findings,
        unread_packets=unread,
        bound_bundles=bound,
        current_geometry=geometry,
        files=files,
        path_verdicts=verdicts,
        guidelines=guidelines,
        guideline_catalog_missing=catalog_missing,
        catalog_missing_subjects=affected,
    )
