# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Test-only inputs of the flow loader: a syntax-only CEL stand-in, the prototype flow's files and verified
bundles (spec 001, research R6)."""

from __future__ import annotations

import copy
import re
import shutil
from collections.abc import Mapping
from pathlib import Path

import pytest
from benchhand_contracts import schema_at
from benchhand_core.flow.cel import CelCheck, CelIssue, ScopeSlot
from benchhand_core.flow.definition import RuleListKind, RulesBundle, VerifiedRuleList
from benchhand_core.record.migrate import MigrationStatus, migrate
from cel_expr_python import cel

REPOSITORY = Path(__file__).resolve().parents[4]
PROTOTYPE_FLOW = REPOSITORY / "tests" / "fixtures" / "flow" / "prototype-412b5d9"
LAMP_ARM_HW = REPOSITORY / "reference" / "examples" / "lamp-arm" / "hw"

_ACTIVATION = "https://benchhand.github.io/benchhand/contracts/flow/activation.schema.json"
_BUNDLE = "https://benchhand.github.io/benchhand/contracts/cel/bundle.schema.json"
_SLOT_MODELS = {
    ScopeSlot.gate_requirement: "GateActivation",
    ScopeSlot.edge_guard: "EdgeActivation",
    ScopeSlot.void_scope: "VoidScopeActivation",
    ScopeSlot.stage_check: "StageCheckActivation",
}
_ERROR = re.compile(r"ERROR: <input>:(\d+):(\d+): ")


class SyntaxOnlyCel:
    """A `FlowCel` that checks syntax only, on cel-expr-python: every variable of the slot's activation model is
    declared dyn, so it can't type-check, and it gives no output type. Spec 002's host adapter replaces it
    (bead `bhn-fl87`)."""

    def __init__(self) -> None:
        self.checked: list[tuple[ScopeSlot, str]] = []

    def check(self, scope: ScopeSlot, expression: str) -> CelCheck:
        self.checked.append((scope, expression))
        model = schema_at(f"{_ACTIVATION}#/$defs/{_SLOT_MODELS[scope]}")
        env = cel.NewEnv(variables=dict.fromkeys(model["properties"], cel.Type.DYN))
        try:
            program = env.compile(expression)
        except RuntimeError as error:
            issues = {(int(line), int(column)) for line, column in _ERROR.findall(str(error))}
            return CelCheck(
                tuple(CelIssue(line, column, "a syntax error") for line, column in sorted(issues)), None, None
            )
        return CelCheck((), None, program)

    def eval(self, program: object, activation: Mapping[str, object]) -> object:
        assert isinstance(program, cel.Expression)
        return program.eval(data=dict(activation)).plain_value()


class FolderFiles:
    """The flow's files from a folder: a test's own reader, which the loader takes in place of the confined
    reader of bead `bhn-sbmn`."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder

    def read(self, path: str) -> bytes:
        return (self.folder / path).read_bytes()


def verified_bundles() -> dict[RuleListKind, VerifiedRuleList]:
    """A verified bundle for each of the prototype flow's rule lists, from the bundle contract's example."""
    example = schema_at(_BUNDLE)["examples"][0]
    output_types = {RuleListKind.checks_by_iteration: "list(string)", RuleListKind.rigor: "list(string)"}
    bundles = {}
    for kind in RuleListKind:
        bundle = copy.deepcopy(example)
        bundle["rule_list"] |= {
            "file": f"{kind.value.replace('_', '-')}.celpolicy",
            "scope": f"rule_list.{kind.value}",
            "kind": kind.value,
            "output_type": output_types.get(kind, "string"),
        }
        bundles[kind] = VerifiedRuleList(kind, RulesBundle.model_validate(bundle))
    return bundles


@pytest.fixture
def flow_folder(tmp_path: Path) -> Path:
    """A copy of the prototype flow and its rule lists, for a test to seed."""
    folder = tmp_path / "flow"
    shutil.copytree(PROTOTYPE_FLOW, folder)
    return folder


@pytest.fixture
def lamp_arm(tmp_path: Path) -> Path:
    """A project root whose hw/ is the reference lamp-arm record, migrated to the current record version."""
    root = tmp_path / "lamp-arm"
    shutil.copytree(LAMP_ARM_HW, root / "hw")
    result = migrate(root, apply=True)
    assert result.status == MigrationStatus.applied, result.refusals
    return root
