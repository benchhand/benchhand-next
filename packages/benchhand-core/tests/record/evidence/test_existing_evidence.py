# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""An existing part's evidence rows and fingerprint (spec 006 FR-005, FR-006; US1 scenarios 5 and 6).

Ported from prototype #333 (merge 2ef059f8), rewritten to the plan's rule (research R7, R13): where #333 gives an
existing part no obligation of its own, this record gives it five `not_applicable` rows, each with its reason.
Only reviewed case data is copied; nothing here fetches or runs prototype code.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

from benchhand_core.record.evidence import fingerprints as fp
from benchhand_core.record.evidence.assess import assess
from benchhand_core.record.evidence.obligations import required_checks
from benchhand_core.record.evidence.reader import read_built_version
from benchhand_core.record.evidence.record_decided import EXISTING_FAMILIES, record_decided
from benchhand_core.record.evidence.view import view
from benchhand_core.record.rules.assembly import inventory
from benchhand_core.record.store import load_record

from ..test_existing_parts import MOUNT, PRODUCT, edit, with_mount
from .conftest import WritePacket, build
from .test_evidence import packet

IF_ID = "IF-900"
ROWS = [f"{family}@{MOUNT}" for family in EXISTING_FAMILIES]
FIT = f"interface.fit@{IF_ID}"


def critical(document: dict[str, Any]) -> None:
    for item in document["interfaces"]:
        if item["id"] == IF_ID:
            item["functional"] = {
                "critical": {
                    "status": "known",
                    "value": True,
                    "basis": "user_declared",
                    "sources": [
                        {"kind": "user", "reference": "Mount carries the lamp", "origin": "product owner"}
                    ],
                },
                "functions": [{"function": "locating"}],
            }


def mounted(root: Path, end: str = MOUNT) -> str:
    """The lamp arm with existing equipment joined to its base plate by a critical interface, v1 built and a
    producer's pass of the interface's fit sealed; returns the version manifest's sha256."""
    with_mount(root, (PRODUCT, end), occurrence=end != MOUNT)
    edit(root, "interfaces.yaml", critical)
    return build(root)


def sealed_fit(root: Path, version_sha: str, write_packet: WritePacket) -> None:
    write_packet(root, "interface", packet(root, {FIT: "pass"}), version_sha)


def change_range(root: Path) -> None:
    def widen(document: dict[str, Any]) -> None:
        document["existing"]["dimensions"]["value"]["upper"] = 45

    edit(root, f"parts/{MOUNT}/part.yaml", widen)


def change_source(root: Path) -> None:
    def recite(document: dict[str, Any]) -> None:
        document["existing"]["dimensions"]["sources"][0]["reference"] = "Re-measured desk thickness"

    edit(root, f"parts/{MOUNT}/part.yaml", recite)


def assessed(root: Path) -> dict[str, dict[str, Any]]:
    record = load_record(root)
    built = read_built_version(root, record, "v1", shipped_guidelines=None)
    result = assess(record, built, date(2026, 6, 1)).model_dump(mode="json", exclude_none=True)
    return {status["obligation"]["id"]: status for status in result["statuses"]}


def fingerprints(root: Path) -> dict[str, dict[str, str]]:
    record = load_record(root)
    built = read_built_version(root, record, "v1", shipped_guidelines=None)
    placed, _ = inventory(record.assembly, record.parts)
    return fp.subject_fingerprints(view(record), placed, built.current_geometry)


def test_an_existing_part_has_five_not_applicable_rows_each_naming_its_role(lamp_arm: Path) -> None:
    """Ported from #333's test_existing_equipment_carries_no_obligation_of_its_own (test_manufacturing_intent.py,
    2ef059f8), rewritten (R7): five not_applicable rows, not none. The reason names the role `context`, quotes
    no record value, and the part is owed no `intent.*` row, as in #333."""
    mounted(lamp_arm)
    found = assessed(lamp_arm)
    for row in ROWS:
        assert found[row]["result"] == "not_applicable"
        assert found[row]["sources"] == ["record"]
        assert "role `context`" in found[row]["reasons"][0]
        assert MOUNT not in found[row]["reasons"][0]
    assert [ident for ident in found if ident.endswith(f"@{MOUNT}")] == sorted(ROWS)


def test_an_existing_part_keeps_its_interface_and_assembly_obligations(lamp_arm: Path) -> None:
    """Ported from #333's test_existing_equipment_carries_no_obligation_of_its_own (2ef059f8), rewritten: the
    interface the part mounts through is still checked, open until a producer shows it, and the assembly steps
    still give order and access rows. The clearance and sweep producers are Phase 4's: no row names them yet."""
    mounted(lamp_arm)
    found = assessed(lamp_arm)
    assert found[FIT]["result"] == "unknown"
    assert any(ident.startswith("assembly.access@") for ident in found)


def test_a_record_without_existing_parts_decides_nothing(lamp_arm: Path) -> None:
    """No existing part, no decided row and no existing obligation (FR-005)."""
    record = view(load_record(lamp_arm))
    assert record_decided(record) == {}
    assert not [o for o in required_checks(record).obligations if o.family in EXISTING_FAMILIES]


def test_a_changed_range_stales_geometry_and_interface_evidence_but_not_the_rows(
    lamp_arm: Path, write_packet: WritePacket
) -> None:
    """Ported from #333's ExistingEquipmentStaleness.test_a_changed_range_stales_cad_and_interface_evidence_and_no_
    purchase_check (test_impact.py, 2ef059f8). US1 scenario 6: the range joins the part's geometry, so evidence of
    the interface it mounts through is stale, and the five rows, purchase among them, never are."""
    version_sha = mounted(lamp_arm)
    sealed_fit(lamp_arm, version_sha, write_packet)
    assert assessed(lamp_arm)[FIT]["result"] == "pass"
    before = fingerprints(lamp_arm)
    change_range(lamp_arm)
    changed = fp.changed_domains(before, fingerprints(lamp_arm))
    assert changed[MOUNT] == ("geometry",)
    assert "geometry" in changed[IF_ID]
    found = assessed(lamp_arm)
    assert found[FIT]["result"] == "stale"
    assert "geometry" in found[FIT]["reasons"][0]
    assert [found[row]["result"] for row in ROWS] == ["not_applicable"] * 5
    assert not [row for row in ROWS if "changed since" in " ".join(found[row]["reasons"])]


def test_a_changed_range_stales_an_interface_that_names_the_part_by_occurrence(lamp_arm: Path) -> None:
    """Ported from #333's ExistingEquipmentStaleness.test_a_changed_range_stales_an_interface_that_names_the_part_
    by_occurrence (test_impact.py, 2ef059f8): an `@mount` end is the part its occurrence places."""
    mounted(lamp_arm, "@mount")
    before = fingerprints(lamp_arm)
    change_range(lamp_arm)
    assert "geometry" in fp.changed_domains(before, fingerprints(lamp_arm))[IF_ID]


def test_a_changed_cited_source_changes_only_the_source_digest(
    lamp_arm: Path, write_packet: WritePacket
) -> None:
    """Ported from #333's ExistingEquipmentStaleness.test_a_changed_range_source_artifact_is_a_source_change
    (test_impact.py, 2ef059f8), narrowed by FR-006: the cited source joins `source` and not `geometry`, so the
    geometry digest and the rows hold, and a pass of the interface is stale for its source alone."""
    version_sha = mounted(lamp_arm)
    sealed_fit(lamp_arm, version_sha, write_packet)
    before = fingerprints(lamp_arm)
    change_source(lamp_arm)
    after = fingerprints(lamp_arm)
    assert fp.changed_domains(before, after)[MOUNT] == ("source",)
    assert before[MOUNT]["geometry"] == after[MOUNT]["geometry"]
    assert before[MOUNT]["source"] != after[MOUNT]["source"]
    found = assessed(lamp_arm)
    assert [found[row]["result"] for row in ROWS] == ["not_applicable"] * 5
    assert found[FIT]["result"] == "stale"


def test_a_part_without_existing_keeps_its_digest(lamp_arm: Path) -> None:
    """A part without `existing` carries no new key, so its digests are as they were (the lamp-arm goldens stay
    byte for byte)."""
    record = load_record(lamp_arm)
    values = fp._Values(view(record), None, {}).part_values(PRODUCT)
    assert "existing" not in values["geometry"]
    assert "existing.dimensions" not in values["source"]
