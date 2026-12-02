# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Finding routing and bounded escalation (spec 001, FR-070), over the shipped profiles as the flow loader loads
them. The cases are the phase replay's (`tools/replay/phase_replay/replay.py`, `_route` and `_count`, and
`tests/test_phase_replay.py`): the prototype at the reference commit routes no finding."""

from __future__ import annotations

from importlib.resources import files

import pytest
from benchhand_contracts.models.flow.activation_schema import FindingFacts, VersionFindings
from benchhand_contracts.models.flow.flow_schema import FindingRoute
from benchhand_contracts.models.record.common_schema import Outcome, Severity
from benchhand_contracts.models.record.manufacturing_findings_schema import FindingStatus, ProducerBundle
from benchhand_core.flow.definition import Flow
from benchhand_core.flow.limits import FlowLimits
from benchhand_core.flow.loader import load_flow
from benchhand_core.flow.routing import (
    FindingKey,
    FindingObservation,
    VersionObservation,
    count_attempts,
    finding_activity,
    finding_ref,
    route_findings,
)
from pydantic import ValidationError

from .conftest import PROTOTYPE_FLOW, SyntaxOnlyCel, verified_bundles

_SHIPPED = files("benchhand_core.flow") / "data"
_ACCESS = FindingKey("checks/assembly-access", "assembly.access_unknown", "assembly_operation=op-1")
_INPUTS, _CHANGED = "1" * 64, "2" * 64


def _shipped(name: str) -> Flow:
    load = load_flow(
        (_SHIPPED / name).read_bytes(), cel=SyntaxOnlyCel(), rule_lists=verified_bundles(PROTOTYPE_FLOW)
    )
    assert load.flow is not None, load.issues
    return load.flow.flow


@pytest.fixture(scope="module")
def hybrid() -> Flow:
    return _shipped("hybrid.yaml")


@pytest.fixture(scope="module")
def legacy() -> Flow:
    return _shipped("flow.yaml")


def _seen(
    *findings: tuple[FindingKey, str | None], runs: tuple[str, ...] = (), outcome: Outcome = Outcome.unknown
):
    return VersionObservation(
        frozenset(runs), tuple(FindingObservation(key, outcome, digest) for key, digest in findings)
    )


def _facts(
    code: str = "assembly.access_unknown",
    *,
    outcome: Outcome = Outcome.unknown,
    status: FindingStatus = FindingStatus.open,
    bundle: str = ".benchhand/sealed/checks/v4/assembly-access",
) -> FindingFacts:
    return FindingFacts(
        id="access_op_1",
        code=code,
        severity=Severity.major,
        outcome=outcome,
        producer=ProducerBundle(bundle=bundle, manifest_sha256="a" * 64),
        status=status,
    )


@pytest.mark.parametrize(
    ("code", "activity"),
    [
        ("assembly.access_unknown", "detail/cad-part-designer"),
        ("process.fdm.overhang", "parts/cad-dfm-reviewer"),
        ("purchase.lead_time", "parts/cad-sourcing-researcher"),
        ("motion.collision", "layout/lead"),
        ("engineering.fea.stress", "analysis/cad-analyst"),
        ("validate.schema", None),
    ],
)
def test_the_hybrid_route_table_gives_the_owning_activity(
    hybrid: Flow, code: str, activity: str | None
) -> None:
    assert finding_activity(hybrid, code) == activity


def test_the_legacy_profile_routes_no_finding(legacy: Flow) -> None:
    assert legacy.finding_routes is None
    assert finding_activity(legacy, "process.fdm.overhang") is None


def test_the_first_matching_route_in_profile_order_wins(hybrid: Flow) -> None:
    routes = [
        FindingRoute(prefix="engineering.", activity="analysis/cad-analyst"),
        FindingRoute(prefix="engineering.fea", activity="detail/cad-part-designer"),
    ]
    flow = hybrid.model_copy(update={"finding_routes": routes})
    assert finding_activity(flow, "engineering.fea.stress") == "analysis/cad-analyst"
    reversed_flow = hybrid.model_copy(update={"finding_routes": routes[::-1]})
    assert finding_activity(reversed_flow, "engineering.fea.stress") == "detail/cad-part-designer"


def test_a_rerun_on_unchanged_inputs_is_not_an_attempt(hybrid: Flow) -> None:
    # The replay's case: v2 gives the finding, v3 is a candidate on the same inputs, and v4 changes a part the
    # operation joins. With K at 2 the finding goes to chat on v4, and keeps its activity.
    v2, v3, v4 = _seen((_ACCESS, _INPUTS)), _seen((_ACCESS, _INPUTS)), _seen((_ACCESS, _CHANGED))
    counts = [count_attempts(history)[_ACCESS] for history in ([v2], [v2, v3], [v2, v3, v4])]
    assert counts == [1, 1, 2]
    found = _facts()
    routed = route_findings(
        hybrid, VersionFindings(items=[found]), {finding_ref(found): 2}, FlowLimits(escalate_after_attempts=2)
    )
    assert [(f.activity, f.attempts) for f in routed.findings.items] == [("detail/cad-part-designer", 2)]
    assert routed.escalated == tuple(routed.findings.items)


def test_each_change_of_inputs_is_one_more_attempt() -> None:
    history = [_seen((_ACCESS, digest)) for digest in ("1" * 64, "2" * 64, "3" * 64)]
    assert count_attempts(history) == {_ACCESS: 3}


def test_an_unknown_inputs_digest_counts_as_changed() -> None:
    assert count_attempts([_seen((_ACCESS, None)), _seen((_ACCESS, None))]) == {_ACCESS: 2}
    assert count_attempts([_seen((_ACCESS, _INPUTS)), _seen((_ACCESS, None))]) == {_ACCESS: 2}
    assert count_attempts([_seen((_ACCESS, None)), _seen((_ACCESS, _INPUTS))]) == {_ACCESS: 2}


def test_one_key_with_two_digests_on_a_version_counts_as_changed() -> None:
    history = [_seen((_ACCESS, _INPUTS)), _seen((_ACCESS, _INPUTS), (_ACCESS, _CHANGED))]
    assert count_attempts(history) == {_ACCESS: 2}


def test_a_run_that_ran_without_the_finding_ends_its_attempts_in_a_row() -> None:
    gone = _seen(runs=(_ACCESS.run,))
    assert count_attempts([_seen((_ACCESS, _INPUTS)), gone, _seen((_ACCESS, _CHANGED))]) == {_ACCESS: 1}


def test_a_passing_finding_ends_its_attempts_in_a_row() -> None:
    passed = _seen((_ACCESS, _CHANGED), outcome=Outcome.pass_)
    assert count_attempts([_seen((_ACCESS, _INPUTS)), passed, _seen((_ACCESS, _INPUTS))]) == {_ACCESS: 1}


def test_a_version_whose_run_did_not_run_leaves_the_attempts() -> None:
    other = _seen(runs=("checks/static",))
    assert count_attempts([_seen((_ACCESS, _INPUTS)), other, _seen((_ACCESS, _CHANGED))]) == {_ACCESS: 2}


def test_only_findings_on_the_judged_version_are_counted() -> None:
    other = FindingKey("checks/static", "process.fdm.overhang", "part=SYN-0001")
    assert count_attempts([_seen((other, _INPUTS), (_ACCESS, _INPUTS)), _seen((_ACCESS, _CHANGED))]) == {
        _ACCESS: 2
    }
    assert count_attempts([]) == {}


@pytest.mark.parametrize(("attempts", "escalated"), [(2, False), (3, True), (4, True)])
def test_a_finding_goes_to_chat_after_three_attempts_by_default(
    hybrid: Flow, attempts: int, escalated: bool
) -> None:
    found = _facts()
    routed = route_findings(hybrid, VersionFindings(items=[found]), {finding_ref(found): attempts})
    assert bool(routed.escalated) is escalated


@pytest.mark.parametrize(
    ("outcome", "status"),
    [
        (Outcome.pass_, FindingStatus.open),
        (Outcome.not_applicable, FindingStatus.open),
        (Outcome.fail, FindingStatus.accepted_waiver),
        (Outcome.fail, FindingStatus.resolved),
        (Outcome.unknown, FindingStatus.declined),
    ],
)
def test_only_an_open_failing_or_unknown_finding_escalates(
    hybrid: Flow, outcome: Outcome, status: FindingStatus
) -> None:
    found = _facts(outcome=outcome, status=status)
    routed = route_findings(hybrid, VersionFindings(items=[found]), {finding_ref(found): 5})
    assert routed.escalated == ()
    assert routed.findings.items[0].attempts == 5


def test_a_finding_without_counted_attempts_keeps_them_absent_and_stays_routed(hybrid: Flow) -> None:
    found = _facts("process.fdm.overhang", outcome=Outcome.fail)
    other = _facts(bundle=".benchhand/sealed/checks/v3/assembly-access")
    routed = route_findings(hybrid, VersionFindings(items=[found, other]), {finding_ref(other): 9})
    first, second = routed.findings.items
    assert (first.activity, first.attempts) == ("parts/cad-dfm-reviewer", None)
    assert routed.escalated == (second,)


def test_routing_copies_the_findings(hybrid: Flow) -> None:
    found = _facts()
    findings = VersionFindings(items=[found])
    routed = route_findings(hybrid, findings, {finding_ref(found): 3})
    assert (found.activity, found.attempts) == (None, None)
    assert routed.findings.items[0] is not found
    assert routed.escalated[0] is not routed.findings.items[0]


def test_a_count_below_zero_is_refused_by_the_contract(hybrid: Flow) -> None:
    found = _facts()
    with pytest.raises(ValidationError):
        route_findings(hybrid, VersionFindings(items=[found]), {finding_ref(found): -1})


def test_the_escalation_bound_is_from_one_to_its_ceiling() -> None:
    assert FlowLimits().escalate_after_attempts == 3
    assert FlowLimits.ceiling("escalate_after_attempts") == 48
    for value in (0, 49):
        with pytest.raises(ValueError, match=r"flow\.escalate_after_attempts"):
            FlowLimits(escalate_after_attempts=value)
