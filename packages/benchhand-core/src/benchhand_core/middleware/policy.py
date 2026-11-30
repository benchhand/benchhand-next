# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The policy step and its stage-check slot (spec 011, FR-039 to FR-041, FR-032; research R8).

The step holds no stage, gate or mode rule: a tool of class ``none`` passes without a question, and for a
``seal``, ``freeze`` or ``release`` tool the step asks the ``StageCheck`` in ``ChainSlots.stage_check`` and turns a
refusal into a ``refused`` envelope in the shape of spec 001, FR-010. It checks no token, signature or caller
identity (FR-041). A job starts from the body of the tool whose work it runs, after this step has passed with that
tool's descriptor (FR-023, research R11), so a refusal here means no job starts."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from benchhand_contracts.models.envelope.envelope_schema import EnvelopeNextAction, EnvelopeStatus
from benchhand_contracts.models.tool.descriptor_schema import StageGateClass

from benchhand_core.middleware import findings as codes
from benchhand_core.middleware.step import NO_PROVIDER_RAN, CallContext, CallState, Envelope
from benchhand_core.record.finding import Finding, Severity


@dataclass(frozen=True)
class StageAllowed:
    """The stage check lets the call run."""


@dataclass(frozen=True)
class StageRefused:
    """The stage check refuses the call, in the shape of spec 001, FR-010: the code of the refusal's one finding,
    the reason, and at least one next action. It keeps its own copies of the next actions."""

    code: str
    reason: str
    next_actions: tuple[EnvelopeNextAction, ...]

    def __post_init__(self) -> None:
        if not self.next_actions:
            raise ValueError("a stage refusal needs at least one next action (spec 001, FR-010)")
        # The generated finding model checks the code against the finding code pattern.
        refusal_finding(self, subject="chain.policy")
        copies = tuple(action.model_copy(deep=True) for action in self.next_actions)
        object.__setattr__(self, "next_actions", copies)


StageDecision = StageAllowed | StageRefused


class StageCheck(Protocol):
    """The flow engine's stage check (spec 001, FR-043), asked only about a tool of class ``seal``, ``freeze`` or
    ``release`` (FR-040)."""

    def check(self, context: CallContext, stage_gate_class: StageGateClass) -> StageDecision:
        """Whether a tool of ``stage_gate_class`` may run now, for the call's ``context``."""
        ...


class StageCheckUnavailable:
    """The default stage check until spec 001's lands: it can't reach an answer, so it refuses every call it is
    asked about (FR-032, research R8)."""

    # STUB(bhn-ibwg): spec 001's FlowStageCheck replaces this default in ChainSlots.stage_check.

    def check(self, context: CallContext, stage_gate_class: StageGateClass) -> StageDecision:
        guide = EnvelopeNextAction(
            tool="flow.guide",
            reason="Ask the flow guide where the design stands and what comes next.",
            needs_user=False,
        )
        reason = (
            f"No stage check is available, so a {stage_gate_class.value} tool can't run at any stage yet."
        )
        return StageRefused(code=codes.POLICY_STAGE_UNKNOWN, reason=reason, next_actions=(guide,))


def refusal_finding(refused: StageRefused, subject: str) -> Finding:
    """The one error finding of a stage refusal, about ``subject``."""
    return codes.chain_finding(refused.code, Severity.error, subject, refused.reason)


class PolicyStep:
    """The policy step over one stage check (FR-039, FR-040)."""

    def __init__(self, stage_check: StageCheck) -> None:
        self._stage_check = stage_check

    def inbound(self, call: CallState) -> Envelope | None:
        descriptor = call.descriptor
        if descriptor is None:
            # Only an unknown-tool dispatch refusal has no descriptor, and no inbound step runs on it.
            raise RuntimeError("the policy step got a call with no tool")
        stage_gate_class = descriptor.stage_gate_class
        if stage_gate_class is StageGateClass.none:
            return None
        decision = self._stage_check.check(call.context, stage_gate_class)
        if isinstance(decision, StageAllowed):
            return None
        if not isinstance(decision, StageRefused):
            # An answer that is neither allows nothing: the chain stops the call as a policy failure (FR-032).
            raise TypeError("the stage check gave no stage decision")
        return Envelope(
            status=EnvelopeStatus.refused,
            warm=True,
            warm_reason=NO_PROVIDER_RAN,
            reason=decision.reason,
            findings=[refusal_finding(decision, subject=descriptor.name)],
            next_actions=_validated_next_actions(decision),
        )

    def outbound(self, call: CallState) -> None:
        return None

    def commit(self, call: CallState) -> None:
        return None


def _validated_next_actions(refused: StageRefused) -> list[EnvelopeNextAction]:
    """Copies of the refusal's next actions, each built again through the generated model, because the check may
    have changed an action it kept after the refusal was made. A refusal left with no valid next action raises,
    and the chain stops the call as a policy failure (FR-032)."""
    actions = [
        EnvelopeNextAction.model_validate(action.model_dump(exclude_unset=True))
        for action in refused.next_actions
    ]
    if not actions:
        raise ValueError("the stage refusal has no next action (spec 001, FR-010)")
    return actions
