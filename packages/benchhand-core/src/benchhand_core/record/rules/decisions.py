# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Decision references: every cited DR-### has a readable record, a freeze, change or flow profile cites an
approving decision, a gate decision's `relaxation` and `accepts_intervals` cite an approving decision, the latter
on the gate decision's own version (FR-051), and an approved gate records its approval unless its resolved approval requirement says none
(an agent-owned step, or design/policy.yaml setting its gate to auto).

`unknown_decision` is the one rule for a verification.csv row's decision id, which validate and the evidence
assessment both call (FR-008)."""

from __future__ import annotations

from collections.abc import Collection, Iterator, Mapping
from typing import Any

from benchhand_contracts.models.record.common_schema import Stage
from benchhand_contracts.models.record.decision_schema import Channel, GateDecision

from benchhand_core.flow.policy import GateMode, effective_gate_mode, undeclared_gates
from benchhand_core.record import documents
from benchhand_core.record.finding import Finding, error, info, pointer
from benchhand_core.record.model import Decision, Policy, Product, as_json
from benchhand_core.record.store import RecordRead

LIST_KEYS = ("decisions", "supersedes", "superseded_by")
SINGLE_KEYS = ("decision", "relaxation", "accepts_intervals")  # the keys whose value is one decision id
APPROVALS = {
    "frozen": "only an approving decision freezes a version",
    "change": "only an approving decision opens an engineering change",
    "profile": "only an approving decision sets the flow profile",
}

# The gates whose approval is never automatic, whatever design/policy.yaml says (FR-027, FR-034). Gate names are
# the flow's stage names for these two.
KEY_GATES = frozenset({Stage.design_freeze.value, Stage.release.value})

Where = tuple[str | int, ...]


def references(node: Any, *where: str | int) -> Iterator[tuple[Where, str]]:
    """Every decision id `node` cites, with its path: a `decision`, `relaxation` or `accepts_intervals` value, or an
    item of a `decisions`, `supersedes` or `superseded_by` list."""
    if isinstance(node, list):
        for index, item in enumerate(node):
            yield from references(item, *where, index)
        return
    if not isinstance(node, dict):
        return
    for key, value in node.items():
        if key in SINGLE_KEYS and isinstance(value, str):
            yield (*where, key), value
        elif key in LIST_KEYS and isinstance(value, list):
            for index, item in enumerate(value):
                if isinstance(item, str):
                    yield (*where, key, index), item
        else:
            yield from references(value, *where, key)


def _cited(read: RecordRead) -> Iterator[tuple[str, Any]]:
    """(project-relative path, JSON of the document) of every read document that may cite a decision."""
    for spec, document in (
        (documents.PRODUCT, read.product),
        (documents.REQUIREMENTS, read.requirements),
        (documents.INTERFACES, read.interfaces),
        (documents.ASSEMBLY, read.assembly),
        (documents.POLICY, read.policy),
    ):
        if document is not None:
            yield spec.path, as_json(document)
    yield from ((documents.part(pn).path, as_json(part)) for pn, part in read.parts.items())
    for name, document in read.manufacturing.items():
        yield documents.manufacturing(name).path, as_json(document)
    yield from ((documents.guideline(stem).path, as_json(doc)) for stem, doc in read.guidelines.items())
    for decision in read.decisions.values():
        yield documents.decision_path(decision.file_name), as_json(decision.front)


def _reference(path: str, where: Where, ref: str, read: RecordRead) -> Finding | None:
    at = pointer(*where)
    if ref in read.refused_decisions:
        return None  # its record exists; its one finding is its record.too_large (FR-026)
    if ref not in read.decisions:
        message = f"{ref} has no readable record {documents.DECISIONS_DIR}/{ref}-<slug>.md"
        return error("decision.reference", path, message, pointer=at, subject=ref)
    if documents.decision_path(read.decisions[ref].file_name) == path:
        return error("decision.reference", path, f"{ref} names itself", pointer=at, subject=ref)
    return None


DECIDED_RESULTS = frozenset({"not_applicable", "waived"})  # the results whose row cites its decision (FR-008)


def unknown_decision(
    result: object, decision: object, decisions: Collection[str], row: int
) -> Finding | None:
    """The finding for the verification.csv data row `row` (from 0) when it is a not_applicable or waived row
    whose decision id names none of the record's readable `decisions`. The caller passes an id that met the row
    contract, so it is safe to name."""
    if result not in DECIDED_RESULTS or not isinstance(decision, str) or decision in decisions:
        return None
    message = f"{decision} has no readable record {documents.DECISIONS_DIR}/{decision}-<slug>.md"
    at = pointer(row, "decision")
    return error(
        "verification.unknown_decision", documents.VERIFICATION.path, message, pointer=at, subject=decision
    )


def _approvals(product: Product, decisions: dict[str, Decision]) -> Iterator[Finding]:
    flow = product.flow
    for key, rule in APPROVALS.items():
        anchor = getattr(flow, key)
        ref = anchor.decision if anchor is not None else None
        decision = decisions.get(ref) if ref is not None else None
        if decision is not None and not decision.approves:
            front = decision.front
            message = (
                f"flow/{key} cites {ref}, a {front.kind} decision with status {front.status.value}; {rule}: "
                "a gate approved or a design decision accepted"
            )
            at = pointer("flow", key, "decision")
            yield error("decision.not_approving", documents.PRODUCT.path, message, pointer=at, subject=ref)


CITATIONS = ("relaxation", "accepts_intervals")  # the decision ids a gate decision cites by field (FR-051)


def _version_of(decision: Decision) -> str | None:
    """The version a decision is on: a gate decision's `version`, a design decision's `accepts.version`."""
    front = decision.front
    if isinstance(front, GateDecision):
        return front.version
    accepts = getattr(front, "accepts", None)
    return None if accepts is None else accepts.version


def _citation_findings(
    decision: Decision, front: GateDecision, field: str, cited: Decision
) -> Iterator[Finding]:
    path = documents.decision_path(decision.file_name)
    at = pointer(field)
    if not cited.approves:
        message = (
            f"{decision.id} cites {cited.id} in {field}, a {cited.front.kind} decision with status "
            f"{cited.front.status.value}; the cited decision must approve: a gate approved or a design decision accepted"
        )
        yield error("decision.not_approving", path, message, pointer=at, subject=cited.id)
    if field == "accepts_intervals" and _version_of(cited) != front.version:
        on = _version_of(cited) or "no version"
        message = (
            f"{decision.id} on {front.version or 'no version'} cites {cited.id} in accepts_intervals, "
            f"which is on {on}; only a decision on the same version accepts its intervals"
        )
        yield error("decision.intervals_version", path, message, pointer=at, subject=cited.id)


def _citations(decisions: dict[str, Decision]) -> Iterator[Finding]:
    """The citations of a gate decision's `relaxation` and `accepts_intervals` that name a decision that exists: it
    must approve, and an `accepts_intervals` must be on the decision's own version. A citation of no decision is
    `decision.reference`, found with every other reference."""
    for decision in decisions.values():
        front = decision.front
        if not isinstance(front, GateDecision):
            continue
        for field in CITATIONS:
            ref = getattr(front, field)
            if ref is not None and ref in decisions and ref != decision.id:
                yield from _citation_findings(decision, front, field, decisions[ref])


def _gate_approval(decision: Decision, front: GateDecision, mode: GateMode) -> Finding | None:
    """Where the gate's step needs the user's approval, an approved gate records a person's approval; channel auto
    is only for a step that needs none."""
    path = documents.decision_path(decision.file_name)
    gate = f"{decision.id} approves gate {front.gate}"
    policy = f"{documents.POLICY.path} sets the gate to {mode.mode.value}"
    if front.approval is None:
        message = (
            f"{gate} without an approval, but {policy}; record the channel, who approved and what they said"
        )
        return error("decision.approval_missing", path, message, pointer="/approval", subject=decision.id)
    if front.approval.channel is Channel.auto:
        message = f"{gate} through channel auto, but {policy}; record who approved and what they said"
        return error(
            "decision.approval_channel", path, message, pointer="/approval/channel", subject=decision.id
        )
    return None


def _key_gate_auto(decision: Decision, front: GateDecision) -> Finding | None:
    """A gate decision on design freeze or release with channel auto: those gates need a person (FR-034)."""
    if front.gate not in KEY_GATES or front.approval is None or front.approval.channel is not Channel.auto:
        return None
    path = documents.decision_path(decision.file_name)
    message = f"gate {front.gate} is recorded through channel auto; this gate needs a person's approval"
    return error("decision.key_gate_auto", path, message, pointer="/approval/channel", subject=decision.id)


def _void_auto(decision: Decision, front: GateDecision) -> Finding | None:
    """A void that carries an approval through channel auto: a VOID the user names carries the user's approval, and
    the engine's own VOID carries none (FR-047)."""
    if front.status.value != "void" or front.approval is None or front.approval.channel is not Channel.auto:
        return None
    path = documents.decision_path(decision.file_name)
    message = f"{decision.id} voids gate {front.gate} through channel auto; a void carries a person's approval or none"
    return error("decision.void_auto", path, message, pointer="/approval/channel", subject=decision.id)


def _auto_gate_findings(decisions: dict[str, Decision]) -> Iterator[Finding]:
    """FR-034 and FR-047 hold whatever the policy says, or whether it could be read."""
    for decision in decisions.values():
        if isinstance(decision.front, GateDecision) and (found := _auto_findings(decision, decision.front)):
            yield found


def _auto_findings(decision: Decision, front: GateDecision) -> Finding | None:
    """The one finding for a record recorded through channel auto where none is allowed, a VOID before a key gate:
    both hold whatever the policy mode is, and a VOID is judged as a VOID."""
    return _void_auto(decision, front) or _key_gate_auto(decision, front)


def _gate_approvals(
    decisions: dict[str, Decision], policy: Policy | None, asks_user: Mapping[str, bool]
) -> Iterator[Finding]:
    """An approved gate whose resolved requirement is the user's approval records one. The requirement is the
    decision writer's own (`GateMode.needs_approval`): an agent-owned step or an auto mode needs none."""
    for decision in decisions.values():
        front = decision.front
        if not isinstance(front, GateDecision):
            continue
        if (finding := _auto_findings(decision, front)) is not None:
            yield finding
        elif front.status.value == "approved":
            mode = effective_gate_mode(front.gate, asks_user.get(front.gate, True), policy)
            if mode.needs_approval and (finding := _gate_approval(decision, front, mode)) is not None:
                yield finding


GATE_APPROVAL_CHECK = "gate-approval check"


def _eligible(policy: Policy | None, asks_user: Mapping[str, bool]) -> Policy | None:
    """`policy`, unless it holds an entry for a gate the flow doesn't declare: the decision writer refuses such a
    policy, so it takes no policy and requires the approval, and Validate grants no exemption from it either."""
    return None if policy is not None and undeclared_gates(policy, asks_user) else policy


def check(read: RecordRead, asks_user: Mapping[str, bool] | None = None) -> list[Finding]:
    """The decision references and approvals. With design/policy.yaml past a work bound no gate's mode is known, and
    no default stands in for it: the gate-approval check is named as skipped on the policy. `asks_user` is the loaded
    flow's `asks_user` per gate (`flow.policy.asks_user_by_gate`); a gate it doesn't name asks. A policy with an entry
    for a gate that map doesn't name, or any entry when no map is given, is no policy: the decision writer refuses it,
    so it exempts nothing here either."""
    findings = [
        finding
        for path, document in _cited(read)
        for where, ref in references(document)
        if (finding := _reference(path, where, ref, read)) is not None
    ]
    if read.product is not None:
        findings.extend(_approvals(read.product, read.decisions))
    findings.extend(_citations(read.decisions))
    if documents.POLICY.path in read.refused_paths:
        message = f"{GATE_APPROVAL_CHECK} skipped: {documents.POLICY.path} is past a work bound, so no gate's mode is known"
        findings.append(info("record.check_skipped", documents.POLICY.path, message))
        findings.extend(_auto_gate_findings(read.decisions))  # no mode is needed for either
    else:
        findings.extend(
            _gate_approvals(read.decisions, _eligible(read.policy, asks_user or {}), asks_user or {})
        )
    return findings
