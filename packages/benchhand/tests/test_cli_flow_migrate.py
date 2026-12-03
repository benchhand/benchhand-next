# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""`benchhand flow migrate`: a preview unless --apply DIGEST, which applies only the preview the digest names
(spec 001, FR-075). All of it sits behind the flow-migration flag; with the flag off the command refuses with
feature.disabled. Until the command line can load the hybrid profile it refuses with
flow.migration.profile_unavailable, so the tests that run a migration supply the profile where the command looks
for it."""

from __future__ import annotations

import importlib.util
import shlex
from collections.abc import Sequence
from importlib.resources import files
from pathlib import Path
from types import ModuleType

import pytest
import yaml
from benchhand import flags
from benchhand.cli import cli_app as app
from benchhand.cli import flow_migrate
from benchhand_contracts.models.flow.activation_schema import CommitmentFacts
from benchhand_contracts.models.record.common_schema import Stage
from benchhand_contracts.models.record.decision_schema import (
    Approval,
    Channel,
    CommitmentKind,
    GateDecision,
    Status,
)
from benchhand_contracts.models.record.product_schema import BasisItem, Commitment
from benchhand_core.flow.definition import Flow
from benchhand_core.flow.loader import load_flow
from benchhand_core.flow.migration import JudgedCommitments
from benchhand_core.flow.migration_surface import NO_FACTS, MigrationTarget
from benchhand_core.flow.records import read_evaluation_record
from benchhand_core.record.model import Decision, Record
from benchhand_core.record.store import save_decision
from openfeature.provider.in_memory_provider import InMemoryFlag, InMemoryProvider
from typer.testing import CliRunner, Result

REPOSITORY = Path(__file__).resolve().parents[3]
CORE_FLOW_TESTS = REPOSITORY / "packages" / "benchhand-core" / "tests" / "flow" / "conftest.py"
DIGEST = "0" * 64


def _core_flow_fixtures() -> ModuleType:
    """The core flow tests' helpers: the CEL stand-in, the verified rule lists and the lamp-arm project."""
    spec = importlib.util.spec_from_file_location("core_flow_fixtures", CORE_FLOW_TESTS)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


CORE = _core_flow_fixtures()


class Facts:
    """Every fact the preview reads: the record as every version's snapshot, one sealed file, and each commitment
    unconfirmed, as FR-069 derives a migrated one."""

    def __init__(self, record: Record | None) -> None:
        self.record = record

    def version_record(self, version: str) -> Record | None:
        return self.record

    def sealed_basis(self, kind: CommitmentKind, version: str) -> Sequence[BasisItem]:
        return (BasisItem(item=".benchhand/sealed/v1/manifest.json", sha256="a" * 64),)

    def commitment_states(self, commitments: Sequence[Commitment]) -> JudgedCommitments:
        states = tuple(
            CommitmentFacts(
                kind=c.kind, version=c.version, decision=c.decision, current=False, stale=False, unconfirmed=True,
                changed_count=0,
            )
            for c in commitments
        )  # fmt: skip
        return JudgedCommitments("v1", states)

    def failed_versions(self) -> Sequence[str]:
        return ()

    def newly_expected_checks(self) -> Sequence[str]:
        return ()


def _gate(key: str, gate: str, stage: Stage) -> Decision:
    approval = Approval(channel=Channel.chat, by="A. Owner", quote="Yes.")
    front = GateDecision(
        id=key, kind="gate", title=f"The {gate} gate", date="2026-11-20", status=Status.approved, gate=gate,
        stage=stage, version="v1", approval=approval,
    )  # fmt: skip
    return Decision(slug=gate.replace("_", "-"), front=front, body="A legacy gate decision.\n")


@pytest.fixture(scope="module")
def hybrid() -> Flow:
    source = (files("benchhand_core.flow") / "data" / "hybrid.yaml").read_bytes()
    load = load_flow(source, cel=CORE.SyntaxOnlyCel(), rule_lists=CORE.verified_bundles(CORE.PROTOTYPE_FLOW))
    assert load.flow is not None, load.issues
    return load.flow.flow


@pytest.fixture
def project(tmp_path: Path) -> Path:
    """A lamp-arm project root under the legacy profile, with an approach and a freeze approval to migrate."""
    root = CORE.lamp_arm.__wrapped__(tmp_path)
    save_decision(root, _gate("DR-011", "layout_freeze", Stage.layout))
    save_decision(root, _gate("DR-012", "design_freeze", Stage.design_freeze))
    return root


def _tree(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def _invoke(args: list[str], *, flow_migration: str = "on") -> Result:
    """Run the CLI with the flow-migration flag at the variant ``flow_migration``."""
    flag = InMemoryFlag(flow_migration, {"on": True, "off": False})
    decisions = flags.decide(InMemoryProvider({flags.FLOW_MIGRATION.key: flag}))
    return CliRunner().invoke(app, args, obj=decisions)


def _supply(monkeypatch: pytest.MonkeyPatch, target: MigrationTarget) -> None:
    monkeypatch.setattr(flow_migrate, "hybrid_target", lambda: target)


def test_flow_migrate_previews_prints_its_apply_command_and_the_command_applies_it(
    project: Path, hybrid: Flow, monkeypatch: pytest.MonkeyPatch
) -> None:
    _supply(monkeypatch, MigrationTarget(hybrid, Facts(read_evaluation_record(project).record)))
    hw = str(project / "hw")
    before = _tree(project)
    shown = _invoke(["flow", "migrate", hw])
    assert shown.exit_code == 0, shown.output
    assert shown.output.startswith("status: ready\ndigest: ")
    assert "\nphase: Choose a design (choose)\ncommitments to add: 2\n" in shown.output
    assert "  approach on v1 from DR-011\n" in shown.output and "  freeze on v1 from DR-012\n" in shown.output
    assert "failed versions: none\n" in shown.output and shown.output.endswith("ready: nothing was changed\n")
    assert _tree(project) == before
    [command] = [line for line in shown.output.splitlines() if line.startswith("to apply: ")]
    words = shlex.split(command.removeprefix("to apply: "))
    assert words[:4] == ["benchhand", "flow", "migrate", "--apply"] and words[5] == hw
    applied = _invoke(words[1:])
    assert applied.exit_code == 0, applied.output
    assert "applied: the project runs under the hybrid flow profile\n" in applied.output
    product = yaml.safe_load((project / "hw" / "product.yaml").read_text(encoding="utf-8"))
    assert product["flow"]["definition"] == {"id": "hybrid", "revision": 1}
    again = _invoke(["flow", "migrate", hw])
    assert again.exit_code == 0 and again.output.endswith("migrated: nothing was changed\n")


def test_flow_migrate_shows_a_section_it_cant_supply_as_not_available_and_refuses_its_apply(
    project: Path, hybrid: Flow, monkeypatch: pytest.MonkeyPatch
) -> None:
    _supply(monkeypatch, MigrationTarget(hybrid, NO_FACTS))
    hw = str(project / "hw")
    before = _tree(project)
    shown = _invoke(["flow", "migrate", hw])
    assert shown.exit_code == 0, shown.output
    assert "phase: not available\n" in shown.output and "failed versions: not available\n" in shown.output
    assert "to apply: " not in shown.output and shown.output.endswith("incomplete: nothing was changed\n")
    [digest] = [
        line.removeprefix("digest: ") for line in shown.output.splitlines() if line.startswith("digest: ")
    ]
    refused = _invoke(["flow", "migrate", "--apply", digest, hw])
    assert refused.exit_code == 1
    assert "error flow.migration.not_available hw/product.yaml" in refused.output
    assert refused.output.endswith("refused: nothing was changed\n")
    assert _tree(project) == before


def test_flow_migrate_apply_of_another_digest_refuses_and_changes_nothing(
    project: Path, hybrid: Flow, monkeypatch: pytest.MonkeyPatch
) -> None:
    _supply(monkeypatch, MigrationTarget(hybrid, Facts(read_evaluation_record(project).record)))
    before = _tree(project)
    refused = _invoke(["flow", "migrate", "--apply", DIGEST, str(project / "hw")])
    assert refused.exit_code == 1
    assert "error flow.migration.preview_changed hw/product.yaml" in refused.output
    assert _tree(project) == before


def test_flow_migrate_fails_closed_where_the_hybrid_profile_cant_be_loaded(project: Path) -> None:
    before = _tree(project)
    result = _invoke(["flow", "migrate", str(project / "hw")])
    assert result.exit_code == 1
    assert result.output == (
        "error flow.migration.profile_unavailable hw/product.yaml: the hybrid flow profile can't be loaded here "
        "yet, so the migration can't preview or run\nrefused: nothing was changed\n"
    )
    assert _tree(project) == before


@pytest.mark.parametrize(
    "args",
    [["not-hw"], ["--apply", "not-a-digest", "hw"], ["--apply", "A" * 64, "hw"], []],
    ids=["not-hw", "bad-digest", "upper-digest", "no-hw"],
)
def test_flow_migrate_exits_2_on_bad_arguments(tmp_path: Path, args: list[str]) -> None:
    (tmp_path / "hw").mkdir()
    (tmp_path / "not-hw").mkdir()
    result = _invoke(["flow", "migrate", *[str(tmp_path / a) if "hw" in a else a for a in args]])
    assert result.exit_code == 2
    assert _tree(tmp_path) == {}


@pytest.mark.parametrize("args", [[], ["--apply", DIGEST]], ids=["preview", "apply"])
def test_flow_migrate_with_the_flag_off_refuses_with_feature_disabled(project: Path, args: list[str]) -> None:
    before = _tree(project)
    result = _invoke(["flow", "migrate", *args, str(project / "hw")], flow_migration="off")
    assert result.exit_code == 1
    assert result.output.startswith(
        "error feature.disabled flow-migration: benchhand flow migrate is not offered in this release"
    )
    assert f'defaultVariant to "on" in {flags.FLAGS_FILE}' in result.output
    assert _tree(project) == before


def test_flow_migrate_refuses_with_the_shipped_flags_file(project: Path) -> None:
    result = CliRunner().invoke(app, ["flow", "migrate", str(project / "hw")])
    assert result.exit_code == 1
    assert "error feature.disabled flow-migration" in result.output


def test_flow_migrate_help_marks_it_experimental_behind_the_flag() -> None:
    listing = CliRunner().invoke(app, ["flow", "--help"])
    assert "migrate" in listing.output and "Experimental" in listing.output
    help_text = CliRunner().invoke(app, ["flow", "migrate", "--help"])
    assert help_text.exit_code == 0
    assert "flow-migration feature flag" in " ".join(help_text.output.split())
