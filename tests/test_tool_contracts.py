# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The tool/descriptor and tool/registry contracts (spec 011, plan Contracts 1 and 2)."""

from __future__ import annotations

import copy
import json
from importlib.resources import files
from typing import Any

import pytest
from benchhand_contracts import violations

BASE = "https://benchhand.github.io/benchhand/contracts"
DESCRIPTOR_ID = f"{BASE}/tool/descriptor.schema.json"
REGISTRY_ID = f"{BASE}/tool/registry.schema.json"


def _schema(path: str) -> dict[str, Any]:
    return json.loads((files("benchhand_contracts") / f"schemas/{path}.schema.json").read_text())


def _descriptor(access: str) -> dict[str, Any]:
    examples = _schema("tool/descriptor")["examples"]
    return copy.deepcopy(next(example for example in examples if example["access"] == access))


def _registry() -> dict[str, Any]:
    return copy.deepcopy(_schema("tool/registry")["examples"][0])


def _pointers(schema_id: str, instance: Any) -> list[str]:
    return [violation.pointer for violation in violations(schema_id, instance)]


@pytest.mark.parametrize("access", ["read", "write", "admin"])
def test_each_access_has_a_valid_descriptor_example(access: str) -> None:
    assert violations(DESCRIPTOR_ID, _descriptor(access)) == []


def test_the_registry_example_is_valid() -> None:
    assert violations(REGISTRY_ID, _registry()) == []


def test_the_registry_example_names_the_tools_own_input_model() -> None:
    entry = _registry()["tools"][0]
    assert entry["descriptor"]["name"] == "policy.get"
    assert entry["input"]["id"].endswith("/contracts/policy/effective.schema.json#/$defs/PolicyGetInput")


@pytest.mark.parametrize(
    ("field", "value"),
    [("access", "dev"), ("stage_gate_class", "build"), ("execution_mode", "async")],
)
def test_a_value_outside_a_union_is_refused(field: str, value: str) -> None:
    descriptor = {**_descriptor("write"), field: value}
    assert _pointers(DESCRIPTOR_ID, descriptor) == [f"/{field}"]


@pytest.mark.parametrize("pointer", ["", "/annotations"])
def test_a_descriptor_is_closed(pointer: str) -> None:
    descriptor = _descriptor("read")
    target = descriptor["annotations"] if pointer else descriptor
    target["when_to_use"] = "before a seal"
    assert _pointers(DESCRIPTOR_ID, descriptor) == [pointer]


@pytest.mark.parametrize("name", ["Flow.guide", "flow..guide", "flow.guide.", "policy set", "1flow.guide"])
def test_a_name_outside_the_next_action_pattern_is_refused(name: str) -> None:
    assert _pointers(DESCRIPTOR_ID, {**_descriptor("read"), "name": name}) == ["/name"]


def test_the_tool_name_pattern_is_the_next_action_pattern() -> None:
    """Until spec 008 makes EnvelopeNextAction.tool reference ToolName (plan, Changed contracts)."""
    tool_name = _schema("tool/descriptor")["$defs"]["ToolName"]["pattern"]
    next_action = _schema("envelope/envelope")["$defs"]["EnvelopeNextAction"]["properties"]["tool"]["pattern"]
    assert tool_name == next_action


@pytest.mark.parametrize("phase", [-1, 8])
def test_a_phase_outside_the_design_plan_is_refused(phase: int) -> None:
    assert _pointers(DESCRIPTOR_ID, {**_descriptor("read"), "phase": phase}) == ["/phase"]


@pytest.mark.parametrize("definition", ["NoArguments", "NoPayload"])
def test_no_arguments_and_no_payload_accept_only_an_empty_object(definition: str) -> None:
    schema_id = f"{DESCRIPTOR_ID}#/$defs/{definition}"
    assert violations(schema_id, {}) == []
    assert _pointers(schema_id, {"part": "LMP-0003"}) == [""]


@pytest.mark.parametrize("field", ["input_schema", "output_schema"])
@pytest.mark.parametrize(
    "path",
    [
        "../policy.get.input.schema.json",
        "tools\\policy.get.input.schema.json",
        "\\\\server\\share\\policy.get.input.schema.json",
        "C:/tools/policy.get.input.schema.json",
        "c:policy.get.input.schema.json",
        "/tools/policy.get.input.schema.json",
    ],
)
def test_a_generated_schema_path_stays_under_the_registry(field: str, path: str) -> None:
    registry = _registry()
    registry["tools"][0][field] = path
    assert _pointers(REGISTRY_ID, registry) == [f"/tools/0/{field}"]


def test_a_generated_schema_path_may_name_a_subdirectory() -> None:
    registry = _registry()
    registry["tools"][0]["input_schema"] = "policy/get:input.schema.json"
    assert violations(REGISTRY_ID, registry) == []


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("id", "https://example.com/contracts/record/policy.schema.json"),
        ("id", f"{BASE}/record/policy.schema.json#/properties/rigor"),
        ("version", "1.1"),
    ],
)
def test_a_contract_reference_names_a_published_contract_and_its_version(field: str, value: str) -> None:
    registry = _registry()
    registry["tools"][0]["payload"][field] = value
    assert _pointers(REGISTRY_ID, registry) == [f"/tools/0/payload/{field}"]
