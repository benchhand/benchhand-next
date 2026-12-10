# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The one occurrence resolver that selection and change impact share (spec 013 FR-025, IR-068).

It is a thin layer over spec 006's `Inventory.resolve` and `Inventory.endpoint` (`record/rules/assembly.py`) and
walks no inventory of its own. An `@occurrence` reference, or a bare PN, maps to its occurrence and so to its
part; one that doesn't resolve is one `selection.occurrence_unresolved` finding that names the reference and the
inventory's reason. Every reader takes the resolved part, so a requirement on an occurrence keeps its
requirement.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from benchhand_contracts.models.record import common_schema, requirements_schema

from benchhand_core.record import documents
from benchhand_core.record.finding import Finding, error, pointer
from benchhand_core.record.model import Record, Requirements
from benchhand_core.record.rules.assembly import Inventory, Occurrence, inventory

OCCURRENCE_UNRESOLVED = "selection.occurrence_unresolved"
REQUIREMENTS = documents.REQUIREMENTS.path

Subject = common_schema.Subject1 | common_schema.Subject2 | common_schema.Subject3 | common_schema.Subject4


@dataclass(frozen=True)
class RequirementParts:
    """The parts each requirement and preference is on, by its id, in part-number order, and one finding on each
    reference that names no occurrence."""

    parts: dict[str, tuple[str, ...]]
    findings: tuple[Finding, ...]


def placement(record: Record) -> Inventory:
    """The assembly inventory of `record`. Its own findings are the record validation's to report."""
    return inventory(record.assembly, record.parts)[0]


def occurrence_of(
    placed: Inventory, ref: str, where: str, *, path: str = REQUIREMENTS, pn: str | None = None
) -> Occurrence | Finding:
    """The occurrence `ref` names, or its one finding at `where`, a JSON Pointer into the document at `path`.
    With `pn`, `ref` must be an occurrence of that part (a subject's PN and occurrence)."""
    found = placed.resolve(ref) if pn is None else placed.endpoint(pn, ref)
    if isinstance(found, Occurrence):
        return found
    return error(OCCURRENCE_UNRESOLVED, path, found, pointer=where, subject=ref)


def _subject_part(placed: Inventory, subject: Subject, where: str) -> str | Finding | None:
    """The PN a subject is on: its own PN, checked against its occurrence when it names one; None for a subject
    that is no part (the product, an interface, an assembly operation)."""
    if subject.pn is None:
        return None
    if subject.occurrence is None:
        return subject.pn
    found = occurrence_of(placed, subject.occurrence, f"{where}/occurrence", pn=subject.pn)
    return found if isinstance(found, Finding) else found.pn


def _subjects_parts(
    placed: Inventory, subjects: Sequence[Subject] | None, where: tuple[str | int, ...]
) -> tuple[set[str], list[Finding]]:
    parts: set[str] = set()
    findings: list[Finding] = []
    for index, subject in enumerate(subjects or []):
        found = _subject_part(placed, subject, pointer(*where, "subjects", index))
        if isinstance(found, Finding):
            findings.append(found)
        elif found is not None:
            parts.add(found)
    return parts, findings


def _visibility_parts(
    placed: Inventory, requirement: requirements_schema.Requirement, where: tuple[str | int, ...]
) -> tuple[set[str], list[Finding]]:
    """The parts of a requirement's visibility bindings: each window and target part reference resolves to one
    occurrence."""
    parts: set[str] = set()
    findings: list[Finding] = []
    for index, binding in enumerate(requirement.visibility or []):
        for side in ("window", "targets"):
            for position, part in enumerate(getattr(binding, side)):
                at = pointer(*where, "visibility", index, side, position)
                found = occurrence_of(placed, part.root, at)
                if isinstance(found, Finding):
                    findings.append(found)
                else:
                    parts.add(found.pn)
    return parts, findings


def requirement_parts(requirements: Requirements, placed: Inventory) -> RequirementParts:
    """Each requirement's and preference's parts: every PN a subject names, with the occurrence a subject names
    checked to be of that PN, and every part a visibility binding's `@occurrence` or PN resolves to."""
    parts: dict[str, tuple[str, ...]] = {}
    findings: list[Finding] = []
    for number, preference in enumerate(requirements.preferences or []):
        on, problems = _subjects_parts(placed, preference.subjects, ("preferences", number))
        parts[preference.id] = tuple(sorted(on))
        findings.extend(problems)
    for number, requirement in enumerate(requirements.requirements):
        where = ("requirements", number)
        on, problems = _subjects_parts(placed, requirement.subjects, where)
        seen, more = _visibility_parts(placed, requirement, where)
        parts[requirement.id] = tuple(sorted(on | seen))
        findings.extend(problems + more)
    return RequirementParts(parts, tuple(findings))
