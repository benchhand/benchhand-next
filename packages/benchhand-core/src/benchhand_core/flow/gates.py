# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Gate state, derived on every call and never stored (spec 001, research R10; data-model.md, "State
transitions"; SC-009).

The record's gate decisions are replayed in id order. An effective decision (FR-061) sets its gate to `approved`,
`provisional` or `void`, and a VOID on gate G then reopens, as the gates stand at that moment, every other gate in
G's stage and in each later stage for which the flow's `void_scope` holds. A superseded VOID still reopens at its
place in the replay: superseding it replaces only G's own state. A reopened gate reads `open` until a later
decision of its own: re-approving G restores no other gate. A provisional decision on a single-human gate, which has
no full step, is ignored: the gate reads what its other decisions give. A failing full check or a MAJOR light-review
finding on the version of a provisional or approved staged gate is a pending VOID, which readers see as `void` from
the moment the result exists (FR-017), and which reopens the same way. `decided_gates` stops there: a provisional
gate reads `provisional` until `activation.gate_context` finds a passing full check on the same version and its full
step holding there, and raises it to `full_passed` (FR-015). Nothing is cached: each call reads the decision
records and the results again.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Literal

from benchhand_contracts.models.flow.activation_schema import (
    FullCheckFacts,
    GateStateFacts,
    GateStates,
    Kind,
    StagePosition,
    VoidedFacts,
    VoidScopeActivation,
    VoidScopeStage,
)
from benchhand_contracts.models.flow.gate_state_schema import BenchhandGateStateProvisional as GateState
from benchhand_contracts.models.flow.gate_state_schema import State
from benchhand_contracts.models.record.common_schema import Outcome, Stage
from benchhand_contracts.models.record.decision_schema import GateDecision, Status

from benchhand_core.flow.cel import FlowCel
from benchhand_core.flow.definition import LoadedFlow
from benchhand_core.flow.facts import FactReader
from benchhand_core.record.model import Record

__all__ = ["STAGES", "DerivedGate", "decided_gates", "gate_states", "previous_human_gate", "reopened_stages"]

# The record's stage enum, in order: a stage's index is its position here (data-model.md, VoidScopeActivation).
STAGES: tuple[Stage, ...] = tuple(Stage)
VOID_SCOPE = "/void_scope"
_MAJOR = "major"

GateStateName = Literal["open", "provisional", "full_passed", "approved", "void"]


@dataclass(frozen=True)
class DerivedGate:
    """One gate's derived state, and the decision it rests on: None for an open gate and for a pending VOID."""

    id: str
    kind: Kind
    stage: Stage
    state: GateStateName
    version: str | None = None
    decision: str | None = None

    @property
    def approved(self) -> bool:
        return self.state == "approved"

    def contract(self) -> GateState:
        """The flow/gate-state record of this gate."""
        return GateState(gate=self.id, state=State(self.state), version=self.version)

    def facts(self) -> GateStateFacts:
        return GateStateFacts(id=self.id, kind=self.kind, approved=self.approved)


def _number(decision_id: str) -> int:
    return int(decision_id.removeprefix("DR-"))


def counted_gate_decisions(flow: LoadedFlow, record: Record) -> list[tuple[GateDecision, bool]]:
    """The record's gate decisions on a gate of `flow` that count, in id order, each with whether a counted decision
    supersedes it. A provisional decision on a single-human gate, which has no full step to promote it, doesn't
    count, so it supersedes nothing."""
    kinds = {gate.id: Kind(gate.kind) for gate in flow.flow.gates}
    counted = sorted(
        (
            decision.front
            for decision in record.decisions.values()
            if isinstance(decision.front, GateDecision)
            and decision.front.gate in kinds
            and not _no_full_step(kinds[decision.front.gate], decision.front)
        ),
        key=lambda front: _number(front.id),
    )
    superseded = {old for front in counted for old in front.supersedes or ()}
    return [(front, front.id in superseded) for front in counted]


def effective_gate_decisions(flow: LoadedFlow, record: Record) -> list[GateDecision]:
    """The counted gate decisions in id order, without those a counted decision supersedes: what the replay and
    the activations read alike."""
    return [front for front, superseded in counted_gate_decisions(flow, record) if not superseded]


def _pending_void(version: str, full_checks: Mapping[str, FullCheckFacts], facts: FactReader) -> bool:
    full = full_checks.get(version)
    if full is not None and full.version == version and full.status is Outcome.fail:
        return True
    review = facts.light_reviews(version)
    findings = review.findings.items if review is not None and review.findings is not None else []
    return any((finding.severity or "").lower() == _MAJOR for finding in findings)


def _from_decision(gate: DerivedGate, decision: GateDecision) -> DerivedGate:
    state: GateStateName = (
        "approved"
        if decision.status is Status.approved
        else "void"
        if decision.status is Status.void
        else "provisional"
    )
    return replace(gate, state=state, version=decision.version, decision=decision.id)


def _built_on(gates: Iterable[DerivedGate]) -> dict[Stage, str]:
    """The version each stage's approval is on: the latest approved gate decision of the stage with a version."""
    approved = sorted(
        (g for g in gates if g.approved and g.version and g.decision), key=lambda g: _number(g.decision or "")
    )
    return {gate.stage: gate.version for gate in approved if gate.version is not None}


def reopened_stages(
    flow: LoadedFlow, cel: FlowCel, voided: Stage, version: str, built_on: Mapping[Stage, str]
) -> frozenset[Stage]:
    """The stages a VOID on `voided` at `version` reopens: `voided`, and each later stage for which the flow's
    `void_scope` holds."""
    program = flow.program(VOID_SCOPE)
    index = STAGES.index(voided)
    voided_facts = VoidedFacts(stage=StagePosition(id=voided, index=index), version=version)
    reopened = {voided}
    for later, stage in enumerate(STAGES[index + 1 :], start=index + 1):
        activation = VoidScopeActivation(
            stage=VoidScopeStage(id=stage, index=later, built_on=built_on.get(stage)), voided=voided_facts
        )
        if cel.eval(program, activation.model_dump(mode="json", by_alias=True, exclude_none=True)) is True:
            reopened.add(stage)
    return frozenset(reopened)


def _reopen(
    flow: LoadedFlow, cel: FlowCel, gates: dict[str, DerivedGate], void: DerivedGate
) -> dict[str, DerivedGate]:
    """`gates` after the VOID `void`: every other gate of a stage it reopens, as `gates` stand now, reads `open`."""
    stages = reopened_stages(flow, cel, void.stage, void.version or "", _built_on(gates.values()))
    return {
        gate_id: replace(gate, state="open", version=None, decision=None)
        if gate_id != void.id and gate.stage in stages and gate.state != "open"
        else gate
        for gate_id, gate in gates.items()
    }


def _no_full_step(kind: Kind, decision: GateDecision) -> bool:
    """Whether `decision` is a provisional decision on a single-human gate, which has no full step to promote it."""
    return decision.status is Status.provisional and kind is not Kind.provisional_full_human


def _replay(flow: LoadedFlow, record: Record, cel: FlowCel) -> dict[str, DerivedGate]:
    """Every gate of `flow`, by id in flow order, after replaying `record`'s gate decisions in id order. A decision
    the replay ignores (a provisional one on a single-human gate) supersedes nothing. Each other decision sets its
    gate's state unless a counted decision supersedes it; a VOID always does, and reopens at its place, so only a
    later decision on its own gate, or on a gate it reopened, replaces what it did."""
    gates = {
        gate.id: DerivedGate(id=gate.id, kind=Kind(gate.kind), stage=gate.stage, state="open")
        for gate in flow.flow.gates
    }
    for decision, superseded in counted_gate_decisions(flow, record):
        decided = _from_decision(gates[decision.gate], decision)
        void = decided.state == "void" and decided.version is not None
        if void or not superseded:
            gates[decision.gate] = decided
        if void:
            gates = _reopen(flow, cel, gates, decided)
    return gates


def _on_staged_version(gate: DerivedGate) -> bool:
    """Whether `gate` is a provisional or approved staged gate on a version, which a result can void."""
    return (
        gate.kind is Kind.provisional_full_human
        and gate.state in ("provisional", "approved")
        and gate.version is not None
    )


def decided_gates(
    flow: LoadedFlow,
    record: Record,
    cel: FlowCel,
    full_checks: Mapping[str, FullCheckFacts],
    facts: FactReader,
) -> tuple[DerivedGate, ...]:
    """Every gate of `flow`, in flow order, with the state `record`'s gate decisions and the pending VOIDs give: a
    failing full check of a version (`full_checks`, by version) or a MAJOR finding of its light reviews (`facts`).
    A provisional gate reads `provisional` here; `activation.gate_context` gives `full_passed`."""
    gates = _replay(flow, record, cel)
    for gate_id in list(gates):
        gate = gates[gate_id]
        if _on_staged_version(gate) and _pending_void(gate.version or "", full_checks, facts):
            gates[gate_id] = pending = replace(gate, state="void", decision=None)
            gates = _reopen(flow, cel, gates, pending)
    return tuple(gates.values())


def gate_states(gates: Sequence[DerivedGate]) -> GateStates:
    return GateStates(items=[gate.facts() for gate in gates])


def previous_human_gate(gates: Sequence[DerivedGate], gate_id: str) -> GateStateFacts | None:
    """The gate state of the human gate before `gate_id`, by stage and then flow order; None for the first.
    Every gate kind ends in a human step."""
    ordered = sorted(enumerate(gates), key=lambda item: (STAGES.index(item[1].stage), item[0]))
    ids = [gate.id for _, gate in ordered]
    position = ids.index(gate_id)
    return ordered[position - 1][1].facts() if position > 0 else None
