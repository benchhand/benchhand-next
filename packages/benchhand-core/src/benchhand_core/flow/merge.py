# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The merge of each rule-list kind's lists, and of each gate step's requirements (spec 001, FR-022, FR-031,
FR-035, FR-036; docs/contract/policy.md, "Provider contributions").

A kind's lists run in one fixed order: each policy provider's contributed list in ascending provider name, then
the flow's own list, whose result is final. The caller passes each list as an evaluator, and the merge runs each
one only when it reaches it, so the order is the merge's. Spec 002's host evaluates each list and gives its result
(002, FR-030). A failed evaluation has no value and carries `cel.eval.unknown`, and a dispatch `"unknown"` carries
`cel.dispatch.unknown`. The merge decides what falls through:

- for `checks_by_iteration`, `dispatch` and `fidelity`, a contributed list that gives its kind's no-match value
  (`[]`, `"unknown"`, `"none"`) with no finding passes to the next list, as does a dispatch `"unknown"` whose only
  finding is the host's `cel.dispatch.unknown`. The first other result decides, and no later list runs; the flow's
  own list runs only when every contribution passed (FR-035);
- a result that carries any other finding, a failed evaluation included, is never a no-match: it stops the
  merge, and the result is UNKNOWN with its finding, whatever value it holds;
- `rigor` runs every list, and is the union of every list's messages, each once, in the order first given, so no
  list waives a message (FR-031);
- a merged fidelity outside `F0` to `F3`, a dispatch handler id that no handler has, and a `"none"` from the
  flow's own fidelity list are UNKNOWN with a finding, never a pass (FR-022).

A finding names the kind, the list that gave the result and the domain the value missed. It never quotes the value,
a reserved one included: a list can compute a value from the record or hold it as a CEL literal (FR-022, FR-064).
Every finding the merge returns is a copy, so a caller's later change to an input finding doesn't reach it.

These types cross no process boundary, so ADR-0017 doesn't apply to them.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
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
    "HOST_DISPATCH_UNKNOWN",
    "NO_MATCH",
    "NO_VALUE",
    "OUTPUT_TYPE",
    "Evaluate",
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

# STUB(bhn-jyf5): spec 002's host defines this code with its rule-list evaluation (002 data-model, "Finding codes").
HOST_DISPATCH_UNKNOWN = "cel.dispatch.unknown"
"""The host's finding on a dispatch list that gave `"unknown"`: a no-match, the one finding that falls through."""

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


Evaluate = Callable[[], ListResult]
"""One list's evaluation, which the merge runs only when it reaches that list."""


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


def _copy(finding: Finding | None) -> Finding | None:
    return None if finding is None else finding.model_copy(deep=True)


def _failure(kind: RuleListKind, result: ListResult) -> Finding | None:
    """The finding that makes `result` a failure: any it carries, except the host's no-match finding on a dispatch
    `"unknown"` (spec 002, FR-030). A failure is UNKNOWN whatever value it holds, and never falls through."""
    unknown = result.unknown
    if unknown is None:
        return None
    dispatch_no_match = kind is RuleListKind.dispatch and _no_match(kind, result.value)
    return None if dispatch_no_match and unknown.code == HOST_DISPATCH_UNKNOWN else unknown


def _passes(kind: RuleListKind, result: ListResult) -> bool:
    """Whether a contributed result passes to the next list: its kind's no-match value, and no failure."""
    return _no_match(kind, result.value) and _failure(kind, result) is None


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
    domain = ", ".join(FIDELITIES)
    if value == NO_MATCH[kind]:
        message = (
            f"{_list_name(kind, origin)} gave the reserved no-match value, which only a contributed list may "
            f"give; a fidelity is one of {domain}, so it is UNKNOWN"
        )
        return Merged(kind, None, origin, _finding(FIDELITY_NONE, kind, message))
    message = f"{_list_name(kind, origin)} gave a fidelity that isn't one of {domain}, so it is UNKNOWN"
    return Merged(kind, None, origin, _finding(FIDELITY_OUT_OF_RANGE, kind, message))


def _dispatch(value: str, origin: str | None, unknown: Finding | None, handlers: frozenset[str]) -> Merged:
    kind = RuleListKind.dispatch
    if value == NO_MATCH[kind]:
        message = (
            f"{_list_name(kind, origin)} names no handler for this obligation, so its coverage is UNKNOWN"
        )
        return Merged(kind, value, origin, unknown or _finding(DISPATCH_UNKNOWN, kind, message))
    if value in handlers:
        return Merged(kind, value, origin, None)
    message = f"{_list_name(kind, origin)} gave a dispatch handler id that no handler has, so it is UNKNOWN"
    return Merged(kind, None, origin, _finding(DISPATCH_NO_HANDLER, kind, message))


def _result(kind: RuleListKind, origin: str | None, result: ListResult, handlers: frozenset[str]) -> Merged:
    """The merged result a list gives, once it is the one that decides: a failure first, whatever its value, then
    the value checked against its kind's domain."""
    failure = _failure(kind, result)
    if failure is not None:
        return Merged(kind, None, origin, failure)
    value = result.value
    if value is None:
        return Merged(kind, None, origin, _failed(kind, origin, result))
    if kind is RuleListKind.dispatch and isinstance(value, str):
        return _dispatch(value, origin, result.unknown, handlers)
    if kind is RuleListKind.fidelity and isinstance(value, str):
        return _fidelity(value, origin)
    checks = _strings(value)
    if kind is RuleListKind.checks_by_iteration and checks is not None:
        return Merged(kind, checks, origin, None)
    return _wrong_type(kind, origin)


def _rigor(ordered: Sequence[tuple[str | None, Evaluate]]) -> Merged:
    kind = RuleListKind.rigor
    messages: dict[str, None] = {}
    unknown: Finding | None = None
    for origin, evaluate in ordered:
        result = evaluate()
        given = _strings(result.value)
        if given is None or result.unknown is not None:
            unknown = unknown or _failed(kind, origin, result)
            continue
        messages.update(dict.fromkeys(given))
    return Merged(kind, tuple(messages), None, unknown)


def _first_decisive(
    kind: RuleListKind, ordered: Sequence[tuple[str, Evaluate]], flow: Evaluate, handlers: frozenset[str]
) -> Merged:
    for origin, evaluate in ordered:
        result = evaluate()
        if not _passes(kind, result):
            return _result(kind, origin, result, handlers)
    return _result(kind, None, flow(), handlers)


def merge_rule_lists(
    kind: RuleListKind,
    contributed: Mapping[str, Evaluate],
    flow: Evaluate,
    *,
    handlers: frozenset[str] = frozenset(),
) -> Merged:
    """The merged result of `kind`. `contributed` holds each provider's list as an evaluator, keyed by provider
    name, and `flow` the flow's own list. The merge runs them in ascending provider name, then the flow's list,
    whose result is final (FR-035). For a fall-through kind it stops at the first result that doesn't pass, so no
    later list runs; rigor runs every list (FR-031). `handlers` are the dispatch handler ids that exist (FR-022)."""
    ordered = [(name, contributed[name]) for name in sorted(contributed)]
    if kind is RuleListKind.rigor:
        merged = _rigor([*ordered, (None, flow)])
    else:
        merged = _first_decisive(kind, ordered, flow, handlers)
    return replace(merged, unknown=_copy(merged.unknown))


@dataclass(frozen=True)
class GateRequirement:
    """One requirement of a gate step. `provider` is the policy provider that contributed it, None for flow.yaml's
    own. `pointer` is its JSON pointer in flow.yaml or in the provider's contribution file. `program` is the checked
    program the loader gave it (FR-004), which its evaluation runs: a requirement is never evaluated from its text."""

    provider: str | None
    pointer: str
    expression: str
    program: object = field(compare=False, repr=False)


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
        requirements = []
        for position, expression in enumerate(expressions):
            at = json_pointer("gates", index, "requires", step, position)
            requirements.append(GateRequirement(None, at, expression.root, loaded.program(at)))
        return requirements
    raise KeyError(gate)


def gate_requirements(loaded: LoadedFlow, gate: str, step: str) -> tuple[GateRequirement, ...]:
    """The requirements of `step` of `gate`, in the order they are checked: flow.yaml's own, then each
    contribution's, in ascending provider name (FR-036), each with its checked program. A gate the flow doesn't
    declare, or a step it lacks, is a KeyError: the loader refused any contribution for one (FR-006). So is a
    requirement with no checked program, before any requirement is evaluated (fail closed)."""
    requirements = _flow_requirements(loaded, gate, step)
    for contribution in loaded.contributions:
        contributed = (contribution.contribution.gates or {}).get(gate)
        expressions = None if contributed is None else getattr(contributed, step)
        for position, expression in enumerate(expressions or ()):
            at = json_pointer("gates", gate, step, position)
            requirements.append(
                GateRequirement(contribution.provider, at, expression.root, contribution.program(at))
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
            unknown.append(_copy(result.unknown) or _requirement_unknown(gate, requirement))
        elif not result.value:
            unmet.append(requirement)
    return GateStepCheck(tuple(unmet), tuple(unknown))


def _requirement_unknown(gate: str, requirement: GateRequirement) -> Finding:
    """The finding of a requirement that gave no true or false and carries no finding of its own (fail closed).
    It is grouped by its gate id as subject, and names where the requirement comes from."""
    origin = "flow.yaml" if requirement.provider is None else f"provider {requirement.provider}"
    message = f"a gate requirement of {origin} gave no true or false, so it is UNKNOWN"
    return Finding(code=NO_VALUE, severity=Severity.error, subject=gate, message=message)
