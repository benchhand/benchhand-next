# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""validate(): every finding on a project's record, without changing a file.

It reports what reading met (presence, readability, record_version, contracts, part directory names,
decision file names) and the core cross-references between documents that each contract alone cannot state.
"""

from __future__ import annotations

from pathlib import Path

from benchhand_core.record import documents
from benchhand_core.record.errors import RecordMissingError
from benchhand_core.record.finding import Finding
from benchhand_core.record.model import Requirements, as_json
from benchhand_core.record.rules import (
    assembly_steps,
    bom,
    commitments,
    criteria_drift,
    decisions,
    drawing,
    evidence_cells,
    interfaces,
    nesting,
    stage_documents,
    trials,
    verification,
)
from benchhand_core.record.rules.assembly import Inventory, inventory, joints
from benchhand_core.record.rules.completeness import check as completeness_check
from benchhand_core.record.rules.margins import check as margins_check
from benchhand_core.record.rules.retention import check as retention_check
from benchhand_core.record.rules.stage_documents import StageOutputs
from benchhand_core.record.rules.visibility import check as visibility_check
from benchhand_core.record.store import RecordRead, VerificationMatrix, read_record


def _placement(read: RecordRead) -> tuple[Inventory | None, list[Finding]]:
    if read.assembly is None:
        return None, []
    placed, findings = inventory(read.assembly, read.parts)
    if placed.too_large:
        return placed, findings
    steps = assembly_steps.validator_findings(as_json(read.assembly), placed)
    nested = nesting.check(read.assembly, placed)
    steps += assembly_steps.direction_frame_findings(as_json(read.assembly), placed, nested)
    return placed, findings + nested + joints(read.assembly, placed) + steps


def _verification(root: Path, matrix: VerificationMatrix, requirements: Requirements | None) -> list[Finding]:
    """The matrix's skips, then, when requirements.yaml read, the matrix against it, then its evidence cells."""
    findings = verification.contract_skips(matrix)
    if requirements is not None:
        findings.extend(verification.check(matrix, requirements))
        findings.extend(criteria_drift.check(matrix, requirements))
    findings.extend(evidence_cells.check(root, matrix))
    return findings


def validate(root: Path, *, stage_outputs: StageOutputs | None = None) -> list[Finding]:
    """Every finding on the record of the project at `root`; an error blocks, a warning or info never does.

    `stage_outputs` maps each record document to the stage that produces it, from the loaded flow (FR-014): a
    missing document is a finding only from that stage on, and with no readable product.yaml the check is named as
    skipped. With no map, every missing document is a finding at every stage, and part records are needed from the
    layout stage on."""
    if not (root / documents.HW).is_dir():
        return RecordMissingError(documents.HW, "the project has no hw/ directory").findings()
    read = read_record(root)
    findings = stage_documents.check(read, stage_outputs)
    findings.extend(decisions.check(read))
    placed, placement_findings = _placement(read)
    findings.extend(placement_findings)
    if read.interfaces is not None and placed is not None:
        findings.extend(interfaces.check(read.interfaces, placed))
    findings.extend(retention_check(read, placed))
    findings.extend(margins_check(read))
    findings.extend(visibility_check(read, placed))
    findings.extend(completeness_check(read, placed))
    if read.bom is not None:
        findings.extend(bom.check(read.bom, read.parts, placed))
    if read.matrix is not None:
        findings.extend(_verification(root, read.matrix, read.requirements))
        findings.extend(
            verification.decision_references(read.matrix, read.decisions, read.unreadable_decisions)
        )
    if read.product is not None:
        findings.extend(commitments.check(read.product))
        findings.extend(drawing.check(read.product, read.parts))
    if read.trials is not None:
        findings.extend(trials.check(read.trials, trials.UNSERVED_SEALS, read.decisions.keys()))
    return findings
