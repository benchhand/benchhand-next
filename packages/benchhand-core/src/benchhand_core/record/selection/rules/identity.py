# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Result identity (spec 013 FR-010; IR-065): a result or an approval counts for a candidate only on its full
identity. An approval must be the named capability's, for the step's operation, thickness and coating, and an
authored result must state the requirement's own criterion: the same property, operator, limit, dimension state
and test conditions. Whatever the record doesn't state stays unknown, and unknown is never a pass."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from benchhand_contracts.models.common import quantity_schema
from benchhand_contracts.models.record import common_schema, part_schema
from benchhand_contracts.models.record import manufacturing_capabilities_schema as capabilities_schema

from benchhand_core.record import units
from benchhand_core.record.selection.rules.context import PartView

SHEET_CUTTING_KINDS = frozenset({"laser", "waterjet", "plasma"})
# The approved operation (a material approval's `operations`) that a route step of each kind does. A kind that
# isn't listed does none of them, so an approval scoped to operations never covers it.
STEP_OPERATION = {
    "laser": "cut",
    "waterjet": "cut",
    "plasma": "cut",
    "cnc": "machine",
    "drilling": "machine",
    "reaming": "machine",
    "tapping": "machine",
    "fdm": "print",
    "resin": "print",
    "sheet_forming": "form",
    "joining": "join",
}

Quantity = quantity_schema.Quantity | quantity_schema.Quantity4


def text_key(text: str) -> str:
    """A text compared without case or spacing differences, such as a coating name."""
    return " ".join(text.split()).casefold()


def _numbers(value: Any) -> list[float] | None:
    items = value if isinstance(value, list) else [value]
    if all(isinstance(item, int | float) and not isinstance(item, bool) for item in items):
        return [float(item) for item in items]
    return None


def _converted_equal(required: common_schema.Criterion, stated: common_schema.Criterion) -> bool:
    if required.units is None or stated.units is None:
        return False
    wanted, given = _numbers(required.value), _numbers(stated.value)
    if wanted is None or given is None or len(wanted) != len(given):
        return False
    return all(
        units.compare(
            quantity_schema.Quantity(value=first, units=required.units.root),
            quantity_schema.Quantity(value=second, units=stated.units.root),
        )
        is units.Ordering.equal
        for first, second in zip(wanted, given, strict=True)
    )


def same_criterion(required: common_schema.Criterion, stated: common_schema.Criterion) -> bool:
    """Whether `stated` is the criterion `required` asks for: the same property and operator (`>` and `>=` are
    different criteria), the same dimension state and conditions, and the same limit once converted to the
    required units. A result against another criterion, or measured in another state or under other conditions,
    never meets it."""
    if (required.property, required.operator, required.state, required.conditions) != (
        stated.property,
        stated.operator,
        stated.state,
        stated.conditions,
    ):
        return False
    if required.units == stated.units:
        return required.value == stated.value
    return _converted_equal(required, stated)


def criterion_text(criterion: common_schema.Criterion) -> str:
    """The criterion as a person reads it, such as `yield_strength >= 100 MPa`."""
    value = criterion.value
    if isinstance(value, list):
        value = "..".join(f"{item:g}" if isinstance(item, int | float) else str(item) for item in value)
    elif isinstance(value, float):
        value = f"{value:g}"
    unit = f" {criterion.units.root.value}" if criterion.units is not None else ""
    return f"{criterion.property} {criterion.operator.value} {value}{unit}"


def recorded_route(view: PartView) -> bool:
    """Whether the candidate part is the route the part record holds: the same route kinds and the same material
    profile. Only then does the record's own setup state the stock its steps cut."""
    intent = view.part.intent if view.part is not None else None
    if intent is None or not isinstance(intent.route, part_schema.Route):
        return False
    if [op.kind.root for op in intent.route.root] != [step.kind.root for step in view.cpart.route]:
        return False
    recorded, proposed = intent.material_profile, view.cpart.material_profile
    if isinstance(recorded, str) or isinstance(proposed, str):
        return recorded == proposed
    return recorded.status == proposed.status == "not_applicable"


def recorded_stock(view: PartView, index: int) -> part_schema.Stock | None:
    """The stock the record's operation at route position `index` cuts, when the candidate is the recorded route.
    A candidate on another route states no stock: its step carries none, and another operation's stock never
    stands in for it."""
    if not recorded_route(view) or view.part is None or view.part.intent is None:
        return None
    route = view.part.intent.route
    setup = route.root[index].setup if isinstance(route, part_schema.Route) else None
    return setup.stock if setup is not None else None


def stock_coating(stock: part_schema.Stock | None) -> str | None:
    """The coating of the stock a cutting step cuts, or None when the record states none.
    # STUB(bhn-h0b4.speckit.implement.2): the contract's setup.stock has no coating field, so the record can't
    state one and the coating of every stock stays unknown. Read it here once the contract carries it."""
    return None


def _show(quantity: Quantity) -> str:
    unit = quantity.units.value
    if isinstance(quantity, quantity_schema.Quantity4):
        return f"{quantity.lower:g}..{quantity.upper:g} {unit}"
    return f"{quantity.value:g} {unit}"


def _span(quantity: Quantity) -> tuple[float, float] | None:
    canonical = units.to_canonical(quantity)
    if isinstance(canonical, units.Unknown):
        return None
    if isinstance(canonical, quantity_schema.Quantity4):
        return canonical.lower, canonical.upper
    return canonical.value, canonical.value


def _covers(approved: Quantity, stock: Quantity) -> bool:
    """Whether every stock thickness lies within the approved one: a value or an interval, in any length unit."""
    if isinstance(units.compare(approved, stock), units.Unknown):
        return False
    inside, outside = _span(stock), _span(approved)
    if inside is None or outside is None:
        return False
    slack = units.ABSOLUTE_TOLERANCE + units.RELATIVE_TOLERANCE * max(abs(outside[0]), abs(outside[1]))
    return outside[0] - slack <= inside[0] and inside[1] <= outside[1] + slack


def _operation_gap(label: str, kind: str, approval: capabilities_schema.MaterialApproval) -> str | None:
    modes = [mode.value for mode in approval.operations or []]
    if not modes:
        return (
            f"{label} states no operation scope, so it is not known to cover cutting"
            if kind in SHEET_CUTTING_KINDS
            else None
        )
    operation = STEP_OPERATION.get(kind)
    if operation is None:
        return f"{label} is for {', '.join(modes)}; which of these a {kind} step does is unknown"
    if operation not in modes:
        return f"{label} is only for {', '.join(modes)}, not {operation}: an approval for another operation is never credited"
    return None


def _extraction_gap(label: str, approval: capabilities_schema.MaterialApproval) -> str | None:
    if isinstance(approval.extraction, common_schema.TextFact2):
        return None
    return f"{label} does not record the extraction approved for it"


def _thickness_gap(
    label: str, approval: capabilities_schema.MaterialApproval, stock: part_schema.Stock | None
) -> str | None:
    approved = approval.thickness
    if not isinstance(approved, common_schema.QuantityFact2):
        return f"{label} states no thickness, so the stock it covers is unknown"
    stated = stock.thickness if stock is not None else None
    if not isinstance(stated, common_schema.QuantityFact2):
        return f"the step states no stock thickness, so {label} at {_show(approved.value)} can't be checked"
    if not _covers(approved.value, stated.value):
        return f"the stock thickness {_show(stated.value)} lies outside {label} at {_show(approved.value)}"
    return None


def _coating_gap(
    label: str, approval: capabilities_schema.MaterialApproval, stock: part_schema.Stock | None
) -> str | None:
    approved = approval.coating
    if not isinstance(approved, common_schema.TextFact2) or not text_key(str(approved.value)):
        return f"{label} does not identify the coating it covers"
    stated = stock_coating(stock)
    if stated is None or not text_key(stated):
        return f"the step states no stock coating, so {label} for {approved.value} can't be checked"
    if text_key(stated) != text_key(str(approved.value)):
        return f"the stock's coating {stated} is not the {approved.value} that {label} covers"
    return None


def approval_gaps(
    label: str, kind: str, approval: capabilities_schema.MaterialApproval, stock: part_schema.Stock | None
) -> Sequence[str]:
    """Each way `approval` doesn't cover a step of `kind`, or isn't known to; empty when it covers the step. The
    operation is checked for every step. A cutting step also needs the approval to name the thickness and coating
    of its stock and, for a laser, the extraction (`label` names the approval in the reasons)."""
    gaps = [_operation_gap(label, kind, approval)]
    if kind in SHEET_CUTTING_KINDS:
        gaps += [_thickness_gap(label, approval, stock), _coating_gap(label, approval, stock)]
        if kind == "laser":
            gaps.append(_extraction_gap(label, approval))
    return [gap for gap in gaps if gap is not None]
