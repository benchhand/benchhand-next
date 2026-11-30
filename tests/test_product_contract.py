# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""record/product.schema.json's storage block: the sealed-binaries choice (spec 003 FR-028) and the main line
(FR-023, lead decision 003-Q2)."""

from __future__ import annotations

import copy
import json
import shutil
import subprocess
from importlib.resources import files
from pathlib import Path
from typing import Any

import pytest
from benchhand_contracts import violations
from benchhand_contracts.models.record.product_schema import (
    BenchhandProductRecordHwProductYaml,
    SealedBinaries,
)
from jsonschema import Draft202012Validator
from pydantic import ValidationError

PRODUCT_ID = "https://benchhand.github.io/benchhand/contracts/record/product.schema.json"
PRODUCT_VALIDATOR = Path(__file__).resolve().parents[1] / "ui/shared/contracts/record/product.validate.js"


def _product_schema() -> dict[str, Any]:
    return json.loads(files("benchhand_contracts").joinpath("schemas/record/product.schema.json").read_text())


def _product_without_storage() -> dict[str, Any]:
    product = copy.deepcopy(_product_schema()["examples"][0])
    assert "storage" not in product
    return product


def _with_storage(**storage: Any) -> dict[str, Any]:
    return {**_product_without_storage(), "storage": storage}


def test_a_product_record_without_the_storage_block_is_valid() -> None:
    assert violations(PRODUCT_ID, _product_without_storage()) == []


@pytest.mark.parametrize("choice", ["ignored", "lfs", "git"])
def test_a_product_records_its_sealed_binaries_choice_and_main_line(choice: str) -> None:
    product = _with_storage(sealed_binaries=choice, main_line="main")
    assert violations(PRODUCT_ID, product) == []
    storage = BenchhandProductRecordHwProductYaml.model_validate(product).storage
    assert storage is not None
    assert (storage.sealed_binaries, storage.main_line) == (SealedBinaries(choice), "main")


def test_the_prototype_results_in_git_stays_beside_the_new_fields() -> None:
    product = _with_storage(results_in_git=True, sealed_binaries="git", main_line="trunk")
    assert violations(PRODUCT_ID, product) == []


def test_a_sealed_binaries_choice_outside_ignored_lfs_and_git_is_refused() -> None:
    found = violations(PRODUCT_ID, _with_storage(sealed_binaries="other"))
    assert [violation.pointer for violation in found] == ["/storage/sealed_binaries"]


def test_an_empty_main_line_is_refused() -> None:
    found = violations(PRODUCT_ID, _with_storage(main_line=""))
    assert [violation.pointer for violation in found] == ["/storage/main_line"]


@pytest.mark.parametrize(
    "branch",
    ["main", "feature/x", "release/1.2/rc.1", "a./b", "@", "a{b", "wip@home", "résumé", "HEAD/x", "a.locked"],
)
def test_a_git_branch_name_is_a_main_line(branch: str) -> None:
    assert violations(PRODUCT_ID, _with_storage(main_line=branch)) == []


# Each is refused by `git check-ref-format --branch`.
@pytest.mark.parametrize(
    "branch",
    [
        "release candidate",
        "a..b",
        "-x",
        "/main",
        "main/",
        "feature//x",
        ".hidden",
        "feature/.x",
        "main.",
        "a@{b",
        "tab\there",
        "del\x7f",
        "HEAD",
        "a.lock/b",
        *(f"a{character}b" for character in "~^:?*[\\"),
    ],
)
def test_a_main_line_git_refuses_as_a_branch_name_is_refused(branch: str) -> None:
    found = violations(PRODUCT_ID, _with_storage(main_line=branch))
    assert {violation.pointer for violation in found} == {"/storage/main_line"}


def test_the_generated_model_refuses_a_main_line_that_is_not_a_branch_name() -> None:
    with pytest.raises(ValidationError, match="main_line"):
        BenchhandProductRecordHwProductYaml.model_validate(_with_storage(main_line="a..b"))


# Python's re.search, which the jsonschema library uses for `pattern`, lets `$` match before a final newline.
def test_the_python_jsonschema_library_refuses_a_main_line_with_a_trailing_newline() -> None:
    main_line = _product_schema()["properties"]["storage"]["properties"]["main_line"]
    assert not Draft202012Validator(main_line).is_valid("main\n")


def test_the_published_schema_refuses_a_main_line_with_a_trailing_newline() -> None:
    found = violations(PRODUCT_ID, _with_storage(main_line="main\n"))
    assert {violation.pointer for violation in found} == {"/storage/main_line"}


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_the_ajv_validator_refuses_a_main_line_with_a_trailing_newline() -> None:
    instances = [_with_storage(main_line="main"), _with_storage(main_line="main\n")]
    script = (
        f"const {{ validate }} = await import({json.dumps(PRODUCT_VALIDATOR.as_uri())});\n"
        f"console.log(JSON.stringify({json.dumps(instances)}.map((instance) => validate(instance))));\n"
    )
    run = subprocess.run(
        ["node", "--input-type=module", "-e", script], capture_output=True, text=True, check=True
    )
    assert json.loads(run.stdout) == [True, False]
