# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The policy service: each gate's effective mode, the rigor, and policy changes (spec 001, FR-025 to FR-031,
FR-033, FR-063, FR-074; research R3, R11).

`PolicyService.load` reads hw/policy.yaml as a reader takes it through the write boundary (`effective_text`), so a
policy change that isn't in force yet isn't read. Its bytes pass `file_bound` before they are parsed, and a file
over a bound gives its one `flow.load.limit_exceeded` finding (FR-063). The record service then checks them
against `record/policy` 2.0.0, which refuses a mode or a default other than `ask` without its decision (FR-026) and
`auto` on a commitment gate (FR-027). The service refuses a policy that names a gate the flow doesn't declare.

Each gate the flow declares gets its mode and the source of that mode:

- `no_policy`: there is no policy file, so the gate asks (FR-025);
- `gate`: the gate's own entry;
- `default`: the policy's default;
- `key_gate`: a commitment gate under `default: auto`, which reads `ask` (FR-027; critique C4);
- `override`: the test-only `mode_override` the caller passes (FR-028, R11). No policy field sets one, and the
  override obeys the key-gate rule: `auto` on a commitment gate is refused.

A mode applies only to a human step that asks (FR-074). A step the flow makes agent-owned (`asks_user: false`)
asks only when the gate has its own policy entry or an override, which needs no citation for `ask`, since it adds
assurance. The default never makes an agent-owned step ask. `GateMode.asks_user` says which it is; the transition
records an agent-owned step's decision with channel `auto`, citing the profile (FR-011).

Under `regulated` the rigor lists apply as well as each gate's own requirements: `check_rigor` is the union of
every list's messages, each once, in the order first given, and holds only when it is empty (FR-031). Under
`standard` no rigor list runs.

`PolicyService.set` makes one change, writes one decision record for it through the write boundary and its
`DecisionWriter`, with hw/policy.yaml as the commit's effect (FR-030, FR-061). `benchhand policy set` is its only
caller outside tests (spec 009). The change refuses what the load would refuse, and writes nothing then.

Known limit: FR-026 requires a citation, not a lookup, so the cited relaxation decision's existence is not
checked. Spec 012's decision reader isn't on main yet.

`EffectivePolicy` with its `Source` and `GateMode`, and the change types, are contract shapes that bead `bhn-p7y1`
defines (`contracts/flow/transition` and `contracts/policy/effective`). Until then they are internal types, each
marked `STUB(bhn-p7y1)`, and they swap to the generated models when that bead lands (ADR-0017).
No finding quotes a value of the policy file; a gate id appears only as a finding's subject.
"""

from __future__ import annotations

import dataclasses
import datetime
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from types import MappingProxyType
from typing import Any

from benchhand_contracts import Finding
from benchhand_contracts.models.flow.activation_schema import GatePolicyFacts
from benchhand_contracts.models.record.decision_schema import DesignDecision, Status1
from benchhand_contracts.models.record.policy_schema import Mode, Rigor

from benchhand_core.flow.boundary import WriteBoundary, WriteOutcome, WriteSession, effective_text
from benchhand_core.flow.definition import Flow, RuleListKind
from benchhand_core.flow.files import FlowFileError, project_anchor
from benchhand_core.flow.findings import (
    KEY_GATE_AUTO,
    OVERRIDE_UNDECLARED_GATE,
    POLICY_UNDECLARED_GATE,
    RELAXATION_UNCITED,
)
from benchhand_core.flow.limits import DEFAULT_LIMITS, FlowLimits, file_bound
from benchhand_core.flow.loader import COMMITMENT_GATES
from benchhand_core.flow.merge import Evaluate, merge_rule_lists
from benchhand_core.flow.records import error_findings
from benchhand_core.record import documents
from benchhand_core.record.errors import RecordError, RecordTooLargeError
from benchhand_core.record.finding import error
from benchhand_core.record.formats import render_yaml
from benchhand_core.record.model import Decision, Policy, as_json
from benchhand_core.record.store import decoded_text, document_from_text

__all__ = [
    "KEY_GATES",
    "POLICY",
    "DefaultChange",
    "EffectivePolicy",
    "GateMode",
    "GateModeChange",
    "PolicyChange",
    "PolicyChangeOutcome",
    "PolicyLoad",
    "PolicyService",
    "RigorChange",
    "RigorResult",
    "Source",
    "check_rigor",
]

POLICY = documents.POLICY.path

KEY_GATES = frozenset(COMMITMENT_GATES.values())
"""The commitment gates, which always need the user: no entry, default or override sets them to `auto` (FR-027)."""

_UNDECLARED = "the policy names a gate the flow doesn't declare"
_OVERRIDE_UNDECLARED = "the test-only mode override names a gate the flow doesn't declare"
_KEY_GATE_AUTO = "a commitment gate always needs the user, so its mode can't be auto"
_UNCITED = "a mode other than ask needs the decision that records the relaxation"

_SLUG = "policy-change"
_BODY_QUOTE = "The user's words:\n\n"


# STUB(bhn-p7y1): the generated policy/effective model's source enum replaces this.
class Source(StrEnum):
    """Where a gate's effective mode comes from. `override` is test-only. It swaps to the generated model when
    bead `bhn-p7y1` lands."""

    gate = "gate"
    default = "default"
    key_gate = "key_gate"
    no_policy = "no_policy"
    override = "override"


# STUB(bhn-p7y1): the generated policy/effective gate entry replaces this.
@dataclass(frozen=True)
class GateMode:
    """A gate's effective mode, its source and the decision its relaxation cites (None for `ask`, `key_gate`,
    `no_policy` and `override`). `asks_user` is whether the gate's human step asks, so that the mode applies to
    it: the flow's `asks_user`, or true when the gate has its own policy entry or an override (FR-074). It swaps to
    the generated model when bead `bhn-p7y1` lands."""

    mode: Mode
    source: Source
    decision: str | None
    asks_user: bool


# STUB(bhn-p7y1): the generated policy/effective EffectivePolicy replaces this.
@dataclass(frozen=True)
class EffectivePolicy:
    """Every declared gate's `GateMode`, in the flow's gate order, with the default, its decision and the
    rigor. It swaps to the generated model when bead `bhn-p7y1` lands."""

    gates: Mapping[str, GateMode]
    default: Mode
    decision: str | None
    rigor: Rigor

    def __post_init__(self) -> None:
        object.__setattr__(self, "gates", MappingProxyType(dict(self.gates)))

    def mode(self, gate: str) -> GateMode:
        """`gate`'s effective mode; a KeyError for a gate the flow doesn't declare."""
        return self.gates[gate]

    def facts(self, gate: str) -> GatePolicyFacts:
        """What `gate`'s requirements read as `policy` (FR-029): its effective mode and the rigor."""
        return GatePolicyFacts(mode=self.gates[gate].mode, rigor=self.rigor)


@dataclass(frozen=True)
class PolicyLoad:
    """The effective policy, or None with the findings that refused the policy file or the override."""

    policy: EffectivePolicy | None
    findings: tuple[Finding, ...] = ()


# STUB(bhn-p7y1): the generated policy-change request replaces the three change types.
@dataclass(frozen=True)
class GateModeChange:
    """Set `gate`'s own entry to `mode`, citing `decision`, which a mode other than `ask` needs. It swaps to the
    generated model when bead `bhn-p7y1` lands."""

    gate: str
    mode: Mode
    quote: str
    decision: str | None = None


# STUB(bhn-p7y1): the generated policy-change request replaces the three change types.
@dataclass(frozen=True)
class DefaultChange:
    """Set the default to `mode`, citing `decision`, which a mode other than `ask` needs. It swaps to the
    generated model when bead `bhn-p7y1` lands."""

    mode: Mode
    quote: str
    decision: str | None = None


# STUB(bhn-p7y1): the generated policy-change request replaces the three change types.
@dataclass(frozen=True)
class RigorChange:
    """Set the rigor. It swaps to the generated model when bead `bhn-p7y1` lands."""

    rigor: Rigor
    quote: str


PolicyChange = GateModeChange | DefaultChange | RigorChange
"""Exactly one change: one gate's mode, the default or the rigor. `quote` holds the user's words, which the
decision record quotes."""


@dataclass(frozen=True)
class PolicyChangeOutcome:
    """The effective policy after the change and the decision id written; None for both, with the findings, when
    the change was refused. `write` is the boundary's outcome, with the recovery it did first (FR-061)."""

    policy: EffectivePolicy | None
    decision_id: str | None
    findings: tuple[Finding, ...] = ()
    write: WriteOutcome | None = None


@dataclass(frozen=True)
class RigorResult:
    """The rigor check: whether it applies (`regulated`), the union of the rigor lists' messages, and the finding
    of a list whose evaluation failed. It holds only when it doesn't apply, or no message and no failure is left."""

    applies: bool
    messages: tuple[str, ...] = ()
    unknown: Finding | None = None

    @property
    def held(self) -> bool:
        return not self.applies or (not self.messages and self.unknown is None)


def check_rigor(
    policy: EffectivePolicy,
    flow_list: Evaluate,
    contributed: Mapping[str, Evaluate] | None = None,
    *,
    files: Mapping[str, str] | None = None,
) -> RigorResult:
    """The rigor check under `policy` (FR-031). Under `standard` no list runs and it holds. Under `regulated` every
    list runs, each provider's in ascending name and then the flow's own, and the result is the union of their
    messages, each once, in the order first given. No list waives a message. It applies as well as each gate's own
    requirements."""
    if policy.rigor is not Rigor.regulated:
        return RigorResult(applies=False)
    merged = merge_rule_lists(RuleListKind.rigor, dict(contributed or {}), flow_list, files=files)
    messages = merged.value if isinstance(merged.value, tuple) else ()
    return RigorResult(applies=True, messages=messages, unknown=merged.unknown)


def _declared(flow: Flow) -> dict[str, bool]:
    """Each gate id the flow declares, in order, with whether its human step asks the user (absent is true)."""
    return {gate.id: gate.asks_user is not False for gate in flow.gates}


def _undeclared(policy: Policy, declared: Mapping[str, bool]) -> tuple[Finding, ...]:
    return tuple(
        error(POLICY_UNDECLARED_GATE, POLICY, _UNDECLARED, pointer="/gates", subject=gate)
        for gate in (policy.gates or {})
        if gate not in declared
    )


def _override_refusals(override: Mapping[str, Mode], declared: Mapping[str, bool]) -> tuple[Finding, ...]:
    findings: list[Finding] = []
    for gate, mode in override.items():
        if gate not in declared:
            findings.append(error(OVERRIDE_UNDECLARED_GATE, documents.HW, _OVERRIDE_UNDECLARED, subject=gate))
        elif mode is Mode.auto and gate in KEY_GATES:
            findings.append(error(KEY_GATE_AUTO, documents.HW, _KEY_GATE_AUTO, subject=gate))
    return tuple(findings)


def _gate_mode(gate: str, asks_user: bool, policy: Policy | None, override: Mapping[str, Mode]) -> GateMode:
    if gate in override:
        return GateMode(override[gate], Source.override, None, asks_user=True)
    if policy is None:
        return GateMode(Mode.ask, Source.no_policy, None, asks_user)
    entry = (policy.gates or {}).get(gate)
    if entry is not None:
        return GateMode(entry.mode, Source.gate, entry.decision, asks_user=True)
    if policy.default is Mode.auto and gate in KEY_GATES:
        return GateMode(Mode.ask, Source.key_gate, None, asks_user)
    decision = None if policy.default is Mode.ask else policy.decision
    return GateMode(policy.default, Source.default, decision, asks_user)


def _effective(
    declared: Mapping[str, bool], policy: Policy | None, override: Mapping[str, Mode]
) -> EffectivePolicy:
    gates = {gate: _gate_mode(gate, asks, policy, override) for gate, asks in declared.items()}
    if policy is None:
        return EffectivePolicy(gates, Mode.ask, None, Rigor.standard)
    return EffectivePolicy(gates, policy.default, policy.decision, policy.rigor)


def _parsed(raw: bytes, limits: FlowLimits) -> tuple[Policy | None, tuple[Finding, ...]]:
    """The policy in `raw`, the bytes of hw/policy.yaml, once they are inside the file bounds and meet the
    contract; else None with the findings."""
    issue = file_bound(POLICY, raw, limits)
    if issue is not None:
        return None, (issue.finding(),)
    try:
        policy: Policy = document_from_text(documents.POLICY, decoded_text(POLICY, raw))
    except RecordError as refusal:
        return None, tuple(error_findings(refusal))
    return policy, ()


def _change_refusals(change: PolicyChange, declared: Mapping[str, bool]) -> tuple[Finding, ...]:
    if isinstance(change, RigorChange):
        return ()
    subject = change.gate if isinstance(change, GateModeChange) else None
    if subject is not None and subject not in declared:
        return (error(POLICY_UNDECLARED_GATE, POLICY, _UNDECLARED, pointer="/gates", subject=subject),)
    if subject in KEY_GATES and change.mode is Mode.auto:
        return (error(KEY_GATE_AUTO, POLICY, _KEY_GATE_AUTO, subject=subject),)
    if change.mode is not Mode.ask and change.decision is None:
        return (error(RELAXATION_UNCITED, POLICY, _UNCITED, subject=subject),)
    return ()


def _changed(policy: Policy | None, change: PolicyChange) -> dict[str, Any]:
    """The data of the policy after `change`, keeping every other field as it was."""
    data: dict[str, Any] = {"policy_version": 1} if policy is None else as_json(policy)
    if isinstance(change, GateModeChange):
        entry: dict[str, Any] = {"mode": change.mode.value}
        if change.decision is not None:
            entry["decision"] = change.decision
        data["gates"] = {**data.get("gates", {}), change.gate: entry}
    elif isinstance(change, DefaultChange):
        data["default"] = change.mode.value
        data.pop("decision", None)
        if change.decision is not None:
            data["decision"] = change.decision
    else:
        data["rigor"] = change.rigor.value
    return data


def _title(change: PolicyChange) -> str:
    if isinstance(change, GateModeChange):
        return f"The gate policy sets {change.gate} to {change.mode.value}"
    if isinstance(change, DefaultChange):
        return f"The gate policy sets the default mode to {change.mode.value}"
    return f"The gate policy sets the rigor to {change.rigor.value}"


def _body(change: PolicyChange) -> str:
    cited = getattr(change, "decision", None)
    lines = [f"{_title(change)} (spec 001, FR-030)."]
    if cited is not None:
        lines.append(f"The relaxation cites {cited}.")
    quoted = "\n".join(f"> {line}" if line else ">" for line in change.quote.splitlines()) or ">"
    return "\n\n".join(lines) + "\n\n" + _BODY_QUOTE + quoted + "\n"


def _decision(change: PolicyChange, today: datetime.date) -> Decision:
    """The design decision that holds `change`. The write boundary gives it its id."""
    front = DesignDecision(
        id="DR-001", kind="design", title=_title(change), date=today.isoformat(), status=Status1.accepted
    )
    return Decision(slug=_SLUG, front=front, body=_body(change))


def _read(
    raw: bytes | None, declared: Mapping[str, bool], limits: FlowLimits
) -> tuple[Policy | None, tuple[Finding, ...]]:
    """The policy in `raw`, None with no finding when there is no file, or None with the findings that refuse
    it: a bound, the contract, or a gate the flow doesn't declare."""
    if raw is None:
        return None, ()
    policy, findings = _parsed(raw, limits)
    if policy is not None:
        findings = _undeclared(policy, declared)
    return (None, findings) if findings else (policy, ())


def _read_refusal(failure: FlowFileError | RecordTooLargeError) -> tuple[Finding, ...]:
    return (failure.finding(),) if isinstance(failure, FlowFileError) else tuple(failure.findings())


@dataclass(frozen=True)
class PolicyService:
    """The one policy service of the project behind `boundary`, for `flow`. `mode_override` is the test-only
    override (FR-028, R11): the server and the CLI never pass it."""

    boundary: WriteBoundary
    flow: Flow
    limits: FlowLimits = DEFAULT_LIMITS
    mode_override: Mapping[str, Mode] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "mode_override", MappingProxyType(dict(self.mode_override)))

    def load(self) -> PolicyLoad:
        """The effective policy, from hw/policy.yaml as a reader takes it (FR-061), or the findings that refuse
        the file or the override."""
        declared = _declared(self.flow)
        refused = _override_refusals(self.mode_override, declared)
        try:
            raw = effective_text(self.boundary.root, POLICY)
        except (FlowFileError, RecordTooLargeError) as failure:
            return PolicyLoad(None, (*_read_refusal(failure), *refused))
        policy, findings = _read(raw, declared, self.limits)
        if findings or refused:
            return PolicyLoad(None, (*findings, *refused))
        return PolicyLoad(_effective(declared, policy, self.mode_override))

    def set(self, change: PolicyChange, *, today: datetime.date) -> PolicyChangeOutcome:
        """Make `change` and write one decision record that holds it, dated `today`, with hw/policy.yaml's new
        text as the commit's effect, through the write boundary (FR-030, FR-061). It refuses, writing nothing, a
        change the load would refuse, and any change while the policy file itself is refused."""
        declared = _declared(self.flow)
        refused = (*_override_refusals(self.mode_override, declared), *_change_refusals(change, declared))
        if refused:
            return PolicyChangeOutcome(None, None, refused)
        try:
            with project_anchor(self.boundary.root) as at:
                with dataclasses.replace(self.boundary, root=at).write([POLICY]) as session:
                    return self._commit(effective_text(at, POLICY), session, change, today)
        except (FlowFileError, RecordTooLargeError) as failure:
            return PolicyChangeOutcome(None, None, _read_refusal(failure))

    def _commit(
        self, current: bytes | None, session: WriteSession, change: PolicyChange, today: datetime.date
    ) -> PolicyChangeOutcome:
        """The change's one commit in `session`, made on `current`, the bytes a reader takes for the policy once
        the session's recovery is done."""
        declared = _declared(self.flow)
        policy, findings = _read(current, declared, self.limits)
        if findings:
            return PolicyChangeOutcome(None, None, findings)
        text = render_yaml(_changed(policy, change))
        changed, findings = _read(text.encode("utf-8"), declared, self.limits)
        if findings:  # the contract's own check of the new text, after the change's checks passed
            return PolicyChangeOutcome(None, None, findings)
        written = session.commit(_decision(change, today), {POLICY: text})
        if not written.written:
            return PolicyChangeOutcome(None, None, written.findings, written)
        effective = _effective(declared, changed, self.mode_override)
        return PolicyChangeOutcome(effective, written.decision_id, (), written)
