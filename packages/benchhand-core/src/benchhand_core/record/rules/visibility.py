# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Visibility bindings (FR-023): each requirement's `visibility` bindings name window and target parts that resolve
to one modelled occurrence each, and no occurrence is both window and target. An error at every stage. The minimum
visible fraction's default of 0.5 comes from the contract; a malformed binding or fraction is the reader's
`record.schema` finding, so this rule only sees schema-valid bindings.

A finding names the requirement by its id and the parts by their refs; it never quotes record text (FR-040).
"""

from __future__ import annotations

from collections.abc import Iterator

from benchhand_contracts.models.record.requirements_schema import VisibilityItem

from benchhand_core.record import documents
from benchhand_core.record.finding import Finding, error, info, pointer
from benchhand_core.record.model import Requirements
from benchhand_core.record.rules.assembly import Inventory, Occurrence
from benchhand_core.record.store import RecordRead

REQUIREMENTS = documents.REQUIREMENTS.path
BINDING = "requirements.visibility_binding"
CHECK = "visibility-binding check"

Bound = tuple[int, str, int, VisibilityItem]
"""(requirement index, requirement id, binding index, the binding) of one visibility binding."""


def _bindings(requirements: Requirements) -> Iterator[Bound]:
    for number, requirement in enumerate(requirements.requirements):
        for index, binding in enumerate(requirement.visibility or []):
            yield number, requirement.id, index, binding


def _side(bound: Bound, side: str, placed: Inventory) -> tuple[set[Occurrence], Finding | None]:
    """The occurrences one side of a binding resolves to, and the finding naming the refs that don't resolve."""
    number, requirement_id, index, binding = bound
    resolved: set[Occurrence] = set()
    unresolved: list[str] = []
    for ref in getattr(binding, side):
        found = placed.resolve(ref.root)
        if isinstance(found, Occurrence):
            resolved.add(found)
        else:
            unresolved.append(ref.root)
    if not unresolved:
        return resolved, None
    message = (
        f"{requirement_id} visibility {side} parts {', '.join(unresolved)} do not resolve to one modelled "
        "occurrence each"
    )
    where = pointer("requirements", number, "visibility", index, side)
    return resolved, error(BINDING, REQUIREMENTS, message, pointer=where, subject=requirement_id)


def _binding(bound: Bound, placed: Inventory) -> list[Finding]:
    number, requirement_id, index, _ = bound
    window, window_finding = _side(bound, "window", placed)
    targets, targets_finding = _side(bound, "targets", placed)
    findings = [finding for finding in (window_finding, targets_finding) if finding is not None]
    both = sorted(occurrence.ref for occurrence in window & targets)
    if both:
        message = f"{requirement_id} visibility names {', '.join(both)} as both window and target"
        where = pointer("requirements", number, "visibility", index)
        findings.append(error(BINDING, REQUIREMENTS, message, pointer=where, subject=requirement_id))
    return findings


def _ambiguous(read: RecordRead) -> bool:
    """Whether assembly.yaml declares an occurrence id twice; its inventory keeps only the first declaration, so
    a ref resolves to a guess (the pin refuses that inventory)."""
    ids = (
        [occurrence.id for occurrence in (read.assembly.occurrences or [])]
        if read.assembly is not None
        else []
    )
    return len(ids) != len(set(ids))


def check(read: RecordRead, placed: Inventory | None) -> list[Finding]:
    """The visibility-binding findings on requirements.yaml, at every stage; `placed` is the assembly's inventory,
    or None when assembly.yaml did not read. A repeated occurrence id skips the check; the assembly rule reports it."""
    if read.requirements is None:
        return []
    bindings = list(_bindings(read.requirements))
    if not bindings:
        return []
    if placed is None:
        message = f"{CHECK} skipped: {documents.ASSEMBLY.path} doesn't read, so no part resolves"
        return [info("record.check_skipped", documents.ASSEMBLY.path, message)]
    if _ambiguous(read):
        message = f"{CHECK} skipped: {documents.ASSEMBLY.path} repeats an occurrence id, so no part resolves"
        return [info("record.check_skipped", documents.ASSEMBLY.path, message)]
    return [finding for bound in bindings for finding in _binding(bound, placed)]
