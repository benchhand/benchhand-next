# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""benchhand_core.record.calibration.select picks the calibration that speaks for one characteristic and scope
(spec 005, FR-019 to FR-022, SC-004; research R9; data-model.md, Supplier calibration).

The characteristic is synthetic: `min_wall` of a `pa12` part, against a limit of 1 mm that a figure meets when it is
at most that. `verdict` is the pass or fail a Phase 4 check builds on the selected figure through `units.compare`;
it carries the basis with the figure (FR-020).
"""

from __future__ import annotations

from typing import Any

import pytest
from benchhand_contracts.models.common.quantity_schema import Quantity, Units
from benchhand_contracts.models.record.manufacturing_capabilities_schema import Calibration, Profile, Scope
from benchhand_contracts.models.record.manufacturing_guideline_schema import Limit
from benchhand_contracts.validation import violations
from benchhand_core.record.calibration import (
    CALIBRATION_AMBIGUOUS,
    CALIBRATION_NOT_MEASURED,
    Basis,
    Selection,
    select,
)
from benchhand_core.record.units import Ordering, compare

CONTRACTS = "https://benchhand.github.io/benchhand/contracts/"
CHARACTERISTIC = "min_wall"
SCOPE = Scope.model_validate({"material": "pa12"})
LIMIT = Quantity(value=1.0, units=Units("mm"))


def source(kind: str) -> dict[str, Any]:
    return {
        "kind": kind,
        "reference": "TST source",
        "revision": "rev A",
        "url": "https://example.com/tst",
        "accessed": "2026-11-20",
    }


def calibration(name: str, kind: str, figure_mm: float, **fields: Any) -> dict[str, Any]:
    """One calibration of `min_wall` in `pa12`, dated 2026-11-20 with 5 samples; `fields` replace `date`, `scope`,
    `characteristic`, or `samples` (None leaves them out)."""
    samples = fields.pop("samples", 5)
    result: dict[str, Any] = {"limits": {"value": figure_mm, "units": "mm"}}
    if samples is not None:
        result["samples"] = samples
    return {
        "id": name,
        "characteristic": CHARACTERISTIC,
        "scope": {"material": "pa12"},
        "result": result,
        "source": source(kind),
        "date": "2026-11-20",
    } | fields


def profile(*calibrations: dict[str, Any]) -> Profile:
    return Profile.model_validate(
        {
            "id": "tst_bureau",
            "revision": 1,
            "title": "TST bureau",
            "process": "mjf",
            "provider": "outsourced",
            "parameters": {},
            "materials": {"status": "unknown", "reason": "TST not recorded"},
            "calibrations": list(calibrations),
        }
    )


def guideline(figure_mm: float, characteristic: str = CHARACTERISTIC) -> Limit:
    return Limit.model_validate(
        {
            "characteristic": characteristic,
            "operator": ">=",
            "quantity": {"value": figure_mm, "units": "mm"},
            "citations": [source("guideline")],
        }
    )


def verdict(selection: Selection) -> tuple[str, Basis | None]:
    """The outcome of a check that the selected figure is at most LIMIT, and the basis it rests on."""
    winner = selection.winner
    if winner is None:
        return "unknown", None
    ordering = compare(winner.figure, LIMIT)
    outcome = "pass" if ordering in (Ordering.less, Ordering.equal) else "fail"
    return outcome, winner.basis


def test_no_calibration_and_no_guideline_is_unknown() -> None:
    selection = select(profile(), CHARACTERISTIC, SCOPE)
    assert verdict(selection) == ("unknown", None)
    assert selection.findings == ()


def test_a_supplier_calibration_turns_unknown_into_pass_or_fail_labelled_supplier() -> None:
    meets = select(profile(calibration("quote", "supplier", 0.8, samples=None)), CHARACTERISTIC, SCOPE)
    misses = select(profile(calibration("quote", "supplier", 1.4, samples=None)), CHARACTERISTIC, SCOPE)
    assert verdict(meets) == ("pass", Basis.supplier)
    assert verdict(misses) == ("fail", Basis.supplier)
    assert meets.winner is not None and meets.winner.calibration is not None
    assert meets.winner.calibration.id == "quote"


def test_a_supplier_calibration_outranks_the_shipped_guideline() -> None:
    selection = select(
        profile(calibration("quote", "supplier", 0.8, samples=None)), CHARACTERISTIC, SCOPE, guideline(2.0)
    )
    assert verdict(selection) == ("pass", Basis.supplier)


def test_the_shipped_guideline_speaks_when_no_calibration_does() -> None:
    selection = select(profile(), CHARACTERISTIC, SCOPE, guideline(0.9))
    assert verdict(selection) == ("pass", Basis.guideline)
    assert selection.winner is not None and selection.winner.calibration is None
    ignored = select(profile(), CHARACTERISTIC, SCOPE, guideline(0.9, "min_hole"))
    assert verdict(ignored) == ("unknown", None)


def test_a_guideline_calibration_outranks_the_shipped_guideline_and_ranks_below_a_supplier_one() -> None:
    guided = calibration("guided", "guideline", 0.7, samples=None)
    quote = calibration("quote", "supplier", 1.5, samples=None)
    over_shipped = select(profile(guided), CHARACTERISTIC, SCOPE, guideline(2.0))
    assert over_shipped.winner is not None
    assert (over_shipped.winner.basis, over_shipped.winner.calibration.id) == (Basis.guideline, "guided")  # type: ignore[union-attr]
    assert verdict(select(profile(guided, quote), CHARACTERISTIC, SCOPE)) == ("fail", Basis.supplier)


def test_a_measured_calibration_of_the_same_scope_wins_over_a_supplier_one() -> None:
    supplier = calibration("quote", "supplier", 0.8, samples=None)
    measured = calibration("coupon", "calibration", 1.2)
    selection = select(profile(supplier, measured), CHARACTERISTIC, SCOPE, guideline(2.0))
    assert verdict(selection) == ("fail", Basis.measured)


def test_a_calibration_of_another_characteristic_or_scope_is_not_a_candidate() -> None:
    other_characteristic = calibration("hole", "calibration", 0.5, characteristic="min_hole")
    other_material = calibration("pa11", "calibration", 0.5, scope={"material": "pa11"})
    other_feature = calibration("rib", "calibration", 0.5, scope={"material": "pa12", "feature": "rib"})
    selection = select(profile(other_characteristic, other_material, other_feature), CHARACTERISTIC, SCOPE)
    assert verdict(selection) == ("unknown", None)


def test_a_scope_quantity_matches_in_the_canonical_unit() -> None:
    in_um = calibration(
        "coupon", "calibration", 0.5, scope={"material": "pa12", "thickness": {"value": 2000, "units": "um"}}
    )
    wanted = Scope.model_validate({"material": "pa12", "thickness": {"value": 2, "units": "mm"}})
    thicker = Scope.model_validate({"material": "pa12", "thickness": {"value": 3, "units": "mm"}})
    assert verdict(select(profile(in_um), CHARACTERISTIC, wanted)) == ("pass", Basis.measured)
    assert verdict(select(profile(in_um), CHARACTERISTIC, thicker)) == ("unknown", None)
    assert verdict(select(profile(in_um), CHARACTERISTIC, SCOPE)) == ("unknown", None)


@pytest.mark.parametrize("kind", ["estimate", "calculation"])
def test_an_estimate_or_calculation_is_not_selected_and_a_finding_names_it(kind: str) -> None:
    selection = select(profile(calibration("guess", kind, 0.5)), CHARACTERISTIC, SCOPE)
    assert verdict(selection) == ("unknown", None)
    (finding,) = selection.findings
    assert (finding.code, finding.severity.value, finding.subject) == (
        CALIBRATION_NOT_MEASURED,
        "info",
        "guess",
    )
    assert "guess" in finding.message and kind in finding.message


def test_an_estimate_does_not_hide_the_calibration_that_is_selected() -> None:
    quote = calibration("quote", "supplier", 0.8, samples=None)
    selection = select(profile(calibration("guess", "estimate", 0.1), quote), CHARACTERISTIC, SCOPE)
    assert verdict(selection) == ("pass", Basis.supplier)
    assert [finding.code for finding in selection.findings] == [CALIBRATION_NOT_MEASURED]


def test_a_calibration_with_no_samples_and_no_supplier_source_is_not_measured() -> None:
    selection = select(profile(calibration("bare", "calibration", 0.5, samples=None)), CHARACTERISTIC, SCOPE)
    assert verdict(selection) == ("unknown", None)


def test_of_two_measured_calibrations_the_later_date_wins() -> None:
    early = calibration("early", "calibration", 0.5, date="2026-01-10")
    late = calibration("late", "test", 1.5, date="2026-06-10")
    for order in ((early, late), (late, early)):
        selection = select(profile(*order), CHARACTERISTIC, SCOPE)
        assert verdict(selection) == ("fail", Basis.measured)
        assert selection.winner is not None and selection.winner.calibration is not None
        assert selection.winner.calibration.id == "late"


def test_two_of_one_tier_and_one_date_are_unknown_and_the_finding_names_both() -> None:
    first = calibration("coupon_a", "calibration", 0.5)
    second = calibration("coupon_b", "test", 1.5)
    selection = select(profile(first, second), CHARACTERISTIC, SCOPE, guideline(0.9))
    assert verdict(selection) == ("unknown", None)
    (finding,) = selection.findings
    assert (finding.code, finding.severity.value) == (CALIBRATION_AMBIGUOUS, "warning")
    assert "coupon_a" in finding.message and "coupon_b" in finding.message


def test_a_tie_in_a_better_tier_is_not_settled_by_a_worse_tier() -> None:
    tied = [calibration("coupon_a", "calibration", 0.5), calibration("coupon_b", "calibration", 0.6)]
    quote = calibration("quote", "supplier", 0.8, samples=None)
    assert verdict(select(profile(*tied, quote), CHARACTERISTIC, SCOPE)) == ("unknown", None)


def test_a_tie_in_a_worse_tier_does_not_hide_a_better_one() -> None:
    measured = calibration("coupon", "calibration", 0.5)
    tied = [
        calibration("quote_a", "supplier", 0.8, samples=None),
        calibration("quote_b", "supplier", 0.9, samples=None),
    ]
    assert verdict(select(profile(measured, *tied), CHARACTERISTIC, SCOPE)) == ("pass", Basis.measured)


def test_the_selected_calibration_is_the_recorded_one() -> None:
    raw = calibration("coupon", "calibration", 0.5)
    selection = select(profile(raw), CHARACTERISTIC, SCOPE)
    assert selection.winner is not None
    assert selection.winner.calibration == Calibration.model_validate(raw)


def test_a_supplier_typical_fact_is_still_refused_as_an_allowable() -> None:
    """FR-021: the contract still asks an allowable for its conditions and derivation, so a supplier's typical
    figure relabelled as one is refused; kept as `supplier_typical` it is valid. A supplier calibration gives the
    basis `supplier`, and no basis of `select` is an allowable."""
    fact = f"{CONTRACTS}record/common.schema.json#/$defs/fact"
    typical = {"status": "known", "value": 1, "sources": [source("supplier")], "basis": "supplier_typical"}
    relabelled = {**typical, "basis": "allowable"}
    assert violations(fact, typical) == []
    assert violations(fact, relabelled) != []
    assert "allowable" not in {basis.value for basis in Basis}
