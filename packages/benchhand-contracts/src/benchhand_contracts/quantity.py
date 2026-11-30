# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The unit table of common/quantity.schema.json: the `x-units` extension on `$defs/units`, read from the
packaged schema (spec 005, research R3; FR-059). Python holds no copy of the table.

A quantity converts to its dimension's canonical unit as `value * factor + offset`.
"""

from __future__ import annotations

import functools
import json
from dataclasses import dataclass
from importlib.resources import files
from types import MappingProxyType
from typing import Any


@dataclass(frozen=True, slots=True)
class UnitEntry:
    """One unit's `x-units` entry: its dimension, and its factor and offset to the dimension's canonical unit."""

    dimension: str
    factor: float
    offset: float = 0.0


@dataclass(frozen=True, slots=True)
class _UnitTable:
    units: MappingProxyType[str, UnitEntry]
    canonical: MappingProxyType[str, str]


def unit_entry(unit: str) -> UnitEntry | None:
    """The table entry of `unit`, or None when the contract doesn't list it."""
    return _table().units.get(unit)


def canonical_unit(dimension: str) -> str | None:
    """The canonical unit of `dimension`, or None when the contract doesn't list the dimension."""
    return _table().canonical.get(dimension)


@functools.cache
def _table() -> _UnitTable:
    path = files("benchhand_contracts") / "schemas" / "common" / "quantity.schema.json"
    x_units: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))["$defs"]["units"]["x-units"]
    units = {
        unit: UnitEntry(
            dimension=entry["dimension"],
            factor=float(entry["factor"]),
            offset=float(entry.get("offset", 0)),
        )
        for unit, entry in x_units["units"].items()
    }
    return _UnitTable(units=MappingProxyType(units), canonical=MappingProxyType(dict(x_units["canonical"])))
