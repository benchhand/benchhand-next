# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""What the selection rules read: the typed record's profiles and candidates, indexed once, and the parts each
requirement is on (spec 013 FR-014, FR-025). The record is read by `selection.reader`, and requirements resolve to
parts through `selection.occurrences`; this module opens no file and walks no assembly of its own."""

from __future__ import annotations

from dataclasses import dataclass

from benchhand_contracts.models.record import (
    manufacturing_capabilities_schema as capabilities_schema,
)
from benchhand_contracts.models.record import (
    manufacturing_materials_schema as materials_schema,
)
from benchhand_contracts.models.record import (
    manufacturing_selection_schema as selection_schema,
)
from benchhand_contracts.models.record import part_schema, product_schema

from benchhand_core.record.model import Record
from benchhand_core.record.selection.occurrences import RequirementParts, placement, requirement_parts
from benchhand_core.record.selection.rules.links import (
    interface_ends,
    interface_links,
    load_links,
    part_links,
)

MaterialProfile = materials_schema.Profile
CapabilityProfile = capabilities_schema.Profile
Candidate = selection_schema.Candidate
CandidatePart = selection_schema.CandidatePart
Step = selection_schema.Step
Part = part_schema.BenchhandPartRecordDesignPartsPnPartYaml
SelectionDocument = (
    selection_schema.BenchhandMaterialProcessAndArchitectureSelectionDesignManufacturingSelectionYaml
)
MaterialsDocument = materials_schema.BenchhandMaterialProfilesDesignManufacturingMaterialsYaml
CapabilitiesDocument = (
    capabilities_schema.BenchhandManufacturingCapabilityProfilesDesignManufacturingCapabilitiesYaml
)


@dataclass(frozen=True)
class PartView:
    """One part of one candidate, with the part record it names. `part` is None when the record holds none,
    which is the case for a part the candidate proposes."""

    candidate: Candidate
    cpart: CandidatePart
    part: Part | None


@dataclass(frozen=True)
class Context:
    """The record as the rules read it. `equipment` is the capability ids the use case lists as available, or None
    when it states no list (unknown or not applicable). `requirement_parts` carries the occurrence resolver's
    findings. `part_requirements` is the requirement ids each record part's intent names, or an interface that
    ends at it, and `interface_requirements` those each interface's functional contract names. `linked` is
    every requirement id any of them names; a candidate's own proposed parts are not in it, as they belong to
    that candidate alone."""

    record: Record
    materials: dict[str, MaterialProfile]
    capabilities: dict[str, CapabilityProfile]
    equipment: frozenset[str] | None
    requirement_parts: RequirementParts
    part_requirements: dict[str, frozenset[str]]
    interface_requirements: dict[str, frozenset[str]]
    linked: frozenset[str]

    @property
    def candidates(self) -> list[Candidate]:
        document = self.record.manufacturing.get("selection")
        return document.candidates if isinstance(document, SelectionDocument) else []


def _materials(record: Record) -> dict[str, MaterialProfile]:
    document = record.manufacturing.get("materials")
    return {} if not isinstance(document, MaterialsDocument) else {p.id: p for p in document.profiles}


def _capabilities(record: Record) -> dict[str, CapabilityProfile]:
    document = record.manufacturing.get("capabilities")
    return {} if not isinstance(document, CapabilitiesDocument) else {p.id: p for p in document.profiles}


def _equipment(record: Record) -> frozenset[str] | None:
    listed = record.product.use_case.capability.equipment
    return frozenset(listed.root) if isinstance(listed, product_schema.Equipment) else None


def _interface_requirements(record: Record) -> dict[str, frozenset[str]]:
    return {i.id: frozenset(interface_links(i)) for i in record.interfaces.interfaces}


def _part_requirements(record: Record) -> dict[str, frozenset[str]]:
    loads = load_links(record.product.use_case.loads)
    found = {pn: part_links(part, loads) for pn, part in record.parts.items()}
    for interface in record.interfaces.interfaces:
        for end in interface_ends(interface):
            found.setdefault(end, set()).update(interface_links(interface))
    return {pn: frozenset(ids) for pn, ids in found.items()}


def context(record: Record) -> Context:
    """The rules' view of `record`."""
    parts = requirement_parts(record.requirements, record.interfaces, placement(record))
    by_part = _part_requirements(record)
    by_interface = _interface_requirements(record)
    linked = frozenset().union(*by_part.values(), *by_interface.values())
    return Context(
        record,
        _materials(record),
        _capabilities(record),
        _equipment(record),
        parts,
        by_part,
        by_interface,
        linked,
    )
