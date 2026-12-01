# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The record as the flow engine reads it for an evaluation (spec 001, FR-007; ledger 002-M4).

Every record file is validated against its contract through the record store's read (`record/store.py`,
`read_record`) before the engine builds an activation from it. A malformed record gives its findings and no
record, never an exception. Each finding names its file by its project-relative path, with a fixed message: no
value of the file, no parser text and no operating-system text reaches it (FR-064).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from benchhand_contracts import Finding

from benchhand_core.record import documents
from benchhand_core.record.contracts import shown_location
from benchhand_core.record.errors import (
    RecordColumnError,
    RecordError,
    RecordMissingError,
    RecordReadError,
    RecordRowWidthError,
    RecordSchemaError,
    RecordVersionError,
)
from benchhand_core.record.finding import error
from benchhand_core.record.formats import FormatError, parse_yaml
from benchhand_core.record.model import Record
from benchhand_core.record.store import RECORD_VERSION, read_record, read_text

UNVALIDATED = "flow.record.unvalidated"

_MESSAGES: dict[type[RecordError], str] = {
    RecordMissingError: "this required record file is missing",
    RecordReadError: "this record file can't be read as its format",
    RecordVersionError: f"this record_version isn't one this release reads; it reads record_version {RECORD_VERSION}",
    RecordColumnError: "this CSV file's header doesn't match its contract",
    RecordRowWidthError: "this CSV row has another number of fields than the header",
}


@dataclass(frozen=True)
class EvaluationRecord:
    """The validated record, or None with the findings of every file that didn't read or meet its contract."""

    record: Record | None
    findings: tuple[Finding, ...]


def _findings(record_error: RecordError) -> list[Finding]:
    if isinstance(record_error, RecordSchemaError):
        return [
            error(
                record_error.code,
                record_error.path,
                f"this value breaks {shown_location(violation.schema_path) or 'its contract'}",
                pointer=violation.public_pointer,
            )
            for violation in record_error.violations
        ]
    message = _MESSAGES.get(type(record_error), "this record file doesn't meet its contract")
    pointer = "/record_version" if isinstance(record_error, RecordVersionError) else None
    line = record_error.line if isinstance(record_error, RecordRowWidthError) else None
    return [error(record_error.code, record_error.path, message, pointer=pointer, line=line)]


def _version_finding(root: Path) -> Finding | None:
    # The record version first, judged here without formatting the value: the store's version error quotes it,
    # and a value that can't be formatted, such as a huge integer, would raise.
    try:
        product: Any = parse_yaml(read_text(root, documents.PRODUCT.path))
    except (RecordError, FormatError):
        return None  # read_record reports the file.
    found = product.get("record_version") if isinstance(product, dict) else None
    if isinstance(found, int) and not isinstance(found, bool) and found == RECORD_VERSION:
        return None
    message = _MESSAGES[RecordVersionError]
    return error(RecordVersionError.code, documents.PRODUCT.path, message, pointer="/record_version")


def read_evaluation_record(root: Path) -> EvaluationRecord:
    """The record of the project at `root`, validated before any evaluation reads it."""
    version = _version_finding(root)
    if version is not None:
        return EvaluationRecord(None, (version,))
    try:
        read = read_record(root)
    except (ValueError, RecursionError):
        # A value no validator can judge; the store raises before it can name the file.
        message = "the record can't be validated, so no evaluation reads it"
        return EvaluationRecord(None, (error(UNVALIDATED, documents.HW, message),))
    if read.errors:
        return EvaluationRecord(None, tuple(finding for found in read.errors for finding in _findings(found)))
    return EvaluationRecord(read.record(), ())
