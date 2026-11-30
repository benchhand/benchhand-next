# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The provider/settings contract, the providers table of benchhand.toml (spec 010, plan Contracts, New 1; FR-019,
FR-042, FR-044), and the provider/protocol 1.2.0 changes: codeDigest and the cli/run params (plan Contracts, Changed;
FR-029, FR-052). Each case runs through the published schema in Python, the generated model and the generated Ajv
validator."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any, NamedTuple

import benchhand_contracts
import pytest
from benchhand_contracts import violations
from benchhand_contracts.models.provider.protocol_schema import CliRunParams, InitializeResult
from benchhand_contracts.models.provider.settings_schema import BenchhandProviderSettingsProvisional
from pydantic import ValidationError

CONTRACTS = "https://benchhand.github.io/benchhand/contracts/"
SETTINGS = f"{CONTRACTS}provider/settings.schema.json"
PROTOCOL = f"{CONTRACTS}provider/protocol.schema.json"
PACKAGE = Path(benchhand_contracts.__file__).parent
VALIDATORS = Path(__file__).resolve().parents[1] / "ui/shared/contracts"
DIGEST = "0854c321d7b5270dde084b908806a78f8f201ee929cf9316f75bf9a30ec8922a"
MANIFEST = "providers/kernel-local/benchhand-provider.toml"


def _published() -> dict[str, Any]:
    return json.loads((PACKAGE / "schemas/provider/settings.schema.json").read_text())


def _examples() -> list[dict[str, Any]]:
    examples = json.loads((PACKAGE / "examples/provider/settings.examples.json").read_text())
    (case,) = (case for case in examples["cases"] if case["schema_id"] == SETTINGS)
    return case["valid"]


class Refused(NamedTuple):
    """A settings table the contract refuses, where it fails and the keyword that refuses it."""

    instance: dict[str, Any]
    pointer: str  # "" is the table itself
    schema_path: str


REFUSED = {
    "timeout-key-with-a-space": Refused(
        {"timeouts": {"solver solve": 60}},
        "/timeouts",
        f"{SETTINGS}#/properties/timeouts/propertyNames/pattern",
    ),
    "timeout-key-with-an-uppercase-method": Refused(
        {"timeouts": {"solver/Solve": 60}},
        "/timeouts",
        f"{SETTINGS}#/properties/timeouts/propertyNames/pattern",
    ),
    "timeout-key-with-an-uppercase-provider": Refused(
        {"timeouts": {"Solver-casadi:solver/solve": 60}},
        "/timeouts",
        f"{SETTINGS}#/properties/timeouts/propertyNames/pattern",
    ),
    "timeout-key-without-a-hook-id": Refused(
        {"timeouts": {"solver": 60}}, "/timeouts", f"{SETTINGS}#/properties/timeouts/propertyNames/pattern"
    ),
    "timeout-of-zero": Refused(
        {"timeouts": {"solver/solve": 0}},
        "/timeouts/solver~1solve",
        f"{SETTINGS}#/properties/timeouts/additionalProperties/minimum",
    ),
    "timeout-of-a-fraction": Refused(
        {"timeouts": {"solver/solve": 1.5}},
        "/timeouts/solver~1solve",
        f"{SETTINGS}#/properties/timeouts/additionalProperties/type",
    ),
    "empty-manifest-path": Refused(
        {"manifests": [""]}, "/manifests/0", f"{SETTINGS}#/$defs/ProviderManifestEntry/anyOf/0/pattern"
    ),
    "absolute-plain-manifest-path": Refused(
        {"manifests": ["/home/dev/providers/kernel-local/benchhand-provider.toml"]},
        "/manifests/0",
        f"{SETTINGS}#/$defs/ProviderManifestEntry/anyOf/0/pattern",
    ),
    "empty-pinned-manifest-path": Refused(
        {"manifests": [{"path": "", "sha256": DIGEST}]},
        "/manifests/0/path",
        f"{SETTINGS}#/$defs/PinnedManifest/properties/path/minLength",
    ),
    "pinned-manifest-uppercase-sha256": Refused(
        {"manifests": [{"path": MANIFEST, "sha256": DIGEST.upper()}]},
        "/manifests/0/sha256",
        f"{PROTOCOL}#/$defs/Sha256/pattern",
    ),
    "pinned-manifest-without-sha256": Refused(
        {"manifests": [{"path": MANIFEST}]}, "/manifests/0", f"{SETTINGS}#/$defs/PinnedManifest/required"
    ),
    "hook-timeout-of-zero": Refused(
        {"hook_timeout_s": 0}, "/hook_timeout_s", f"{SETTINGS}#/properties/hook_timeout_s/minimum"
    ),
    "long-hook-timeout-of-zero": Refused(
        {"long_hook_timeout_s": 0},
        "/long_hook_timeout_s",
        f"{SETTINGS}#/properties/long_hook_timeout_s/minimum",
    ),
    "unknown-key": Refused({"initialize_timeout_s": 60}, "", f"{SETTINGS}#/additionalProperties"),
}


def test_the_settings_contract_is_provisional_at_0_1_0() -> None:
    published = _published()
    assert (published["x-version"], published["x-status"]) == ("0.1.0", "provisional")


def test_the_settings_examples_are_valid_in_the_schema_and_the_model() -> None:
    examples = _examples()
    assert examples[0] == {}
    assert [type(item) for item in examples[1]["manifests"]] == [str, dict]
    assert set(examples[2]["timeouts"]) == {"solver/solve", "solver-casadi:solver/solve"}
    for instance in examples:
        assert violations(SETTINGS, instance) == []
        BenchhandProviderSettingsProvisional.model_validate(instance)


def test_an_empty_providers_table_takes_the_class_defaults() -> None:
    settings = BenchhandProviderSettingsProvisional.model_validate({})
    assert settings.model_dump(exclude_none=True) == {"hook_timeout_s": 300, "long_hook_timeout_s": 3600}


ACCEPTED = {
    "absolute-pinned-manifest-path": {
        "manifests": [{"path": "/home/dev/providers/kernel-local/benchhand-provider.toml", "sha256": DIGEST}]
    },
    "relative-pinned-manifest-path": {"manifests": [{"path": MANIFEST, "sha256": DIGEST}]},
    "plain-manifest-path-above-the-file": {
        "manifests": ["../providers/kernel-local/benchhand-provider.toml"]
    },
}


@pytest.mark.parametrize("instance", ACCEPTED.values(), ids=ACCEPTED.keys())
def test_the_settings_schema_and_model_accept(instance: dict[str, Any]) -> None:
    assert violations(SETTINGS, instance) == []
    BenchhandProviderSettingsProvisional.model_validate(instance)


@pytest.mark.parametrize("case", REFUSED.values(), ids=REFUSED.keys())
def test_the_settings_schema_refuses(case: Refused) -> None:
    found = violations(SETTINGS, case.instance)
    assert {(violation.pointer, violation.schema_path) for violation in found} == {
        (case.pointer, case.schema_path)
    }


@pytest.mark.parametrize("case", REFUSED.values(), ids=REFUSED.keys())
def test_the_settings_model_refuses(case: Refused) -> None:
    with pytest.raises(ValidationError):
        BenchhandProviderSettingsProvisional.model_validate(case.instance)


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_the_ajv_validator_agrees_with_the_schema(tmp_path: Path) -> None:
    valid = [*_examples(), *ACCEPTED.values()]
    instances = [*valid, *(case.instance for case in REFUSED.values())]
    runner = tmp_path / "run.mjs"
    runner.write_text(
        f"const {{ validate }} = await import({json.dumps((VALIDATORS / 'provider/settings.validate.js').as_uri())});\n"
        f"console.log(JSON.stringify({json.dumps(instances)}.map((instance) => validate(instance))));\n"
    )
    output = subprocess.run(["node", str(runner)], capture_output=True, text=True, check=True).stdout
    assert json.loads(output) == [True] * len(valid) + [False] * len(REFUSED)


# --- provider/protocol 1.2.0 ---------------------------------------------------------------------------------

INITIALIZE_RESULT = f"{PROTOCOL}#/$defs/InitializeResult"
CLI_RUN_PARAMS = f"{PROTOCOL}#/$defs/CliRunParams"
SHA256_PATTERN = f"{PROTOCOL}#/$defs/Sha256/pattern"


def _initialize_result(**provider: Any) -> dict[str, Any]:
    return {
        "protocolVersion": 1,
        "provider": {"name": "benchhand-build123d", "version": "0.1.0", **provider},
        "hooks": [{"kind": "kernel", "id": "build123d"}],
        "features": {"required": [], "optional": []},
        "limits": {},
        "needs": {"freecad": False, "chromium": False, "network": False},
    }


def _cli_run_params(**input_: Any) -> dict[str, Any]:
    return {"projectRoot": "/work/lamp", "outDir": "/work/lamp/out", "input": input_}


def _cli_run_request(params: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": 8, "method": "cli/run", "params": params}


def test_the_protocol_contract_is_at_1_2_0_and_protocol_version_1() -> None:
    published = json.loads((PACKAGE / "schemas/provider/protocol.schema.json").read_text())
    assert (published["x-version"], published["x-protocol-version"]) == ("1.2.0", 1)


PROTOCOL_ACCEPTED = {
    "initialize-reply-without-code-digest": (INITIALIZE_RESULT, _initialize_result()),
    "initialize-reply-with-code-digest": (INITIALIZE_RESULT, _initialize_result(codeDigest=DIGEST)),
    "cli-run-params-without-args": (CLI_RUN_PARAMS, _cli_run_params(command="probe", args=[])),
    "cli-run-params-with-args": (CLI_RUN_PARAMS, _cli_run_params(command="env-sync", args=["--dry-run", ""])),
}


@pytest.mark.parametrize(("schema_id", "instance"), PROTOCOL_ACCEPTED.values(), ids=PROTOCOL_ACCEPTED.keys())
def test_the_protocol_schema_and_model_accept(schema_id: str, instance: dict[str, Any]) -> None:
    assert violations(schema_id, instance) == []
    model = InitializeResult if schema_id == INITIALIZE_RESULT else CliRunParams
    assert (
        model.model_validate(instance).model_dump(mode="json", by_alias=True, exclude_none=True) == instance
    )


def test_a_cli_run_request_for_probe_without_arguments_is_a_protocol_message() -> None:
    params = _cli_run_params(command="probe", args=[])
    assert violations(PROTOCOL, _cli_run_request(params)) == []
    assert violations(CLI_RUN_PARAMS, params) == []


class ProtocolRefused(NamedTuple):
    """A protocol shape the contract refuses, where it fails and the keyword that refuses it."""

    schema_id: str
    instance: dict[str, Any]
    pointer: str
    schema_path: str


PROTOCOL_REFUSED = {
    "code-digest-in-uppercase": ProtocolRefused(
        INITIALIZE_RESULT,
        _initialize_result(codeDigest=DIGEST.upper()),
        "/provider/codeDigest",
        SHA256_PATTERN,
    ),
    "code-digest-too-short": ProtocolRefused(
        INITIALIZE_RESULT, _initialize_result(codeDigest=DIGEST[:63]), "/provider/codeDigest", SHA256_PATTERN
    ),
    "cli-run-command-in-uppercase": ProtocolRefused(
        CLI_RUN_PARAMS,
        _cli_run_params(command="Probe", args=[]),
        "/input/command",
        f"{PROTOCOL}#/$defs/CliCommandName/pattern",
    ),
    "cli-run-arg-not-a-string": ProtocolRefused(
        CLI_RUN_PARAMS,
        _cli_run_params(command="probe", args=["--parts", 3]),
        "/input/args/1",
        f"{PROTOCOL}#/$defs/CliRunInput/properties/args/items/type",
    ),
    "cli-run-without-args": ProtocolRefused(
        CLI_RUN_PARAMS, _cli_run_params(command="probe"), "/input", f"{PROTOCOL}#/$defs/CliRunInput/required"
    ),
    "cli-run-with-an-open-input": ProtocolRefused(
        CLI_RUN_PARAMS,
        _cli_run_params(command="probe", args=[], parts=["LMP-0003"]),
        "/input",
        f"{PROTOCOL}#/$defs/CliRunInput/additionalProperties",
    ),
}

# The generated model types an optional field as `X | None`, so only the published schema and Ajv refuse a null:
# a reader validates the raw message with `benchhand_contracts.violations` at the boundary.
NULL_CODE_DIGEST = _initialize_result(codeDigest=None)


def test_hook_params_base_example_is_no_longer_cli_run_params() -> None:
    """1.1.1's CliRunParams was HookParamsBase; 1.2.0 refuses its example, an open input without command and args."""
    (example,) = json.loads((PACKAGE / "schemas/provider/protocol.schema.json").read_text())["$defs"][
        "HookParamsBase"
    ]["examples"]
    assert violations(f"{PROTOCOL}#/$defs/HookParamsBase", example) == []
    found = violations(CLI_RUN_PARAMS, example)
    assert {(violation.pointer, violation.schema_path) for violation in found} == {
        ("/input", f"{PROTOCOL}#/$defs/CliRunInput/required"),
        ("/input", f"{PROTOCOL}#/$defs/CliRunInput/additionalProperties"),
    }


@pytest.mark.parametrize("case", PROTOCOL_REFUSED.values(), ids=PROTOCOL_REFUSED.keys())
def test_the_protocol_schema_refuses(case: ProtocolRefused) -> None:
    found = violations(case.schema_id, case.instance)
    assert {(violation.pointer, violation.schema_path) for violation in found} == {
        (case.pointer, case.schema_path)
    }


@pytest.mark.parametrize("case", PROTOCOL_REFUSED.values(), ids=PROTOCOL_REFUSED.keys())
def test_the_protocol_model_refuses(case: ProtocolRefused) -> None:
    model = InitializeResult if case.schema_id == INITIALIZE_RESULT else CliRunParams
    with pytest.raises(ValidationError):
        model.model_validate(case.instance)


def test_the_protocol_schema_refuses_a_null_code_digest() -> None:
    found = violations(INITIALIZE_RESULT, NULL_CODE_DIGEST)
    assert {(violation.pointer, violation.schema_path) for violation in found} == {
        ("/provider/codeDigest", f"{PROTOCOL}#/$defs/Sha256/type"),
        ("/provider/codeDigest", f"{PROTOCOL}#/$defs/Sha256/not"),
    }


def test_the_initialize_result_model_admits_a_null_code_digest() -> None:
    """Why the boundary runs the published schema: the generated model doesn't refuse a null codeDigest."""
    InitializeResult.model_validate(NULL_CODE_DIGEST)


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_the_ajv_protocol_validators_agree_with_the_schema(tmp_path: Path) -> None:
    cases = [
        *((schema_id, instance, True) for schema_id, instance in PROTOCOL_ACCEPTED.values()),
        *((case.schema_id, case.instance, False) for case in PROTOCOL_REFUSED.values()),
        (INITIALIZE_RESULT, NULL_CODE_DIGEST, False),
    ]
    calls = [[schema_id.rsplit("/", 1)[-1], instance] for schema_id, instance, _ in cases]
    runner = tmp_path / "run.mjs"
    runner.write_text(
        f"const validators = await import({json.dumps((VALIDATORS / 'provider/protocol.validate.js').as_uri())});\n"
        f"console.log(JSON.stringify({json.dumps(calls)}.map(([name, instance]) =>"
        f" validators[`validate${{name}}`](instance))));\n"
    )
    output = subprocess.run(["node", str(runner)], capture_output=True, text=True, check=True).stdout
    assert json.loads(output) == [expected for _, _, expected in cases]
