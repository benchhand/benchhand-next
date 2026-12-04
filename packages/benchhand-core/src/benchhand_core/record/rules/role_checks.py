# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The rules on resolved roles, context groups and filter categories (spec 006 FR-003, FR-042, FR-051).

Each rule reads the one resolution `roles.resolve_occurrences` gives, never a second role rule. A finding names
a record location and an occurrence's identity, never a value from the record.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping

from benchhand_contracts.models.record.assembly_schema import ContextGroup, Role
from benchhand_contracts.models.record.part_schema import MakeBuy

from benchhand_core.record import documents
from benchhand_core.record.finding import Finding, error, pointer
from benchhand_core.record.model import Assembly
from benchhand_core.record.rules.roles import CATEGORY_ROWS, CategoryRow, ResolvedOccurrence, categories

ASSEMBLY = documents.ASSEMBLY.path
ROLE_CONFLICT = "assembly.role_conflict"
CONTEXT_GROUP_WITHOUT_CONTEXT = "assembly.context_group_without_context"
CUSTOMER_GROUP = "assembly.customer_group"
CATEGORY_AMBIGUOUS = "assembly.category_ambiguous"
CUSTOMER_FORBIDDEN_GROUPS = frozenset({ContextGroup.mounting, ContextGroup.neighbours})


def _finding(
    code: str, message: str, found: ResolvedOccurrence, index: int | None, *parts: str | int
) -> Finding:
    """A finding on `found`; its pointer names the explicit occurrence's record location, and an implicit
    occurrence (a part number in a subassembly's list) has none."""
    where = pointer("occurrences", index, *parts) if index is not None else None
    return error(code, ASSEMBLY, message, subject=found.identity, pointer=where)


def _indexes(assembly: Assembly) -> dict[str, int]:
    """The index of each explicit occurrence id's first definition."""
    indexes: dict[str, int] = {}
    for index, raw in enumerate(assembly.occurrences or []):
        indexes.setdefault(raw.id, index)
    return indexes


def _is_existing(found: ResolvedOccurrence) -> bool:
    return found.sourcing is MakeBuy.existing


def check(assembly: Assembly, resolved: Mapping[str, ResolvedOccurrence]) -> list[Finding]:
    """Role conflicts, context groups stated off a context occurrence, customer-furnished equipment in a scene
    group, and occurrences with no single filter category, in the order of `resolved`."""
    indexes = _indexes(assembly)
    stated = {raw.id: raw.context_group for raw in reversed(assembly.occurrences or [])}
    findings: list[Finding] = []
    for ident, found in resolved.items():
        index = indexes.get(ident)
        if _is_existing(found) and found.role in (Role.product, Role.kit):
            message = f"occurrence {found.identity} is an existing part, which has no role product or kit"
            findings.append(_finding(ROLE_CONFLICT, message, found, index, "role"))
        if stated.get(ident) is not None and found.role is not Role.context:
            message = f"occurrence {found.identity} states a context group but its role isn't context"
            findings.append(_finding(CONTEXT_GROUP_WITHOUT_CONTEXT, message, found, index, "context_group"))
        if _is_existing(found) and found.context_group in CUSTOMER_FORBIDDEN_GROUPS:
            message = (
                f"occurrence {found.identity} is customer-furnished equipment, which is existing or reference"
            )
            findings.append(_finding(CUSTOMER_GROUP, message, found, index))
    findings.extend(category_findings(assembly, resolved))
    return findings


def category_findings(
    assembly: Assembly,
    resolved: Mapping[str, ResolvedOccurrence],
    rows: Iterable[CategoryRow] = CATEGORY_ROWS,
) -> list[Finding]:
    """`assembly.category_ambiguous` for each occurrence that maps to no category of `rows` or to more than one
    (FR-051). An occurrence whose part has no record yet is not judged: its sourcing is unknown, so its category
    is open until the part record exists (the template's placeholder part number has none), and an explicit
    occurrence of it has `assembly.unknown_part`."""
    indexes = _indexes(assembly)
    kept = tuple(rows)
    findings: list[Finding] = []
    for ident, found in resolved.items():
        if found.sourcing is None:
            continue
        count = len(categories(found.role, found.context_group, found.sourcing, kept))
        if count != 1:
            message = f"occurrence {found.identity} maps to {count} filter categories, not one"
            findings.append(_finding(CATEGORY_AMBIGUOUS, message, found, indexes.get(ident)))
    return findings
