# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The audit step (spec 011, FR-034, FR-043 to FR-047, FR-066, FR-068, FR-071; research R9, R16, R21): one JSON
line per call, written at commit, pruned by age and held under a byte budget.

At commit the step builds one ``AuditEntry`` from its own allowlist (data-model.md, "Audit entry"): codes and
digests only, the final envelope's status, and for an unknown tool name the sha256 of the name in its place. It
writes the generated model's JSON, one line, to ``<logs zone>/audit/<YYYY-MM-DD>.jsonl`` by the UTC day: in the
project, or under the user state directory for a call with no project (``logs_zone``). The day's first file is
``<YYYY-MM-DD>.jsonl``; a line that would take the day's latest file past the rotation size, counting the
newline a torn tail needs, starts ``<YYYY-MM-DD>.<n>.jsonl``, with ``n`` the day's highest part plus one, up to
``_MAX_PART``. A line longer than the rotation size isn't written. The folder is set to
mode 0700 and each file to 0600 before each append, whatever the umask or an earlier mode; one that can't be set
gives the warning below and no line (FR-068).

Each append first takes ``fcntl.flock(LOCK_EX)`` on the audit folder, then on the file, waiting at most the lock
wait for both together. Under the folder's lock it picks the file, removes old files and checks the budget, so
two processes appending at once can't overshoot the budget or remove a file the other is writing. It reads the
file's last byte with ``os.pread`` and writes a newline first when the file doesn't end in one, so a torn tail
from any process or an earlier run stays one unreadable line and never joins the entry. The line then goes out in
one ``os.write`` on the file opened ``O_APPEND``; the descriptor holds no buffer, so nothing waits to be flushed.
A lock not taken in time, a write that fails or writes part of the line adds the warning
``chain.audit.not_written`` and keeps the call's status and payload (FR-034). Its message is fixed text and the
errno name, never a path or the OS's text.

The chain's first append attempt in each audit folder, and each rotation, first removes the folder's files older
than the retention setting (FR-047), then the oldest files, by day and part as numbers, until the others leave
the file being written room to reach the rotation size within the budget (FR-071). A file is removed only under
its own lock, taken without waiting, so a file another process holds locked stays and counts against the budget.
An append that would still take the
folder over the budget removes old files again, and when the budget can't be met it writes nothing and adds the
warning. The audit is best-effort local history that isn't tamper-evident, and nothing reads it (FR-046).

Two limits hold under the single-user threat model (spec 003, FR-063). A process running the code from before the
byte budget, which has opened a file but not yet locked it, can append to a file that the budget just removed.
Restart such processes before you rely on the budget. The check that a name still points at the opened file
and the unlink after it are two steps, so another process of the same user can change the folder between them.
The walk still starts from the logs zone's handle and follows no links."""

from __future__ import annotations

import errno
import fcntl
import os
import re
import stat
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from benchhand_contracts import AuditEntry
from benchhand_contracts.models.envelope.envelope_schema import EnvelopeStatus
from benchhand_contracts.models.tool.audit_schema import AuditSettings

from benchhand_core.middleware import findings as codes
from benchhand_core.middleware.digest import arguments_digest
from benchhand_core.middleware.limits import ENTRIES
from benchhand_core.middleware.logs_zone import AUDIT_LOGS, PROJECT_LOGS, make_dirs
from benchhand_core.middleware.step import CallContext, CallState, Envelope, JsonObject
from benchhand_core.record.finding import Severity

AUDIT_FOLDER = AUDIT_LOGS.relative_to(PROJECT_LOGS).as_posix()
AUDIT_PATH = AUDIT_LOGS
"""The audit folder, relative to the project root; ``logs/audit/`` under the user state directory for a call with
no project (FR-045)."""

RETENTION_DAYS = ENTRIES["audit.retention_days"].default
RETENTION_DAYS_CEILING = ENTRIES["audit.retention_days"].ceiling
LOCK_WAIT_MS = ENTRIES["audit.lock_wait_ms"].default
LOCK_WAIT_MS_CEILING = ENTRIES["audit.lock_wait_ms"].ceiling
BUDGET_BYTES = ENTRIES["audit.budget_bytes"].default
BUDGET_BYTES_CEILING = ENTRIES["audit.budget_bytes"].ceiling
ROTATE_BYTES = ENTRIES["audit.rotate_bytes"].default
ROTATE_BYTES_CEILING = ENTRIES["audit.rotate_bytes"].ceiling
"""Each audit bound's default and ceiling, from its registry entry (``middleware/limits.py``). The rotation
threshold is also at most the budget."""

_LOCK_POLL_S = 0.005
_PART_DIGITS = 9
_MAX_PART = 10**_PART_DIGITS - 1
"""The highest part a day's file may have: the scanner recognises the parts 1 to it, and no writer goes past."""
_AUDIT_FILE = re.compile(
    rf"(?P<day>[0-9]{{4}}-[0-9]{{2}}-[0-9]{{2}})(?:\.(?P<part>[1-9][0-9]{{0,{_PART_DIGITS - 1}}}))?\.jsonl\Z"
)
_SECONDS_PER_DAY = 86_400

_LOCKED = "the audit file stayed locked past the lock wait"
_PARTIAL = "the append wrote only part of the line"
_OVER_BUDGET = "the audit folder can't be held under its byte budget"
_TOO_LONG = "the entry is longer than the rotation size"
_NO_PART = "the audit day has no file name left to rotate to"


def audit_defaults() -> AuditSettings:
    """The audit settings a chain takes when its configuration gives none."""
    return AuditSettings(
        retention_days=RETENTION_DAYS,
        budget_bytes=BUDGET_BYTES,
        rotate_bytes=ROTATE_BYTES,
        lock_wait_ms=LOCK_WAIT_MS,
    )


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
        self._budget_bytes = min(chosen.budget_bytes, BUDGET_BYTES_CEILING)
        self._rotate_bytes = min(chosen.rotate_bytes, ROTATE_BYTES_CEILING, self._budget_bytes)
        self._pruned: set[tuple[int, int]] = set()

    def inbound(self, call: CallState) -> Envelope | None:
        return None  # the entry is built at commit, from the final envelope

    def outbound(self, call: CallState) -> None:
        return None

    def commit(self, call: CallState) -> None:
        ended = datetime.now(UTC)
        line = audit_entry(call, ended).to_wire_json().encode("utf-8") + b"\n"
        try:
            self._append(call.context, f"{ended:%Y-%m-%d}", line)
        except _NotWritten as failed:
            call.add_finding(_not_written(failed.why))
        except OSError as failed:
            name = errno.errorcode.get(failed.errno or 0, "no errno")
            call.add_finding(_not_written(f"the audit folder or file refused the write ({name})"))

    def _append(self, context: CallContext, day: str, line: bytes) -> None:
        """Append ``line`` to the audit file of the UTC ``day``, under the folder's lock and then the file's, both
        within the one lock wait. An entry longer than the rotation size is refused under the folder's lock, after
        the chain's first visit to the folder has removed its old files."""
        deadline = time.monotonic() + self._lock_wait_s
        folder = os.open(make_dirs(context, AUDIT_FOLDER), os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
        try:
            _lock(folder, self._lock_wait_s)
            try:
                self._append_locked(folder, day, line, deadline)
            finally:
                fcntl.flock(folder, fcntl.LOCK_UN)
        finally:
            os.close(folder)

    def _append_locked(self, folder: int, day: str, line: bytes, deadline: float) -> None:
        """Under the folder's lock: append ``line`` to the day's latest file while it stays within the rotation
        size, else to the day's next file, after making room for it in the budget. The latest file is opened only
        when its scanned size leaves room for the line, so a full file that can't be opened doesn't stop the
        rotation; the size under its lock decides the rest."""
        if len(line) > self._rotate_bytes:
            if self._first_visit(folder):
                self._clean(folder, keep="", after=0)
            raise _NotWritten(_TOO_LONG)
        files = _audit_files(folder)
        today = [file for file in files if file.day == day]
        latest = today[-1] if today else None
        fits = latest is not None and latest.size + len(line) <= self._rotate_bytes
        if fits and latest is not None and self._write(folder, latest.name, line, deadline, rotates=False):
            return
        name = _next_name(day, latest)
        self._make_room(folder, name, len(line), rotates=True)
        self._write(folder, name, line, deadline, rotates=True)

    def _write(self, folder: int, name: str, line: bytes, deadline: float, *, rotates: bool) -> bool:
        """Open ``name``, take its lock within what is left of the lock wait, and append ``line`` when the bytes
        it costs, with the newline a torn tail takes, keep the file within the rotation size and the folder
        within the budget. The day's latest file the line doesn't fit is let go unwritten and gives False; a new
        file, whose room was made before, raises ``_NotWritten``."""
        log = open_log_file(folder, name, readable=True)
        try:
            _lock(log, max(0.0, deadline - time.monotonic()))
            try:
                size = os.fstat(log).st_size
                after = size + len(line) + _tear(log, size)
                if after > self._rotate_bytes:
                    if rotates:
                        raise _NotWritten(_OVER_BUDGET)
                    return False
                if not rotates:
                    self._make_room(folder, name, after, rotates=False)
                _append_line(log, line)
            finally:
                fcntl.flock(log, fcntl.LOCK_UN)
        finally:
            os.close(log)
        return True

    def _make_room(self, folder: int, keep: str, after: int, *, rotates: bool) -> None:
        """Under the folder's lock: remove old files so that the others and ``keep``, ``after`` bytes once
        written, fit the budget. At chain start and at each rotation the files past retention go, then the oldest
        until the others leave ``keep`` room to reach the rotation size. Raises ``_NotWritten`` when the budget
        can't be met, and ``OSError`` when the folder or a file in it can't be read."""
        if self._first_visit(folder) or rotates:
            self._clean(folder, keep=keep, after=after)
        files = _audit_files(folder)
        if _held_besides(files, keep) + after > self._budget_bytes:
            _hold_budget(folder, files, keep, self._budget_bytes - after)
            files = _audit_files(folder)
        if _held_besides(files, keep) + after > self._budget_bytes:
            raise _NotWritten(_OVER_BUDGET)

    def _clean(self, folder: int, *, keep: str, after: int) -> None:
        """The cleanup of chain start and of each rotation: remove the files past retention, then the oldest but
        ``keep`` until the others leave it room to reach the rotation size, or ``after`` bytes when more."""
        prune(folder, self._retention_days)
        room = self._budget_bytes - max(self._rotate_bytes, after)
        _hold_budget(folder, _audit_files(folder), keep, room)

    def _first_visit(self, folder: int) -> bool:
        """Whether the chain reaches ``folder`` for the first time since it started. The folder is known by its
        device and inode, so two calls that reach one folder by different anchors prune it once and two folders
        under one anchor are each pruned."""
        status = os.fstat(folder)
        identity = (status.st_dev, status.st_ino)
        if identity in self._pruned:
            return False
        self._pruned.add(identity)
        return True


@dataclass(frozen=True)
class _AuditFile:
    """One regular audit file of a folder: its name, its day and part, and its size and last change."""

    name: str
    day: str
    part: int
    size: int
    changed: float


def _audit_files(folder: int) -> list[_AuditFile]:
    """The regular files in ``folder`` named by a UTC day and part, oldest first by day and then part as numbers.
    A file that goes meanwhile is left out; raises ``OSError`` when the folder or a file in it can't be read."""
    with os.scandir(folder) as entries:
        named = [(entry.name, _AUDIT_FILE.match(entry.name)) for entry in entries]
    found: list[_AuditFile] = []
    for name, matched in named:
        if matched is None:
            continue
        try:
            status = os.stat(name, dir_fd=folder, follow_symlinks=False)
        except FileNotFoundError:
            continue
        if stat.S_ISREG(status.st_mode):
            part = int(matched["part"] or 0)
            found.append(_AuditFile(name, matched["day"], part, status.st_size, status.st_mtime))
    return sorted(found, key=lambda file: (file.day, file.part))


def _next_name(day: str, latest: _AuditFile | None) -> str:
    """The name of the day's next file: the day's own name first, then the highest part plus one. Raises
    ``_NotWritten`` when the parts are spent."""
    if latest is None:
        return f"{day}.jsonl"
    part = latest.part + 1
    if part > _MAX_PART:
        raise _NotWritten(_NO_PART)
    return f"{day}.{part}.jsonl"


def open_log_file(folder: int, name: str, *, readable: bool = False, create: bool = True) -> int:
    """The descriptor of the audit file ``name`` in ``folder``, opened to append; also to read when ``readable``;
    made when missing unless ``create`` is False, when a missing file raises ``FileNotFoundError``. Raises
    ``OSError`` when it isn't a regular file. ``O_NONBLOCK`` makes a FIFO in its place fail to open."""
    flags = (os.O_RDWR if readable else os.O_WRONLY) | os.O_APPEND | os.O_NONBLOCK | os.O_CLOEXEC
    log = os.open(name, flags | (os.O_CREAT if create else 0), 0o666, dir_fd=folder)
    if not stat.S_ISREG(os.fstat(log).st_mode):
        os.close(log)
        raise OSError(errno.EINVAL, "the audit file is not a regular file")
    return log


def _tear(log: int, size: int) -> int:
    """The byte a torn tail costs: 1 when the file of ``size`` bytes doesn't end in a newline, else 0."""
    return 1 if size and os.pread(log, 1, size - 1) != b"\n" else 0


def _held_besides(files: list[_AuditFile], keep: str) -> int:
    return sum(file.size for file in files if file.name != keep)


def _hold_budget(folder: int, files: list[_AuditFile], keep: str, room: int) -> None:
    """Remove the oldest files of ``files`` but ``keep`` until the others hold at most ``room`` bytes; one that
    can't be removed is left and counts, and the budget check after it fails."""
    others = [file for file in files if file.name != keep]
    held = sum(file.size for file in others)
    for file in others:
        if held <= room:
            return
        if _remove(folder, file.name):
            held -= file.size


def prune(folder: int, retention_days: int) -> None:
    """Remove each audit file in ``folder`` last changed more than ``retention_days`` ago. Only regular files
    named by a UTC day are removed; one that can't be is left for the next chain."""
    cutoff = time.time() - retention_days * _SECONDS_PER_DAY
    try:
        files = _audit_files(folder)
    except OSError:
        return
    for file in files:
        if file.changed < cutoff:
            _remove(folder, file.name)


def _remove(folder: int, name: str) -> bool:
    """Remove the audit file ``name`` from ``folder``; whether it is gone. The file is opened without following
    a link or creating it and removed only under its own lock, taken without waiting, while its name still
    names the file opened. A file another process holds locked is left."""
    try:
        victim = open_log_file(folder, name, create=False)
    except FileNotFoundError:
        return True
    except OSError:
        return False
    try:
        if not _try_lock(victim):
            return False
        try:
            return _unlink_same(folder, name, os.fstat(victim))
        finally:
            fcntl.flock(victim, fcntl.LOCK_UN)
    finally:
        os.close(victim)


def _unlink_same(folder: int, name: str, opened: os.stat_result) -> bool:
    """Unlink ``name`` from ``folder`` while it names the file of ``opened``; whether that file is gone."""
    try:
        entry = os.stat(name, dir_fd=folder, follow_symlinks=False)
        if (entry.st_dev, entry.st_ino) != (opened.st_dev, opened.st_ino):
            return False
        os.unlink(name, dir_fd=folder)
    except FileNotFoundError:
        return True
    except OSError:
        return False
    return True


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
        "duration_ms": call.facts.duration_ms(),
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
