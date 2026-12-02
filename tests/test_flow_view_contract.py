# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""flow/view 0.1.0: PhaseView, the read-only data of one phase's view (spec 001, FR-066 and FR-067;
docs/contract/flow-hybrid-delta.md, "contracts/flow/view.tsp").

Every field is a $ref to its owning contract (ADR-0017), and the root is one variant per FlowPhaseView value.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from importlib.resources import files
from pathlib import Path
from typing import Any

import pytest
import yaml
from benchhand_contracts import violations
from benchhand_contracts.models.flow.view_schema import (
    BenchhandPerPhaseViewDataProvisional,
    IterationsAndCoverageView,
    ObligationsView,
    PacketsView,
    RisksAndOptionsView,
    TrialsView,
)

VIEW_ID = "https://benchhand.github.io/benchhand/contracts/flow/view.schema.json"
HYBRID_FLOW = Path(__file__).parent / "fixtures/flow/prototype-412b5d9/hybrid-flow.yaml"
VIEW_VALIDATOR = Path(__file__).resolve().parents[1] / "ui/shared/contracts/flow/view.validate.js"
needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="needs node")

VARIANTS = {
    "obligations": ("ObligationsView", ObligationsView),
    "risks_and_options": ("RisksAndOptionsView", RisksAndOptionsView),
    "iterations_and_coverage": ("IterationsAndCoverageView", IterationsAndCoverageView),
    "packets": ("PacketsView", PacketsView),
    "trials": ("TrialsView", TrialsView),
}
# The common fields' targets, in flow/flow, flow/activation and record/decision.
COMMON_REFS = {
    "view": "flow.schema.json#/$defs/FlowPhaseView",
    "phase": "flow.schema.json#/$defs/FlowPhase",
    "decisions_on_version": "#/$defs/OwnerDecision",
    "accepted_not_verified": "activation.schema.json#/$defs/ResultFacts",
    "findings_by_route": "#/$defs/FindingsOfActivity",
}
# Each view's own data. iterations_and_coverage and packets wait on bhn-1w2n.
OWN_REFS: dict[str, dict[str, str]] = {
    "obligations": {
        "requirements": "../record/requirements.schema.json",
        "verification": "../record/verification-row.schema.json",
    },
    "risks_and_options": {
        "requirements": "../record/requirements.schema.json",
        "selection": "../record/manufacturing-selection.schema.json",
    },
    "iterations_and_coverage": {},
    "packets": {},
    "trials": {"trials": "../record/trial.schema.json#/$defs/trial"},
}

ACCEPTED_ROW = {
    "check": "sweep.full",
    "bundle": ".benchhand/sealed/checks/v3/assembly-access",
    "obligation": "assembly.access@op:op-1",
    "outcome": "unknown",
    "due": True,
    "in_scope": True,
    "accepted_not_verified": True,
}
OPEN_FINDING = {
    "id": "overhang_1",
    "code": "process.fdm.overhang",
    "severity": "major",
    "outcome": "fail",
    "producer": {
        "bundle": ".benchhand/sealed/checks/v3/process-fdm",
        "manifest_sha256": "9b74c9897bac770ffc029102a200c5de4c5e7d1f3a2b6c8d9e0f1a2b3c4d5e6f",
    },
    "status": "open",
}


def _schema() -> dict[str, Any]:
    return json.loads((files("benchhand_contracts") / "schemas/flow/view.schema.json").read_text())


def _published(contract: str) -> dict[str, Any]:
    return json.loads((files("benchhand_contracts") / f"schemas/{contract}.schema.json").read_text())


def _examples(contract: str) -> list[Any]:
    """The valid examples of a record contract's root, which its own contract tests hold valid."""
    cases = json.loads((files("benchhand_contracts") / f"examples/{contract}.examples.json").read_text())[
        "cases"
    ]
    return next(case["valid"] for case in cases if case["schema_id"].endswith(f"{contract}.schema.json"))


def _phase(view: str) -> dict[str, Any]:
    phases = yaml.safe_load(HYBRID_FLOW.read_text())["phases"]
    return next(phase for phase in phases if phase["view"] == view)


def _decision(decision_id: str) -> dict[str, Any]:
    return next(d for d in _examples("record/decision") if d["id"] == decision_id)


def _own_data(view: str) -> dict[str, Any]:
    if view == "obligations":
        return {
            "requirements": _examples("record/requirements")[0],
            "verification": _examples("record/verification-row"),
        }
    if view == "risks_and_options":
        return {
            "requirements": _examples("record/requirements")[0],
            "selection": _examples("record/manufacturing-selection")[0],
        }
    if view == "trials":
        return {"trials": _examples("record/trial")[0]["trials"]}
    return {}


def _view(view: str, change: dict[str, Any] | None = None) -> dict[str, Any]:
    instance = {
        "view": view,
        "phase": _phase(view),
        "decisions_on_version": [_decision("DR-014"), _decision("DR-020")],
        "accepted_not_verified": [ACCEPTED_ROW],
        "findings_by_route": [
            {"activity": "detail/cad-part-designer", "findings": [OPEN_FINDING]},
            {"findings": [{**OPEN_FINDING, "id": "overhang_2"}]},
        ],
        **_own_data(view),
    }
    return {**instance, **(change or {})}


def _refs(properties: dict[str, Any]) -> dict[str, str]:
    """Each property's $ref target, read through an array's items."""
    return {name: node.get("$ref") or node["items"]["$ref"] for name, node in properties.items()}


def test_the_root_has_one_variant_per_flow_phase_view() -> None:
    schema = _schema()
    assert schema["oneOf"] == [{"$ref": f"#/$defs/{name}"} for name, _ in VARIANTS.values()]
    flow_views = _published("flow/flow")["$defs"]["FlowPhaseView"]["enum"]
    assert list(VARIANTS) == flow_views
    for view, (name, _) in VARIANTS.items():
        assert schema["$defs"][name]["properties"]["view"]["const"] == view


@pytest.mark.parametrize("view", VARIANTS)
def test_each_field_of_each_variant_refers_to_its_owning_contract(view: str) -> None:
    variant = _schema()["$defs"][VARIANTS[view][0]]
    assert variant["additionalProperties"] is False
    assert _refs(variant["properties"]) == {**COMMON_REFS, **OWN_REFS[view]}


def test_the_helper_definitions_refer_to_their_owners() -> None:
    defs = _schema()["$defs"]
    assert defs["OwnerDecision"]["oneOf"] == [
        {"$ref": "../record/decision.schema.json#/$defs/gate_decision"},
        {"$ref": "../record/decision.schema.json#/$defs/design_decision"},
    ]
    assert _refs(defs["FindingsOfActivity"]["properties"]) == {
        "activity": "flow.schema.json#/$defs/FlowActivity",
        "findings": "activation.schema.json#/$defs/FindingFacts",
    }
    # Each target is a definition its owner publishes.
    decision_defs = _published("record/decision")["$defs"]
    assert {"gate_decision", "design_decision"} <= decision_defs.keys()
    assert {"ResultFacts", "FindingFacts"} <= _published("flow/activation")["$defs"].keys()
    assert {"FlowPhase", "FlowPhaseView", "FlowActivity"} <= _published("flow/flow")["$defs"].keys()


@pytest.mark.parametrize("view", VARIANTS)
def test_a_view_of_each_phase_of_the_hybrid_flow_validates_and_reads_as_its_variant(view: str) -> None:
    instance = _view(view)
    assert violations(VIEW_ID, instance) == []
    parsed = BenchhandPerPhaseViewDataProvisional.model_validate(instance).root
    assert type(parsed) is VARIANTS[view][1]
    assert parsed.phase.view.value == view


@pytest.mark.parametrize(
    ("view", "change"),
    [
        # A view carries only its own data.
        ("packets", {"requirements": _examples("record/requirements")[0]}),
        ("trials", {"selection": _examples("record/manufacturing-selection")[0]}),
        ("risks_and_options", {"verification": []}),
        ("iterations_and_coverage", {"verification": []}),
        ("obligations", {"trials": []}),
        # The obligations view always lists the verification rows, empty before hw/verification.csv exists.
        ("obligations", {"verification": None}),
        ("trials", {"trials": None}),
        ("obligations", {"view": "risks_and_options"}),
        ("packets", {"view": "issue"}),
        # Each $ref binds its owner's shape.
        ("packets", {"phase": {**_phase("packets"), "view": "issue"}}),
        ("packets", {"decisions_on_version": [{**_decision("DR-014"), "status": "accepted"}]}),
        ("packets", {"accepted_not_verified": [{**ACCEPTED_ROW, "outcome": "inconclusive"}]}),
        ("obligations", {"verification": [{"requirement": "REQ-001"}]}),
        ("risks_and_options", {"selection": {"status": "assessed"}}),
        ("trials", {"trials": [{"id": "TR-001", "result": "pass"}]}),
        ("packets", {"findings_by_route": [{"activity": "detail", "findings": [OPEN_FINDING]}]}),
        ("packets", {"findings_by_route": [{"findings": [{**OPEN_FINDING, "status": "waived"}]}]}),
        # A group of no findings isn't a group.
        ("packets", {"findings_by_route": [{"activity": "detail/cad-part-designer", "findings": []}]}),
        # blockers and commitments wait on flow/transition (bhn-p7y1): every variant is closed.
        ("packets", {"blockers": []}),
        ("trials", {"commitments": []}),
    ],
)
def test_a_view_refuses_data_its_variant_or_an_owner_doesnt_hold(view: str, change: dict[str, Any]) -> None:
    instance = {key: value for key, value in _view(view, change).items() if value is not None}
    assert violations(VIEW_ID, instance) != []


@needs_node
def test_the_ajv_validator_accepts_each_variant_and_refuses_another_views_data() -> None:
    accepted = [_view(view) for view in VARIANTS]
    refused = [
        _view("packets", {"requirements": _examples("record/requirements")[0]}),
        _view("trials", {"findings_by_route": [{"findings": []}]}),
    ]
    script = (
        'import { readFileSync } from "node:fs";\n'
        f"const {{ validate }} = await import({json.dumps(VIEW_VALIDATOR.as_uri())});\n"
        'const instances = JSON.parse(readFileSync(0, "utf8"));\n'
        "console.log(JSON.stringify(instances.map((instance) => validate(instance))));\n"
    )
    run = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        input=json.dumps([*accepted, *refused]),
        capture_output=True,
        text=True,
        check=True,
    )
    assert json.loads(run.stdout) == [True] * len(accepted) + [False] * len(refused)
