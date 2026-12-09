# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The job service's storage limits within one session (spec 004 FR-049, FR-055): a worker output over the fixed
result cap fails the job and reaches the finaliser as none, and the journal's row and age limits are applied again
after each final write, deleting the pruned rows' files."""

from __future__ import annotations

import itertools
from datetime import datetime, timedelta, tzinfo
from functools import partial
from pathlib import Path

import pytest
from benchhand_contracts.models.jobs.job_schema import JobSettings, JobStatus
from benchhand_core.jobs import Delivered, JobService, JobSpec, JobStart, job_result
from benchhand_core.jobs import journal as journal_module
from benchhand_core.jobs import service as service_module
from benchhand_core.jobs.finalise import FinishedJob, KeepOutput
from benchhand_core.jobs.journal import JobJournal
from benchhand_core.jobs.limits import RESULT_MAX_BYTES
from benchhand_core.middleware.digest import canonical_json
from job_support import STARTUP_SECONDS, python, rows, wait_until

WRITES_OUTPUT = "import os; open(os.environ['BENCHHAND_JOB_RESULT'], 'w').write('{\"answer\": 42}')"
OVER_CAP = f"import os; open(os.environ['BENCHHAND_JOB_RESULT'], 'wb').write(b'7' * {RESULT_MAX_BYTES + 1})"
OVER_CAP_NOTE = f"the job's output was over the fixed {RESULT_MAX_BYTES}-byte result cap, so it wasn't read"


class RecordingFinaliser:
    """KeepOutput, remembering each finished job it was handed and the bytes it returned."""

    def __init__(self) -> None:
        self.finished: list[FinishedJob] = []
        self.returned: list[bytes] = []

    def finalise(self, finished: FinishedJob) -> bytes:
        self.finished.append(finished)
        self.returned.append(KeepOutput().finalise(finished))
        return self.returned[-1]


def clock(offset: timedelta = timedelta(0), tick: timedelta = timedelta(0)) -> type[datetime]:
    """A stand-in for a jobs module's `datetime`: the real time plus `offset`, and `tick` further on at each reading,
    so jobs finished one after another are each older than the next."""
    readings = itertools.count(1)

    class Clock(datetime):
        @classmethod
        def now(cls, tz: tzinfo | None = None) -> datetime:
            return datetime.now(tz) + offset + tick * next(readings)

    return Clock


def start_of(code: str, finaliser: object | None = None) -> JobStart:
    return JobStart(
        tool="jobs.start",
        arguments={},
        spec=JobSpec("kernel/build", python(code)),
        finaliser=finaliser or KeepOutput(),  # type: ignore[arg-type]  # the test finaliser meets ResultFinaliser
    )


def run_to_end(service: JobService, code: str, finaliser: object | None = None) -> str:
    job_id = service.start(start_of(code, finaliser)).job_id
    assert wait_until(lambda: service.status(job_id).status in service_module.TERMINAL, STARTUP_SECONDS)
    return job_id


def job_files(project: Path, job_id: str) -> list[Path]:
    logs = project.resolve() / ".benchhand" / "logs" / "jobs"
    return [logs / f"{job_id}{suffix}" for suffix in (".log", ".output.json", ".result.json")]


def capped(monkeypatch: pytest.MonkeyPatch, **limits: int) -> None:
    monkeypatch.setattr(service_module, "JobJournal", partial(JobJournal, settings=JobSettings(**limits)))


# -- a worker output over the result cap ---------------------------------------------------------------------------


def test_an_output_over_the_cap_fails_a_job_that_exited_0_and_is_finalised_once_with_none(
    service: JobService,
) -> None:
    finaliser = RecordingFinaliser()
    job_id = run_to_end(service, OVER_CAP, finaliser)
    handle = service.status(job_id)
    assert (handle.status, handle.exit_code, handle.error) == (JobStatus.failed, 0, OVER_CAP_NOTE)
    service.reap()
    [job] = finaliser.finished
    assert (job.status, job.output) == (JobStatus.failed, None)
    outcome = job_result(service, job_id)
    assert isinstance(outcome, Delivered), outcome
    assert canonical_json(outcome.payload.result) == finaliser.returned[0]


def test_an_output_over_the_cap_of_a_failed_job_keeps_its_own_error_first(service: JobService) -> None:
    finaliser = RecordingFinaliser()
    job_id = run_to_end(service, OVER_CAP + "; raise SystemExit(3)", finaliser)
    handle = service.status(job_id)
    assert (handle.status, handle.error) == (
        JobStatus.failed,
        f"the job exited with status 3; {OVER_CAP_NOTE}",
    )
    [job] = finaliser.finished
    assert job.output is None


# -- pruning after each final write --------------------------------------------------------------------------------


def test_the_row_cap_holds_within_a_session_and_the_pruned_rows_files_go(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    capped(monkeypatch, journal_max_rows=5)
    monkeypatch.setattr(service_module, "datetime", clock(tick=timedelta(seconds=1)))
    with JobService(project, grace_seconds=0.5) as service:
        finished = [run_to_end(service, WRITES_OUTPUT) for _ in range(8)]
        assert set(rows(project)) == set(finished[3:])
        assert not any(path.exists() for job_id in finished[:3] for path in job_files(project, job_id))
        assert all(path.exists() for job_id in finished[3:] for path in job_files(project, job_id))


def test_a_row_that_passes_the_retention_during_a_session_is_pruned_at_the_next_final_write(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with JobService(project, grace_seconds=0.5) as service:
        first = run_to_end(service, WRITES_OUTPUT)
        a_month_on = clock(offset=timedelta(days=JobSettings().journal_retention_days + 1))
        monkeypatch.setattr(service_module, "datetime", a_month_on)
        monkeypatch.setattr(journal_module, "datetime", a_month_on)
        assert set(rows(project)) == {first}  # nothing is pruned before a final write
        second = run_to_end(service, WRITES_OUTPUT)
        assert set(rows(project)) == {second}
        assert not any(path.exists() for path in job_files(project, first))


def test_a_running_job_is_never_pruned_after_a_final_write(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    capped(monkeypatch, journal_max_rows=2)
    monkeypatch.setattr(service_module, "datetime", clock(tick=timedelta(seconds=1)))
    with JobService(project, grace_seconds=0.5) as service:
        running = service.start(start_of("import time; time.sleep(600)")).job_id
        assert wait_until(lambda: service.status(running).status is JobStatus.running, STARTUP_SECONDS)
        done = [run_to_end(service, WRITES_OUTPUT) for _ in range(3)]
        kept = rows(project)
        assert set(kept) == {running, done[2]}  # the table holds two rows, the running one among them
        assert kept[running]["status"] == "running"
        assert job_files(project, running)[0].exists()  # its log


def test_a_pruned_rows_link_is_skipped_and_a_failed_delete_never_fails_the_prune(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    capped(monkeypatch, journal_max_rows=1)
    monkeypatch.setattr(service_module, "datetime", clock(tick=timedelta(seconds=1)))
    elsewhere = project / "elsewhere.json"
    elsewhere.write_text("the user's")
    with JobService(project, grace_seconds=0.5) as service:
        first = run_to_end(service, WRITES_OUTPUT)
        log, output, result = job_files(project, first)
        output.unlink()
        output.symlink_to(elsewhere)
        result.unlink()
        result.mkdir()  # unlink refuses a folder
        second = run_to_end(service, WRITES_OUTPUT)
        assert service.status(second).status is JobStatus.succeeded
        assert set(rows(project)) == {second}
    assert not log.exists()
    assert output.is_symlink() and elsewhere.read_text() == "the user's"
    assert result.is_dir()
