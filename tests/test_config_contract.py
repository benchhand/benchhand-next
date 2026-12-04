# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The config/benchhand contract, the shape of benchhand.toml (spec 009, plan Contracts 1; FR-062)."""

from __future__ import annotations

import tomllib

import pytest
from benchhand_contracts import violations
from benchhand_contracts.models.config.benchhand_schema import BenchhandConfig
from pydantic import ValidationError

CONFIG_ID = "https://benchhand.github.io/benchhand/contracts/config/benchhand.schema.json"


def test_an_empty_config_is_valid() -> None:
    assert violations(CONFIG_ID, {}) == []
    BenchhandConfig.model_validate({})


@pytest.mark.parametrize("key", ["audits", "container"])
def test_an_unknown_top_level_key_is_refused(key: str) -> None:
    found = violations(CONFIG_ID, {key: {}})
    assert [violation.pointer for violation in found] == [""]
    assert key in str(found[0])
    with pytest.raises(ValidationError, match=key):
        BenchhandConfig.model_validate({key: {}})


SPEC_009_TABLES = """\
[doctor]
probe_timeout_s = 10
probe_max_output_bytes = 32768

[setup]
download_timeout_s = 3600
download_max_bytes = 1073741824
extract_max_bytes = 4294967296
extract_max_entries = 100000

[rules]
max_walk_entries = 5000
max_walk_depth = 16
max_lists = 64
"""


def test_the_doctor_setup_and_rules_tables_are_valid() -> None:
    instance = tomllib.loads(SPEC_009_TABLES)

    assert violations(CONFIG_ID, instance) == []
    config = BenchhandConfig.model_validate(instance)
    assert config.doctor is not None and config.setup is not None and config.rules is not None
    assert (config.doctor.probe_timeout_s, config.setup.extract_max_bytes, config.rules.max_lists) == (
        10,
        4294967296,
        64,
    )


def test_a_missing_field_takes_its_owner_default() -> None:
    config = BenchhandConfig.model_validate({"doctor": {}, "setup": {}, "rules": {}})

    assert config.doctor is not None and config.setup is not None and config.rules is not None
    assert (config.doctor.probe_timeout_s, config.setup.download_max_bytes, config.rules.max_walk_depth) == (
        5,
        2147483648,
        32,
    )


@pytest.mark.parametrize("table", ["doctor", "setup", "rules"])
def test_an_unknown_key_in_each_table_is_refused(table: str) -> None:
    instance = tomllib.loads(SPEC_009_TABLES)
    instance[table]["max_widgets"] = 1

    found = violations(CONFIG_ID, instance)
    assert [violation.pointer for violation in found] == [f"/{table}"]
    assert "max_widgets" in str(found[0])
    with pytest.raises(ValidationError, match="max_widgets"):
        BenchhandConfig.model_validate(instance)


@pytest.mark.parametrize(
    "pointer", ["/doctor/probe_max_output_bytes", "/setup/extract_max_entries", "/rules/max_walk_depth"]
)
def test_a_value_under_its_minimum_is_refused(pointer: str) -> None:
    instance = tomllib.loads(SPEC_009_TABLES)
    _, table, key = pointer.split("/")
    instance[table][key] = 0

    assert [violation.pointer for violation in violations(CONFIG_ID, instance)] == [pointer]
