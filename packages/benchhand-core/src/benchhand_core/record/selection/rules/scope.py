# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Which requirements are on which candidate part (spec 013 FR-007). A requirement is on a part when a subject
resolves to it (the occurrence resolver's `RequirementParts`), when the part's own intent or a proposed part's
declared functions name it, or when it is on the product: it names no subject and nothing links it, or a subject
is the product or an assembly operation. Candidates for different parts are therefore separate decisions."""

from __future__ import annotations

from benchhand_contracts.models.record import requirements_schema

from benchhand_core.record.selection.rules.context import Context, PartView
from benchhand_core.record.selection.rules.links import function_links, part_links


def _on_the_product(requirement: requirements_schema.Requirement, linked: frozenset[str]) -> bool:
    subjects = requirement.subjects or []
    if any(
        getattr(subject, "product", None) or getattr(subject, "assembly_operation", None)
        for subject in subjects
    ):
        return True
    return not subjects and requirement.id not in linked


def applies(ctx: Context, requirement: requirements_schema.Requirement, view: PartView) -> bool:
    """Whether `requirement` is on the candidate part `view`."""
    if view.cpart.pn in ctx.requirement_parts.parts.get(requirement.id, ()):
        return True
    if view.part is not None:
        named = part_links(view.part)
    else:
        named = function_links(view.cpart.proposed.functions if view.cpart.proposed is not None else None)
    return requirement.id in named or _on_the_product(requirement, ctx.linked)
