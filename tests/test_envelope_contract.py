# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The rules of envelope/envelope.schema.json that tie the parts of a tool result to its status."""

from __future__ import annotations

import copy
import json
import shutil
import subprocess
from collections.abc import Callable
from importlib.resources import files
from pathlib import Path
from typing import Any

import pytest
from benchhand_contracts import Envelope, violations
from benchhand_contracts.models.envelope.envelope_schema import BenchhandMcpToolResultEnvelopeProvisional
from pydantic import ValidationError

ENVELOPE_ID = "https://benchhand.github.io/benchhand/contracts/envelope/envelope.schema.json"
REPO_ROOT = Path(__file__).resolve().parents[1]
AJV_VALIDATOR = REPO_ROOT / "ui" / "shared" / "contracts" / "envelope" / "envelope.validate.js"
AJV_READY = (
    shutil.which("node") is not None and (REPO_ROOT / "ui" / "shared" / "node_modules" / "ajv").is_dir()
)


def _example(status: str) -> dict[str, Any]:
    schema = json.loads((files("benchhand_contracts") / "schemas/envelope/envelope.schema.json").read_text())
    return copy.deepcopy(next(example for example in schema["examples"] if example["status"] == status))


@pytest.mark.parametrize("status", ["ok", "refused", "pending", "error"])
def test_each_status_has_a_valid_example(status: str) -> None:
    assert violations(ENVELOPE_ID, _example(status)) == []


@pytest.mark.parametrize("status", ["refused", "pending", "error"])
def test_a_verdict_belongs_only_to_an_ok_result(status: str) -> None:
    envelope = {**_example(status), "verdict": "pass"}
    assert violations(ENVELOPE_ID, envelope)


def test_a_refusal_gives_a_reason_and_a_next_action() -> None:
    without_reason = _example("refused")
    del without_reason["reason"]
    without_action = {**_example("refused"), "next_actions": []}
    assert violations(ENVELOPE_ID, without_reason)
    assert violations(ENVELOPE_ID, without_action)


def test_a_job_handle_comes_with_a_pending_result_only() -> None:
    without_job = _example("pending")
    del without_job["job"]
    job_on_ok = {**_example("ok"), "job": _example("pending")["job"]}
    assert violations(ENVELOPE_ID, without_job)
    assert violations(ENVELOPE_ID, job_on_ok)


def test_an_error_carries_a_finding() -> None:
    assert violations(ENVELOPE_ID, {**_example("error"), "findings": []})


def test_an_artifact_path_is_absolute() -> None:
    envelope = _example("ok")
    envelope["artifacts"][0]["path"] = "hw/checks/v3/static/result.json"
    assert [violation.pointer for violation in violations(ENVELOPE_ID, envelope)] == ["/artifacts/0/path"]


@pytest.mark.parametrize("status", ["ok", "refused", "pending", "error"])
def test_every_result_says_whether_it_ran_warm(status: str) -> None:
    envelope = _example(status)
    del envelope["warm"]
    assert [violation.pointer for violation in violations(ENVELOPE_ID, envelope)] == [""]


def test_a_cold_result_gives_its_reason() -> None:
    envelope = {**_example("ok"), "warm": False}
    del envelope["warm_reason"]
    assert [violation.pointer for violation in violations(ENVELOPE_ID, envelope)] == [""]


def test_a_result_that_ran_no_provider_is_warm_with_that_reason() -> None:
    envelope = {**_example("ok"), "warm": True, "warm_reason": "no provider ran"}
    assert violations(ENVELOPE_ID, envelope) == []


def test_a_warm_reason_has_at_most_200_characters() -> None:
    at_bound = {**_example("ok"), "warm": False, "warm_reason": "c" * 200}
    over_bound = {**_example("ok"), "warm": False, "warm_reason": "c" * 201}
    assert violations(ENVELOPE_ID, at_bound) == []
    assert [violation.pointer for violation in violations(ENVELOPE_ID, over_bound)] == ["/warm_reason"]


def test_an_ok_result_can_be_not_assessed() -> None:
    assert violations(ENVELOPE_ID, {**_example("ok"), "verdict": "not_assessed"}) == []


@pytest.mark.parametrize("status", ["refused", "pending", "error"])
def test_not_assessed_belongs_only_to_an_ok_result(status: str) -> None:
    assert violations(ENVELOPE_ID, {**_example(status), "verdict": "not_assessed"})


def _accepted_warm_cases() -> list[dict[str, Any]]:
    examples = [_example(status) for status in ("ok", "refused", "pending", "error")]
    no_provider = {**_example("ok"), "warm": True, "warm_reason": "no provider ran"}
    at_bound = {**_example("ok"), "warm": False, "warm_reason": "c" * 200}
    return [*examples, no_provider, at_bound]


def _refused_warm_cases() -> list[dict[str, Any]]:
    cold = {key: value for key, value in _example("ok").items() if key != "warm_reason"}
    over_bound = {**_example("ok"), "warm": False, "warm_reason": "c" * 201}
    return [{**cold, "warm": False}, over_bound]


def _schema_accepts(instances: list[dict[str, Any]]) -> list[bool]:
    return [violations(ENVELOPE_ID, instance) == [] for instance in instances]


def _pydantic_accepts(instances: list[dict[str, Any]]) -> list[bool]:
    accepted = []
    for instance in instances:
        try:
            Envelope.model_validate(instance)
        except ValidationError:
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
    "pydantic Envelope": _pydantic_accepts,
    "ajv": _ajv_accepts,
}


@pytest.mark.parametrize("validator", VALIDATORS.keys())
def test_every_validator_needs_a_reason_of_at_most_200_characters_when_cold(validator: str) -> None:
    accepts = VALIDATORS[validator]
    assert accepts(_accepted_warm_cases()) == [True] * len(_accepted_warm_cases())
    assert accepts(_refused_warm_cases()) == [False, False]


@pytest.mark.parametrize("validator", VALIDATORS.keys())
def test_every_validator_refuses_an_explicit_null_optional_part(validator: str) -> None:
    # The envelope has no null, so a part given as null is not the same as a part left out.
    assert VALIDATORS[validator]([{**_example("error"), "guidance": None}]) == [False]


def test_the_generated_model_alone_accepts_a_cold_result_without_a_reason() -> None:
    # datamodel-codegen drops the schema's if/then, which is why benchhand_contracts.Envelope runs the schema.
    cold_without_reason = _refused_warm_cases()[0]
    BenchhandMcpToolResultEnvelopeProvisional.model_validate(cold_without_reason)
    with pytest.raises(ValidationError, match="warm_reason"):
        Envelope.model_validate(cold_without_reason)
