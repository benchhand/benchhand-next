# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""benchhand_contracts.Finding refuses a finding that breaks a rule of common/finding.schema.json that the
generated model drops: path with argument or host_path, no location and no subject, a pointer, line or column
without what it needs, and a root without path or with a name that isn't one plain segment."""

from __future__ import annotations

from typing import Any

import pytest
from benchhand_contracts import ContractRefusal, Finding
from benchhand_contracts.models.common.finding_schema import BenchhandFinding, Severity
from pydantic import ValidationError

BASE = {"code": "record.schema", "severity": "error", "message": "bad value"}
ARGUMENT = {
    "pointer": "/PN",
    "schema_path": "https://benchhand.github.io/benchhand/contracts/x.schema.json#/a",
}
PROVIDER = {"kind": "provider", "name": "example-policy"}

DROPPED_RULES: dict[str, dict[str, Any]] = {
    "path with argument": BASE | {"path": "hw/product.yaml", "argument": ARGUMENT},
    "path with host_path": BASE | {"path": "hw/product.yaml", "host_path": "~/x.toml"},
    "no path, no argument, no subject": BASE,
    "host_path with no subject": BASE | {"host_path": "~/x.toml"},
    "pointer without path": BASE | {"subject": "LMP-0001", "pointer": "/PN"},
    "line without path": BASE | {"subject": "LMP-0001", "line": 3},
    "column without line": BASE | {"path": "hw/product.yaml", "column": 2},
    "root without path": BASE | {"subject": "policy", "root": PROVIDER},
    "root with host_path": BASE | {"subject": "policy", "root": PROVIDER, "host_path": "~/x.toml"},
    "root with argument": BASE | {"root": PROVIDER, "argument": ARGUMENT},
    "root name ..": BASE | {"path": "rules.yaml", "root": {"kind": "provider", "name": ".."}},
    "root name with a drive letter": BASE | {"path": "rules.yaml", "root": {"kind": "package", "name": "C:"}},
}

ACCEPTED: dict[str, dict[str, Any]] = {
    "host_path with line and column": BASE
    | {"host_path": "~/b.toml", "subject": "b.toml", "line": 2, "column": 1},
    "rooted path with line": BASE
    | {"root": PROVIDER, "path": "rules/dispatch.yaml", "line": 3, "pointer": "/a"},
    "package root": BASE | {"root": {"kind": "package", "name": "benchhand-core"}, "path": "flows/a.yaml"},
}


@pytest.mark.parametrize("case", ACCEPTED.keys())
def test_a_finding_that_meets_the_1_3_0_rules_builds(case: str) -> None:
    finding = Finding.model_validate(ACCEPTED[case])
    assert finding.model_dump(mode="json", exclude_unset=True) == ACCEPTED[case]


@pytest.mark.parametrize("name", ["a/b", "a\\b", "~sjors", ""])
def test_a_root_name_that_is_no_plain_segment_is_refused_by_the_generated_model_too(name: str) -> None:
    with pytest.raises(ValidationError):
        BenchhandFinding.model_validate(
            BASE | {"path": "rules.yaml", "root": {"kind": "provider", "name": name}}
        )
    with pytest.raises((ContractRefusal, ValidationError)):
        Finding.model_validate(BASE | {"path": "rules.yaml", "root": {"kind": "provider", "name": name}})


@pytest.mark.parametrize("case", DROPPED_RULES.keys())
def test_building_a_finding_that_breaks_a_schema_only_rule_is_refused(case: str) -> None:
    # The generated model alone accepts it: datamodel-codegen drops not, if/then and dependentRequired.
    BenchhandFinding.model_validate(DROPPED_RULES[case])
    with pytest.raises(ContractRefusal, match="finding.schema.json"):
        Finding.model_validate(DROPPED_RULES[case])


def test_a_keyword_built_finding_that_breaks_a_rule_is_refused() -> None:
    with pytest.raises(ContractRefusal):
        Finding(code="chain.dispatch.unknown_tool", severity=Severity.error, message="no such tool")


def test_a_finding_that_matches_the_schema_builds() -> None:
    finding = Finding.model_validate(BASE | {"path": "hw/product.yaml", "line": 2, "column": 1})
    assert finding.model_dump(mode="json", exclude_unset=True) == BASE | {
        "path": "hw/product.yaml",
        "line": 2,
        "column": 1,
    }


def test_a_field_given_as_none_is_refused_and_one_left_out_is_not() -> None:
    # The contract has no null: a field given as None is not a field left out.
    BenchhandFinding.model_validate(BASE | {"path": "hw/product.yaml", "argument": None})
    with pytest.raises(ContractRefusal, match="finding.schema.json"):
        Finding.model_validate(BASE | {"path": "hw/product.yaml", "argument": None})
    with pytest.raises(ContractRefusal, match="finding.schema.json"):
        Finding(
            code="record.schema", severity=Severity.error, message="bad value", path="hw/x.yaml", line=None
        )
    Finding(code="record.schema", severity=Severity.error, message="bad value", path="hw/x.yaml")
