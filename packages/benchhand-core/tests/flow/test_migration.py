# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The opt-in migration to the hybrid profile and its preview (spec 001, FR-075; US14), and the basis items it
binds (FR-068, FR-069), on a copy of the lamp-arm record with legacy gate decisions added."""

from __future__ import annotations

import dataclasses
import datetime
from collections.abc import Sequence
from importlib.resources import files
from pathlib import Path
from typing import Any

import pytest
import yaml
from benchhand_contracts.models.flow.activation_schema import CommitmentFacts
from benchhand_contracts.models.record.common_schema import Stage
from benchhand_contracts.models.record.decision_schema import (
    AcceptanceScope,
    Approval,
    Channel,
    CommitmentKind,
    DesignDecision,
    GateDecision,
    Status,
    Status1,
)
from benchhand_contracts.models.record.product_schema import BasisItem, Commitment
from benchhand_core.flow import migration as migration_module
from benchhand_core.flow.basis import approach_items, brief_items
from benchhand_core.flow.boundary import WriteBoundary, ignored_decisions
from benchhand_core.flow.commits import CommitState, commit_states
from benchhand_core.flow.decisions import RecordStoreDecisionWriter
from benchhand_core.flow.definition import Flow
from benchhand_core.flow.loader import load_flow
from benchhand_core.flow.migration import (
    HYBRID,
    NOT_AVAILABLE,
    OTHER_PROFILE,
    PREVIEW_CHANGED,
    SECTION_NOT_AVAILABLE,
    JudgedCommitments,
    KeptGate,
    MigrationPreview,
    PreviewStatus,
    migrate,
    preview,
)
from benchhand_core.flow.records import read_evaluation_record
from benchhand_core.record import documents
from benchhand_core.record.model import Decision, Record
from benchhand_core.record.store import read_decision, save_decision

from .conftest import PROTOTYPE_FLOW, SyntaxOnlyCel, verified_bundles

PRODUCT = documents.PRODUCT.path
TODAY = datetime.date(2026, 12, 2)
SEALED = (BasisItem(item=".benchhand/sealed/v1/manifest.json", sha256="a" * 64),)
OWNER = Approval(channel=Channel.chat, by="A. Owner", quote="Yes, go on.")


@pytest.fixture(scope="module")
def hybrid() -> Flow:
    """The shipped hybrid profile, the migration's target."""
    source = (files("benchhand_core.flow") / "data" / "hybrid.yaml").read_bytes()
    load = load_flow(source, cel=SyntaxOnlyCel(), rule_lists=verified_bundles(PROTOTYPE_FLOW))
    assert load.flow is not None, load.issues
    return load.flow.flow


def _gate(key: str, gate: str, stage: Stage, status: Status, version: str = "v1", **fields: Any) -> Decision:
    if status is Status.approved:
        fields["approval"] = OWNER
    front = GateDecision(
        id=key, kind="gate", title=f"The {gate} gate", date="2026-11-20", status=status, gate=gate,
        stage=stage, version=version, **fields,
    )  # fmt: skip
    return Decision(slug=f"{gate.replace('_', '-')}-gate", front=front, body="A legacy gate decision.\n")


# The legacy gate decisions the record gets, after lamp-arm's own DR-001 to DR-005 and DR-010 (all design).
LEGACY_GATES = (
    _gate("DR-011", "intent", Stage.intent, Status.approved),  # the INTENT route: never the brief
    _gate("DR-012", "layout_freeze", Stage.layout, Status.provisional),
    _gate("DR-013", "layout_freeze", Stage.layout, Status.approved, supersedes=["DR-012"]),  # the approach
    _gate("DR-014", "parts", Stage.parts, Status.approved),  # no commitment
    _gate("DR-015", "design_freeze", Stage.design_freeze, Status.approved),  # the freeze
    _gate("DR-016", "release", Stage.release, Status.approved),  # the issue, withdrawn by DR-017
    _gate("DR-017", "release", Stage.release, Status.void, supersedes=["DR-016"]),
)


@pytest.fixture
def legacy(lamp_arm: Path) -> Path:
    """The lamp-arm record under the legacy profile, with the legacy gate decisions."""
    for decision in LEGACY_GATES:
        save_decision(lamp_arm, decision)
    return lamp_arm


@dataclasses.dataclass
class Facts:
    """A `MigrationFacts` over synthetic facts: the record as every version's snapshot, and each commitment's
    state as FR-069 derives it for a commitment that no owner decision scopes. A field set to None is a fact the
    provider can't supply."""

    snapshot: Record | None
    sealed: tuple[BasisItem, ...] | None = SEALED
    failed: tuple[str, ...] | None = ("v1",)
    expected: tuple[str, ...] | None = ("sweep.full",)
    states: bool = True
    calls_migrated_current: bool = False

    def version_record(self, version: str) -> Record | None:
        return self.snapshot

    def sealed_basis(self, kind: CommitmentKind, version: str) -> Sequence[BasisItem] | None:
        return self.sealed

    def commitment_states(self, commitments: Sequence[Commitment]) -> JudgedCommitments | None:
        if not self.states:
            return None
        return JudgedCommitments("v1", tuple(self._state(commitment) for commitment in commitments))

    def _state(self, commitment: Commitment) -> CommitmentFacts:
        current = self.calls_migrated_current
        return CommitmentFacts(
            kind=commitment.kind, version=commitment.version, decision=commitment.decision, current=current,
            stale=False, unconfirmed=not current, changed_count=0,
        )  # fmt: skip

    def failed_versions(self) -> Sequence[str] | None:
        return self.failed

    def newly_expected_checks(self) -> Sequence[str] | None:
        return self.expected


def facts_of(root: Path, **fields: Any) -> Facts:
    fields.setdefault("snapshot", read_evaluation_record(root).record)
    return Facts(**fields)


def boundary(root: Path) -> WriteBoundary:
    return WriteBoundary(root, RecordStoreDecisionWriter())


def files_under(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def record_files(root: Path) -> dict[str, bytes]:
    return {path: data for path, data in files_under(root).items() if path.startswith("hw/")}


def product_flow(root: Path) -> dict:
    return yaml.safe_load((root / PRODUCT).read_text(encoding="utf-8"))["flow"]


def test_the_preview_writes_nothing_and_migrates_only_the_commitment_approvals(
    legacy: Path, hybrid: Flow
) -> None:
    before = files_under(legacy)
    shown = preview(legacy, hybrid, facts_of(legacy))
    assert files_under(legacy) == before
    assert shown.status is PreviewStatus.ready and shown.findings == ()
    commitments = shown.commitments
    assert isinstance(commitments, tuple)
    # The approach and the freeze, each naming its legacy approval as its decision and its provenance. No brief
    # (INTENT never becomes one), and the withdrawn release approval gives no issue.
    assert [(c.kind, c.version, c.decision, c.migrated_from) for c in commitments] == [
        (CommitmentKind.approach, "v1", "DR-013", "DR-013"),
        (CommitmentKind.freeze, "v1", "DR-015", "DR-015"),
    ]
    assert shown.kept == (
        KeptGate("DR-011", "intent"),
        KeptGate("DR-012", "layout_freeze"),
        KeptGate("DR-014", "parts"),
        KeptGate("DR-016", "release"),
        KeptGate("DR-017", "release"),
    )
    assert commitments[1].basis == list(SEALED)
    states = shown.states
    assert isinstance(states, JudgedCommitments)
    assert all(state.unconfirmed and not state.current for state in states.states)
    assert shown.phase != NOT_AVAILABLE and shown.phase.id == "choose"  # type: ignore[union-attr]
    assert (shown.failed_versions, shown.expected_checks) == (("v1",), ("sweep.full",))
    # Every accepted lamp-arm design decision names no acceptance scope; DR-003 is superseded, so it accepts nothing.
    assert shown.unscoped_acceptances == ("DR-001", "DR-002", "DR-004", "DR-005", "DR-010")


def test_the_approach_and_brief_bind_each_named_item_on_its_own(lamp_arm: Path) -> None:
    record = read_evaluation_record(lamp_arm).record
    assert record is not None
    approach = {item.item: item.sha256 for item in approach_items(record)}
    interfaces = [i.id for i in record.interfaces.interfaces]
    assert list(approach)[0] == "variant:chosen"
    assert {f"interface:{i}" for i in interfaces} <= set(approach)
    brief = {item.item: item.sha256 for item in brief_items(record)}

    # A change to one interface changes that item only; a verification plan changes its item, not the requirement.
    changed = dataclasses.replace(record, interfaces=record.interfaces.model_copy(deep=True))
    changed.interfaces.interfaces[0].description = "a changed interface"  # type: ignore[attr-defined]
    moved = {item.item: item.sha256 for item in approach_items(changed)}
    assert {name for name in approach if approach[name] != moved[name]} == {f"interface:{interfaces[0]}"}
    first = record.requirements.requirements[0]
    replanned = dataclasses.replace(record, requirements=record.requirements.model_copy(deep=True))
    replanned.requirements.requirements[0].verification.criteria = "a changed plan"  # type: ignore[attr-defined]
    after = {item.item: item.sha256 for item in brief_items(replanned)}
    assert {name for name in brief if brief[name] != after[name]} == {f"verification:{first.id}"}


# Each fact the provider can't supply, by the preview section it leaves not available. A sealed basis that names
# one file twice isn't a basis (each item once), so it is not available either.
UNAVAILABLE = {
    "no snapshot": ("commitments", {"snapshot": None}),
    "no sealed files": ("commitments", {"sealed": None}),
    "a sealed file twice": ("commitments", {"sealed": (*SEALED, *SEALED)}),
    "no states": ("states", {"states": False}),
    "no failed versions": ("failed_versions", {"failed": None}),
    "no expected checks": ("expected_checks", {"expected": None}),
}


@pytest.mark.parametrize("case", sorted(UNAVAILABLE))
def test_a_section_the_facts_cant_supply_is_not_available_and_migrate_refuses(
    legacy: Path, hybrid: Flow, case: str
) -> None:
    section, fields = UNAVAILABLE[case]
    facts = facts_of(legacy, **fields)
    shown = preview(legacy, hybrid, facts)
    assert getattr(shown, section) is NOT_AVAILABLE  # never an empty list
    assert shown.status is PreviewStatus.incomplete
    assert SECTION_NOT_AVAILABLE in {finding.code for finding in shown.findings}
    before = files_under(legacy)
    outcome = migrate(boundary(legacy), hybrid, facts, shown, today=TODAY)
    assert not outcome.written and outcome.write is None
    assert SECTION_NOT_AVAILABLE in {finding.code for finding in outcome.findings}
    assert record_files(legacy) == {k: v for k, v in before.items() if k.startswith("hw/")}


def test_a_state_that_calls_a_migrated_commitment_current_is_not_available(
    legacy: Path, hybrid: Flow
) -> None:
    shown = preview(legacy, hybrid, facts_of(legacy, calls_migrated_current=True))
    assert shown.states is NOT_AVAILABLE and shown.phase is NOT_AVAILABLE
    assert shown.status is PreviewStatus.incomplete


def test_migrate_writes_one_decision_and_the_profile_and_backfills_no_consent(
    legacy: Path, hybrid: Flow
) -> None:
    facts = facts_of(legacy)
    shown = preview(legacy, hybrid, facts)
    before = record_files(legacy)
    outcome = migrate(boundary(legacy), hybrid, facts, shown, today=TODAY)
    assert outcome.written and outcome.findings == ()
    assert outcome.write is not None and outcome.write.decision_id == "DR-018"
    after = record_files(legacy)
    new = sorted(set(after) - set(before))
    assert len(new) == 1 and new[0].startswith(f"{documents.DECISIONS_DIR}/DR-018-")
    # Only product.yaml changed: every legacy decision, an acceptance with no scope included, keeps its bytes.
    assert {path for path in before if after[path] != before[path]} == {PRODUCT}
    flow = product_flow(legacy)
    assert flow["definition"] == {"id": HYBRID.id, "revision": HYBRID.revision}
    assert isinstance(shown.commitments, tuple)
    assert flow["commitments"] == [c.model_dump(mode="json", exclude_none=True) for c in shown.commitments]
    front = read_decision(legacy, new[0].rsplit("/", 1)[1]).front
    assert isinstance(front, DesignDecision) and front.status is Status1.accepted
    assert (front.accepts, front.confirms) == (None, None)  # it confirms and accepts nothing
    assert commit_states(legacy) == {"DR-018": CommitState.done}
    assert ignored_decisions(legacy) == frozenset()


def test_running_the_migration_twice_writes_nothing_the_second_time(legacy: Path, hybrid: Flow) -> None:
    facts = facts_of(legacy)
    first = migrate(boundary(legacy), hybrid, facts, preview(legacy, hybrid, facts), today=TODAY)
    assert first.written
    before = files_under(legacy)
    again = preview(legacy, hybrid, facts_of(legacy))
    assert again.status is PreviewStatus.migrated and again.findings == ()
    second = migrate(boundary(legacy), hybrid, facts_of(legacy), again, today=TODAY)
    assert second.write is None and second.findings == ()
    assert files_under(legacy) == before


def test_migrate_refuses_a_preview_the_record_no_longer_gives(legacy: Path, hybrid: Flow) -> None:
    facts = facts_of(legacy)
    shown = preview(legacy, hybrid, facts)
    save_decision(legacy, _gate("DR-018", "layout_freeze", Stage.layout, Status.approved, version="v2"))
    before = files_under(legacy)
    outcome = migrate(boundary(legacy), hybrid, facts, shown, today=TODAY)
    assert outcome.write is None and [f.code for f in outcome.findings] == [PREVIEW_CHANGED]
    assert files_under(legacy) == before
    assert isinstance(outcome.preview.commitments, tuple) and len(outcome.preview.commitments) == 3


def test_a_record_under_another_profile_is_refused(legacy: Path, hybrid: Flow) -> None:
    text = (legacy / PRODUCT).read_text(encoding="utf-8")
    (legacy / PRODUCT).write_text(
        text.replace(
            "  recheck_from: layout\n", "  recheck_from: layout\n  definition: {id: hybrid, revision: 2}\n"
        ),
        encoding="utf-8",
    )
    shown = preview(legacy, hybrid, facts_of(legacy))
    assert shown.status is PreviewStatus.refused
    assert [f.code for f in shown.findings] == [OTHER_PROFILE]
    assert all("revision" not in f.message and "hybrid" not in f.message for f in shown.findings)


def test_a_preview_judged_ready_compares_equal_to_itself(legacy: Path, hybrid: Flow) -> None:
    """migrate compares the preview it judges with the one its caller showed, so two reads of one record give
    equal previews."""
    facts = facts_of(legacy)
    first: MigrationPreview = preview(legacy, hybrid, facts)
    assert preview(legacy, hybrid, facts) == first


def test_a_decision_every_reader_ignores_doesnt_migrate(
    legacy: Path, hybrid: Flow, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A pending or superseded commit's decision isn't in force (FR-061), so its approval gives no commitment."""
    monkeypatch.setattr(migration_module, "ignored_decisions", lambda root: frozenset({"DR-013", "DR-001"}))
    shown = preview(legacy, hybrid, facts_of(legacy))
    assert isinstance(shown.commitments, tuple)
    assert [c.decision for c in shown.commitments] == ["DR-015"]
    assert "DR-013" not in {kept.decision for kept in shown.kept}
    assert shown.unscoped_acceptances == ("DR-002", "DR-004", "DR-005", "DR-010")  # DR-001 is not in force


def test_a_commitment_the_record_holds_stays_and_its_approval_migrates_once(
    legacy: Path, hybrid: Flow
) -> None:
    held = Commitment(
        kind=CommitmentKind.approach,
        version="v1",
        decision="DR-013",
        basis=list(SEALED),
        migrated_from="DR-013",
    )
    flow = product_flow(legacy)
    text = (legacy / PRODUCT).read_text(encoding="utf-8")
    entry = yaml.safe_dump(
        {"commitments": [held.model_dump(mode="json", exclude_none=True)]}, sort_keys=False
    )
    indented = "".join(f"  {line}\n" for line in entry.splitlines())
    marker = f"  recheck_from: {flow['recheck_from']}\n"
    (legacy / PRODUCT).write_text(text.replace(marker, marker + indented, 1), encoding="utf-8")
    facts = facts_of(legacy)
    shown = preview(legacy, hybrid, facts)
    assert isinstance(shown.commitments, tuple)
    assert [c.decision for c in shown.commitments] == ["DR-015"]  # DR-013 is a commitment already
    assert isinstance(shown.states, JudgedCommitments) and len(shown.states.states) == 2
    assert migrate(boundary(legacy), hybrid, facts, shown, today=TODAY).written
    assert [c["decision"] for c in product_flow(legacy)["commitments"]] == ["DR-013", "DR-015"]


def _design(key: str, status: Status1, **fields: Any) -> Decision:
    front = DesignDecision(
        id=key, kind="design", title=f"Design decision {key}", date="2026-11-21", status=status, **fields
    )
    return Decision(slug="a-design-decision", front=front, body="A legacy design decision.\n")


def test_the_unscoped_acceptances_come_from_the_decision_records(legacy: Path, hybrid: Flow) -> None:
    """No provider supplies them, no heuristic picks them, and apply doesn't wait on them (ruling G4, Q2)."""
    scope = AcceptanceScope(
        requirement="REQ-001", obligation="sweep@REQ-001", version="v1", bundle=".benchhand/sealed/v1/sweep",
        result="b" * 64,
    )  # fmt: skip
    save_decision(legacy, _design("DR-018", Status1.accepted, accepts=scope))  # scoped
    save_decision(legacy, _design("DR-019", Status1.rejected))  # accepts nothing
    save_decision(legacy, _design("DR-020", Status1.accepted, confirms=["DR-002"]))  # confirms DR-002
    facts = facts_of(legacy)
    shown = preview(legacy, hybrid, facts)
    assert shown.unscoped_acceptances == ("DR-001", "DR-004", "DR-005", "DR-010", "DR-020")
    assert shown.status is PreviewStatus.ready
    assert migrate(boundary(legacy), hybrid, facts, shown, today=TODAY).written
