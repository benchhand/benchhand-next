# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The record as the flow engine reads it for an evaluation (spec 001, FR-007; ledger 002-M4).

Every flow read first settles an earlier release's `.benchhand/flow/commits/` (`settle_legacy_state`, security
cut S13), and a refusal of that settle is the read's one result. Every record file is validated against its contract through the record store's read (`record/store.py`,
`read_record`) before the engine builds an activation from it. A malformed record gives its findings and no
record, never an exception. Each finding names its file by its project-relative path, with a fixed message: no
value of the file, no parser text and no operating-system text reaches it (FR-064).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from benchhand_contracts import Finding, violations

from benchhand_core.flow.findings import LEGACY_KEPT_SAVE, LEGACY_SET_ASIDE, UNVALIDATED
from benchhand_core.flow.legacy_settle import SettleResult, settle_legacy_flow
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
from benchhand_core.record.finding import error, info
from benchhand_core.record.model import Record
from benchhand_core.record.store import RECORD_VERSION, read_record, record_lock
from benchhand_core.storage.layout import ProjectLayout
from benchhand_core.storage.lock import BUSY

_MESSAGES: dict[type[RecordError], str] = {
    RecordMissingError: "this required record file is missing",
    RecordReadError: "this record file can't be read as its format",
    RecordVersionError: f"this record_version isn't one this release reads; it reads record_version {RECORD_VERSION}",
    RecordColumnError: "this CSV file's header doesn't match its contract",
    RecordRowWidthError: "this CSV row has another number of fields than the header",
}
_SET_ASIDE_NOTICE = (
    "an earlier release's flow write left this copy beside a record file; benchhand no longer reads it, so keep "
    "or delete it by hand"
)
_KEPT_SAVE_NOTICE = (
    "this decision file holds a save over an earlier release's flow write that never took effect, so it stays"
)


@dataclass(frozen=True)
class EvaluationRecord:
    """The validated record, or None with the findings of every file that didn't read or meet its contract, or
    of the legacy settle that refused the read. `records` are the notices of a legacy settle the read ran first,
    apart from its outcome."""

    record: Record | None
    findings: tuple[Finding, ...]
    records: tuple[Finding, ...] = ()


_PROJECT_PATH = (
    "https://benchhand.github.io/benchhand/contracts/common/finding.schema.json#/$defs/ProjectPath"
)


def safe_path(path: str) -> str:
    """`path`, or its nearest folder that is a valid project path when `path` isn't one, such as a file name with
    a backslash: a finding never carries a name it can't hold, and never the raw name."""
    while path and violations(_PROJECT_PATH, path):
        path = path.rsplit("/", 1)[0] if "/" in path else ""
    return path or documents.DESIGN


def error_findings(record_error: RecordError) -> list[Finding]:
    """The findings of `record_error`, each naming its file by a safe project path, with a fixed message."""
    path = safe_path(record_error.path)
    if isinstance(record_error, RecordSchemaError):
        return [
            error(
                record_error.code,
                path,
                f"this value breaks {shown_location(violation.schema_path) or 'its contract'}",
                pointer=violation.pointer,
            )
            for violation in record_error.violations
        ]
    message = _MESSAGES.get(type(record_error), "this record file doesn't meet its contract")
    pointer = "/record_version" if isinstance(record_error, RecordVersionError) else None
    line = record_error.line if isinstance(record_error, RecordRowWidthError) else None
    return [error(record_error.code, path, message, pointer=pointer, line=line)]


def settle_notices(result: SettleResult) -> tuple[Finding, ...]:
    """One info for each set-aside file and each kept save a legacy settle found, in fixed text by its code, on
    the run that settled."""
    set_asides = (info(LEGACY_SET_ASIDE, safe_path(path), _SET_ASIDE_NOTICE) for path in result.set_asides)
    kept_saves = (info(LEGACY_KEPT_SAVE, safe_path(path), _KEPT_SAVE_NOTICE) for path in result.kept_saves)
    return (*set_asides, *kept_saves)


def settle_legacy_state(root: Path) -> tuple[Finding, ...]:
    """For a flow reader, which takes no lock: when `.benchhand/flow/commits/` is there, settle it under the project
    lock and give its notices; else nothing. A refusal, `storage.busy` or `flow.legacy_state_unresolved`, raises its
    `RecordError`, whose findings are the settle's own, its repair instruction included."""
    if not (ProjectLayout(root).flow / "commits").exists():
        return ()
    with record_lock(root, busy_code=BUSY) as lock:
        return settle_notices(settle_legacy_flow(root, lock=lock))


def read_evaluation_record(root: Path) -> EvaluationRecord:
    """The record of the project at `root`, validated before any evaluation reads it, once an earlier release's
    flow state is settled (`settle_legacy_state`): a settle that refuses gives its own findings and no record.
    Every file is checked, an unsupported record version included, and each error gives its findings."""
    try:
        notices = settle_legacy_state(root)
    except RecordError as refusal:
        return EvaluationRecord(None, tuple(refusal.findings()))
    try:
        read = read_record(root)
        findings = tuple(finding for found in read.errors for finding in error_findings(found))
        record = None if findings else read.record()
    except (ValueError, RecursionError):
        # A value no validator can judge, or a finding the contract refuses: neither names a file safely.
        message = "the record can't be validated, so no evaluation reads it"
        return EvaluationRecord(None, (error(UNVALIDATED, documents.DESIGN, message),), notices)
    return EvaluationRecord(record, findings, notices)
