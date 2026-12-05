# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The assembly size budget (spec 006 FR-055; research R20, R21): `assembly.too_large` comes from the parsed
record before the inventory, the tree paths or the build state are built, and after it no reader gives a
partial result."""

from __future__ import annotations

import sys
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

import pytest
import yaml
from benchhand_core.config.limits import DEFAULT_CEILING_FACTOR, DEPTH_CEILING
from benchhand_core.record.evidence import assess as assess_module
from benchhand_core.record.evidence import fingerprints as fp
from benchhand_core.record.evidence.assess import assess
from benchhand_core.record.evidence.built import NotComputed
from benchhand_core.record.evidence.digest import acceptance_inventory
from benchhand_core.record.evidence.joints import joint_results
from benchhand_core.record.evidence.obligations import required_checks
from benchhand_core.record.evidence.reader import read_built_version
from benchhand_core.record.evidence.view import view
from benchhand_core.record.finding import Finding
from benchhand_core.record.model import as_json
from benchhand_core.record.rules import assembly as assembly_rules
from benchhand_core.record.rules import assembly_steps
from benchhand_core.record.rules.assembly import (
    TOO_LARGE,
    AssemblyTooLargeError,
    Inventory,
    Occurrence,
    SizeLimits,
    inventory,
    too_large,
)
from benchhand_core.record.rules.completeness import BOM_ROW_CHECK, UNUSED_CHECK
from benchhand_core.record.store import load_record
from benchhand_core.record.validate import validate

from .evidence.conftest import build

ASSEMBLY = "design/assembly.yaml"
PN = "LMP-0001"
TODAY = date(2026, 6, 1)


def subassembly(ident: str, parts: int = 1, parent: str | None = None) -> dict[str, Any]:
    entry: dict[str, Any] = {"id": ident, "title": ident, "parts": [PN] * parts}
    if parent is not None:
        entry["parent"] = parent
    return entry


def with_occurrences(count: int) -> dict[str, Any]:
    """`count` occurrences: one implicit, in the one subassembly's parts list, and the rest explicit."""
    explicit = [{"id": f"o{index}", "PN": PN} for index in range(count - 1)]
    return {"occurrences": explicit, "subassemblies": [subassembly("main")], "joints": []}


def with_subassemblies(count: int) -> dict[str, Any]:
    return {"subassemblies": [subassembly(f"s{index}", parts=0) for index in range(count)], "joints": []}


def with_steps(count: int) -> dict[str, Any]:
    steps = [{"id": f"step{index}", "kind": "inspect"} for index in range(count)]
    return {"subassemblies": [subassembly("main")], "joints": [], "operations": steps}


def with_retained_by_ids(count: int) -> dict[str, Any]:
    """`count` retained_by ids over two steps, so the count is a total and not one step's list."""
    first = count // 2
    steps = [
        {"id": "place_a", "kind": "place", "retained_by": [f"fasten{index}" for index in range(first)]},
        {
            "id": "place_b",
            "kind": "place",
            "retained_by": [f"fasten{index}" for index in range(count - first)],
        },
    ]
    return {"subassemblies": [subassembly("main")], "joints": [], "operations": steps}


def chain(depth: int) -> list[dict[str, Any]]:
    """`depth` subassemblies, each nested in the one before: the last is `depth` levels deep."""
    return [subassembly(f"s{index}", parent=f"s{index - 1}" if index else None) for index in range(depth)]


def with_depth(depth: int) -> dict[str, Any]:
    return {"subassemblies": chain(depth), "joints": []}


LIMITS: dict[str, tuple[str, int, Callable[[int], dict[str, Any]]]] = {
    "occurrences": ("max_occurrences", 5_000, with_occurrences),
    "subassemblies": ("max_subassemblies", 1_000, with_subassemblies),
    "steps": ("max_steps", 2_000, with_steps),
    "retained_by ids": ("max_retained_by_ids", 10_000, with_retained_by_ids),
    "depth": ("max_depth", 32, with_depth),
}


@pytest.mark.parametrize(("name", "bound", "record"), LIMITS.values(), ids=LIMITS.keys())
def test_each_limit_holds_at_its_bound_and_refuses_one_past_it(
    name: str, bound: int, record: Callable[[int], dict[str, Any]]
) -> None:
    assert getattr(SizeLimits(), name) == bound
    assert too_large(record(bound)) is None
    refusal = too_large(record(bound + 1))
    assert refusal is not None
    assert (refusal.code, refusal.path, refusal.severity.value) == (TOO_LARGE, ASSEMBLY, "error")
    assert f"assembly.{name}" in refusal.message
    assert f"{bound + 1:,}" in refusal.message
    assert f"{bound:,}" in refusal.message


def test_a_refusal_names_counts_and_limits_and_no_record_value() -> None:
    record = with_steps(2_001)
    record["operations"][0]["id"] = "secret_step_name"
    refusal = too_large(record)
    assert refusal is not None
    assert "secret_step_name" not in refusal.message
    assert PN not in refusal.message
    assert (
        refusal.message
        == "design/assembly.yaml has 2,001 steps, past the limit of 2,000 (assembly.max_steps)"
    )


def test_a_lower_limit_moves_the_bound() -> None:
    assert too_large(with_steps(10), SizeLimits(max_steps=10)) is None
    refusal = too_large(with_steps(11), SizeLimits(max_steps=10))
    assert refusal is not None and "11 steps, past the limit of 10" in refusal.message


@pytest.mark.parametrize("name", [name for name, _bound, _record in LIMITS.values()])
def test_each_limit_is_bounded_by_its_ceiling(name: str) -> None:
    default = getattr(SizeLimits(), name)
    ceiling = DEPTH_CEILING if name == "max_depth" else DEFAULT_CEILING_FACTOR * default
    assert SizeLimits.ceiling(name) == ceiling
    assert getattr(SizeLimits(**{name: ceiling}), name) == ceiling
    for value in (ceiling + 1, 0):
        with pytest.raises(ValueError, match=f"assembly.{name} must be from 1 to {ceiling}"):
            SizeLimits(**{name: value})


def test_a_deep_chain_refuses_for_depth_without_exhausting_the_stack() -> None:
    """1,000 subassemblies is the subassembly bound, so only the depth is past its limit."""
    record = with_depth(1_000)
    before = sys.getrecursionlimit()
    sys.setrecursionlimit(200)
    try:
        refusal = too_large(record)
    finally:
        sys.setrecursionlimit(before)
    assert refusal is not None
    assert refusal.message.endswith("1,000 levels deep, past the limit of 32 (assembly.max_depth)")


def test_the_depth_refusal_names_the_longest_chain_not_a_bound() -> None:
    refusal = too_large(with_depth(40))
    assert refusal is not None
    assert refusal.message == (
        "design/assembly.yaml nests subassemblies 40 levels deep, past the limit of 32 (assembly.max_depth)"
    )
    # s0 <- s1 <- s2 <- deep0 .. deep5 is 9 levels; three roots and a 2-level branch beside it are shallower.
    shallow_and_deep = [*chain(3), *(subassembly(f"root{index}") for index in range(3))]
    shallow_and_deep.append(subassembly("branch", parent="s0"))
    shallow_and_deep += [
        subassembly(f"deep{index}", parent=f"deep{index - 1}" if index else "s2") for index in range(6)
    ]
    refusal = too_large({"subassemblies": shallow_and_deep, "joints": []}, SizeLimits(max_depth=8))
    assert refusal is not None and "9 levels deep, past the limit of 8" in refusal.message
    assert too_large({"subassemblies": shallow_and_deep, "joints": []}, SizeLimits(max_depth=9)) is None


def test_a_cycle_ends_the_depth_walk_and_counts_each_member_once() -> None:
    """A cycle's members are as deep as the cycle is long; a chain into it adds its own length."""
    cycle = chain(5)
    cycle[0]["parent"] = "s4"
    assert too_large({"subassemblies": cycle, "joints": []}) is None
    tail = [subassembly(f"t{index}", parent=f"t{index - 1}" if index else "s4") for index in range(3)]
    record = {"subassemblies": [*cycle, *tail], "joints": []}
    assert too_large(record, SizeLimits(max_depth=8)) is None
    refusal = too_large(record, SizeLimits(max_depth=7))
    assert refusal is not None and "8 levels deep, past the limit of 7" in refusal.message
    long_cycle = chain(40)
    long_cycle[0]["parent"] = "s39"
    refusal = too_large({"subassemblies": long_cycle, "joints": []})
    assert refusal is not None and "40 levels deep, past the limit of 32" in refusal.message


MALFORMED = {
    "parent a list": {"id": "a", "title": "a", "parent": []},
    "parent a mapping": {"id": "a", "title": "a", "parent": {"id": "b"}},
    "id a list": {"id": ["a"], "title": "a", "parent": "b"},
}


@pytest.mark.parametrize("entry", MALFORMED.values(), ids=MALFORMED.keys())
def test_a_malformed_link_in_a_raw_record_is_left_to_the_schema(entry: dict[str, Any]) -> None:
    """The raw step reader counts the budget before anything checks the subassemblies' shape; a link that isn't
    a string is no nesting, and no TypeError escapes."""
    raw = {"subassemblies": [entry, subassembly("b")], "joints": [], "operations": []}
    assert too_large(raw) is None
    assert assembly_steps.normalize(raw).items == ()


def test_a_malformed_parent_in_the_file_is_a_schema_error(lamp_arm: Path) -> None:
    edit_assembly(lamp_arm, lambda record: record["subassemblies"][1].update(parent=[]))
    findings = [item for item in validate(lamp_arm) if item.path == ASSEMBLY]
    assert "record.schema" in {item.code for item in findings}
    assert TOO_LARGE not in {item.code for item in findings}


def test_a_repeated_id_never_shortens_a_chain() -> None:
    """A parentless second definition of the middle of a 33-level chain keeps the first one's link."""
    middle = chain(33)[16]
    record = {"subassemblies": [*chain(33), subassembly(middle["id"])], "joints": []}
    refusal = too_large(record)
    assert refusal is not None
    assert "33 levels deep, past the limit of 32" in refusal.message


def deep_chain_with_a_repeated_id(record: dict[str, Any]) -> None:
    """32 subassemblies nested under the root arm_sub, 33 levels, then a parentless second nested15."""
    above = record["subassemblies"][1]["id"]
    for index in range(32):
        record["subassemblies"].append(subassembly(f"nested{index}", parent=above))
        above = f"nested{index}"
    record["subassemblies"].append(subassembly("nested15"))


def test_a_repeated_id_in_the_file_still_gives_too_large(lamp_arm: Path, spy: InventorySpy) -> None:
    edit_assembly(lamp_arm, deep_chain_with_a_repeated_id)
    findings = validate(lamp_arm)
    assert spy.calls == 0
    [refusal] = gated(findings)
    assert refusal.message.endswith("33 levels deep, past the limit of 32 (assembly.max_depth)")


# --------------------------------------------------------------------------- validate and the readers


def edit_yaml(file: Path, change: Callable[[dict[str, Any]], None]) -> None:
    record = yaml.safe_load(file.read_text(encoding="utf-8"))
    change(record)
    file.write_text(yaml.safe_dump(record, sort_keys=False, allow_unicode=True), encoding="utf-8")


def edit_assembly(root: Path, change: Callable[[dict[str, Any]], None]) -> None:
    edit_yaml(root / "design" / "assembly.yaml", change)


def occurrences_total(record: dict[str, Any]) -> int:
    implicit = sum(len(entry.get("parts") or []) for entry in record["subassemblies"])
    return len(record.get("occurrences") or []) + implicit


def occurrences_up_to(total: int) -> Callable[[dict[str, Any]], None]:
    """Explicit occurrences added to the second subassembly until the record holds `total`."""

    def change(record: dict[str, Any]) -> None:
        extra = [f"extra{index}" for index in range(total - occurrences_total(record))]
        record["occurrences"] += [{"id": ident, "PN": PN} for ident in extra]
        record["subassemblies"][1]["occurrences"] += [f"@{ident}" for ident in extra]

    return change


def nest_a_deep_chain(record: dict[str, Any]) -> None:
    """Subassemblies nested under the second one, up to the 1,000-subassembly bound: only the depth is past."""
    count = 1_000 - len(record["subassemblies"])
    above = record["subassemblies"][1]["id"]
    for index in range(count):
        record["subassemblies"].append(subassembly(f"nested{index}", parent=above))
        above = f"nested{index}"


class InventorySpy:
    def __init__(self) -> None:
        self.calls = 0
        self.real = assembly_rules._build_inventory

    def __call__(self, *args: Any) -> Any:
        self.calls += 1
        return self.real(*args)


@pytest.fixture
def spy(monkeypatch: pytest.MonkeyPatch) -> InventorySpy:
    built = InventorySpy()
    monkeypatch.setattr(assembly_rules, "_build_inventory", built)
    return built


def gated(findings: list[Finding]) -> list[Finding]:
    return [item for item in findings if item.code.startswith(("assembly.", "existing."))]


def test_an_occurrence_count_at_the_bound_builds_the_inventory(lamp_arm: Path, spy: InventorySpy) -> None:
    edit_assembly(lamp_arm, occurrences_up_to(5_000))
    findings = validate(lamp_arm)
    assert spy.calls == 1
    assert TOO_LARGE not in {item.code for item in findings}


REFUSALS = {
    "occurrences": (occurrences_up_to(5_001), "(assembly.max_occurrences)"),
    "depth": (nest_a_deep_chain, "(assembly.max_depth)"),
}


@pytest.mark.parametrize(("change", "limit"), REFUSALS.values(), ids=REFUSALS.keys())
def test_validate_past_a_limit_gives_one_too_large_and_builds_no_inventory(
    lamp_arm: Path, spy: InventorySpy, change: Callable[[dict[str, Any]], None], limit: str
) -> None:
    edit_assembly(lamp_arm, change)
    findings = validate(lamp_arm)
    assert spy.calls == 0
    [refusal] = gated(findings)
    assert refusal.code == TOO_LARGE and limit in refusal.message


def retained_by_up_to(total: int) -> Callable[[dict[str, Any]], None]:
    """`place` steps appended to the record's operations until its retained_by lists hold `total` ids. Each list
    holds at most 2,000 unique ids, so the count is a total over several steps, within the step limit."""

    def change(record: dict[str, Any]) -> None:
        held = sum(len(step.get("retained_by") or []) for step in record["operations"])
        remaining, index = total - held, 0
        while remaining > 0:
            ids = [f"retainer{number}" for number in range(min(remaining, 2_000))]
            record["operations"].append(
                {
                    "id": f"place_budget{index}",
                    "kind": "place",
                    "part": "LMP-0005",
                    "into": "LMP-0002",
                    "direction": [0, 0, -1],
                    "acceptance": {"kind": "seated", "features": ["pin_shoulder"]},
                    "retained_by": ids,
                }
            )
            remaining, index = remaining - len(ids), index + 1

    return change


def test_retained_by_ids_in_the_file_at_the_bound_read_and_build_the_inventory(
    lamp_arm: Path, spy: InventorySpy
) -> None:
    """The record reads, so the retained_by count comes from a contract-valid file."""
    edit_assembly(lamp_arm, retained_by_up_to(10_000))
    findings = validate(lamp_arm)
    assert not [item for item in findings if item.path == ASSEMBLY and item.code.startswith("record.")]
    assert spy.calls == 1
    assert TOO_LARGE not in {item.code for item in findings}


def test_retained_by_ids_in_the_file_one_past_the_bound_give_one_too_large(
    lamp_arm: Path, spy: InventorySpy
) -> None:
    edit_assembly(lamp_arm, retained_by_up_to(10_001))
    findings = validate(lamp_arm)
    assert spy.calls == 0
    [refusal] = gated(findings)
    assert refusal.message == (
        "design/assembly.yaml has 10,001 retained_by ids in total, past the limit of 10,000 "
        "(assembly.max_retained_by_ids)"
    )


SIZE_SKIPS = [
    "interface reference check skipped: design/assembly.yaml is past its size budget, so no part resolves",
    f"{UNUSED_CHECK} skipped: design/assembly.yaml is past its size budget",
    f"{BOM_ROW_CHECK} skipped: design/assembly.yaml is past its size budget",
    "BOM quantity check skipped: design/assembly.yaml is past its size budget, so no occurrence is counted",
]


def skips(root: Path) -> list[tuple[str, str]]:
    return [(item.path or "", item.message) for item in validate(root) if item.code == "record.check_skipped"]


def test_the_checks_that_need_the_inventory_are_named_as_skipped(lamp_arm: Path) -> None:
    """lamp-arm has interface references, BOM rows and part records, so each check that needs the inventory
    names its skip once, with the budget as the reason; no other check is named."""
    edit_assembly(lamp_arm, occurrences_up_to(5_001))
    assert skips(lamp_arm) == [(ASSEMBLY, message) for message in SIZE_SKIPS]


def edit_requirement_criteria(record: dict[str, Any]) -> None:
    record["requirements"][0]["verification"]["criteria"] = (
        "Measure head travel; each way is at least 50 degrees."
    )


def test_criteria_drift_still_runs_past_the_size_budget(lamp_arm: Path) -> None:
    """Criteria drift reads verification.csv and requirements.yaml, never the assembly, so the size refusal
    neither skips it nor names it as skipped."""
    edit_assembly(lamp_arm, occurrences_up_to(5_001))
    edit_yaml(lamp_arm / "design" / "requirements.yaml", edit_requirement_criteria)
    findings = validate(lamp_arm)
    assert TOO_LARGE in {item.code for item in findings}
    drift = [
        (item.code, item.pointer, item.subject) for item in findings if item.code.startswith("verification.")
    ]
    assert drift == [("verification.criteria_drift", "/0/criteria", "REQ-001")]
    assert [(item.path or "", item.message) for item in findings if item.code == "record.check_skipped"] == [
        (ASSEMBLY, message) for message in SIZE_SKIPS
    ]


def describe_only(record: dict[str, Any]) -> None:
    """Each interface keeps descriptive `from` and `to` only: nothing in it resolves against the inventory."""
    for interface in record["interfaces"]:
        for key in ("pair", "limits"):
            interface.pop(key, None)
        for end in ("from", "to"):
            interface[end] = interface[end].lstrip("@")


def test_descriptive_interfaces_give_no_interface_skip(lamp_arm: Path) -> None:
    edit_assembly(lamp_arm, occurrences_up_to(5_001))
    edit_yaml(lamp_arm / "design" / "interfaces.yaml", describe_only)
    assert not [item for item in validate(lamp_arm) if item.path == "design/interfaces.yaml"]
    assert skips(lamp_arm) == [(ASSEMBLY, message) for message in SIZE_SKIPS[1:]]


def refused(root: Path) -> Inventory:
    record = load_record(root)
    placed, findings = inventory(record.assembly, record.parts)
    assert [item.code for item in findings] == [TOO_LARGE]
    return placed


def test_after_a_refusal_the_resolver_resolves_nothing(lamp_arm: Path) -> None:
    edit_assembly(lamp_arm, occurrences_up_to(5_001))
    placed = refused(lamp_arm)
    assert placed.too_large and placed.refused and not placed.occurrences
    for ref in (PN, "@pivot", "LMP-0004"):
        assert not isinstance(placed.resolve(ref), Occurrence)
        assert "past its size budget" in str(assembly_steps.resolve_reference(placed, ref))


STEP_READERS: dict[str, Callable[[assembly_steps.Operations, Inventory], object]] = {
    "sequence": assembly_steps.sequence,
    "check_order": assembly_steps.check_order,
    "access_plan": assembly_steps.access_plan,
}


@pytest.mark.parametrize("reader", STEP_READERS.values(), ids=STEP_READERS.keys())
def test_each_step_entry_point_gives_the_one_typed_refusal(
    lamp_arm: Path, reader: Callable[[assembly_steps.Operations, Inventory], object]
) -> None:
    """A refused record raises OperationsError `assembly.too_large`, so a caller tells it from a record with no
    steps, whose report is empty."""
    operations = assembly_steps.from_record(load_record(lamp_arm))
    assert operations.items
    edit_assembly(lamp_arm, occurrences_up_to(5_001))
    placed = refused(lamp_arm)
    with pytest.raises(assembly_steps.OperationsError) as raised:
        reader(operations, placed)
    assert raised.value.code == TOO_LARGE
    assert "(assembly.max_occurrences)" in str(raised.value)
    no_steps = assembly_steps.Operations("operations", ())
    reader(no_steps, Inventory({}, frozenset()))


def test_the_step_reader_and_the_obligation_writer_give_no_result(lamp_arm: Path) -> None:
    edit_assembly(lamp_arm, occurrences_up_to(5_001))
    record = load_record(lamp_arm)
    for read in (
        lambda: assembly_steps.from_record(record),
        lambda: assembly_steps.normalize(as_json(record.assembly)),
    ):
        with pytest.raises(assembly_steps.OperationsError) as raised:
            read()
        assert raised.value.code == TOO_LARGE
    obligations = {item.id.partition("@")[0] for item in required_checks(view(record)).obligations}
    assert not {name for name in obligations if name.startswith(("assembly.", "intent.assembly_operations"))}


def test_the_obligation_writer_gives_the_assembly_rows_within_the_budget(lamp_arm: Path) -> None:
    checks = required_checks(view(load_record(lamp_arm)))
    obligations = {item.id.partition("@")[0] for item in checks.obligations}
    assert {"assembly.order", "assembly.access"} <= obligations


# --------------------------------------------------------------------------- the evidence path


def never(name: str) -> Callable[..., Any]:
    def called(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError(f"{name} ran over a refused assembly")

    return called


def test_the_assessment_refuses_before_it_reads_the_assembly(
    lamp_arm: Path, spy: InventorySpy, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A version built within the budget, assessed against a current record past it: the refusal is raised with
    its finding, and no view, status, fingerprint or digest is formed."""
    build(lamp_arm)
    built = read_built_version(lamp_arm, load_record(lamp_arm), "v1", shipped_guidelines=None)
    edit_assembly(lamp_arm, occurrences_up_to(5_001))
    record = load_record(lamp_arm)
    spy.calls = 0
    for name in ("view", "required_checks", "expected_digest", "acceptance_digest"):
        monkeypatch.setattr(assess_module, name, never(name))
    with pytest.raises(AssemblyTooLargeError) as raised:
        assess(record, built, TODAY)
    [finding] = raised.value.findings()
    assert (finding.code, finding.path) == (TOO_LARGE, ASSEMBLY)
    assert "(assembly.max_occurrences)" in finding.message
    assert spy.calls == 0


def test_the_built_version_reader_refuses_a_current_record_past_the_budget(
    lamp_arm: Path, spy: InventorySpy, monkeypatch: pytest.MonkeyPatch
) -> None:
    build(lamp_arm)
    edit_assembly(lamp_arm, occurrences_up_to(5_001))
    record = load_record(lamp_arm)
    spy.calls = 0
    monkeypatch.setattr(fp, "subject_fingerprints", never("subject_fingerprints"))
    with pytest.raises(AssemblyTooLargeError) as raised:
        read_built_version(lamp_arm, record, "v1", shipped_guidelines=None)
    assert [item.code for item in raised.value.findings()] == [TOO_LARGE]
    assert spy.calls == 0


def test_a_snapshot_past_the_budget_leaves_the_staleness_not_computed_with_the_refusal(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A version built past the budget, read with a current record within it: no fingerprint is formed over the
    snapshot, and the staleness names the refusal."""
    file = lamp_arm / "design" / "assembly.yaml"
    within = file.read_text(encoding="utf-8")
    edit_assembly(lamp_arm, occurrences_up_to(5_001))
    build(lamp_arm)
    file.write_text(within, encoding="utf-8")
    monkeypatch.setattr(fp, "subject_fingerprints", never("subject_fingerprints"))
    built = read_built_version(lamp_arm, load_record(lamp_arm), "v1", shipped_guidelines=None)
    assert isinstance(built.staleness, NotComputed)
    assert "assembly.too_large" in built.staleness.reason
    assert "(assembly.max_occurrences)" in built.staleness.reason


def test_a_fingerprint_is_never_formed_over_a_refused_assembly(lamp_arm: Path) -> None:
    edit_assembly(lamp_arm, occurrences_up_to(5_001))
    record = load_record(lamp_arm)
    placed = refused(lamp_arm)
    for inventory_given in (placed, None):
        with pytest.raises(AssemblyTooLargeError):
            fp.fingerprints(view(record), inventory_given, {"product": True}, {})
        with pytest.raises(AssemblyTooLargeError):
            fp.subject_fingerprints(view(record), inventory_given, {})


def test_an_inventory_kept_from_before_an_edit_does_not_let_a_fingerprint_through(lamp_arm: Path) -> None:
    record = load_record(lamp_arm)
    within, _ = inventory(record.assembly, record.parts)
    assert not within.too_large
    edit_assembly(lamp_arm, occurrences_up_to(5_001))
    with pytest.raises(AssemblyTooLargeError):
        fp.fingerprints(view(load_record(lamp_arm)), within, {"product": True}, {})


def test_the_joint_results_refuse_a_record_past_the_budget(lamp_arm: Path) -> None:
    assert joint_results(view(load_record(lamp_arm)), lambda _ref: None)
    edit_assembly(lamp_arm, occurrences_up_to(5_001))
    with pytest.raises(AssemblyTooLargeError):
        joint_results(view(load_record(lamp_arm)), never("part_of"))


def test_the_acceptance_inventory_refuses_a_record_past_the_budget(lamp_arm: Path) -> None:
    assert acceptance_inventory(view(load_record(lamp_arm)), (), {})[1] is not None
    edit_assembly(lamp_arm, occurrences_up_to(5_001))
    with pytest.raises(AssemblyTooLargeError):
        acceptance_inventory(view(load_record(lamp_arm)), (), {})
