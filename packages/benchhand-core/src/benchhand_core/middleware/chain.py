# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The chain every tool call passes (spec 011, FR-020, FR-021, FR-026, FR-027, FR-030; research R6).

The six steps sit in a fixed order: validation, policy, audit, provenance, cache, telemetry. Inbound they act in
that order, and the first envelope a step returns, a refusal or a cache answer, ends the inbound pass and skips
the body. Outbound every step acts in reverse on whatever envelope the call has, with the cut between
provenance and audit (FR-063). Then audit and telemetry commit, in that order, on the final envelope."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import NamedTuple

from benchhand_core.middleware import bounding
from benchhand_core.middleware.descriptors import ToolDescriptor
from benchhand_core.middleware.findings import order_findings
from benchhand_core.middleware.step import (
    CallContext,
    CallState,
    Envelope,
    JsonObject,
    Step,
    ValidationStep,
)

ToolBody = Callable[[CallState], Envelope]
"""A tool's body: it reads the validated ``call.arguments``, never the raw value, and returns its envelope."""


@dataclass(frozen=True)
class BoundTool:
    """A tool's descriptor with the body that runs it."""

    descriptor: ToolDescriptor
    body: ToolBody


@dataclass(frozen=True)
class ChainSlots:
    """The only configurable part of the chain (FR-030). An empty slot passes the call through."""

    stage_check: None = None
    """The policy step's stage check; bhn-k3n1 gives the slot its type."""
    cache: None = None
    """The cache; bhn-w1l5 gives the slot its type."""
    telemetry: None = None
    """The telemetry; bhn-w1l5 gives the slot its type."""


class ChainSteps(NamedTuple):
    """The six steps; the field order is the chain's order (FR-020)."""

    validation: ValidationStep
    policy: Step
    audit: Step
    provenance: Step
    cache: Step
    telemetry: Step


class PassThroughStep:
    """A step that lets every call through and adds nothing."""

    def inbound(self, call: CallState) -> Envelope | None:
        return None

    def outbound(self, call: CallState) -> None:
        return None

    def commit(self, call: CallState) -> None:
        return None


class PassThroughValidation(PassThroughStep):
    """A validation step that accepts the arguments as given."""

    def check(self, raw: JsonObject, call: CallState) -> Envelope | None:
        call.arguments = raw
        return None


def _steps_for(slots: ChainSlots) -> ChainSteps:
    # Every slot is empty until bhn-k3n1 and bhn-w1l5 give them types, so each position passes through.
    return ChainSteps(
        validation=PassThroughValidation(),
        policy=PassThroughStep(),
        audit=PassThroughStep(),
        provenance=PassThroughStep(),
        cache=PassThroughStep(),
        telemetry=PassThroughStep(),
    )


class Chain:
    """The one path by which a tool runs (FR-022)."""

    def __init__(self, tools: Mapping[str, BoundTool], slots: ChainSlots | None = None) -> None:
        self._bind(tools, _steps_for(slots or ChainSlots()))

    @classmethod
    def _with_steps(cls, tools: Mapping[str, BoundTool], steps: ChainSteps) -> Chain:
        """For tests only: a chain over ``steps`` in place of the steps the slots build."""
        chain = cls.__new__(cls)
        chain._bind(tools, steps)
        return chain

    def _bind(self, tools: Mapping[str, BoundTool], steps: ChainSteps) -> None:
        self._tools = dict(tools)
        self._steps = steps

    def call(self, tool_name: str, arguments: JsonObject, context: CallContext) -> Envelope:
        """Run the tool ``tool_name`` on ``arguments`` through the six steps, and return its envelope."""
        tool = self._tools[tool_name]  # STUB(bhn-hrzx): dispatch refuses an unknown name with a finding.
        call = CallState(descriptor=tool.descriptor, context=context)
        answer = self._inbound(call, arguments)
        call.envelope = tool.body(call) if answer is None else answer
        self._outbound(call)
        self._commit(call)
        return _envelope(call)

    def _inbound(self, call: CallState, raw: JsonObject) -> Envelope | None:
        steps = self._steps
        answer = steps.validation.check(raw, call)
        for step in (steps.policy, steps.audit, steps.provenance, steps.cache, steps.telemetry):
            if answer is not None:
                return answer
            answer = step.inbound(call)
        return answer

    def _outbound(self, call: CallState) -> None:
        steps = self._steps
        for step in (steps.telemetry, steps.cache, steps.provenance):
            step.outbound(call)
        _place_added(call)
        bounding.cut(call)
        for step in (steps.audit, steps.policy, steps.validation):
            step.outbound(call)
        _place_added(call)

    def _commit(self, call: CallState) -> None:
        self._steps.audit.commit(call)
        _place_added(call)
        self._steps.telemetry.commit(call)


def _place_added(call: CallState) -> None:
    """Move the findings steps added into the envelope, in order, dropping none (FR-028, FR-029)."""
    envelope = _envelope(call)
    if call.added:
        findings = order_findings([*envelope.findings, *call.added])
        call.envelope = envelope.model_copy(update={"findings": findings})
        call.added.clear()


def _envelope(call: CallState) -> Envelope:
    if call.envelope is None:
        raise RuntimeError("a step removed the call's envelope")
    return call.envelope
