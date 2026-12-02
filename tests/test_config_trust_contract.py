# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The config/trust contract and the provider.trust descriptor (spec 009, plan Contracts 7 and FR-054, FR-056,
FR-078; data-model.md, "Provider trust"; spec 010, FR-074)."""

from __future__ import annotations

import copy
import json
from importlib.resources import files
from pathlib import Path
from typing import Any

import pytest
from benchhand_contracts import violations
from benchhand_core.middleware import CallState, Envelope, Surface, ToolRegistry
from benchhand_core.middleware.descriptors import (
    DeclaredTool,
    ToolDescriptor,
    check_descriptors,
    defined_flags,
)

BASE = "https://benchhand.github.io/benchhand/contracts"
TRUST_ID = f"{BASE}/config/trust.schema.json"
RESULT_ID = f"{TRUST_ID}#/$defs/ProviderTrustResult"
SHA256_REF = "../provider/protocol.schema.json#/$defs/Sha256"
PROVIDER_NAME_REF = "../provider/manifest.schema.json#/$defs/ProviderName"
DIGEST = "0f1e2d3c4b5a69788796a5b4c3d2e1f00f1e2d3c4b5a69788796a5b4c3d2e1f0"
STALE = "9a1f3c5e7b9d1f3a5c7e9b1d3f5a7c9e1b3d5f7a9c1e3b5d7f9a1c3e5b7d9f1a"
LOCATION = "providers/cad/benchhand-provider.toml"
REPO_ROOT = Path(__file__).resolve().parents[1]
FLAGS_FILE = REPO_ROOT / "packages" / "benchhand" / "src" / "benchhand" / "flags.yaml"
PLAN = REPO_ROOT / "specs" / "009-cli-setup-doctor" / "plan.md"
TOOLS = files("benchhand_contracts") / "tools"
TOOL = "provider.trust"


def _schema() -> dict[str, Any]:
    return json.loads((files("benchhand_contracts") / "schemas/config/trust.schema.json").read_text())


def _entry() -> dict[str, Any]:
    registry = json.loads((TOOLS / "registry.json").read_text())
    return next(entry for entry in registry["tools"] if entry["descriptor"]["name"] == TOOL)


def _examples(definition: str | None = None) -> list[dict[str, Any]]:
    schema = _schema()
    node = schema if definition is None else schema["$defs"][definition]
    return copy.deepcopy(node["examples"])


def _result(**fields: Any) -> dict[str, Any]:
    result = {
        "location": "~/projects/lamp/" + LOCATION,
        "name": "cad",
        "manifest_sha256": DIGEST,
        "written": True,
        "already_trusted": False,
    }
    return result | fields


def _schema_paths(schema_id: str, instance: Any) -> list[str]:
    """The fragment of each violation's schema path, in the contract that holds the rule."""
    return [violation.schema_path.rsplit("#", 1)[1] for violation in violations(schema_id, instance)]


def _pointers(schema_id: str, instance: Any) -> list[str]:
    return [violation.pointer for violation in violations(schema_id, instance)]


def _body(call: CallState) -> Envelope:
    raise AssertionError("no tool body runs in a registry view test")


# The input


def test_the_input_examples_validate_and_one_carries_consent() -> None:
    examples = _examples()

    assert [violations(TRUST_ID, example) for example in examples] == [[], []]
    assert [example.get("consent", False) for example in examples] == [False, True]


def test_consent_without_the_digest_the_user_saw_is_refused() -> None:
    assert _schema_paths(TRUST_ID, {"location": LOCATION, "consent": True}) == ["/then/required"]


def test_a_reading_call_needs_no_digest() -> None:
    assert violations(TRUST_ID, {"location": LOCATION, "consent": False}) == []
    assert violations(TRUST_ID, {"location": LOCATION}) == []


def test_consent_defaults_to_false() -> None:
    assert _schema()["properties"]["consent"] == {
        "description": _schema()["properties"]["consent"]["description"],
        "type": "boolean",
        "default": False,
    }


@pytest.mark.parametrize("instance", [{}, {"location": ""}])
def test_the_input_needs_a_location(instance: dict[str, Any]) -> None:
    assert violations(TRUST_ID, instance) != []


@pytest.mark.parametrize("digest", [DIGEST.upper(), DIGEST[:-1], DIGEST + "\n"])
def test_a_digest_that_is_not_the_protocols_sha256_is_refused(digest: str) -> None:
    instance = {"location": LOCATION, "consent": True, "manifest_sha256": digest}

    assert set(_pointers(TRUST_ID, instance)) == {"/manifest_sha256"}
    assert set(_pointers(RESULT_ID, _result(manifest_sha256=digest))) == {"/manifest_sha256"}


# The payload


def test_the_result_examples_validate_first_call_already_trusted_and_replaced() -> None:
    examples = _examples("ProviderTrustResult")

    assert [violations(RESULT_ID, example) for example in examples] == [[], [], []]
    assert [(e["written"], e["already_trusted"], "previous_sha256" in e) for e in examples] == [
        (False, False, False),
        (False, True, False),
        (True, False, True),
    ]


def test_the_digests_and_the_name_refer_to_spec_010s_shapes() -> None:
    schema = _schema()
    result = schema["$defs"]["ProviderTrustResult"]["properties"]

    assert schema["properties"]["manifest_sha256"]["$ref"] == SHA256_REF
    assert result["manifest_sha256"]["$ref"] == SHA256_REF
    assert result["previous_sha256"]["$ref"] == SHA256_REF
    assert result["name"]["$ref"] == PROVIDER_NAME_REF


def test_a_name_that_is_not_a_provider_name_is_refused() -> None:
    assert _pointers(RESULT_ID, _result(name="Cad Provider")) == ["/name"]


def test_a_result_cannot_both_write_and_be_already_trusted() -> None:
    assert _schema_paths(RESULT_ID, _result(already_trusted=True)) == [
        "/$defs/ProviderTrustResult/allOf/0/not"
    ]


def test_a_replaced_pin_is_only_reported_by_a_call_that_wrote() -> None:
    assert violations(RESULT_ID, _result(previous_sha256=STALE)) == []
    assert _pointers(RESULT_ID, _result(written=False, previous_sha256=STALE)) == ["/written"]


@pytest.mark.parametrize("field", ["location", "name", "manifest_sha256", "written", "already_trusted"])
def test_the_result_needs_each_identity_field(field: str) -> None:
    result = _result()
    del result[field]

    assert _schema_paths(RESULT_ID, result) == ["/$defs/ProviderTrustResult/required"]


# The descriptor


def test_the_descriptor_has_the_conformance_values_of_fr_054() -> None:
    entry = _entry()
    descriptor = entry["descriptor"]

    assert descriptor["access"] == "admin"
    assert descriptor["stage_gate_class"] == "none"
    assert descriptor["execution_mode"] == "sync"
    assert descriptor["phase"] == 4
    assert descriptor["annotations"] == {
        "read_only": False,
        "destructive": False,
        "idempotent": True,
        "open_world": False,
    }
    assert {"idempotency_key", "flag"}.isdisjoint(descriptor)
    assert entry["input"] == {"id": TRUST_ID, "version": "0.1.0"}
    assert entry["payload"] == {"id": RESULT_ID, "version": "0.1.0"}


def test_the_description_is_the_one_plan_md_records() -> None:
    description = _entry()["descriptor"]["description"]

    assert f'`{TOOL}`: "{description}"' in " ".join(PLAN.read_text().split())


def test_the_descriptor_passes_spec_011s_descriptor_check() -> None:
    entry = _entry()
    input_schema = json.loads((TOOLS / entry["input_schema"]).read_text())
    declared = DeclaredTool(
        ToolDescriptor.model_validate(entry["descriptor"]),
        entry["input_schema"],
        list(input_schema.get("properties", {})),
        entry["payload"]["id"],
    )

    assert check_descriptors([declared], defined_flags(FLAGS_FILE)) == []


def test_provider_trust_is_offered_on_the_cli_only() -> None:
    flags = defined_flags(FLAGS_FILE)
    registry = ToolRegistry.load({TOOL: _body}, defined_flags=flags, enabled_flags=flags)

    assert TOOL in registry.view(Surface.cli)
    assert TOOL not in registry.view(Surface.mcp)
    assert TOOL not in registry.view(Surface.debug)
