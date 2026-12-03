# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""A test stand-in for the CI-compiled rules bundle: evaluates restricted cel-policy rule lists and their merge.

Phase 2 evaluates the one checked expression that the pinned cel-go tool writes for each rule list before load
(ADR-0020). Until then this helper runs the same flat first-match semantics itself on cel-expr-python, which
has no policy API: the conditions in order, then the output of the first that holds. A condition must give a CEL
bool, and a condition or output that doesn't, an evaluation error included, fails the test. Every activation variable
is declared dyn, so a test that uses it proves the values a list gives, not that its expressions type-check.
Phase 2 replaces the dyn variables with the environment generated from the contracts.

The merge of a kind's contributed lists with the flow's own is the engine's, in `benchhand_core.flow.merge`, and its
tests are `packages/benchhand-core/tests/flow/test_merge.py`: this helper has no merge, so no test checks a stand-in
merge against itself.
"""

from __future__ import annotations

from typing import Any

from cel_expr_python import cel

# The value a list of a fall-through kind gives when none of its own choices apply, so the next list is
# evaluated. rigor has none: every rigor list is evaluated.
NO_MATCH: dict[str, Any] = {"checks_by_iteration": [], "dispatch": "unknown", "fidelity": "none"}


def _env(data: dict[str, Any]) -> cel.Env:
    return cel.NewEnv(variables=dict.fromkeys(data, cel.Type.DYN))


def holds(expression: str, data: dict[str, Any]) -> bool:
    """Whether a condition holds. A value other than a CEL bool, an evaluation error included, fails the test."""
    value = _env(data).compile(expression).eval(data=data)
    assert value.type() == cel.Type.BOOL, f"{expression!r} gives {value.type()} {value.value()!r}, not a bool"
    return bool(value.value())


def _first_choice(rule_list: dict[str, Any], data: dict[str, Any]) -> dict[str, Any]:
    for choice in rule_list["rule"]["match"]:
        if "condition" not in choice or holds(choice["condition"], data):
            return choice
    raise AssertionError("no choice matched: the last choice of a rule list must be unconditional")


def first_match(rule_list: dict[str, Any], data: dict[str, Any]) -> Any:
    choice = _first_choice(rule_list, data)
    output = _env(data).compile(choice["output"]).eval(data=data)
    assert output.type() != cel.Type.ERROR, f"{choice['output']!r} fails: {output.value()}"
    return output.plain_value()


def explanation(rule_list: dict[str, Any], data: dict[str, Any]) -> str | None:
    """The explanation of the choice that gives the output, or None for a list without explanations.

    The pinned cel-go tool compiles a list's explanations as a second checked expression (ADR-0020). Every choice has
    one or none does, so that expression takes the same choice as the output's. An explanation must give a CEL
    string, which cel-go doesn't check and the schema can't: anything else, an evaluation error included, fails.
    """
    choice = _first_choice(rule_list, data)
    if "explanation" not in choice:
        return None
    value = _env(data).compile(choice["explanation"]).eval(data=data)
    assert value.type() == cel.Type.STRING, (
        f"{choice['explanation']!r} gives {value.type()} {value.value()!r}, not a string"
    )
    return str(value.value())
