# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The opt-in migration to the hybrid profile, with its read-only preview (spec 001, FR-075).

The legacy profile stays pinned for every existing project: a record whose `product.yaml` names no
`flow.definition` runs under it. A project moves to the hybrid profile only through `migrate`, and only after
`preview` has shown the phase, the commitments the migration would add with each one's state, the failed
versions and the newly expected checks. `migrate` takes the preview its caller showed and refuses when the
record no longer gives the same preview, or when any section of it is not available.

The migration backfills no consent:

- Only an approved gate decision on a commitment gate migrates, and the target profile's `commitments` name
  those gates. Under the shipped hybrid profile, `layout_freeze` gives the approach, `design_freeze` the
  freeze and `release` the issue. The brief's gate is new in the hybrid profile, so no legacy decision gives
  a brief, and the INTENT route never becomes one. Every other gate decision stays as it is, and the preview
  lists it. STUB(bhn-snsr): the record migration turns a prototype gate decision into a design decision
  without its gate, so a prototype-migrated record gives no migrated commitment, which fails closed: the owner
  makes each commitment again. A structured prototype-gate field on the design decision will name the gate.
- A migrated commitment names its legacy approval as its `decision` and its `migrated_from`, so it is
  unconfirmed, and it blocks freeze and issue until the owner confirms it (FR-069). The migration writes no
  decision that commits, confirms or accepts.
- A legacy acceptance keeps what it states. The migration infers no scope, so an acceptance without an
  `accepts` scope stays unscoped and counts for no result (FR-071). The preview lists every such acceptance
  straight from the decision records: each accepted design decision with no `accepts` that no decision
  confirms. No heuristic picks them out, and none grants a scope.
- A failed version stays failed: the migration writes nothing about versions or results.

The write is one commit of the write boundary (FR-061): a design decision that records the move, and the
`product.yaml` effect, which names the hybrid profile and appends the migrated commitments. A record that
already names the hybrid profile gives no write, so running the migration twice writes no second decision.

STUB(bhn-bmzl): the failed versions, the newly expected checks and the commitment states, with the record a
version was built from and the sealed files of a freeze or issue that a commitment's basis binds, come from
`MigrationFacts`, which the activation builder implements. Until it does, its caller's provider answers None,
and the preview shows that section as not available, never as empty.

STUB(bhn-mol-g7o.5): the CLI command and the tool that run `preview` and `migrate`.
"""

from __future__ import annotations

import dataclasses
import datetime
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from enum import Enum, StrEnum
from pathlib import Path
from typing import Protocol

from benchhand_contracts import Finding
from benchhand_contracts.models.flow.activation_schema import CommitmentFacts
from benchhand_contracts.models.flow.flow_schema import FlowPhase
from benchhand_contracts.models.record.decision_schema import (
    CommitmentKind,
    DesignDecision,
    GateDecision,
    Status,
    Status1,
)
from benchhand_contracts.models.record.product_schema import BasisItem, Commitment, FlowDefinition

from benchhand_core.flow.basis import approach_items, brief_items
from benchhand_core.flow.boundary import (
    CONFLICT,
    WriteBoundary,
    WriteOutcome,
    effective_text,
    ignored_decisions,
)
from benchhand_core.flow.definition import Flow
from benchhand_core.flow.files import FlowFileError, project_anchor, read_confined, root_path
from benchhand_core.flow.phase import phase_of
from benchhand_core.flow.records import read_evaluation_record
from benchhand_core.record import documents
from benchhand_core.record.errors import RecordError, RecordTooLargeError
from benchhand_core.record.finding import error
from benchhand_core.record.formats import ordered_like, render_yaml
from benchhand_core.record.model import Decision, Product, Record, as_json
from benchhand_core.record.store import check_document, document_from_text

__all__ = [
    "HYBRID",
    "NOT_AVAILABLE",
    "JudgedCommitments",
    "KeptGate",
    "MigrationFacts",
    "MigrationOutcome",
    "MigrationPreview",
    "PreviewStatus",
    "Unavailable",
    "migrate",
    "preview",
]

# The shipped hybrid profile and its revision, as data/hybrid.yaml's header names them.
HYBRID = FlowDefinition(id="hybrid", revision=1)

PRODUCT = documents.PRODUCT.path
SECTION_NOT_AVAILABLE = "flow.migration.not_available"
PREVIEW_CHANGED = "flow.migration.preview_changed"
OTHER_PROFILE = "flow.migration.other_profile"
UNSETTLED = "flow.migration.unsettled"

_SLUG = "flow-profile-hybrid"
_TITLE = "The flow profile moves to hybrid, revision 1"
_BODY = (
    "The project opted in to the hybrid flow profile after its preview (spec 001, FR-075).\n\n"
    "The migration backfills no consent. Each migrated commitment names the legacy approval it came from, "
    "and stays unconfirmed until the owner confirms it. An acceptance that names no requirement stays "
    "unscoped, and a failed version stays failed.\n"
)
_MESSAGES = {
    "phase": "the migration can't show the phase yet, so it can't run",
    "commitments": "the migration can't show the basis of each commitment it would add yet, so it can't run",
    "states": "the migration can't show the state of each commitment yet, so it can't run",
    "failed_versions": "the migration can't show the failed versions yet, so it can't run",
    "expected_checks": "the migration can't show the newly expected checks yet, so it can't run",
}
_OTHER_PROFILE = "this record runs under a flow profile this migration doesn't move from"
_UNSETTLED = "an earlier flow write to this file isn't settled, so the migration can't read it"
_CHANGED = "this record changed after the preview, so the migration shows its preview again before it runs"
_PRODUCT_CHANGED = "this file changed after the call read it"


class Unavailable(Enum):
    """A preview section the facts can't supply yet: a distinct state, never an empty list."""

    not_available = "not_available"


NOT_AVAILABLE = Unavailable.not_available


class PreviewStatus(StrEnum):
    ready = "ready"  # every section is shown, and `migrate` may run
    incomplete = "incomplete"  # a section is not available, and `migrate` refuses
    migrated = "migrated"  # the record already runs under the hybrid profile, and `migrate` writes nothing
    refused = "refused"  # the record can't be previewed; the findings say why


@dataclass(frozen=True)
class JudgedCommitments:
    """The state of every commitment the record would hold, in its order, on `version`, the version the states
    were derived on (None before any version)."""

    version: str | None
    states: tuple[CommitmentFacts, ...]


@dataclass(frozen=True)
class KeptGate:
    """A gate decision the migration leaves as it is: its id and its gate."""

    decision: str
    gate: str


class MigrationFacts(Protocol):
    """What the preview reads beyond the record. Each answer is None when it can't be supplied.

    STUB(bhn-bmzl): the activation builder and the sealed-version reader implement it."""

    def version_record(self, version: str) -> Record | None:
        """The record `version` was built from, its sealed snapshot, for a brief's or an approach's basis."""
        ...

    def sealed_basis(self, kind: CommitmentKind, version: str) -> Sequence[BasisItem] | None:
        """The sealed files of `version` and of the evidence a `kind` commitment on it judges, each with its
        sha256, for a freeze's or an issue's basis."""
        ...

    def commitment_states(self, commitments: Sequence[Commitment]) -> JudgedCommitments | None:
        """The state of each of `commitments` under the hybrid profile, in their order (FR-069)."""
        ...

    def failed_versions(self) -> Sequence[str] | None:
        """Every version with a failed applicable result of an expected check, ineligible for good (FR-072)."""
        ...

    def newly_expected_checks(self) -> Sequence[str] | None:
        """The check ids the hybrid profile's pinned check list expects that the legacy profile didn't (FR-072)."""
        ...


@dataclass(frozen=True)
class MigrationPreview:
    """What the migration would do, read-only. `commitments` are the commitments it would add, and `states` the
    state of every commitment the record would hold after it. `kept` are the gate decisions it leaves as they are.
    A section the facts can't supply is `NOT_AVAILABLE`, with a finding that names it."""

    status: PreviewStatus
    phase: FlowPhase | Unavailable
    commitments: tuple[Commitment, ...] | Unavailable
    states: JudgedCommitments | Unavailable
    kept: tuple[KeptGate, ...]
    failed_versions: tuple[str, ...] | Unavailable
    expected_checks: tuple[str, ...] | Unavailable
    unscoped_acceptances: tuple[str, ...] | Unavailable
    findings: tuple[Finding, ...] = ()


@dataclass(frozen=True)
class MigrationOutcome:
    """What `migrate` did: the preview it judged under the flock, and the write, None when it wrote nothing."""

    preview: MigrationPreview
    write: WriteOutcome | None
    findings: tuple[Finding, ...] = ()

    @property
    def written(self) -> bool:
        return self.write is not None and self.write.written


def _closed(status: PreviewStatus, findings: Iterable[Finding] = ()) -> MigrationPreview:
    """A preview with no section, for a record that is already migrated or can't be previewed."""
    return MigrationPreview(
        status, NOT_AVAILABLE, NOT_AVAILABLE, NOT_AVAILABLE, (), NOT_AVAILABLE, NOT_AVAILABLE, NOT_AVAILABLE,
        tuple(findings),
    )  # fmt: skip


def _gate_kinds(flow: Flow) -> dict[str, CommitmentKind]:
    """The commitment kind of each commitment gate of the target profile."""
    commitments = flow.commitments
    if commitments is None or not flow.phases:
        raise ValueError("the migration's target flow is the hybrid profile, with its phases and commitments")
    return {
        commitments.brief.gate: CommitmentKind.brief,
        commitments.approach.gate: CommitmentKind.approach,
        commitments.freeze.gate: CommitmentKind.freeze,
        commitments.issue.gate: CommitmentKind.issue,
    }


def _number(decision: Decision) -> int:
    return int(decision.id.removeprefix("DR-"))


def _gate_decisions(record: Record, ignored: frozenset[str]) -> list[GateDecision]:
    """The effective gate decisions of `record`, in id order (FR-061: every reader ignores the rest).

    STUB(bhn-snsr): a prototype gate decision that the record migration made a design decision isn't one."""
    return [d.front for d in _effective(record, ignored) if isinstance(d.front, GateDecision)]


def _effective(record: Record, ignored: frozenset[str]) -> list[Decision]:
    return sorted((d for d in record.decisions.values() if d.id not in ignored), key=_number)


def _unscoped_acceptances(record: Record, ignored: frozenset[str]) -> tuple[str, ...]:
    """Each effective accepted design decision with no `accepts` scope that no effective decision confirms, in id
    order: an acceptance that counts for no result until the owner confirms or scopes it (FR-071, ruling G4)."""
    decisions = _effective(record, ignored)
    designs = [d.front for d in decisions if isinstance(d.front, DesignDecision)]
    confirmed = {key for front in designs for key in front.confirms or ()}
    return tuple(
        front.id
        for front in designs
        if front.status is Status1.accepted and front.accepts is None and front.id not in confirmed
    )


def _migrates(front: GateDecision, kinds: dict[str, CommitmentKind], withdrawn: set[str]) -> bool:
    return (
        front.gate in kinds
        and front.status is Status.approved
        and front.version is not None
        and front.id not in withdrawn
    )


def _sort_gates(
    fronts: Sequence[GateDecision], kinds: dict[str, CommitmentKind], held: set[str]
) -> tuple[list[GateDecision], list[KeptGate]]:
    """The approvals that migrate, and the gate decisions kept as they are. A void withdraws what it
    supersedes, so a withdrawn approval stays as it is. An approval a commitment already names is neither."""
    withdrawn = {key for f in fronts if f.status is Status.void for key in f.supersedes or ()}
    migrating: list[GateDecision] = []
    kept: list[KeptGate] = []
    for front in fronts:
        if front.id in held:
            continue
        if _migrates(front, kinds, withdrawn):
            migrating.append(front)
        else:
            kept.append(KeptGate(front.id, front.gate))
    return migrating, kept


def _basis(kind: CommitmentKind, version: str, facts: MigrationFacts) -> tuple[BasisItem, ...] | None:
    """The basis of a `kind` commitment on `version`, each item once, or None when it can't be supplied."""
    if kind in (CommitmentKind.brief, CommitmentKind.approach):
        record = facts.version_record(version)
        if record is None:
            return None
        items = brief_items(record) if kind is CommitmentKind.brief else approach_items(record)
    else:
        sealed = facts.sealed_basis(kind, version)
        if sealed is None:
            return None
        items = tuple(item.model_copy(deep=True) for item in sealed)
    names = [item.item for item in items]
    return items if names and len(set(names)) == len(names) else None


def _migrated(
    approvals: Sequence[GateDecision], kinds: dict[str, CommitmentKind], facts: MigrationFacts
) -> tuple[Commitment, ...] | Unavailable:
    """The commitment each approval gives, naming it as its decision and its provenance (FR-069)."""
    commitments = []
    for front in approvals:
        kind, version = kinds[front.gate], str(front.version)
        basis = _basis(kind, version, facts)
        if basis is None:
            return NOT_AVAILABLE
        commitments.append(
            Commitment(
                kind=kind, version=version, decision=front.id, basis=list(basis), migrated_from=front.id
            )
        )
    return tuple(commitments)


def _state_matches(commitment: Commitment, state: CommitmentFacts) -> bool:
    same = (state.kind, state.version, state.decision) == (
        commitment.kind,
        commitment.version,
        commitment.decision,
    )
    # A migrated commitment is unconfirmed, so it is never current (FR-069): a state that says otherwise is wrong.
    migrated = commitment.migrated_from is not None
    return same and (not migrated or (state.unconfirmed and not state.current))


def _states(every: Sequence[Commitment], facts: MigrationFacts) -> JudgedCommitments | Unavailable:
    judged = facts.commitment_states(tuple(c.model_copy(deep=True) for c in every))
    if judged is None or len(judged.states) != len(every):
        return NOT_AVAILABLE
    if not all(_state_matches(c, s) for c, s in zip(every, judged.states, strict=True)):
        return NOT_AVAILABLE
    return JudgedCommitments(judged.version, tuple(s.model_copy(deep=True) for s in judged.states))


def _listed(values: Sequence[str] | None) -> tuple[str, ...] | Unavailable:
    return NOT_AVAILABLE if values is None else tuple(str(value) for value in values)


def _phase(flow: Flow, product: Product, states: JudgedCommitments | Unavailable) -> FlowPhase | Unavailable:
    if isinstance(states, Unavailable):
        return NOT_AVAILABLE
    make_and_test = bool(product.flow.make_and_test)
    shown = phase_of(flow, product.flow.stage, states.version, states.states, make_and_test=make_and_test)
    return NOT_AVAILABLE if shown is None else shown


def _plan(record: Record, ignored: frozenset[str], flow: Flow, facts: MigrationFacts) -> MigrationPreview:
    """The preview of a legacy record's migration to `flow`."""
    kinds = _gate_kinds(flow)
    existing = tuple(record.product.flow.commitments or ())
    held = {key for c in existing for key in (c.decision, c.migrated_from) if key is not None}
    approvals, kept = _sort_gates(_gate_decisions(record, ignored), kinds, held)
    commitments = _migrated(approvals, kinds, facts)
    states = (
        NOT_AVAILABLE if isinstance(commitments, Unavailable) else _states((*existing, *commitments), facts)
    )
    shown = MigrationPreview(
        PreviewStatus.ready,
        phase=_phase(flow, record.product, states),
        commitments=commitments,
        states=states,
        kept=tuple(kept),
        failed_versions=_listed(facts.failed_versions()),
        expected_checks=_listed(facts.newly_expected_checks()),
        unscoped_acceptances=_unscoped_acceptances(record, ignored),
    )
    missing = tuple(
        error(SECTION_NOT_AVAILABLE, PRODUCT, message)
        for name, message in _MESSAGES.items()
        if getattr(shown, name) is NOT_AVAILABLE
    )
    if not missing:
        return shown
    return dataclasses.replace(shown, status=PreviewStatus.incomplete, findings=missing)


def _refusal(failure: FlowFileError | RecordTooLargeError) -> tuple[Finding, ...]:
    return (failure.finding(),) if isinstance(failure, FlowFileError) else tuple(failure.findings())


def _judge(root: Path, product: bytes | None, flow: Flow, facts: MigrationFacts) -> MigrationPreview:
    """The preview of the record at `root`, whose `product.yaml` holds `product` as the call read it."""
    read = read_evaluation_record(root)
    if read.record is None:
        return _closed(PreviewStatus.refused, read.findings)
    try:
        settled = effective_text(root, PRODUCT) == product
        ignored = ignored_decisions(root)
    except (FlowFileError, RecordTooLargeError) as failure:
        return _closed(PreviewStatus.refused, _refusal(failure))
    if not settled:
        return _closed(PreviewStatus.refused, (error(UNSETTLED, PRODUCT, _UNSETTLED),))
    definition = read.record.product.flow.definition
    if definition == HYBRID:
        return _closed(PreviewStatus.migrated)
    if definition is not None:
        return _closed(PreviewStatus.refused, (error(OTHER_PROFILE, PRODUCT, _OTHER_PROFILE),))
    return _plan(read.record, ignored, flow, facts)


def preview(root: Path, flow: Flow, facts: MigrationFacts) -> MigrationPreview:
    """The read-only preview of the migration of the project at `root` to `flow`, the loaded hybrid profile. It
    writes nothing and takes no lock."""
    try:
        with project_anchor(root) as at:
            product = read_confined(at, PRODUCT)
    except (FlowFileError, RecordTooLargeError) as failure:
        return _closed(PreviewStatus.refused, _refusal(failure))
    return _judge(root, product, flow, facts)


def _new_product(product: bytes, plan: MigrationPreview, read_as: Product) -> str | None:
    """The new text of `product.yaml`: the hybrid profile and the migrated commitments appended. None when the
    bytes no longer state what the record read gave."""
    try:
        current = document_from_text(documents.PRODUCT, product.decode("utf-8"))
    except (RecordError, UnicodeDecodeError):
        return None
    before = as_json(current)
    if before != as_json(read_as) or isinstance(plan.commitments, Unavailable):
        return None
    data = as_json(current)
    added = [as_json(commitment) for commitment in plan.commitments]
    data["flow"]["definition"] = as_json(HYBRID)
    data["flow"]["commitments"] = [*data["flow"].get("commitments", []), *added]
    check_document(documents.PRODUCT, data)
    return render_yaml(ordered_like(data, before))


def _decision(today: datetime.date) -> Decision:
    """The design decision that records the move. It commits, confirms and accepts nothing. The write boundary
    gives it its id."""
    front = DesignDecision(
        id="DR-001", kind="design", title=_TITLE, date=today.isoformat(), status=Status1.accepted
    )
    return Decision(slug=_SLUG, front=front, body=_BODY)


def migrate(
    boundary: WriteBoundary,
    flow: Flow,
    facts: MigrationFacts,
    previewed: MigrationPreview,
    *,
    today: datetime.date,
) -> MigrationOutcome:
    """Move the project to `flow`, the loaded hybrid profile, through `boundary` in one commit, dated `today`.

    Under the flock, it judges the preview again. It refuses, writing nothing, unless that preview is `previewed`,
    the one its caller showed, and every section is available. A record that already runs under the hybrid
    profile gives no write and no finding."""
    with boundary.write([PRODUCT]) as session:
        product = session.state.files[PRODUCT]
        judged = _judge(root_path(boundary.root), product, flow, facts)
        if judged.status is not PreviewStatus.ready:
            return MigrationOutcome(judged, None, judged.findings)
        if judged != previewed:
            return MigrationOutcome(judged, None, (error(PREVIEW_CHANGED, PRODUCT, _CHANGED),))
        record = read_evaluation_record(root_path(boundary.root)).record
        text = None if product is None or record is None else _new_product(product, judged, record.product)
        if text is None:
            return MigrationOutcome(judged, None, (error(CONFLICT, PRODUCT, _PRODUCT_CHANGED),))
        written = session.commit(_decision(today), {PRODUCT: text})
        return MigrationOutcome(judged, written, written.findings)
