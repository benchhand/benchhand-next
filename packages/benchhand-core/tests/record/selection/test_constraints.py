# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Hard constraints and requirements (spec 013 FR-007), on synthetic TST records over the lamp-arm record.

Ported from the prototype's `test_selection.py`: `a_candidate_step_without_a_capability_is_conditional_never_a_crash`,
`a_missing_evaluation_keeps_an_alternative_conditional`, `a_laser_approval_without_extraction_is_not_assumed`
and `candidates_for_different_parts_are_separate_decisions`. The prototype's cases run on a computed result
and a ranking; these run on the same constraint through the typed record and the contract's statuses."""

from __future__ import annotations

from pathlib import Path

import pytest
from benchhand_contracts.models.record.selection_assessment_schema import Outcome, Status13

from .support import (
    DESIGN,
    FIRST_PART,
    SECOND_PART,
    Fixture,
    Judgement,
    approval,
    candidate,
    capability,
    cpart,
    criterion,
    edit_yaml,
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


def printed_cover(**override: object) -> Fixture:
    """One mandatory requirement on the first part, and a printed candidate that meets it with an authored pass."""
    fixture = Fixture(
        requirements=[requirement("REQ-001", subjects=[{"PN": FIRST_PART}], acceptance=[WEAR])],
        materials=[material("tst_polymer_c")],
        capabilities=[capability("tst_printer", "fdm", [approval("tst_polymer_c", operations=["print"])])],
        candidates=[
            candidate(
                "printed_cover",
                [cpart(FIRST_PART, "tst_polymer_c", step("fdm", "tst_printer", "local"))],
                evaluations=[evaluation("REQ-001", "pass", WEAR)],
            )
        ],
    )
    for name, value in override.items():
        setattr(fixture, name, value)
    return fixture


def outcomes(found: Judgement, ident: str, constraint: str) -> list[Outcome]:
    return [e.outcome for e in results(entry(found, FIRST_PART, ident), constraint)]


def test_a_candidate_that_meets_every_constraint_and_requirement_is_final(lamp_arm: Path) -> None:
    write_record(lamp_arm, printed_cover())

    found = judgement(lamp_arm)

    printed = entry(found, FIRST_PART, "printed_cover")
    assert printed.status is Status13.final
    assert {e.subject.id for e in printed.evaluations} == {
        "material_form",
        "capability",
        "material_approval",
        "REQ-001",
    }
    assert all(e.outcome is Outcome.pass_ for e in printed.evaluations)


def test_a_candidate_step_without_a_capability_is_conditional_never_a_crash(lamp_arm: Path) -> None:
    """A step that records no capability reads as capability unknown: the candidate stays conditional and the
    assessment still runs."""
    fixture = printed_cover(
        candidates=[
            candidate(
                "printed_cover",
                [cpart(FIRST_PART, "tst_polymer_c", step("fdm"))],
                evaluations=[evaluation("REQ-001", "pass", WEAR)],
            )
        ]
    )
    write_record(lamp_arm, fixture)

    found = judgement(lamp_arm)

    printed = entry(found, FIRST_PART, "printed_cover")
    assert printed.status is Status13.conditional
    [unknown] = results(printed, "capability")
    assert unknown.outcome is Outcome.unknown
    assert unknown.reason is not None
    assert "no capability profile" in unknown.reason
    assert results(printed, "material_approval") == []


def test_a_missing_evaluation_keeps_an_alternative_conditional(lamp_arm: Path) -> None:
    fixture = printed_cover()
    fixture.candidates[0]["evaluations"] = []
    write_record(lamp_arm, fixture)

    found = judgement(lamp_arm)

    printed = entry(found, FIRST_PART, "printed_cover")
    assert printed.status is Status13.conditional
    [unknown] = results(printed, "REQ-001")
    assert unknown.outcome is Outcome.unknown
    assert unknown.reason is not None
    assert "no evaluation states wear_depth <= 0.1 mm" in unknown.reason


def test_an_authored_fail_eliminates_the_candidate(lamp_arm: Path) -> None:
    fixture = printed_cover()
    fixture.candidates[0]["evaluations"] = [evaluation("REQ-001", "fail", WEAR)]
    write_record(lamp_arm, fixture)

    found = judgement(lamp_arm)

    assert entry(found, FIRST_PART, "printed_cover").status is Status13.eliminated


def test_a_requirement_that_is_not_mandatory_never_eliminates_or_holds_a_candidate_back(
    lamp_arm: Path,
) -> None:
    fixture = printed_cover()
    fixture.requirements = [
        requirement("REQ-001", priority="should", subjects=[{"PN": FIRST_PART}], acceptance=[WEAR])
    ]
    fixture.candidates[0]["evaluations"] = [evaluation("REQ-001", "fail", WEAR)]
    write_record(lamp_arm, fixture)

    found = judgement(lamp_arm)

    printed = entry(found, FIRST_PART, "printed_cover")
    assert printed.status is Status13.final
    assert outcomes(found, "printed_cover", "REQ-001") == [Outcome.fail]


def test_a_laser_approval_without_extraction_is_not_assumed(lamp_arm: Path) -> None:
    """The prototype's sheet case. Here the sheet candidate is also checked for its stock thickness and coating
    (IR-065), so each gap is named, and the missing extraction is one of them."""
    sheet = approval("tst_sheet", operations=["cut"], thickness=known_thickness(3))
    fixture = printed_cover(
        materials=[material("tst_sheet", "sheet")],
        capabilities=[capability("tst_laser", "laser", [sheet])],
        candidates=[
            candidate("sheet_cover", [cpart(FIRST_PART, "tst_sheet", step("laser", "tst_laser", "local"))])
        ],
    )
    fixture.requirements = [requirement("REQ-009", subjects=[{"PN": SECOND_PART}], acceptance=[WEAR])]
    write_record(lamp_arm, fixture)

    found = judgement(lamp_arm)

    sheet_cover = entry(found, FIRST_PART, "sheet_cover")
    assert sheet_cover.status is Status13.conditional
    [unknown] = results(sheet_cover, "material_approval")
    assert unknown.reason is not None
    assert "does not record the extraction approved for it" in unknown.reason


def known_thickness(value: float) -> dict[str, object]:
    return known(quantity(value))


def test_a_cutting_step_whose_approval_states_a_coating_is_unknown(lamp_arm: Path) -> None:
    """STUB(bhn-h0b4.speckit.implement.2): the record can't state a stock's coating, so a cutting approval that names
    a coating is never a pass, even when everything else about it covers the step."""
    sheet = approval(
        "tst_sheet",
        operations=["cut"],
        thickness=known_thickness(3),
        coating=known("none"),
        extraction=known("TST extraction"),
    )
    fixture = printed_cover(
        materials=[material("tst_sheet", "sheet")],
        capabilities=[capability("tst_laser", "laser", [sheet])],
        candidates=[
            candidate("sheet_cover", [cpart(FIRST_PART, "tst_sheet", step("laser", "tst_laser", "local"))])
        ],
    )
    fixture.requirements = [requirement("REQ-009", subjects=[{"PN": SECOND_PART}], acceptance=[WEAR])]
    write_record(lamp_arm, fixture)
    set_part(lamp_arm, FIRST_PART, lambda data: None)

    found = judgement(lamp_arm)

    [unknown] = results(entry(found, FIRST_PART, "sheet_cover"), "material_approval")
    assert unknown.outcome is Outcome.unknown
    assert unknown.reason is not None
    assert "states no stock coating" in unknown.reason


def test_a_forbidden_material_eliminates_the_candidate(lamp_arm: Path) -> None:
    fixture = printed_cover(
        capabilities=[
            capability(
                "tst_printer", "fdm", [approval("tst_polymer_c", status="forbidden", reason="TST: it warps")]
            )
        ]
    )
    write_record(lamp_arm, fixture)

    found = judgement(lamp_arm)

    printed = entry(found, FIRST_PART, "printed_cover")
    assert printed.status is Status13.eliminated
    assert [e.outcome for e in results(printed, "material_approval")] == [Outcome.fail]


def test_a_capability_of_another_process_eliminates_the_candidate(lamp_arm: Path) -> None:
    fixture = printed_cover(capabilities=[capability("tst_printer", "resin", [approval("tst_polymer_c")])])
    write_record(lamp_arm, fixture)

    assert outcomes(judgement(lamp_arm), "printed_cover", "capability") == [Outcome.fail]


def test_a_template_is_never_a_capability(lamp_arm: Path) -> None:
    template = capability("tst_printer", "fdm", [approval("tst_polymer_c")]) | {
        "template": True,
        "guidance": ["TST"],
    }
    write_record(lamp_arm, printed_cover(capabilities=[template]))

    assert outcomes(judgement(lamp_arm), "printed_cover", "capability") == [Outcome.unknown]


def test_a_route_kind_with_no_check_contract_is_unknown_never_a_pass(lamp_arm: Path) -> None:
    fixture = printed_cover(
        candidates=[
            candidate("odd_cover", [cpart(FIRST_PART, "tst_polymer_c", step("telekinesis", "tst_printer"))])
        ]
    )
    write_record(lamp_arm, fixture)

    found = judgement(lamp_arm)

    assert entry(found, FIRST_PART, "odd_cover").status is Status13.conditional
    assert outcomes(found, "odd_cover", "process_coverage") == [Outcome.unknown]


def test_a_printed_material_profile_does_not_describe_stock(lamp_arm: Path) -> None:
    fixture = printed_cover(
        candidates=[
            candidate("machined_cover", [cpart(FIRST_PART, "tst_polymer_c", step("cnc", "tst_mill"))])
        ],
        capabilities=[capability("tst_mill", "cnc", [approval("tst_polymer_c", operations=["machine"])])],
    )
    write_record(lamp_arm, fixture)

    assert outcomes(judgement(lamp_arm), "machined_cover", "material_form") == [Outcome.unknown]


@pytest.mark.parametrize(
    "equipment, expected",
    [(["tst_printer"], Outcome.pass_), (["tst_other"], Outcome.unknown)],
)
def test_local_equipment_the_use_case_does_not_list_is_not_assumed(
    lamp_arm: Path, equipment: list[str], expected: Outcome
) -> None:
    write_record(lamp_arm, printed_cover())
    edit_yaml(
        lamp_arm / DESIGN / "product.yaml",
        lambda data: data["use_case"]["capability"].update(equipment=equipment),
    )

    assert outcomes(judgement(lamp_arm), "printed_cover", "capability") == [expected]


def test_candidates_for_different_parts_are_separate_decisions(lamp_arm: Path) -> None:
    fixture = printed_cover()
    fixture.requirements = [
        requirement("REQ-001", subjects=[{"PN": FIRST_PART}], acceptance=[WEAR]),
        requirement("REQ-002", subjects=[{"PN": SECOND_PART}], acceptance=[WEAR]),
    ]
    fixture.candidates.append(
        candidate(
            "printed_cover_two",
            [cpart(SECOND_PART, "tst_polymer_c", step("fdm", "tst_printer", "local"))],
            evaluations=[evaluation("REQ-002", "pass", WEAR)],
        )
    )
    write_record(lamp_arm, fixture)

    found = judgement(lamp_arm)

    assert [d.part for d in found.decisions] == [FIRST_PART, SECOND_PART]
    assert [c.id for c in found.decisions[0].candidates] == ["printed_cover"]
    assert [c.id for c in found.decisions[1].candidates] == ["printed_cover_two"]
    assert [
        e.subject.id
        for e in entry(found, FIRST_PART, "printed_cover").evaluations
        if e.subject.kind.value == "requirement"
    ] == ["REQ-001"]
    assert found.decisions[1].recommendation.primary == "printed_cover_two"


def two_part_fixture() -> Fixture:
    fixture = printed_cover()
    fixture.candidates = [
        candidate(
            "printed_cover",
            [
                cpart(FIRST_PART, "tst_polymer_c", step("fdm", "tst_printer", "local")),
                cpart(SECOND_PART, "tst_polymer_c", step("fdm", "tst_printer", "local")),
            ],
            evaluations=[evaluation("REQ-001", "pass", WEAR)],
        )
    ]
    return fixture


def requirement_parts(lamp_arm: Path) -> list[str]:
    found = judgement(lamp_arm)
    return [d.part for d in found.decisions if results(entry(found, d.part, "printed_cover"), "REQ-001")]


def test_a_requirement_on_the_product_is_on_every_part_of_the_candidate(lamp_arm: Path) -> None:
    fixture = two_part_fixture()
    fixture.requirements = [requirement("REQ-001", acceptance=[WEAR])]
    write_record(lamp_arm, fixture)

    assert requirement_parts(lamp_arm) == [FIRST_PART, SECOND_PART]


def test_a_requirement_is_only_on_the_parts_its_subject_names(lamp_arm: Path) -> None:
    write_record(lamp_arm, two_part_fixture())

    assert requirement_parts(lamp_arm) == [FIRST_PART]


def test_a_requirement_a_part_intent_names_is_on_that_part(lamp_arm: Path) -> None:
    fixture = two_part_fixture()
    fixture.requirements = [requirement("REQ-001", subjects=[{"PN": FIRST_PART}], acceptance=[WEAR])]
    write_record(lamp_arm, fixture)
    set_part(
        lamp_arm,
        SECOND_PART,
        lambda data: data["intent"].update(
            functions=[{"function": "structural", "requirements": ["REQ-001"]}]
        ),
    )

    assert requirement_parts(lamp_arm) == [FIRST_PART, SECOND_PART]


def test_a_reference_that_names_no_occurrence_is_a_finding_of_the_judgement(lamp_arm: Path) -> None:
    fixture = printed_cover()
    fixture.requirements = [
        requirement("REQ-001", subjects=[{"PN": FIRST_PART, "occurrence": "@gone"}], acceptance=[WEAR])
    ]
    write_record(lamp_arm, fixture)

    [finding] = judgement(lamp_arm).findings

    assert finding.code == "selection.occurrence_unresolved"
    assert finding.subject == "@gone"
