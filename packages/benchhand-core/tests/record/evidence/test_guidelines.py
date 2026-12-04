# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""record/evidence/guidelines.py: a scope nozzle interval that is reversed is refused, never read as a known
non-match (spec 005 FR-049; contracts/common/quantity.tsp: "lower <= upper", which the schema doesn't enforce).

Synthetic sets and contexts. The ported behaviour of an ordered interval is the same as on the base commit."""

from __future__ import annotations

import pytest
from benchhand_core.record.evidence.guidelines import (
    Context,
    GuidelineCatalog,
    GuidelineSet,
    _matches,
    applicable,
    quantity_problem,
)

REVERSED_TEXT = "{} must not be a reversed interval: its lower bound is above its upper"


def nozzle(lower: float, upper: float, units: str = "mm") -> dict[str, object]:
    return {"lower": lower, "upper": upper, "units": units}


def context(diameter_mm: float | None = 0.4) -> Context:
    return Context(process=None, facts={}, nozzle_diameter_mm=diameter_mm, pin=None)


def guideline(scope_nozzle: dict[str, object]) -> GuidelineSet:
    return GuidelineSet("fdm.nozzle", 1, (), False, {"nozzle_diameter": scope_nozzle}, "a" * 64)


def catalog_of(*sets: GuidelineSet) -> GuidelineCatalog:
    return GuidelineCatalog(sets={g.id: g for g in sets})


def test_a_reversed_scope_interval_is_unknown_and_the_set_stays_applicable() -> None:
    reversed_set = guideline(nozzle(0.8, 0.2))
    # 0.4 mm lies inside the bounds in either order, so the old reading could drop the set; so could 0.9 mm.
    for diameter in (0.4, 0.9):
        assert _matches(reversed_set.scope, context(diameter)) is None
        assert applicable(catalog_of(reversed_set), context(diameter)) == [reversed_set]


def test_a_reversed_scope_interval_in_um_is_unknown_too() -> None:
    assert _matches({"nozzle_diameter": nozzle(800, 200, "um")}, context(0.9)) is None


@pytest.mark.parametrize(
    ("bounds", "diameter", "expected"),
    [
        (nozzle(0.2, 0.8), 0.4, True),
        (nozzle(0.2, 0.8), 0.9, False),
        (nozzle(0.4, 0.4), 0.4, True),
        (nozzle(0.4, 0.4), 0.5, False),
        (nozzle(200, 800, "um"), 0.4, True),
        ({"value": 0.4, "units": "mm"}, 0.4, True),
        ({"value": 0.4, "units": "mm"}, 0.6, False),
    ],
)
def test_ordered_and_equal_scope_intervals_match_as_before(
    bounds: dict[str, object], diameter: float, expected: bool
) -> None:
    assert _matches({"nozzle_diameter": bounds}, context(diameter)) is expected
    assert (guideline(bounds) in applicable(catalog_of(guideline(bounds)), context(diameter))) is expected


def test_a_known_non_match_still_drops_the_set() -> None:
    assert applicable(catalog_of(guideline(nozzle(0.2, 0.3))), context(0.9)) == []


def test_a_reversed_guideline_quantity_is_refused_with_a_fixed_text_quoting_no_bound() -> None:
    problem = quantity_problem("scope/nozzle_diameter", nozzle(7.25, 3.5, "um"))

    assert problem == REVERSED_TEXT.format("scope/nozzle_diameter")
    assert problem is not None
    assert "reversed" in problem
    assert not any(token in problem for token in ("7", "3.5", "um"))


def test_ordered_and_equal_guideline_quantities_are_not_a_problem() -> None:
    assert quantity_problem("q", nozzle(1, 2)) is None
    assert quantity_problem("q", nozzle(2, 2)) is None
