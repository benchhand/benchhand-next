# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Proposed candidates (spec 013 FR-011; IR-066): a part the candidate introduces, with no part record yet, is judged
on its own declared evidence and is never reported as a missing part record."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from benchhand_contracts.models.record.selection_assessment_schema import Outcome, Status13

from .support import (
    FIRST_PART,
    SECOND_PART,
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
    requirement,
    results,
    step,
    write_record,
)

NEW_PART = "LMP-0099"
RATING = criterion("rated_load", ">=", 50, "N")
NOT_APPLICABLE = {"status": "not_applicable", "reason": "a catalogue part has no material profile of its own"}


def proposed(sourcing: str, **extra: Any) -> dict[str, Any]:
    return {"title": "TST new part", "sourcing": sourcing, "reason": "the candidate needs it"} | extra


def catalogue_bearing() -> dict[str, Any]:
    """A proposed catalogue part: its route is the purchase, whose criteria identify the item."""
    purchase = {
        "identity": known("TST maker 1234"),
        "specification": known("TST bearing grade"),
        "ratings": known("TST rated 80 N"),
    }
    return cpart(
        NEW_PART,
        NOT_APPLICABLE,
        {"kind": "purchased", "capability": NOT_APPLICABLE, "purchase": purchase},
        proposed=proposed("catalogue"),
    )


def bearing_fixture(**override: Any) -> Fixture:
    fixture = Fixture(
        requirements=[requirement("REQ-001", subjects=[{"PN": NEW_PART}], acceptance=[RATING])],
        materials=[],
        capabilities=[],
        candidates=[
            candidate(
                "bought_bearing", [catalogue_bearing()], evaluations=[evaluation("REQ-001", "pass", RATING)]
            )
        ],
    )
    for name, value in override.items():
        setattr(fixture, name, value)
    return fixture


def test_a_proposed_catalogue_candidate_is_judged_on_its_own_evidence_and_not_reported_missing(
    lamp_arm: Path,
) -> None:
    """IR-066: LMP-0099 has no part record, and the candidate says why."""
    write_record(lamp_arm, bearing_fixture())

    found = judgement(lamp_arm)

    bearing = entry(found, NEW_PART, "bought_bearing")
    assert bearing.status is Status13.final
    [part] = results(bearing, "part")
    assert part.outcome is Outcome.not_applicable
    assert part.reason is not None
    assert "proposed by the candidate, with no part record" in part.reason
    assert [e.outcome for e in results(bearing, "REQ-001")] == [Outcome.pass_]
    assert found.decisions[0].recommendation.primary == "bought_bearing"


def test_a_part_with_no_record_that_the_candidate_does_not_propose_is_reported_missing(
    lamp_arm: Path,
) -> None:
    unproposed = catalogue_bearing()
    del unproposed["proposed"]
    fixture = bearing_fixture(candidates=[candidate("bought_bearing", [unproposed])])
    write_record(lamp_arm, fixture)

    bearing = entry(judgement(lamp_arm), NEW_PART, "bought_bearing")

    [part] = results(bearing, "part")
    assert part.outcome is Outcome.unknown
    assert part.reason == f"{NEW_PART} has no design/parts/{NEW_PART}/part.yaml"
    assert bearing.status is Status13.conditional


def test_a_part_the_candidate_proposes_and_the_record_declares_is_unknown(lamp_arm: Path) -> None:
    declared = cpart(
        FIRST_PART, NOT_APPLICABLE, catalogue_bearing()["route"][0], proposed=proposed("catalogue")
    )
    fixture = bearing_fixture(candidates=[candidate("bought_bearing", [declared])])
    write_record(lamp_arm, fixture)

    [part] = results(entry(judgement(lamp_arm), FIRST_PART, "bought_bearing"), "part")

    assert part.outcome is Outcome.unknown
    assert part.reason is not None
    assert "already declares it" in part.reason


def test_a_proposed_part_is_judged_by_its_own_route_and_capability(lamp_arm: Path) -> None:
    made = cpart(NEW_PART, "tst_polymer_c", step("fdm", "tst_printer", "local"), proposed=proposed("make"))
    fixture = bearing_fixture(
        materials=[material("tst_polymer_c")],
        capabilities=[
            capability("tst_printer", "fdm", [approval("tst_polymer_c", status="forbidden", reason="TST")])
        ],
        candidates=[candidate("printed_part", [made], evaluations=[evaluation("REQ-001", "pass", RATING)])],
    )
    write_record(lamp_arm, fixture)

    printed = entry(judgement(lamp_arm), NEW_PART, "printed_part")

    assert printed.status is Status13.eliminated
    assert [e.outcome for e in results(printed, "material_approval")] == [Outcome.fail]


def test_a_proposed_part_meets_the_requirements_its_declared_functions_name(lamp_arm: Path) -> None:
    """REQ-002 is on the second part, but the proposed part declares a function that serves it."""
    functions = [{"function": "structural", "requirements": ["REQ-002"]}]
    new_part = catalogue_bearing() | {"proposed": proposed("catalogue", functions=functions)}
    fixture = bearing_fixture(candidates=[candidate("bought_bearing", [new_part])])
    fixture.requirements = [requirement("REQ-002", subjects=[{"PN": SECOND_PART}], acceptance=[RATING])]
    write_record(lamp_arm, fixture)

    bearing = entry(judgement(lamp_arm), NEW_PART, "bought_bearing")

    [unknown] = results(bearing, "REQ-002")
    assert unknown.outcome is Outcome.unknown
    assert bearing.status is Status13.conditional
