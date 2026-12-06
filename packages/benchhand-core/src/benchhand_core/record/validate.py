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
from benchhand_core.record.errors import RecordMissingError, RecordTransactionError
from benchhand_core.record.finding import Finding, info
from benchhand_core.record.model import Requirements, as_json
from benchhand_core.record.rules import (
    assembly_steps,
    bom,
    commitments,
    criteria_drift,
    decisions,
    drawing,
    evidence_anchor,
    evidence_cells,
    interfaces,
    nesting,
    retention,
    role_checks,
    stage_documents,
    trials,
    urls,
    verification,
    visibility,
)
from benchhand_core.record.rules.assembly import Inventory, inventory, joints
from benchhand_core.record.rules.completeness import (
    BOM_REFUSED_REASON,
    BOM_ROW_CHECK,
    UNUSED_CHECK,
    resolution,
    unread_parts,
)
from benchhand_core.record.rules.completeness import check as completeness_check
from benchhand_core.record.rules.margins import check as margins_check
from benchhand_core.record.rules.retention import check as retention_check
from benchhand_core.record.rules.stage_documents import StageOutputs
from benchhand_core.record.rules.visibility import check as visibility_check
from benchhand_core.record.store import RecordRead, VerificationMatrix, read_record

CHECK_SKIPPED = "record.check_skipped"
PLACEMENT_CHECK = "assembly placement check"  # the inventory, nesting, joints and assembly steps
BOM_CHECK = "BOM check"
PART_DRAWING_CHECK = "part drawing check"
PART_DECISION_CHECK = "part decision-reference check"  # the decisions each part.yaml cites


def _build_facts(read: RecordRead, placed: Inventory) -> assembly_steps.BuildFacts | None:
    """The roles and subassemblies the bench rules read; none from a refused inventory, which gives no build state."""
    if read.assembly is None or placed.refused:
        return None
    return assembly_steps.build_facts(read.assembly, read.parts, placed)


def _placement(read: RecordRead) -> tuple[Inventory | None, list[Finding]]:
    if read.assembly is None:
        return None, []
    placed, findings = inventory(read.assembly, read.parts, read.refused_parts)
    if placed.too_large:
        return placed, findings
    steps = assembly_steps.validator_findings(as_json(read.assembly), placed, _build_facts(read, placed))
    nested = nesting.check(read.assembly, placed)
    steps += assembly_steps.direction_frame_findings(as_json(read.assembly), placed, nested)
    steps += assembly_steps.envelope_findings(as_json(read.assembly), placed)
    return placed, findings + nested + joints(read.assembly, placed) + steps


def _verification(root: Path, matrix: VerificationMatrix, requirements: Requirements | None) -> list[Finding]:
    """The matrix's skips, then, when requirements.yaml read, the matrix against it, then its evidence cells."""
    findings = verification.contract_skips(matrix)
    if requirements is not None:
        findings.extend(verification.check(matrix, requirements))
        findings.extend(criteria_drift.check(matrix, requirements))
    findings.extend(evidence_cells.check(root, matrix))
    return findings


def _part_rules(read: RecordRead) -> list[Finding]:
    """The rules whose input holds the part records or the inventory built from them, in validate's order. The
    clearance-margin check reads neither and keeps its place among them."""
    placed, findings = _placement(read)
    resolved = resolution(read, placed)
    if resolved is not None and read.assembly is not None:
        findings.extend(role_checks.check(read.assembly, resolved, unread_parts(read, resolved)))
    if read.interfaces is not None and placed is not None:
        findings.extend(interfaces.check(read.interfaces, placed))
    if read.interfaces is not None:
        findings.extend(interfaces.existing_check(read.interfaces, read.parts, read.refused_parts, placed))
    findings.extend(retention_check(read, placed))
    findings.extend(margins_check(read))
    findings.extend(visibility_check(read, placed))
    findings.extend(completeness_check(read, placed, resolved))
    if read.bom is not None:
        findings.extend(bom.check(read.bom, read.parts, placed, read.refused_parts, resolved))
    elif documents.BOM.path in read.refused_paths:
        findings.append(info(CHECK_SKIPPED, documents.BOM.path, f"{BOM_CHECK} skipped: {BOM_REFUSED_REASON}"))
    return findings


# The checks whose input holds the part records, each named as skipped when design/parts is past MAX_PART_FOLDERS.
PART_CHECKS = (
    PLACEMENT_CHECK,
    interfaces.CHECK,
    retention.CHECK,
    visibility.CHECK,
    UNUSED_CHECK,
    BOM_ROW_CHECK,
    BOM_CHECK,
    PART_DRAWING_CHECK,
    PART_DECISION_CHECK,
)


def _part_skips() -> list[Finding]:
    """One skip per check of PART_CHECKS: past the part-folder limit no part record was read, so each would judge
    a partial record. Its one fault is the reader's `record.too_large` (FR-026, FR-027)."""
    why = f"{documents.PARTS_DIR} is past its part-folder limit, so no part record was read"
    return [info(CHECK_SKIPPED, documents.PARTS_DIR, f"{check} skipped: {why}") for check in PART_CHECKS]


def validate(root: Path, *, stage_outputs: StageOutputs | None = None) -> list[Finding]:
    """Every finding on the record of the project at `root`; an error blocks, a warning or info never does.

    `stage_outputs` maps each record document to the stage that produces it, from the loaded flow (FR-014): a
    missing document is a finding only from that stage on, and with no readable product.yaml the check is named as
    skipped. With no map, every missing document is a finding at every stage, and part records are needed from the
    layout stage on. With design/parts past its part-folder limit, the rules on the part records don't run and are
    named as skipped."""
    if not (root / documents.DESIGN).is_dir():
        return RecordMissingError(documents.DESIGN, "the project has no design/ directory").findings()
    read = read_record(root)
    unsettled = [found for found in read.errors if isinstance(found, RecordTransactionError)]
    if unsettled:  # an open, interrupted or changing transaction: the record is not judged, and never valid
        return [finding for found in unsettled for finding in found.findings()]
    findings = stage_documents.check(read, stage_outputs)
    findings.extend(decisions.check(read))
    findings.extend(urls.check(read))
    if read.parts_too_large:
        findings.extend([*_part_skips(), *margins_check(read)])
    else:
        findings.extend(_part_rules(read))
    if read.matrix is not None:
        findings.extend(_verification(root, read.matrix, read.requirements))
        findings.extend(
            verification.decision_references(read.matrix, read.decisions, read.unreadable_decisions)
        )
    if read.product is not None:
        findings.extend(commitments.check(read.product))
        # Past the part-folder limit no part record was read, so only product.yaml's own drawing check runs.
        findings.extend(drawing.check(read.product, read.parts))
        findings.extend(evidence_anchor.check(root, read))
    if read.trials is not None:
        # a refused decision's record exists, so a trial citing it is no unknown decision (FR-026)
        known = read.decisions.keys() | read.refused_decisions
        findings.extend(trials.check(read.trials, trials.UNSERVED_SEALS, known))
    return findings
