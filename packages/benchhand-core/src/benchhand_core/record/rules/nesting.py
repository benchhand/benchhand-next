# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Subassembly nesting, its cycle check, each occurrence's composed placement and the final-assembly marker
(spec 006 FR-011 to FR-013).

A subassembly nests in the one its `parent` names. An occurrence's composed placement is the chain of placements
that puts it in the assembly frame: its subassemblies' placements from the outermost one in, then its own. The
final-assembly marker changes no parent link, no membership and no placement. Every walk is iterative, and the
size budget (FR-055) has bounded the nesting depth before any of it runs.

A finding names subassemblies by id; it never quotes a title.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from benchhand_contracts.models.record import assembly_schema

from benchhand_core.record.finding import Finding, error, pointer
from benchhand_core.record.model import Assembly
from benchhand_core.record.rules.assembly import (
    ASSEMBLY,
    AssemblyTooLargeError,
    Inventory,
    Subassembly,
    _parent_links,
    _walk_from_roots,
)

PARENT_UNKNOWN = "assembly.subassembly_parent_unknown"
CYCLE = "assembly.subassembly_cycle"
FINAL_ASSEMBLY_REPEATED = "assembly.final_assembly_repeated"

ComposedPlacement = tuple[assembly_schema.Placement, ...]
"""Placements applied outermost first: each enclosing subassembly's, then the occurrence's own. A subassembly or
occurrence with no placement adds none, so an empty chain is the identity placement."""


@dataclass(frozen=True)
class Nesting:
    """The record's subassembly tree as validate and the resolver read it."""

    # Each nested subassembly's id to the id of the subassembly it nests in. An unknown parent gives no link.
    parent: Mapping[str, str]
    # Each occurrence's id to its composed placement. An occurrence of a subassembly in a cycle, or below one, has
    # none: its chain never reaches the assembly frame.
    placement: Mapping[str, ComposedPlacement]
    # The id of the subassembly marked `final_assembly`: the first one, when the record marks several.
    final_assembly: str | None


def _links(assembly: Assembly) -> dict[str, set[str]]:
    return _parent_links([{"id": item.id, "parent": item.parent} for item in assembly.subassemblies])


def _first_definitions(assembly: Assembly) -> dict[str, Subassembly]:
    """Each subassembly id's first definition. A repeated id is not refused here (bead bhn-6u25)."""
    first: dict[str, Subassembly] = {}
    for item in assembly.subassemblies:
        first.setdefault(item.id, item)
    return first


def _subassembly_chains(assembly: Assembly) -> tuple[dict[str, str], dict[str, ComposedPlacement]]:
    """Each subassembly's parent link, and the composed placement of each one the walk from the roots reaches.
    The walk takes each id after all its parents, so a parent's chain is composed before its children's."""
    definitions = _first_definitions(assembly)
    parent = {
        ident: item.parent
        for ident, item in definitions.items()
        if item.parent is not None and item.parent in definitions
    }
    _, walked = _walk_from_roots(_links(assembly))
    chains: dict[str, ComposedPlacement] = {}
    for ident in walked:
        own = definitions[ident].placement
        above = chains[parent[ident]] if ident in parent else ()
        chains[ident] = (*above, own) if own is not None else above
    return parent, chains


def _occurrence_placements(
    assembly: Assembly, placed: Inventory, chains: Mapping[str, ComposedPlacement]
) -> dict[str, ComposedPlacement]:
    own: dict[str, assembly_schema.Placement | None] = {}
    for raw in assembly.occurrences or []:
        own.setdefault(raw.id, raw.placement)
    placements: dict[str, ComposedPlacement] = {}
    for ident, subassembly in placed.subassembly_of.items():
        if subassembly in chains:
            placement = own.get(ident)
            above = chains[subassembly]
            placements[ident] = (*above, placement) if placement is not None else above
    return placements


def _refuse_too_large(placed: Inventory) -> None:
    if placed.size_refusal is not None:
        raise AssemblyTooLargeError(placed.size_refusal)


def nesting(assembly: Assembly, placed: Inventory) -> Nesting:
    """The nesting of the assembly `placed` inventories. AssemblyTooLargeError for a record past the size budget,
    whose inventory holds nothing to place."""
    _refuse_too_large(placed)
    parent, chains = _subassembly_chains(assembly)
    final = next((item.id for item in assembly.subassemblies if item.final_assembly), None)
    return Nesting(parent, _occurrence_placements(assembly, placed, chains), final)


def _error(code: str, message: str, index: int, key: str) -> Finding:
    return error(code, ASSEMBLY, message, pointer=pointer("subassemblies", index, key))


def _unknown_parents(assembly: Assembly) -> list[Finding]:
    defined = {item.id for item in assembly.subassemblies}
    return [
        _error(
            PARENT_UNKNOWN,
            f"subassembly {item.id}: parent {item.parent} names no subassembly",
            index,
            "parent",
        )
        for index, item in enumerate(assembly.subassemblies)
        if item.parent is not None and item.parent not in defined
    ]


def _on_cycles(links: Mapping[str, set[str]]) -> set[str]:
    """The ids on a cycle of parent links. The walk from the roots leaves the ids on or below a cycle; walking
    those again from the bottom up, child links as parent links, leaves the ones on a cycle."""
    _, walked = _walk_from_roots(links)
    unwalked = links.keys() - set(walked)
    children: dict[str, set[str]] = {ident: set() for ident in unwalked}
    for ident in unwalked:
        for above in links[ident] & unwalked:
            children[above].add(ident)
    _, below = _walk_from_roots(children)
    return unwalked - set(below)


def _cycle_from(start: str, links: Mapping[str, set[str]], on_cycle: set[str]) -> list[str] | None:
    """The cycle that following parent links from `start` closes back at `start`, else None. Each id on a cycle
    has a parent on one; the lowest id is taken, so the walk is the same on every run."""
    cycle, seen = [start], {start}
    ident = min(links[start] & on_cycle)
    while ident not in seen:
        cycle.append(ident)
        seen.add(ident)
        ident = min(links[ident] & on_cycle)
    return cycle if ident == start else None


def _cycles(assembly: Assembly) -> list[Finding]:
    """One finding per cycle, at the `parent` of its first member in record order."""
    links = _links(assembly)
    on_cycle = _on_cycles(links)
    findings: list[Finding] = []
    reported: set[str] = set()
    for index, item in enumerate(assembly.subassemblies):
        if item.id not in on_cycle or item.id in reported:
            continue
        cycle = _cycle_from(item.id, links, on_cycle)
        if cycle is None:
            continue
        reported.update(cycle)
        message = f"subassembly {item.id} nests in itself: its parent links form a cycle of {len(cycle)}"
        findings.append(_error(CYCLE, message, index, "parent"))
    return findings


def _repeated_final(assembly: Assembly) -> list[Finding]:
    marked = [(index, item.id) for index, item in enumerate(assembly.subassemblies) if item.final_assembly]
    return [
        _error(
            FINAL_ASSEMBLY_REPEATED,
            f"subassembly {ident} is marked final_assembly, and so is {marked[0][1]}; mark only one",
            index,
            "final_assembly",
        )
        for index, ident in marked[1:]
    ]


def check(assembly: Assembly, placed: Inventory) -> list[Finding]:
    """Each unknown parent, each cycle of parent links and each final-assembly marker after the first. A record
    past the size budget gets none: its `assembly.too_large` stands alone."""
    if placed.too_large:
        return []
    return [*_unknown_parents(assembly), *_cycles(assembly), *_repeated_final(assembly)]
