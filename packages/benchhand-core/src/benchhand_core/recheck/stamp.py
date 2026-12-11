# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The recheck stamp, ``.benchhand/recheck.json``: the evidence of the staged record bound to the staged gate
decision that approved its stage, never to a date (spec 013, FR-032, FR-033, FR-045, FR-047, FR-048, FR-062,
FR-064, FR-071, FR-073, FR-079).

``stamp`` pins one staged snapshot through ``RecheckGit`` (HEAD, the index tree, HEAD again) and reads every
record file as a blob of that tree, so neither an unstaged edit nor an edit made and undone while it runs
changes what it stamps. It refuses a stray file, a snapshot past a read limit, a record without its staged
gate decision, and an evidence packet that FR-033 forbids. Only then does it replace the stamp whole, while
the caller holds the project lock. A refusal is one finding, and it writes nothing.

The staged decision is the approved gate decision of the pinned tree whose transition leads to the stage the
pinned ``product.yaml`` names; of several, the highest id. The packet is the evidence assessment of the
version that decision names, and it must be the assessment the decision approved: its canonical digest equals
the decision's ``evidence_sha256``."""

from __future__ import annotations

import hashlib
import json
import tempfile
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from benchhand_contracts import EvidenceAssessment, Finding
from benchhand_contracts.models.common.finding_schema import Severity
from benchhand_contracts.models.record.common_schema import Stage
from benchhand_contracts.models.record.decision_schema import GateDecision, Status
from benchhand_contracts.models.record.evidence_assessment_schema import BuildStaleness, EvidenceResult
from benchhand_contracts.models.record.recheck_stamp_schema import (
    BenchhandRecheckStampRecheckJsonProvisional as RecheckStamp,
)

from benchhand_core.middleware.digest import canonical_sha256
from benchhand_core.recheck.git import GitRefusal, RecheckGit, TrackedFile
from benchhand_core.record import documents
from benchhand_core.record.errors import RecordError
from benchhand_core.record.evidence.assess import assess
from benchhand_core.record.evidence.reader import read_built_version
from benchhand_core.record.model import Record
from benchhand_core.record.store import load_record
from benchhand_core.storage.atomic import write_atomic
from benchhand_core.storage.inside import inside
from benchhand_core.storage.lock import ProjectLock

__all__ = [
    "DECISION_NOT_STAGED",
    "PACKET_REFUSED",
    "STAMP_PATH",
    "STRAY_FILE",
    "Assessor",
    "PinnedRecord",
    "RecheckStamp",
    "StagedDecision",
    "assessment_sha256",
    "pinned_assessment",
    "stamp",
]

STAMP_PATH = ".benchhand/recheck.json"
"""The stamp, relative to the project folder: tool state outside the record folder (FR-045)."""

DECISION_NOT_STAGED = "recheck.decision_not_staged"
PACKET_REFUSED = "recheck.packet_refused"
STRAY_FILE = "recheck.stray_file"

_SUBJECT = "recheck"
_DUE_UNKNOWN = frozenset(
    {EvidenceResult.unknown, EvidenceResult.not_assessed, EvidenceResult.planned, EvidenceResult.stale}
)
_STAGES = list(Stage)


@dataclass(frozen=True)
class StagedDecision:
    """The staged gate decision a stamp binds: the stage its transition leads to, its gate and its id, and the
    version and evidence digest it approved.

    STUB(bhn-3l97n): the stamp binds the decision by stage, gate and id; it copies the decision's transition
    once that swap lands."""

    stage: Stage
    gate: str
    id: str
    version: str | None
    evidence_sha256: str | None


@dataclass(frozen=True)
class PinnedRecord:
    """The record of the pinned snapshot: ``root`` is a scratch project folder holding only the snapshot's
    blobs, ``record`` the record loaded from there, and ``decision`` its staged gate decision."""

    root: Path
    record: Record
    decision: StagedDecision


Assessor = Callable[[PinnedRecord, date], EvidenceAssessment]
"""Spec 007's evidence assessment of a pinned record on a day. Any exception it raises refuses the stamp."""


def pinned_assessment(pinned: PinnedRecord, today: date) -> EvidenceAssessment:
    """Spec 007's assessment of the version the staged decision names, over the pinned blobs only.

    STUB(bhn-mol-opew.5): spec 007's assessment reads a project folder, not a blob source, so it reads the
    scratch folder the pinned blobs were written to. The sealed versions aren't in that folder, so the built
    version doesn't read and the stamp refuses; it fails closed until the blob source lands."""
    if pinned.decision.version is None:
        raise ValueError("the staged decision names no version")
    built = read_built_version(pinned.root, pinned.record, pinned.decision.version, shipped_guidelines=None)
    return assess(pinned.record, built, today)


def assessment_sha256(assessment: EvidenceAssessment) -> str:
    """The assessment's canonical digest: the sha256 of its RFC 8785 JSON, as a gate decision's
    ``evidence_sha256`` holds it (spec 012, FR-032)."""
    return canonical_sha256(assessment.to_wire())


def stamp(
    root: Path, lock: ProjectLock, *, today: date, assessor: Assessor = pinned_assessment
) -> RecheckStamp | Finding:
    """Stamp the staged record of the project at ``root`` while ``lock``, its held project lock, is held, and
    return the written stamp; or return the one finding that refuses it, having written nothing."""
    lock.check(root)
    git = RecheckGit(root)
    snapshot = git.capture_staged(documents.DESIGN)
    if isinstance(snapshot, GitRefusal):
        return snapshot.finding()
    if snapshot.stray_files:
        return _stray(snapshot.stray_files)
    blobs = _read_blobs(git, snapshot.files)
    if isinstance(blobs, Finding):
        return blobs
    with tempfile.TemporaryDirectory(prefix="benchhand-recheck-") as scratch:
        pinned = _pinned(Path(scratch), blobs)
        if isinstance(pinned, Finding):
            return pinned
        assessed = _assessed(assessor, pinned, today)
    if isinstance(assessed, Finding):
        return assessed
    refusal = packet_refusal(assessed, pinned.decision)
    if refusal is not None:
        return refusal
    written = _stamp_of(pinned.decision, snapshot.files, blobs, assessed)
    write_atomic(inside(root, STAMP_PATH), _stamp_bytes(written))
    return written


def packet_refusal(assessment: EvidenceAssessment, decision: StagedDecision) -> Finding | None:
    """The FR-033 refusal of ``assessment`` as the packet of ``decision``, or None when it may be stamped. A value
    that is missing, or can't be compared, refuses."""
    if decision.version is None or assessment.version != decision.version:
        message = f"the packet judged {assessment.version}, not the version decision {decision.id} approved"
        return _packet("version", message)
    if assessment.build_staleness is not BuildStaleness.computed:
        return _packet("build_staleness", "the packet's build staleness wasn't computed")
    if decision.evidence_sha256 is None or assessment_sha256(assessment) != decision.evidence_sha256:
        message = f"the packet isn't the evidence assessment decision {decision.id} approved"
        return _packet("evidence_sha256", message)
    if not assessment.complete:
        return _packet("complete", "the packet is a partial check (complete: false); run the full check")
    if assessment.critical:
        return _packet("critical", "the packet holds an unresolved critical finding")
    return _due_refusal(assessment, decision.stage)


def _due_refusal(assessment: EvidenceAssessment, stage: Stage) -> Finding | None:
    """A due obligation with a blocking or an unknown result: one due at or before ``stage`` in flow order."""
    for status in assessment.statuses:
        obligation = status.obligation
        if _STAGES.index(obligation.stage) > _STAGES.index(stage):
            continue
        if status.result is EvidenceResult.fail or status.result in _DUE_UNKNOWN:
            message = f"obligation {obligation.id} is due and its result is {status.result.value}"
            return _packet(str(obligation.id), message)
    return None


def _read_blobs(git: RecheckGit, files: tuple[TrackedFile, ...]) -> dict[str, bytes] | Finding:
    blobs: dict[str, bytes] = {}
    for file in files:
        data = git.read(file)
        if isinstance(data, GitRefusal):
            return data.finding()
        blobs[file.path] = data
    return blobs


def _pinned(scratch: Path, blobs: Mapping[str, bytes]) -> PinnedRecord | Finding:
    """The pinned record: the blobs written under ``scratch``, loaded, and its staged gate decision."""
    for path, data in blobs.items():
        target = inside(scratch, path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    try:
        record = load_record(scratch)
    except RecordError as refused:
        return refused.findings()[0]
    decision = _staged_decision(record)
    if decision is None:
        message = "no approved gate decision in the index leads to the staged stage; stage the decision and the advance"
        return _finding(DECISION_NOT_STAGED, message, path=documents.PRODUCT.path)
    return PinnedRecord(scratch, record, decision)


def _staged_decision(record: Record) -> StagedDecision | None:
    """The highest-id approved gate decision whose transition leads to the record's stage, with a version."""
    stage = record.product.flow.stage
    approving = [
        decision.front
        for decision in record.decisions.values()
        if isinstance(decision.front, GateDecision)
        and decision.front.status is Status.approved
        and decision.front.transition is not None
        and decision.front.transition.to == stage
    ]
    if not approving:
        return None
    front = max(approving, key=lambda found: found.id)
    if front.version is None:
        return None
    return StagedDecision(stage, front.gate, front.id, front.version, front.evidence_sha256)


def _assessed(assessor: Assessor, pinned: PinnedRecord, today: date) -> EvidenceAssessment | Finding:
    try:
        return assessor(pinned, today)
    except Exception:  # noqa: BLE001 - any failure of the assessment refuses the stamp (fail closed)
        return _packet("assessment", "the evidence assessment of the staged record can't be formed")


def _stamp_of(
    decision: StagedDecision,
    files: tuple[TrackedFile, ...],
    blobs: Mapping[str, bytes],
    assessment: EvidenceAssessment,
) -> RecheckStamp:
    manifest = {
        file.path: {"blob": file.blob, "sha256": hashlib.sha256(blobs[file.path]).hexdigest()}
        for file in files
    }
    return RecheckStamp.model_validate(
        {
            "stage": decision.stage,
            "gate": decision.gate,
            "decision": decision.id,
            "version": assessment.version,
            "manifest_sha256": assessment.manifest_sha256,
            "manifest": manifest,
            "expected_sha256": assessment.expected_sha256,
            "assessment_sha256": assessment_sha256(assessment),
        }
    )


def _stamp_bytes(written: RecheckStamp) -> bytes:
    wire = written.model_dump(mode="json", by_alias=True, exclude_none=True)
    return (json.dumps(wire, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode()


def _stray(paths: tuple[str, ...]) -> Finding:
    first = sorted(paths)[0]
    message = f"{len(paths)} untracked file(s) under {documents.DESIGN}/, first {first}; add or ignore them"
    return _finding(STRAY_FILE, message)


def _packet(subject: str, message: str) -> Finding:
    return _finding(PACKET_REFUSED, message, subject=subject)


def _finding(code: str, message: str, *, subject: str = _SUBJECT, path: str | None = None) -> Finding:
    fields = {"code": code, "severity": Severity.error, "message": message}
    return Finding.model_validate(
        {**fields, "path": path} if path is not None else {**fields, "subject": subject}
    )
