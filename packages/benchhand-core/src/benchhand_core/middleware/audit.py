# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The audit step (spec 011, FR-034, FR-043 to FR-047, FR-066, FR-068; research R9, R16, R21): one JSON line per
call, written at commit, pruned by age.

At commit the step builds one ``AuditEntry`` from its own allowlist (data-model.md, "Audit entry"): codes and
digests only, the final envelope's status, and for an unknown tool name the sha256 of the name in its place. It
writes the generated model's JSON, one line, to ``<logs zone>/audit/<YYYY-MM-DD>.jsonl`` by the UTC day: in the
project, or under the user state directory for a call with no project (``logs_zone``). The folder is set to mode
0700 and each file to 0600 before each append, whatever the umask or an earlier mode; one that can't be set gives
the warning below and no line (FR-068).

Each append takes ``fcntl.flock(LOCK_EX)`` on the file, waiting at most the lock wait, reads the file's last byte
with ``os.pread`` and writes a newline first when the file doesn't end in one, so a torn tail from any process or
an earlier run stays one unreadable line and never joins the entry. The line then goes out in one ``os.write`` on
the file opened ``O_APPEND``; the descriptor holds no buffer, so nothing waits to be flushed. A lock not taken in
time, a write that fails or writes part of the line adds the warning ``chain.audit.not_written`` and keeps the
call's status and payload (FR-034). Its message is fixed text and the errno name, never a path or the OS's text.

The first entry the chain writes to an audit folder first removes the files of that folder older than the
retention setting (FR-047). The audit is best-effort local history that isn't tamper-evident, and nothing reads
it (FR-046)."""

from __future__ import annotations

import errno
import fcntl
import os
import re
import stat
import time
from collections.abc import Callable
from datetime import UTC, datetime

from benchhand_contracts import AuditEntry
from benchhand_contracts.models.envelope.envelope_schema import EnvelopeStatus
from benchhand_contracts.models.tool.audit_schema import AuditSettings

from benchhand_core.middleware import findings as codes
from benchhand_core.middleware.digest import arguments_digest
from benchhand_core.middleware.logs_zone import PROJECT_LOGS, open_log_file, open_logs_folder
from benchhand_core.middleware.step import CallContext, CallState, Envelope, JsonObject
from benchhand_core.record.finding import Severity

AUDIT_FOLDER = "audit"
AUDIT_PATH = PROJECT_LOGS / AUDIT_FOLDER
"""The audit folder, relative to the project root; ``logs/audit/`` under the user state directory for a call with
no project (FR-045)."""
# STUB(bhn-p33n): spec 003's logs zone gives the folder.

# STUB(bhn-ektj): spec 009's limit registry gives `audit.retention_days`.
RETENTION_DAYS = 30
RETENTION_DAYS_CEILING = 480
# STUB(bhn-ektj): spec 009's limit registry gives `audit.lock_wait_ms`.
LOCK_WAIT_MS = 1_000
LOCK_WAIT_MS_CEILING = 16_000

_LOCK_POLL_S = 0.005
_AUDIT_FILE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}\.jsonl\Z")
_SECONDS_PER_DAY = 86_400

_LOCKED = "the audit file stayed locked past the lock wait"
_PARTIAL = "the append wrote only part of the line"


def audit_defaults() -> AuditSettings:
    """The audit settings a chain takes when its configuration gives none."""
    return AuditSettings(retention_days=RETENTION_DAYS, lock_wait_ms=LOCK_WAIT_MS)


class _NotWritten(Exception):
    """An append that didn't leave the whole line, with the fixed text that says why."""

    def __init__(self, why: str) -> None:
        super().__init__(why)
        self.why = why


class AuditStep:
    """The chain's audit step, over its settings. It keeps nothing of a call: only the audit folders it has
    pruned since the chain started."""

    def __init__(self, settings: AuditSettings | None = None) -> None:
        chosen = settings or audit_defaults()
        self._retention_days = min(chosen.retention_days, RETENTION_DAYS_CEILING)
        self._lock_wait_s = min(chosen.lock_wait_ms, LOCK_WAIT_MS_CEILING) / 1000
        self._pruned: set[tuple[int, int]] = set()

    def inbound(self, call: CallState) -> Envelope | None:
        return None  # the entry is built at commit, from the final envelope

    def outbound(self, call: CallState) -> None:
        return None

    def commit(self, call: CallState) -> None:
        ended = datetime.now(UTC)
        line = audit_entry(call, ended).to_wire_json().encode("utf-8") + b"\n"
        try:
            self._append(call.context, f"{ended:%Y-%m-%d}.jsonl", line)
        except _NotWritten as failed:
            call.add_finding(_not_written(failed.why))
        except OSError as failed:
            name = errno.errorcode.get(failed.errno or 0, "no errno")
            call.add_finding(_not_written(f"the audit folder or file refused the write ({name})"))

    def _append(self, context: CallContext, name: str, line: bytes) -> None:
        folder = open_logs_folder(context, AUDIT_FOLDER)
        try:
            self._prune_once(folder)
            log = open_log_file(folder, name, readable=True)
        finally:
            os.close(folder)
        try:
            _lock(log, self._lock_wait_s)
            try:
                _append_line(log, line)
            finally:
                fcntl.flock(log, fcntl.LOCK_UN)
        finally:
            os.close(log)

    def _prune_once(self, folder: int) -> None:
        """Remove the audit files older than the retention setting, once per folder since the chain started. The
        folder is known by its device and inode, so two calls that reach one folder by different anchors prune it
        once and two folders under one anchor are each pruned."""
        status = os.fstat(folder)
        identity = (status.st_dev, status.st_ino)
        if identity in self._pruned:
            return
        self._pruned.add(identity)
        prune(folder, self._retention_days)


def prune(folder: int, retention_days: int) -> None:
    """Remove each audit file in ``folder`` last changed more than ``retention_days`` ago. Only regular files
    named by a UTC day are removed; one that can't be is left for the next chain."""
    cutoff = time.time() - retention_days * _SECONDS_PER_DAY
    try:
        with os.scandir(folder) as entries:
            names = [entry.name for entry in entries if _AUDIT_FILE.match(entry.name)]
    except OSError:
        return
    for name in names:
        try:
            status = os.stat(name, dir_fd=folder, follow_symlinks=False)
            if stat.S_ISREG(status.st_mode) and status.st_mtime < cutoff:
                os.unlink(name, dir_fd=folder)
        except OSError:
            continue


def _lock(
    log: int,
    wait_s: float,
    *,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    """Take the exclusive flock on ``log``, waiting at most ``wait_s`` by ``clock``. No sleep runs past the wait
    and no try begins once it is spent. A lock a retry takes after the wait is spent, because the process was
    paused between the check and the try, is let go, so a holder that lets go after the wait still gives the
    warning."""
    deadline = clock() + wait_s
    if _try_lock(log):
        return
    while True:
        remaining = deadline - clock()
        if remaining <= 0:
            raise _NotWritten(_LOCKED)
        sleep(min(_LOCK_POLL_S, remaining))
        if clock() >= deadline:
            raise _NotWritten(_LOCKED)
        if _try_lock(log):
            break
    if clock() >= deadline:
        fcntl.flock(log, fcntl.LOCK_UN)
        raise _NotWritten(_LOCKED)


def _try_lock(log: int) -> bool:
    try:
        fcntl.flock(log, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    return True


def _append_line(log: int, line: bytes) -> None:
    """Under the lock: start a new line when the file's last byte isn't one, then append ``line`` in one write."""
    size = os.fstat(log).st_size
    if size and os.pread(log, 1, size - 1) != b"\n":
        line = b"\n" + line
    if os.write(log, line) != len(line):
        raise _NotWritten(_PARTIAL)


def audit_entry(call: CallState, ended: datetime) -> AuditEntry:
    """The entry of ``call``, which ended at ``ended``, from the allowlist of FR-043 and FR-066. Raises
    ``ContractRefusal`` when it breaks ``tool/audit``."""
    envelope = call.envelope
    if envelope is None:
        raise RuntimeError("the call has no envelope to audit")
    found = [finding.code for finding in envelope.findings] if isinstance(envelope.findings, list) else []
    wire: JsonObject = {
        "time": ended.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
        "call_id": call.context.call_id,
        "status": envelope.status.value,
        "finding_codes": found,
        "duration_ms": max(0, int((time.monotonic() - call.facts.started) * 1000)),
    }
    wire.update(_tool_fields(call))
    if envelope.status is EnvelopeStatus.refused and found:
        wire["reason_code"] = found[0]
    job_id = _job_id(call, envelope)
    if job_id is not None:
        wire["job_id"] = job_id
    if envelope.provenance is not None:
        wire["provenance"] = envelope.provenance.model_dump(mode="json", by_alias=True, exclude_none=True)
    return AuditEntry.model_validate(wire)


def _tool_fields(call: CallState) -> JsonObject:
    """The tool, its access and class unless dispatch refused the call, and the arguments digest when validation
    passed; for an unknown tool name only the name's digest (FR-043, FR-064)."""
    descriptor = call.descriptor
    if descriptor is None:
        return {"tool_sha256": call.unknown_tool_digest}
    fields: JsonObject = {"tool": descriptor.name}
    if not call.facts.dispatch_refused:
        fields["access"] = descriptor.access.value
        fields["stage_gate_class"] = descriptor.stage_gate_class.value
    if call.arguments is not None:
        fields["arguments_sha256"] = arguments_digest(call.arguments, descriptor.idempotency_key)
    return fields


def _job_id(call: CallState, envelope: Envelope) -> str | None:
    """The job of a pending start, or of the job this pass finalises; None on every other entry (FR-043)."""
    if envelope.status is EnvelopeStatus.pending and envelope.job is not None:
        return envelope.job.job_id
    return call.facts.finalised_job_id


def _not_written(why: str) -> codes.Finding:
    message = f"This call's audit entry was not written: {why}."
    return codes.chain_finding(codes.AUDIT_NOT_WRITTEN, Severity.warning, "chain.audit", message)
