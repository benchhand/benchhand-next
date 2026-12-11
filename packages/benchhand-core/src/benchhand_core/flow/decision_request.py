# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The request rules of the decision writer (spec 012, B2; bead `bhn-pah5n`): FR-009, FR-010, FR-044, FR-047 and
FR-062.

`decision_for_request` turns one `TransitionRequest` into the version 3 gate decision that `FlowDecisionWriter`
renders, or refuses it with a `GateDecisionError` that carries one finding and the `flow.transition` calls that fix
it (`next_actions`). It reads no file and writes none, so a refusal leaves `design/decisions/` as it was. The
caller, spec 001's transition service, gives it the loaded flow, the effective policy, the current stage, the
record's gate decisions and the evidence digest; this module never reads them from the request.

The decision it gives is one of:

- an approval of a gate's human step. The gate needs the user's approval unless the resolved requirement for the
  gate says none (`EffectivePolicy.needs_approval`: a policy that loaded, and the step is agent-owned or its mode
  is `auto`). Then the decision carries the request's approval, channel `chat` or `app`, `by` and the quote, and a
  request without one is refused with `decision.approval_missing`. When none is needed the engine records channel
  `auto`, takes no approval from the request and cites the profile or the mode in `approval.by`. A gate the policy
  doesn't hold, no policy and a missing policy file need the approval (fail closed);
- a VOID the user names. It always carries the request's approval and cites, in `supersedes`, the provisional
  decision it withdraws, found by gate and version. A VOID with no provisional left to withdraw is refused with
  `decision.void_unmatched`. `engine_void` is the engine's own VOID, which carries no approval;
- the release step. A request with `to: release` at stage `release` is the edgeless release gate: it takes no edge
  selection and records no transition.

An approval of a gate's human step also carries three fields the engine fills from the context, never from the
request (FR-004, FR-051):

- `relaxation`, the decision that set the gate's mode, when that mode is not `ask` and the gate's human step asks,
  on either approval path. A mode that cites no decision leaves it absent; none is invented.
- `evidence`, the result files the gate decided on (`RequestContext.evidence`), the full-check packet among them,
  written unchanged.
- `accepts_intervals`, when the full check left unproved between-sample intervals (`IntervalFacts.left`): the
  highest-numbered decision of `IntervalFacts.acceptances` on the request's own version (FR-011). An acceptance on
  an earlier version never qualifies. With none on the version the field stays absent, which fails closed: the
  gate's rule then refuses the step.

The target of an approval or a VOID resolves in this order (FR-062): a recorded step first, the provisional
decisions of the request's `version` that no later decision of the gate settles (a VOID withdraws it, and an
approval completes it), and only then the declared edges that leave the current stage. A request whose `to` is the
recorded transition's `to` resolves to that recorded step, also after the stage has moved on; a VOID only ever
resolves to a recorded step. A recorded step whose gate, `from` and `to` the loaded flow no longer declares as an
edge is refused with `decision.transition_undeclared`, an approval and a VOID alike (FR-016). `to` may be omitted when one step is left. With more than one, the request is refused
with `decision.target_ambiguous`, with one `next_actions` entry per candidate stage. A `to` that names no recorded
step and no edge is refused with `decision.transition_undeclared`. An edge that passes through no gate has no
decision to record, so a request that resolves to it is refused the same way.

An approval that reaches the writer, an approval, a user VOID or the release step alike, is checked before anything
is rendered. A channel that is not `app` or `chat` is refused with `decision.request_channel` (`auto` is only the
engine's, and `form` is not used), and a `by` or `quote` empty after `strip()` with `decision.request_blank`. Spec
011's validation refuses the same requests with `chain.validation.argument_invalid`; these refusals hold for a
caller that reaches the writer without it (FR-002, FR-072).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from benchhand_contracts.models.envelope.envelope_schema import EnvelopeNextAction
from benchhand_contracts.models.flow.flow_schema import GateTransition, TransitionRequest
from benchhand_contracts.models.record.common_schema import Stage
from benchhand_contracts.models.record.decision_schema import Approval, Channel, GateDecision, Status
from benchhand_contracts.models.record.policy_schema import Mode

from benchhand_core.flow.decision_writer import RELEASE, GateDecisionError
from benchhand_core.flow.decisions import slug_of
from benchhand_core.flow.definition import Flow
from benchhand_core.flow.policy import EffectivePolicy
from benchhand_core.record import documents
from benchhand_core.record.finding import error
from benchhand_core.record.model import Decision

TRANSITION_TOOL = "flow.transition"

_APPROVAL_MISSING = "the gate's human step needs the user's approval, and the request carries none"
_VOID_APPROVAL_MISSING = "a VOID the user names needs the user's approval, and the request carries none"
_APPROVAL_ACTION = "Ask the user, then repeat the call with their approval: channel chat or app, who decided and their words."
_VOID_UNMATCHED = "the version has no provisional decision left for the VOID to withdraw"
_VOID_UNMATCHED_ACTION = (
    "Name a version, and a stage `to` when needed, that a provisional decision still holds."
)
_TARGET_AMBIGUOUS = "more than one step could take this request, so it needs `to`"
_TARGET_AMBIGUOUS_ACTION = "Repeat the call with `to` naming one of the candidate stages."
_UNDECLARED = "the flow declares no recorded step or edge from the current stage to this target"
_UNDECLARED_ACTION = (
    "Repeat the call with a `to` that a recorded step or an edge from the current stage names."
)
_CHANNEL = "the approval's channel is not a human one: only `app` or `chat` records a person's approval"
_CHANNEL_ACTION = "Repeat the call with the user's approval through channel app or chat."
_BLANK = "the approval's `by` and `quote` must each hold a character that is not whitespace"
_BLANK_ACTION = "Ask the user, then repeat the call with who decided and their words."
_HUMAN_CHANNELS = frozenset({"app", "chat"})
_REMOVED_ACTION = "Change the flow back to declare the edge, or record a new step on an edge it declares."
_NO_GATE = "the edge passes through no gate, so no decision records it"
_NO_GATE_ACTION = "Repeat the call with a `to` whose edge passes through a gate."
_SOURCE_PROFILE = "the flow profile marks the step agent-owned"
_SOURCE_MODE = "the policy mode of the gate is auto"


@dataclass(frozen=True)
class IntervalAcceptance:
    """A decision of the record that accepts the unproved between-sample intervals of its `version`'s full check."""

    id: str
    version: str


@dataclass(frozen=True)
class IntervalFacts:
    """What the full check left of the between-sample intervals: whether any is unproved (`left`), and the record's
    decisions that accept them, each on its version. The writer cites only one on the decided version (FR-011)."""

    left: bool
    acceptances: Sequence[IntervalAcceptance] = ()


@dataclass(frozen=True)
class RequestContext:
    """What the request rules read, from the engine and the record: the loaded flow, the effective policy (None when
    it didn't load), the current stage, the record's gate decisions, the evidence assessment's digest, and the
    decision's date as `YYYY-MM-DD`. `evidence` holds the project paths of the result files the gate decided on,
    the full-check packet among them, which an approval carries unchanged. `intervals` is None when the caller has
    no interval facts, which cites no acceptance (fail closed).

    STUB(bhn-bdbzh): the transition service fills `intervals` from the decision records' `accepts_unproved_intervals`
    fact once a decision field says it, as `activation._decision_facts` does for the activation."""

    flow: Flow
    policy: EffectivePolicy | None
    stage: Stage
    decisions: Sequence[GateDecision]
    evidence_sha256: str
    date: str
    evidence: Sequence[str] = ()
    intervals: IntervalFacts | None = None


@dataclass(frozen=True)
class _Step:
    """A gate step a request can resolve to: the gate, the edge it is on and, for a recorded step, its provisional."""

    gate: str | None
    transition: GateTransition
    provisional: GateDecision | None = None


def _number(decision: GateDecision) -> int:
    return int(decision.id.removeprefix("DR-"))


def _refuse(
    code: str, message: str, pointer: str, action: str, next_actions: Sequence[EnvelopeNextAction] = ()
) -> GateDecisionError:
    finding = error(code, documents.DECISIONS_DIR, message, pointer=pointer, action=action)
    return GateDecisionError(finding, next_actions)


def _call(arguments: dict[str, Any], reason: str, *, needs_user: bool) -> EnvelopeNextAction:
    return EnvelopeNextAction(tool=TRANSITION_TOOL, arguments=arguments, reason=reason, needs_user=needs_user)


def _arguments(request: TransitionRequest, step: _Step | None = None) -> dict[str, Any]:
    """The arguments of the call that repeats `request` but for its approval: the target the record gives, and the
    version, the decision marker (VOID or the release marker) and the listing digest the request carried."""
    arguments: dict[str, Any] = {}
    to = step.transition.to if step is not None else request.to
    if to is not None:
        arguments["to"] = to.value
    if request.version is not None:
        arguments["version"] = request.version
    if request.decision is not None:
        arguments["decision"] = (
            request.decision if request.decision == "void" else request.decision.model_dump()
        )
    if request.listing_sha256 is not None:
        arguments["listing_sha256"] = request.listing_sha256
    return arguments


def _approval_missing(request: TransitionRequest, step: _Step | None, message: str) -> GateDecisionError:
    reason = "The user's approval is missing: ask the user, then repeat the call with it."
    call = _call(_arguments(request, step), reason, needs_user=True)
    return _refuse("decision.approval_missing", message, "/approval", _APPROVAL_ACTION, (call,))


def _request_channel() -> GateDecisionError:
    return _refuse("decision.request_channel", _CHANNEL, "/approval/channel", _CHANNEL_ACTION)


def _request_blank(field: str) -> GateDecisionError:
    return _refuse("decision.request_blank", _BLANK, f"/approval/{field}", _BLANK_ACTION)


def _void_unmatched() -> GateDecisionError:
    return _refuse("decision.void_unmatched", _VOID_UNMATCHED, "/version", _VOID_UNMATCHED_ACTION)


def _undeclared(message: str, action: str) -> GateDecisionError:
    return _refuse("decision.transition_undeclared", message, "/to", action)


def _ambiguous(
    request: TransitionRequest, steps: Sequence[_Step], context: RequestContext
) -> GateDecisionError:
    calls = [
        _call(
            _arguments(request) | {"to": step.transition.to.value},
            f"The step to {step.transition.to.value} is a candidate; name it with `to`.",
            needs_user=_asks(context, step, request),
        )
        for step in steps
    ]
    return _refuse("decision.target_ambiguous", _TARGET_AMBIGUOUS, "/to", _TARGET_AMBIGUOUS_ACTION, calls)


def _asks(context: RequestContext, step: _Step, request: TransitionRequest) -> bool:
    if request.decision == "void" or step.gate is None:
        return True
    return _needs_approval(context, step.gate)


def _needs_approval(context: RequestContext, gate: str) -> bool:
    return True if context.policy is None else context.policy.needs_approval(gate)


# --- the target (FR-062) -------------------------------------------------------------------------------------


def _settled(decisions: Sequence[GateDecision], provisional: GateDecision, settling: set[Status]) -> bool:
    return any(
        later.gate == provisional.gate
        and later.version == provisional.version
        and later.status in settling
        and _number(later) > _number(provisional)
        for later in decisions
    )


def _recorded(context: RequestContext, version: str | None, settling: set[Status]) -> list[_Step]:
    """The provisional decisions of `version` that a decision of `settling` status doesn't settle, as steps."""
    if version is None:
        return []
    return [
        _Step(decision.gate, decision.transition, decision)
        for decision in sorted(context.decisions, key=_number)
        if decision.status is Status.provisional
        and decision.version == version
        and decision.transition is not None
        and not _settled(context.decisions, decision, settling)
    ]


def _edges(context: RequestContext, recorded: Sequence[_Step]) -> list[_Step]:
    """The edges that leave the current stage, apart from those a recorded step already is."""
    known = {(step.transition.from_, step.transition.to) for step in recorded}
    steps = [
        _Step(edge.gate, GateTransition(from_=edge.from_, to=edge.to))
        for edge in context.flow.edges
        if edge.from_ == context.stage
    ]
    return [step for step in steps if (step.transition.from_, step.transition.to) not in known]


def _pick(request: TransitionRequest, pools: Sequence[Sequence[_Step]], context: RequestContext) -> _Step:
    """The one step the first pool with a match gives; `to`, when given, narrows each pool."""
    for pool in pools:
        found = [step for step in pool if request.to is None or step.transition.to == request.to]
        if len(found) == 1:
            return found[0]
        if found:
            raise _ambiguous(request, found, context)
    raise _undeclared(_UNDECLARED, _UNDECLARED_ACTION)


def _approval_step(context: RequestContext, request: TransitionRequest) -> _Step:
    recorded = _recorded(context, request.version, {Status.approved, Status.void})
    step = _declared(context, _pick(request, [recorded, _edges(context, recorded)], context))
    if step.gate is None:
        raise _undeclared(_NO_GATE, _NO_GATE_ACTION)
    return step


def _void_step(context: RequestContext, request: TransitionRequest) -> _Step:
    recorded = _recorded(context, request.version, {Status.void})
    try:
        step = _pick(request, [recorded], context)
    except GateDecisionError as refusal:
        if refusal.code == "decision.target_ambiguous":
            raise
        raise _void_unmatched() from None
    return _declared(context, step)


def _declared(context: RequestContext, step: _Step) -> _Step:
    """`step`, unless it is a recorded step whose (gate, from, to) the loaded flow no longer declares as an edge."""
    if step.provisional is None or any(
        (edge.gate, edge.from_, edge.to) == (step.gate, step.transition.from_, step.transition.to)
        for edge in context.flow.edges
    ):
        return step
    edge = f"{step.transition.from_.value} to {step.transition.to.value}"
    raise _undeclared(
        f"the loaded flow no longer declares gate {step.gate} on the edge {edge}", _REMOVED_ACTION
    )


# --- the decision --------------------------------------------------------------------------------------------


def _front(context: RequestContext, **fields: Any) -> Decision:
    """A gate decision with the request-independent fields; its id is the placeholder the boundary replaces."""
    title = fields.pop("title")
    body = fields.pop("body")
    transition: GateTransition | None = fields.pop("transition", None)
    front = {
        "id": "DR-001",
        "kind": "gate",
        "title": title,
        "date": context.date,
        "evidence_sha256": context.evidence_sha256,
        "transition": None if transition is None else transition.model_dump(by_alias=True, mode="json"),
    } | fields
    front = {key: value for key, value in front.items() if value is not None}
    return Decision(slug_of(title), GateDecision.model_validate(front), f"# {title}\n\n{body}\n")


def _titled(gate: str, what: str, version: str | None) -> str:
    return f"{gate} {what}" if version is None else f"{gate} {what} on {version}"


def _human(request: TransitionRequest) -> Approval | None:
    """The user's approval the request carries, or None when it carries none. The writer refuses one that isn't a
    person's: a channel other than `app` or `chat`, or a blank `by` or `quote`, before anything is rendered."""
    given = request.approval
    if given is None:
        return None
    channel = getattr(given.channel, "value", given.channel)
    if not isinstance(channel, str) or channel not in _HUMAN_CHANNELS:
        raise _request_channel()
    for field in ("by", "quote"):
        text = getattr(given, field, None)
        if not isinstance(text, str) or not text.strip():
            raise _request_blank(field)
    return Approval(channel=Channel(channel), by=given.by, quote=given.quote)


def _auto(context: RequestContext, gate: str) -> tuple[Approval, str]:
    """The approval of a step that needs none, and the sentence that cites the profile or the mode."""
    found = None if context.policy is None else context.policy.gates.get(gate)
    if found is None or not found.asks_user:
        return Approval(
            channel=Channel.auto, by=_SOURCE_PROFILE
        ), f"Recorded through channel auto: {_SOURCE_PROFILE}."
    by = f"{_SOURCE_MODE} ({found.source.value})"
    return Approval(channel=Channel.auto, by=by), f"Recorded through channel auto: {by}."


def _relaxation(context: RequestContext, gate: str) -> str | None:
    """The decision that set the gate's mode, whenever the resolved mode is not `ask` (FR-051): on a step that asks,
    an agent-owned step and the release alike. It changes who must approve in no case. A gate the policy doesn't
    hold and a mode that cites no decision give None."""
    found = None if context.policy is None else context.policy.gates.get(gate)
    if found is None or found.mode is Mode.ask:
        return None
    return found.decision


def _accepts_intervals(context: RequestContext, request: TransitionRequest) -> str | None:
    """The highest-numbered acceptance of the unproved intervals on the request's own version, when the full check
    left some; None when none is left, when the request names no version and when no acceptance is on it (FR-011).
    An acceptance on an earlier version never qualifies."""
    facts = context.intervals
    if facts is None or not facts.left or request.version is None:
        return None
    same = [found for found in facts.acceptances if found.version == request.version]
    return max(same, key=lambda found: int(found.id.removeprefix("DR-"))).id if same else None


def _approved(context: RequestContext, request: TransitionRequest, step: _Step) -> Decision:
    gate = step.gate or ""
    title = _titled(gate, "approved", request.version)
    common = {
        "title": title,
        "status": "approved",
        "gate": gate,
        "stage": step.transition.from_.value,
        "version": request.version,
        "transition": step.transition,
        "evidence": list(context.evidence) or None,
        "relaxation": _relaxation(context, gate),
        "accepts_intervals": _accepts_intervals(context, request),
    }
    supplied = _human(request)  # a supplied approval is checked even on a step that needs none (fail closed)
    if not _needs_approval(context, gate):
        approval, cited = _auto(context, gate)
        return _front(context, **common, approval=approval, body=cited)
    if supplied is None:
        raise _approval_missing(request, step, _APPROVAL_MISSING)
    return _front(context, **common, approval=supplied, body="Approved by the user.")


def _release(context: RequestContext, request: TransitionRequest) -> Decision:
    approval = _human(request)
    if approval is None:
        raise _approval_missing(request, None, _APPROVAL_MISSING)
    return _front(
        context,
        title=_titled(RELEASE, "approved", request.version),
        status="approved",
        gate=RELEASE,
        stage=RELEASE,
        version=request.version,
        evidence=list(context.evidence) or None,
        relaxation=_relaxation(context, RELEASE),
        approval=approval,
        body="Approved by the user.",
    )


def _void(context: RequestContext, provisional: GateDecision, approval: Approval | None) -> Decision:
    return _front(
        context,
        title=_titled(provisional.gate, "withdrawn", provisional.version),
        status="void",
        gate=provisional.gate,
        stage=provisional.stage.value,
        version=provisional.version,
        transition=provisional.transition,
        supersedes=[provisional.id],
        approval=approval,
        body=f"Withdraws {provisional.id}.",
    )


def engine_void(context: RequestContext, provisional: GateDecision) -> Decision:
    """The engine's own VOID of `provisional`, after a failing full check or a MAJOR light-review finding. It cites
    the provisional decision and carries no approval (FR-010, FR-047)."""
    return _void(context, provisional, None)


def _user_void(context: RequestContext, request: TransitionRequest) -> Decision:
    step = _void_step(context, request)
    approval = _human(request)
    if approval is None:
        raise _approval_missing(request, step, _VOID_APPROVAL_MISSING)
    if step.provisional is None:  # a VOID resolves to a recorded step only
        raise _void_unmatched()
    return _void(context, step.provisional, approval)


def _is_release_step(context: RequestContext, request: TransitionRequest) -> bool:
    return request.to is Stage.release and context.stage is Stage.release


def decision_for_request(context: RequestContext, request: TransitionRequest) -> Decision:
    """The gate decision `request` asks for, or a `GateDecisionError` with the finding and `next_actions` that
    refuse it. The decision still lacks its number, which the write boundary gives."""
    if request.decision == "void":
        return _user_void(context, request)
    if _is_release_step(context, request):
        return _release(context, request)
    return _approved(context, request, _approval_step(context, request))


__all__ = ["TRANSITION_TOOL", "RequestContext", "decision_for_request", "engine_void"]
