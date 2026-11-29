# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The config/benchhand contract, the shape of benchhand.toml (spec 009, plan Contracts 1; FR-062)."""

from __future__ import annotations

import pytest
from benchhand_contracts import violations
from benchhand_contracts.models.config.benchhand_schema import BenchhandConfigurationFileProvisional
from pydantic import ValidationError

CONFIG_ID = "https://benchhand.github.io/benchhand/contracts/config/benchhand.schema.json"


def test_an_empty_config_is_valid() -> None:
    assert violations(CONFIG_ID, {}) == []
    BenchhandConfigurationFileProvisional.model_validate({})


@pytest.mark.parametrize("key", ["audits", "container"])
def test_an_unknown_top_level_key_is_refused(key: str) -> None:
    found = violations(CONFIG_ID, {key: {}})
    assert [violation.pointer for violation in found] == [""]
    assert key in str(found[0])
    with pytest.raises(ValidationError, match=key):
        BenchhandConfigurationFileProvisional.model_validate({key: {}})
