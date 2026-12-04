# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The finding helpers: each builds a schema-checked ``Finding``; absent optional fields stay absent."""

from __future__ import annotations

import pytest
from benchhand_contracts import ContractRefusal
from benchhand_contracts.models.common.finding_schema import FindingArgument
from benchhand_core.record.finding import Severity, argument, error, info, warning

PATH_HELPERS = [(error, Severity.error), (warning, Severity.warning), (info, Severity.info)]


@pytest.mark.parametrize(("helper", "severity"), PATH_HELPERS)
def test_line_and_column_are_carried_when_given(helper, severity):
    finding = helper("x.code", "hw/bom.csv", "msg", line=3, column=7)
    assert (finding.severity, finding.line, finding.column) == (severity, 3, 7)
    assert finding.model_dump(mode="json", exclude_none=True)["column"] == 7


@pytest.mark.parametrize(("helper", "severity"), PATH_HELPERS)
def test_line_and_column_are_absent_when_not_given(helper, severity):
    finding = helper("x.code", "hw/bom.csv", "msg", line=None, column=None)
    dumped = finding.model_dump(mode="json", exclude_none=True)
    assert "line" not in dumped
    assert "column" not in dumped
    assert finding.severity == severity


def test_path_only_callers_are_unchanged():
    finding = warning("x.code", "hw/bom.csv", "msg", pointer="/a")
    assert (finding.path, finding.pointer, finding.line, finding.column) == ("hw/bom.csv", "/a", None, None)


@pytest.mark.parametrize("helper", [error, warning, info])
def test_column_without_line_is_refused_by_the_contract(helper):
    with pytest.raises(ContractRefusal):
        helper("x.code", "hw/bom.csv", "msg", column=2)


def test_argument_finding_has_an_argument_and_no_path():
    where = FindingArgument(pointer="/name", schema_path="inputs/tool.schema.json")
    finding = argument("x.code", where, "tool", "msg")
    assert finding.argument == where
    assert finding.path is None
    assert finding.severity == Severity.error
    assert finding.subject == "tool"
    assert finding.action is None


def test_argument_finding_takes_an_action():
    where = FindingArgument(pointer="", schema_path="s")
    finding = argument("x.code", where, "tool", "msg", action="Fix it.")
    assert (finding.severity, finding.action) == (Severity.error, "Fix it.")
