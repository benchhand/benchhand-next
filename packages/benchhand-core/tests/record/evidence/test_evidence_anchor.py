# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""validate's acceptance-anchor rule (spec 007 FR-046), ported from the prototype's validate.py
`check_acceptance_anchor` (412b5d9, :871-898) and its oracle test, test_release.py:1368
`test_evidence_accepted_after_the_freeze_needs_a_new_anchor`, on the migrated lamp-arm record."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

import pytest
import yaml
from benchhand_core.record.evidence.assess import assess
from benchhand_core.record.evidence.reader import read_built_version
from benchhand_core.record.finding import Finding
from benchhand_core.record.rules.evidence_anchor import EVIDENCE_ANCHOR, EVIDENCE_ANCHOR_UNASSESSED
from benchhand_core.record.store import load_record
from benchhand_core.record.validate import validate

from .conftest import seal, sha256, write_yaml
from .digest_case import write_case

ANCHOR_CODES = (EVIDENCE_ANCHOR, EVIDENCE_ANCHOR_UNASSESSED)
LATE_PLAN = {
    "id": "EV-099",
    "requirement": "REQ-001",
    "subject": {"product": True},
    "level": "cad_valid",
    "result": "planned",
    "method": "TST late plan",
}


def _edit_yaml(path: Path, change: Callable[[Any], object]) -> None:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    change(data)
    write_yaml(path, data)


def _assessed_anchor(root: Path) -> str:
    """The evidence_sha256 the evidence assessment forms for v1: the digest a freeze anchors."""
    record = load_record(root)
    built = read_built_version(root, record, "v1", shipped_guidelines=None)
    acceptance = assess(record, built, date(2026, 6, 1)).model_dump(mode="json")["acceptance"]
    assert acceptance["status"] == "formed", acceptance
    return acceptance["evidence_sha256"]


def _freeze(root: Path, anchor: str, version: str = "v1") -> None:
    frozen = {
        "version": version,
        "manifest_sha256": sha256(root / "hw" / "versions" / "v1" / "manifest.json"),
        "decision": "DR-001",
        "evidence_sha256": anchor,
    }
    _edit_yaml(root / "design" / "product.yaml", lambda product: product["flow"].update(frozen=frozen))


def _frozen(lamp_arm: Path) -> Path:
    """The lamp-arm project with a ledger, sources, a sealed v1 and a packet bound to it, frozen at v1 with the
    assessment's anchor."""
    write_case(lamp_arm, built_as=3)
    _freeze(lamp_arm, _assessed_anchor(lamp_arm))
    return lamp_arm


def _anchor_findings(root: Path) -> list[Finding]:
    return [finding for finding in validate(root) if finding.code in ANCHOR_CODES]


def _append_late_plan(root: Path) -> None:
    _edit_yaml(
        root / "design" / "manufacturing" / "evidence.yaml", lambda data: data["entries"].append(LATE_PLAN)
    )


def test_an_unchanged_freeze_gives_no_anchor_finding(lamp_arm: Path) -> None:
    assert _anchor_findings(_frozen(lamp_arm)) == []


def test_evidence_accepted_after_the_freeze_needs_a_new_anchor(lamp_arm: Path) -> None:
    root = _frozen(lamp_arm)
    anchor = yaml.safe_load((root / "design" / "product.yaml").read_text())["flow"]["frozen"][
        "evidence_sha256"
    ]
    _append_late_plan(root)
    load_record(root)  # the ledger still reads: the finding is the changed digest, not an unread document
    [finding] = _anchor_findings(root)
    assert (finding.code, finding.severity.value, finding.path, finding.pointer) == (
        EVIDENCE_ANCHOR,
        "error",
        "design/product.yaml",
        "/flow/frozen/evidence_sha256",
    )
    assert "changed after the freeze" in finding.message
    current = _assessed_anchor(root)
    assert anchor not in finding.message and current not in finding.message  # FR-040: no digest is quoted
    _freeze(root, current)  # re-anchored, as a decision the user approves records it
    assert _anchor_findings(root) == []


def test_a_source_added_after_the_freeze_needs_a_new_anchor(lamp_arm: Path) -> None:
    root = _frozen(lamp_arm)
    (root / "design" / "manufacturing" / "sources" / "late.txt").write_text("late\n", encoding="utf-8")
    assert [f.code for f in _anchor_findings(root)] == [EVIDENCE_ANCHOR]


def test_an_inventory_that_cannot_form_is_an_anchor_finding_and_no_exception(lamp_arm: Path) -> None:
    root = _frozen(lamp_arm)
    os.remove(root / "design" / "docs" / "readback.txt")  # an artifact the ledger entry cites
    [finding] = _anchor_findings(root)
    assert (finding.code, finding.severity.value) == (EVIDENCE_ANCHOR, "error")
    assert "cannot be formed" in finding.message and "readback" not in finding.message


def test_a_linked_source_is_an_anchor_finding_that_names_no_path(lamp_arm: Path, tmp_path: Path) -> None:
    root = _frozen(lamp_arm)
    outside = tmp_path / "outside.txt"
    outside.write_text("outside\n", encoding="utf-8")
    (root / "design" / "manufacturing" / "sources" / "linked.txt").symlink_to(outside)
    [finding] = _anchor_findings(root)
    assert finding.code == EVIDENCE_ANCHOR
    assert str(tmp_path) not in finding.message and "linked" not in finding.message


def test_a_frozen_version_that_is_not_built_is_an_anchor_finding(lamp_arm: Path) -> None:
    root = _frozen(lamp_arm)
    _freeze(root, _assessed_anchor(root), version="v2")
    [finding] = _anchor_findings(root)
    assert (finding.code, finding.severity.value) == (EVIDENCE_ANCHOR, "error")
    assert "not built" in finding.message


def test_a_frozen_version_that_fails_its_seal_is_an_anchor_finding(lamp_arm: Path) -> None:
    root = _frozen(lamp_arm)
    with (root / "hw" / "versions" / "v1" / "record" / "product.yaml").open("a", encoding="utf-8") as stream:
        stream.write("# changed after the seal\n")
    assert [f.code for f in _anchor_findings(root)] == [EVIDENCE_ANCHOR]


def test_a_cited_bundle_payload_changed_under_its_manifest_is_an_anchor_finding(lamp_arm: Path) -> None:
    """The inventory holds a cited bundle's manifest, not its payload: only the bundle's seal shows the payload
    the ledger relied on changed, and the assessment refuses that entry's credit."""
    root = _frozen(lamp_arm)
    bundle = root / "hw" / "captures" / "v1" / "bench"
    manifest = (bundle / "manifest.json").read_bytes()
    (bundle / "photo.txt").write_text("another photo\n", encoding="utf-8")
    assert (bundle / "manifest.json").read_bytes() == manifest
    [finding] = _anchor_findings(root)
    assert (finding.code, finding.severity.value) == (EVIDENCE_ANCHOR, "error")
    assert "fails its seal" in finding.message and "bench" not in finding.message


@pytest.mark.parametrize(
    "manifest",
    ["versions/v1/manifest.json", "checks/v1/cad/manifest.json", "captures/v1/bench/manifest.json"],
    ids=["version", "packet", "cited-bundle"],
)
def test_a_manifest_nested_too_deep_is_an_anchor_finding_and_no_exception(
    lamp_arm: Path, manifest: str
) -> None:
    """FR-026: input past the parser's depth bound gives a named finding and no partial digest. The C JSON
    decoder's bound does not follow sys.setrecursionlimit, so the input is a real 40 KB manifest nested
    20,000 deep, past CPython 3.12's bound."""
    root = _frozen(lamp_arm)
    depth = 20_000
    (root / "hw" / manifest).write_text("[" * depth + "]" * depth, encoding="utf-8")
    [finding] = _anchor_findings(root)
    assert (finding.code, finding.severity.value) == (EVIDENCE_ANCHOR, "error")
    assert "nested too deep" in finding.message


BROKEN_PACKET = json.dumps({"expected": [], "outcomes": []})  # a packet's keys, but not its contract
UNSEALED = "fails its seal"
MALFORMED = "does not parse"


@pytest.mark.parametrize(
    ("files", "bound", "shown"),
    [
        ({"result.json": "{not json"}, True, MALFORMED),
        ({"result.json": "{}"}, True, MALFORMED),
        ({"result.json": BROKEN_PACKET}, True, MALFORMED),
        ({"result.json": BROKEN_PACKET}, False, UNSEALED),
        ({"note.txt": "no result\n"}, True, UNSEALED),
    ],
    ids=["invalid-json", "no-packet", "breaks-contract", "another-build", "no-result"],
)
def test_a_check_bundle_that_collection_refuses_is_an_anchor_finding(
    lamp_arm: Path, files: dict[str, str], bound: bool, shown: str
) -> None:
    """A sealed check bundle added after the freeze that packet collection refuses never enters the inventory,
    so the digest alone would not show it: the refusal itself is the finding, with no digest (FR-046)."""
    root = _frozen(lamp_arm)
    bundle = root / "hw" / "checks" / "v1" / "late"
    bundle.mkdir()
    for name, text in files.items():
        (bundle / name).write_text(text, encoding="utf-8")
    version_sha = sha256(root / "hw" / "versions" / "v1" / "manifest.json")
    seal(bundle, version_manifest_sha256=version_sha if bound else "f" * 64)
    [finding] = _anchor_findings(root)
    assert (finding.code, finding.severity.value) == (EVIDENCE_ANCHOR, "error")
    assert shown in finding.message and "late" not in finding.message


def test_a_checks_folder_that_is_no_directory_is_an_anchor_finding(lamp_arm: Path) -> None:
    root = _frozen(lamp_arm)
    checks = root / "hw" / "checks" / "v1"
    shutil.rmtree(checks)
    checks.write_text("not a folder\n", encoding="utf-8")
    [finding] = _anchor_findings(root)
    assert finding.code == EVIDENCE_ANCHOR and UNSEALED in finding.message


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads a folder whatever its mode")
def test_a_sources_folder_that_does_not_read_is_an_anchor_finding(lamp_arm: Path) -> None:
    """The assessment's walk skips a folder that does not read; the anchor's fails closed instead."""
    root = _frozen(lamp_arm)
    curves = root / "design" / "manufacturing" / "sources" / "curves"
    curves.chmod(0)
    try:
        [finding] = _anchor_findings(root)
    finally:
        curves.chmod(0o755)
    assert finding.code == EVIDENCE_ANCHOR and "cannot be formed" in finding.message


def test_a_disposition_producer_payload_changed_under_its_manifest_is_an_anchor_finding(
    lamp_arm: Path,
) -> None:
    """A finding disposition's producer bundle outside the frozen version's checks: the inventory holds its
    manifest, so only its seal shows a payload changed under an unchanged manifest."""
    hw = lamp_arm / "hw"
    write_case(lamp_arm, built_as=3)
    producer = hw / "checks" / "v0" / "old"
    producer.mkdir(parents=True)
    (producer / "report.txt").write_text("old report\n", encoding="utf-8")
    bundle = {"bundle": "hw/checks/v0/old", "manifest_sha256": seal(producer)}
    disposition = {"finding": "late_finding", "producer": bundle, "status": "open", "reason": "Kept open."}
    write_yaml(lamp_arm / "design" / "manufacturing" / "findings.yaml", {"dispositions": [disposition]})
    _freeze(lamp_arm, _assessed_anchor(lamp_arm))
    assert _anchor_findings(lamp_arm) == []
    manifest = (producer / "manifest.json").read_bytes()
    (producer / "report.txt").write_text("another report\n", encoding="utf-8")
    assert (producer / "manifest.json").read_bytes() == manifest
    [finding] = _anchor_findings(lamp_arm)
    assert finding.code == EVIDENCE_ANCHOR and UNSEALED in finding.message


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads a folder whatever its mode")
def test_a_cited_bundle_folder_that_does_not_read_fails_its_seal(lamp_arm: Path) -> None:
    """A folder of a sealed bundle that the walk cannot list could hold any unlisted file: the seal fails."""
    root = _frozen(lamp_arm)
    hidden = root / "hw" / "captures" / "v1" / "bench" / "hidden"
    hidden.mkdir()
    (hidden / "extra.txt").write_text("unlisted\n", encoding="utf-8")
    hidden.chmod(0)
    try:
        [finding] = _anchor_findings(root)
    finally:
        hidden.chmod(0o755)
    assert finding.code == EVIDENCE_ANCHOR and UNSEALED in finding.message


@pytest.mark.parametrize("form", ["file", "dangling-link"])
def test_a_checks_parent_that_is_no_directory_is_an_anchor_finding(
    lamp_arm: Path, tmp_path: Path, form: str
) -> None:
    """A freeze with no packets: hw/checks as a file or a dangling link would read as holding none."""
    hw = lamp_arm / "hw"
    write_case(lamp_arm, built_as=3)
    shutil.rmtree(hw / "checks")
    _freeze(lamp_arm, _assessed_anchor(lamp_arm))
    assert _anchor_findings(lamp_arm) == []
    if form == "file":
        (hw / "checks").write_text("not a folder\n", encoding="utf-8")
    else:
        (hw / "checks").symlink_to(tmp_path / "absent")
    [finding] = _anchor_findings(lamp_arm)
    assert finding.code == EVIDENCE_ANCHOR and UNSEALED in finding.message


@pytest.mark.parametrize(
    "module",
    [
        "benchhand_core.record.validate",
        "benchhand_core.record.evidence.reader",
        "benchhand_core.record.rules.evidence_anchor",
        "benchhand_core.record.migrate",
    ],
)
def test_each_module_imports_first_in_a_fresh_interpreter(module: str) -> None:
    """validate imports the anchor rule, whose reader imports the migrate package, whose service imports validate:
    each must import first without a cycle."""
    done = subprocess.run(
        [sys.executable, "-c", f"import {module}"], capture_output=True, text=True, check=False
    )
    assert done.returncode == 0, done.stderr


def test_a_freeze_whose_record_does_not_read_in_full_is_unassessed_not_stale(lamp_arm: Path) -> None:
    """bhn-5k7 (prototype benchhand-98ve): a missing required input makes the record incomplete, and an
    incomplete record's anchor is unassessed. The evidence changed too, yet no stale finding is given."""
    root = _frozen(lamp_arm)
    _append_late_plan(root)
    (root / "design" / "requirements.yaml").write_text("requirements: [unclosed\n", encoding="utf-8")
    [finding] = _anchor_findings(root)
    assert (finding.code, finding.severity.value, finding.pointer) == (
        EVIDENCE_ANCHOR_UNASSESSED,
        "info",
        "/flow/frozen/evidence_sha256",
    )


def test_a_product_without_its_use_case_is_refused_by_its_contract_and_never_stale(lamp_arm: Path) -> None:
    """bhn-5k7: the prototype read a product.yaml without use_case as complete; record_version 3's contract
    requires the key, so product.yaml does not read and the anchor rule, whose input did not read, is silent."""
    root = _frozen(lamp_arm)
    _append_late_plan(root)
    _edit_yaml(root / "design" / "product.yaml", lambda product: product.pop("use_case"))
    codes = [finding.code for finding in validate(root)]
    assert "record.schema" in codes
    assert not set(ANCHOR_CODES) & set(codes)


def test_a_freeze_without_an_anchor_gives_no_anchor_finding(lamp_arm: Path) -> None:
    """The release refuses a freeze with no evidence_sha256; validate reads it (test_release.py:1363)."""
    root = _frozen(lamp_arm)
    _edit_yaml(
        root / "design" / "product.yaml", lambda product: product["flow"]["frozen"].pop("evidence_sha256")
    )
    _append_late_plan(root)
    assert _anchor_findings(root) == []
