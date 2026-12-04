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
from pathlib import Path
from typing import Any

import pytest
import yaml
from benchhand_contracts import violations
from benchhand_core.record import documents
from benchhand_core.record.finding import Finding, Severity
from benchhand_core.record.model import Assembly, as_json
from benchhand_core.record.rules import assembly_steps as ops
from benchhand_core.record.rules import nesting
from benchhand_core.record.rules.assembly import Inventory, inventory
from benchhand_core.record.rules.assembly_steps import DIRECTION_FRAME, direction_frame_findings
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
    assert (found.code, found.severity, found.path) == (DIRECTION_FRAME, Severity.warning, "hw/assembly.yaml")
    assert (found.pointer, found.subject) == ("/operations/0/direction", STEP)
    assert STEP in found.message
    assert "@boss" in found.message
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


def hundred_steps(assembly: dict[str, Any]) -> list[dict[str, Any]]:
    """The lamp-arm steps with its arm built on the bench as the `arm_sub` unit and placed onto the base, padded
    with inspections of the base to 100 steps."""
    steps: list[dict[str, Any]] = assembly["operations"]
    base_bushing, arm = steps[0], steps[1:]
    bench = {"id": "bench_arm", "kind": "bench", "part": "LMP-0002", "sub_build": "arm_sub"}
    place = {
        "id": "place_arm",
        "kind": "place",
        "part": "arm_sub",
        "into": "LMP-0001",
        "direction": [0, 0, -1],
        "acceptance": {"kind": "engaged", "features": ["base_pin"]},
    }
    looks = [
        {
            "id": f"look_{n}",
            "kind": "inspect",
            "part": "LMP-0001",
            "acceptance": {"kind": "inspected", "features": ["base"]},
        }
        for n in range(100 - len(steps) - 2)
    ]
    return [bench, *({**step, "sub_build": "arm_sub"} for step in arm), base_bushing, place, *looks]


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
