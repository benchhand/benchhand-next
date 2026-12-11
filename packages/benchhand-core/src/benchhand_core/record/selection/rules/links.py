# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The requirement ids that a part's intent, or the declared functions of a proposed part, name (spec 013
FR-007, FR-011). A requirement named there is on that part, whatever its subjects say."""

from __future__ import annotations

from collections.abc import Iterable

from benchhand_contracts.models.record import common_schema, part_schema


def _ids(items: Iterable[str | common_schema.RequirementId] | None) -> set[str]:
    return {item if isinstance(item, str) else item.root for item in items or []}


def function_links(
    functions: part_schema.Functions | list[common_schema.FunctionEntry] | common_schema.FactUnknown | None,
) -> set[str]:
    """The requirement ids that a list of declared functions names."""
    entries = functions.root if isinstance(functions, part_schema.Functions) else functions
    if not isinstance(entries, list):
        return set()
    return {ident for entry in entries for ident in _ids(entry.requirements)}


def part_links(part: part_schema.BenchhandPartRecordDesignPartsPnPartYaml) -> set[str]:
    """The requirement ids a part's intent names: its functions, critical surfaces, route operations and service."""
    intent = part.intent
    if intent is None:
        return set()
    found = function_links(intent.functions)
    if isinstance(intent.critical_surfaces, part_schema.CriticalSurfaces):
        found |= {ident for surface in intent.critical_surfaces.root for ident in _ids(surface.requirements)}
    if isinstance(intent.route, part_schema.Route):
        found |= {ident for op in intent.route.root for ident in _ids(op.requirements)}
    if isinstance(intent.service, part_schema.Service):
        found |= _ids(intent.service.requirements)
    return found
