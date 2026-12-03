# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Fixtures of the chain wiring test (spec 011, FR-056): three synthetic tools in a registry folder, recording
steps that log every act on a call, and a log of the cut."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from benchhand_contracts.models.envelope.envelope_schema import EnvelopeStatus
from benchhand_contracts.models.tool.descriptor_schema import (
    Access,
    BenchhandToolDescriptorProvisional,
    ExecutionMode,
    StageGateClass,
    ToolAnnotations,
)
from benchhand_core.middleware import (
    CallContext,
    CallState,
    Chain,
    Envelope,
    JsonObject,
    RefusedArgument,
    Surface,
    ToolRegistry,
    bounding,
)
from benchhand_core.middleware.chain import ChainSteps
from benchhand_core.middleware.step import NO_PROVIDER_RAN
from middleware.conftest import write_registry

READ, WRITE, JOB = "synthetic.read", "synthetic.write", "synthetic.job"
TOOLS = (READ, WRITE, JOB)
VALIDATED: JsonObject = {"value": "validated"}


def descriptor(name: str, access: Access, mode: ExecutionMode) -> BenchhandToolDescriptorProvisional:
    read = access is Access.read
    return BenchhandToolDescriptorProvisional(
        name=name,
        title=name,
        description=f"The synthetic tool {name}.",
        access=access,
        stage_gate_class=StageGateClass.none,
        execution_mode=mode,
        phase=2,
        annotations=ToolAnnotations(read_only=read, destructive=False, idempotent=True, open_world=False),
    )


def synthetic_descriptors() -> tuple[BenchhandToolDescriptorProvisional, ...]:
    return (
        descriptor(READ, Access.read, ExecutionMode.sync),
        descriptor(WRITE, Access.write, ExecutionMode.sync),
        descriptor(JOB, Access.write, ExecutionMode.sync_or_job),
    )


def ok_envelope() -> Envelope:
    return Envelope(
        status=EnvelopeStatus.ok, warm=True, warm_reason=NO_PROVIDER_RAN, findings=[], next_actions=[]
    )


def context(surface: Surface = Surface.mcp) -> CallContext:
    return CallContext(
        project_root=None, session_id="session", call_id="call", benchhand_version="0.0.0", surface=surface
    )


@dataclass
class Log:
    """Every step call and body run of one chain, in order."""

    events: list[str] = field(default_factory=list)


@dataclass
class RecordingStep:
    log: Log
    name: str
    answer: Envelope | None = None

    def inbound(self, call: CallState) -> Envelope | None:
        self.log.events.append(f"{self.name}.inbound")
        return self.answer

    def outbound(self, call: CallState) -> None:
        self.log.events.append(f"{self.name}.outbound")

    def commit(self, call: CallState) -> None:
        self.log.events.append(f"{self.name}.commit")


@dataclass
class RecordingValidation(RecordingStep):
    refusal: tuple[RefusedArgument, ...] | None = None

    def check(self, raw: JsonObject, call: CallState) -> Envelope | None:
        self.log.events.append(f"{self.name}.check")
        if self.refusal is None:
            call.arguments = VALIDATED
        else:
            call.refusal = self.refusal
        return self.answer


def recording_steps(
    log: Log,
    answers: Mapping[str, Envelope] | None = None,
    refusal: tuple[RefusedArgument, ...] | None = None,
) -> ChainSteps:
    """Six recording steps; ``answers`` names the steps that end the inbound pass with an envelope, and
    ``refusal`` is the refused arguments validation reports."""
    answers = answers or {}
    later = {name: RecordingStep(log, name, answers.get(name)) for name in ChainSteps._fields[1:]}
    validation = RecordingValidation(log, "validation", answers.get("validation"), refusal)
    return ChainSteps(validation=validation, **later)


@pytest.fixture
def log() -> Log:
    return Log()


@pytest.fixture
def cut_log(log: Log, monkeypatch: pytest.MonkeyPatch) -> Log:
    """The log, which also records each call of the cut."""
    real = bounding.bound

    def recording_bound(result: Envelope, call_context: CallContext) -> Envelope:
        log.events.append("cut")
        return real(result, call_context)

    monkeypatch.setattr(bounding, "bound", recording_bound)
    return log


def body_logging(log: Log, name: str) -> Callable[[CallState], Envelope]:
    def body(call: CallState) -> Envelope:
        log.events.append(f"body:{name}")
        return ok_envelope()

    return body


@pytest.fixture
def registry(tmp_path: Path, log: Log) -> ToolRegistry:
    """The real registry loaded from a folder of the three synthetic tools, whose bodies log their run."""
    folder = write_registry(tmp_path / "tools", *synthetic_descriptors())
    bodies = {name: body_logging(log, name) for name in TOOLS}
    return ToolRegistry.load(bodies, defined_flags=set(), enabled_flags=set(), folder=folder)


def recording_chain(registry: ToolRegistry, steps: ChainSteps) -> Chain:
    """The real chain and dispatch over the registry's tools, with recording steps in the six places."""
    return Chain._with_steps(registry._tools_for_chain(), steps)  # noqa: SLF001 (the chain's test-only constructor)
