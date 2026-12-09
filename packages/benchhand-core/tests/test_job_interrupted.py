# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The interrupted answer: a job whose owner is gone is written `interrupted` and answers the call that started it
(spec 004 FR-011 to FR-018, SC-004, SC-005, research R6, R7)."""

from __future__ import annotations

import os
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest
from benchhand_contracts.models.jobs.job_schema import JobStatus
from benchhand_core.jobs import JobError, JobService, JobSpec, JobStart, JobUnverifiable, UnknownJob
from benchhand_core.jobs.finalise import FinishedJob, KeepOutput
from benchhand_core.jobs.identity import process_identity
from conftest import Pids
from job_support import journal_row, python, rows, service_child, wait_until

SLEEP = python("import time; time.sleep(600)")
KEYED_CALL = {"kind": "kernel/build", "arguments": {"mesh": "fine"}, "idempotency_key": "build-2026-01"}
UNKEYED_CALL = {"kind": "collision/sweep", "arguments": {"pairs": ["a", "b"]}}


def raw_row(project: Path, job_id: str) -> tuple[Any, ...]:
    """The row's columns as SQLite stores them, the entry as bytes."""
    with closing(sqlite3.connect(project / ".benchhand" / "state.sqlite")) as connection:
        return connection.execute(
            "SELECT job_id, claim_key, status, finished_at, CAST(entry AS BLOB) FROM jobs WHERE job_id = ?",
            (job_id,),
        ).fetchone()


def test_a_killed_services_running_jobs_answer_interrupted_with_the_call_that_started_them(
    project: Path, pids: Pids
) -> None:
    """SC-004: after the service is killed outright, the next one answers each of its running jobs `interrupted`,
    with a re-run call whose tool, kind, arguments and key are the entry's; that call, made without its key,
    starts a job of the same kind and arguments."""
    owner = service_child(
        project,
        [
            ("jobs.start", KEYED_CALL, "kernel/build", SLEEP),
            ("jobs.start", UNKEYED_CALL, "collision/sweep", SLEEP),
        ],
    )
    pids.known += [owner.process.pid, *(rows(project)[job_id]["process"]["pid"] for job_id in owner.job_ids)]
    owner.kill()
    before = rows(project)
    assert {before[job_id]["status"] for job_id in owner.job_ids} == {"running"}

    with JobService(project) as service:
        assert service.start_report.interrupted == tuple(sorted(owner.job_ids))
        for job_id in owner.job_ids:
            entry = before[job_id]
            handle = service.status(job_id)
            assert (handle.status, handle.exit_code) == (JobStatus.interrupted, None)
            assert handle.finished_at is not None
            assert rows(project)[job_id]["status"] == "interrupted"
            call = service.rerun_call(job_id)
            assert (call.tool, call.arguments) == (entry["tool"], entry["arguments"])
            assert call.arguments["kind"] == entry["kind"]
            assert call.arguments.get("idempotency_key") == entry["idempotencyKey"]

            unkeyed = {name: value for name, value in call.arguments.items() if name != "idempotency_key"}
            rerun = service.start(
                JobStart(call.tool, unkeyed, JobSpec(call.arguments["kind"], python("pass")))
            )
            assert rerun.job_id != job_id
            assert rerun.kind == entry["kind"]
            assert rows(project)[rerun.job_id]["arguments"] == unkeyed


def test_a_job_of_a_second_live_service_is_never_interrupted(project: Path, pids: Pids) -> None:
    """SC-005: a job whose owner still runs is judged owned at the start and when asked, and nothing signals it.
    Once that owner is killed, the job is judged again when asked, and is interrupted."""
    owner = service_child(project, [("jobs.start", UNKEYED_CALL, "collision/sweep", SLEEP)])
    [job_id] = owner.job_ids
    pids.known += [owner.process.pid, rows(project)[job_id]["process"]["pid"]]
    try:
        service = JobService(project)
        assert service.start_report.interrupted == ()
        assert service.status(job_id).status is JobStatus.running
        with pytest.raises(JobError, match="owned by process"):
            service.cancel(job_id)
        with pytest.raises(JobError, match="not interrupted"):
            service.rerun_call(job_id)
        assert rows(project)[job_id]["status"] == "running"
        assert owner.process.poll() is None
    finally:
        owner.kill()
    assert service.status(job_id).status is JobStatus.interrupted
    assert rows(project)[job_id]["status"] == "interrupted"


def test_judging_rows_sends_no_signal(project: Path, pids: Pids, monkeypatch: pytest.MonkeyPatch) -> None:
    """FR-015: owners and supervisors read from rows, live or ended, are judged and never signalled: no signal
    but 0, which only asks whether a process exists, is sent while the rows are judged."""
    supervisor, live_owner = pids.sleeper(), pids.sleeper()
    journal_row(
        project,
        pids,
        "orphan000001",
        process={"pid": supervisor.pid, "identity": process_identity(supervisor.pid)},
    )
    journal_row(
        project,
        pids,
        "owned0000001",
        owner={"pid": live_owner.pid, "identity": process_identity(live_owner.pid)},
    )
    journal_row(project, pids, "gone00000001")
    sent: list[tuple[int, int]] = []

    def record(pid: int, sig: int) -> None:
        sent.append((pid, sig))

    monkeypatch.setattr(os, "kill", record)
    monkeypatch.setattr(os, "killpg", record)
    service = JobService(project)
    assert service.start_report.interrupted == ("gone00000001", "orphan000001")
    for job_id in ("orphan000001", "gone00000001"):
        assert service.cancel(job_id).status is JobStatus.interrupted
        service.rerun_call(job_id)
    with pytest.raises(JobError, match="owned by process"):
        service.cancel("owned0000001")
    monkeypatch.undo()
    assert [sig for _, sig in sent if sig != 0] == []
    assert (supervisor.poll(), live_owner.poll()) == (None, None)


def test_an_entry_of_another_host_answers_unverifiable_and_its_row_stays_as_written(
    project: Path, pids: Pids
) -> None:
    """FR-016: the row is reported at the start, every answer about it is unverifiable, and its row is
    byte-identical afterwards."""
    journal_row(project, pids, "elsewhere0001", host="another-host")
    written = raw_row(project, "elsewhere0001")
    service = JobService(project)
    assert (service.start_report.interrupted, service.start_report.unverifiable) == ((), ("elsewhere0001",))
    for ask in (service.status, service.cancel, service.rerun_call):
        with pytest.raises(JobUnverifiable, match="cannot be checked from this host") as raised:
            ask("elsewhere0001")
        assert raised.value.code == "jobs.unverifiable"
    service.close()
    JobService(project).close()
    assert raw_row(project, "elsewhere0001") == written


def test_an_unknown_id_gives_the_unknown_job_answer(project: Path) -> None:
    """FR-017: an id in neither memory nor the journal, or no job id at all, is unknown, never a crash."""
    service = JobService(project)
    for job_id in ("nosuchjob001", "not a job id!"):
        for ask in (service.status, service.cancel, service.rerun_call):
            with pytest.raises(UnknownJob):
                ask(job_id)


def test_once_judged_interrupted_every_later_answer_agrees(project: Path, pids: Pids) -> None:
    """FR-018: `interrupted` is final in the journal, so a later answer and a later service agree with the first,
    down to its `finishedAt`."""
    journal_row(project, pids)
    first = JobService(project)
    judged = first.status("stale0000001")
    assert judged.status is JobStatus.interrupted
    call = first.rerun_call("stale0000001")
    later = JobService(project)
    assert later.start_report.interrupted == ()  # already final
    for service in (first, later):
        assert service.status("stale0000001") == judged
        assert service.cancel("stale0000001") == judged
        assert service.rerun_call("stale0000001") == call
    assert rows(project)["stale0000001"]["finishedAt"] == judged.finished_at


def test_a_start_killed_between_its_commit_and_its_spawn_is_interrupted(project: Path, pids: Pids) -> None:
    """The row is `queued` with no process and a gone owner (spec 004 edge cases), so it answers `interrupted`."""
    journal_row(project, pids, status="queued", arguments=UNKEYED_CALL, tool="jobs.start")
    service = JobService(project)
    assert service.start_report.interrupted == ("stale0000001",)
    assert service.status("stale0000001").status is JobStatus.interrupted
    assert service.rerun_call("stale0000001").arguments == UNKEYED_CALL


WRITES_OUTPUT_AND_SLEEPS = python(
    "import os, time\n"
    "with open(os.environ['BENCHHAND_JOB_RESULT'], 'w') as output:\n"
    "    output.write('{\"answer\": 42}')\n"
    "time.sleep(600)"
)


def test_an_interrupted_job_is_never_finalised(
    project: Path, pids: Pids, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FR-057: an `interrupted` job keeps no result. Each job wrote its output before its service was killed; one
    is judged at the next service's start, the other when a cancel asks about it after its live owner was killed.
    Neither calls a finaliser, and neither leaves a kept result file or a digest in its row, through a reap, a
    close and a later service."""
    called: list[str] = []

    def record(self: KeepOutput, finished: FinishedJob) -> bytes:
        called.append(finished.job_id)
        return b"{}"

    monkeypatch.setattr(KeepOutput, "finalise", record)
    jobs = project.resolve() / ".benchhand" / "logs" / "jobs"
    first = service_child(
        project, [("jobs.start", UNKEYED_CALL, "collision/sweep", WRITES_OUTPUT_AND_SLEEPS)]
    )
    second = service_child(
        project, [("jobs.start", UNKEYED_CALL, "collision/sweep", WRITES_OUTPUT_AND_SLEEPS)]
    )
    owners = (first, second)
    job_ids = [job_id for owner in owners for job_id in owner.job_ids]
    pids.known += [owner.process.pid for owner in owners]
    pids.known += [rows(project)[job_id]["process"]["pid"] for job_id in job_ids]
    for job_id in job_ids:
        assert wait_until(lambda job_id=job_id: (jobs / f"{job_id}.output.json").exists())
    [at_start], [when_asked] = first.job_ids, second.job_ids
    first.kill()

    try:
        service = JobService(project)
        assert service.start_report.interrupted == (at_start,)
    finally:
        second.kill()
    assert service.cancel(when_asked).status is JobStatus.interrupted
    for job_id in job_ids:
        assert service.status(job_id).status is JobStatus.interrupted
    service.reap()
    service.close()
    JobService(project).close()

    assert called == []
    for job_id in job_ids:
        row = rows(project)[job_id]
        assert row["status"] == "interrupted"
        assert (row.get("resultPath"), row.get("resultSha256")) == (None, None)
        assert not (jobs / f"{job_id}.result.json").exists()
