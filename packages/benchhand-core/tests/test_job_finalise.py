# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The finaliser seam of a job: FinishedJob, the ResultFinaliser protocol and the KeepOutput stub."""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path

import pytest
from benchhand_contracts.models.jobs.job_schema import JobStatus
from benchhand_core.jobs import JobSpec, JobStart
from benchhand_core.jobs.finalise import FinishedJob, KeepOutput, ResultFinaliser
from benchhand_core.middleware.digest import canonical_json


def _finished(status: JobStatus = JobStatus.succeeded, output: bytes | None = b"{}") -> FinishedJob:
    return FinishedJob(
        job_id="abc123def456", tool="jobs.start", arguments={"kind": "demo"}, status=status, output=output
    )


def test_finished_job_holds_what_the_finaliser_needs() -> None:
    finished = _finished(output=b'{"n": 1}')
    assert (finished.job_id, finished.tool, finished.arguments, finished.status, finished.output) == (
        "abc123def456",
        "jobs.start",
        {"kind": "demo"},
        JobStatus.succeeded,
        b'{"n": 1}',
    )
    with pytest.raises(dataclasses.FrozenInstanceError):
        finished.status = JobStatus.failed  # type: ignore[misc]


@pytest.mark.parametrize("status", [JobStatus.succeeded, JobStatus.failed, JobStatus.cancelled])
def test_finished_job_takes_each_final_status(status: JobStatus) -> None:
    assert _finished(status).status is status


@pytest.mark.parametrize("status", [JobStatus.interrupted, JobStatus.queued, JobStatus.running])
def test_finished_job_refuses_a_status_that_is_not_finalised(status: JobStatus) -> None:
    with pytest.raises(ValueError, match=status.value):
        _finished(status)


def test_keep_output_returns_the_rfc8785_bytes_of_status_and_output() -> None:
    result = KeepOutput().finalise(_finished(output=b'{"z": 1, "a": [1.0, "x"]}'))
    assert result == b'{"output":{"a":[1,"x"],"z":1},"status":"succeeded"}'


@pytest.mark.parametrize("status", [JobStatus.failed, JobStatus.cancelled])
def test_keep_output_with_no_output_writes_null(status: JobStatus) -> None:
    result = KeepOutput().finalise(_finished(status, output=None))
    assert result == canonical_json({"status": status.value, "output": None})
    assert json.loads(result) == {"output": None, "status": status.value}


def test_keep_output_refuses_output_that_is_not_json() -> None:
    with pytest.raises(ValueError):
        KeepOutput().finalise(_finished(output=b"not json"))


def test_keep_output_is_a_result_finaliser() -> None:
    finaliser: ResultFinaliser = KeepOutput()  # pyright checks the protocol here
    assert finaliser.finalise(_finished(output=b"[]")) == b'{"output":[],"status":"succeeded"}'


def test_job_start_carries_a_finaliser_that_defaults_to_keep_output(tmp_path: Path) -> None:
    spec = JobSpec(kind="demo", argv=["true"], cwd=tmp_path)
    assert isinstance(JobStart(tool="jobs.start", arguments={}, spec=spec).finaliser, KeepOutput)

    class Mine:
        def finalise(self, finished: FinishedJob) -> bytes:
            return b"{}"

    mine = Mine()
    assert JobStart(tool="jobs.start", arguments={}, spec=spec, finaliser=mine).finaliser is mine
