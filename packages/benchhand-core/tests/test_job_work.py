# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The JobWork seam (spec 004 FR-056, research R18): the service runs work through the protocol, and an
in-process work that is no command shares the one job lifecycle."""

from __future__ import annotations

import os
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from benchhand_contracts.models.jobs.job_schema import JobStatus, ProcessIdentity
from benchhand_core.jobs import JobError, JobService, JobStart, JobWork, WorkLaunch, WorkSpec
from benchhand_core.jobs import service as service_module
from benchhand_core.jobs.identity import process_identity
from benchhand_core.jobs.process import BoundedLog, SupervisedProcess
from conftest import Pids
from job_support import journal_row, rows

GRACE = 0.5
IN_PROCESS = ProcessIdentity(pid=os.getpid(), identity="an in-process work")


class SyntheticWork:
    """A work with no process of its own: the test decides when it is over, and what status it reports."""

    def __init__(
        self, identity: ProcessIdentity = IN_PROCESS, provider_id: str | None = "provider-a"
    ) -> None:
        self.identity = identity
        self.provider_id = provider_id
        self.status: int | None = None
        self.terminated_with: list[float] = []

    def finish(self, status: int) -> None:
        self.status = status

    def exited(self) -> bool:
        return self.status is not None

    def terminate(self, grace_seconds: float) -> int:
        self.terminated_with.append(grace_seconds)
        if self.status is None:
            self.status = 1  # stopped from outside: a failure
        return self.status


def start_of(work: JobWork, kind: str = "provider/request") -> JobStart:
    return JobStart(tool="jobs.start", arguments={}, spec=WorkSpec(kind, lambda launch: work))


@pytest.fixture
def jobs(project: Path) -> Iterator[JobService]:
    with JobService(project, grace_seconds=GRACE) as service:
        yield service


def test_exited_of_the_work_decides_that_the_job_is_done(jobs: JobService, project: Path) -> None:
    work = SyntheticWork()
    handle = jobs.start(start_of(work))
    assert handle.status is JobStatus.running
    assert jobs.status(handle.job_id).status is JobStatus.running  # nothing ended it
    assert work.terminated_with == []
    assert rows(project)[handle.job_id]["process"] == {"pid": IN_PROCESS.pid, "identity": IN_PROCESS.identity}
    work.finish(0)
    assert jobs.status(handle.job_id).status is JobStatus.succeeded


def test_cancel_calls_terminate_with_the_grace_period(jobs: JobService) -> None:
    work = SyntheticWork()
    handle = jobs.start(start_of(work))
    cancelled = jobs.cancel(handle.job_id)
    assert work.terminated_with == [GRACE]
    assert cancelled.status is JobStatus.cancelled


@pytest.mark.parametrize(
    ("status", "expected", "error"),
    [(0, JobStatus.succeeded, None), (1, JobStatus.failed, "the job exited with status 1")],
)
def test_the_exit_status_of_the_work_decides_the_outcome(
    jobs: JobService, status: int, expected: JobStatus, error: str | None
) -> None:
    work = SyntheticWork()
    handle = jobs.start(start_of(work))
    work.finish(status)
    ended = jobs.status(handle.job_id)
    assert (ended.status, ended.exit_code, ended.error) == (expected, status, error)


def test_the_provider_id_is_read_through_the_protocol(project: Path, tmp_path: Path) -> None:
    work: JobWork = SyntheticWork(provider_id="provider-a")
    assert work.provider_id == "provider-a"
    with (tmp_path / "log").open("ab") as log:
        supervised: JobWork = SupervisedProcess(
            [sys.executable, "-c", "pass"],
            cwd=project,
            env=dict(os.environ),
            output=BoundedLog(log),
            grace_seconds=GRACE,
        )
        try:
            assert supervised.provider_id is None
            assert supervised.identity.identity == process_identity(supervised.identity.pid)
        finally:
            supervised.terminate(GRACE)


def test_the_work_is_built_after_the_queued_row_is_committed(jobs: JobService, project: Path) -> None:
    """FR-050: the launcher sees the committed `queued` row, and its failure fails the job as a launch failure."""
    seen: list[dict[str, object]] = []

    def launch(launch: WorkLaunch) -> JobWork:
        seen.append(rows(project)[launch.job_id])
        assert launch.grace_seconds == GRACE
        raise FileNotFoundError("no provider")

    with pytest.raises(FileNotFoundError):
        jobs.start(JobStart("jobs.start", {}, WorkSpec("provider/request", launch)))
    [row] = seen
    assert (row["status"], row["process"]) == ("queued", None)
    [failed] = rows(project).values()
    assert (failed["status"], failed["error"]) == ("failed", service_module.LAUNCH_FAILED)


def test_two_jobs_that_share_an_identity_are_started_and_stopped_one_by_one(
    jobs: JobService, project: Path, pids: Pids
) -> None:
    resident = pids.sleeper()
    identity = ProcessIdentity(pid=resident.pid, identity=process_identity(resident.pid) or "")
    first, second = SyntheticWork(identity), SyntheticWork(identity)
    one = jobs.start(start_of(first))
    two = jobs.start(start_of(second))
    assert rows(project)[one.job_id]["process"] == rows(project)[two.job_id]["process"]
    first.finish(0)
    assert jobs.status(one.job_id).status is JobStatus.succeeded
    assert jobs.status(two.job_id).status is JobStatus.running
    assert jobs.cancel(two.job_id).status is JobStatus.cancelled
    assert second.terminated_with == [GRACE]
    assert resident.poll() is None  # the shared identity was never signalled


def test_jobs_that_share_an_identity_are_judged_separately_after_a_restart(project: Path, pids: Pids) -> None:
    """The rows of two jobs name one live process. Each is judged by its own owner, and neither signals it."""
    resident = pids.sleeper()
    shared = {"pid": resident.pid, "identity": process_identity(resident.pid)}
    live_owner = pids.sleeper()
    journal_row(
        project,
        pids,
        "shared000001",
        process=shared,
        owner={"pid": live_owner.pid, "identity": process_identity(live_owner.pid)},
    )
    journal_row(project, pids, "shared000002", process=shared)  # its owner ended
    restarted = JobService(project, grace_seconds=GRACE)
    with pytest.raises(JobError, match="owned by process"):
        restarted.cancel("shared000001")
    with pytest.raises(JobError, match="lost its owner"):
        restarted.cancel("shared000002")
    assert resident.poll() is None
    assert {row["status"] for row in rows(project).values()} == {"running"}


def test_the_service_names_no_process_type() -> None:
    source = Path(service_module.__file__).read_text()
    assert "SupervisedProcess" not in source
