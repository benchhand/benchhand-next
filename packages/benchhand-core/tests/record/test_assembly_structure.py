# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The inventory's subassembly structure (spec 006 FR-010 to FR-013): nesting and its cycle check, each
member's composed placement, and the final-assembly marker that changes nothing else."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml
from benchhand_core.record.model import Assembly
from benchhand_core.record.rules import nesting
from benchhand_core.record.rules.assembly import AssemblyTooLargeError, Inventory, inventory
from benchhand_core.record.rules.nesting import CYCLE, FINAL_ASSEMBLY_REPEATED, PARENT_UNKNOWN, Nesting
from benchhand_core.record.validate import validate

PN = "LMP-0001"


def subassembly(ident: str, parent: str | None = None, **extra: Any) -> dict[str, Any]:
    entry: dict[str, Any] = {"id": ident, "title": ident, "parts": [PN], **extra}
    if parent is not None:
        entry["parent"] = parent
    return entry


def placed(record: dict[str, Any]) -> tuple[Assembly, Inventory]:
    assembly = Assembly.model_validate({"joints": [], **record})
    built, _ = inventory(assembly, {})
    return assembly, built


def codes(record: dict[str, Any]) -> list[tuple[str, str | None]]:
    return [(finding.code, finding.pointer) for finding in nesting.check(*placed(record))]


def test_a_parent_that_names_no_subassembly_is_refused() -> None:
    record = {"subassemblies": [subassembly("base"), subassembly("arm", parent="missing")]}
    assert codes(record) == [(PARENT_UNKNOWN, "/subassemblies/1/parent")]


def test_a_subassembly_that_is_its_own_parent_is_a_cycle() -> None:
    record = {"subassemblies": [subassembly("base"), subassembly("arm", parent="arm")]}
    assert codes(record) == [(CYCLE, "/subassemblies/1/parent")]


def test_a_two_node_cycle_is_one_finding_and_its_tail_none() -> None:
    """A subassembly nested under a cycle is below it, not on it, and gets no finding of its own."""
    record = {
        "subassemblies": [
            subassembly("arm", parent="head"),
            subassembly("head", parent="arm"),
            subassembly("shade", parent="head"),
        ]
    }
    assert codes(record) == [(CYCLE, "/subassemblies/0/parent")]


def test_two_separate_cycles_are_two_findings() -> None:
    record = {
        "subassemblies": [
            subassembly("a", parent="b"),
            subassembly("b", parent="a"),
            subassembly("c", parent="c"),
        ]
    }
    assert codes(record) == [(CYCLE, "/subassemblies/0/parent"), (CYCLE, "/subassemblies/2/parent")]


def test_a_well_nested_tree_with_one_final_marker_is_clean() -> None:
    record = {"subassemblies": [subassembly("base", final_assembly=True), subassembly("arm", parent="base")]}
    assert codes(record) == []


def test_a_second_final_assembly_marker_is_refused() -> None:
    record = {
        "subassemblies": [
            subassembly("base", final_assembly=True),
            subassembly("arm", final_assembly=True),
        ]
    }
    assert codes(record) == [(FINAL_ASSEMBLY_REPEATED, "/subassemblies/1/final_assembly")]
    assert nesting.nesting(*placed(record)).final_assembly == "base"


def turn(axis: list[float], angle: float) -> dict[str, Any]:
    return {"axis": axis, "angle_deg": angle}


THREE_DEEP: dict[str, Any] = {
    "occurrences": [
        {"id": "lamp", "PN": "LMP-0002", "placement": {"translation_mm": [0, 0, 5]}},
        {"id": "socket", "PN": "LMP-0003"},
    ],
    "subassemblies": [
        # Listed innermost first, so the composition can't follow record order by accident.
        {
            "id": "head",
            "title": "Head",
            "parent": "arm",
            "occurrences": ["@lamp", "@socket"],
            "placement": {"translation_mm": [0, 0, 100]},
        },
        subassembly("arm", parent="base", placement={"rotation": turn([0, 0, 1], 90)}),
        subassembly("base", placement={"translation_mm": [10, 0, 0]}),
    ],
}


def chain(found: Nesting, ident: str) -> list[dict[str, Any]]:
    return [step.model_dump(exclude_none=True) for step in found.placement[ident]]


def test_a_three_deep_member_composes_the_placements_outermost_first() -> None:
    found = nesting.nesting(*placed(THREE_DEEP))
    base = {"translation_mm": [10.0, 0.0, 0.0]}
    arm = {"rotation": {"axis": [0.0, 0.0, 1.0], "angle_deg": 90.0}}
    head = {"translation_mm": [0.0, 0.0, 100.0]}
    assert chain(found, "lamp") == [base, arm, head, {"translation_mm": [0.0, 0.0, 5.0]}]
    # An occurrence with no placement of its own takes its subassemblies' chain unchanged.
    assert chain(found, "socket") == [base, arm, head]
    # A PN in a parts list is its own occurrence, placed by its subassembly's chain alone.
    assert chain(found, PN) == [base, arm]
    assert found.parent == {"head": "arm", "arm": "base"}


def test_a_member_of_a_cycle_has_no_composed_placement() -> None:
    record = {"subassemblies": [subassembly("root"), subassembly("arm", parent="arm")]}
    record["subassemblies"][1]["parts"] = ["LMP-0002"]
    found = nesting.nesting(*placed(record))
    assert found.placement == {PN: ()}


def test_a_final_marker_on_a_nested_subassembly_with_a_child_changes_nothing_else() -> None:
    """The marked node keeps its parent and its child, its members and every composed placement (FR-013, C3)."""
    unmarked = placed(THREE_DEEP)
    marked_record = {**THREE_DEEP, "subassemblies": [dict(item) for item in THREE_DEEP["subassemblies"]]}
    marked_record["subassemblies"][1]["final_assembly"] = True  # arm: nested in base, with head below it
    marked = placed(marked_record)
    before, after = nesting.nesting(*unmarked), nesting.nesting(*marked)
    assert (before.final_assembly, after.final_assembly) == (None, "arm")
    assert after.parent == before.parent
    assert after.placement == before.placement
    assert marked[1].subassembly_of == unmarked[1].subassembly_of
    assert dict(after.placement) and dict(marked[1].subassembly_of)


def test_a_subassembly_holds_its_own_members_not_its_childrens() -> None:
    _, built = placed(THREE_DEEP)
    assert built.subassembly_of == {"lamp": "head", "socket": "head", PN: "arm"}


def test_context_tooling_and_kit_occurrences_are_in_the_inventory() -> None:
    record = {
        "occurrences": [
            {"id": "desk", "PN": "LMP-0002", "role": "context"},
            {"id": "jig", "PN": "LMP-0003", "role": "tooling"},
            {"id": "key", "PN": "LMP-0004", "role": "kit"},
        ],
        "subassemblies": [
            {"id": "base", "title": "Base", "parts": [PN], "occurrences": ["@desk", "@jig"]},
            {"id": "spares", "title": "Spares", "parent": "base", "occurrences": ["@key"], "role": "kit"},
        ],
    }
    assembly, built = placed(record)
    assert set(built.occurrences) == {PN, "desk", "jig", "key"}
    assert set(nesting.nesting(assembly, built).placement) == {PN, "desk", "jig", "key"}


def test_a_record_past_the_size_budget_gets_no_nesting_and_no_nesting_finding() -> None:
    deep = [subassembly(f"s{index}", parent=f"s{index - 1}" if index else None) for index in range(40)]
    deep[0]["parent"] = "s0"
    assembly, built = placed({"subassemblies": deep})
    assert built.too_large
    assert nesting.check(assembly, built) == []
    with pytest.raises(AssemblyTooLargeError):
        nesting.nesting(assembly, built)


def test_validate_reports_each_nesting_finding(lamp_arm: Path) -> None:
    path = lamp_arm / "hw" / "assembly.yaml"
    record = yaml.safe_load(path.read_text(encoding="utf-8"))
    record["subassemblies"][0]["parent"] = record["subassemblies"][0]["id"]
    record["subassemblies"][0]["final_assembly"] = True
    record["subassemblies"].append({**subassembly("extra", parent="nowhere"), "final_assembly": True})
    path.write_text(yaml.safe_dump(record, sort_keys=False), encoding="utf-8")
    found = {finding.code for finding in validate(lamp_arm)}
    assert {PARENT_UNKNOWN, CYCLE, FINAL_ASSEMBLY_REPEATED} <= found
