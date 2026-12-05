# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The surface of the opt-in migration (spec 001, FR-075): the preview in the shape of the contract flow/migration,
the digest that binds it, and an apply that runs only on the preview the digest names, on a copy of the lamp-arm
record with legacy gate decisions added."""

from __future__ import annotations

import dataclasses
import errno
import fcntl
import os
import shutil
from importlib.resources import files
from pathlib import Path

import pytest
import yaml
from benchhand_contracts import violations
from benchhand_contracts.models.flow.migration_schema import PreviewStatus as ContractPreviewStatus
from benchhand_core.flow.definition import Flow
from benchhand_core.flow.loader import load_flow
from benchhand_core.flow.migration import HYBRID, PREVIEW_CHANGED, SECTION_NOT_AVAILABLE, PreviewStatus
from benchhand_core.flow.migration_surface import (
    NO_FACTS,
    RESULT_SCHEMA_ID,
    MigrationArguments,
    MigrationTarget,
    run_migration,
)
from benchhand_core.record import documents
from benchhand_core.record.store import flow_lock, save_decision
from benchhand_core.storage import fences as fences_module
from benchhand_core.storage.fences import FENCE_BUSY, FENCE_UNSUPPORTED

from .conftest import PROTOTYPE_FLOW, SyntaxOnlyCel, verified_bundles
from .test_migration import LEGACY_GATES, TODAY, facts_of, files_under

PREVIEW = MigrationArguments()


def _apply(digest: str) -> MigrationArguments:
    return MigrationArguments.model_validate({"apply": True, "preview_sha256": digest})


@pytest.fixture(scope="module")
def hybrid() -> Flow:
    source = (files("benchhand_core.flow") / "data" / "hybrid.yaml").read_bytes()
    load = load_flow(source, cel=SyntaxOnlyCel(), rule_lists=verified_bundles(PROTOTYPE_FLOW))
    assert load.flow is not None, load.issues
    return load.flow.flow


@pytest.fixture
def legacy(lamp_arm: Path) -> Path:
    for decision in LEGACY_GATES:
        save_decision(lamp_arm, decision)
    return lamp_arm


def _target(root: Path, flow: Flow) -> MigrationTarget:
    return MigrationTarget(flow, facts_of(root))


def _profile(root: Path) -> dict:
    return yaml.safe_load((root / documents.PRODUCT.path).read_text(encoding="utf-8"))["flow"]["definition"]


def test_the_engines_statuses_are_the_contracts() -> None:
    assert {status.value for status in PreviewStatus} == {status.value for status in ContractPreviewStatus}


def test_a_preview_is_the_contracts_result_and_writes_nothing(legacy: Path, hybrid: Flow) -> None:
    before = files_under(legacy)
    call = run_migration(legacy, PREVIEW, _target(legacy, hybrid), today=TODAY)
    assert files_under(legacy) == before
    wire = call.result.to_wire()
    assert violations(RESULT_SCHEMA_ID, wire) == []
    shown = wire["preview"]
    assert wire["applied"] is False and not call.refused
    assert shown["status"] == "ready" and shown["phase"]["value"]["id"] == "choose"
    commitments = shown["commitments"]["value"]
    assert [(c["kind"], c["decision"], c["migrated_from"]) for c in commitments] == [
        ("approach", "DR-013", "DR-013"),
        ("freeze", "DR-015", "DR-015"),
    ]
    assert [state["unconfirmed"] for state in shown["states"]["value"]["states"]] == [True, True]
    assert shown["failed_versions"] == {"available": True, "value": ["v1"]}
    assert shown["expected_checks"] == {"available": True, "value": ["sweep.full"]}
    assert shown["kept"][0] == {"decision": "DR-011", "gate": "intent"}


def test_a_section_the_facts_cant_supply_has_no_value_and_the_apply_refuses(
    legacy: Path, hybrid: Flow
) -> None:
    target = MigrationTarget(hybrid, NO_FACTS)
    shown = run_migration(legacy, PREVIEW, target, today=TODAY).result.preview
    wire = shown.model_dump(mode="json", exclude_none=True)
    assert shown.status.value == "incomplete"
    for section in ("phase", "states", "failed_versions", "expected_checks"):
        assert wire[section] == {"available": False}, section  # never an empty list
    before = files_under(legacy)
    applied = run_migration(legacy, _apply(shown.preview_sha256), target, today=TODAY)
    assert applied.refused and not applied.result.applied
    assert SECTION_NOT_AVAILABLE in {finding.code for finding in applied.findings}
    assert files_under(legacy) == before


def test_an_apply_of_the_shown_digest_makes_the_move_once(legacy: Path, hybrid: Flow) -> None:
    target = _target(legacy, hybrid)
    digest = run_migration(legacy, PREVIEW, target, today=TODAY).result.preview.preview_sha256
    applied = run_migration(legacy, _apply(digest), target, today=TODAY)
    assert applied.result.applied and not applied.refused and applied.findings == ()
    assert _profile(legacy) == {"id": HYBRID.id, "revision": HYBRID.revision}
    before = files_under(legacy)
    again = run_migration(legacy, _apply(digest), _target(legacy, hybrid), today=TODAY)
    assert again.refused and PREVIEW_CHANGED in {finding.code for finding in again.findings}
    shown = run_migration(legacy, PREVIEW, _target(legacy, hybrid), today=TODAY).result.preview
    rerun = run_migration(legacy, _apply(shown.preview_sha256), _target(legacy, hybrid), today=TODAY)
    assert shown.status.value == "migrated" and not rerun.refused and not rerun.result.applied
    assert files_under(legacy) == before


def test_an_apply_of_another_digest_refuses_with_the_new_preview_and_writes_nothing(
    legacy: Path, hybrid: Flow
) -> None:
    target = _target(legacy, hybrid)
    shown = run_migration(legacy, PREVIEW, target, today=TODAY).result.preview.preview_sha256
    before = files_under(legacy)
    refused = run_migration(legacy, _apply("0" * 64), target, today=TODAY)
    assert refused.refused and [finding.code for finding in refused.findings] == [PREVIEW_CHANGED]
    assert refused.result.preview.preview_sha256 == shown
    assert files_under(legacy) == before


def test_the_digest_binds_the_record_and_the_project_folder(
    legacy: Path, hybrid: Flow, tmp_path: Path
) -> None:
    digest = run_migration(
        legacy, PREVIEW, _target(legacy, hybrid), today=TODAY
    ).result.preview.preview_sha256
    assert (
        run_migration(legacy, PREVIEW, _target(legacy, hybrid), today=TODAY).result.preview.preview_sha256
        == digest
    )
    copy = tmp_path / "copy"
    shutil.copytree(legacy, copy)
    shown_copy = run_migration(copy, PREVIEW, _target(copy, hybrid), today=TODAY).result.preview
    assert (
        shown_copy.status.value == "ready" and shown_copy.preview_sha256 != digest
    )  # same record, other folder
    parts = LEGACY_GATES[3]  # a gate decision that gives no commitment, kept as it is
    save_decision(legacy, dataclasses.replace(parts, front=parts.front.model_copy(update={"id": "DR-018"})))
    changed = run_migration(legacy, PREVIEW, _target(legacy, hybrid), today=TODAY).result.preview
    assert changed.preview_sha256 != digest


# --- spec 003, FR-069: an apply whose flow fence is not taken keeps the fence's finding ---------------


@pytest.fixture
def jumping_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    """The bounded wait's clock and pause, injected: each pause moves the clock on at once, so no test waits."""
    now = [0.0]
    monkeypatch.setattr(fences_module, "_clock", lambda: now[0])
    monkeypatch.setattr(fences_module, "_pause", lambda seconds: now.__setitem__(0, now[0] + seconds))


@pytest.mark.usefixtures("jumping_clock")
def test_an_apply_whose_flow_fence_stays_busy_refuses_with_fence_busy_and_writes_nothing(
    legacy: Path, hybrid: Flow
) -> None:
    """FR-069: a valid apply, while another open holds the flow folder's fence past the bounded wait, is a refused
    call carrying `storage.fence_busy`, not an escaping `FenceError`; nothing is written."""
    target = _target(legacy, hybrid)
    digest = run_migration(legacy, PREVIEW, target, today=TODAY).result.preview.preview_sha256
    with flow_lock(legacy):
        pass  # a writer has run: the lock file exists
    before = files_under(legacy)
    fd = os.open(legacy / ".benchhand" / "flow", os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        call = run_migration(legacy, _apply(digest), target, today=TODAY)
    finally:
        os.close(fd)

    assert call.refused and not call.result.applied
    assert [finding.code for finding in call.findings] == [FENCE_BUSY]
    assert files_under(legacy) == before


def test_an_apply_on_a_file_system_without_the_lock_refuses_with_fence_unsupported_and_writes_nothing(
    legacy: Path, hybrid: Flow, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FR-069: a lock call that fails with `ENOLCK` makes the apply a refused call carrying
    `storage.fence_unsupported`; nothing is written unfenced."""
    target = _target(legacy, hybrid)
    digest = run_migration(legacy, PREVIEW, target, today=TODAY).result.preview.preview_sha256
    with flow_lock(legacy):
        pass
    before = files_under(legacy)

    def flock(fd: int, operation: int) -> None:
        raise OSError(errno.ENOLCK, "raw system text")

    monkeypatch.setattr(fences_module.fcntl, "flock", flock)
    call = run_migration(legacy, _apply(digest), target, today=TODAY)

    assert call.refused and not call.result.applied
    assert [finding.code for finding in call.findings] == [FENCE_UNSUPPORTED]
    assert "raw system text" not in " ".join(finding.message for finding in call.findings)
    assert files_under(legacy) == before
