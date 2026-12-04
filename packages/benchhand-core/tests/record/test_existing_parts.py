# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""existing.interface_missing (spec 006 FR-009), ported from prototype #333 (merge 2ef059f8): existing equipment
is what the product mounts onto, so an interface joins each existing part to a product part. The half that
refuses an operation installing existing equipment (`existing.installed`, FR-008) is bead bhn-jv5p's."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml
from benchhand_contracts import Finding
from benchhand_core.record.finding import Severity
from benchhand_core.record.model import Interfaces, Part
from benchhand_core.record.rules import interfaces as rule
from benchhand_core.record.rules.assembly import Inventory, Occurrence
from benchhand_core.record.validate import validate

CODE = "existing.interface_missing"
MOUNT, TRIPOD = "LMP-0090", "LMP-0089"  # existing equipment; LMP-0001 is the lamp arm's made base plate
PRODUCT = "LMP-0001"
DIMENSIONS = {
    "status": "known",
    "value": {"lower": 18, "upper": 40, "units": "mm"},
    "basis": "user_declared",
    "sources": [{"kind": "user", "reference": "Desk thickness", "origin": "product owner"}],
}


def part_document(pn: str, make_buy: str) -> dict[str, Any]:
    document: dict[str, Any] = {
        "PN": pn,
        "rev": "A",
        "title": "Synthetic part",
        "material": "PETG",
        "process": "other",
        "finish": "As printed",
        "mass_target": None,
        "make_buy": make_buy,
    }
    if make_buy == "existing":
        document["existing"] = {"dimensions": DIMENSIONS}
    return document


def interface(ident: str, from_: str, to: str) -> dict[str, Any]:
    return {"id": ident, "from": from_, "to": to, "type": "mounting", "description": "Synthetic mount"}


def add_part(root: Path, pn: str) -> None:
    folder = root / "hw/parts" / pn
    folder.mkdir()
    (folder / "part.yaml").write_text(yaml.safe_dump(part_document(pn, "existing")), encoding="utf-8")


def edit(root: Path, name: str, change: Any) -> None:
    file = root / "hw" / name
    document = yaml.safe_load(file.read_text(encoding="utf-8"))
    change(document)
    file.write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")


def with_mount(root: Path, *ends: tuple[str, str], occurrence: bool = False) -> Path:
    """The lamp arm plus existing equipment MOUNT (placed in base_sub, or as the occurrence `mount`), with one
    interface per (from, to) in `ends`."""
    add_part(root, MOUNT)

    def place(document: dict[str, Any]) -> None:
        group = next(item for item in document["subassemblies"] if item["id"] == "base_sub")
        if occurrence:
            document["occurrences"].append({"id": "mount", "PN": MOUNT})
            group.setdefault("occurrences", []).append("@mount")
        else:
            group["parts"].append(MOUNT)

    def join(document: dict[str, Any]) -> None:
        document["interfaces"] += [interface(f"IF-9{n:02}", *pair) for n, pair in enumerate(ends)]

    edit(root, "assembly.yaml", place)
    edit(root, "interfaces.yaml", join)
    return root


def codes(root: Path) -> list[str]:
    return [finding.code for finding in validate(root) if finding.code.startswith("existing.")]


def test_interface_missing_existing_equipment_on_a_product_interface_passes(lamp_arm: Path) -> None:
    """Ported from #333's test_existing_equipment_on_a_product_interface_passes (2ef059f8)."""
    assert codes(with_mount(lamp_arm, (PRODUCT, MOUNT))) == []


def test_interface_missing_existing_equipment_with_no_interface_is_one_finding_naming_its_part(
    lamp_arm: Path,
) -> None:
    """Ported from #333's test_existing_equipment_needs_an_interface_with_a_product_part, "no interface"
    subtest (2ef059f8); the finding's path, subject and fixed message are this repo's (FR-009)."""
    findings = [item for item in validate(with_mount(lamp_arm)) if item.code == CODE]
    assert [(item.severity, item.path, item.subject) for item in findings] == [
        (Severity.error, f"hw/parts/{MOUNT}/part.yaml", MOUNT)
    ]
    assert findings[0].message == rule.EXISTING_MESSAGE
    assert MOUNT not in findings[0].message


def test_interface_missing_existing_equipment_joined_only_to_other_equipment_is_missing_on_both(
    lamp_arm: Path,
) -> None:
    """Ported from #333's test_existing_equipment_needs_an_interface_with_a_product_part, "only other
    equipment" subtest (2ef059f8): two existing parts joined to each other each lack a product interface."""
    add_part(lamp_arm, TRIPOD)
    edit(lamp_arm, "assembly.yaml", lambda document: document["subassemblies"][0]["parts"].append(TRIPOD))
    with_mount(lamp_arm, (TRIPOD, MOUNT))
    findings = [item for item in validate(lamp_arm) if item.code == CODE]
    assert sorted(item.subject or "" for item in findings) == [TRIPOD, MOUNT]


def test_interface_missing_existing_equipment_named_by_its_occurrence(lamp_arm: Path) -> None:
    """Ported from #333's test_existing_equipment_named_by_its_occurrence, its `placed` half (2ef059f8): an
    `@occurrence` end counts as its occurrence's part number. (Its `installed` half is bead bhn-jv5p's.)"""
    assert codes(with_mount(lamp_arm, (PRODUCT, "@mount"), occurrence=True)) == []


def test_interface_missing_an_occurrence_end_of_existing_equipment_alone_does_not_make_the_interface(
    lamp_arm: Path,
) -> None:
    """The `@` end resolves to existing equipment, so it joins no product part, as in #333."""
    add_part(lamp_arm, TRIPOD)
    edit(lamp_arm, "assembly.yaml", lambda document: document["subassemblies"][0]["parts"].append(TRIPOD))
    with_mount(lamp_arm, (TRIPOD, "@mount"), occurrence=True)
    assert codes(lamp_arm) == [CODE, CODE]


def test_interface_missing_an_end_naming_no_occurrence_leaves_the_part_unjudged(lamp_arm: Path) -> None:
    """No guess: `@ghost` resolves to nothing, so interface.reference reports it and existing.interface_missing
    does not."""
    findings = validate(with_mount(lamp_arm, ("@ghost", MOUNT)))
    assert {item.code for item in findings if item.code in {CODE, "interface.reference"}} == {
        "interface.reference"
    }


def test_interface_missing_the_product_part_is_any_part_that_is_not_existing(lamp_arm: Path) -> None:
    """#333's meaning kept: a made part ends the search, whatever role its occurrence resolves to."""
    edit(
        lamp_arm, "assembly.yaml", lambda document: document["occurrences"].append({"id": "p", "PN": PRODUCT})
    )
    assert codes(with_mount(lamp_arm, ("@p", MOUNT))) == []


# --- an inventory that resolves nothing, and a refused part record, are never read as "no interface" -----------

LAMP = Part.model_validate(part_document("LMP-0001", "make"))
EXISTING = Part.model_validate(part_document(MOUNT, "existing"))


def too_large() -> Inventory:
    refusal = Finding.model_validate(
        {"code": "assembly.too_large", "severity": "error", "path": "hw/assembly.yaml", "message": "too big"}
    )
    return Inventory(occurrences={}, part_numbers=frozenset(), refused=True, size_refusal=refusal)


def interfaces_of(*ends: tuple[str, str]) -> Interfaces:
    return Interfaces.model_validate(
        {"interfaces": [interface(f"IF-{n + 1:03}", *pair) for n, pair in enumerate(ends)]}
    )


def test_interface_missing_an_inventory_past_the_size_budget_resolves_no_at_end_and_reports_nothing() -> None:
    document = interfaces_of((PRODUCT, "@mount"))
    assert rule.existing_check(document, {PRODUCT: LAMP, MOUNT: EXISTING}, set(), too_large()) == []


def test_interface_missing_an_inventory_past_the_size_budget_still_reads_the_plain_part_number_ends() -> None:
    parts = {PRODUCT: LAMP, MOUNT: EXISTING}
    assert rule.existing_check(interfaces_of((PRODUCT, MOUNT)), parts, set(), too_large()) == []
    [missing] = rule.existing_check(interfaces_of((MOUNT, "desk")), parts, set(), too_large())
    assert missing.subject == MOUNT


def test_interface_missing_an_end_naming_a_refused_part_record_leaves_the_part_unjudged() -> None:
    document = interfaces_of((PRODUCT, MOUNT))
    assert rule.existing_check(document, {MOUNT: EXISTING}, {PRODUCT}, None) == []
    assert [item.subject for item in rule.existing_check(document, {MOUNT: EXISTING}, set(), None)] == [MOUNT]


def test_interface_missing_validate_gives_the_code_for_the_failing_case_and_nothing_for_the_passing_one(
    lamp_arm: Path,
) -> None:
    bare = with_mount(lamp_arm)
    assert [item.code for item in validate(bare) if item.code.startswith("existing.")] == [CODE]
    edit(
        bare,
        "interfaces.yaml",
        lambda document: document["interfaces"].append(interface("IF-950", PRODUCT, MOUNT)),
    )
    assert codes(bare) == []


def test_interface_missing_an_occurrence_is_an_occurrence_of_its_part() -> None:
    occurrence = Occurrence(id="mount", pn=MOUNT, explicit=True)
    placed = Inventory(occurrences={"mount": occurrence}, part_numbers=frozenset({MOUNT}))
    assert (
        rule.existing_check(
            interfaces_of((PRODUCT, "@mount")), {PRODUCT: LAMP, MOUNT: EXISTING}, set(), placed
        )
        == []
    )
    assert [
        i.subject
        for i in rule.existing_check(interfaces_of(("@mount", "desk")), {MOUNT: EXISTING}, set(), placed)
    ] == [MOUNT]


@pytest.mark.parametrize("make_buy", ["make", "buy"])
def test_interface_missing_a_made_or_bought_part_needs_no_interface(make_buy: str) -> None:
    part = Part.model_validate(part_document("LMP-0005", make_buy))
    assert rule.existing_check(interfaces_of(("a", "b")), {"LMP-0005": part}, set(), None) == []
