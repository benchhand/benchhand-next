# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The envelope's finding order and verdict rule (spec 008, FR-004, FR-008; quickstart.md scenarios 2 and 3)."""

from __future__ import annotations

from itertools import product

import pytest
from benchhand_contracts import Envelope
from benchhand_contracts.models.envelope.envelope_schema import EnvelopeStatus, Verdict
from benchhand_core.envelope import first_actionable_finding, order_findings, weakest
from benchhand_core.middleware.step import NO_PROVIDER_RAN
from benchhand_core.record.finding import Finding, Severity

ERROR, WARNING, INFO = Severity.error, Severity.warning, Severity.info
PASS, FAIL, UNKNOWN, NOT_ASSESSED = Verdict.pass_, Verdict.fail, Verdict.unknown, Verdict.not_assessed


def finding(name: str, severity: Severity) -> Finding:
    return Finding(code=f"test.{name}", severity=severity, subject=f"TST-{name}", message=f"finding {name}")


def codes(findings: list[Finding]) -> list[str]:
    return [item.code.removeprefix("test.") for item in findings]


def test_order_puts_errors_then_warnings_then_info() -> None:
    ordered = order_findings([finding("i", INFO), finding("w", WARNING), finding("e", ERROR)])
    assert codes(ordered) == ["e", "w", "i"]


def test_order_keeps_the_producers_order_within_a_severity() -> None:
    given = [finding("w1", WARNING), finding("e2", ERROR), finding("i1", INFO), finding("e1", ERROR)]
    given += [finding("w2", WARNING), finding("i2", INFO)]
    assert codes(order_findings(given)) == ["e2", "e1", "w1", "w2", "i1", "i2"]


def test_order_with_warnings_and_info_alone_puts_the_first_warning_first() -> None:
    given = [finding("i1", INFO), finding("w1", WARNING), finding("i2", INFO), finding("w2", WARNING)]
    assert codes(order_findings(given)) == ["w1", "w2", "i1", "i2"]
    assert first_actionable_finding(given) == finding("w1", WARNING)


def test_order_errors_block_and_warnings_never_do() -> None:
    """Ported from reference/skills/cad-record/tests/test_emit.py:149: errors block and warnings never do, so
    every error comes before the first warning, wherever the producer put it."""
    given = [finding("a", ERROR), finding("b", WARNING), finding("c", INFO), finding("d", ERROR)]
    assert codes(order_findings(given)) == ["a", "d", "b", "c"]
    assert first_actionable_finding(reversed(given)) == finding("d", ERROR)


def test_order_first_actionable_finding_of_no_findings_is_none() -> None:
    assert first_actionable_finding([]) is None


def test_order_with_info_alone_puts_the_first_info_finding_first() -> None:
    given = [finding("i1", INFO), finding("i2", INFO)]
    assert codes(order_findings(given)) == ["i1", "i2"]
    assert first_actionable_finding(given) == finding("i1", INFO)


def test_order_returns_copies_that_share_nothing_with_the_producer() -> None:
    given = [finding("w", WARNING), finding("e", ERROR)]
    ordered = order_findings(given)
    given[1].message = "changed by the producer afterwards"
    assert ordered[0] == finding("e", ERROR)
    assert all(copy is not original for copy in ordered for original in given)


def test_order_keeps_each_finding_valid_and_whole() -> None:
    located = Finding(code="test.l", severity=ERROR, path="parts/a.yaml", line=3, message="finding l")
    [ordered] = order_findings([located])
    assert ordered.to_wire() == located.to_wire()
    assert Finding.model_validate(ordered.to_wire()) == located


@pytest.mark.parametrize(
    ("parts", "expected"),
    [
        ([PASS, NOT_ASSESSED, PASS], NOT_ASSESSED),
        ([PASS, UNKNOWN, PASS], UNKNOWN),
        ([UNKNOWN, FAIL], FAIL),
        ([NOT_ASSESSED, UNKNOWN], UNKNOWN),
        ([PASS, PASS], PASS),
        ([], NOT_ASSESSED),
    ],
    ids=["not-assessed", "unknown", "fail-over-unknown", "unknown-over-not-assessed", "all-pass", "nothing"],
)
def test_verdict_is_the_weakest_part(parts: list[Verdict], expected: Verdict) -> None:
    assert weakest(parts) is expected


def test_verdict_of_nothing_assessed_is_not_assessed_never_pass() -> None:
    """The prototype judges a check with nothing to judge as pass (test_cad_model.py:1754); research R6 rejects
    that, because a check with nothing assessed must not read as a pass."""
    assert weakest(iter(())) is NOT_ASSESSED


def test_verdict_of_an_abstaining_part_is_unknown_never_pass() -> None:
    """Ported from reference/skills/cad-model/tests/test_cad_model.py:1681: a row that abstains, or one that
    was never examined, reads unknown, never pass, wherever it sits among the passes."""
    for position in range(3):
        parts = [PASS, PASS]
        parts.insert(position, UNKNOWN)
        assert weakest(parts) is UNKNOWN


def test_verdict_a_failure_outweighs_an_unknown() -> None:
    """Ported from reference/skills/cad-model/tests/test_cad_model.py:1746: a failing part outweighs an
    unknown one, in either order."""
    assert weakest([FAIL, UNKNOWN]) is FAIL
    assert weakest([UNKNOWN, FAIL]) is FAIL


@pytest.mark.parametrize("size", [1, 2, 3])
def test_verdict_is_never_stronger_than_any_part(size: int) -> None:
    strength = {FAIL: 0, UNKNOWN: 1, NOT_ASSESSED: 2, PASS: 3}
    for parts in product(list(Verdict), repeat=size):
        verdict = weakest(parts)
        assert verdict in parts
        assert all(strength[verdict] <= strength[part] for part in parts)


def test_verdict_ignores_finding_severity_so_passes_with_warnings_stay_pass() -> None:
    """FR-004 and SC-004: a check whose parts all pass and whose findings are warnings and information gives
    pass, lists the warnings first, and the contract accepts it."""
    findings = order_findings([finding("i", INFO), finding("w", WARNING)])
    envelope = Envelope(
        status=EnvelopeStatus.ok,
        verdict=weakest([PASS, PASS]),
        warm=True,
        warm_reason=NO_PROVIDER_RAN,
        findings=list(findings),
        next_actions=[],
    )
    assert envelope.verdict is PASS
    assert [item.code for item in envelope.findings] == ["test.w", "test.i"]
