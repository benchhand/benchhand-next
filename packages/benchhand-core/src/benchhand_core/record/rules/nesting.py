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

from benchhand_core.record.finding import Finding, error, pointer
from benchhand_core.record.model import Assembly
from benchhand_core.record.rules.assembly import (
    ASSEMBLY,
    AssemblyTooLargeError,
    ComposedPlacement,
    Inventory,
    _walk_from_roots,
    first_definitions,
    parent_graph,
)

PARENT_UNKNOWN = "assembly.subassembly_parent_unknown"
CYCLE = "assembly.subassembly_cycle"
FINAL_ASSEMBLY_REPEATED = "assembly.final_assembly_repeated"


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
    # The id of each subassembly reached from the roots, each after its parent: the inventory's walk, so a reader
    # that settles a parent before its children needs no second one. One on or below a cycle is absent.
    order: tuple[str, ...]


def _refuse_too_large(placed: Inventory) -> None:
    if placed.size_refusal is not None:
        raise AssemblyTooLargeError(placed.size_refusal)


def nesting(assembly: Assembly, placed: Inventory) -> Nesting:
    """The nesting of the assembly `placed` inventories, read from each subassembly id's first definition as the
    inventory reads it. AssemblyTooLargeError for a record past the size budget, whose inventory holds nothing to
    place."""
    _refuse_too_large(placed)
    definitions = first_definitions(assembly)
    parent = {
        ident: item.parent
        for ident, item in definitions.items()
        if item.parent is not None and item.parent in definitions
    }
    final = next((item.id for item in assembly.subassemblies if item.final_assembly), None)
    return Nesting(parent, dict(placed.placements), final, placed.subassembly_order)


def _error(code: str, message: str, index: int, key: str) -> Finding:
    return error(code, ASSEMBLY, message, pointer=pointer("subassemblies", index, key))


def _unknown_parents(assembly: Assembly) -> list[Finding]:
    """Each first definition's unknown parent; a repeat has its `assembly.subassembly_duplicate` alone."""
    defined = first_definitions(assembly)
    return [
        _error(
            PARENT_UNKNOWN,
            f"subassembly {item.id}: parent {item.parent} names no subassembly",
            index,
            "parent",
        )
        for index, item in enumerate(assembly.subassemblies)
        if item is defined[item.id] and item.parent is not None and item.parent not in defined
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


def _cycle_from(start: str, links: Mapping[str, set[str]]) -> list[str]:
    """The cycle that following parent links from `start`, an id on a cycle, closes back at `start`. Among first
    definitions each id has one parent at most, so the walk can only lead round its own cycle."""
    cycle = [start]
    ident = next(iter(links[start]))
    while ident != start:
        cycle.append(ident)
        ident = next(iter(links[ident]))
    return cycle


def _cycles(assembly: Assembly) -> list[Finding]:
    """One finding per cycle of the first definitions' parent links, at the `parent` of the cycle's first member
    in record order: always a field the record has."""
    definitions = first_definitions(assembly)
    links = parent_graph(definitions)
    on_cycle = _on_cycles(links)
    findings: list[Finding] = []
    reported: set[str] = set()
    for index, item in enumerate(assembly.subassemblies):
        if item is not definitions[item.id] or item.id not in on_cycle or item.id in reported:
            continue
        cycle = _cycle_from(item.id, links)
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
