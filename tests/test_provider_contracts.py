# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The provider/settings contract, the providers table of benchhand.toml (spec 010, plan Contracts, New 1; FR-019,
FR-042, FR-044). Each case runs through the published schema in Python, the generated model and the generated Ajv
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
