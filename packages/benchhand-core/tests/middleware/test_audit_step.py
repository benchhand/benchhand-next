# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The audit step of spec 011 (FR-034, FR-043 to FR-047, FR-066, FR-068; research R9, R16, R21; quickstart.md,
scenario 7; SC-006), through the real chain and on real files: one line per call, private modes, whole lines under
concurrent and torn appends, a warning in place of a lost entry, and pruning by age."""

from __future__ import annotations

import fcntl
import json
import multiprocessing
import os
import shutil
import stat
import time
from datetime import UTC, datetime
from importlib.resources import files
from pathlib import Path
from typing import Any

import platformdirs
import pytest
from benchhand_contracts import AuditEntry, violations
from benchhand_contracts.audit import AUDIT_SCHEMA_ID
from benchhand_contracts.models.record.common_schema import Stage
from benchhand_contracts.models.tool.audit_schema import AuditSettings
from benchhand_contracts.models.tool.descriptor_schema import Access, StageGateClass
from benchhand_core.middleware import (
    BoundTool,
    CallContext,
    CallState,
    Chain,
    ChainSlots,
    Envelope,
    Surface,
    findings,
)
from benchhand_core.middleware import audit as audit_module
from benchhand_core.middleware.audit import AUDIT_PATH, AuditStep
from benchhand_core.middleware.step import CallFacts

from .conftest import encoded, no_argument_schemas, tool_descriptor
from .test_policy_step import STAND_IN_CODE, ShippedFlowStandIn, ok
from .test_policy_step import descriptor as checked_descriptor

SEED = "s3cr3t-seeded-value-4f1c"
"""A value that no audit line may hold (FR-044)."""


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
    return Chain({tool.descriptor.name: tool for tool in tools}, slots, schemas=schemas)


def today() -> str:
    return f"{datetime.now(UTC):%Y-%m-%d}.jsonl"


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
        BoundTool(tool_descriptor("example.failing"), failing),
        bound("example.admin", Access.admin),
        sealing,
        slots=ChainSlots(stage_check=ShippedFlowStandIn(Stage.concept)),
    )
    calls = [
        ("example.read", {}),
        ("example.read", {"value": SEED}),  # refused by validation
        ("example.failing", {}),
        ("example.admin", {}),  # refused by dispatch on mcp
        (sealing.descriptor.name, {}),  # refused by the stage check
        (f"unknown.{SEED.replace('-', '_')}", {}),
    ]

    results = [chain.call(name, encoded(arguments), context(project)) for name, arguments in calls]

    written = entries_in(project / AUDIT_PATH)
    assert [entry["status"] for entry in written] == [result.status.value for result in results]
    assert [entry["status"] for entry in written] == ["ok", "error", "error", "error", "refused", "error"]
    assert [entry["finding_codes"] for entry in written] == [
        [finding.code for finding in result.findings] for result in results
    ]
    assert [entry.get("reason_code") for entry in written] == [None, None, None, None, STAND_IN_CODE, None]
    assert [("access" in entry, "arguments_sha256" in entry) for entry in written] == [
        (True, True),
        (True, False),
        (True, True),
        (False, False),
        (True, True),
        (False, False),
    ]
    assert "tool" not in written[-1]
    assert all(entry["call_id"] == "call-1" and "job_id" not in entry for entry in written)
    assert SEED not in "".join(lines_in(project / AUDIT_PATH))


def test_the_folder_is_private_and_each_file_too(project: Path) -> None:
    chain_of(bound("example.read")).call("example.read", encoded({}), context(project))

    assert stat.S_IMODE((project / AUDIT_PATH).stat().st_mode) == 0o700
    assert stat.S_IMODE((project / AUDIT_PATH / today()).stat().st_mode) == 0o600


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
    """One process's appends, begun when ``start`` is set."""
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


def test_after_a_torn_tail_a_fresh_process_writes_a_whole_entry_on_its_own_line(project: Path) -> None:
    (project / AUDIT_PATH).mkdir(parents=True)
    (project / AUDIT_PATH / today()).write_bytes(b'{"time": "2026-11-29T10:00:00Z", "call_id": "cut sh')

    _processes(project, count=1, processes=1)

    torn, whole = lines_in(project / AUDIT_PATH)
    assert torn.endswith('"cut sh')
    AuditEntry.model_validate_json(whole)


def test_a_file_locked_past_the_lock_wait_gives_the_warning_and_no_line(project: Path) -> None:
    chain = chain_of(bound("example.read"), slots=ChainSlots(audit=AuditSettings(lock_wait_ms=50)))
    (project / AUDIT_PATH).mkdir(parents=True)
    held = os.open(project / AUDIT_PATH / today(), os.O_RDWR | os.O_CREAT, 0o600)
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
