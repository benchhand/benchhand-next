# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The invariant of freeze and issue over the typed facts of the exact sealed version (spec 001, FR-072)."""

from __future__ import annotations

from collections.abc import Sequence

import pytest
from benchhand_contracts.models.flow.activation_schema import (
    ExpectedCheckFacts,
    Iteration,
    OutputFacts,
    ResultFacts,
    ResultOutcome,
    VersionFacts,
)
from benchhand_contracts.models.record.bundle_manifest_schema import BundleKind
from benchhand_contracts.models.record.decision_schema import CommitmentKind
from benchhand_core.flow import invariant
from benchhand_core.flow.expected import (
    BundleRow,
    ExpectedEvidence,
    MissingCase,
    SealedBundle,
    expected_checks,
    match_expected,
)
from benchhand_core.flow.invariant import invariant_refusals
from benchhand_core.record.finding import Finding

SHA = "a" * 64
MANIFEST = ".benchhand/sealed/versions/v4/manifest.json"
OBLIGATION = "motion.clearance@product"
SWEEP_OPTIONS = {"smoke": False, "changed_only": None}


def _version(
    evidence: ExpectedEvidence, outputs: Sequence[OutputFacts] = (), manifest: str | None = SHA
) -> VersionFacts:
    return VersionFacts(
        label="v4",
        manifest_sha256=manifest,
        fast_checks=[],
        drawings=[],
        failed=list(evidence.failed),
        outputs=list(outputs),
        expected_checks=list(evidence.expected_checks),
        results=list(evidence.results),
    )


def _facts(check: str, **flags: bool) -> ExpectedCheckFacts:
    values = {"present": True, "bound": True, "sealed": True, "complete": True} | flags
    return ExpectedCheckFacts(check=check, iteration=Iteration.full, **values)


def _result(
    outcome: ResultOutcome, *, accepted: bool = False, due: bool = True, in_scope: bool = True
) -> ResultFacts:
    return ResultFacts(
        check="validate",
        bundle=".benchhand/sealed/checks/v4/validate",
        obligation=OBLIGATION,
        outcome=outcome,
        due=due,
        in_scope=in_scope,
        accepted_not_verified=accepted,
    )


def _evidence(
    checks: Sequence[ExpectedCheckFacts] = (), results: Sequence[ResultFacts] = (), failed: Sequence[str] = ()
) -> ExpectedEvidence:
    return ExpectedEvidence(tuple(checks), tuple(results), tuple(failed), ())


def _codes(findings: Sequence[Finding]) -> list[tuple[str, str | None]]:
    return [(finding.code, finding.subject) for finding in findings]


def _sweep(path: str, outcome: ResultOutcome) -> SealedBundle:
    row = BundleRow(OBLIGATION, outcome, due=True, in_scope=True, accepted_not_verified=False)
    return SealedBundle(
        f".benchhand/sealed/motion/v4/{path}",
        BundleKind.motion,
        SHA,
        True,
        True,
        (row,),
        operation="sweep",
        options=SWEEP_OPTIONS,
        case="full",
    )


def _checks(*checks: str) -> tuple[SealedBundle, ...]:
    row = BundleRow(OBLIGATION, ResultOutcome.pass_, due=True, in_scope=True, accepted_not_verified=False)
    return tuple(
        SealedBundle(
            f".benchhand/sealed/checks/v4/{check}", BundleKind.checks, SHA, True, True, (row,), kind=check
        )
        for check in checks
    )


def test_a_version_with_every_expected_check_passing_holds() -> None:
    outputs = {
        Iteration.full: ("validate", "sweep.full"),
        Iteration.design_freeze: ("validate", "recheck.stamp"),
    }
    evidence = match_expected(
        expected_checks(CommitmentKind.freeze, outputs),
        (*_checks("validate", "recheck.stamp"), _sweep("sweep-1", ResultOutcome.pass_)),
        {},
        SHA,
    )
    assert evidence is not None
    output = OutputFacts(part="LMP-0001", path="parts/LMP-0001.step", sha256=SHA, sealed=True)
    assert invariant_refusals(_version(evidence, [output]), evidence.missing_cases) == ()


def test_a_rerun_never_makes_a_failed_version_eligible() -> None:
    # FR-017 and FR-072: the failed full sweep stays beside its passing rerun, so the version stays failed.
    evidence = match_expected(
        expected_checks(
            CommitmentKind.freeze, {Iteration.full: ("sweep.full",), Iteration.design_freeze: ()}
        ),
        (_sweep("sweep-1", ResultOutcome.fail), _sweep("sweep-2", ResultOutcome.pass_)),
        {},
        SHA,
    )
    assert evidence is not None
    refusals = invariant_refusals(_version(evidence), evidence.missing_cases)
    # The fail is the check's one fault: its row isn't refused a second time.
    assert _codes(refusals) == [(invariant.CHECK_FAILED, "sweep.full")]
    assert refusals[0].path == MANIFEST


def test_an_absent_analysis_case_is_named_missing() -> None:
    present = SealedBundle(
        ".benchhand/sealed/checks/v4/fea-bracket",
        BundleKind.checks,
        SHA,
        True,
        True,
        (BundleRow("engineering.fea@LMP-0001", ResultOutcome.pass_, True, True, False),),
        producer="cad-analysis",
        case="bracket_load",
    )
    evidence = match_expected(
        expected_checks(
            CommitmentKind.freeze, {Iteration.full: ("fea.all_cases",), Iteration.design_freeze: ()}
        ),
        (present,),
        {"fea.all_cases": ("bracket_load", "hinge_torque")},
        SHA,
    )
    assert evidence is not None
    refusals = invariant_refusals(_version(evidence), evidence.missing_cases)
    assert _codes(refusals) == [(invariant.CASE_MISSING, "hinge_torque")]
    assert "hinge" not in refusals[0].message and "bracket" not in refusals[0].message


@pytest.mark.parametrize("missing", [None, ()])
def test_facts_not_derived_refuse(missing: tuple[MissingCase, ...] | None) -> None:
    version = None if missing is not None else _version(_evidence())
    assert _codes(invariant_refusals(version, missing)) == [(invariant.FACTS_ABSENT, None)]


def test_an_unsealed_version_is_refused_once() -> None:
    version = _version(_evidence([_facts("validate", bound=False)]), manifest=None)
    assert _codes(invariant_refusals(version, ())) == [(invariant.VERSION_UNSEALED, None)]


def test_each_bundle_fault_of_a_check_is_named_once() -> None:
    checks = [
        _facts("validate", present=False, bound=False, sealed=False, complete=False),
        _facts("validate", present=False, bound=False, sealed=False, complete=False).model_copy(
            update={"iteration": Iteration.design_freeze}
        ),
        _facts("bom.reconcile", bound=False),
        _facts("fits.stackup", sealed=False),
        _facts("recheck.stamp", complete=False),
    ]
    assert _codes(invariant_refusals(_version(_evidence(checks)), ())) == [
        (invariant.CHECK_MISSING, "validate"),
        (invariant.CHECK_UNBOUND, "bom.reconcile"),
        (invariant.CHECK_SEAL_UNVERIFIED, "fits.stackup"),
        (invariant.CHECK_INCOMPLETE, "recheck.stamp"),
    ]


@pytest.mark.parametrize(
    ("result", "refused"),
    [
        (_result(ResultOutcome.pass_), False),
        (_result(ResultOutcome.unknown, accepted=True), False),
        (_result(ResultOutcome.unknown), True),
        (_result(ResultOutcome.missing), True),
        (_result(ResultOutcome.missing, accepted=True), True),
        (_result(ResultOutcome.fail, accepted=True), True),
        (_result(ResultOutcome.unknown, due=False), False),
        (_result(ResultOutcome.fail, in_scope=False), False),
    ],
    ids=[
        "pass",
        "accepted-unknown",
        "unknown",
        "missing",
        "accepted-missing",
        "unlisted-fail",
        "not-due",
        "out-of-scope",
    ],
)
def test_an_applicable_result_must_pass_or_be_an_accepted_unknown(result: ResultFacts, refused: bool) -> None:
    refusals = invariant_refusals(_version(_evidence([_facts("validate")], [result])), ())
    assert _codes(refusals) == ([(invariant.RESULT_NOT_PASSED, OBLIGATION)] if refused else [])
    assert all(finding.path == result.bundle for finding in refusals)


def test_an_unsealed_output_is_refused() -> None:
    outputs = [
        OutputFacts(part="LMP-0001", path="parts/LMP-0001.step", sha256=SHA, sealed=True),
        OutputFacts(path="drawings/assembly.pdf", sha256=SHA, sealed=False),
    ]
    refusals = invariant_refusals(_version(_evidence(), outputs), ())
    assert _codes(refusals) == [(invariant.OUTPUT_UNSEALED, "drawings/assembly.pdf")]
