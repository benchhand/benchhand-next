# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Gate state, derived on every call and never stored (spec 001, research R10; data-model.md, "State
transitions"; SC-009).

A gate's state rests on its latest effective gate decision (FR-061): `approved`, `provisional` or `void`. A
provisional gate whose full check on the same version passed is `full_passed`; a full check on another version
doesn't count (FR-015). A failing full check or a MAJOR light-review finding on the provisional version is a
pending VOID, which readers see as `void` from the moment the result exists (FR-017). A VOID on gate G reopens G's
stage and every later stage for which the flow's `void_scope` holds: each other gate there whose decision came
before the VOID reads `open`. Nothing is cached: each call reads the decision records and the results again.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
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

__all__ = ["STAGES", "DerivedGate", "derive_gates", "gate_states", "previous_human_gate", "reopened_stages"]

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


def effective_gate_decisions(record: Record) -> list[GateDecision]:
    """The record's gate decisions in id order, without those a later decision supersedes."""
    gates = sorted(
        (
            decision.front
            for decision in record.decisions.values()
            if isinstance(decision.front, GateDecision)
        ),
        key=lambda front: _number(front.id),
    )
    superseded = {old for front in gates for old in front.supersedes or ()}
    return [front for front in gates if front.id not in superseded]


def _pending_void(version: str, full_checks: Mapping[str, FullCheckFacts], facts: FactReader) -> bool:
    full = full_checks.get(version)
    if full is not None and full.version == version and full.status is Outcome.fail:
        return True
    review = facts.light_reviews(version)
    findings = review.findings.items if review is not None and review.findings is not None else []
    return any((finding.severity or "").lower() == _MAJOR for finding in findings)


def _full_passed(version: str, full_checks: Mapping[str, FullCheckFacts]) -> bool:
    full = full_checks.get(version)
    return full is not None and full.version == version and full.status is Outcome.pass_


def _from_decision(
    gate: DerivedGate, decision: GateDecision, full_checks: Mapping[str, FullCheckFacts], facts: FactReader
) -> DerivedGate:
    version = decision.version
    if decision.status is Status.approved:
        return replace(gate, state="approved", version=version, decision=decision.id)
    if decision.status is Status.void:
        return replace(gate, state="void", version=version, decision=decision.id)
    if version is not None and _pending_void(version, full_checks, facts):
        return replace(gate, state="void", version=version, decision=None)
    state: GateStateName = (
        "full_passed" if version is not None and _full_passed(version, full_checks) else "provisional"
    )
    return replace(gate, state=state, version=version, decision=decision.id)


def _before(gate: DerivedGate, void: DerivedGate) -> bool:
    """Whether `gate`'s decision came before `void`: always, for a pending VOID."""
    return void.decision is None or gate.decision is None or _number(gate.decision) < _number(void.decision)


def _built_on(gates: Sequence[DerivedGate]) -> dict[Stage, str]:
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


def _reopen(flow: LoadedFlow, cel: FlowCel, gates: list[DerivedGate]) -> list[DerivedGate]:
    built_on = _built_on(gates)
    derived = list(gates)
    for void in (g for g in gates if g.state == "void" and g.version is not None):
        stages = reopened_stages(flow, cel, void.stage, void.version or "", built_on)
        derived = [
            replace(g, state="open", version=None, decision=None)
            if g.id != void.id and g.stage in stages and g.state != "open" and _before(g, void)
            else g
            for g in derived
        ]
    return derived


def derive_gates(
    flow: LoadedFlow,
    record: Record,
    cel: FlowCel,
    full_checks: Mapping[str, FullCheckFacts],
    facts: FactReader,
) -> tuple[DerivedGate, ...]:
    """Every gate of `flow`, in flow order, with its state derived from `record`'s gate decisions, the full
    check of each version (`full_checks`, by version) and the light reviews `facts` gives."""
    latest = {decision.gate: decision for decision in effective_gate_decisions(record)}
    gates = []
    for gate in flow.flow.gates:
        derived = DerivedGate(id=gate.id, kind=Kind(gate.kind), stage=gate.stage, state="open")
        decision = latest.get(gate.id)
        gates.append(derived if decision is None else _from_decision(derived, decision, full_checks, facts))
    return tuple(_reopen(flow, cel, gates))


def gate_states(gates: Sequence[DerivedGate]) -> GateStates:
    return GateStates(items=[gate.facts() for gate in gates])


def previous_human_gate(gates: Sequence[DerivedGate], gate_id: str) -> GateStateFacts | None:
    """The gate state of the human gate before `gate_id`, by stage and then flow order; None for the first.
    Every gate kind ends in a human step."""
    ordered = sorted(enumerate(gates), key=lambda item: (STAGES.index(item[1].stage), item[0]))
    ids = [gate.id for _, gate in ordered]
    position = ids.index(gate_id)
    return ordered[position - 1][1].facts() if position > 0 else None
