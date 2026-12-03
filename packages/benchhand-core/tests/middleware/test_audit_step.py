# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The audit step of spec 011 (FR-034, FR-043 to FR-047, FR-066, FR-068; research R9, R16, R21; quickstart.md,
scenario 7; SC-006), through the real chain and on real files: one line per call, private modes, whole lines under
concurrent and torn appends, a warning in place of a lost entry, and pruning by age."""

from __future__ import annotations

import dataclasses
import fcntl
import hashlib
import json
import multiprocessing
import os
import shutil
import stat
import time
from datetime import UTC, datetime, tzinfo
from importlib.resources import files
from pathlib import Path
from typing import Any, Self

import platformdirs
import pytest
from benchhand_contracts import AuditEntry, schema_at, violations
from benchhand_contracts.audit import AUDIT_SCHEMA_ID
from benchhand_contracts.models.record.common_schema import Stage
from benchhand_contracts.models.tool.audit_schema import AuditSettings
from benchhand_contracts.models.tool.descriptor_schema import Access, StageGateClass
from benchhand_contracts.models.tool.registry_schema import ContractReference
from benchhand_core.middleware import (
    BoundTool,
    CallContext,
    CallState,
    Chain,
    ChainSlots,
    Envelope,
    StageCheckUnavailable,
    Surface,
    findings,
)
from benchhand_core.middleware import audit as audit_module
from benchhand_core.middleware.audit import AUDIT_PATH, AuditStep
from benchhand_core.middleware.registry import ToolSchemas
from benchhand_core.middleware.step import CallFacts
from benchhand_core.middleware.telemetry import TelemetryRecord

from .conftest import (
    CONTRACTS,
    NO_PAYLOAD_ID,
    encoded,
    no_argument_schemas,
    open_output_schema,
    tool_descriptor,
)
from .test_policy_step import STAND_IN_CODE, ShippedFlowStandIn, ok
from .test_policy_step import descriptor as checked_descriptor

SEED = "s3cr3t-seeded-value-4f1c"
"""A value that no audit line may hold (FR-044)."""
ECHO = "example.echo"
"""A tool whose input contract is the envelope's, so an argument holding ``SEED`` passes validation."""
ENVELOPE_ID = f"{CONTRACTS}envelope/envelope.schema.json"
SEEDED_ARGUMENTS: dict[str, Any] = {
    "status": "ok",
    "warm": False,
    "warm_reason": SEED,
    "findings": [],
    "next_actions": [],
}


class _PinnedDay(datetime):
    """The audit step's clock in a test that names the day's file: a millisecond before UTC midnight, so a test
    that read the real clock would name one file and the call write another."""

    @classmethod
    def now(cls, tz: tzinfo | None = None) -> Self:
        return cls(2026, 11, 29, 23, 59, 59, 999_000, tzinfo=tz or UTC)


PINNED_FILE = "2026-11-29.jsonl"


def pin_day() -> str:
    """Pin the audit step's clock to ``_PinnedDay``, in a process of its own; the name of the day's file."""
    audit_module.datetime = _PinnedDay
    return PINNED_FILE


@pytest.fixture
def day(monkeypatch: pytest.MonkeyPatch) -> str:
    """The name of the audit file every call of the test writes to, its day pinned."""
    monkeypatch.setattr(audit_module, "datetime", _PinnedDay)
    return PINNED_FILE


def context(
    project: Path | None, state_dir: Path | None = None, surface: Surface = Surface.mcp
) -> CallContext:
    return CallContext(
        project_root=project,
        session_id="session",
        call_id="call-1",
        benchhand_version="0.0.0",
        surface=surface,
        state_dir=state_dir,
    )


def failing(call: CallState) -> Envelope:
    raise RuntimeError(SEED)


def bound(name: str, access: Access = Access.read) -> BoundTool:
    return BoundTool(tool_descriptor(name, access), lambda call: ok())


def chain_of(*tools: BoundTool, slots: ChainSlots | None = None) -> Chain:
    schemas = {tool.descriptor.name: no_argument_schemas(tool.descriptor.name) for tool in tools}
    if ECHO in schemas:
        schemas[ECHO] = ToolSchemas(
            input=ContractReference.model_validate({"id": ENVELOPE_ID, "version": "0.1.0"}),
            payload=ContractReference.model_validate({"id": NO_PAYLOAD_ID, "version": "0.1.0"}),
            input_schema=schema_at(ENVELOPE_ID),
            output_schema=open_output_schema(ECHO),
        )
    return Chain({tool.descriptor.name: tool for tool in tools}, slots, schemas=schemas)


def lines_in(folder: Path) -> list[str]:
    return [line for path in sorted(folder.iterdir()) for line in path.read_text("utf-8").splitlines()]


def entries_in(folder: Path) -> list[dict[str, Any]]:
    """Each line of the audit folder, each checked against ``tool/audit`` and its model."""
    found = [json.loads(line) for line in lines_in(folder)]
    for wire in found:
        assert violations(AUDIT_SCHEMA_ID, wire) == []
        AuditEntry.model_validate(wire)
    return found


@pytest.fixture
def project(tmp_path: Path) -> Path:
    folder = tmp_path / "project"
    folder.mkdir()
    return folder


def test_each_call_refused_and_failed_included_writes_one_line_with_its_final_status(project: Path) -> None:
    sealing = BoundTool(checked_descriptor(StageGateClass.seal), lambda call: ok())
    chain = chain_of(
        bound("example.read"),
        bound(ECHO),
        BoundTool(tool_descriptor("example.failing"), failing),
        bound("example.admin", Access.admin),
        sealing,
        slots=ChainSlots(stage_check=ShippedFlowStandIn(Stage.concept)),
    )
    calls = [
        ("example.read", {}),
        (ECHO, SEEDED_ARGUMENTS),  # passes validation
        ("example.read", {"value": SEED}),  # refused by validation
        ("example.failing", {}),
        ("example.admin", {}),  # refused by dispatch on mcp
        (sealing.descriptor.name, {}),  # refused by the stage check
        (f"unknown.{SEED.replace('-', '_')}", {}),
    ]

    results = [chain.call(name, encoded(arguments), context(project)) for name, arguments in calls]

    written = entries_in(project / AUDIT_PATH)
    assert [entry["status"] for entry in written] == [result.status.value for result in results]
    assert [entry["status"] for entry in written] == [
        "ok",
        "ok",
        "error",
        "error",
        "error",
        "refused",
        "error",
    ]
    assert [entry["finding_codes"] for entry in written] == [
        [finding.code for finding in result.findings] for result in results
    ]
    assert [entry.get("reason_code") for entry in written] == [
        None,
        None,
        None,
        None,
        None,
        STAND_IN_CODE,
        None,
    ]
    assert [("access" in entry, "arguments_sha256" in entry) for entry in written] == [
        (True, True),
        (True, True),
        (True, False),
        (True, True),
        (False, False),
        (True, True),
        (False, False),
    ]
    assert "tool" not in written[-1]
    assert all(entry["call_id"] == "call-1" and "job_id" not in entry for entry in written)
    # The accepted argument is in its line only as its digest: RFC 8785 for these strings, booleans and empty
    # arrays is sorted keys, no spaces and UTF-8.
    canonical = json.dumps(SEEDED_ARGUMENTS, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    assert written[1]["arguments_sha256"] == hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    assert SEED not in "".join(lines_in(project / AUDIT_PATH))


def test_the_folder_is_private_and_each_file_too(project: Path, day: str) -> None:
    chain_of(bound("example.read")).call("example.read", encoded({}), context(project))

    assert stat.S_IMODE((project / AUDIT_PATH).stat().st_mode) == 0o700
    assert stat.S_IMODE((project / AUDIT_PATH / day).stat().st_mode) == 0o600


def test_an_open_folder_and_file_an_earlier_run_left_are_made_private_before_the_append(
    project: Path, day: str
) -> None:
    folder = project / AUDIT_PATH
    folder.mkdir(parents=True)
    folder.chmod(0o755)
    (folder / day).write_bytes(b"")
    (folder / day).chmod(0o644)

    result = chain_of(bound("example.read")).call("example.read", encoded({}), context(project))

    assert result.findings == []
    assert (stat.S_IMODE(folder.stat().st_mode), stat.S_IMODE((folder / day).stat().st_mode)) == (
        0o700,
        0o600,
    )
    assert len(entries_in(folder)) == 1


def test_a_umask_that_masks_the_owner_still_leaves_a_private_file_the_next_call_appends_to(
    project: Path, day: str
) -> None:
    chain = chain_of(bound("example.read"))
    before = os.umask(0o277)
    try:
        results = [chain.call("example.read", encoded({}), context(project)) for _ in range(2)]
    finally:
        os.umask(before)

    assert [[finding.message for finding in result.findings] for result in results] == [[], []]
    folder = project / AUDIT_PATH
    assert (stat.S_IMODE(folder.stat().st_mode), stat.S_IMODE((folder / day).stat().st_mode)) == (
        0o700,
        0o600,
    )
    assert len(entries_in(folder)) == 2


def test_a_call_with_no_project_writes_under_the_state_directory_the_edge_passes(tmp_path: Path) -> None:
    state_dir = tmp_path / "state"

    chain_of(bound("example.read")).call("example.read", encoded({}), context(None, state_dir))

    assert [entry["tool"] for entry in entries_in(state_dir / "logs" / "audit")] == ["example.read"]


def test_a_call_with_no_project_and_no_state_directory_writes_under_the_platform_folder() -> None:
    # The autouse fixture points HOME and XDG_STATE_HOME at a folder of this test's own.
    folder = platformdirs.user_state_path("benchhand") / "logs" / "audit"
    assert folder.is_relative_to(Path(os.environ["HOME"]))

    chain_of(bound("example.read")).call("example.read", encoded({}), context(None))

    assert [entry["tool"] for entry in entries_in(folder)] == ["example.read"]


def test_an_unwritable_logs_folder_keeps_status_and_payload_and_warns(project: Path, tmp_path: Path) -> None:
    if os.geteuid() == 0:
        pytest.skip("root writes through folder modes")
    chain = chain_of(bound("example.read"))
    before = chain.call("example.read", encoded({}), context(project))
    locked = tmp_path / "locked"
    logs = locked / ".benchhand" / "logs"
    logs.mkdir(parents=True)
    logs.chmod(0o500)
    try:
        result = chain.call("example.read", encoded({}), context(locked))
    finally:
        logs.chmod(0o700)

    assert (result.status, result.payload) == (before.status, before.payload)
    [warning] = result.findings
    assert (warning.code, warning.severity.value, warning.subject) == (
        findings.AUDIT_NOT_WRITTEN,
        "warning",
        "chain.audit",
    )
    assert "EACCES" in warning.message
    assert str(tmp_path) not in warning.message
    assert not (locked / AUDIT_PATH).exists()


def test_a_write_that_fails_part_way_warns_and_the_next_entry_starts_its_own_line(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    chain = chain_of(bound("example.read"))
    real_write = os.write

    def half(fd: int, data: bytes) -> int:
        return real_write(fd, data[: len(data) // 2])

    monkeypatch.setattr(audit_module.os, "write", half)
    torn = chain.call("example.read", encoded({}), context(project))
    monkeypatch.setattr(audit_module.os, "write", real_write)
    whole = chain.call("example.read", encoded({}), context(project))

    assert [finding.code for finding in torn.findings] == [findings.AUDIT_NOT_WRITTEN]
    assert "part of the line" in torn.findings[0].message
    assert whole.findings == []
    first, second = lines_in(project / AUDIT_PATH)
    with pytest.raises(json.JSONDecodeError):
        json.loads(first)
    AuditEntry.model_validate_json(second)


def _append_calls(project: str, count: int, start: Any) -> None:
    """One process's appends, begun when ``start`` is set, on the pinned day."""
    pin_day()
    start.wait()
    # The longest lock wait, so a loaded host can't turn a slow lock into a skipped entry: these tests are about whole lines.
    slots = ChainSlots(audit=AuditSettings(retention_days=30, lock_wait_ms=16_000))
    chain = chain_of(bound("example.read"), slots=slots)
    for _ in range(count):
        result = chain.call("example.read", encoded({}), context(Path(project)))
        assert result.findings == [], [f.message for f in result.findings]


def _processes(project: Path, count: int, processes: int) -> None:
    spawn = multiprocessing.get_context("spawn")
    start = spawn.Event()
    workers = [
        spawn.Process(target=_append_calls, args=(str(project), count, start)) for _ in range(processes)
    ]
    for worker in workers:
        worker.start()
    start.set()
    for worker in workers:
        worker.join(60)
        assert worker.exitcode == 0


def test_two_processes_appending_at_once_leave_only_whole_lines(project: Path) -> None:
    _processes(project, count=25, processes=2)

    assert len(entries_in(project / AUDIT_PATH)) == 50


def test_after_a_torn_tail_a_fresh_process_writes_a_whole_entry_on_its_own_line(
    project: Path, day: str
) -> None:
    (project / AUDIT_PATH).mkdir(parents=True)
    (project / AUDIT_PATH / day).write_bytes(b'{"time": "2026-11-29T10:00:00Z", "call_id": "cut sh')

    _processes(project, count=1, processes=1)

    torn, whole = lines_in(project / AUDIT_PATH)
    assert torn.endswith('"cut sh')
    AuditEntry.model_validate_json(whole)


def test_a_file_locked_past_the_lock_wait_gives_the_warning_and_no_line(project: Path, day: str) -> None:
    chain = chain_of(bound("example.read"), slots=ChainSlots(audit=AuditSettings(lock_wait_ms=50)))
    (project / AUDIT_PATH).mkdir(parents=True)
    held = os.open(project / AUDIT_PATH / day, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(held, fcntl.LOCK_EX)
        began = time.monotonic()
        result = chain.call("example.read", encoded({}), context(project))
        waited = time.monotonic() - began
    finally:
        os.close(held)

    assert [finding.code for finding in result.findings] == [findings.AUDIT_NOT_WRITTEN]
    assert "locked" in result.findings[0].message
    assert waited >= 0.05
    assert lines_in(project / AUDIT_PATH) == []


class _Clock:
    """A clock that moves only when the lock wait sleeps, by the sleep plus ``overshoot``; it keeps each sleep."""

    def __init__(self, overshoot: float = 0.0, on_sleep: Any = None) -> None:
        self.now = 0.0
        self.slept: list[float] = []
        self._overshoot = overshoot
        self._on_sleep = on_sleep

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds + self._overshoot
        if self._on_sleep is not None:
            self._on_sleep()


def _held_lock(tmp_path: Path) -> tuple[int, int]:
    """A file locked by one handle, and a second handle of it that the lock wait runs on."""
    path = tmp_path / "held.jsonl"
    held = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    fcntl.flock(held, fcntl.LOCK_EX)
    return held, os.open(path, os.O_RDWR)


def test_a_holder_that_lets_go_after_the_lock_wait_still_gives_the_warning(tmp_path: Path) -> None:
    held, mine = _held_lock(tmp_path)
    # The holder lets go while the waiting process oversleeps the wait.
    clock = _Clock(overshoot=1.0, on_sleep=lambda: fcntl.flock(held, fcntl.LOCK_UN))
    try:
        with pytest.raises(audit_module._NotWritten):
            audit_module._lock(mine, 0.05, clock=clock, sleep=clock.sleep)
    finally:
        os.close(mine)
        os.close(held)

    assert clock.slept == [audit_module._LOCK_POLL_S]


def test_no_sleep_of_the_lock_wait_runs_past_what_is_left_of_it(tmp_path: Path) -> None:
    held, mine = _held_lock(tmp_path)
    poll = audit_module._LOCK_POLL_S
    clock = _Clock()
    try:
        with pytest.raises(audit_module._NotWritten):
            audit_module._lock(mine, 2.4 * poll, clock=clock, sleep=clock.sleep)
    finally:
        os.close(mine)
        os.close(held)

    assert clock.slept == pytest.approx([poll, poll, 0.4 * poll])


def test_a_lock_a_retry_takes_once_the_wait_is_spent_is_let_go_and_gives_the_warning(tmp_path: Path) -> None:
    held, mine = _held_lock(tmp_path)
    # The clock's reads in turn: the start, before the sleep, after it (still inside the wait), then after the
    # retry's flock, as if the process was paused past the wait between the check and the flock.
    reads = iter([0.0, 0.0, 0.005, 1.0])
    try:
        with pytest.raises(audit_module._NotWritten):
            audit_module._lock(
                mine, 0.05, clock=lambda: next(reads), sleep=lambda _: fcntl.flock(held, fcntl.LOCK_UN)
            )
        other = os.open(tmp_path / "held.jsonl", os.O_RDWR)
        try:
            fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)  # raises BlockingIOError if the lock was kept
        finally:
            os.close(other)
    finally:
        os.close(mine)
        os.close(held)

    assert next(reads, None) is None


def _aged(folder: Path, name: str, days: float) -> Path:
    path = folder / name
    path.write_text("{}\n")
    then = time.time() - days * 86_400
    os.utime(path, (then, then))
    return path


def test_files_older_than_the_retention_setting_are_removed_at_chain_start(project: Path) -> None:
    folder = project / AUDIT_PATH
    folder.mkdir(parents=True)
    old = _aged(folder, "2020-01-01.jsonl", days=3)
    recent = _aged(folder, "2020-01-03.jsonl", days=1)
    other = _aged(folder, "notes.txt", days=3)
    chain = chain_of(bound("example.read"), slots=ChainSlots(audit=AuditSettings(retention_days=2)))

    chain.call("example.read", encoded({}), context(project))
    aged_later = _aged(folder, "2020-01-02.jsonl", days=3)
    chain.call("example.read", encoded({}), context(project))

    assert not old.exists()
    assert recent.exists() and other.exists()
    assert aged_later.exists()  # pruned once, when the chain started


def test_a_project_call_and_a_call_with_the_project_as_state_directory_each_prune_their_own_folder(
    project: Path,
) -> None:
    folders = [project / AUDIT_PATH, project / "logs" / "audit"]
    for folder in folders:
        folder.mkdir(parents=True)
    old = [_aged(folder, "2020-01-01.jsonl", days=3) for folder in folders]
    chain = chain_of(bound("example.read"), slots=ChainSlots(audit=AuditSettings(retention_days=2)))

    chain.call("example.read", encoded({}), context(project))
    chain.call("example.read", encoded({}), context(None, project))

    assert [path.exists() for path in old] == [False, False]
    assert [len(entries_in(folder)) for folder in folders] == [1, 1]


def test_the_retention_setting_is_held_to_its_ceiling(project: Path) -> None:
    folder = project / AUDIT_PATH
    folder.mkdir(parents=True)
    past = _aged(folder, "2020-01-01.jsonl", days=481)
    within = _aged(folder, "2020-01-02.jsonl", days=479)
    chain = chain_of(bound("example.read"), slots=ChainSlots(audit=AuditSettings(retention_days=10_000)))

    chain.call("example.read", encoded({}), context(project))

    assert (past.exists(), within.exists()) == (False, True)


def test_the_limit_defaults_are_those_of_the_registry_entries() -> None:
    assert (audit_module.RETENTION_DAYS, audit_module.RETENTION_DAYS_CEILING) == (30, 480)
    assert (audit_module.LOCK_WAIT_MS, audit_module.LOCK_WAIT_MS_CEILING) == (1_000, 16_000)
    assert ChainSlots().audit == AuditSettings(retention_days=30, lock_wait_ms=1_000)


class _StandInCache:
    def lookup(self, call: CallState) -> Envelope | None:
        return None

    def store(self, envelope: Envelope) -> None:
        return None


class _StandInTelemetry:
    def record(self, record: TelemetryRecord) -> None:
        return None


def test_the_audit_slot_is_keyword_only_so_the_positional_slots_keep_their_order() -> None:
    stage_check, cache, telemetry = StageCheckUnavailable(), _StandInCache(), _StandInTelemetry()

    slots = ChainSlots(stage_check, cache, telemetry)

    assert (slots.stage_check, slots.cache, slots.telemetry) == (stage_check, cache, telemetry)
    assert slots.audit == audit_module.audit_defaults()
    assert [(slot.name, slot.kw_only) for slot in dataclasses.fields(ChainSlots)] == [
        ("stage_check", False),
        ("audit", True),
        ("cache", False),
        ("telemetry", False),
    ]


def _gate_sequence(project: Path) -> list[dict[str, Any]]:
    tools = [BoundTool(checked_descriptor(gate), lambda call: ok()) for gate in StageGateClass]
    results = []
    for stage in (Stage.concept, Stage.layout, Stage.design_freeze, Stage.release):
        chain = chain_of(*tools, slots=ChainSlots(stage_check=ShippedFlowStandIn(stage)))
        for tool in tools:
            name = tool.descriptor.name
            results.append(chain.call(name, encoded({}), context(project)).model_dump(mode="json"))
    return results


def test_deleting_the_audit_folder_before_a_gate_sequence_gives_the_same_envelopes(project: Path) -> None:
    with_folder = _gate_sequence(project)
    shutil.rmtree(project / AUDIT_PATH)

    without_folder = _gate_sequence(project)

    assert without_folder == with_folder
    assert {result["status"] for result in with_folder} == {"ok", "refused"}


def _pending_envelope() -> Envelope:
    """The pending example of the envelope contract's own examples."""
    examples = json.loads(
        (files("benchhand_contracts") / "examples/envelope/envelope.examples.json").read_text()
    )
    instances = [instance for case in examples["cases"] for instance in case["valid"]]
    return Envelope.model_validate(next(item for item in instances if item.get("status") == "pending"))


def test_a_pending_start_and_a_finalised_job_carry_the_job_id(project: Path) -> None:
    pending = _pending_envelope()
    assert pending.job is not None
    chain_of(BoundTool(tool_descriptor("example.start"), lambda call: pending.model_copy(deep=True))).call(
        "example.start", encoded({}), context(project)
    )
    finalised = CallState(
        descriptor=tool_descriptor("example.start"),
        context=context(project),
        facts=CallFacts(finalised_job_id=pending.job.job_id),
        envelope=ok(),
    )

    AuditStep().commit(finalised)

    assert finalised.added == []
    assert [(entry["status"], entry.get("job_id")) for entry in entries_in(project / AUDIT_PATH)] == [
        ("pending", pending.job.job_id),
        ("ok", pending.job.job_id),
    ]
