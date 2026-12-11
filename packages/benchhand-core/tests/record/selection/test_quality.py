# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Value quality (spec 013 FR-015; IR-069): a criterion on a material property is computed from the candidate's
material profile. A typical value never passes a production requirement, family guidance never passes, a value
tested at another temperature is never used at the operating one, and an authored pass never overrides a computed
failure or a computed unknown.

Ported from the prototype's `test_selection.py`: `a_qualified_polymer_is_the_final_primary`,
`a_room_temperature_value_does_not_pass_at_the_operating_temperature`, `family_guidance_never_passes_a_requirement`,
`a_sourced_heat_criterion_eliminates_the_printable_route`, `typical_values_cannot_pass_production_service` and
`authored_passes_do_not_override_computed_failures_or_weaker_criteria`. The prototype's findings
(`selection.evaluation_conflict`, `selection.evaluation_mismatch`) are not in the contract: the outcomes carry it."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from benchhand_contracts.models.record.selection_assessment_schema import (
    Outcome,
    SelectionCandidate,
    Status13,
)
from benchhand_core.record.evidence.scope import ScopeTable
from benchhand_core.record.selection.rules import quality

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
    grade_material,
    judgement,
    material,
    prop,
    quantity,
    requirement,
    results,
    set_use_case,
    step,
    write_record,
)

STRENGTH = criterion("yield_strength", ">=", 15, "MPa")
HEAT = criterion("max_service_temperature", ">=", 50, "deg_C")


def printed_strength(xy: float, z: float, **extra: Any) -> list[dict[str, Any]]:
    """A printed property in both stated orientations."""
    return [
        prop("yield_strength", quantity(xy, "MPa"), orientation="XY", **extra),
        prop("yield_strength", quantity(z, "MPa"), orientation="Z", **extra),
    ]


def assessed(
    lamp_arm: Path,
    profile: dict[str, Any],
    criteria: list[dict[str, Any]],
    *,
    service: str | None = None,
    temperature: tuple[float, float] | None = None,
) -> SelectionCandidate:
    """One printed candidate on the first part, with one mandatory requirement per criterion."""
    fixture = Fixture(
        requirements=[
            requirement(f"REQ-00{number}", subjects=[{"PN": FIRST_PART}], acceptance=[crit])
            for number, crit in enumerate(criteria, start=1)
        ],
        materials=[profile],
        capabilities=[capability("tst_printer", "fdm", [approval(profile["id"], operations=["print"])])],
        candidates=[
            candidate("printed", [cpart(FIRST_PART, profile["id"], step("fdm", "tst_printer", "local"))])
        ],
    )
    write_record(lamp_arm, fixture)
    set_use_case(lamp_arm, service_class=service, temperature=temperature)
    return entry(judgement(lamp_arm), FIRST_PART, "printed")


def outcome_of(found: SelectionCandidate, ident: str = "REQ-001") -> tuple[Outcome, str]:
    [result] = results(found, ident)
    return result.outcome, result.reason or ""


def test_a_qualified_polymer_is_the_final_primary(lamp_arm: Path) -> None:
    profile = grade_material(
        "tst_polymer_c",
        properties=[
            *printed_strength(40, 26.667),
            prop("max_service_temperature", quantity(60, "deg_C"), temperature=None, orientation="XY"),
        ],
    )

    found = assessed(lamp_arm, profile, [STRENGTH, HEAT], temperature=(15, 35))

    assert [e.outcome for e in found.evaluations if e.subject.id.startswith("REQ")] == [Outcome.pass_] * 2
    assert found.status is Status13.final
    [strength] = results(found, "REQ-001")
    assert strength.value is not None
    assert strength.value.root.value == 40  # type: ignore[union-attr]  # the first recorded variant (XY)
    assert strength.source is not None
    assert strength.uncertainty is not None
    assert "supplier_typical value from a grade profile" in strength.uncertainty


@pytest.mark.parametrize(
    "tested, expected",
    [
        ((23, 23), Outcome.unknown),
        ((30, 60), Outcome.unknown),
        ((0, 60), Outcome.pass_),
        ((15, 35), Outcome.pass_),
    ],
)
def test_a_room_temperature_value_does_not_pass_at_the_operating_temperature(
    lamp_arm: Path, tested: tuple[float, float], expected: Outcome
) -> None:
    profile = grade_material(
        "tst_polymer_c",
        properties=[prop("yield_strength", quantity(40, "MPa"), temperature=tested, orientation="XY")],
    )

    found = assessed(lamp_arm, profile, [STRENGTH], temperature=(15, 35))

    outcome, reason = outcome_of(found)
    assert outcome is expected
    if expected is Outcome.unknown:
        assert "15..35 deg_C requested" in reason
        assert found.status is Status13.conditional


def test_an_unknown_operating_temperature_leaves_the_tested_temperature_governing(lamp_arm: Path) -> None:
    profile = grade_material(
        "tst_polymer_c",
        properties=[prop("yield_strength", quantity(40, "MPa"), temperature=(23, 23), orientation="XY")],
    )

    found = assessed(lamp_arm, profile, [STRENGTH])

    [strength] = results(found, "REQ-001")
    assert strength.outcome is Outcome.pass_
    assert strength.uncertainty is not None
    assert "the operating temperature is unknown" in strength.uncertainty


@pytest.mark.parametrize(
    "level, value, expected, said",
    [
        ("family", 40, Outcome.unknown, "family guidance"),
        ("grade", 40, Outcome.pass_, ""),
        ("family", 10, Outcome.fail, ""),
    ],
)
def test_family_guidance_never_passes_a_requirement(
    lamp_arm: Path, level: str, value: float, expected: Outcome, said: str
) -> None:
    props = [prop("yield_strength", quantity(value, "MPa"), orientation="XY")]
    profile = (
        grade_material("tst_polymer_c", properties=props)
        if level == "grade"
        else material("tst_polymer_c") | {"properties": props}
    )

    found = assessed(lamp_arm, profile, [STRENGTH])

    outcome, reason = outcome_of(found)
    assert outcome is expected
    assert said in reason


def test_a_sourced_heat_criterion_eliminates_the_printable_route(lamp_arm: Path) -> None:
    profile = grade_material(
        "tst_polymer_a",
        properties=[
            prop("max_service_temperature", quantity(65, "deg_C"), temperature=None, orientation="XY")
        ],
    )

    found = assessed(lamp_arm, profile, [criterion("max_service_temperature", ">=", 95, "deg_C")])

    assert found.status is Status13.eliminated
    [heat] = results(found, "REQ-001")
    assert heat.outcome is Outcome.fail
    assert heat.value is not None
    assert heat.source is not None
    assert all(e.outcome is Outcome.pass_ for e in results(found, "capability"))
    assert all(e.outcome is Outcome.pass_ for e in results(found, "material_approval"))


@pytest.mark.parametrize(
    "service, basis, expected, said",
    [
        ("production", "supplier_typical", Outcome.unknown, "needs a justified design allowable"),
        ("safety_critical", "supplier_typical", Outcome.unknown, "needs a justified design allowable"),
        ("production", "allowable", Outcome.pass_, ""),
        ("working_prototype", "supplier_typical", Outcome.pass_, ""),
        (None, "supplier_typical", Outcome.pass_, ""),
    ],
)
def test_typical_values_cannot_pass_production_service(
    lamp_arm: Path, service: str | None, basis: str, expected: Outcome, said: str
) -> None:
    profile = grade_material(
        "tst_alloy_i",
        "wrought",
        [prop("yield_strength", quantity(300, "MPa"), basis=basis)],
        typical_not_allowable=basis != "allowable",
    )
    fixture_criterion = criterion("yield_strength", ">=", 100, "MPa")
    write_record(
        lamp_arm,
        Fixture(
            requirements=[
                requirement("REQ-001", subjects=[{"PN": FIRST_PART}], acceptance=[fixture_criterion])
            ],
            materials=[profile],
            capabilities=[
                capability("tst_mill", "cnc", [approval("tst_alloy_i", operations=["machine"])], "outsourced")
            ],
            candidates=[
                candidate(
                    "machined", [cpart(FIRST_PART, "tst_alloy_i", step("cnc", "tst_mill", "outsourced"))]
                )
            ],
        ),
    )
    set_use_case(lamp_arm, service_class=service)

    outcome, reason = outcome_of(entry(judgement(lamp_arm), FIRST_PART, "machined"))

    assert outcome is expected
    assert said in reason


def test_a_refused_service_class_table_asks_for_the_allowable_of_a_known_class(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The table gives no policy then, so the profile is held to the stricter reading, as every obligation is."""
    monkeypatch.setattr(quality, "shipped", lambda: ScopeTable(None))
    profile = grade_material("tst_alloy_i", "wrought", [prop("yield_strength", quantity(300, "MPa"))])
    write_record(
        lamp_arm,
        Fixture(
            requirements=[
                requirement(
                    "REQ-001",
                    subjects=[{"PN": FIRST_PART}],
                    acceptance=[criterion("yield_strength", ">=", 100, "MPa")],
                )
            ],
            materials=[profile],
            capabilities=[
                capability("tst_mill", "cnc", [approval("tst_alloy_i", operations=["machine"])], "outsourced")
            ],
            candidates=[
                candidate(
                    "machined", [cpart(FIRST_PART, "tst_alloy_i", step("cnc", "tst_mill", "outsourced"))]
                )
            ],
        ),
    )
    set_use_case(lamp_arm, service_class="working_prototype")

    outcome, reason = outcome_of(entry(judgement(lamp_arm), FIRST_PART, "machined"))

    assert outcome is Outcome.unknown
    assert "needs a justified design allowable" in reason


def test_a_typical_value_that_fails_fails_a_production_requirement_too(lamp_arm: Path) -> None:
    profile = grade_material("tst_polymer_g", properties=printed_strength(40, 26.667))

    found = assessed(lamp_arm, profile, [criterion("yield_strength", ">=", 100, "MPa")], service="production")

    outcome, reason = outcome_of(found)
    assert outcome is Outcome.fail
    assert "even the typical value fails" in reason
    assert found.status is Status13.eliminated


def test_recorded_variants_that_disagree_or_straddle_the_limit_are_unknown(lamp_arm: Path) -> None:
    """XY 40 MPa and Z 26.667 MPa: both meet 20, neither meets 50, and 30 splits them."""
    profile = grade_material("tst_polymer_c", properties=printed_strength(40, 26.667))

    verdicts = {
        limit: outcome_of(assessed(lamp_arm, profile, [criterion("yield_strength", ">=", limit, "MPa")]))
        for limit in (20, 30, 50)
    }

    assert verdicts[20][0] is Outcome.pass_
    assert verdicts[50][0] is Outcome.fail
    assert verdicts[30][0] is Outcome.unknown
    assert "the recorded variants disagree" in verdicts[30][1]


def test_a_property_the_profile_does_not_record_is_unknown(lamp_arm: Path) -> None:
    profile = grade_material(
        "tst_polymer_c", properties=[prop("density", quantity(1.2, "g_cm3"), temperature=None)]
    )

    found = assessed(lamp_arm, profile, [STRENGTH])

    outcome, reason = outcome_of(found)
    assert outcome is Outcome.unknown
    assert "no evaluation states yield_strength >= 15 MPa" in reason
    assert found.status is Status13.conditional


def authored_candidates() -> Fixture:
    """Three candidates on one part under a production requirement of 100 MPa, each with an authored pass: the
    printed one fails the computed result, the first alloy has only a typical value, and the second states the
    same criterion as the requirement."""
    strength = criterion("yield_strength", ">=", 100, "MPa")
    weaker = criterion("yield_strength", ">=", 30, "MPa")
    return Fixture(
        requirements=[requirement("REQ-001", subjects=[{"PN": FIRST_PART}], acceptance=[strength])],
        materials=[
            grade_material("tst_polymer_g", properties=printed_strength(40, 26.667)),
            grade_material("tst_alloy_i", "wrought", [prop("yield_strength", quantity(300, "MPa"))]),
            grade_material("tst_alloy_j", "wrought", [prop("yield_strength", quantity(300, "MPa"))]),
        ],
        capabilities=[
            capability("tst_printer", "fdm", [approval("tst_polymer_g", operations=["print"])]),
            capability(
                "tst_mill",
                "cnc",
                [
                    approval("tst_alloy_i", operations=["machine"]),
                    approval("tst_alloy_j", operations=["machine"]),
                ],
                "outsourced",
            ),
        ],
        candidates=[
            candidate(
                "vendor_claim",
                [cpart(FIRST_PART, "tst_polymer_g", step("fdm", "tst_printer", "local"))],
                evaluations=[evaluation("REQ-001", "pass", strength)],
            ),
            candidate(
                "weaker_screen",
                [cpart(FIRST_PART, "tst_alloy_i", step("cnc", "tst_mill", "outsourced"))],
                evaluations=[evaluation("REQ-001", "pass", weaker)],
            ),
            candidate(
                "same_criterion",
                [cpart(FIRST_PART, "tst_alloy_j", step("cnc", "tst_mill", "outsourced"))],
                evaluations=[evaluation("REQ-001", "pass", strength)],
            ),
        ],
    )


def test_authored_passes_do_not_override_computed_failures_or_weaker_criteria(lamp_arm: Path) -> None:
    write_record(lamp_arm, authored_candidates())
    set_use_case(lamp_arm, service_class="production")
    found = judgement(lamp_arm)

    vendor = entry(found, FIRST_PART, "vendor_claim")
    assert sorted(e.outcome.value for e in results(vendor, "REQ-001")) == ["fail", "pass"]
    assert vendor.status is Status13.eliminated

    weaker = entry(found, FIRST_PART, "weaker_screen")
    assert [e.outcome for e in results(weaker, "REQ-001")] == [Outcome.unknown]
    assert weaker.status is Status13.conditional

    same = entry(found, FIRST_PART, "same_criterion")
    assert sorted(e.outcome.value for e in results(same, "REQ-001")) == ["pass", "unknown"]
    assert same.status is Status13.conditional
