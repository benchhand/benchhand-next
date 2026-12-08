# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Jobs another service started, answered from their journal rows, ported from the prototype's run record tests.

A row's owner and supervisor are judged, never signalled: owners that still run, orphans, reused ids, a supervisor
that ended unreaped, another host, a service killed outright, and a second service of the same project. Judging the
rows at a service's start (stale, orphaned, unverifiable) is spec 004's interrupted task, bhn-f2f5.
"""

from __future__ import annotations

import os
import signal
import sqlite3
import subprocess
import sys
import textwrap
from contextlib import closing
from functools import partial
from pathlib import Path

import pytest
from benchhand_contracts.models.jobs.job_schema import JobSettings, JobStatus
from benchhand_core.jobs import JobError, JobService, JobSpec
from benchhand_core.jobs import journal as journal_module
from benchhand_core.jobs import service as service_module
from benchhand_core.jobs.identity import process_identity
from benchhand_core.jobs.journal import JobJournal, JournalBusy, JournalOffReason, JournalUnavailable
from conftest import Pids
from job_support import FAMILY, journal_row, python, read_only_write, rows, running, unkeyed, wait_until


def test_a_row_whose_ids_were_reused_is_cancelled_and_never_signalled(project: Path, pids: Pids) -> None:
    other = pids.sleeper()
    reused = {"pid": other.pid, "identity": "an earlier process"}
    journal_row(project, pids, owner=reused, process=reused)
    cancelled = JobService(project).cancel("stale0000001")
    assert (cancelled.status, cancelled.exit_code) == (JobStatus.cancelled, None)
    assert rows(project)["stale0000001"]["status"] == "cancelled"
    assert other.poll() is None


def test_an_orphaned_job_is_never_signalled(project: Path, pids: Pids) -> None:
    supervisor = pids.sleeper()
    journal_row(project, pids, process={"pid": supervisor.pid, "identity": process_identity(supervisor.pid)})
    service = JobService(project, grace_seconds=0.3)
    assert service.status("stale0000001").status == JobStatus.running
    with pytest.raises(JobError, match="lost its owner"):
        service.cancel("stale0000001")
    assert supervisor.poll() is None
    assert rows(project)["stale0000001"]["status"] == "running"


def test_a_supervisor_that_ended_but_was_not_reaped_does_not_keep_its_job_orphaned(
    project: Path, pids: Pids
) -> None:
    zombie = subprocess.Popen([sys.executable, "-c", "pass"])  # ended, and nobody reaps it
    try:
        assert wait_until(lambda: not running(zombie.pid), 30)
        identity = process_identity(zombie.pid)
        assert identity is not None  # a zombie keeps its identity ...
        journal_row(project, pids, process={"pid": zombie.pid, "identity": identity})
        cancelled = JobService(project).cancel("stale0000001")
    finally:
        zombie.wait()
    assert cancelled.status == JobStatus.cancelled  # ... but it no longer runs


def test_a_job_whose_processes_ended_after_startup_is_cancelled_without_signals(
    project: Path, pids: Pids
) -> None:
    service = JobService(project)
    journal_row(project, pids)
    cancelled = service.cancel("stale0000001")
    assert (cancelled.status, cancelled.exit_code) == (JobStatus.cancelled, None)


def test_a_stale_job_whose_cancel_the_journal_cannot_take_is_not_reported_cancelled(
    project: Path, pids: Pids, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A stale job of another service is cancelled by its row alone. A write that turns the journal off saves
    no cancellation, so the caller is told and the row stays as it was."""
    journal_row(project, pids)
    service = JobService(project)
    monkeypatch.setattr(journal_module, "_write", read_only_write)
    with pytest.raises(JournalUnavailable) as raised:
        service.cancel("stale0000001")
    assert raised.value.reason is JournalOffReason.read_only
    assert rows(project)["stale0000001"]["status"] == "running"


def test_a_stale_job_whose_cancel_the_journal_only_queued_is_not_reported_cancelled(
    project: Path, pids: Pids, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FR-008: a writer that holds the database through a stale cancel leaves the write queued. The caller is
    told, the row stays as it was, and a later call writes the queued cancellation."""
    monkeypatch.setattr(
        service_module, "JobJournal", partial(JobJournal, settings=JobSettings(writer_wait_ms=50))
    )
    journal_row(project, pids)
    service = JobService(project)
    with closing(sqlite3.connect(project / ".benchhand" / "state.sqlite")) as writer:
        writer.execute("BEGIN IMMEDIATE")
        with pytest.raises(JournalBusy):
            service.cancel("stale0000001")
        with pytest.raises(JournalBusy):  # a retry reads the queued cancellation, which is not yet the row's
            service.cancel("stale0000001")
        assert rows(project)["stale0000001"]["status"] == "running"
        writer.execute("COMMIT")
    assert service.status("stale0000001").status is JobStatus.cancelled
    assert rows(project)["stale0000001"]["status"] == "cancelled"


def test_a_job_whose_owner_runs_is_left_alone(project: Path, pids: Pids) -> None:
    holder = pids.sleeper()
    journal_row(project, pids, owner={"pid": holder.pid, "identity": process_identity(holder.pid)})
    with pytest.raises(JobError, match="owned by process"):
        JobService(project).cancel("stale0000001")
    assert rows(project)["stale0000001"]["status"] == "running"


def test_a_job_of_another_host_cannot_be_cancelled_from_here(project: Path, pids: Pids) -> None:
    journal_row(project, pids, "elsewhere0001", host="another-host")
    with pytest.raises(JobError, match="cannot be checked from this host"):
        JobService(project).cancel("elsewhere0001")
    assert rows(project)["elsewhere0001"]["status"] == "running"


def test_a_service_killed_outright_takes_its_jobs_with_it(project: Path, pids: Pids) -> None:
    marker = project / "pids"
    owner_code = textwrap.dedent(f"""
        import time
        from benchhand_core.jobs import JobService, JobSpec, JobStart
        service = JobService({str(project)!r})
        command = [{sys.executable!r}, "-c", {FAMILY!r}, {str(marker)!r}]
        handle = service.start(JobStart("jobs.start", {{}}, JobSpec("kernel/build", command)))
        print(handle.job_id, flush=True)
        time.sleep(600)
    """)
    owner = subprocess.Popen([sys.executable, "-c", owner_code], stdout=subprocess.PIPE, text=True)
    assert owner.stdout is not None
    try:
        job_id = owner.stdout.readline().strip()
        child, grandchild = pids.family(marker)
        supervisor = rows(project)[job_id]["process"]["pid"]
        pids.known += [owner.pid, supervisor]
        owner.send_signal(signal.SIGKILL)  # nothing of the service can clean up
    finally:
        owner.wait()
        owner.stdout.close()
    pids.assert_gone(supervisor, child, grandchild)
    assert rows(project)[job_id]["status"] == "running"  # the row outlives the session; bhn-f2f5 judges it
    cancelled = JobService(project).cancel(job_id)
    assert (cancelled.status, cancelled.exit_code) == (JobStatus.cancelled, None)


def test_a_second_service_of_the_project_leaves_the_first_ones_jobs(project: Path) -> None:
    with JobService(project, grace_seconds=0.2) as first:
        handle = first.start(unkeyed(JobSpec("kernel/build", python("import time; time.sleep(600)"))))
        second = JobService(project)
        assert second.status(handle.job_id).status == JobStatus.running
        assert second.list_jobs() == []  # live state is each service's own (FR-001)
        assert os.getpid() == rows(project)[handle.job_id]["owner"]["pid"]
