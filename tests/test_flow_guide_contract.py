# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The flow/guide contract: the flow.guide request and the payload's tool entry (spec 008, FR-015, FR-016, FR-032;
data-model.md, "Guide request and guide payload"; lead decision 001-Q2 / 008-Q1)."""

from __future__ import annotations

import json
from importlib.resources import files
from typing import Any

import pytest
from benchhand_contracts import violations
from benchhand_contracts.models.flow.guide_schema import BenchhandGuideRequestProvisional as GuideRequest
from benchhand_contracts.models.flow.guide_schema import GuideTool
from pydantic import ValidationError

CONTRACTS = "https://benchhand.github.io/benchhand/contracts/"
GUIDE_ID = f"{CONTRACTS}flow/guide.schema.json"
GUIDE_TOOL_ID = f"{GUIDE_ID}#/$defs/GuideTool"
TOOL_NAME_ID = f"{CONTRACTS}tool/descriptor.schema.json#/$defs/ToolName"


def _schema() -> dict[str, Any]:
    return json.loads((files("benchhand_contracts") / "schemas/flow/guide.schema.json").read_text())


def test_the_guide_contract_is_provisional_at_0_1_0() -> None:
    schema = _schema()

    assert (schema["$id"], schema["x-version"], schema["x-status"]) == (GUIDE_ID, "0.1.0", "provisional")


@pytest.mark.parametrize(
    "instance",
    [{}, {"role": "cad-part-designer", "unit": "PN-0001"}],
    ids=["empty", "role-and-unit"],
)
def test_a_guide_request_validates(instance: dict[str, Any]) -> None:
    assert violations(GUIDE_ID, instance) == []
    request = GuideRequest.model_validate(instance)
    assert (request.role, request.unit) == (instance.get("role"), instance.get("unit"))


def test_a_guide_request_holds_no_role_pattern() -> None:
    # The flow's role names are data in flow.yaml; a copy of the FlowGuides key pattern would be a second source.
    instance = {"role": "Not A Flow Role!"}

    assert violations(GUIDE_ID, instance) == []
    assert GuideRequest.model_validate(instance).role == "Not A Flow Role!"


@pytest.mark.parametrize(
    ("instance", "pointer"),
    [({"role": ""}, "/role"), ({"unit": ""}, "/unit"), ({"role": "lead", "stage": "brief"}, "")],
    ids=["empty-role", "empty-unit", "extra-property"],
)
def test_a_guide_request_refuses_an_empty_field_or_an_extra_property(
    instance: dict[str, Any], pointer: str
) -> None:
    assert [found.pointer for found in violations(GUIDE_ID, instance)] == [pointer]
    with pytest.raises(ValidationError):
        GuideRequest.model_validate(instance)


@pytest.mark.parametrize("field", ["role", "unit"])
def test_the_published_schema_refuses_a_null_field(field: str) -> None:
    # An omitted field and an explicit null differ on the wire. The generated model admits null, but
    # the middleware checks the published schema first (middleware/validation.py).
    assert [found.pointer for found in violations(GUIDE_ID, {field: None})] == [f"/{field}"]


def test_a_guide_tool_validates() -> None:
    instance = {"tool": "env.doctor", "note": "Run it first when a provider or FreeCAD is missing."}

    assert violations(GUIDE_TOOL_ID, instance) == []
    assert GuideTool.model_validate(instance).note == instance["note"]


@pytest.mark.parametrize("name", ["Env.Doctor", "env..doctor", "1env", "env-doctor", ""])
def test_a_guide_tool_refuses_a_name_outside_the_tool_name_pattern(name: str) -> None:
    instance = {"tool": name, "note": "A note."}

    found = violations(GUIDE_TOOL_ID, instance)

    assert [violation.pointer for violation in found] == ["/tool"]
    assert all(violation.schema_path.startswith(f"{TOOL_NAME_ID}/") for violation in found)
    with pytest.raises(ValidationError):
        GuideTool.model_validate(instance)


@pytest.mark.parametrize(
    ("instance", "pointer"),
    [({"tool": "env.doctor", "note": ""}, "/note"), ({"tool": "env.doctor"}, "")],
    ids=["empty-note", "no-note"],
)
def test_a_guide_tool_refuses_an_empty_or_missing_note(instance: dict[str, Any], pointer: str) -> None:
    assert [found.pointer for found in violations(GUIDE_TOOL_ID, instance)] == [pointer]
    with pytest.raises(ValidationError):
        GuideTool.model_validate(instance)
