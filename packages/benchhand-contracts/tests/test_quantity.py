# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""benchhand_contracts.quantity reads each unit's dimension, factor and offset, and each dimension's canonical
unit, from the `x-units` table of the packaged common/quantity.schema.json (spec 005, research R3; FR-059)."""

from __future__ import annotations

import json
from dataclasses import FrozenInstanceError
from importlib.resources import files
from typing import Any

import pytest
from benchhand_contracts.quantity import UnitEntry, canonical_unit, unit_entry

PACKAGED = json.loads(
    (files("benchhand_contracts") / "schemas" / "common" / "quantity.schema.json").read_text(encoding="utf-8")
)
X_UNITS: dict[str, Any] = PACKAGED["$defs"]["units"]["x-units"]


@pytest.mark.parametrize("unit", PACKAGED["$defs"]["units"]["enum"])
def test_every_listed_unit_returns_its_dimension_factor_and_offset_from_the_packaged_schema(
    unit: str,
) -> None:
    entry = X_UNITS["units"][unit]
    assert unit_entry(unit) == UnitEntry(entry["dimension"], entry["factor"], entry.get("offset", 0))


@pytest.mark.parametrize(
    ("unit", "expected"),
    [
        ("mm", UnitEntry("length", 1)),
        ("um", UnitEntry("length", 0.001)),
        ("kN", UnitEntry("force", 1000)),
        ("rad", UnitEntry("plane_angle", 57.29577951308232)),
        ("rpm", UnitEntry("frequency", 0.016666666666666666)),
        ("deg_C", UnitEntry("temperature", 1, 273.15)),
        ("K", UnitEntry("temperature", 1, 0)),
    ],
)
def test_known_units_read_their_contract_values(unit: str, expected: UnitEntry) -> None:
    assert unit_entry(unit) == expected


@pytest.mark.parametrize("unit", ["furlong", "Nm", "MM", ""])
def test_an_unlisted_unit_returns_none(unit: str) -> None:
    assert unit_entry(unit) is None


@pytest.mark.parametrize("dimension", PACKAGED["$defs"]["dimension"]["enum"])
def test_every_dimension_returns_its_canonical_unit_from_the_packaged_schema(dimension: str) -> None:
    assert canonical_unit(dimension) == X_UNITS["canonical"][dimension]


def test_canonical_units_of_named_dimensions() -> None:
    assert (canonical_unit("length"), canonical_unit("temperature"), canonical_unit("pressure")) == (
        "mm",
        "K",
        "MPa",
    )


@pytest.mark.parametrize("dimension", ["stress", "Length", ""])
def test_an_unlisted_dimension_returns_none(dimension: str) -> None:
    assert canonical_unit(dimension) is None


def test_a_returned_entry_refuses_mutation() -> None:
    entry = unit_entry("deg_C")
    assert entry is not None
    with pytest.raises(FrozenInstanceError):
        entry.offset = 0  # type: ignore[misc]
    assert unit_entry("deg_C") == UnitEntry("temperature", 1, 273.15)
