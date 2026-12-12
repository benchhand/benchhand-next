# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The evidence reader upgrades a prototype (record_version 2) packet and snapshot of a built version in memory.

A converted project has its authored record under design/ and its prototype history under hw/, where it lies
(FR-005): a future migrate apply copies the authored files and leaves hw/ untouched
(docs/contract/record-migration.md), so the project keeps its built versions at record_version 2. The reader
checks the seal on the bytes on disk, then upgrades what it reads with migrate's own rules, never writes, and
the digests keep covering the bytes on disk.
"""

from __future__ import annotations

import builtins
import json
import shutil
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from benchhand_core.record.documents import ASSEMBLY
from benchhand_core.record.errors import RecordError
from benchhand_core.record.evidence import fingerprints as fp
from benchhand_core.record.evidence.assess import assess
from benchhand_core.record.evidence.built import BuiltVersion, ChangedSinceBuild, NotComputed
from benchhand_core.record.evidence.reader import read_built_version, read_snapshot
from benchhand_core.record.evidence.view import view
from benchhand_core.record.migrate.sealed import upgrade_packet, upgrade_snapshot_document
from benchhand_core.record.model import Record
from benchhand_core.record.rules.assembly import inventory
from benchhand_core.record.store import document_from_text, load_record
from benchhand_core.storage.layout import ProjectLayout
from benchhand_core.storage.legacy import legacy_tree
from record_support import convert

from ..conftest import LAMP_ARM_HW
from .conftest import seal, sha256
from .digest_case import build_version, write_case

TODAY = date(2026, 6, 1)
REPLAY_HW = Path(__file__).resolve().parents[5] / "tests/fixtures/replay/hw"
PACKET = "hw/checks/v1/cad"
VERSION = "hw/versions/v1"

# The acceptance inventory of `migrated_v2` and its evidence_sha256, derived once (bhn-aef fix round 1) without
# the production helpers: the files were listed by the inventory's definition (digest.py, evidence.py:1283-1317)
# read off the fixture (the ledger files that exist, the ledger entry's artifact, bundle manifest and source and
# criterion-source artifacts, the version's packet manifests, every file under design/manufacturing/sources/ and
# each part's specification artifact), each hashed with hashlib, and the digest computed by hand as the sha256 of
# the canonical JSON {"schema": "cad-acceptance-inventory/1", "files": sorted [path, sha256] pairs}. The
# reader gave the same set and digest. Authored files are under design/, sealed history under hw/ (bhn-9rr9).
V2_INVENTORY = [
    "design/docs/readback.txt",
    "design/manufacturing/evidence.yaml",
    "design/manufacturing/sources/curves/creep.csv",
    "design/manufacturing/sources/datasheet.txt",
    "design/parts/LMP-0001/sources/coupon.txt",
    "design/parts/LMP-0010/sources/lampholder-insert-requirement.md",
    "design/verification.csv",
    "hw/captures/v1/bench/manifest.json",
    "hw/checks/v1/cad/manifest.json",
]
V2_EVIDENCE_SHA256 = "b4b5af2adcf6e5c0db7d95461aacbb60b9563b428d12c2074b654814a498f835"


def hashes(directory: Path) -> dict[str, str]:
    """Every file below `directory` with its sha256."""
    return {
        path.relative_to(directory).as_posix(): sha256(path)
        for path in sorted(directory.rglob("*"))
        if path.is_file()
    }


def _version_sha(root: Path) -> str:
    return sha256(root / VERSION / "manifest.json")


@pytest.fixture
def migrated_v2(tmp_path: Path) -> Path:
    """A prototype lamp-arm project with v1 built at record_version 2 (a v2 snapshot, a v2 packet, both
    sealed), converted: its live record is v3 under design/, its sealed history is under hw/ as the prototype
    wrote it."""
    source = tmp_path / "source"
    shutil.copytree(LAMP_ARM_HW, source / "hw")
    write_case(source, "hw", built_as=2)
    root = tmp_path / "migrated"
    shutil.copytree(source / "hw", root / "hw")
    convert(root / "hw", root)
    ledger = root / "design" / "manufacturing" / "evidence.yaml"  # its artifact cited where it now lies
    ledger.write_text(
        ledger.read_text(encoding="utf-8").replace("hw/docs/", "design/docs/"), encoding="utf-8"
    )
    assert hashes(root / "hw") == hashes(source / "hw"), "the conversion changed hw/"
    return root


def read(root: Path) -> tuple[Record, BuiltVersion]:
    record = load_record(root)
    return record, read_built_version(root, record, "v1", shipped_guidelines=None, legacy_record=True)


def dumped(root: Path) -> dict[str, Any]:
    record, built = read(root)
    return assess(record, built, TODAY).model_dump(mode="json", by_alias=True, exclude_none=True)


def codes(result: dict[str, Any]) -> set[str]:
    return {finding["code"] for finding in result["findings"]}


def test_a_v2_packet_upgrades_in_memory_and_counts(migrated_v2: Path) -> None:
    on_disk = (migrated_v2 / PACKET / "result.json").read_bytes()
    assert json.loads(on_disk)["record_version"] == 2
    _, built = read(migrated_v2)
    assert built.packet_findings == ()
    [packet] = built.packets
    assert packet.data["record_version"] == 3
    assert packet.bundle == PACKET
    assert (migrated_v2 / PACKET / "result.json").read_bytes() == on_disk  # nothing is written back


def test_a_v2_snapshot_upgrades_in_memory_and_staleness_is_computed(migrated_v2: Path) -> None:
    on_disk = hashes(migrated_v2 / VERSION)
    _, built = read(migrated_v2)
    assert built.staleness == ChangedSinceBuild({})
    assert "record_version: 2" in (migrated_v2 / VERSION / "record/product.yaml").read_text(encoding="utf-8")
    assert hashes(migrated_v2 / VERSION) == on_disk


def test_a_v2_snapshot_that_cannot_be_upgraded_leaves_staleness_not_computed(migrated_v2: Path) -> None:
    """hole_d beside hole_diameter_mm is a conflict the heat-set-keys rule refuses (migrate.key_conflict)."""
    interfaces = migrated_v2 / VERSION / "record/interfaces.yaml"
    text = interfaces.read_text(encoding="utf-8")
    assert "hole_d:" in text
    interfaces.write_text(text.replace("hole_d:", "hole_diameter_mm: 1\n      hole_d:", 1), encoding="utf-8")
    seal(migrated_v2 / VERSION, version="v1")
    _, built = read(migrated_v2)
    assert isinstance(built.staleness, NotComputed)
    assert "interfaces.yaml" in built.staleness.reason


def test_a_v2_packet_that_cannot_be_upgraded_is_a_finding_and_counts_as_nothing(migrated_v2: Path) -> None:
    result_json = migrated_v2 / PACKET / "result.json"
    data = json.loads(result_json.read_text(encoding="utf-8"))
    data["producer"] = 7  # a v2 form that breaks the v3 contract, which upgrading cannot repair
    result_json.write_text(json.dumps(data, indent=1, sort_keys=True), encoding="utf-8")
    seal(migrated_v2 / PACKET, version_manifest_sha256=_version_sha(migrated_v2))
    _, built = read(migrated_v2)
    assert built.packets == ()
    [finding] = built.packet_findings
    assert finding.code == "packet.unupgradable"
    assert finding.path == f"{PACKET}/result.json"
    assert "record_version 2" in finding.message
    assert "/producer" in finding.message
    assert PACKET in built.bound_bundles  # sealed and bound, so the inventory holds it


def test_a_v3_packet_is_unchanged(migrated_v2: Path, tmp_path: Path) -> None:
    twin = rebuilt_in_v3(migrated_v2, tmp_path)
    on_disk = json.loads((twin / PACKET / "result.json").read_text(encoding="utf-8"))
    assert on_disk["record_version"] == 3
    _, built = read(twin)
    [packet] = built.packets
    assert dict(packet.data) == on_disk
    assert built.packet_findings == ()


def test_a_v3_packet_that_breaks_its_contract_stays_packet_invalid(migrated_v2: Path, tmp_path: Path) -> None:
    twin = rebuilt_in_v3(migrated_v2, tmp_path)
    result_json = twin / PACKET / "result.json"
    data = json.loads(result_json.read_text(encoding="utf-8"))
    data["producer"] = 7
    result_json.write_text(json.dumps(data, indent=1, sort_keys=True), encoding="utf-8")
    seal(twin / PACKET, version_manifest_sha256=_version_sha(twin))
    _, built = read(twin)
    assert [finding.code for finding in built.packet_findings] == ["packet.invalid"]


def _snapshot(root: Path, record: Record) -> Record:
    """The record snapshot of v1, read through the legacy tree as the reader reads it."""
    with legacy_tree(ProjectLayout(root, legacy_record=True)) as tree:
        assert tree is not None
        return read_snapshot(tree, f"{VERSION}/record", record)


def rebuilt_in_v3(migrated_v2: Path, tmp_path: Path) -> Path:
    """The twin: the migrated project with v1 built again in v3 forms, from its migrated documents."""
    twin = tmp_path / "twin"
    shutil.copytree(migrated_v2, twin)
    shutil.rmtree(twin / "hw/versions")
    shutil.rmtree(twin / "hw/checks")
    build_version(twin, "design", 3)
    return twin


def test_a_v2_built_version_and_its_v3_twin_agree(migrated_v2: Path, tmp_path: Path) -> None:
    """Everything the upgrade feeds agrees with a version built in v3 forms from the same record: the
    packet's data, the built snapshot's fingerprints, staleness and the expected digest. The inventory agrees
    on every key but the packet's manifest, which states the sealed bytes and so differs."""
    twin = rebuilt_in_v3(migrated_v2, tmp_path)
    record, built = read(migrated_v2)
    twin_record, twin_built = read(twin)
    assert [dict(p.data) for p in built.packets] == [dict(p.data) for p in twin_built.packets]
    assert built.staleness == twin_built.staleness == ChangedSinceBuild({})
    snapshot = _snapshot(migrated_v2, record)
    twin_snapshot = _snapshot(twin, twin_record)
    placed = inventory(snapshot.assembly, snapshot.parts)[0]
    twin_placed = inventory(twin_snapshot.assembly, twin_snapshot.parts)[0]
    assert fp.subject_fingerprints(view(snapshot), placed, built.current_geometry) == fp.subject_fingerprints(
        view(twin_snapshot), twin_placed, twin_built.current_geometry
    )
    result, twin_result = dumped(migrated_v2), dumped(twin)
    assert result["expected_sha256"] == twin_result["expected_sha256"]
    manifest = f"{PACKET}/manifest.json"
    ours, theirs = result["acceptance"]["inventory"], twin_result["acceptance"]["inventory"]
    assert ours[manifest] != theirs[manifest]
    assert {k: v for k, v in ours.items() if k != manifest} == {
        k: v for k, v in theirs.items() if k != manifest
    }
    assert result["statuses"] == twin_result["statuses"]
    assert codes(result) == codes(twin_result)


def test_a_v2_built_versions_evidence_digest_is_the_one_of_its_bytes(migrated_v2: Path) -> None:
    """Pin: the inventory and digest of a v2 built version, both fixed literals, so a dropped or added entry, or
    a digest of upgraded forms instead of the bytes on disk, fails. A digest already recorded for one stays
    valid."""
    acceptance = dumped(migrated_v2)["acceptance"]
    assert sorted(acceptance["inventory"]) == V2_INVENTORY
    assert acceptance["evidence_sha256"] == V2_EVIDENCE_SHA256
    assert (
        json.loads((migrated_v2 / PACKET / "result.json").read_text(encoding="utf-8"))["record_version"] == 2
    )
    assert acceptance["inventory"] == {path: sha256(migrated_v2 / path) for path in V2_INVENTORY}


@pytest.mark.parametrize("form", [2, 3])
def test_a_consistent_packet_earns_its_obligation_status_in_both_forms(
    form: int, migrated_v2: Path, tmp_path: Path
) -> None:
    """The pinned fixture's packet contradicts itself (a fail outcome under a pass result), so assessment
    refuses it in both forms. With the outcome and the aggregate agreeing, the v2 packet, upgraded in
    memory, and its v3 twin each supply the obligation's status."""
    root = migrated_v2 if form == 2 else rebuilt_in_v3(migrated_v2, tmp_path)
    result_json = root / PACKET / "result.json"
    data = json.loads(result_json.read_text(encoding="utf-8"))
    assert data["record_version"] == form
    data["outcomes"][0]["outcome"] = "pass"
    result_json.write_text(json.dumps(data, indent=1, sort_keys=True), encoding="utf-8")
    seal(root / PACKET, version_manifest_sha256=_version_sha(root))
    result = dumped(root)
    assert "packet.invalid" not in codes(result)
    assert "packet.unupgradable" not in codes(result)
    [status] = [s for s in result["statuses"] if s["obligation"]["id"] == "cad.readback@LMP-0001"]
    assert status["result"] == "pass"
    assert status["sources"] == [PACKET]


# --- Sealed history reads unchanged after the 006 contract bumps (006 FR-033, FR-019) -------------------------

REPLAY_ROOT = REPLAY_HW.parent
REFUSED_SNAPSHOTS = ("v1", "v2")
PACKETS = sorted(
    path.relative_to(REPLAY_HW).as_posix() for path in (REPLAY_HW / "checks").glob("*/*/result.json")
)
# sha256 of the replay product.yaml of each snapshot, read off the files with `shasum -a 256` (a literal, not
# computed by the code under test): the read must leave them as they are.
REPLAY_PRODUCT_SHA256 = {
    "v1": "cf20e1943c5b2210c0ea7b143e258ec16898f2ff2764dcf7777cf51396722435",
    "v2": "29334450cb637cc9d65949e16f8cf9440ceaafc1e2a3c329a10604c5b6b69488",
}


def test_the_complete_sealed_snapshot_still_reads_and_its_bytes_are_untouched(migrated_v2: Path) -> None:
    """The migrated v2 build is the only complete sealed snapshot under tests/. It reads, document by document
    upgraded, after the record/part, record/assembly and record/common contract bumps (FR-033), and the read
    leaves every byte of it as it was."""
    record = load_record(migrated_v2)
    before = hashes(migrated_v2 / VERSION)
    snapshot = _snapshot(migrated_v2, record)
    assert snapshot.assembly.operations
    assert snapshot.parts
    assert hashes(migrated_v2 / VERSION) == before


@pytest.mark.parametrize("version", REFUSED_SNAPSHOTS)
def test_the_replay_snapshots_upgrade_document_by_document_but_are_refused_whole(
    version: str, migrated_v2: Path
) -> None:
    """The replay v1 and v2 snapshots are spec 001's synthetic hybrid-replay fixture, never a complete record
    (no `units`), so FR-033's \"still reads\" does not apply and refusal is the fail-closed answer. Their
    documents still upgrade and the bytes stay as they were."""
    record = REPLAY_HW / "versions" / version / "record"
    documents = sorted(path for path in record.rglob("*.yaml") if path.is_file())
    assert {path.name for path in documents} >= {"product.yaml", "assembly.yaml"}
    before = hashes(record)
    assert sha256(record / "product.yaml") == REPLAY_PRODUCT_SHA256[version]
    for path in documents:
        relative = path.relative_to(record).as_posix()
        upgraded = upgrade_snapshot_document(relative, path.read_text(encoding="utf-8"))
        assert upgraded
        if relative == "product.yaml":
            assert "record_version: 3" in upgraded
    with pytest.raises(RecordError), legacy_tree(ProjectLayout(REPLAY_ROOT, legacy_record=True)) as tree:
        assert tree is not None
        read_snapshot(tree, f"hw/versions/{version}/record", load_record(migrated_v2))
    assert hashes(record) == before


@pytest.mark.parametrize("relative", PACKETS)
def test_every_sealed_packet_still_upgrades_and_its_bytes_are_untouched(relative: str) -> None:
    path = REPLAY_HW / relative
    before = sha256(path)
    data = json.loads(path.read_text(encoding="utf-8"))
    upgraded = upgrade_packet(data)
    assert upgraded["outcomes"] == data["outcomes"]
    assert sha256(path) == before


def test_a_sealed_assembly_with_a_place_step_and_no_retained_by_reads(tmp_path: Path) -> None:
    """The schema never requires retained_by, so a sealed snapshot's place step without one reads whole."""
    record = tmp_path / "record"
    shutil.copytree(REPLAY_HW / "versions/v2/record", record)
    assembly = record / "assembly.yaml"
    text = (
        "occurrences:\n  - id: body\n    PN: SYN-0001\n  - id: base\n    PN: SYN-0002\n"
        "subassemblies:\n  - id: main\n    title: Main\n    occurrences: ['@body', '@base']\n"
        "joints: []\n"
        "operations:\n  - id: op-1\n    kind: place\n    part: '@body'\n"
        "    into: '@base'\n    direction: [0, 0, -1]\n"
        "    acceptance: {kind: seated, features: [underside, floor]}\n"
    )
    assembly.write_text(text, encoding="utf-8")
    assert "kind: place" in text
    assert "retained_by" not in text
    before = hashes(record)
    upgraded = upgrade_snapshot_document("assembly.yaml", text)
    document = document_from_text(ASSEMBLY, upgraded).model_dump(mode="json", exclude_none=True)
    assert [step["kind"] for step in document["operations"]] == ["place"]
    assert hashes(record) == before


def test_the_upgrade_opens_no_path_however_the_text_names_one(monkeypatch: pytest.MonkeyPatch) -> None:
    """The upgrade works on text it is given: text naming ../outside.yaml and an absolute path comes back
    upgraded while every way of opening a file raises. Out-of-root and symlink refusal is spec 003's path
    control (bhn-kumu), not this reader's."""
    product = (REPLAY_HW / "versions/v2/record/product.yaml").read_text(encoding="utf-8")
    text = f"{product}x_includes:\n  - ../outside.yaml\n  - /etc/passwd\n"
    assert "../outside.yaml" in text

    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError(f"the upgrade opened a path: {args!r}")

    with monkeypatch.context() as patched:
        patched.setattr(builtins, "open", refuse)
        patched.setattr(Path, "open", refuse)
        patched.setattr(Path, "read_text", refuse)
        upgraded = upgrade_snapshot_document("product.yaml", text)
    assert "record_version: 3" in upgraded
    assert "../outside.yaml" in upgraded
