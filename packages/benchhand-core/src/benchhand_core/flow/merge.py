# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The merge of each rule-list kind's lists, and of each gate step's requirements (spec 001, FR-022, FR-031,
FR-035, FR-036; docs/contract/policy.md, "Provider contributions").

A kind's lists run in one fixed order: each policy provider's contributed list in ascending provider name, then
the flow's own list, whose result is final. Spec 002's host evaluates each list and gives its result (002, FR-030).
A failed evaluation has no value and carries `cel.eval.unknown`, and a dispatch `"unknown"` carries
`cel.dispatch.unknown`. The merge decides what falls through:

- for `checks_by_iteration`, `dispatch` and `fidelity`, a contributed list that gives its kind's no-match value
  (`[]`, `"unknown"`, `"none"`) passes to the next list, and the first other value is the result;
- a failed evaluation is never a no-match: it stops the merge, and the result is UNKNOWN with its finding;
- `rigor` is the union of every list's messages, each once, in the order first given, so no list waives a
  message (FR-031);
- a merged fidelity outside `F0` to `F3`, a dispatch handler id that no handler has, and a `"none"` from the
  flow's own fidelity list are UNKNOWN with a finding, never a pass (FR-022).

A finding names the kind, the list that gave the result and the domain the value missed. It never quotes the value
itself, which a list can compute from the record or hold as a CEL literal (FR-064). Only a reserved value, `"none"`
or `"unknown"`, which comes from a closed set, is named.

These types cross no process boundary, so ADR-0017 doesn't apply to them.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

from benchhand_contracts import Finding

from benchhand_core.flow.definition import LoadedFlow, RuleListKind
from benchhand_core.record.finding import Severity
from benchhand_core.record.finding import pointer as json_pointer

__all__ = [
    "DISPATCH_NO_HANDLER",
    "DISPATCH_UNKNOWN",
    "FIDELITIES",
    "FIDELITY_NONE",
    "FIDELITY_OUT_OF_RANGE",
    "NO_MATCH",
    "NO_VALUE",
    "OUTPUT_TYPE",
    "GateRequirement",
    "GateStepCheck",
    "ListResult",
    "Merged",
    "check_gate_step",
    "gate_requirements",
    "merge_rule_lists",
]

FIDELITY_OUT_OF_RANGE = "flow.merge.fidelity_out_of_range"
FIDELITY_NONE = "flow.merge.fidelity_none"
DISPATCH_NO_HANDLER = "flow.merge.dispatch_no_handler"
DISPATCH_UNKNOWN = "flow.merge.dispatch_unknown"
OUTPUT_TYPE = "flow.merge.output_type"
NO_VALUE = "flow.merge.no_value"

FIDELITIES = ("F0", "F1", "F2", "F3")
NO_MATCH: Mapping[RuleListKind, str | tuple[str, ...]] = {
    RuleListKind.checks_by_iteration: (),
    RuleListKind.dispatch: "unknown",
    RuleListKind.fidelity: "none",
}
"""The value a list of a fall-through kind gives when none of its own choices apply. rigor has none: every rigor
list is evaluated."""

Value = bool | str | tuple[str, ...] | None


class ListResult(Protocol):
    """What evaluating one rule list or one requirement gives: its value, or no value when the evaluation failed,
    and the unknown finding it carries. Spec 002's host results (`Evaluation`, `RuleListResult`) have this
    shape."""

    @property
    def value(self) -> Value: ...

    @property
    def unknown(self) -> Finding | None: ...


@dataclass(frozen=True)
class Merged:
    """A kind's merged result. `origin` is the provider whose list gave it, None for the flow's own list and for
    rigor, whose result is every list's. `unknown` is set when the result is UNKNOWN, which is never a pass: then a
    fall-through kind's `value` is None, except a final dispatch `"unknown"`, and rigor's `value` holds the
    messages of the lists that did evaluate."""

    kind: RuleListKind
    value: str | tuple[str, ...] | None
    origin: str | None
    unknown: Finding | None


def _list_name(kind: RuleListKind, origin: str | None) -> str:
    if origin is None:
        return f"the flow's own {kind.value} list"
    return f"the {kind.value} list of provider {origin}"


def _finding(code: str, kind: RuleListKind, message: str) -> Finding:
    return Finding(code=code, severity=Severity.error, subject=kind.value, message=message)


def _strings(value: Value) -> tuple[str, ...] | None:
    """`value` as a list of strings, or None when it isn't one."""
    if isinstance(value, tuple | list) and all(isinstance(item, str) for item in value):
        return tuple(value)
    return None


def _no_match(kind: RuleListKind, value: Value) -> bool:
    if kind is RuleListKind.checks_by_iteration:
        return _strings(value) == ()
    return isinstance(value, str) and value == NO_MATCH[kind]


def _failed(kind: RuleListKind, origin: str | None, result: ListResult) -> Finding:
    """The finding of a list that gave no usable value: its own, or one that says so (fail closed)."""
    if result.unknown is not None:
        return result.unknown
    return _finding(NO_VALUE, kind, f"{_list_name(kind, origin)} gave no value, so the result is UNKNOWN")


def _wrong_type(kind: RuleListKind, origin: str | None) -> Merged:
    message = f"{_list_name(kind, origin)} gave a value that isn't its kind's type, so the result is UNKNOWN"
    return Merged(kind, None, origin, _finding(OUTPUT_TYPE, kind, message))


def _fidelity(value: str, origin: str | None) -> Merged:
    kind = RuleListKind.fidelity
    if value in FIDELITIES:
        return Merged(kind, value, origin, None)
    if value == NO_MATCH[kind]:
        message = f'{_list_name(kind, origin)} gave the reserved "none", so the fidelity is UNKNOWN'
        return Merged(kind, None, origin, _finding(FIDELITY_NONE, kind, message))
    message = f"{_list_name(kind, origin)} gave a fidelity that isn't one of {', '.join(FIDELITIES)}, so it is UNKNOWN"
    return Merged(kind, None, origin, _finding(FIDELITY_OUT_OF_RANGE, kind, message))


def _dispatch(value: str, origin: str | None, unknown: Finding | None, handlers: frozenset[str]) -> Merged:
    kind = RuleListKind.dispatch
    if value == NO_MATCH[kind]:
        message = (
            f'{_list_name(kind, origin)} gave "unknown": no handler covers it, so its coverage is UNKNOWN'
        )
        return Merged(kind, value, origin, unknown or _finding(DISPATCH_UNKNOWN, kind, message))
    if value in handlers:
        return Merged(kind, value, origin, None)
    message = f"{_list_name(kind, origin)} gave a dispatch handler id that no handler has, so it is UNKNOWN"
    return Merged(kind, None, origin, _finding(DISPATCH_NO_HANDLER, kind, message))


def _result(kind: RuleListKind, origin: str | None, result: ListResult, handlers: frozenset[str]) -> Merged:
    """The merged result a list gives, once it is the one that decides: checked against its kind's domain."""
    value = result.value
    if value is None:
        return Merged(kind, None, origin, _failed(kind, origin, result))
    if kind is RuleListKind.dispatch and isinstance(value, str):
        return _dispatch(value, origin, result.unknown, handlers)
    if result.unknown is not None:
        return Merged(kind, None, origin, result.unknown)
    if kind is RuleListKind.fidelity and isinstance(value, str):
        return _fidelity(value, origin)
    checks = _strings(value)
    if kind is RuleListKind.checks_by_iteration and checks is not None:
        return Merged(kind, checks, origin, None)
    return _wrong_type(kind, origin)


def _rigor(ordered: Sequence[tuple[str | None, ListResult]]) -> Merged:
    kind = RuleListKind.rigor
    messages: dict[str, None] = {}
    unknown: Finding | None = None
    for origin, result in ordered:
        given = _strings(result.value)
        if given is None or result.unknown is not None:
            unknown = unknown or _failed(kind, origin, result)
            continue
        messages.update(dict.fromkeys(given))
    return Merged(kind, tuple(messages), None, unknown)


def merge_rule_lists(
    kind: RuleListKind,
    contributed: Mapping[str, ListResult],
    flow: ListResult,
    *,
    handlers: frozenset[str] = frozenset(),
) -> Merged:
    """The merged result of `kind`: the contributed lists' results, keyed by provider name, run in ascending
    provider name, then the flow's own list's result, which is final (FR-035). `handlers` are the dispatch
    handler ids that exist (FR-022)."""
    ordered: list[tuple[str | None, ListResult]] = [(name, contributed[name]) for name in sorted(contributed)]
    if kind is RuleListKind.rigor:
        return _rigor([*ordered, (None, flow)])
    for origin, result in ordered:
        if result.value is None or not _no_match(kind, result.value):
            return _result(kind, origin, result, handlers)
    return _result(kind, None, flow, handlers)


@dataclass(frozen=True)
class GateRequirement:
    """One requirement of a gate step. `provider` is the policy provider that contributed it, None for flow.yaml's
    own. `pointer` is its JSON pointer in flow.yaml or in the provider's contribution file."""

    provider: str | None
    pointer: str
    expression: str


@dataclass(frozen=True)
class GateStepCheck:
    """What checking a gate step's requirements gives: each requirement that doesn't hold, and the finding of each
    one whose evaluation failed, in the order they were checked. The step holds only when there is neither."""

    unmet: tuple[GateRequirement, ...]
    unknown: tuple[Finding, ...]

    @property
    def held(self) -> bool:
        return not self.unmet and not self.unknown


def _flow_requirements(loaded: LoadedFlow, gate: str, step: str) -> list[GateRequirement]:
    for index, declared in enumerate(loaded.flow.gates):
        if declared.id != gate:
            continue
        expressions = getattr(declared.requires, step, None)
        if expressions is None:
            raise KeyError(step)
        return [
            GateRequirement(None, json_pointer("gates", index, "requires", step, position), expression.root)
            for position, expression in enumerate(expressions)
        ]
    raise KeyError(gate)


def gate_requirements(loaded: LoadedFlow, gate: str, step: str) -> tuple[GateRequirement, ...]:
    """The requirements of `step` of `gate`, in the order they are checked: flow.yaml's own, then each
    contribution's, in ascending provider name (FR-036). A gate the flow doesn't declare, or a step it lacks, is a
    KeyError: the loader refused any contribution for one (FR-006)."""
    requirements = _flow_requirements(loaded, gate, step)
    for contribution in loaded.contributions:
        contributed = (contribution.contribution.gates or {}).get(gate)
        expressions = None if contributed is None else getattr(contributed, step)
        requirements.extend(
            GateRequirement(
                contribution.provider, json_pointer("gates", gate, step, position), expression.root
            )
            for position, expression in enumerate(expressions or ())
        )
    return tuple(requirements)


def check_gate_step(
    loaded: LoadedFlow, gate: str, step: str, evaluate: Callable[[GateRequirement], ListResult]
) -> GateStepCheck:
    """Check every requirement of `step` of `gate` with `evaluate`, in `gate_requirements`' order. A contributed
    requirement must hold as well as the flow's (FR-036). A requirement that gives anything but true or false, a
    failed evaluation included, is UNKNOWN, never a pass."""
    unmet: list[GateRequirement] = []
    unknown: list[Finding] = []
    for requirement in gate_requirements(loaded, gate, step):
        result = evaluate(requirement)
        if result.unknown is not None or not isinstance(result.value, bool):
            unknown.append(result.unknown or _requirement_unknown(gate, requirement))
        elif not result.value:
            unmet.append(requirement)
    return GateStepCheck(tuple(unmet), tuple(unknown))


def _requirement_unknown(gate: str, requirement: GateRequirement) -> Finding:
    """The finding of a requirement that gave no true or false and carries no finding of its own (fail closed).
    It is grouped by its gate id as subject, and names where the requirement comes from."""
    origin = "flow.yaml" if requirement.provider is None else f"provider {requirement.provider}"
    message = f"a gate requirement of {origin} gave no true or false, so it is UNKNOWN"
    return Finding(code=NO_VALUE, severity=Severity.error, subject=gate, message=message)
