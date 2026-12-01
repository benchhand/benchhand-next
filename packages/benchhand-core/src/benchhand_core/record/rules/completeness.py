# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Completeness (FR-016 to FR-018): the part folders no occurrence uses, and the placed part numbers with no BOM
row. `completeness` is the one definition that validate and the build call, so both give one verdict, and the two
message functions are the words both use. `check` gives validate's findings.

A check runs only on inputs that read (FR-043). When assembly.yaml doesn't read or its inventory is refused,
neither check runs; when bom.csv doesn't read, the BOM-row check doesn't run. Each check that doesn't run, with
something to check, is named by one `record.check_skipped` (FR-027). A missing input never counts as empty. A part
folder whose part.yaml doesn't read has the reader's finding, so neither check sees it (FR-026). A placed part
number with no part record has the assembly rule's finding, or is the template's placeholder, so it needs no BOM
row. A finding names part numbers and record paths only (FR-040).
"""

from __future__ import annotations

from dataclasses import dataclass

from benchhand_core.record import documents
from benchhand_core.record.finding import Finding, error, info
from benchhand_core.record.rules.assembly import Inventory
from benchhand_core.record.store import RecordRead

ASSEMBLY = documents.ASSEMBLY.path
BOM = documents.BOM.path
UNUSED_PART = "record.unused_part"
MISSING_PART = "bom.missing_part"
UNUSED_CHECK = "unused-part-folder check"
BOM_ROW_CHECK = "BOM-row check"


@dataclass(frozen=True)
class Completeness:
    """The part numbers each check reports, or None for a check that didn't run because an input didn't read."""

    unused_parts: frozenset[str] | None
    missing_bom_rows: frozenset[str] | None


def part_folder(pn: str) -> str:
    return f"{documents.PARTS_DIR}/{pn}"


def unused_part_message(pn: str) -> str:
    return f"part folder {part_folder(pn)} is used by no occurrence in {ASSEMBLY}"


def missing_bom_row_message(pn: str) -> str:
    return f"{pn} is placed in {ASSEMBLY} but has no row in {BOM}"


def _placed_parts(read: RecordRead, placed: Inventory) -> frozenset[str]:
    """The placed part numbers that need a BOM row: each one placed with a part record."""
    # STUB(bhn-cc12): every occurrence counts as product until spec 006's role resolver gives each its role;
    # then only a product or kit occurrence places its part number.
    return frozenset(
        occurrence.pn for occurrence in placed.occurrences.values() if occurrence.pn in read.parts
    )


def completeness(read: RecordRead, placed: Inventory | None) -> Completeness:
    """The unused part folders and the placed part numbers with no BOM row of the record `read`; `placed` is its
    assembly's inventory, or None when assembly.yaml did not read."""
    if placed is None or placed.refused:
        return Completeness(unused_parts=None, missing_bom_rows=None)
    used = {occurrence.pn for occurrence in placed.occurrences.values()}
    unused = frozenset(pn for pn in read.parts if pn not in used)
    if read.bom is None:
        return Completeness(unused_parts=unused, missing_bom_rows=None)
    rows = {row.pn for row in read.bom}
    return Completeness(unused_parts=unused, missing_bom_rows=_placed_parts(read, placed) - rows)


def _skipped(check: str, path: str, why: str) -> Finding:
    return info("record.check_skipped", path, f"{check} skipped: {why}")


def _skips(read: RecordRead, placed: Inventory | None) -> list[Finding]:
    """The checks `completeness` didn't run that had something to check: a part record, or a placed part."""
    if placed is None or placed.refused:
        if not read.parts:
            return []
        why = f"{ASSEMBLY} doesn't read" if placed is None else f"{ASSEMBLY}'s occurrences don't normalize"
        return [_skipped(UNUSED_CHECK, ASSEMBLY, why), _skipped(BOM_ROW_CHECK, ASSEMBLY, why)]
    if read.bom is None and _placed_parts(read, placed):
        return [_skipped(BOM_ROW_CHECK, BOM, f"{BOM} doesn't read")]
    return []


def check(read: RecordRead, placed: Inventory | None) -> list[Finding]:
    """Validate's completeness findings: one per unused part folder and per placed part number with no BOM row,
    and one skip per check that didn't run."""
    result = completeness(read, placed)
    findings = _skips(read, placed)
    for pn in sorted(result.unused_parts or ()):
        findings.append(error(UNUSED_PART, part_folder(pn), unused_part_message(pn), subject=pn))
    for pn in sorted(result.missing_bom_rows or ()):
        findings.append(error(MISSING_PART, BOM, missing_bom_row_message(pn), subject=pn))
    return findings
