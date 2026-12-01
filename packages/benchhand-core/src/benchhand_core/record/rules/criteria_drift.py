# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""verification.csv criteria against requirements.yaml: a row whose criteria don't start with its requirement's
current criteria has drifted (FR-004, research R5).

Both texts are stripped of surrounding whitespace before the comparison, so a trailing newline in a spreadsheet
cell is no drift; case and inner spacing count, as they can change a criterion's meaning. A row that extends its
requirement's criteria is clean, and an empty requirement criteria is a prefix of anything. A row the comparison
can't judge is another rule's finding: a requirement or criteria cell that breaks the row contract is the
reader's, and a row naming an unknown requirement is `verification.unknown_requirement`. A requirement id given
twice in requirements.yaml is compared by its first entry, as `requirements.duplicate` names the second. The
caller runs this only when requirements.yaml read (FR-026)."""

from __future__ import annotations

from benchhand_core.record import documents
from benchhand_core.record.finding import Finding, error, info, pointer
from benchhand_core.record.model import Requirements
from benchhand_core.record.store import VerificationMatrix

VERIFICATION = documents.VERIFICATION.path
REQUIREMENTS = documents.REQUIREMENTS.path
CHECK = "verification criteria drift"
COMPARED = ("requirement", "criteria")  # the columns the comparison reads


def _skips(matrix: VerificationMatrix) -> list[Finding]:
    """One skip for each compared column the header lacks or names twice (FR-027)."""
    unusable = dict.fromkeys(matrix.missing, "missing") | dict.fromkeys(
        matrix.duplicated, "named more than once"
    )
    return [
        info(
            "record.check_skipped",
            VERIFICATION,
            f"the {CHECK} check is skipped: the column {column} is {unusable[column]}",
            line=1,
            subject=column,
        )
        for column in COMPARED
        if column in unusable
    ]


def _current_criteria(requirements: Requirements) -> dict[str, str]:
    """Each requirement id's criteria, stripped, from its first entry."""
    current: dict[str, str] = {}
    for requirement in requirements.requirements:
        current.setdefault(requirement.id, requirement.verification.criteria.strip())
    return current


def _drifted(requirement: str, index: int) -> Finding:
    # STUB(bhn-i1k9): quote both texts through the FR-040 safe-text helper
    message = (
        f"the criteria of the {requirement} row don't start with {requirement}'s current criteria in "
        f"{REQUIREMENTS}: re-base the row on the requirement's text"
    )
    at = pointer(index, "criteria")
    return error("verification.criteria_drift", VERIFICATION, message, pointer=at, subject=requirement)


def check(matrix: VerificationMatrix, requirements: Requirements) -> list[Finding]:
    """Each row whose criteria drifted from its requirement's current criteria, one finding each."""
    skips = _skips(matrix)
    if skips:
        return skips
    current = _current_criteria(requirements)
    findings = []
    for row in matrix.rows:
        requirement, criteria = row.cells.get("requirement"), row.cells.get("criteria")
        if not isinstance(requirement, str) or not isinstance(criteria, str) or requirement not in current:
            continue
        if not criteria.strip().startswith(current[requirement]):
            findings.append(_drifted(requirement, row.index))
    return findings
