# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The merge of a kind's rule lists and of a gate step's requirements (spec 001, US8; FR-022, FR-031, FR-035,
FR-036; spec 002, FR-030).

The flow's lists are the prototype's own, and the contributions are lists written for these tests. Every
contributed condition reads the activation, as the policy compiler refuses a literal false and a literally true
choice before the last one. Each list is evaluated by `_evaluate`, a first-match stand-in for spec 002's
`evaluate_rule_list` (bead `bhn-jyf5`) that gives the host's `Evaluation`; the tests assert on the merge only.
"""

from __future__ import annotations

from typing import Any, NamedTuple

import pytest
import yaml
from benchhand_contracts import Finding
from benchhand_core.cel import Evaluation
from benchhand_core.cel.findings import EVAL_UNKNOWN, eval_finding
from benchhand_core.flow.definition import Contribution, Flow, LoadedFlow, PolicyContribution, RuleListKind
from benchhand_core.flow.merge import (
    DISPATCH_NO_HANDLER,
    DISPATCH_UNKNOWN,
    FIDELITY_NONE,
    FIDELITY_OUT_OF_RANGE,
    NO_VALUE,
    OUTPUT_TYPE,
    GateRequirement,
    Merged,
    check_gate_step,
    gate_requirements,
    merge_rule_lists,
)
from benchhand_core.record.finding import Severity
from cel_expr_python import cel

from .conftest import PROTOTYPE_FLOW

# STUB(bhn-jyf5): the code spec 002's host gives a dispatch "unknown" (002, FR-030).
CEL_DISPATCH_UNKNOWN = "cel.dispatch.unknown"


def _value(value: object) -> bool | str | tuple[str, ...]:
    if isinstance(value, list):
        return tuple(str(item) for item in value)
    assert isinstance(value, bool | str), value
    return value


def _evaluate(rule_list: dict[str, Any], data: dict[str, Any]) -> Evaluation:
    """The first choice whose condition holds, evaluated with every variable dyn, as the host's `Evaluation`: a
    failed condition or output gives no value and `cel.eval.unknown`, and a dispatch "unknown" carries its own
    finding."""
    env = cel.NewEnv(variables=dict.fromkeys(data, cel.Type.DYN))
    for choice in rule_list["rule"]["match"]:
        if "condition" in choice:
            condition = env.compile(choice["condition"]).eval(data=data)
            if condition.type() != cel.Type.BOOL:
                return Evaluation(None, eval_finding(EVAL_UNKNOWN, "test", "the evaluation failed"))
            if not condition.value():
                continue
        output = env.compile(choice["output"]).eval(data=data)
        if output.type() == cel.Type.ERROR:
            return Evaluation(None, eval_finding(EVAL_UNKNOWN, "test", "the evaluation failed"))
        value = _value(output.plain_value())
        if rule_list["name"].endswith("dispatch") and value == "unknown":
            return Evaluation(value, eval_finding(CEL_DISPATCH_UNKNOWN, "rules.dispatch", "no handler"))
        return Evaluation(value, None)
    raise AssertionError("no choice matched: the last choice of a rule list must be unconditional")


def _flow_list(kind: str) -> dict[str, Any]:
    flow = yaml.safe_load((PROTOTYPE_FLOW / "flow.yaml").read_text())
    return yaml.safe_load((PROTOTYPE_FLOW / flow["rules"][kind]["file"]).read_text())


def _contributed(kind: str, condition: str, output: str) -> dict[str, Any]:
    """A contributed list: one conditional choice, then its kind's no-match value."""
    no_match = {"checks_by_iteration": "[]", "dispatch": '"unknown"', "fidelity": '"none"', "rigor": "[]"}[
        kind
    ]
    return {
        "name": f"welding.{kind}",
        "rule": {"match": [{"condition": condition, "output": output}, {"output": no_match}]},
    }


def _merge(
    kind: str,
    contributed: dict[str, dict[str, Any]],
    data: dict[str, Any],
    *,
    flow_list: dict[str, Any] | None = None,
    handlers: frozenset[str] = frozenset(),
) -> Merged:
    """The engine's merge of `kind` on `data`, over the contributed lists by provider name and the flow's list."""
    flow = _flow_list(kind) if flow_list is None else flow_list
    results = {provider: _evaluate(rule_list, data) for provider, rule_list in contributed.items()}
    return merge_rule_lists(RuleListKind(kind), results, _evaluate(flow, data), handlers=handlers)


WELDED = "record.welded_parts.size() > 0"
# The dispatch handler ids that exist in these tests: one of the prototype's, and the welding provider's.
HANDLERS = frozenset({"route.operation_plan", "process.welding.bead"})
STAGE_ORDER = {"entries": {"layout": 4, "detail": 6}}
# A condition that fails to evaluate on every activation below: the map `broken` has no key `absent`.
FAILING = "broken.absent == 1"


class FallThrough(NamedTuple):
    """A contributed choice of a fall-through kind, an activation it matches, and one it doesn't match."""

    condition: str
    output: str
    value: Any
    matching: dict[str, Any]
    missing: dict[str, Any]
    # The flow's own value on `missing`: never the kind's no-match value, so a merge that stopped at the
    # contribution's no-match can't give it.
    flow_value: Any


RELEASE_APPROVED = {"iteration": "release", "gates": {"entries": {"release": {"approved": True}}}}
FALL_THROUGH = {
    "checks_by_iteration": FallThrough(
        WELDED,
        '["weld.bead"]',
        ("weld.bead",),
        {**RELEASE_APPROVED, "record": {"welded_parts": ["PN-0101"]}},
        {**RELEASE_APPROVED, "record": {"welded_parts": []}},
        ("validate", "bom.reconcile", "build_guide", "release.seal"),
    ),
    "dispatch": FallThrough(
        'obligation.family.startsWith("process.welding.")',
        "obligation.family",
        "process.welding.bead",
        {"obligation": {"family": "process.welding.bead"}, "operation": {}},
        {"obligation": {"family": "route.operation_plan"}, "operation": {}},
        "route.operation_plan",
    ),
    "fidelity": FallThrough(
        WELDED,
        '"F3"',
        "F3",
        {"stage": "layout", "stage_order": STAGE_ORDER, "record": {"welded_parts": ["PN-0101"]}},
        {"stage": "layout", "stage_order": STAGE_ORDER, "record": {"welded_parts": []}},
        "F1",
    ),
}
KINDS = sorted(FALL_THROUGH)


@pytest.mark.parametrize("kind", KINDS)
def test_the_flow_runs_its_own_list_of_each_kind(kind: str) -> None:
    case = FALL_THROUGH[kind]
    assert _merge(kind, {}, case.missing, handlers=HANDLERS) == Merged(
        RuleListKind(kind), case.flow_value, None, None
    )


@pytest.mark.parametrize("kind", KINDS)
def test_a_contributed_list_that_does_not_match_gives_its_no_match_value_and_falls_through(kind: str) -> None:
    # Spec 002 FR-030: a contributed dispatch "unknown" carries cel.dispatch.unknown, and still falls through.
    case = FALL_THROUGH[kind]
    contributed = {"welding": _contributed(kind, case.condition, case.output)}
    assert _merge(kind, contributed, case.missing, handlers=HANDLERS) == Merged(
        RuleListKind(kind), case.flow_value, None, None
    )


@pytest.mark.parametrize("kind", KINDS)
def test_a_contributed_list_that_matches_gives_the_value(kind: str) -> None:
    case = FALL_THROUGH[kind]
    contributed = {"welding": _contributed(kind, case.condition, case.output)}
    assert _merge(kind, {}, case.matching, handlers=HANDLERS).value != case.value
    assert _merge(kind, contributed, case.matching, handlers=HANDLERS) == Merged(
        RuleListKind(kind), case.value, "welding", None
    )


@pytest.mark.parametrize("kind", KINDS)
def test_contributions_run_in_ascending_provider_name_before_the_flow(kind: str) -> None:
    case = FALL_THROUGH[kind]
    later = _contributed(kind, case.condition, '["other"]' if kind == "checks_by_iteration" else '"F2"')
    contributed = {"zinc": later, "alpha": _contributed(kind, case.condition, case.output)}
    merged = _merge(kind, contributed, case.matching, handlers=HANDLERS)
    assert (merged.value, merged.origin) == (case.value, "alpha")


@pytest.mark.parametrize("kind", KINDS)
def test_a_failed_contributed_evaluation_never_falls_through_and_is_unknown(kind: str) -> None:
    # Spec 002 FR-030: a failed evaluation is never a no-match, even when the flow's own list would give a value.
    case = FALL_THROUGH[kind]
    contributed = {"welding": _contributed(kind, FAILING, case.output)}
    merged = _merge(kind, contributed, {**case.missing, "broken": {}}, handlers=HANDLERS)
    assert (merged.value, merged.origin) == (None, "welding")
    assert merged.unknown is not None
    assert merged.unknown.code == EVAL_UNKNOWN


@pytest.mark.parametrize("kind", KINDS)
def test_a_failed_evaluation_of_the_flows_own_list_is_unknown(kind: str) -> None:
    flow_list = {"name": kind, "rule": {"match": [{"condition": FAILING, "output": "[]"}, {"output": "[]"}]}}
    merged = _merge(kind, {}, {**FALL_THROUGH[kind].missing, "broken": {}}, flow_list=flow_list)
    assert merged.value is None
    assert merged.unknown is not None
    assert merged.unknown.code == EVAL_UNKNOWN


def test_the_flows_unknown_dispatch_is_final_and_means_unknown_coverage() -> None:
    data = {"obligation": {"family": "process.welding.bead"}, "operation": {}}
    merged = _merge("dispatch", {}, data, handlers=HANDLERS)
    assert (merged.value, merged.origin) == ("unknown", None)
    assert merged.unknown is not None
    assert merged.unknown.code == CEL_DISPATCH_UNKNOWN


def test_an_unknown_dispatch_without_its_own_finding_is_still_unknown() -> None:
    # Fail closed: the merge records UNKNOWN on a final "unknown" whose result carries no finding.
    merged = merge_rule_lists(RuleListKind.dispatch, {}, Evaluation("unknown", None), handlers=HANDLERS)
    assert merged.unknown is not None
    assert merged.unknown.code == DISPATCH_UNKNOWN


def test_the_flows_empty_checks_list_is_final_and_runs_no_check() -> None:
    data = {"iteration": "release", "gates": {"entries": {"release": {"approved": False}}}}
    assert _merge("checks_by_iteration", {}, data) == Merged(RuleListKind.checks_by_iteration, (), None, None)


def _no_value_quoted(finding: Finding, value: str) -> None:
    # FR-064: the value may come from the record or a CEL literal, so the finding never quotes it.
    assert value not in finding.message
    assert value not in (finding.subject or "")


@pytest.mark.parametrize(
    ("kind", "output", "value", "code"),
    [
        pytest.param("fidelity", '"F4"', "F4", FIDELITY_OUT_OF_RANGE, id="fidelity-F4"),
        pytest.param(
            "fidelity",
            'stage + "-fidelity"',
            "layout-fidelity",
            FIDELITY_OUT_OF_RANGE,
            id="fidelity-computed",
        ),
        pytest.param(
            "dispatch",
            '"process.welding.seam"',
            "process.welding.seam",
            DISPATCH_NO_HANDLER,
            id="dispatch-no-such-handler",
        ),
        pytest.param(
            "dispatch",
            'obligation.family + ".v2"',
            "process.welding.bead.v2",
            DISPATCH_NO_HANDLER,
            id="dispatch-computed",
        ),
    ],
)
def test_a_result_outside_its_kinds_domain_is_unknown_never_a_pass(
    kind: str, output: str, value: str, code: str
) -> None:
    # rules.tsp: the slot type is only string, so the merge checks the value and records UNKNOWN with a finding.
    case = FALL_THROUGH[kind]
    contributed = {"welding": _contributed(kind, case.condition, output)}
    merged = _merge(kind, contributed, case.matching, handlers=HANDLERS)
    assert (merged.value, merged.origin) == (None, "welding")
    assert merged.unknown is not None
    assert (merged.unknown.code, merged.unknown.severity) == (code, Severity.error)
    assert "welding" in merged.unknown.message
    _no_value_quoted(merged.unknown, value)


def test_an_out_of_range_fidelity_from_the_flows_own_list_is_unknown() -> None:
    flow_list = {"name": "fidelity", "rule": {"match": [{"output": '"F9"'}]}}
    merged = _merge("fidelity", {}, FALL_THROUGH["fidelity"].missing, flow_list=flow_list)
    assert merged.value is None
    assert merged.unknown is not None
    assert merged.unknown.code == FIDELITY_OUT_OF_RANGE
    _no_value_quoted(merged.unknown, "F9")


def test_a_none_fidelity_from_the_flows_own_list_is_unknown() -> None:
    # The flow loader can refuse only a literal "none"; a computed one is out of the domain when it is evaluated.
    flow_list = {"name": "fidelity", "rule": {"match": [{"output": 'stage == "layout" ? "none" : "F0"'}]}}
    merged = _merge("fidelity", {}, FALL_THROUGH["fidelity"].missing, flow_list=flow_list)
    assert (merged.value, merged.origin) == (None, None)
    assert merged.unknown is not None
    assert merged.unknown.code == FIDELITY_NONE
    assert '"none"' in merged.unknown.message


def test_a_contributed_none_fidelity_falls_through_to_the_flows_stage_fidelity() -> None:
    case = FALL_THROUGH["fidelity"]
    contributed = {"welding": _contributed("fidelity", case.condition, case.output)}
    assert _merge("fidelity", contributed, case.missing) == Merged(RuleListKind.fidelity, "F1", None, None)


@pytest.mark.parametrize(
    ("kind", "value"),
    [
        pytest.param(RuleListKind.fidelity, ("F1",), id="fidelity-list"),
        pytest.param(RuleListKind.checks_by_iteration, "validate", id="checks-string"),
        pytest.param(RuleListKind.dispatch, True, id="dispatch-bool"),
    ],
)
def test_a_value_of_another_type_is_unknown(kind: RuleListKind, value: bool | str | tuple[str, ...]) -> None:
    merged = merge_rule_lists(kind, {"welding": Evaluation(value, None)}, Evaluation(None, None))
    assert (merged.value, merged.origin) == (None, "welding")
    assert merged.unknown is not None
    assert merged.unknown.code == OUTPUT_TYPE


def test_a_result_with_no_value_and_no_finding_is_unknown() -> None:
    merged = merge_rule_lists(RuleListKind.fidelity, {}, Evaluation(None, None))
    assert merged.unknown is not None
    assert merged.unknown.code == NO_VALUE


def test_a_value_that_carries_an_unknown_finding_is_unknown() -> None:
    # Fail closed: only a dispatch "unknown" has a value beside its finding (spec 002, FR-030).
    finding = eval_finding(EVAL_UNKNOWN, "rules.fidelity", "the evaluation failed")
    merged = merge_rule_lists(RuleListKind.fidelity, {}, Evaluation("F1", finding))
    assert (merged.value, merged.unknown) == (None, finding)


def _rigor_activation(rigor: str, *, turns_check_off: bool, welded_parts: list[str]) -> dict[str, Any]:
    profile = [{"turns_check_off": True}] if turns_check_off else []
    return {
        "policy": {"rigor": rigor},
        "record": {"flow": {"profile": profile}, "welded_parts": welded_parts},
    }


REGULATED_OFF_WELDED = _rigor_activation("regulated", turns_check_off=True, welded_parts=["PN-0101"])
FLOW_RIGOR_MESSAGE = "regulated rigor refuses a flow profile that turns a check off"


def test_rigor_gives_the_union_of_every_lists_messages_each_once_in_evaluation_order() -> None:
    # A message two lists give is in the union once, where it first appears.
    contributed = {
        "zinc": _contributed("rigor", WELDED, f'["{FLOW_RIGOR_MESSAGE}", "a weld map is reviewed"]'),
        "alpha": _contributed(
            "rigor",
            'policy.rigor == "regulated"',
            '["every part names its material", "a weld map is reviewed"]',
        ),
    }
    assert _merge("rigor", contributed, REGULATED_OFF_WELDED) == Merged(
        RuleListKind.rigor,
        ("every part names its material", "a weld map is reviewed", FLOW_RIGOR_MESSAGE),
        None,
        None,
    )


def test_a_contribution_cannot_waive_the_flows_rigor_requirements() -> None:
    contributed = {"welding": _contributed("rigor", WELDED, "[]")}
    assert _merge("rigor", contributed, REGULATED_OFF_WELDED).value == (FLOW_RIGOR_MESSAGE,)


def test_rigor_holds_only_when_no_list_gives_a_message() -> None:
    contributed = {"welding": _contributed("rigor", WELDED, '["a weld map is reviewed"]')}
    unwelded = _rigor_activation("standard", turns_check_off=False, welded_parts=[])
    welded = _rigor_activation("standard", turns_check_off=False, welded_parts=["PN-0101"])
    assert _merge("rigor", contributed, unwelded) == Merged(RuleListKind.rigor, (), None, None)
    assert _merge("rigor", contributed, welded).value == ("a weld map is reviewed",)


def test_a_failed_rigor_list_is_unknown_and_keeps_every_other_lists_messages() -> None:
    contributed = {"welding": _contributed("rigor", FAILING, '["a weld map is reviewed"]')}
    merged = _merge("rigor", contributed, {**REGULATED_OFF_WELDED, "broken": {}})
    assert merged.value == (FLOW_RIGOR_MESSAGE,)
    assert merged.unknown is not None
    assert merged.unknown.code == EVAL_UNKNOWN


# A gate's requirements: flow.yaml's own, then each contribution's in ascending provider name (FR-036). The flow
# is the prototype's, whose release gate has one human step with three requirements.
RELEASE = 3
FLOW_RELEASE = ("prev_human_gate.approved", "record.frozen.present", "answer.approved")


def _contribution(provider: str, gates: dict[str, Any]) -> Contribution:
    model = PolicyContribution.model_validate({"gates": gates})
    return Contribution(provider, "1.0.0", "contribution.yaml", model, {})


def _loaded(*contributions: Contribution) -> LoadedFlow:
    flow = Flow.model_validate(yaml.safe_load((PROTOTYPE_FLOW / "flow.yaml").read_text()))
    return LoadedFlow(flow, (), {}, contributions)


WELDING = _contribution("welding", {"release": {"human": ["record.weld_map.present"]}})
ALPHA = _contribution("alpha", {"release": {"human": ["record.alpha.present", "record.beta.present"]}})


def test_a_gates_requirements_are_the_flows_then_each_providers_in_ascending_name() -> None:
    requirements = gate_requirements(_loaded(WELDING, ALPHA), "release", "human")
    assert requirements == (
        *(
            GateRequirement(None, f"/gates/{RELEASE}/requires/human/{index}", text)
            for index, text in enumerate(FLOW_RELEASE)
        ),
        GateRequirement("alpha", "/gates/release/human/0", "record.alpha.present"),
        GateRequirement("alpha", "/gates/release/human/1", "record.beta.present"),
        GateRequirement("welding", "/gates/release/human/0", "record.weld_map.present"),
    )


def test_a_contribution_for_another_gate_adds_no_requirement() -> None:
    other = _contribution("welding", {"intent": {"human": ["record.weld_map.present"]}})
    assert [r.provider for r in gate_requirements(_loaded(other), "release", "human")] == [None] * 3


@pytest.mark.parametrize(("gate", "step"), [("no_such_gate", "human"), ("release", "full")])
def test_a_gate_or_step_the_flow_does_not_declare_is_refused(gate: str, step: str) -> None:
    with pytest.raises(KeyError):
        gate_requirements(_loaded(WELDING), gate, step)


def _answers(values: dict[str, bool | None]) -> Any:
    def evaluate(requirement: GateRequirement) -> Evaluation:
        value = values.get(requirement.expression, True)
        if value is None:
            return Evaluation(None, eval_finding(EVAL_UNKNOWN, "flow.gate", "the evaluation failed"))
        return Evaluation(value, None)

    return evaluate


def test_a_contributed_requirement_holds_as_well_as_the_flows() -> None:
    loaded = _loaded(WELDING)
    assert check_gate_step(loaded, "release", "human", _answers({})).held
    unmet = check_gate_step(loaded, "release", "human", _answers({"record.weld_map.present": False}))
    assert not unmet.held
    assert unmet.unmet == (GateRequirement("welding", "/gates/release/human/0", "record.weld_map.present"),)


def test_unmet_requirements_are_reported_in_check_order() -> None:
    answers = _answers(
        {"record.weld_map.present": False, "record.alpha.present": False, "answer.approved": False}
    )
    check = check_gate_step(_loaded(WELDING, ALPHA), "release", "human", answers)
    assert [(r.provider, r.expression) for r in check.unmet] == [
        (None, "answer.approved"),
        ("alpha", "record.alpha.present"),
        ("welding", "record.weld_map.present"),
    ]


@pytest.mark.parametrize(
    ("answer", "code"),
    [pytest.param(None, EVAL_UNKNOWN, id="failed"), pytest.param("yes", NO_VALUE, id="not-a-bool")],
)
def test_a_requirement_that_gives_no_true_or_false_is_unknown_never_a_pass(
    answer: str | None, code: str
) -> None:
    def evaluate(requirement: GateRequirement) -> Evaluation:
        if requirement.provider is None:
            return Evaluation(True, None)
        if answer is None:
            return Evaluation(None, eval_finding(EVAL_UNKNOWN, "flow.gate", "the evaluation failed"))
        return Evaluation(answer, None)

    check = check_gate_step(_loaded(WELDING), "release", "human", evaluate)
    assert not check.held
    assert check.unmet == ()
    assert [finding.code for finding in check.unknown] == [code]
