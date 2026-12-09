# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The lifecycle operations start_job, job_status and cancel_job (spec 004 FR-029 to FR-032, FR-046, FR-047,
SC-009; research R7; critique C4, C8; task-level review T6, T10): typed outcomes over a real service, real
processes and the project's real state database, run in process.

Every case of data-model.md's finding table that these operations reach is answered with an outcome whose
finding carries that code, and none raises.
"""

from __future__ import annotations

import os
import random
import re
import sqlite3
import sys
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import ExitStack, closing
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any

import pytest
from benchhand_contracts.models.envelope.envelope_schema import EnvelopeStatus
from benchhand_contracts.models.jobs.job_schema import (
    JobJournalEntry,
    JobProgress,
    JobSettings,
    JobStatus,
    ReRunCall,
)
from benchhand_contracts.models.jobs.tools_schema import JobStartInput
from benchhand_core.jobs import (
    Answered,
    JobKind,
    JobKinds,
    JobService,
    JobSpec,
    JobStart,
    Refused,
    Replayed,
    Started,
    Unknown,
    Unverifiable,
    WorkLaunch,
    WorkSpec,
    cancel_job,
    job_status,
    start_job,
    start_kind_job,
)
from benchhand_core.jobs import service as service_module
from benchhand_core.jobs.journal import JobJournal, JobsStateDatabase, StartUndetermined
from job_support import (
    FAMILY,
    STARTUP_SECONDS,
    journal_row,
    python,
    rows,
    service_child,
    unkeyed,
    wait_until,
)
from pydantic import JsonValue

DATA_MODEL = Path(__file__).resolve().parents[4] / "specs" / "004-jobs" / "data-model.md"
SLEEP = python("import time; time.sleep(600)")
KEY = "build:LMP-0003"
CALL: dict[str, JsonValue] = {
    "kind": "kernel/build",
    "arguments": {"version": "LMP-0003"},
    "idempotency_key": KEY,
}
# The codes of the finding table that these three operations never answer, and why.
NOT_THESE_OPERATIONS = {
    "jobs.too_many_running": "the running-job limit is bhn-bfou's",
    "jobs.not_finalised": "jobs.result's (bhn-mol-zg6.4)",
    "jobs.result_missing": "jobs.result's (bhn-mol-zg6.4)",
    "jobs.result_too_large": "jobs.result's (bhn-mol-zg6.4)",
    "jobs.arguments_too_large": "superseded: the chain's argument bound refuses it first",
    "jobs.result_changed": "superseded: a read doesn't compare the digest",
}

Outcome = Any  # one of the operations' outcomes
Pids = Any  # tests/conftest.py's Pids fixture, which tests/api can't import by name


def keyed(argv: Sequence[str] = SLEEP, **changes: JsonValue) -> JobStart:
    """A jobs.start call of CALL, with the fields `changes` names replaced."""
    return JobStart("jobs.start", CALL | changes, JobSpec("kernel/build", list(argv)))


def command(argv: Sequence[str]) -> JobStart:
    """An unkeyed jobs.start of the command `argv`."""
    return unkeyed(JobSpec("kernel/build", list(argv)))


def waits_for(go: Path) -> list[str]:
    """A command that runs until the file `go` exists, then succeeds."""
    return python(
        "import os, sys, time\ndeadline = time.monotonic() + 120\n"
        "while not os.path.exists(sys.argv[1]) and time.monotonic() < deadline: time.sleep(0.01)",
        str(go),
    )


def final(service: JobService, job_id: str) -> Answered:
    def ended() -> bool:
        answer = job_status(service, job_id)
        return isinstance(answer, Answered) and answer.handle.status not in (
            JobStatus.queued,
            JobStatus.running,
        )

    assert wait_until(ended, STARTUP_SECONDS)
    answer = job_status(service, job_id)
    assert isinstance(answer, Answered)
    return answer


@pytest.fixture
def services() -> Iterator[ExitStack]:
    with ExitStack() as stack:
        yield stack


def open_service(project: Path, services: ExitStack) -> JobService:
    return services.enter_context(JobService(project, grace_seconds=0.5))


# -- the lifecycle -------------------------------------------------------------------------------------------------


def test_a_job_whose_starting_caller_was_abandoned_runs_on_and_a_second_caller_fetches_it_by_id(
    project: Path, services: ExitStack
) -> None:
    """FR-029, FR-030: the starting caller's thread never reads its answer. The job is reported by its id, and a
    caller on another thread fetches its status: still running."""
    service = open_service(project, services)
    abandoned = threading.Event()

    def dropped_call() -> None:
        start_job(service, command(SLEEP))
        abandoned.wait(STARTUP_SECONDS)  # the caller is gone before it reads the outcome

    caller = threading.Thread(target=dropped_call, daemon=True)
    caller.start()
    try:
        assert wait_until(service.list_jobs, STARTUP_SECONDS)
        (reported,) = service.list_jobs()
        assert set(rows(project)) == {reported.job_id}
        answers: list[Outcome] = []
        second = threading.Thread(target=lambda: answers.append(job_status(service, reported.job_id)))
        second.start()
        second.join(STARTUP_SECONDS)
        (answer,) = answers
        assert isinstance(answer, Answered)
        assert (answer.handle.job_id, answer.handle.status) == (reported.job_id, JobStatus.running)
        assert caller.is_alive()
    finally:
        abandoned.set()
        caller.join(STARTUP_SECONDS)


@pytest.mark.parametrize(
    ("code", "status"), [(0, JobStatus.succeeded), (3, JobStatus.failed)], ids=["succeeded", "failed"]
)
def test_a_fresh_service_answers_a_finished_jobs_recorded_final_status(
    project: Path, code: int, status: JobStatus
) -> None:
    """FR-032, T10: the service that ran the job is closed; a fresh one on the project, which never held the job,
    answers its recorded final status from the journal."""
    with JobService(project, grace_seconds=0.5) as first:
        started = start_job(first, command(python(f"raise SystemExit({code})")))
        assert isinstance(started, Started)
        recorded = final(first, started.handle.job_id).handle
    assert recorded.status is status
    with JobService(project, grace_seconds=0.5) as fresh:
        answer = job_status(fresh, recorded.job_id)
        assert fresh.list_jobs() == []
    assert isinstance(answer, Answered) and answer.rerun_call is None
    assert (answer.handle.status, answer.handle.exit_code, answer.handle.finished_at) == (
        status,
        code,
        recorded.finished_at,
    )


def test_cancel_job_twice_answers_cancelled_both_times_and_a_fresh_service_keeps_it(
    project: Path, pids: Pids, tmp_path: Path
) -> None:
    """FR-047: TERM, the grace period, then KILL stops a family that ignores TERM. The second cancel finds the job
    ended and answers the same status, and so does a fresh service's cancel."""
    written = tmp_path / "family"
    with JobService(project, grace_seconds=0.5) as service:
        started = start_job(service, command(python(FAMILY, str(written))))
        assert isinstance(started, Started)
        family = pids.family(written)
        job_id = started.handle.job_id
        answers = [cancel_job(service, job_id), cancel_job(service, job_id)]
        pids.assert_gone(*family)
    with JobService(project, grace_seconds=0.5) as fresh:
        answers.append(cancel_job(fresh, job_id))
    for answer in answers:
        assert isinstance(answer, Answered)
        assert answer.handle.status is JobStatus.cancelled
    assert rows(project)[job_id]["status"] == "cancelled"


def test_a_job_of_a_second_live_service_is_refused_with_owned_elsewhere_and_keeps_running(
    project: Path, services: ExitStack
) -> None:
    """FR-047, FR-013: the cancel is refused with jobs.owned_elsewhere and a jobs.status next action, nothing
    signals the job, and its status still answers running."""
    owner = service_child(project, [("jobs.start", {}, "kernel/build", SLEEP)])
    try:
        (job_id,) = owner.job_ids
        service = open_service(project, services)
        refused = cancel_job(service, job_id)
        assert isinstance(refused, Refused)
        assert (refused.status, refused.code) == (EnvelopeStatus.refused, "jobs.owned_elsewhere")
        assert [(action.tool, action.arguments) for action in refused.next_actions] == [
            ("jobs.status", {"job_id": job_id})
        ]
        answer = job_status(service, job_id)
        assert isinstance(answer, Answered) and answer.handle.status is JobStatus.running
    finally:
        owner.kill()


def test_a_replay_answers_the_running_job_then_the_succeeded_job(
    project: Path, services: ExitStack, tmp_path: Path
) -> None:
    """FR-021, critique C4: the same key and inputs replay the job that ran. While it runs the replay's status is
    running, which spec 24 answers pending; once it succeeded it is succeeded, which spec 24 answers ok."""
    go = tmp_path / "go"
    first = open_service(project, services)
    second = open_service(project, services)
    started = start_job(first, keyed(waits_for(go)))
    assert isinstance(started, Started) and started.handle.status is JobStatus.running
    running = start_job(second, keyed(waits_for(go)))
    assert isinstance(running, Replayed)
    assert (running.handle.job_id, running.status) == (started.handle.job_id, JobStatus.running)
    go.touch()
    assert final(first, started.handle.job_id).handle.status is JobStatus.succeeded
    for service in (first, second):
        succeeded = start_job(service, keyed(waits_for(go)))
        assert isinstance(succeeded, Replayed)
        assert (succeeded.handle.job_id, succeeded.status) == (started.handle.job_id, JobStatus.succeeded)
    assert set(rows(project)) == {started.handle.job_id}


def test_an_interrupted_job_answers_with_the_call_that_started_it(project: Path, services: ExitStack) -> None:
    """FR-011, FR-012: a job whose service was killed answers interrupted with its re-run call, the starting call's
    tool and arguments, key included. A cancel keeps that status and answers the same call."""
    owner = service_child(project, [("jobs.start", CALL, "kernel/build", SLEEP)])
    (job_id,) = owner.job_ids
    owner.kill()
    service = open_service(project, services)
    for answer in (job_status(service, job_id), cancel_job(service, job_id)):
        assert isinstance(answer, Answered)
        assert answer.handle.status is JobStatus.interrupted
        assert answer.rerun_call == ReRunCall(tool="jobs.start", arguments=CALL)


@pytest.mark.skipif(os.geteuid() == 0, reason="root writes a read-only file")
def test_an_unknown_job_while_the_journal_is_off_says_the_journal_is_unavailable(
    project: Path, services: ExitStack
) -> None:
    """Research R7: with the journal off, the id may have been journaled, so the unknown-job finding says so."""
    JobService(project).close()
    (project / ".benchhand" / "state.sqlite").chmod(0o444)
    answer = job_status(open_service(project, services), "earlier00001")
    assert isinstance(answer, Unknown) and answer.code == "jobs.unknown_job"
    assert "job journal is unavailable (read_only)" in answer.finding.message


# -- SC-009 ----------------------------------------------------------------------------------------------------------

JOURNAL_ROWS = 10_000
STATUS_CALLS = 1_000


def fill_journal(project: Path, pids: Pids) -> list[str]:
    """Commit JOURNAL_ROWS succeeded rows of a service that ended: one through the journal, and copies of its
    columns under other ids, in one transaction. Returns their ids."""
    template = "perf00000000"
    queued = JobJournalEntry.model_validate(journal_row(project, pids, job_id=template, status="queued"))
    now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    done = queued.model_dump() | {"status": JobStatus.succeeded, "exit_code": 0, "started_at": now}
    journal = JobJournal(JobsStateDatabase(project))
    try:
        journal.write(JobJournalEntry.model_validate(done | {"finished_at": now}))
    finally:
        journal.close()
    ids = [f"perf{number:08d}" for number in range(JOURNAL_ROWS)]
    with closing(sqlite3.connect(project / ".benchhand" / "state.sqlite")) as connection:
        status, finished_at, entry = connection.execute(
            "SELECT status, finished_at, entry FROM jobs WHERE job_id = ?", (template,)
        ).fetchone()
        with connection:
            connection.executemany(
                "INSERT INTO jobs (job_id, claim_key, status, finished_at, entry) VALUES (?, NULL, ?, ?, ?)",
                [(job_id, status, finished_at, entry.replace(template, job_id)) for job_id in ids[1:]],
            )
    return ids


def test_sc_009_the_p95_of_1000_status_calls_over_10000_journal_rows_is_under_200_ms(
    project: Path, pids: Pids, services: ExitStack, capsys: pytest.CaptureFixture[str]
) -> None:
    """SC-009, T10: a fresh service asks for jobs it didn't start, so every answer comes from the journal through
    the public operation. Setup is excluded from the timing."""
    ids = fill_journal(project, pids)
    service = open_service(project, services)
    assert service.start_report.pruned == ()
    asked = random.Random(9).choices(ids, k=STATUS_CALLS)
    timings: list[float] = []
    for job_id in asked:
        began = time.perf_counter()
        answer = job_status(service, job_id)
        timings.append(time.perf_counter() - began)
        assert isinstance(answer, Answered) and answer.handle.job_id == job_id
    p95 = sorted(timings)[int(0.95 * STATUS_CALLS) - 1]
    with capsys.disabled():
        print(
            f"\nSC-009: p95 of {STATUS_CALLS} job_status calls over {JOURNAL_ROWS} rows: {p95 * 1000:.2f} ms"
        )
    assert p95 < 0.2


# -- the finding table -----------------------------------------------------------------------------------------------


def finding_table() -> dict[str, str]:
    """Each code of data-model.md's finding table, with its result: `error`, `refused` or `none`."""
    text = DATA_MODEL.read_text()
    section = text.split("## Finding codes", 1)[1].split("\n## ", 1)[0]
    return dict(re.findall(r"^\| `(jobs\.[a-z_]+)` \| [^|]+ \| `?(error|refused|none)", section, re.M))


@dataclass
class Case:
    """What a case of the finding table needs: the project, its services and the test's patches."""

    project: Path
    pids: Pids
    services: ExitStack
    monkeypatch: pytest.MonkeyPatch
    tmp_path: Path

    def service(self) -> JobService:
        return open_service(self.project, self.services)

    def start_kind(self, kind: JobKind[Any] | None, name: str) -> Outcome:
        kinds = JobKinds()
        if kind is not None:
            kinds.register(kind)
        arguments = {"fraction": None, "message": None}  # valid JobProgress arguments
        return start_kind_job(self.service(), kinds, JobStartInput(kind=name, arguments=arguments))


def unknown_job(case: Case) -> list[Outcome]:
    service = case.service()
    return [job_status(service, "nosuchjob001"), cancel_job(service, "nosuchjob001")]


def unknown_kind(case: Case) -> list[Outcome]:
    return [case.start_kind(None, "test/none")]


def executable_not_approved(case: Case) -> list[Outcome]:
    def factory(arguments: JobProgress) -> JobSpec:
        return JobSpec("test/report", ["/bin/echo", "hello"])

    kind = JobKind(
        "test/report", JobProgress, repeatable=True, factory=factory, executables=frozenset({sys.executable})
    )
    return [case.start_kind(kind, "test/report")]


def provider_not_approved(case: Case) -> list[Outcome]:
    def launcher(launch: WorkLaunch) -> Any:
        raise AssertionError("a refused provider's work is never launched")

    def factory(arguments: JobProgress) -> WorkSpec:
        return WorkSpec("test/provider", launcher, provider_id="provider-b")

    kind = JobKind(
        "test/provider",
        JobProgress,
        repeatable=False,
        factory=factory,
        providers=frozenset({"provider-a"}),
        recovery_action=ReRunCall(tool="test.recover", arguments={}),
    )
    return [case.start_kind(kind, "test/provider")]


def kind_requires_own_tool(case: Case) -> list[Outcome]:
    return [case.start_kind(None, "version/seal")]


def key_conflict(case: Case) -> list[Outcome]:
    service = case.service()
    assert isinstance(start_job(service, keyed()), Started)
    return [start_job(service, keyed(arguments={"version": "LMP-0004"}))]


def journal_unavailable(case: Case) -> list[Outcome]:
    if os.geteuid() == 0:
        pytest.skip("root writes a read-only file")
    JobService(case.project).close()
    (case.project / ".benchhand" / "state.sqlite").chmod(0o444)
    return [start_job(case.service(), keyed())]


def journal_busy(case: Case) -> list[Outcome]:
    settings = JobSettings(writer_wait_ms=50)
    case.monkeypatch.setattr(service_module, "JobJournal", partial(JobJournal, settings=settings))
    service = case.service()
    with closing(sqlite3.connect(case.project / ".benchhand" / "state.sqlite")) as writer:
        writer.execute("BEGIN IMMEDIATE")
        outcome = start_job(service, keyed())
        writer.execute("ROLLBACK")
    return [outcome]


def start_undetermined(case: Case) -> list[Outcome]:
    def unconfirmed(*args: Any) -> None:
        raise StartUndetermined

    case.monkeypatch.setattr(JobJournal, "confirm_queued", unconfirmed)
    return [start_job(case.service(), keyed())]


def launch_failed(case: Case) -> list[Outcome]:
    missing = str(case.tmp_path / "no-such-program")
    return [start_job(case.service(), unkeyed(JobSpec("kernel/build", [missing])))]


def owned_elsewhere(case: Case) -> list[Outcome]:
    owner = service_child(case.project, [("jobs.start", {}, "kernel/build", SLEEP)])
    case.services.callback(owner.kill)
    return [cancel_job(case.service(), owner.job_ids[0])]


def unverifiable(case: Case) -> list[Outcome]:
    journal_row(case.project, case.pids, job_id="remote000001", host="elsewhere.invalid")
    service = case.service()
    return [job_status(service, "remote000001"), cancel_job(service, "remote000001")]


CASES: dict[str, Callable[[Case], list[Outcome]]] = {
    "jobs.unknown_job": unknown_job,
    "jobs.unknown_kind": unknown_kind,
    "jobs.executable_not_approved": executable_not_approved,
    "jobs.provider_not_approved": provider_not_approved,
    "jobs.kind_requires_own_tool": kind_requires_own_tool,
    "jobs.key_conflict": key_conflict,
    "jobs.journal_unavailable": journal_unavailable,
    "jobs.journal_busy": journal_busy,
    "jobs.start_undetermined": start_undetermined,
    "jobs.launch_failed": launch_failed,
    "jobs.owned_elsewhere": owned_elsewhere,
    "jobs.unverifiable": unverifiable,
}
# The outcome type of the codes that get one of their own; every other case is Refused.
OWN_OUTCOMES: dict[str, type] = {"jobs.unknown_job": Unknown, "jobs.unverifiable": Unverifiable}
# Next actions the finding table names, by code.
NEXT_TOOLS = {
    "jobs.kind_requires_own_tool": ["version.seal"],
    "jobs.key_conflict": ["jobs.status"],
    "jobs.journal_unavailable": ["jobs.start", "jobs.start"],
    "jobs.start_undetermined": ["jobs.start"],
    "jobs.owned_elsewhere": ["jobs.status"],
}


def test_every_code_of_the_finding_table_is_a_case_here_or_named_as_another_operations() -> None:
    table = finding_table()
    assert len(table) == 18
    assert set(table) == set(CASES) | set(NOT_THESE_OPERATIONS)
    assert not set(CASES) & set(NOT_THESE_OPERATIONS)


@pytest.fixture
def case(
    project: Path, pids: Pids, services: ExitStack, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> Case:
    return Case(project, pids, services, monkeypatch, tmp_path)


@pytest.mark.parametrize("code", sorted(CASES))
def test_each_case_of_the_finding_table_is_an_outcome_with_its_code_and_result(code: str, case: Case) -> None:
    """Data-model.md's finding table: the operation returns, never raises, and its finding carries the code, with
    the table's result and next actions."""
    outcomes = CASES[code](case)
    result = finding_table()[code]
    for outcome in outcomes:
        assert isinstance(outcome, OWN_OUTCOMES.get(code, Refused)), outcome
        assert outcome.code == code
        assert outcome.finding.severity.value == "error"
        if isinstance(outcome, Refused):
            assert outcome.status.value == result
            assert [action.tool for action in outcome.next_actions] == NEXT_TOOLS.get(code, [])


def test_kind_arguments_the_kinds_model_refuses_are_an_error_that_names_the_field_and_not_its_value(
    case: Case,
) -> None:
    """A jobs.start whose arguments fail the kind's model returns, with chain.validation.argument_invalid; nothing
    is journaled."""

    def factory(arguments: JobProgress) -> JobSpec:
        raise AssertionError("refused arguments never reach the factory")

    kinds = JobKinds()
    kinds.register(JobKind("test/report", JobProgress, repeatable=True, factory=factory))
    request = JobStartInput(kind="test/report", arguments={"fraction": 7.25})
    outcome = start_kind_job(case.service(), kinds, request)
    assert isinstance(outcome, Refused)
    assert (outcome.status, outcome.code) == (EnvelopeStatus.error, "chain.validation.argument_invalid")
    assert "/fraction" in outcome.finding.message and "7.25" not in outcome.finding.message
    assert rows(case.project) == {}
