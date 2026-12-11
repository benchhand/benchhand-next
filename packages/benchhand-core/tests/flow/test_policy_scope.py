# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""A policy change is a design decision with a policy scope (spec 012, B2; bead `bhn-mmr4h`): FR-052.

`PolicyService.set` writes the sha256 of design/policy.yaml before and after the change in the decision's `policy`
scope, and Validate reports a policy file or a decision pair that no decision names (`decision.policy_scope`). The
cad-flow oracle holds no such case, so each expected value is written out here."""

from __future__ import annotations

import datetime
import hashlib
from pathlib import Path
from typing import Any

import pytest
import yaml
from benchhand_contracts.models.record.decision_schema import DesignDecision
from benchhand_contracts.models.record.policy_schema import Mode, Rigor
from benchhand_core.flow.boundary import WriteBoundary
from benchhand_core.flow.decisions import RecordStoreDecisionWriter
from benchhand_core.flow.definition import Flow
from benchhand_core.flow.policy import GateModeChange, PolicyService, RigorChange
from benchhand_core.record import store
from benchhand_core.record.validate import validate

from .test_decision_request import _flow, _tree
from .test_decision_request import _write_policy as write_policy

TODAY = datetime.date(2026, 12, 11)
POLICY = "design/policy.yaml"
EMPTY = hashlib.sha256(b"").hexdigest()


@pytest.fixture
def legacy(flow_folder: Path) -> Flow:
    return _flow(flow_folder)


def _set(root: Path, flow: Flow, change: Any) -> str:
    service = PolicyService(WriteBoundary(root, RecordStoreDecisionWriter()), flow)  # type: ignore[arg-type]
    outcome = service.set(change, today=TODAY)
    assert outcome.decision_id is not None, outcome.findings
    return outcome.decision_id


def _sha(root: Path) -> str:
    return hashlib.sha256((root / POLICY).read_bytes()).hexdigest()


def _scope(root: Path, decision_id: str) -> tuple[str, str]:
    path = next((root / "design/decisions").glob(f"{decision_id}-*.md"))
    front = store.decision_from_text(path.name, path.read_text(encoding="utf-8")).front
    assert isinstance(front, DesignDecision) and front.policy is not None
    return front.policy.before, front.policy.after


def _scoped(root: Path) -> list[Any]:
    return [item for item in validate(root) if item.code == "decision.policy_scope"]


def test_a_policy_change_records_the_sha256_of_the_file_before_and_after(
    lamp_arm: Path, legacy: Flow
) -> None:
    write_policy(lamp_arm, {"policy_version": 1})
    before = _sha(lamp_arm)

    decision = _set(lamp_arm, legacy, RigorChange(Rigor.regulated, "Regulated."))

    assert before != _sha(lamp_arm)
    assert _scope(lamp_arm, decision) == (before, _sha(lamp_arm))


def test_the_first_policy_change_of_a_project_with_no_policy_file_starts_from_the_sha256_of_nothing(
    lamp_arm: Path, legacy: Flow
) -> None:
    assert not (lamp_arm / POLICY).exists()
    assert EMPTY == "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"

    decision = _set(lamp_arm, legacy, RigorChange(Rigor.regulated, "Regulated."))

    assert _scope(lamp_arm, decision) == (EMPTY, _sha(lamp_arm))


def test_a_refused_policy_change_writes_no_decision_and_leaves_the_project_as_it_was(
    lamp_arm: Path, legacy: Flow
) -> None:
    write_policy(lamp_arm, {"policy_version": 1})
    before = _tree(lamp_arm)
    service = PolicyService(WriteBoundary(lamp_arm, RecordStoreDecisionWriter()), legacy)  # type: ignore[arg-type]

    outcome = service.set(GateModeChange("design_freeze", Mode.auto, "Skip it.", "DR-010"), today=TODAY)

    assert outcome.decision_id is None and outcome.findings
    assert _tree(lamp_arm) == before


def test_policy_changes_made_through_the_service_validate_with_no_policy_scope_finding(
    lamp_arm: Path, legacy: Flow
) -> None:
    _set(lamp_arm, legacy, RigorChange(Rigor.regulated, "Regulated."))
    _set(lamp_arm, legacy, RigorChange(Rigor.standard, "Standard again."))

    assert _scoped(lamp_arm) == []


def test_a_policy_file_edited_after_the_latest_change_is_one_finding(lamp_arm: Path, legacy: Flow) -> None:
    decision = _set(lamp_arm, legacy, RigorChange(Rigor.regulated, "Regulated."))
    (lamp_arm / POLICY).write_text(
        yaml.safe_dump({"policy_version": 1, "rigor": "standard"}), encoding="utf-8"
    )

    (finding,) = _scoped(lamp_arm)

    assert (finding.path, finding.subject, finding.pointer) == (POLICY, decision, None)


def test_a_policy_decision_whose_pair_does_not_match_the_file_is_reported(
    lamp_arm: Path, legacy: Flow
) -> None:
    """The decision names a change to a state the file is not in."""
    first = _set(lamp_arm, legacy, RigorChange(Rigor.regulated, "Regulated."))
    decision_file = next((lamp_arm / "design/decisions").glob(f"{first}-*.md"))
    text = decision_file.read_text(encoding="utf-8")
    after = _scope(lamp_arm, first)[1]
    decision_file.write_text(text.replace(after, "ab" * 32), encoding="utf-8")

    (finding,) = _scoped(lamp_arm)

    assert (finding.path, finding.subject) == (POLICY, first)


def test_a_policy_change_that_starts_from_a_state_the_previous_one_did_not_leave_is_one_finding(
    lamp_arm: Path, legacy: Flow
) -> None:
    """A change made between two recorded ones: the second decision's `before` is not the first one's `after`."""
    first = _set(lamp_arm, legacy, RigorChange(Rigor.regulated, "Regulated."))
    (lamp_arm / POLICY).write_text(
        yaml.safe_dump({"policy_version": 1, "rigor": "standard"}), encoding="utf-8"
    )
    second = _set(lamp_arm, legacy, RigorChange(Rigor.regulated, "Regulated again."))
    assert _scope(lamp_arm, second)[0] != _scope(lamp_arm, first)[1]

    (finding,) = _scoped(lamp_arm)

    assert (finding.path, finding.pointer, finding.subject) == (
        f"design/decisions/{next((lamp_arm / 'design/decisions').glob(f'{second}-*.md')).name}",
        "/policy/before",
        second,
    )


def test_a_project_with_no_policy_decision_gets_no_finding_for_its_policy_file(lamp_arm: Path) -> None:
    write_policy(lamp_arm, {"policy_version": 1, "rigor": "regulated"})

    assert _scoped(lamp_arm) == []


def test_a_policy_decision_with_no_policy_file_gets_no_finding(lamp_arm: Path, legacy: Flow) -> None:
    _set(lamp_arm, legacy, RigorChange(Rigor.regulated, "Regulated."))
    (lamp_arm / POLICY).unlink()

    assert _scoped(lamp_arm) == []
