# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The route families (spec 013 FR-017, FR-066): one closed constant, a family per route kind, `hybrid` for a
candidate whose parts differ, and the families not yet considered when no candidate is feasible.

Ported from the prototype's `test_selection.py`: `no_feasible_candidate_names_the_route_families_not_yet_considered`
and the family assertions of `machined_purchased_and_hybrid_alternatives_replace_a_printed_shaft` and
`a_sheet_frame_replaces_a_printed_frame_that_is_not_stiff_enough`. The prototype names its `formed` family too, and
a finding; the contract's list is closed at five and carries the families in the recommendation."""

from __future__ import annotations

from pathlib import Path

import pytest
from benchhand_contracts.models.record.selection_assessment_schema import RouteFamily, Status13
from benchhand_core.record.selection.rules.families import (
    FAMILY_OF_KIND,
    ROUTE_FAMILIES,
    candidate_families,
    not_considered,
)

from .support import (
    FIRST_PART,
    SECOND_PART,
    Fixture,
    approval,
    candidate,
    capability,
    cpart,
    criterion,
    decision,
    entry,
    evaluation,
    grade_material,
    judgement,
    material,
    prop,
    quantity,
    requirement,
    rules_context,
    step,
    write_record,
)

STIFFNESS = criterion("youngs_modulus", ">=", 50, "GPa")
WEAR = criterion("wear_depth", "<=", 0.1, "mm")


def frame_options() -> Fixture:
    """The prototype's `plate_frame_options` in small: a printed frame too flexible for the stiffness requirement,
    a machined frame and a sheet frame that meet it."""
    stiff = [prop("youngs_modulus", quantity(190, "GPa"))]
    return Fixture(
        requirements=[requirement("REQ-001", subjects=[{"PN": FIRST_PART}], acceptance=[STIFFNESS])],
        materials=[
            grade_material("tst_polymer_p", properties=[prop("youngs_modulus", quantity(2, "GPa"))]),
            grade_material("tst_sheet_q", "sheet", stiff),
            grade_material("tst_bar_r", "wrought", stiff),
        ],
        capabilities=[
            capability("tst_printer", "fdm", [approval("tst_polymer_p", operations=["print"])]),
            capability("tst_brake", "sheet_forming", [approval("tst_sheet_q", operations=["form"])]),
            capability("tst_mill", "cnc", [approval("tst_bar_r", operations=["machine"])], "outsourced"),
        ],
        candidates=[
            candidate(
                "printed_frame", [cpart(FIRST_PART, "tst_polymer_p", step("fdm", "tst_printer", "local"))]
            ),
            candidate(
                "sheet_frame", [cpart(FIRST_PART, "tst_sheet_q", step("sheet_forming", "tst_brake", "local"))]
            ),
            candidate(
                "machined_frame", [cpart(FIRST_PART, "tst_bar_r", step("cnc", "tst_mill", "outsourced"))]
            ),
        ],
    )


def only(fixture: Fixture, *ids: str) -> Fixture:
    fixture.candidates = [c for c in fixture.candidates if c["id"] in ids]
    return fixture


def families_of(lamp_arm: Path) -> dict[str, set[str]]:
    return {c.id: {f.value for f in candidate_families(c)} for c in rules_context(lamp_arm).candidates}


def test_the_route_families_are_one_closed_constant_that_holds_the_contracts_list() -> None:
    assert [family.value for family in ROUTE_FAMILIES] == [
        "additive",
        "hybrid",
        "machined",
        "purchased",
        "sheet",
    ]
    assert set(ROUTE_FAMILIES) == set(RouteFamily)
    assert set(FAMILY_OF_KIND.values()) <= set(ROUTE_FAMILIES) - {RouteFamily.hybrid}


def test_no_feasible_candidate_names_the_route_families_not_yet_considered(lamp_arm: Path) -> None:
    write_record(lamp_arm, only(frame_options(), "printed_frame"))

    found = decision(judgement(lamp_arm), FIRST_PART)

    assert entry(judgement(lamp_arm), FIRST_PART, "printed_frame").status is Status13.eliminated
    assert found.recommendation.primary is None
    assert found.recommendation.families_not_considered == [
        RouteFamily.hybrid,
        RouteFamily.machined,
        RouteFamily.purchased,
        RouteFamily.sheet,
    ]
    assert set(found.recommendation.families_not_considered) <= set(ROUTE_FAMILIES)


def test_a_conditional_candidate_leaves_the_families_open_and_a_feasible_one_closes_them(
    lamp_arm: Path,
) -> None:
    conditional = only(frame_options(), "sheet_frame")
    conditional.candidates[0]["parts"][0]["route"][0]["capability"] = {
        "status": "unknown",
        "reason": "TST: no capability",
    }
    write_record(lamp_arm, conditional)
    assert decision(judgement(lamp_arm), FIRST_PART).recommendation.families_not_considered == [
        RouteFamily.additive,
        RouteFamily.hybrid,
        RouteFamily.machined,
        RouteFamily.purchased,
    ]

    write_record(lamp_arm, frame_options())
    found = decision(judgement(lamp_arm), FIRST_PART)

    assert [c.status for c in found.candidates] == [Status13.final, Status13.eliminated, Status13.final]
    assert found.recommendation.families_not_considered == []


def test_a_sheet_candidate_is_one_family(lamp_arm: Path) -> None:
    write_record(lamp_arm, frame_options())

    assert families_of(lamp_arm) == {
        "printed_frame": {"additive"},
        "sheet_frame": {"sheet"},
        "machined_frame": {"machined"},
    }


def shaft_options() -> Fixture:
    """The prototype's `wear_shaft_options` in small: a machined shaft in a printed hub, and a purchased pin in
    that hub."""
    return Fixture(
        requirements=[requirement("REQ-001", subjects=[{"PN": FIRST_PART}], acceptance=[WEAR])],
        materials=[
            material("tst_polymer_m"),
            material("tst_alloy_o", "wrought"),
            material("tst_steel_n", "purchased"),
        ],
        capabilities=[
            capability("tst_printer", "fdm", [approval("tst_polymer_m", operations=["print"])]),
            capability("tst_mill", "cnc", [approval("tst_alloy_o", operations=["machine"])], "outsourced"),
        ],
        candidates=[
            candidate(
                "machined_shaft",
                [
                    cpart(FIRST_PART, "tst_alloy_o", step("cnc", "tst_mill", "outsourced")),
                    cpart(SECOND_PART, "tst_polymer_m", step("fdm", "tst_printer", "local")),
                ],
                evaluations=[evaluation("REQ-001", "pass", WEAR)],
            ),
            candidate(
                "hybrid_pin",
                [
                    cpart(FIRST_PART, "tst_steel_n", step("purchased")),
                    cpart(SECOND_PART, "tst_polymer_m", step("fdm", "tst_printer", "local")),
                ],
                evaluations=[evaluation("REQ-001", "pass", WEAR)],
            ),
            candidate(
                "printed_shaft",
                [
                    cpart(FIRST_PART, "tst_polymer_m", step("fdm", "tst_printer", "local")),
                    cpart(SECOND_PART, "tst_polymer_m", step("fdm", "tst_printer", "local")),
                ],
                evaluations=[evaluation("REQ-001", "pass", WEAR)],
            ),
        ],
    )


def test_a_candidate_whose_parts_differ_is_also_hybrid(lamp_arm: Path) -> None:
    write_record(lamp_arm, shaft_options())

    assert families_of(lamp_arm) == {
        "machined_shaft": {"additive", "hybrid", "machined"},
        "hybrid_pin": {"additive", "hybrid", "purchased"},
        "printed_shaft": {"additive"},
    }


@pytest.mark.parametrize(
    "kind, capability_process",
    [("casting", "casting"), ("moulding", "moulding")],
)
def test_a_route_kind_that_belongs_to_no_family_names_none(
    lamp_arm: Path, kind: str, capability_process: str
) -> None:
    fixture = Fixture(
        requirements=[requirement("REQ-001", subjects=[{"PN": FIRST_PART}], acceptance=[WEAR])],
        materials=[material("tst_alloy_o", "cast"), material("tst_polymer_m")],
        capabilities=[capability("tst_foundry", capability_process, [approval("tst_alloy_o")], "outsourced")],
        candidates=[
            candidate("cast", [cpart(FIRST_PART, "tst_alloy_o", step(kind, "tst_foundry", "outsourced"))]),
            candidate(
                "cast_and_printed",
                [
                    cpart(FIRST_PART, "tst_alloy_o", step(kind, "tst_foundry", "outsourced")),
                    cpart(SECOND_PART, "tst_polymer_m", step("fdm", "tst_printer", "local")),
                ],
            ),
        ],
    )
    write_record(lamp_arm, fixture)

    assert families_of(lamp_arm) == {"cast": set(), "cast_and_printed": {"additive", "hybrid"}}


def test_the_families_not_considered_are_those_no_candidate_covers() -> None:
    assert not_considered([]) == list(ROUTE_FAMILIES)
