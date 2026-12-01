# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The resolved role, groups, filter category, stowed flag and identity of each occurrence (spec 006 FR-002,
FR-010, FR-037, FR-042, FR-051, FR-052), the one resolution validate, the evidence generator and the BOM rule
all read.

An occurrence's role is its own `role`, then the nearest subassembly that states one, walking up the first
definitions' parent links, then its part's default: `existing` gives `context`, anything else `product`
(research R4). A context occurrence's group resolves the same way, its defaults `existing` for an existing part
and `reference` for any other. Each value is the contract's union, never a second spelling of it.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum

from benchhand_contracts.models.record.assembly_schema import ContextGroup, Role
from benchhand_contracts.models.record.part_schema import MakeBuy, PurchasedClass

from benchhand_core.record.model import Assembly, Part
from benchhand_core.record.rules.assembly import Inventory, Occurrence, first_definitions
from benchhand_core.record.rules.nesting import Nesting, nesting


class FilterCategory(StrEnum):
    """The viewer filter category of an occurrence: the rows of research R5's table, settled by lead decision
    006-Q2. An in-process value, not a wire shape; the viewer spec owns any contract for it."""

    made_parts = "made_parts"
    bought_components = "bought_components"
    existing_and_external = "existing_and_external"
    mounting = "mounting"
    neighbours = "neighbours"
    kit_items = "kit_items"
    tooling = "tooling"


@dataclass(frozen=True)
class ResolvedOccurrence:
    id: str
    pn: str
    role: Role
    # None unless the role resolves to context.
    context_group: ContextGroup | None
    # The part's make_buy, which puts it under [Made], [Purchased] or existing; None when the PN has no part
    # record yet.
    sourcing: MakeBuy | None
    # A bought part's class, `other` when it states none; None for any other part.
    purchased_class: PurchasedClass | None
    # None only for a resolved product whose part is existing or has no record: R5 has no row for it, and
    # `assembly.category_ambiguous` reports it. Any other role takes its R5 row, with or without a part record.
    category: FilterCategory | None
    # A kit occurrence that no joint names as its parent or child end: kept, not mounted (FR-010, research R18).
    stowed: bool
    # `PN@occurrence`, or the PN for an implicit occurrence (FR-052).
    identity: str


@dataclass(frozen=True)
class _Stated:
    """The role and context group a subassembly gives its members: its own, else its nearest ancestor's."""

    role: Role | None = None
    context_group: ContextGroup | None = None


_CONTEXT_CATEGORY = {
    ContextGroup.existing: FilterCategory.existing_and_external,
    ContextGroup.reference: FilterCategory.existing_and_external,
    ContextGroup.mounting: FilterCategory.mounting,
    ContextGroup.neighbours: FilterCategory.neighbours,
}
_PRODUCT_CATEGORY = {MakeBuy.make: FilterCategory.made_parts, MakeBuy.buy: FilterCategory.bought_components}
_ROLE_CATEGORY = {Role.kit: FilterCategory.kit_items, Role.tooling: FilterCategory.tooling}


def _inherited(assembly: Assembly, nested: Nesting) -> dict[str, _Stated]:
    """What each subassembly gives its members. The nesting's order takes each id after its parent, so a
    parent's values are settled before its children's. A subassembly on or below a cycle of parent links isn't in
    that order and gives only what it states itself; the nesting check refuses the cycle."""
    definitions = first_definitions(assembly)
    stated: dict[str, _Stated] = {}
    for ident in nested.order:
        item = definitions[ident]
        above = stated[nested.parent[ident]] if ident in nested.parent else _Stated()
        stated[ident] = _Stated(item.role or above.role, item.context_group or above.context_group)
    for ident, item in definitions.items():
        stated.setdefault(ident, _Stated(item.role, item.context_group))
    return stated


def _joint_ends(assembly: Assembly, placed: Inventory) -> set[str]:
    """The ids of the occurrences some joint names as its parent or child end, as `Inventory.resolve` reads a
    ref: `@id` names an explicit occurrence, and a bare PN names its occurrence only when it has exactly one. A
    ref that names none is `assembly.joint_reference`'s to report. The PNs are indexed once, so each end is one
    lookup."""
    by_pn: dict[str, list[str]] = {}
    for occurrence in placed.occurrences.values():
        by_pn.setdefault(occurrence.pn, []).append(occurrence.id)
    named: set[str] = set()
    for joint in assembly.joints:
        for ref in (joint.parent, joint.child):
            if ref.startswith("@"):
                found = placed.occurrences.get(ref[1:])
                ids = [found.id] if found is not None and found.explicit else []
            else:
                ids = by_pn.get(ref, [])
            if len(ids) == 1:
                named.add(ids[0])
    return named


def _context_group(own: ContextGroup | None, sourcing: MakeBuy | None) -> ContextGroup:
    if own is not None:
        return own
    return ContextGroup.existing if sourcing is MakeBuy.existing else ContextGroup.reference


def _category(role: Role, group: ContextGroup | None, sourcing: MakeBuy | None) -> FilterCategory | None:
    if role is Role.context and group is not None:
        return _CONTEXT_CATEGORY[group]
    if role is Role.product:
        return _PRODUCT_CATEGORY.get(sourcing) if sourcing is not None else None
    return _ROLE_CATEGORY.get(role)


def _resolve(
    occurrence: Occurrence, stated: _Stated, part: Part | None, named: set[str]
) -> ResolvedOccurrence:
    sourcing = part.make_buy if part is not None else None
    default = Role.context if sourcing is MakeBuy.existing else Role.product
    role = stated.role or default
    group = _context_group(stated.context_group, sourcing) if role is Role.context else None
    purchased = (
        (part.purchased_class or PurchasedClass.other)
        if part is not None and sourcing is MakeBuy.buy
        else None
    )
    return ResolvedOccurrence(
        id=occurrence.id,
        pn=occurrence.pn,
        role=role,
        context_group=group,
        sourcing=sourcing,
        purchased_class=purchased,
        category=_category(role, group, sourcing),
        stowed=role is Role.kit and occurrence.id not in named,
        identity=f"{occurrence.pn}@{occurrence.id}" if occurrence.explicit else occurrence.pn,
    )


def resolve_occurrences(
    assembly: Assembly, parts: Mapping[str, Part], placed: Inventory
) -> dict[str, ResolvedOccurrence]:
    """Each occurrence `placed` inventories, by id, resolved. AssemblyTooLargeError for a record past the size
    budget (FR-055), whose inventory holds nothing to resolve."""
    inherited = _inherited(assembly, nesting(assembly, placed))
    own: dict[str, _Stated] = {}
    for raw in assembly.occurrences or []:
        own.setdefault(raw.id, _Stated(raw.role, raw.context_group))
    stated: dict[str, _Stated] = {}
    for ident, occurrence in placed.occurrences.items():
        above = inherited[placed.subassembly_of[ident]]
        mine = own.get(ident, _Stated()) if occurrence.explicit else _Stated()
        stated[ident] = _Stated(mine.role or above.role, mine.context_group or above.context_group)
    # Only a kit occurrence can be stowed, so a record with none needs no pass over its joints.
    any_kit = any(found.role is Role.kit for found in stated.values())
    named = _joint_ends(assembly, placed) if any_kit else set()
    return {
        ident: _resolve(occurrence, stated[ident], parts.get(occurrence.pn), named)
        for ident, occurrence in placed.occurrences.items()
    }
