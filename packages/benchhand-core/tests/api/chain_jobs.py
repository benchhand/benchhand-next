# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Starts jobs the way a tool body does: through a real ``Chain``, with the finaliser of ``CallState.job_finaliser()``
(spec 004 B5, bhn-3rzy; spec 011 FR-062).

Phase 3 registers the real ``jobs.start`` tool. Until then a synthetic ``jobs.start`` stands in for it: its body
starts the job with the ``JobStart`` a test gives it, but with the chain's finaliser, and its output contract takes
any object as a payload. The chain writes the call's audit entry and stamp as it does for any call, and builds each
job's finalised result when the job ends."""

from __future__ import annotations

import itertools
import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace

from benchhand_contracts import schema_at
from benchhand_contracts.models.envelope.envelope_schema import EnvelopeStatus
from benchhand_contracts.models.jobs.job_schema import JobStatus
from benchhand_contracts.models.jobs.tools_schema import JobStartInput
from benchhand_contracts.models.tool.descriptor_schema import ExecutionMode
from benchhand_contracts.models.tool.registry_schema import ContractReference
from benchhand_core.envelope.builder import ResultParts, build
from benchhand_core.jobs import (
    JobKinds,
    JobService,
    JobStart,
    Refused,
    Replayed,
    StartOutcome,
)
from benchhand_core.jobs import (
    start_job as start_job_with_its_finaliser,
)
from benchhand_core.jobs import (
    start_kind_job as start_kind_job_with_its_finaliser,
)
from benchhand_core.jobs.finalise import FinishedJob, ResultFinaliser
from benchhand_core.jobs.keys import IDEMPOTENCY_KEY_FIELD
from benchhand_core.middleware import BoundTool, CallContext, CallState, Chain, Envelope, Surface
from benchhand_core.middleware.audit import AUDIT_PATH
from benchhand_core.middleware.registry import ToolSchemas
from middleware.conftest import CONTRACTS, NO_PAYLOAD_ID, tool_descriptor
from middleware.test_audit_step import entries_in
from pydantic import JsonValue

JOBS_START = "jobs.start"
JOB_START_INPUT_ID = f"{CONTRACTS}jobs/tools.schema.json#/$defs/JobStartInput"
NO_ARGUMENTS: dict[str, JsonValue] = {"kind": "kernel/build", "arguments": {}}
"""The arguments of an unkeyed jobs.start call that passes its input contract."""
_CALLS = itertools.count(1)


@dataclass
class CountingFinaliser:
    """Wraps a finaliser and keeps each ``FinishedJob`` it was handed and the bytes it returned."""

    inner: ResultFinaliser
    handed: list[FinishedJob] = field(default_factory=list)
    returned: list[bytes] = field(default_factory=list)

    def finalise(self, finished: FinishedJob) -> bytes:
        self.handed.append(finished)
        result = self.inner.finalise(finished)
        self.returned.append(result)
        return result


@dataclass
class Counted:
    """A ``wrap`` for ``start_job`` that counts: it wraps each chain finaliser in a ``CountingFinaliser`` and keeps
    them in the order the jobs were started."""

    finalisers: list[CountingFinaliser] = field(default_factory=list)

    def __call__(self, inner: ResultFinaliser) -> ResultFinaliser:
        counting = CountingFinaliser(inner)
        self.finalisers.append(counting)
        return counting

    @property
    def handed(self) -> list[FinishedJob]:
        """Every job any finaliser was handed, in the order it was handed."""
        return [finished for counting in self.finalisers for finished in counting.handed]

    @property
    def returned(self) -> dict[str, bytes]:
        """The bytes each finalised job was given, by job id."""
        return {
            finished.job_id: result
            for counting in self.finalisers
            for finished, result in zip(counting.handed, counting.returned, strict=True)
        }


def output_schema(payload: dict[str, object] | None = None) -> dict[str, object]:
    """The synthetic tool's output contract: an envelope whose payload is ``payload``, any object by default."""
    return {
        "$id": f"{CONTRACTS}tools/{JOBS_START}.output.schema.json",
        "properties": {"payload": payload if payload is not None else {"type": "object"}},
    }


def _schemas(payload: dict[str, object] | None) -> ToolSchemas:
    return ToolSchemas(
        input=ContractReference.model_validate({"id": JOB_START_INPUT_ID, "version": "0.1.0"}),
        payload=ContractReference.model_validate({"id": NO_PAYLOAD_ID, "version": "0.1.0"}),
        input_schema=schema_at(JOB_START_INPUT_ID),
        output_schema=output_schema(payload),
    )


def start_job(
    service: JobService,
    start: JobStart,
    *,
    wrap: Callable[[ResultFinaliser], ResultFinaliser] | None = None,
    payload: dict[str, object] | None = None,
) -> StartOutcome:
    """``start_job`` on ``service`` for the call of ``JOBS_START`` with ``start``'s arguments, whose job takes the
    chain's finaliser in place of ``start``'s own, wrapped by ``wrap`` if given, and whose payload contract is
    ``payload``. The outcome is the one the operation answered; an error it raised is raised here."""
    return _called(
        service,
        start.arguments,
        lambda finaliser: start_job_with_its_finaliser(service, replace(start, finaliser=finaliser)),
        wrap,
        payload,
    )


def start_kind_job(service: JobService, kinds: JobKinds, request: JobStartInput) -> StartOutcome:
    """``start_kind_job`` for the jobs.start call ``request``, whose job takes the chain's finaliser."""
    arguments = request.model_dump(mode="json", exclude_none=True)
    return _called(
        service,
        arguments,
        lambda finaliser: start_kind_job_with_its_finaliser(service, kinds, request, finaliser),
        None,
        None,
    )


def _called(
    service: JobService,
    arguments: Mapping[str, JsonValue],
    run: Callable[[ResultFinaliser], StartOutcome],
    wrap: Callable[[ResultFinaliser], ResultFinaliser] | None,
    payload: dict[str, object] | None,
) -> StartOutcome:
    seen: list[StartOutcome] = []
    raised: list[Exception] = []

    def body(call: CallState) -> Envelope:
        finaliser = call.job_finaliser()
        try:
            seen.append(run(finaliser if wrap is None else wrap(finaliser)))
        except Exception as error:  # the chain would turn it into an error envelope, so keep it for the test
            raised.append(error)
            raise
        return _envelope_of(seen[0])

    descriptor = tool_descriptor(JOBS_START).model_copy(
        update={"execution_mode": ExecutionMode.sync_or_job, "idempotency_key": IDEMPOTENCY_KEY_FIELD}
    )
    chain = Chain({JOBS_START: BoundTool(descriptor, body)}, schemas={JOBS_START: _schemas(payload)})
    context = CallContext(
        project_root=service.project_root,
        session_id="session",
        call_id=f"call-{next(_CALLS)}",
        benchhand_version="0.0.0",
        surface=Surface.mcp,
    )
    chain.call(JOBS_START, json.dumps(arguments).encode(), context)
    if raised:
        raise raised[0]
    assert seen, "the call didn't reach the body of the synthetic jobs.start"
    return seen[0]


def _envelope_of(outcome: StartOutcome) -> Envelope:
    if isinstance(outcome, Refused):
        return build(
            ResultParts(
                status=outcome.status, findings=[outcome.finding], next_actions=list(outcome.next_actions)
            )
        )
    if isinstance(outcome, Replayed) and outcome.status is JobStatus.succeeded:
        return build(ResultParts(status=EnvelopeStatus.ok, payload={"jobId": outcome.handle.job_id}))
    return build(ResultParts(status=EnvelopeStatus.pending, job=outcome.handle))


def audit_entries(service: JobService) -> list[dict[str, object]]:
    """Every audit entry of the service's project, each checked against its contract."""
    folder = service.project_root / AUDIT_PATH
    return entries_in(folder) if folder.exists() else []


def completion_entries(service: JobService, job_id: str) -> list[dict[str, object]]:
    """The audit entries that finalising the job ``job_id`` wrote: the entries with its job id, less the pending one
    that its start wrote."""
    return [
        entry
        for entry in audit_entries(service)
        if entry.get("job_id") == job_id and entry["status"] != EnvelopeStatus.pending.value
    ]
