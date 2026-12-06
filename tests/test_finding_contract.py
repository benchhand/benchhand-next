# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The 1.3.0 rules of common/finding.schema.json, held the same by the published schema, the checked Pydantic
``Finding`` and the generated Ajv validator: a named root needs a path and never comes with host_path, and a
line needs a path or a host_path."""

from __future__ import annotations

import json
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from benchhand_contracts import ContractRefusal, Finding, violations
from pydantic import ValidationError

FINDING_ID = "https://benchhand.github.io/benchhand/contracts/common/finding.schema.json"
REPO_ROOT = Path(__file__).resolve().parents[1]
AJV_VALIDATOR = REPO_ROOT / "ui" / "shared" / "contracts" / "common" / "finding.validate.js"
AJV_READY = (
    shutil.which("node") is not None and (REPO_ROOT / "ui" / "shared" / "node_modules" / "ajv").is_dir()
)

BASE = {"code": "flow.load.contract", "severity": "error", "message": "the file doesn't match its contract"}
PROVIDER = {"kind": "provider", "name": "example-policy"}

ACCEPTED = [
    BASE | {"host_path": "~/.config/benchhand/benchhand.toml", "subject": "benchhand.toml", "line": 2},
    BASE
    | {
        "host_path": "~/.config/benchhand/benchhand.toml",
        "subject": "benchhand.toml",
        "line": 2,
        "column": 4,
    },
    BASE | {"path": "design/product.yaml", "line": 2, "column": 1},
    BASE | {"root": PROVIDER, "path": "rules/dispatch.yaml", "pointer": "/rules/0", "line": 3, "column": 5},
    BASE | {"root": {"kind": "package", "name": "benchhand-core"}, "path": "flows/default.yaml"},
]
REFUSED = [
    BASE | {"subject": "benchhand.toml", "line": 2},
    BASE | {"subject": "benchhand.toml", "column": 2},
    BASE | {"host_path": "~/b.toml", "subject": "b.toml", "pointer": "/jobs"},
    BASE | {"root": PROVIDER, "subject": "example-policy"},
    BASE | {"root": PROVIDER, "host_path": "~/b.toml", "subject": "b.toml"},
    BASE | {"root": PROVIDER, "path": "a.yaml", "host_path": "~/b.toml"},
    BASE | {"root": {"kind": "provider"}, "path": "a.yaml"},
    BASE | {"root": {"kind": "user-config", "name": "x"}, "path": "a.yaml"},
    BASE | {"root": {"kind": "provider", "name": ".."}, "path": "a.yaml"},
    BASE | {"root": {"kind": "provider", "name": "a/b"}, "path": "a.yaml"},
    BASE | {"root": {"kind": "provider", "name": "~sjors"}, "path": "a.yaml"},
    BASE | {"root": {"kind": "provider", "name": "C:"}, "path": "a.yaml"},
]


def _schema_accepts(instances: list[dict[str, Any]]) -> list[bool]:
    return [not violations(FINDING_ID, instance) for instance in instances]


def _pydantic_accepts(instances: list[dict[str, Any]]) -> list[bool]:
    accepted = []
    for instance in instances:
        try:
            Finding.model_validate(instance)
        except (ContractRefusal, ValidationError):
            accepted.append(False)
        else:
            accepted.append(True)
    return accepted


def _ajv_accepts(instances: list[dict[str, Any]]) -> list[bool]:
    if not AJV_READY:
        pytest.skip("needs node and `pnpm install` in ui/")
    module = json.dumps(AJV_VALIDATOR.as_uri())
    script = (
        f"const {{ validate }} = await import({module});\n"
        f"console.log(JSON.stringify({json.dumps(instances)}.map((instance) => validate(instance))));\n"
    )
    command = ["node", "--input-type=module", "-e", script]
    return json.loads(subprocess.run(command, capture_output=True, text=True, check=True).stdout)


VALIDATORS: dict[str, Callable[[list[dict[str, Any]]], list[bool]]] = {
    "json schema": _schema_accepts,
    "pydantic Finding": _pydantic_accepts,
    "ajv": _ajv_accepts,
}


@pytest.mark.parametrize("validator", VALIDATORS.keys())
def test_every_validator_accepts_a_line_beside_host_path_and_a_rooted_path(validator: str) -> None:
    assert VALIDATORS[validator](ACCEPTED) == [True] * len(ACCEPTED)


@pytest.mark.parametrize("validator", VALIDATORS.keys())
def test_every_validator_refuses_a_root_without_its_path_and_a_line_with_no_file(validator: str) -> None:
    assert VALIDATORS[validator](REFUSED) == [False] * len(REFUSED)
