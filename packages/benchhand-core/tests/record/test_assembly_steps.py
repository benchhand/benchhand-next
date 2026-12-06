# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""record/rules/assembly_steps.py's spec 006 checks: `direction_frame_findings` warns when a step's direction,
which is in the receiving part's model frame, looks written in the assembly frame (FR-028, research R14); and the
per-build order state with the bench and sub-build-key rules (FR-021 to FR-023, the key half).

The build cases port prototype #334's SubBuildTests (skills/cad-record/tests/test_assembly_operations.py at merge
95999a32), rewritten to the plan (research R13): a `bench` step opens each sub-build, and #334's `install` is
`place`. Only case data is copied: TST part numbers and synthetic step names, under the prototype's MPL-2.0, the
licence of this repository, with no personal data. No test fetches or runs prototype code. The finding text names
no record value, so #334's assertions on its text become assertions on the finding's step."""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator, Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
import yaml
from benchhand_contracts import violations
from benchhand_core.record import documents
from benchhand_core.record.contracts import schema
from benchhand_core.record.finding import Finding, Severity
from benchhand_core.record.model import Assembly, as_json
from benchhand_core.record.rules import assembly_steps as ops
from benchhand_core.record.rules import nesting, step_fields
from benchhand_core.record.rules.assembly import TOO_LARGE, Inventory, inventory
from benchhand_core.record.rules.assembly_steps import DIRECTION_FRAME, direction_frame_findings
from benchhand_core.record.rules.pose import net_pose
from benchhand_core.record.store import read_record
from benchhand_core.record.validate import validate

STEP = "seat_bushing"
DIAGONAL = [1.0, 1.0, 0.0]  # no principal axis, so a 90 degree turn about it maps no axis onto an axis


def turn(axis: list[float], angle: float) -> dict[str, Any]:
    return {"rotation": {"axis": axis, "angle_deg": angle}}


def findings(
    direction: list[float],
    own: dict[str, Any] | None = None,
    subassembly: dict[str, Any] | None = None,
    into: str = "@boss",
) -> list[Finding]:
    """The direction-frame findings of one heat-set step into the occurrence `boss`, placed by `own` inside a
    subassembly placed by `subassembly`."""
    boss: dict[str, Any] = {"id": "boss", "PN": "LMP-0001"}
    base: dict[str, Any] = {"id": "base", "title": "Base", "parts": ["LMP-0008"], "occurrences": ["@boss"]}
    if own is not None:
        boss["placement"] = own
    if subassembly is not None:
        base["placement"] = subassembly
    step = {
        "id": STEP,
        "kind": "heat_set",
        "part": "LMP-0008",
        "into": into,
        "interface": "IF-001",
        "direction": direction,
        "acceptance": {"kind": "flush", "features": ["top_end", "boss_top_face"]},
    }
    assembly = Assembly.model_validate(
        {"occurrences": [boss], "subassemblies": [base], "joints": [], "operations": [step]}
    )
    return of_record(as_json(assembly))


def of_record(record: dict[str, Any]) -> list[Finding]:
    """The direction-frame findings of `record`, given its inventory and its nesting findings as validate does."""
    assembly = Assembly.model_validate(record)
    placed, _ = inventory(assembly, {})
    return direction_frame_findings(as_json(assembly), placed, nesting.check(assembly, placed))


def test_direction_frame_warns_on_an_assembly_axis_the_rotated_receiver_lacks() -> None:
    """US8 scenario 3: the receiver is turned 90 degrees, and the step's direction is an assembly axis but
    none of the receiver's."""
    [found] = findings([0, 0, -1], subassembly=turn(DIAGONAL, 90))
    assert (found.code, found.severity, found.path) == (
        DIRECTION_FRAME,
        Severity.warning,
        "design/assembly.yaml",
    )
    assert (found.pointer, found.subject) == ("/operations/0/direction", STEP)
    assert STEP not in found.message
    assert "@boss" not in found.message
    assert "boss" not in (found.action or "")
    assert "assembly frame" in found.message
    assert "model frame" in found.message
    # It quotes no raw value: neither the direction nor the rotation.
    assert not any(character.isdigit() for character in found.message)


@pytest.mark.parametrize(
    ("own", "subassembly", "warned"),
    [
        (turn(DIAGONAL, 90), None, True),
        (None, turn(DIAGONAL, 90), True),
        # Each turn alone would warn; composed, they cancel, so the receiver isn't rotated.
        (turn(DIAGONAL, -90), turn(DIAGONAL, 90), False),
        # Two 45 degree turns about Z compose to 90 degrees, which maps the axes onto themselves.
        (turn([0, 0, 1], 45), turn([0, 0, 1], 45), False),
        ({"translation_mm": [10, 0, 0], **turn([0, 0, 1], 45)}, {"translation_mm": [0, 5, 0]}, True),
    ],
)
def test_direction_frame_reads_the_receivers_composed_placement(
    own: dict[str, Any] | None, subassembly: dict[str, Any] | None, warned: bool
) -> None:
    assert bool(findings([1, 0, 0], own, subassembly)) is warned


def test_direction_frame_gives_none_for_a_direction_along_a_rotated_receiver_axis() -> None:
    """A 30 degree turn about X keeps X a receiver axis, so a direction along X is along both frames."""
    assert findings([1, 0, 0], subassembly=turn([1, 0, 0], 30)) == []
    assert findings([-1, 0, 0], subassembly=turn([1, 0, 0], 30)) == []
    assert [found.code for found in findings([0, 0, 1], subassembly=turn([1, 0, 0], 30))] == [DIRECTION_FRAME]


@pytest.mark.parametrize(
    ("own", "subassembly"),
    [
        (None, None),
        ({"translation_mm": [10, 20, 30]}, None),
        (turn(DIAGONAL, 360), turn([0, 0, 1], 0)),
    ],
)
@pytest.mark.parametrize("direction", [[0, 0, -1], [1, 0, 0], [1, 2, 3]])
def test_direction_frame_gives_none_on_an_unrotated_receiver(
    own: dict[str, Any] | None, subassembly: dict[str, Any] | None, direction: list[float]
) -> None:
    assert findings(direction, own, subassembly) == []


@pytest.mark.parametrize(
    ("direction", "warned"),
    [
        ([1e-7, 0, -1], True),  # within 1e-6 of -Z
        ([1e-4, 0, -1], False),  # off every axis, so it can't be told from a receiver-frame direction
        ([1, 1, 0], False),
    ],
)
def test_direction_frame_takes_an_assembly_axis_within_its_tolerance(
    direction: list[float], warned: bool
) -> None:
    assert bool(findings(direction, subassembly=turn(DIAGONAL, 90))) is warned


@pytest.mark.parametrize("direction", [[1, 0, 0], [0, -1, 0], [0, 0, 1]])
def test_direction_frame_cant_tell_the_frames_apart_under_a_quarter_turn_about_a_principal_axis(
    direction: list[float],
) -> None:
    """The stated limit: 90 degrees about Z maps the axis set onto itself, so every assembly axis is also a
    receiver axis and no direction warns, though one written in the assembly frame is wrong here."""
    assert findings(direction, subassembly=turn([0, 0, 1], 90)) == []


def test_direction_frame_gives_none_when_the_receiver_doesnt_resolve() -> None:
    assert findings([0, 0, -1], subassembly=turn(DIAGONAL, 90), into="@nowhere") == []


def step_into_boss() -> dict[str, Any]:
    return {
        "id": STEP,
        "kind": "heat_set",
        "part": "LMP-0008",
        "into": "@boss",
        "interface": "IF-001",
        "direction": [0, 0, -1],
        "acceptance": {"kind": "flush", "features": ["top_end", "boss_top_face"]},
    }


def holding_boss(ident: str, **extra: Any) -> dict[str, Any]:
    return {"id": ident, "title": ident, "occurrences": ["@boss"], **extra}


KIT = {"id": "kit", "title": "Kit", "parts": ["LMP-0008"]}


@pytest.mark.parametrize("rotated_first", [True, False])
def test_direction_frame_gives_none_for_a_receiver_in_two_subassemblies_in_either_order(
    rotated_first: bool,
) -> None:
    """`assembly.occurrence` refuses the inventory, and the receiver's chain would be whichever subassembly
    comes first: the rotated one warns, the other doesn't. Refused, it gives none in both orders."""
    rotated = holding_boss("turned", placement=turn(DIAGONAL, 90))
    plain = holding_boss("plain")
    groups = [rotated, plain] if rotated_first else [plain, rotated]
    record = {
        "occurrences": [{"id": "boss", "PN": "LMP-0001"}],
        "subassemblies": [KIT, *groups],
        "joints": [],
        "operations": [step_into_boss()],
    }
    assert of_record(record) == []


@pytest.mark.parametrize(("parent", "warned"), [("missing", False), ("base", True)])
def test_direction_frame_gives_none_when_an_unknown_parent_cuts_the_receivers_chain(
    parent: str, warned: bool
) -> None:
    """`arm` turns the receiver, but a parent that names no subassembly leaves the rest of its chain unknown, so
    the composed placement isn't its pose. A known parent keeps the warning."""
    record = {
        "occurrences": [{"id": "boss", "PN": "LMP-0001"}],
        "subassemblies": [
            {**KIT, "id": "base"},
            holding_boss("arm", parent=parent, placement=turn(DIAGONAL, 90)),
        ],
        "joints": [],
        "operations": [step_into_boss()],
    }
    assert bool(of_record(record)) is warned


# --------------------------------------------------------------------------- builds (FR-021 to FR-023)

ASSEMBLY_OPERATION = (
    "https://benchhand.github.io/benchhand/contracts/record/assembly.schema.json#/$defs/assembly_operation"
)
# #334 SubBuildTests' part numbers: the housing, the hanger and its magnets; and a tab and a lid beside them.
HOUSING, HANGER, MAGNET, TAB, LID = "TST-0101", "TST-0102", "TST-0103", "TST-0104", "TST-0105"
BENCH: dict[str, Any] = {"id": "bench-hanger", "kind": "bench", "part": HANGER, "sub_build": "hanger"}
# #334's INSTALL, an `install` of the hanger unit, as a `place` (research R13).
PLACE: dict[str, Any] = {
    "id": "install-hanger",
    "kind": "place",
    "part": "hanger",
    "into": HOUSING,
    "direction": [0, 0, -1],
    "acceptance": {"kind": "engaged", "features": ["hinge_pin"]},
}


def unit_record(extra: tuple[str, ...] = (), **hanger: Any) -> dict[str, Any]:
    """#334 SubBuildTests.inventory: the housing in `main`, and the hanger subassembly of the hanger and two
    magnets, which `hanger` adds fields to."""
    return {
        "occurrences": [{"id": name, "PN": MAGNET} for name in ("mag-a", "mag-b")],
        "subassemblies": [
            {"id": "main", "title": "Main", "parts": [HOUSING, *extra]},
            {
                "id": "hanger",
                "title": "Hanger",
                "parts": [HANGER],
                "occurrences": ["@mag-a", "@mag-b"],
                **hanger,
            },
        ],
        "joints": [],
    }


def placed_and_facts(record: dict[str, Any]) -> tuple[Inventory, ops.BuildFacts]:
    """The inventory of `record` with no part records, and the roles and subassemblies the bench rules read."""
    assembly = Assembly.model_validate(record)
    placed, _ = inventory(assembly, {})
    return placed, ops.build_facts(assembly, {}, placed)


def bond(magnet: str, build: str = "hanger") -> dict[str, Any]:
    """#334 SubBuildTests.bond: a magnet bonded into the hanger on the bench."""
    return {
        "id": f"bond-{magnet}",
        "kind": "join",
        "sub_build": build,
        "part": f"@{magnet}",
        "into": HANGER,
        "direction": [0, 0, -1],
        "acceptance": {"kind": "flush", "features": ["magnet_face", "pocket_rim"]},
        "consumables": ["epoxy"],
    }


def unit_steps() -> list[dict[str, Any]]:
    """#334 SubBuildTests.items with a bench step first; its cure hold is bhn-b120's."""
    return [dict(BENCH), bond("mag-a"), bond("mag-b"), dict(PLACE)]


def order(
    steps: list[dict[str, Any]], record: dict[str, Any] | None = None, *, facts: bool = True
) -> ops.OrderReport:
    placed, built = placed_and_facts(record or unit_record())
    return ops.check_order(ops.normalize({"operations": steps}), placed, built if facts else None)


def codes(report: ops.OrderReport, step: str | None = None) -> list[str]:
    """The codes of the report's findings, or only of those about `step`."""
    return [
        found["code"]
        for found in report.findings
        if step is None or found["subject"] == {"assembly_operation": step}
    ]


def test_magnets_bonded_on_the_bench_then_the_hanger_installed_is_clean() -> None:
    """#334 95999a32 SubBuildTests.test_magnets_bonded_on_the_bench_then_the_hanger_installed_is_clean, its key
    half. Its cure hold is bhn-b120's, and moving the installed unit into the main build is bhn-jv5p's."""
    placed, facts = placed_and_facts(unit_record())
    operations = ops.normalize({"operations": unit_steps()})
    state = ops.sequence(operations, placed)
    assert (state.ground, state.floating) == (HOUSING, frozenset())
    main, hanger = state.builds[None], state.builds["hanger"]
    assert (main.base, [op.id for op in main.steps]) == (HOUSING, ["install-hanger"])
    assert (hanger.base, hanger.starting - {HANGER}) == (HANGER, frozenset())
    assert [op.id for op in hanger.steps] == ["bench-hanger", "bond-mag-a", "bond-mag-b"]
    assert hanger.members == {HANGER, "mag-a", "mag-b"}
    assert hanger.present == {HANGER, "mag-a", "mag-b"}
    assert (hanger.unit_installs, hanger.unit_installed) == (("install-hanger",), True)
    report = ops.check_order(operations, placed, facts)
    assert report.findings == ()
    assert {row["outcome"] for row in report.outcomes} == {"pass"}
    assert report.outcome("assembly.order@op:bench-hanger")["outcome"] == "pass"


def test_the_bench_record_is_valid_against_the_schema() -> None:
    """#334 95999a32 SubBuildTests.test_the_bench_record_is_valid_against_the_schema, against record/assembly
    1.2.0. A place may take a part as well as a unit there, so #334's "an install names a sub-build" becomes "a
    bench names its sub-build"; "only a hold has a duration" becomes "only a hold or a bench has a fixture"."""
    for item in unit_steps():
        assert violations(ASSEMBLY_OPERATION, item) == [], item["id"]
    bare = {key: value for key, value in BENCH.items() if key != "sub_build"}
    assert violations(ASSEMBLY_OPERATION, bare) != [], "a bench names its sub-build"
    assert violations(ASSEMBLY_OPERATION, {**bond("mag-a"), "fixture": "bench jig"}) != []


def test_installing_a_sub_build_before_its_own_steps_finish_is_an_order_error() -> None:
    """#334 95999a32 SubBuildTests.test_installing_a_sub_build_before_its_own_steps_finish_is_an_order_error,
    without its cure hold (bhn-b120). #334's text named the pending steps; this one counts them."""
    bench, bond_a, bond_b, place = unit_steps()
    report = order([bench, bond_a, place, bond_b])
    [found] = [item for item in report.findings if item["code"] == ops.SUB_BUILD_UNFINISHED]
    assert found["obligation"] == "assembly.order@op:install-hanger"
    assert "before 1 of the unit's own steps" in found["measured"]["text"]
    assert report.outcome("assembly.order@op:install-hanger")["outcome"] == "fail"
    assert ops.SUB_BUILD_UNFINISHED not in codes(order(unit_steps()))


def test_a_part_used_in_two_sub_builds_is_an_error() -> None:
    """#334 95999a32 SubBuildTests.test_a_part_used_in_two_sub_builds_is_an_error. The tab unit has no bench, so
    it keeps #334's inferred base (phase-2 design D2). #334's text named the magnet and the hanger; this one says
    which builds, and the step is the subject."""
    tab = {**bond("mag-b", "tab"), "id": "bond-tab", "into": TAB}
    install_tab = {**PLACE, "id": "install-tab", "part": "tab"}
    report = order([*unit_steps(), tab, install_tab], unit_record(extra=(TAB,)))
    assert codes(report) == [ops.SUB_BUILD_SHARED]
    [found] = report.findings
    assert found["obligation"] == "assembly.order@op:bond-tab"
    assert "in its sub-build that another sub-build also uses" in found["measured"]["text"]
    assert codes(order(unit_steps())) == []


def test_a_main_build_install_of_a_unit_member_is_shared() -> None:
    """#334's claims: the main build claims what it installs, so installing a hanger magnet there shares it."""
    insert = {**bond("mag-a"), "id": "insert-mag", "kind": "insert", "into": HOUSING}
    del insert["sub_build"]
    report = order([*unit_steps(), insert])
    assert codes(report, "insert-mag") == [ops.SUB_BUILD_SHARED]
    assert "in the main build that another sub-build also uses" in report.findings[0]["measured"]["text"]


def test_install_names_a_sub_build_that_exists() -> None:
    """#334 95999a32 SubBuildTests.test_install_names_a_sub_build_that_exists_and_every_sub_build_is_installed,
    its sub_build_unknown half. Its never-installed and installed-twice halves are bhn-jv5p's."""
    report = order([*unit_steps(), {**PLACE, "id": "install-lid", "part": "lid"}])
    assert codes(report) == [ops.SUB_BUILD_UNKNOWN]
    assert report.outcome("assembly.order@op:install-lid")["outcome"] == "fail"
    assert ops.SUB_BUILD_UNKNOWN not in codes(order(unit_steps()))


def test_an_occurrence_named_like_a_sub_build_is_not_its_install() -> None:
    """#334 95999a32 SubBuildTests.test_an_occurrence_named_like_a_sub_build_is_not_its_install, its complete
    half: `@hanger` is an occurrence, `hanger` the unit. Its missing half, sub_build_not_installed, is bhn-jv5p's."""
    record = unit_record()
    record["occurrences"].append({"id": "hanger", "PN": LID})
    record["subassemblies"][0]["occurrences"] = ["@hanger"]
    pin = {
        "id": "insert-pin",
        "kind": "insert",
        "part": "@hanger",
        "into": HOUSING,
        "direction": [0, 0, -1],
        "acceptance": {"kind": "engaged", "features": ["pin_bore"]},
    }
    bench, bond_a, bond_b, place = unit_steps()
    report = order([bench, bond_a, bond_b, pin, place], record)
    assert report.findings == ()
    state = ops.sequence(
        ops.normalize({"operations": [bench, bond_a, bond_b, pin, place]}), placed_and_facts(record)[0]
    )
    assert state.builds["hanger"].unit_installs == ("install-hanger",)


@pytest.mark.parametrize("benched", [True, False])
def test_a_mistyped_bench_receiver_leaves_its_step_unknown(benched: bool) -> None:
    """#334 95999a32 SubBuildTests.test_a_mistyped_bench_receiver_leaves_its_step_unknown, with a bench step and,
    as #334 has it, without one: a sub-build with no bench keeps #334's inferred base (phase-2 design D2)."""
    bench, bond_a, bond_b, place = unit_steps()
    steps = [*([bench] if benched else []), {**bond_a, "into": "TST-9999"}, bond_b, place]
    placed, facts = placed_and_facts(unit_record())
    operations = ops.normalize({"operations": steps})
    hanger = ops.sequence(operations, placed).builds["hanger"]
    assert hanger.base == HANGER
    assert "TST-9999" not in hanger.members
    report = ops.check_order(operations, placed, facts)
    assert report.outcome("assembly.order@op:bond-mag-a")["outcome"] == "unknown"
    assert report.findings == ()
    # Fail closed: the unknown step still blocks the record in validate, at its own step.
    assert report.unresolved == ("bond-mag-a",)
    [found] = ops.validator_findings({"operations": steps}, placed, facts)
    assert (found.code, found.severity, found.subject) == (ops.STEP_REFERENCE, Severity.error, "bond-mag-a")
    assert "TST-9999" not in found.message


@pytest.mark.parametrize(
    "item",
    [
        pytest.param(
            {**bond("mag-a"), "duration": {"status": "unknown", "reason": "r"}}, id="duration on a join"
        ),
        pytest.param({**bond("mag-a"), "sub_build": "Hanger"}, id="sub-build id"),
        pytest.param(
            {key: value for key, value in BENCH.items() if key != "sub_build"}, id="bench, no sub-build"
        ),
        pytest.param({**BENCH, "into": HOUSING}, id="bench with a receiver"),
        pytest.param({**bond("mag-a"), "orientation": [0, 0, 1]}, id="orientation on a join"),
        pytest.param({**bond("mag-a"), "retained_by": ["bond-mag-b"]}, id="retained_by on a join"),
        pytest.param({**PLACE, "closes": ["@mag-a"]}, id="closes on a place"),
        pytest.param({**PLACE, "torque": {"status": "unknown", "reason": "r"}}, id="torque on a place"),
    ],
)
def test_bench_operations_are_normalized_strictly(item: dict[str, Any]) -> None:
    """#334 95999a32 SubBuildTests.test_bench_operations_are_normalized_strictly: its "duration on a join" and
    "sub-build id" cases, then record/assembly 1.2.0's per-kind fields. #334's "install of a part" doesn't apply
    (a place takes a part), "install inside a sub-build" is bhn-jv5p's sub_build_nested, and "cure without a time"
    is bhn-b120's."""
    with pytest.raises(ops.OperationsError):
        ops.normalize({"operations": [item]})


def test_place_and_bench_steps_normalize_with_their_sub_build() -> None:
    bench, bond_a, _bond_b, place = ops.normalize({"operations": unit_steps()}).items
    assert (bench.kind, bench.part, bench.sub_build, bench.installs) == ("bench", HANGER, "hanger", False)
    assert (bond_a.sub_build, bond_a.installs_unit) == ("hanger", False)
    assert (place.sub_build, place.installs, place.installs_unit) == (None, True, True)
    assert ops.travels(place) and not ops.travels(bench)


@pytest.mark.parametrize(
    ("steps", "record", "step", "measured"),
    [
        pytest.param(
            [dict(BENCH), bond("mag-a"), {**BENCH, "id": "bench-again"}, bond("mag-b"), dict(PLACE)],
            unit_record(),
            "bench-again",
            "a second bench step",
            id="two bench steps for one unit",
        ),
        pytest.param(
            [bond("mag-a"), dict(BENCH), bond("mag-b"), dict(PLACE)],
            unit_record(),
            "bench-hanger",
            "isn't the first step of its sub-build",
            id="a bench that isn't first in its unit",
        ),
        pytest.param(
            [{**BENCH, "part": "@mag-a"}, bond("mag-a"), bond("mag-b"), dict(PLACE)],
            unit_record(),
            "bench-hanger",
            "installs the occurrence the bench step names as the base",
            id="a bench whose part its build installs",
        ),
        pytest.param(
            unit_steps(),
            unit_record(role="context"),
            "bench-hanger",
            "doesn't resolve to the product role",
            id="a bench whose part resolves to context",
        ),
    ],
)
def test_a_bench_that_breaks_a_rule_is_misplaced(
    steps: list[dict[str, Any]], record: dict[str, Any], step: str, measured: str
) -> None:
    """FR-021, US4 scenario 2. Each case breaks one rule, and the finding about it says which."""
    report = order(steps, record)
    mine = [item for item in report.findings if item["subject"] == {"assembly_operation": step}]
    assert ops.BENCH_MISPLACED in {item["code"] for item in mine}
    assert any(measured in item["measured"]["text"] for item in mine), [item["measured"] for item in mine]
    assert report.outcome(f"assembly.order@op:{step}")["outcome"] == "fail"
    clean = order(unit_steps())
    assert not any(measured in item["measured"]["text"] for item in clean.findings)


def test_two_bench_steps_leave_the_first_one_passing() -> None:
    report = order([dict(BENCH), bond("mag-a"), {**BENCH, "id": "bench-again"}, bond("mag-b"), dict(PLACE)])
    assert codes(report, "bench-hanger") == []
    assert codes(report, "bench-again") == [ops.BENCH_MISPLACED, ops.BENCH_MISPLACED]


def test_a_bench_whose_sub_build_names_no_subassembly_is_unknown() -> None:
    """FR-021: the `jig` unit builds no record subassembly."""
    steps = [
        {**BENCH, "sub_build": "jig"},
        bond("mag-a", "jig"),
        bond("mag-b", "jig"),
        {**PLACE, "part": "jig"},
    ]
    report = order(steps)
    assert codes(report) == [ops.BENCH_SUBASSEMBLY_UNKNOWN]
    assert codes(report, "bench-hanger") == [ops.BENCH_SUBASSEMBLY_UNKNOWN]
    assert codes(order(unit_steps())) == []


def test_a_bench_step_without_the_records_roles_is_unknown_never_passed() -> None:
    """Fail closed: with no roles or subassemblies given, the bench step's own rules can't be decided."""
    report = order(unit_steps(), facts=False)
    assert report.findings == ()
    row = report.outcome("assembly.order@op:bench-hanger")
    assert (row["outcome"], row["uncertainty"]) == ("unknown", ops.UNDECIDED_BENCH)


def test_a_refused_inventory_gives_no_build_state() -> None:
    """`@mag-a` in two subassemblies refuses the inventory, which may resolve a reference to a guess: every step
    and the product are unknown, and the misplaced bench gives no finding."""
    record = unit_record()
    record["subassemblies"].append({"id": "spare", "title": "Spare", "occurrences": ["@mag-a"]})
    placed, _ = inventory(Assembly.model_validate(record), {})
    assert placed.refused
    bench, bond_a, bond_b, place = unit_steps()
    report = ops.check_order(ops.normalize({"operations": [bond_a, bench, bond_b, place]}), placed)
    assert report.findings == ()
    assert {row["outcome"] for row in report.outcomes} == {"unknown"}
    assert report.outcome(ops.PRODUCT_ORDER)["uncertainty"] == ops.REFUSED_BUILDS


def test_validate_gives_a_build_finding_at_its_step_quoting_no_record_value() -> None:
    bench, bond_a, bond_b, place = unit_steps()
    record = {**unit_record(), "operations": [bond_a, bench, bond_b, place]}
    placed, facts = placed_and_facts(record)
    [found] = ops.validator_findings(record, placed, facts)
    assert (found.code, found.severity, found.path) == (
        ops.BENCH_MISPLACED,
        Severity.error,
        documents.ASSEMBLY.path,
    )
    assert (found.pointer, found.subject) == ("/operations/1", "bench-hanger")
    for value in ("bench-hanger", "hanger", HANGER, HOUSING, "mag-"):
        assert value not in found.message
        assert value not in (found.action or "")


def test_the_main_build_keeps_the_pins_base_on_the_lamp_arm_record(lamp_arm: Path) -> None:
    """FR-022 on the lamp-arm record, which has no sub-build: the pin's base is the first occurrence its steps name
    that no step installs. heat_set_base_bushing, the first step, sets LMP-0008 into LMP-0001, which no step
    installs."""
    read = read_record(lamp_arm)
    assert read.assembly is not None
    placed, _ = inventory(read.assembly, read.parts)
    operations = ops.normalize(as_json(read.assembly))
    state = ops.sequence(operations, placed)
    assert list(state.builds) == [None]
    assert state.ground == state.builds[None].base == "LMP-0001"
    installed = {step.part for step in state.steps if step.operation.installs}
    assert state.floating == frozenset(placed.occurrences) - installed - {"LMP-0001"}
    assert state.builds[None].starting == state.base


def two_unit_record() -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """The hanger unit and a tab unit, each opened by a bench step and built before the main build's steps, so the
    first occurrence the whole list names that no step installs is the hanger, the hanger unit's base."""
    record = unit_record(extra=(LID,))
    record["occurrences"].append({"id": "clip", "PN": MAGNET})
    record["subassemblies"].append({"id": "tab", "title": "Tab", "parts": [TAB], "occurrences": ["@clip"]})
    tab = [
        {"id": "bench-tab", "kind": "bench", "part": TAB, "sub_build": "tab"},
        {**bond("clip", "tab"), "into": TAB},
    ]
    lid = {
        "id": "fasten-lid",
        "kind": "fasten",
        "part": LID,
        "into": HOUSING,
        "direction": [0, 0, -1],
        "acceptance": {"kind": "torqued", "features": ["head"]},
    }
    bench, bond_a, bond_b, place = unit_steps()
    steps = [bench, bond_a, bond_b, *tab, lid, place, {**PLACE, "id": "install-tab", "part": "tab"}]
    return record, steps


def test_the_main_build_keeps_the_pins_base_with_two_units() -> None:
    """FR-022 on a record with two units: the main build's base is the one the pin infers from the main build's
    own steps, judged as the pin judges a record with no sub-build."""
    record, steps = two_unit_record()
    placed, facts = placed_and_facts(record)
    state = ops.sequence(ops.normalize({"operations": steps}), placed)
    main_only = ops.sequence(
        ops.normalize({"operations": [s for s in steps if "sub_build" not in s]}), placed
    )
    assert list(main_only.builds) == [None]
    assert state.ground == state.builds[None].base == main_only.ground == HOUSING
    assert (state.builds["hanger"].base, state.builds["tab"].base) == (HANGER, TAB)
    assert state.floating == frozenset()
    assert ops.check_order(ops.normalize({"operations": steps}), placed, facts).findings == ()


def benched_steps(assembly: dict[str, Any], base: str = "LMP-0002") -> list[dict[str, Any]]:
    """The lamp-arm steps with its arm built on the bench as the `arm_sub` unit on `base` and placed onto the base."""
    steps: list[dict[str, Any]] = assembly["operations"]
    base_bushing, arm = steps[0], steps[1:]
    bench = {"id": "bench_arm", "kind": "bench", "part": base, "sub_build": "arm_sub"}
    place = {
        "id": "place_arm",
        "kind": "place",
        "part": "arm_sub",
        "into": "LMP-0001",
        "direction": [0, 0, -1],
        "acceptance": {"kind": "engaged", "features": ["base_pin"]},
    }
    return [bench, *({**step, "sub_build": "arm_sub"} for step in arm), base_bushing, place]


def hundred_steps(assembly: dict[str, Any]) -> list[dict[str, Any]]:
    """The benched lamp-arm steps, padded with inspections of the base to 100 steps."""
    steps = benched_steps(assembly)
    looks = [
        {
            "id": f"look_{n}",
            "kind": "inspect",
            "part": "LMP-0001",
            "acceptance": {"kind": "inspected", "features": ["base"]},
        }
        for n in range(100 - len(steps))
    ]
    return [*steps, *looks]


def test_validate_on_a_hundred_step_record_is_timed(lamp_arm: Path) -> None:
    """plan.md, Performance Goals: validate on the synthetic 100-step fixture, measured and printed, not bounded."""
    path = lamp_arm / documents.ASSEMBLY.path
    assembly = yaml.safe_load(path.read_text(encoding="utf-8"))
    assembly["operations"] = hundred_steps(assembly)
    assert len(assembly["operations"]) == 100
    path.write_text(yaml.safe_dump(assembly, sort_keys=False), encoding="utf-8")
    start = time.perf_counter()
    found = validate(lamp_arm)
    elapsed = time.perf_counter() - start
    print(f"\nvalidate on the 100-step fixture: {elapsed * 1000:.1f} ms")
    assert not [item for item in found if (item.pointer or "").startswith("/operations")]


# --------------------------------------------------------------------------- fail closed


def edit_assembly(root: Path, change: Callable[[dict[str, Any]], None]) -> None:
    """Apply `change` to the record's parsed assembly.yaml and write it back."""
    path = root / documents.ASSEMBLY.path
    assembly = yaml.safe_load(path.read_text(encoding="utf-8"))
    change(assembly)
    path.write_text(yaml.safe_dump(assembly, sort_keys=False), encoding="utf-8")


def bench_on(base: str) -> Callable[[dict[str, Any]], None]:
    def change(assembly: dict[str, Any]) -> None:
        assembly["operations"] = benched_steps(assembly, base)

    return change


def two_homes(assembly: dict[str, Any]) -> None:
    """`@ring-base` in base_sub as well as arm_sub: `assembly.occurrence` refuses the inventory."""
    assembly["subassemblies"][0]["occurrences"] = ["@ring-base"]


def too_deep(assembly: dict[str, Any]) -> None:
    """32 subassemblies nested below arm_sub: 33 levels, one past the default depth budget."""
    above = "arm_sub"
    for index in range(32):
        ident = f"nested{index}"
        assembly["subassemblies"].append(
            {"id": ident, "title": ident, "parts": ["LMP-0001"], "parent": above}
        )
        above = ident


@pytest.mark.parametrize(
    "base",
    [
        pytest.param("@nowhere", id="an occurrence that doesn't exist"),
        pytest.param("LMP-9999", id="a PN with no occurrence"),
        pytest.param("LMP-0011", id="a PN placed three times"),
    ],
)
def test_validate_gives_bench_misplaced_for_a_base_that_names_no_single_occurrence(
    lamp_arm: Path, base: str
) -> None:
    """FR-021 on a usable inventory: a bench step's base must resolve to a product occurrence, so one that names
    no single occurrence is misplaced, never left unknown. The message doesn't echo the reference."""
    edit_assembly(lamp_arm, bench_on(base))
    [found] = [item for item in validate(lamp_arm) if item.code == ops.BENCH_MISPLACED]
    assert (found.severity, found.path, found.pointer, found.subject) == (
        Severity.error,
        documents.ASSEMBLY.path,
        "/operations/0",
        "bench_arm",
    )
    for text in (found.message, found.action or ""):
        assert base not in text
        assert "bench_arm" not in text


@pytest.mark.parametrize(
    ("refuse", "blocking"),
    [
        pytest.param(two_homes, "assembly.occurrence", id="refused"),
        pytest.param(too_deep, TOO_LARGE, id="too large"),
    ],
)
def test_validate_leaves_an_unresolved_bench_base_to_the_refused_inventorys_own_error(
    lamp_arm: Path, refuse: Callable[[dict[str, Any]], None], blocking: str
) -> None:
    """A refused inventory, or one past the size budget, makes no build state: the bench step stays unknown, and
    the inventory's own error blocks the record."""

    def change(assembly: dict[str, Any]) -> None:
        bench_on("@nowhere")(assembly)
        refuse(assembly)

    edit_assembly(lamp_arm, change)
    found = validate(lamp_arm)
    assert blocking in {item.code for item in found if item.severity is Severity.error}
    assert not {ops.BENCH_MISPLACED, ops.STEP_REFERENCE} & {item.code for item in found}


def into_nothing(assembly: dict[str, Any]) -> None:
    assembly["operations"][0]["into"] = "TST-9999"


def part_nowhere(assembly: dict[str, Any]) -> None:
    assembly["operations"][1]["part"] = "@nowhere"


def ring_by_its_pn(assembly: dict[str, Any]) -> None:
    assembly["operations"][4]["part"] = "LMP-0011"


@pytest.mark.parametrize(
    ("change", "index", "step", "reference"),
    [
        pytest.param(
            into_nothing, 0, "heat_set_base_bushing", "TST-9999", id="a receiver PN with no occurrence"
        ),
        pytest.param(
            part_nowhere, 1, "heat_set_head_bushing", "@nowhere", id="an occurrence that doesn't exist"
        ),
        pytest.param(ring_by_its_pn, 4, "ring_base", "LMP-0011", id="a PN placed three times"),
    ],
)
def test_validate_refuses_a_step_whose_reference_names_no_single_occurrence(
    lamp_arm: Path, change: Callable[[dict[str, Any]], None], index: int, step: str, reference: str
) -> None:
    """Fail closed: the step's order is unknown, as at the pin, and validate blocks the record with
    `assembly.step_reference` at the step. Before it, validate gave this record no finding at all."""
    edit_assembly(lamp_arm, change)
    [found] = validate(lamp_arm)
    assert (found.code, found.severity, found.pointer, found.subject) == (
        ops.STEP_REFERENCE,
        Severity.error,
        f"/operations/{index}",
        step,
    )
    assert (found.message, found.action) == ops.VALIDATE_TEXT[ops.STEP_REFERENCE]
    assert reference not in found.message


def test_a_refused_inventory_leaves_an_unresolved_step_to_its_own_error(lamp_arm: Path) -> None:
    """A refused inventory may resolve a reference to a guess: its own error blocks, not `assembly.step_reference`."""

    def change(assembly: dict[str, Any]) -> None:
        two_homes(assembly)
        into_nothing(assembly)

    edit_assembly(lamp_arm, change)
    found = {item.code for item in validate(lamp_arm) if item.severity is Severity.error}
    assert "assembly.occurrence" in found
    assert ops.STEP_REFERENCE not in found


# --------------------------------------------------------------------------- validate text

MAIN_ONLY: dict[str, Any] = {
    "subassemblies": [{"id": "main", "title": "Main", "parts": [HOUSING, TAB, LID]}],
    "joints": [],
}


def put(ident: str, part: str, into: str = HOUSING, **extra: Any) -> dict[str, Any]:
    """A place step of `part` into `into`."""
    return {
        "id": ident,
        "kind": "place",
        "part": part,
        "into": into,
        "direction": [0, 0, -1],
        "acceptance": {"kind": "engaged", "features": ["seat"]},
        **extra,
    }


def look(ident: str, part: str) -> dict[str, Any]:
    return {
        "id": ident,
        "kind": "inspect",
        "part": part,
        "acceptance": {"kind": "inspected", "features": ["face"]},
    }


CLOSE_LID = {"id": "close-lid", "kind": "close", "part": LID, "into": HOUSING, "closes": [TAB]}


@pytest.mark.parametrize(
    ("steps", "code", "step"),
    [
        pytest.param(
            [put("place-tab", TAB), put("place-tab-again", TAB)],
            "assembly.installed_twice",
            "place-tab-again",
            id="the same occurrence placed twice",
        ),
        pytest.param(
            [put("place-tab", TAB, into=LID), put("place-lid", LID)],
            "assembly.into_absent",
            "place-tab",
            id="into absent",
        ),
        pytest.param(
            [put("place-tab", TAB, predecessors=["nope"])],
            "assembly.predecessor_unknown",
            "place-tab",
            id="predecessor unknown",
        ),
        pytest.param(
            [put("place-tab", TAB, predecessors=["place-lid"]), put("place-lid", LID)],
            "assembly.order_impossible",
            "place-tab",
            id="order impossible",
        ),
        pytest.param(
            [look("look-lid", LID), put("place-lid", LID)],
            "assembly.part_absent",
            "look-lid",
            id="part absent",
        ),
        pytest.param(
            [put("place-tab", TAB), CLOSE_LID, look("look-tab", TAB)],
            "assembly.closed_before_install",
            "look-tab",
            id="closed before install",
        ),
        pytest.param(
            [put("place-tab", TAB, into="@nowhere")], ops.STEP_REFERENCE, "place-tab", id="step reference"
        ),
    ],
)
def test_validate_gives_each_order_rule_fixed_text_with_the_step_in_its_subject(
    steps: list[dict[str, Any]], code: str, step: str
) -> None:
    """The pin's order rules quote step ids and parts in the OrderReport; validate's message and action are fixed
    text, and the step is the subject only."""
    record = {**MAIN_ONLY, "operations": steps}
    placed, facts = placed_and_facts(record)
    [found] = [item for item in ops.validator_findings(record, placed, facts) if item.code == code]
    assert (found.severity, found.subject) == (Severity.error, step)
    assert (found.message, found.action) == ops.VALIDATE_TEXT[code]
    for value in (*(item["id"] for item in steps), HOUSING, TAB, LID, "nope", "@nowhere"):
        assert value not in found.message
        assert value not in (found.action or "")


# --------------------------------------------------------------------------- work (item: one pass per index)


def counting_claim_visits(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """Count each visit to an entry of the sequence's claims map."""
    visits = [0]
    real = vars(ops)["_claims"]

    class Counted(Mapping[str, Any]):
        def __init__(self, data: Mapping[str, Any]) -> None:
            self.data = data

        def __getitem__(self, key: str) -> Any:
            return self.data[key]

        def __len__(self) -> int:
            return len(self.data)

        def __iter__(self) -> Iterator[str]:
            for key in self.data:
                visits[0] += 1
                yield key

    monkeypatch.setattr(ops, "_claims", lambda *args: Counted(real(*args)))
    return visits


def counting_step_visits(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """Count each step visited by iterating a Build's `steps`."""
    visits = [0]

    class Steps(tuple[ops.AssemblyOperation, ...]):
        def __iter__(self) -> Iterator[ops.AssemblyOperation]:
            for item in super().__iter__():
                visits[0] += 1
                yield item

    class Counted(ops.Build):
        def __getattribute__(self, name: str) -> Any:
            value = super().__getattribute__(name)
            return Steps(value) if name == "steps" else value

    monkeypatch.setattr(ops, "Build", Counted)
    return visits


def units(count: int, magnets: int = 2) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """`count` bench units, each a base and `magnets` magnets bonded into it, each placed into the housing."""
    record: dict[str, Any] = {
        "occurrences": [],
        "subassemblies": [{"id": "main", "title": "Main", "parts": [HOUSING]}],
        "joints": [],
    }
    steps: list[dict[str, Any]] = []
    for number in range(count):
        key, base = f"u{number}", f"TST-2{number:03d}"
        names = [f"m{number}-{index}" for index in range(magnets)]
        record["occurrences"] += [{"id": name, "PN": MAGNET} for name in names]
        record["subassemblies"].append(
            {"id": key, "title": key, "parts": [base], "occurrences": [f"@{name}" for name in names]}
        )
        steps.append({"id": f"bench-{key}", "kind": "bench", "part": base, "sub_build": key})
        steps += [{**bond(name, key), "id": f"bond-{name}", "into": base} for name in names]
        steps.append({**PLACE, "id": f"place-{key}", "part": key})
    return record, steps


@pytest.mark.parametrize("benches", [2, 4, 8])
def test_membership_visits_each_claim_once_whatever_the_number_of_builds(
    monkeypatch: pytest.MonkeyPatch, benches: int
) -> None:
    """N bench units over M claims: the members index is one pass over the claims, so the visits grow as N + M,
    never N x M."""
    record, steps = units(benches)
    placed, facts = placed_and_facts(record)
    claims = len(ops.sequence(ops.normalize({"operations": steps}), placed).claims)
    assert claims == benches * 3
    visits = counting_claim_visits(monkeypatch)
    report = ops.check_order(ops.normalize({"operations": steps}), placed, facts)
    assert report.findings == ()
    assert visits[0] <= benches + claims


@pytest.mark.parametrize("benches", [2, 4, 8])
def test_repeated_benches_dont_rescan_their_build(monkeypatch: pytest.MonkeyPatch, benches: int) -> None:
    """N bench steps in one sub-build of S steps: the bench index is built with the build, so the bench rules
    visit the build's steps O(N + S) times, never N x S."""
    again = [{**BENCH, "id": f"bench-again-{number}"} for number in range(benches - 1)]
    steps = [dict(BENCH), *again, bond("mag-a"), bond("mag-b"), dict(PLACE)]
    size = len(steps) - 1  # the hanger's own steps
    visits = counting_step_visits(monkeypatch)
    report = order(steps)
    assert codes(report).count(ops.BENCH_MISPLACED) == 2 * (benches - 1)
    assert visits[0] <= benches + size


@pytest.mark.parametrize("magnets", [4, 32])
def test_repeated_installs_of_one_unit_dont_rescan_it(monkeypatch: pytest.MonkeyPatch, magnets: int) -> None:
    """One unit of a bench and M bonds installed M times, 2M + 1 steps: each install's count of the unit's
    pending steps comes from one ordered pass, so the rules visit the unit's steps O(steps) times, never M x M."""
    record, steps = units(1, magnets)
    steps += [{**steps[-1], "id": f"place-again-{number}"} for number in range(magnets - 1)]
    assert len(steps) == 2 * magnets + 1
    placed, facts = placed_and_facts(record)
    visits = counting_step_visits(monkeypatch)
    report = ops.check_order(ops.normalize({"operations": steps}), placed, facts)
    assert ops.SUB_BUILD_UNFINISHED not in codes(report)
    assert visits[0] <= len(steps)


def counting_owner_comparisons(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """Count each comparison of two build keys while the claims map is made: the sub-build keys of the steps and
    the subassembly groups become keys that count their `==`."""
    comparisons, active = [0], [False]
    real = vars(ops)["_claims"]

    class Key(str):
        __hash__ = str.__hash__

        def __eq__(self, other: object) -> bool:
            comparisons[0] += active[0]
            return str.__eq__(self, other)

    def counted(
        resolved: list[ops.Resolved], groups: Mapping[str, list[str]], placed: Inventory | None
    ) -> Any:
        keyed = [
            (op if op.sub_build is None else replace(op, sub_build=Key(op.sub_build)), *rest)
            for op, *rest in resolved
        ]
        active[0] = True
        try:
            return real(keyed, {Key(key): members for key, members in groups.items()}, placed)
        finally:
            active[0] = False

    monkeypatch.setattr(ops, "_claims", counted)
    return comparisons


@pytest.mark.parametrize("builds", [8, 64])
def test_many_builds_claiming_one_occurrence_dont_rescan_its_owners(
    monkeypatch: pytest.MonkeyPatch, builds: int
) -> None:
    """N sub-builds each bond one magnet: each claimant joins the magnet's owners in constant time, so the owner
    comparisons grow as N, never N x N, and the owners keep their claim order."""
    bases = [f"TST-3{number:03d}" for number in range(builds)]
    record = {
        "occurrences": [{"id": "shared", "PN": MAGNET}],
        "subassemblies": [
            {"id": "main", "title": "Main", "parts": [HOUSING, *bases], "occurrences": ["@shared"]}
        ],
        "joints": [],
    }
    steps = [
        {**bond("shared", f"b{number}"), "id": f"bond-b{number}", "into": base}
        for number, base in enumerate(bases)
    ]
    placed, facts = placed_and_facts(record)
    operations = ops.normalize({"operations": steps})
    assert ops.sequence(operations, placed).claims["shared"] == tuple(
        f"b{number}" for number in range(builds)
    )
    comparisons = counting_owner_comparisons(monkeypatch)
    report = ops.check_order(operations, placed, facts)
    assert codes(report).count(ops.SUB_BUILD_SHARED) == builds - 1
    assert ops.SUB_BUILD_SHARED not in codes(report, "bond-b0")
    assert comparisons[0] <= builds


# --------------------------------------------------------------------------- the bhn-jv5p gap

SCREW = "TST-0106"


def test_us4_a_fasten_that_retains_a_placed_unit_is_into_absent_until_bhn_jv5p() -> None:
    """User Story 4 scenario 1: a bench step first in its sub-build, the unit's steps, then a place of the
    sub-build id that a later fasten retains. The spec wants no finding.

    This pins the interim behaviour until bhn-jv5p lands: a placed unit's members don't reach the main build yet
    (STUB(bhn-jv5p) in `_advance`), so the retaining fasten into the hanger fails `assembly.into_absent` on this
    valid record, a blocking error. bhn-jv5p must flip this test to a clean US4 run: no finding, and every
    outcome passes."""
    fasten = {
        "id": "fasten-hanger",
        "kind": "fasten",
        "part": SCREW,
        "into": HANGER,
        "direction": [0, 0, -1],
        "acceptance": {"kind": "torqued", "features": ["screw_head"]},
    }
    bench, bond_a, bond_b, place = unit_steps()
    steps = [bench, bond_a, bond_b, {**place, "retained_by": ["fasten-hanger"]}, fasten]
    for item in steps:
        assert violations(ASSEMBLY_OPERATION, item) == [], item["id"]
    record = {**unit_record(extra=(SCREW,)), "operations": steps}
    assert codes(order(steps, record)) == ["assembly.into_absent"]
    placed, facts = placed_and_facts(record)
    [found] = ops.validator_findings(record, placed, facts)
    assert (found.code, found.severity, found.subject) == (
        "assembly.into_absent",
        Severity.error,
        "fasten-hanger",
    )


# --------------------------------------------------------------------------- the step field rules (ADR-0017)


def test_the_step_field_rules_come_from_the_published_schema() -> None:
    """The normalizer reads the per-kind field rules and the sub-build pattern from record/assembly's schema."""
    document = schema(documents.ASSEMBLY.contract)
    assert step_fields.read(document) == step_fields.RULES
    assert step_fields.RULES.sub_build_pattern == document["$defs"]["subassembly_id"]["pattern"]
    assert ops.SUB_BUILD_ID.pattern == step_fields.RULES.sub_build_pattern
    # FR-021: a bench step requires sub_build, and allows fixture, orientation and instructions only.
    assert step_fields.RULES.only["bench"] == {
        "id",
        "kind",
        "part",
        "sub_build",
        "fixture",
        "orientation",
        "instructions",
    }
    assert step_fields.RULES.required["bench"] == ("sub_build",)
    assert {"retained_by", "fixture", "orientation", "duration", "cure"} <= set(step_fields.RULES.gated)


def test_a_schema_rule_naming_a_field_the_model_lacks_fails_closed() -> None:
    """A schema the reader can't follow refuses at import, rather than loosening the normalizer."""
    operation = {
        "properties": {"sub_build": {"pattern": "^[a-z]+$"}},
        "allOf": [
            {"if": {"properties": {"kind": {"const": "bench"}}}, "then": {"required": ["no_such_field"]}}
        ],
    }
    with pytest.raises(step_fields.StepSchemaError):
        step_fields.read({"$defs": {"assembly_operation": operation}})


# --------------------------------------------------------------------------- tool envelopes (FR-053, FR-054)

TOOL_PART = "TST-0200"  # a project part the record holds, cited as a tool's envelope
OTHER_PART = "TST-7777"  # a part number the record doesn't hold
TOOL_NAME = "zq-driver"
HANGER_AT = {"translation_mm": [10, 20, 30], "rotation": {"axis": [0, 0, 1], "angle_deg": 90}}
MAGNET_AT = {"translation_mm": [1, 2, 3]}
ENVELOPE_FILE = {"status": "unknown", "reason": "not measured"}


def envelope_record(steps: list[dict[str, Any]]) -> dict[str, Any]:
    """The hanger subassembly turned 90 degrees about Z and moved, and `mag-a` moved inside it."""
    record = {**unit_record(placement=HANGER_AT), "operations": steps}
    record["occurrences"][0]["placement"] = MAGNET_AT
    return record


def with_tools(step: dict[str, Any], *entries: dict[str, Any]) -> dict[str, Any]:
    return {**step, "tool_access": [{"tool": TOOL_NAME, **entry} for entry in entries]}


def holding_the_tool_part(record: dict[str, Any]) -> Inventory:
    """The inventory of `record`, whose parts now include the tool part (the other helpers hold no part record)."""
    placed, _ = inventory(Assembly.model_validate(record), {})
    return replace(placed, part_numbers=placed.part_numbers | {TOOL_PART})


def envelope_findings(*entries: dict[str, Any]) -> list[Finding]:
    record = envelope_record([with_tools(bond("mag-a"), *entries)])
    return ops.envelope_findings(record, holding_the_tool_part(record))


def test_envelope_part_a_part_the_record_holds_gives_no_finding() -> None:
    assert envelope_findings({"envelope_part": TOOL_PART}) == []


def test_envelope_part_an_entry_with_neither_envelope_field_gives_no_finding() -> None:
    assert envelope_findings({}) == []


def test_envelope_part_unknown_part_is_an_error_at_the_entry_quoting_no_value() -> None:
    [found] = envelope_findings({}, {"envelope_part": OTHER_PART})
    assert (found.code, found.severity, found.path) == (
        ops.ENVELOPE_PART_UNKNOWN,
        Severity.error,
        documents.ASSEMBLY.path,
    )
    assert (found.pointer, found.subject) == ("/operations/0/tool_access/1/envelope_part", "bond-mag-a")
    for text in (found.message, found.action or ""):
        assert OTHER_PART not in text
        assert TOOL_NAME not in text
        assert "bond-mag-a" not in text


def test_envelope_conflict_an_entry_with_both_fields_is_an_error_at_the_entry_quoting_no_value() -> None:
    [found] = envelope_findings({"envelope": ENVELOPE_FILE, "envelope_part": TOOL_PART})
    assert (found.code, found.severity, found.path) == (
        ops.ENVELOPE_CONFLICT,
        Severity.error,
        documents.ASSEMBLY.path,
    )
    assert (found.pointer, found.subject) == ("/operations/0/tool_access/0", "bond-mag-a")
    for text in (found.message, found.action or ""):
        assert TOOL_PART not in text
        assert TOOL_NAME not in text


def test_envelope_part_unknown_and_conflict_are_both_given_for_one_entry() -> None:
    both = {"envelope": ENVELOPE_FILE, "envelope_part": OTHER_PART}
    assert [found.code for found in envelope_findings(both)] == [
        ops.ENVELOPE_PART_UNKNOWN,
        ops.ENVELOPE_CONFLICT,
    ]


def test_envelope_findings_follow_step_order_and_skip_an_over_budget_inventory() -> None:
    steps = [with_tools(bond(name), {"envelope_part": OTHER_PART}) for name in ("mag-b", "mag-a")]
    record = envelope_record(steps)
    placed = holding_the_tool_part(record)
    assert [found.subject for found in ops.envelope_findings(record, placed)] == ["bond-mag-b", "bond-mag-a"]
    too_big = replace(placed, refused=True, size_refusal=placed_refusal())
    assert ops.envelope_findings(record, too_big) == []


def placed_refusal() -> Finding:
    """An over-budget refusal: the one a record with 32 nested subassemblies gets."""
    record = unit_record()
    above = "hanger"
    for index in range(40):
        record["subassemblies"].append({"id": f"n{index}", "title": "n", "parts": [LID], "parent": above})
        above = f"n{index}"
    refusal = inventory(Assembly.model_validate(record), {})[0].size_refusal
    assert refusal is not None
    return refusal


def test_envelope_placement_is_the_operated_occurrences_composed_placement() -> None:
    record = envelope_record([with_tools(bond("mag-a"), {"envelope_part": TOOL_PART})])
    placed = holding_the_tool_part(record)
    [found] = ops.envelope_placements(record, placed)
    assert (found.step, found.entry, found.tool, found.occurrence) == ("bond-mag-a", 0, TOOL_NAME, "mag-a")
    assert found.placement == placed.placements["mag-a"]
    assert found.unplaced is None
    assert found.placement is not None
    assert len(found.placement) == 2  # the subassembly's placement, then the occurrence's
    pose = net_pose(found.placement)
    assert pose is not None
    assert not pose.identity
    # The hanger turns 90 degrees about Z (x, y -> -y, x), then moves by (10, 20, 30): (1, 2, 3) -> (8, 21, 33).
    assert [float(value) for value in pose.translation] == pytest.approx([8, 21, 33])


def only_entry(step: dict[str, Any], record: dict[str, Any] | None = None) -> Any:
    """The one envelope entry the single-tool `step` gives, over `record` (the envelope record by default)."""
    record = envelope_record([step]) if record is None else record
    [found] = ops.envelope_placements(record, holding_the_tool_part(record))
    return found


def test_envelope_placement_below_a_missing_parent_is_unplaced_never_a_partial_chain() -> None:
    steps = [with_tools(bond("mag-a"), {"envelope_part": TOOL_PART})]
    record = {**unit_record(placement=HANGER_AT, parent="ghost"), "operations": steps}
    record["occurrences"][0]["placement"] = MAGNET_AT
    placed = holding_the_tool_part(record)
    assert len(placed.placements["mag-a"]) == 2  # the partial chain the reader must not return
    [found] = ops.envelope_placements(record, placed)
    assert found.placement is None
    assert found.unplaced == "incomplete_ancestry"
    assert found.occurrence == "mag-a"


def test_envelope_placement_below_a_parent_with_an_incomplete_chain_is_unplaced() -> None:
    steps = [with_tools(bond("mag-a"), {"envelope_part": TOOL_PART})]
    record = {**unit_record(placement=HANGER_AT, parent="mid"), "operations": steps}
    record["subassemblies"].append({"id": "mid", "title": "Mid", "parts": [LID], "parent": "ghost"})
    found = only_entry(steps[0], record)
    assert (found.placement, found.unplaced) == (None, "incomplete_ancestry")


def test_envelope_placement_of_a_complete_nested_chain_stays_placed() -> None:
    steps = [with_tools(bond("mag-a"), {"envelope_part": TOOL_PART})]
    record = {**unit_record(placement=HANGER_AT, parent="mid"), "operations": steps}
    record["subassemblies"].append({"id": "mid", "title": "Mid", "parts": [LID], "placement": MAGNET_AT})
    found = only_entry(steps[0], record)
    assert found.unplaced is None
    assert found.placement is not None
    assert len(found.placement) == 2


def test_envelope_placement_of_an_unresolved_bare_part_number_is_unplaced() -> None:
    found = only_entry(with_tools({**bond("mag-a"), "part": TOOL_PART}, {"envelope_part": TOOL_PART}))
    assert (found.placement, found.unplaced) == (None, "unresolved_part")


def test_envelope_placement_of_a_part_number_placed_several_times_is_unplaced() -> None:
    found = only_entry(with_tools({**bond("mag-a"), "part": MAGNET}, {"envelope_part": TOOL_PART}))
    assert (found.placement, found.unplaced) == (None, "ambiguous_part")


def test_envelope_placement_of_a_dangling_occurrence_is_unplaced_unresolved_part() -> None:
    """`@nowhere` names no occurrence: the part doesn't resolve, which is `unresolved_part`, not ambiguity."""
    found = only_entry(with_tools({**bond("mag-a"), "part": "@nowhere"}, {"envelope_part": TOOL_PART}))
    assert (found.placement, found.unplaced) == (None, "unresolved_part")


def test_envelope_placement_of_an_unknown_sub_build_is_unplaced_unknown_unit() -> None:
    found = only_entry(with_tools(dict(PLACE), {"envelope_part": TOOL_PART}))  # no step builds the hanger
    assert (found.placement, found.unplaced) == (None, "unknown_unit")


def test_envelope_placement_of_an_adjusted_unit_shaped_part_naming_nothing_is_unresolved() -> None:
    """An `adjust` step installs no unit: its unit-shaped `part` is an occurrence reference, not a sub-build."""
    step = {**bond("mag-a"), "kind": "adjust", "part": "ghost"}
    found = only_entry(with_tools(step, {"envelope_part": TOOL_PART}))
    assert (found.placement, found.unplaced) == (None, "unresolved_part")


def test_envelope_placement_gives_every_declared_entry_once_placed_or_not() -> None:
    placeable = {"envelope_part": TOOL_PART}
    step = with_tools({**bond("mag-a"), "part": "@nowhere"}, placeable, placeable)
    good = with_tools(bond("mag-b"), placeable)
    record = envelope_record([step, good])
    rows = ops.envelope_placements(record, holding_the_tool_part(record))
    assert [(row.step, row.entry, row.unplaced) for row in rows] == [
        ("bond-mag-a", 0, "unresolved_part"),
        ("bond-mag-a", 1, "unresolved_part"),
        ("bond-mag-b", 0, None),
    ]
    assert [row.placement is None for row in rows] == [True, True, False]


def test_envelope_placement_ignores_the_steps_path_and_approach() -> None:
    plain = with_tools(bond("mag-a"), {"envelope_part": TOOL_PART})
    offset = with_tools(
        {**bond("mag-a"), "path": {"start": [0, 0, 25]}},
        {"envelope_part": TOOL_PART, "approach": [1, 0, 0]},
    )
    record = envelope_record([plain])
    placed = holding_the_tool_part(record)
    assert ops.normalize({"operations": [offset]}).items[0].path == ((0.0, 0.0, 25.0),)
    assert ops.envelope_placements(envelope_record([offset]), placed) == ops.envelope_placements(
        record, placed
    )


def test_envelope_placement_of_a_sub_build_id_is_the_units_base() -> None:
    unit = with_tools(dict(PLACE), {"envelope_part": TOOL_PART})
    record = envelope_record([dict(BENCH), bond("mag-a"), bond("mag-b"), unit])
    placed = holding_the_tool_part(record)
    [found] = ops.envelope_placements(record, placed)
    assert (found.step, found.occurrence) == ("install-hanger", HANGER)
    assert found.placement == placed.placements[HANGER]
    assert found.unplaced is None
    assert found.placement != placed.placements["mag-a"]  # the base carries no placement of its own


def test_envelope_placement_gives_one_row_per_tool_access_entry_in_step_order() -> None:
    steps = [
        with_tools(bond("mag-b"), {}, {"envelope_part": TOOL_PART}),
        bond("mag-a"),  # no tool_access: no row
    ]
    record = envelope_record(steps)
    rows = ops.envelope_placements(record, holding_the_tool_part(record))
    assert [(row.step, row.entry, row.occurrence) for row in rows] == [
        ("bond-mag-b", 0, "mag-b"),
        ("bond-mag-b", 1, "mag-b"),
    ]


def test_envelope_placement_of_an_entry_whose_part_names_no_occurrence_is_unplaced() -> None:
    step = with_tools({**bond("mag-a"), "part": "@nowhere"}, {"envelope_part": TOOL_PART})
    record = envelope_record([step])
    [found] = ops.envelope_placements(record, holding_the_tool_part(record))
    assert (found.placement, found.unplaced) == (None, "unresolved_part")


def test_envelope_placement_from_a_refused_inventory_gives_none() -> None:
    """`@mag-a` in two subassemblies refuses the inventory, so no placement is formed from it."""
    record = envelope_record([with_tools(bond("mag-a"), {"envelope_part": TOOL_PART})])
    usable = holding_the_tool_part(record)
    assert len(ops.envelope_placements(record, usable)) == 1
    record["subassemblies"].append({"id": "spare", "title": "Spare", "occurrences": ["@mag-a"]})
    refused, _ = inventory(Assembly.model_validate(record), {})
    assert refused.refused
    assert ops.envelope_placements(record, refused) == ()


def test_envelope_placement_from_an_over_budget_inventory_gives_none() -> None:
    record = envelope_record([with_tools(bond("mag-a"), {"envelope_part": TOOL_PART})])
    over = replace(holding_the_tool_part(record), refused=True, size_refusal=placed_refusal())
    assert ops.envelope_placements(record, over) == ()


def test_envelope_placement_of_steps_that_cannot_be_normalized_gives_none() -> None:
    step = with_tools(bond("mag-a"), {"envelope_part": TOOL_PART})
    record = envelope_record([step])
    placed = holding_the_tool_part(record)
    broken = envelope_record([{**step, "kind": "no_such_kind"}])
    assert len(ops.envelope_placements(record, placed)) == 1
    assert ops.envelope_placements(broken, placed) == ()
    assert ops.envelope_findings(broken, placed) == []
