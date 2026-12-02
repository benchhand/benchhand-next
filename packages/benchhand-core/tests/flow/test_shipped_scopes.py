# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The shipped flow profiles and the prototype's rule lists check against spec 002's real flow and rule-list
scopes (spec 002, FR-001, FR-002, plan B7): each expression through ``CelHost.check``, so a read of a field the
scope doesn't declare, or an expression of the wrong output type, fails here."""

from __future__ import annotations

from importlib.resources import files
from pathlib import Path
from typing import Any

import pytest
import yaml
from benchhand_contracts.models.cel.scope_schema import ScopeSlot
from benchhand_core.cel import CelHost
from benchhand_core.cel.host import SLOT_OUTPUT_TYPES
from benchhand_core.flow.expressions import standalone_expressions
from benchhand_core.flow.loader import FLOW_SCHEMA, SLOTS

REPO_ROOT = Path(__file__).resolve().parents[4]
SHIPPED = files("benchhand_core.flow") / "data"
PROFILES = ("flow.yaml", "hybrid.yaml")
PROTOTYPE = REPO_ROOT / "tests" / "fixtures" / "flow" / "prototype-412b5d9"
SCOPES = {
    ScopeSlot.gate_requirement: "flow.gate",
    ScopeSlot.edge_guard: "flow.edge",
    ScopeSlot.void_scope: "flow.void_scope",
    ScopeSlot.stage_check: "flow.stage_check",
    ScopeSlot.checks_by_iteration: "rule_list.checks_by_iteration",
    ScopeSlot.dispatch: "rule_list.dispatch",
    ScopeSlot.fidelity: "rule_list.fidelity",
    ScopeSlot.rigor: "rule_list.rigor",
}
RULE_LISTS = {
    "checks-by-iteration.celpolicy": ScopeSlot.checks_by_iteration,
    "dispatch.celpolicy": ScopeSlot.dispatch,
    "fidelity.celpolicy": ScopeSlot.fidelity,
    "rigor.celpolicy": ScopeSlot.rigor,
}


@pytest.fixture(scope="module")
def host() -> CelHost:
    return CelHost(SCOPES)


def _standalone(profile: str) -> list[tuple[str, ScopeSlot, str]]:
    data = yaml.safe_load((SHIPPED / profile).read_text(encoding="utf-8"))
    found = [
        (item.pointer, SLOTS[item.pointer.split("/")[1]], item.text)
        for item in standalone_expressions(FLOW_SCHEMA, data)
    ]
    # The approval-scope selector has no scope yet, and the loader leaves it unchecked.
    return [entry for entry in found if entry[1] is not ScopeSlot.approval_scope_selector]


@pytest.mark.parametrize("profile", PROFILES)
def test_every_standalone_expression_of_a_shipped_profile_checks_as_bool_against_its_slots_scope(
    host: CelHost, profile: str
) -> None:
    expressions = _standalone(profile)
    assert {slot for _, slot, _ in expressions} == {
        ScopeSlot.gate_requirement,
        ScopeSlot.edge_guard,
        ScopeSlot.void_scope,
        ScopeSlot.stage_check,
    }
    failed = {}
    for pointer, slot, text in expressions:
        result = host.check(slot, text)
        if result.issues or result.output_type != "bool":
            failed[pointer] = (result.output_type, [issue.message for issue in result.issues])
    assert failed == {}


@pytest.mark.parametrize("rule_list", RULE_LISTS)
def test_every_condition_and_output_of_a_prototype_rule_list_checks_against_its_kinds_scope(
    host: CelHost, rule_list: str
) -> None:
    slot = RULE_LISTS[rule_list]
    document = yaml.safe_load((PROTOTYPE / rule_list).read_text(encoding="utf-8"))
    matches: list[dict[str, Any]] = document["rule"]["match"]
    assert matches
    failed = {}
    for index, match in enumerate(matches):
        if "condition" in match:
            condition = host.check(slot, f"({match['condition']}) ? {_empty(slot)} : {_empty(slot)}")
            if condition.issues:
                failed[f"{index}/condition"] = [issue.message for issue in condition.issues]
        # Beside a typed empty value, as in the compiled chain of matches, an empty list literal takes the slot's
        # element type, and an output of another type fails.
        output = host.check(slot, f"true ? ({match['output']}) : {_empty(slot)}")
        if output.issues or output.output_type != SLOT_OUTPUT_TYPES[slot]:
            failed[f"{index}/output"] = (output.output_type, [issue.message for issue in output.issues])
    assert failed == {}


def _empty(slot: ScopeSlot) -> str:
    """An empty value of ``slot``'s output type, the other branch of each ternary the test checks."""
    return "''" if SLOT_OUTPUT_TYPES[slot] == "string" else "[''].filter(x, false)"
