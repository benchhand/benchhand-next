# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Errors of the job service."""

from __future__ import annotations

import copy
from collections.abc import Mapping

from benchhand_contracts.models.jobs.job_schema import JobHandle, ReRunCall
from pydantic import JsonValue


class JobError(RuntimeError):
    """A job cannot be started, found, or asked to do what was requested."""


class UnknownJob(JobError):
    """No job of that id in this session or the journal."""


class JobNotSucceeded(JobError):
    """A result was requested of a job that has not succeeded."""


class RecordError(JobError):
    """A job's journal row fails a read rule of the job contract."""


class JobUnverifiable(JobError):
    """An unfinished job journaled on another host, or whose owner can't be checked from here. It answers neither
    running nor interrupted, and its row stays as written (spec 004 FR-016)."""

    code = "jobs.unverifiable"


class JobResultTooLarge(JobError):
    """A result file over the fixed result cap (``RESULT_MAX_BYTES``), refused before it is read."""

    code = "jobs.result_too_large"


class OwnedElsewhere(JobError):
    """A refusal: a cancel of a job that another live server owns, which nothing here signals (FR-047)."""

    code = "jobs.owned_elsewhere"

    def __init__(self, job_id: str, owner_pid: int) -> None:
        self.job_id = job_id
        super().__init__(f"job {job_id} is owned by process {owner_pid}, which still runs")


class TooManyRunning(JobError):
    """A refusal: the service already runs `limit` jobs (`jobs.max_running_jobs`, FR-055). The start leaves no row
    and spawns nothing. `running_job_id` is one job that runs, which the next action asks about."""

    code = "jobs.too_many_running"

    def __init__(self, limit: int, running_job_id: str) -> None:
        self.limit = limit
        self.running_job_id = running_job_id
        super().__init__(
            f"this service already runs {limit} jobs, the most it runs at once; no job was started"
        )


class LaunchFailed(JobError):
    """An error: the program of a start's job could not be started after its row was committed, so `handle` is
    `failed` with `jobs.launch_failed`, as is its row (FR-024, FR-050). `launch_error` is what the launch raised, or
    None for the job of an earlier unconfirmed start, whose launch error isn't kept. The message names the error's
    type, never its text."""

    code = "jobs.launch_failed"

    def __init__(self, handle: JobHandle, launch_error: Exception | None) -> None:
        self.handle = handle
        self.launch_error = launch_error
        cause = "" if launch_error is None else f" ({type(launch_error).__name__})"
        super().__init__(f"{handle.error}{cause}; job {handle.job_id} is recorded failed")


class KindRequiresOwnTool(JobError):
    """A refusal: a jobs.start of an `OwnToolJobKind`, which only its own tool starts (FR-048). The tool is the kind
    with `/` read as `.`, and `next_action` calls it with the arguments given for the kind."""

    code = "jobs.kind_requires_own_tool"

    def __init__(self, kind: str, arguments: Mapping[str, JsonValue]) -> None:
        self.kind = kind
        self.tool = kind.replace("/", ".")
        super().__init__(f"a {kind} job starts only through its own tool, {self.tool}, not jobs.start")
        self.next_action = ReRunCall(tool=self.tool, arguments=copy.deepcopy(dict(arguments)))


class UnknownKind(JobError):
    """An error: a jobs.start of a kind no host code registered (FR-054, research R13)."""

    code = "jobs.unknown_kind"

    def __init__(self, kind: str) -> None:
        self.kind = kind
        super().__init__(f"no job kind {kind} is registered")


class ExecutableNotApproved(JobError):
    """A refusal: a kind's factory returned a command whose executable its registration doesn't list (FR-054)."""

    code = "jobs.executable_not_approved"

    def __init__(self, kind: str, executable: str) -> None:
        self.kind = kind
        self.executable = executable
        super().__init__(f"the {kind} kind's registration doesn't approve the executable {executable}")


class ProviderNotApproved(JobError):
    """A refusal: a kind's factory returned work whose provider id its registration doesn't list (FR-054)."""

    code = "jobs.provider_not_approved"

    def __init__(self, kind: str, provider_id: str | None) -> None:
        self.kind = kind
        self.provider_id = provider_id
        super().__init__(f"the {kind} kind's registration doesn't approve the provider {provider_id}")
