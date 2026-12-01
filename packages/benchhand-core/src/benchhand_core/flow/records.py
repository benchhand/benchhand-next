# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The record as the flow engine reads it for an evaluation (spec 001, FR-007; ledger 002-M4).

Every record file is validated against its contract through the record store's read (`record/store.py`,
`read_record`) before the engine builds an activation from it. A malformed record gives its findings and no
record, never an exception.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from benchhand_contracts import Finding

from benchhand_core.record.model import Record
from benchhand_core.record.store import read_record


@dataclass(frozen=True)
class EvaluationRecord:
    """The validated record, or None with the findings of every file that didn't read or meet its contract."""

    record: Record | None
    findings: tuple[Finding, ...]


def read_evaluation_record(root: Path) -> EvaluationRecord:
    """The record of the project at `root`, validated before any evaluation reads it."""
    read = read_record(root)
    if read.errors:
        return EvaluationRecord(None, tuple(finding for error in read.errors for finding in error.findings()))
    return EvaluationRecord(read.record(), ())
