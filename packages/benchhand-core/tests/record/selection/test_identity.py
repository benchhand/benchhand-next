# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Result identity (spec 013 FR-010; IR-065): a result or approval counts for a candidate only on its full
identity: provider, operation, capability, thickness, dimension state and test conditions. An unknown stock coating
stays unknown.

Ported from the prototype's `test_selection.py`: `an_authored_pass_at_a_non_strict_bound_does_not_satisfy_a_strict_requirement`.
IR-065's acceptance cases are new: two shops with the same operation and alloy, an engraving approval offered for
cutting, a result of another dimension state offered for the required one, and stock outside the approved
thickness. Coated stock offered against an approval for uncoated stock is not tested: the record has no stock
coating field (STUB(bhn-h0b4.speckit.implement.2)), so a stock's coating is always unknown and the cutting
approval is never credited, which `test_constraints` covers."""

from __future__ import annotations

from pathlib import Path

from benchhand_contracts.models.record.selection_assessment_schema import Outcome, Status13

from .support import (
    FIRST_PART,
    Fixture,
    approval,
    candidate,
    capability,
    cpart,
    criterion,
    entry,
    evaluation,
    judgement,
    known,
    material,
    quantity,
    requirement,
    results,
    set_part,
    step,
    write_record,
)

WEAR = criterion("wear_depth", "<=", 0.1, "mm")


def machined(**override: object) -> Fixture:
    """A wrought alloy that two shops could cut, and candidates through each, with no requirement on the part
    (REQ-009 is on a part no candidate names)."""
    fixture = Fixture(
        requirements=[requirement("REQ-009", subjects=[{"PN": "LMP-0003"}], acceptance=[WEAR])],
        materials=[material("tst_alloy", "wrought")],
        capabilities=[
            capability(
                "tst_shop_a",
                "cnc",
                [approval("tst_alloy", status="forbidden", reason="TST: poor finish")],
                "outsourced",
            ),
            capability("tst_shop_b", "cnc", [approval("tst_alloy", operations=["machine"])], "outsourced"),
            capability("tst_shop_c", "cnc", [approval("tst_other", operations=["machine"])], "outsourced"),
        ],
        candidates=[
            candidate(
                "via_shop_a", [cpart(FIRST_PART, "tst_alloy", step("cnc", "tst_shop_a", "outsourced"))]
            ),
            candidate(
                "via_shop_b", [cpart(FIRST_PART, "tst_alloy", step("cnc", "tst_shop_b", "outsourced"))]
            ),
            candidate(
                "via_shop_c", [cpart(FIRST_PART, "tst_alloy", step("cnc", "tst_shop_c", "outsourced"))]
            ),
        ],
    )
    for name, value in override.items():
        setattr(fixture, name, value)
    return fixture


def test_a_rejected_shop_does_not_eliminate_the_shop_that_approves_the_same_alloy(lamp_arm: Path) -> None:
    """IR-065: two shops with the same operation and alloy; the approval is the named capability's own."""
    write_record(lamp_arm, machined())

    found = judgement(lamp_arm)

    assert entry(found, FIRST_PART, "via_shop_a").status is Status13.eliminated
    assert entry(found, FIRST_PART, "via_shop_b").status is Status13.final
    assert [e.outcome for e in results(entry(found, FIRST_PART, "via_shop_b"), "material_approval")] == [
        Outcome.pass_
    ]


def test_one_shops_approval_is_not_credited_to_another_shop(lamp_arm: Path) -> None:
    """IR-065: shop C lists another alloy, so the alloy that shop B approves is not approved for it."""
    write_record(lamp_arm, machined())

    [unknown] = results(entry(judgement(lamp_arm), FIRST_PART, "via_shop_c"), "material_approval")

    assert unknown.outcome is Outcome.unknown
    assert unknown.reason is not None
    assert "does not list tst_alloy" in unknown.reason


def test_a_capability_of_another_provider_is_not_credited(lamp_arm: Path) -> None:
    fixture = machined()
    fixture.candidates = [
        candidate("local_claim", [cpart(FIRST_PART, "tst_alloy", step("cnc", "tst_shop_b", "local"))])
    ]
    write_record(lamp_arm, fixture)

    [unknown] = results(entry(judgement(lamp_arm), FIRST_PART, "local_claim"), "capability")

    assert unknown.outcome is Outcome.unknown
    assert unknown.reason is not None
    assert "another provider's capability is never credited" in unknown.reason


def sheet_fixture(*, operations: list[str], thickness: dict[str, object] | None) -> Fixture:
    extra = {"thickness": thickness} if thickness is not None else {}
    sheet = approval("tst_sheet", operations=operations, extraction=known("TST extraction"), **extra)
    return Fixture(
        requirements=[requirement("REQ-009", subjects=[{"PN": "LMP-0003"}], acceptance=[WEAR])],
        materials=[material("tst_sheet", "sheet")],
        capabilities=[capability("tst_laser", "laser", [sheet])],
        candidates=[
            candidate("laser_cut", [cpart(FIRST_PART, "tst_sheet", step("laser", "tst_laser", "local"))])
        ],
    )


def approval_reason(lamp_arm: Path) -> str:
    [unknown] = results(entry(judgement(lamp_arm), FIRST_PART, "laser_cut"), "material_approval")
    assert unknown.outcome is Outcome.unknown
    assert unknown.reason is not None
    return unknown.reason


def test_an_engraving_approval_is_not_credited_for_cutting(lamp_arm: Path) -> None:
    """IR-065: the approval is for engraving; the step cuts."""
    write_record(lamp_arm, sheet_fixture(operations=["engrave"], thickness=known(quantity(3))))

    assert (
        "only for engrave, not cut: an approval for another operation is never credited"
        in approval_reason(lamp_arm)
    )


def test_a_cutting_approval_that_states_no_operation_is_not_known_to_cover_cutting(lamp_arm: Path) -> None:
    fixture = sheet_fixture(operations=["cut"], thickness=known(quantity(3)))
    del fixture.capabilities[0]["materials"][0]["operations"]
    write_record(lamp_arm, fixture)

    assert "states no operation scope" in approval_reason(lamp_arm)


def recorded_cut(lamp_arm: Path, thickness_mm: float) -> None:
    """The record's own route for the first part is the laser cut, on stock of the given thickness."""

    def change(data: dict[str, object]) -> None:
        data["intent"]["material_profile"] = "tst_sheet"  # type: ignore[index]
        data["intent"]["route"] = [  # type: ignore[index]
            {
                "id": "cut",
                "kind": "laser",
                "capability": "tst_laser",
                "setup": {"stock": {"thickness": known(quantity(thickness_mm))}},
            }
        ]

    set_part(lamp_arm, FIRST_PART, change)


def test_a_stock_thickness_outside_the_approved_range_is_not_credited(lamp_arm: Path) -> None:
    thickness = known({"lower": 1, "upper": 3, "units": "mm"})
    write_record(lamp_arm, sheet_fixture(operations=["cut"], thickness=thickness))
    recorded_cut(lamp_arm, 5)

    assert "the stock thickness 5 mm lies outside" in approval_reason(lamp_arm)


def test_a_stock_thickness_within_the_approved_range_is_not_a_gap(lamp_arm: Path) -> None:
    thickness = known({"lower": 1, "upper": 3, "units": "mm"})
    write_record(lamp_arm, sheet_fixture(operations=["cut"], thickness=thickness))
    recorded_cut(lamp_arm, 2)

    reason = approval_reason(lamp_arm)

    assert "thickness" not in reason
    assert "does not identify the coating" in reason


def test_a_candidate_on_another_route_states_no_stock_thickness(lamp_arm: Path) -> None:
    write_record(lamp_arm, sheet_fixture(operations=["cut"], thickness=known(quantity(3))))

    assert "the step states no stock thickness" in approval_reason(lamp_arm)


def test_an_approval_that_states_no_thickness_leaves_the_stock_unknown(lamp_arm: Path) -> None:
    write_record(lamp_arm, sheet_fixture(operations=["cut"], thickness=None))

    assert "states no thickness, so the stock it covers is unknown" in approval_reason(lamp_arm)


def requirement_fixture(required: dict[str, object], stated: dict[str, object]) -> Fixture:
    return Fixture(
        requirements=[requirement("REQ-001", subjects=[{"PN": FIRST_PART}], acceptance=[required])],
        materials=[material("tst_polymer_c")],
        capabilities=[capability("tst_printer", "fdm", [approval("tst_polymer_c", operations=["print"])])],
        candidates=[
            candidate(
                "printed",
                [cpart(FIRST_PART, "tst_polymer_c", step("fdm", "tst_printer", "local"))],
                evaluations=[evaluation("REQ-001", "pass", stated)],
            )
        ],
    )


def requirement_result(lamp_arm: Path) -> tuple[Outcome, str | None]:
    [result] = results(entry(judgement(lamp_arm), FIRST_PART, "printed"), "REQ-001")
    return result.outcome, result.reason


def test_a_result_of_another_dimension_state_does_not_meet_the_requirement(lamp_arm: Path) -> None:
    """IR-065: a pre-coat result offered for the assembled state."""
    required = criterion("clearance", ">=", 0.2, "mm", state="assembled")
    stated = criterion("clearance", ">=", 0.2, "mm", state="as_manufactured")
    write_record(lamp_arm, requirement_fixture(required, stated))

    outcome, reason = requirement_result(lamp_arm)

    assert outcome is Outcome.unknown
    assert reason is not None
    assert "the authored pass states clearance >= 0.2 mm, which is another criterion" in reason


def test_a_result_of_the_same_dimension_state_meets_the_requirement(lamp_arm: Path) -> None:
    required = criterion("clearance", ">=", 0.2, "mm", state="assembled")
    write_record(lamp_arm, requirement_fixture(required, required))

    assert requirement_result(lamp_arm)[0] is Outcome.pass_


def test_a_result_under_other_test_conditions_does_not_meet_the_requirement(lamp_arm: Path) -> None:
    required = criterion("wear_depth", "<=", 0.1, "mm", conditions="dry, 23 deg_C")
    stated = criterion("wear_depth", "<=", 0.1, "mm", conditions="wet, 60 deg_C")
    write_record(lamp_arm, requirement_fixture(required, stated))

    assert requirement_result(lamp_arm)[0] is Outcome.unknown


def test_a_result_states_the_same_limit_in_another_unit(lamp_arm: Path) -> None:
    stated = criterion("wear_depth", "<=", 0.0001, "m")
    write_record(lamp_arm, requirement_fixture(WEAR, stated))

    assert requirement_result(lamp_arm)[0] is Outcome.pass_


def test_an_authored_pass_at_a_non_strict_bound_does_not_satisfy_a_strict_requirement(lamp_arm: Path) -> None:
    """The vendor's authored pass states `>= 100`; a requirement of `> 100` is a different criterion, so the
    claim is never credited."""
    required = criterion("yield_strength", ">", 100, "MPa")
    stated = criterion("yield_strength", ">=", 100, "MPa")
    write_record(lamp_arm, requirement_fixture(required, stated))

    outcome, reason = requirement_result(lamp_arm)

    assert outcome is Outcome.unknown
    assert reason is not None
    assert "yield_strength >= 100 MPa, which is another criterion" in reason
    assert entry(judgement(lamp_arm), FIRST_PART, "printed").status is Status13.conditional
