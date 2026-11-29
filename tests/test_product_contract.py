# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""record/product.schema.json's storage block: the sealed-binaries choice (spec 003 FR-028) and the main line
(FR-023, lead decision 003-Q2)."""

from __future__ import annotations

import copy
import json
from importlib.resources import files
from typing import Any

import pytest
from benchhand_contracts import violations
from benchhand_contracts.models.record.product_schema import (
    BenchhandProductRecordHwProductYaml,
    SealedBinaries,
)

PRODUCT_ID = "https://benchhand.github.io/benchhand/contracts/record/product.schema.json"


def _product_without_storage() -> dict[str, Any]:
    schema = json.loads(
        files("benchhand_contracts").joinpath("schemas/record/product.schema.json").read_text()
    )
    product = copy.deepcopy(schema["examples"][0])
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
