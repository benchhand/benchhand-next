# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The expected checks of a freeze or an issue and the bundles that show each (spec 001, FR-072)."""

from __future__ import annotations

from importlib.resources import files
from pathlib import Path
from typing import Any

import pytest
import yaml
from benchhand_contracts.models.flow.activation_schema import Iteration, ResultOutcome
from benchhand_contracts.models.flow.flow_schema import CheckEvidence, CheckEvidenceTop
from benchhand_contracts.models.record.bundle_manifest_schema import BundleKind
from benchhand_contracts.models.record.decision_schema import CommitmentKind
from benchhand_core.flow import loader
from benchhand_core.flow.expected import (
    BundleRow,
    ExpectedCheck,
    MissingCase,
    SealedBundle,
    expected_checks,
    match_expected,
    pinned_evidence,
)
from benchhand_core.flow.loader import load_flow

from .conftest import PROTOTYPE_FLOW, SyntaxOnlyCel, flow_source, verified_bundles

SHA = "a" * 64
OTHER_SHA = "b" * 64
OBLIGATION = "motion.clearance@product"
SWEEP_OPTIONS = {"smoke": False, "changed_only": None}

# The prototype list's outputs for one version at analysis with an independent movable joint
# (checks-by-iteration.celpolicy at 412b5d9), with sweep and FEA evidence stale for the design freeze.
FULL = (
    "validate",
    "static.all_pairs",
    "form_check.due",
    "motion.default_render",
    "bom.reconcile",
    "fits.stackup",
    "sweep.full",
    "fea.all_cases",
    "evidence.check",
    "recheck.stamp",
)
DESIGN_FREEZE = ("validate", "bom.reconcile", "fits.stackup", "evidence.check", "recheck.stamp", "sweep.full")
RELEASE = ("validate", "bom.reconcile", "build_guide", "release.seal")


def _row(
    outcome: ResultOutcome = ResultOutcome.pass_, *, due: bool = True, in_scope: bool = True
) -> BundleRow:
    return BundleRow(OBLIGATION, outcome, due, in_scope, accepted_not_verified=False)


def _bundle(path: str, top: BundleKind, *rows: BundleRow, **identity: Any) -> SealedBundle:
    return SealedBundle(
        f".benchhand/sealed/{path}",
        top,
        SHA,
        seal_verified=True,
        complete=True,
        rows=rows or (_row(),),
        **identity,
    )


def _sweep(path: str, *rows: BundleRow, **options: Any) -> SealedBundle:
    return _bundle(
        path, BundleKind.motion, *rows, operation="sweep", options=SWEEP_OPTIONS | options, case="full"
    )


def _expect(*checks: str) -> tuple[ExpectedCheck, ...]:
    return tuple(ExpectedCheck(Iteration.full, check) for check in checks)


def test_the_pinned_bundle_identities_are_the_prototype_hybrid_profiles() -> None:
    # The pin is the hybrid example's check_evidence, and the shipped hybrid profile agrees with it.
    for source in (
        PROTOTYPE_FLOW / "hybrid-flow.yaml",
        Path(str(files("benchhand_core.flow") / "data" / "hybrid.yaml")),
    ):
        entries = yaml.safe_load(source.read_text(encoding="utf-8"))["check_evidence"]
        assert len(entries) == 6
        for check, entry in entries.items():
            assert pinned_evidence(check) == CheckEvidence.model_validate(entry), check
    assert pinned_evidence("validate") == CheckEvidence(top=CheckEvidenceTop.checks, kind="validate")


def test_the_pin_is_a_copy() -> None:
    pinned_evidence("sweep.full").options["smoke"] = True  # type: ignore[index]
    assert pinned_evidence("sweep.full").options == SWEEP_OPTIONS


def test_a_freeze_expects_the_full_and_design_freeze_checks() -> None:
    outputs = {Iteration.full: FULL, Iteration.design_freeze: DESIGN_FREEZE, Iteration.release: RELEASE}
    expected = expected_checks(CommitmentKind.freeze, outputs)
    assert expected == (
        *(ExpectedCheck(Iteration.full, check) for check in FULL),
        *(ExpectedCheck(Iteration.design_freeze, check) for check in DESIGN_FREEZE),
    )


def test_an_issue_keeps_the_freezes_checks() -> None:
    outputs = {Iteration.full: FULL, Iteration.design_freeze: DESIGN_FREEZE, Iteration.release: RELEASE}
    expected = expected_checks(CommitmentKind.issue, outputs)
    assert expected is not None
    release = [item.check for item in expected if item.iteration is Iteration.release]
    # Each check once, the freeze's first, so validate, bom.reconcile and the rest aren't repeated.
    assert release == [*DESIGN_FREEZE, "build_guide", "release.seal"]
    assert [item.check for item in expected if item.iteration is Iteration.design_freeze] == list(
        DESIGN_FREEZE
    )


@pytest.mark.parametrize("step", [CommitmentKind.freeze, CommitmentKind.issue])
@pytest.mark.parametrize("iteration", [Iteration.full, Iteration.design_freeze])
def test_a_list_not_evaluated_or_unknown_fails_closed(step: CommitmentKind, iteration: Iteration) -> None:
    outputs: dict[Iteration, tuple[str, ...] | None] = {
        Iteration.full: FULL,
        Iteration.design_freeze: DESIGN_FREEZE,
        Iteration.release: RELEASE,
    }
    outputs[iteration] = None
    assert expected_checks(step, outputs) is None
    del outputs[iteration]
    assert expected_checks(step, outputs) is None


def test_an_issue_without_the_release_list_fails_closed_and_a_freeze_doesnt_need_it() -> None:
    outputs = {Iteration.full: FULL, Iteration.design_freeze: DESIGN_FREEZE}
    assert expected_checks(CommitmentKind.issue, outputs) is None
    assert expected_checks(CommitmentKind.freeze, outputs) is not None


def test_an_empty_set_the_lists_gave_is_accepted() -> None:
    outputs = {Iteration.full: (), Iteration.design_freeze: (), Iteration.release: ()}
    assert expected_checks(CommitmentKind.issue, outputs) == ()
    evidence = match_expected((), (), {}, SHA)
    assert evidence is not None and evidence.expected_checks == () and evidence.failed == ()


def test_only_a_freeze_or_an_issue_expects_checks() -> None:
    with pytest.raises(ValueError, match="freeze or an issue"):
        expected_checks(CommitmentKind.brief, {})


def test_a_retained_full_sweep_failure_counts_whatever_the_profile_maps(hybrid_folder: Path) -> None:
    # The replay review's case: a profile maps the full sweep as motion.default_render. Loading refuses it, and
    # the engine's match reads only the pinned identity, so the failed sweep stays counted beside its passing rerun.
    text = (hybrid_folder / "flow.yaml").read_text(encoding="utf-8")
    sweep = "  sweep.full:\n    top: motion\n    operation: sweep\n"
    sweep += "    options: {smoke: false, changed_only: null}\n    case_excludes: smoke\n"
    remapped = text.replace(sweep, "  sweep.full: {top: motion, operation: motion_render}\n")
    assert remapped != text
    (hybrid_folder / "flow.yaml").write_text(remapped, encoding="utf-8")
    load = load_flow(
        flow_source(hybrid_folder), cel=SyntaxOnlyCel(), rule_lists=verified_bundles(hybrid_folder)
    )
    assert [issue.code for issue in load.issues] == [loader.FULL_SWEEP_REMAPPED]

    failed = _sweep("motion/v4/sweep-1", _row(ResultOutcome.fail))
    rerun = _sweep("motion/v4/sweep-2")
    render = _bundle("motion/v4/render-1", BundleKind.motion, operation="motion_render")
    evidence = match_expected(
        _expect("sweep.full", "motion.default_render"), (failed, rerun, render), {}, SHA
    )
    assert evidence is not None
    assert evidence.failed == ("sweep.full",)
    by_check = {(result.check, result.bundle) for result in evidence.results}
    assert by_check == {
        ("sweep.full", failed.path),
        ("sweep.full", rerun.path),
        ("motion.default_render", render.path),
    }


def test_no_smoke_or_changed_only_sweep_stands_in_for_the_full_sweep() -> None:
    smoke = _sweep("motion/v4/smoke", _row(ResultOutcome.fail), smoke=True)
    changed = _sweep("motion/v4/changed", changed_only=["LMP-0001"])
    smoke_case = _bundle(
        "motion/v4/coarse", BundleKind.motion, operation="sweep", options=SWEEP_OPTIONS, case="smoke_coarse"
    )
    evidence = match_expected(_expect("sweep.full"), (smoke, changed, smoke_case), {}, SHA)
    assert evidence is not None
    assert [facts.present for facts in evidence.expected_checks] == [False]
    assert evidence.results == () and evidence.failed == ()


def test_a_check_without_a_pinned_entry_is_its_own_check_bundle() -> None:
    own = _bundle("checks/v4/validate", BundleKind.checks, kind="validate")
    other = _bundle("checks/v4/process", BundleKind.checks, _row(ResultOutcome.fail), kind="process")
    evidence = match_expected(_expect("validate"), (own, other), {}, SHA)
    assert evidence is not None
    assert [result.bundle for result in evidence.results] == [own.path]
    assert evidence.failed == ()


def test_each_applicable_analysis_case_is_matched_by_its_identity() -> None:
    # One analysis bundle can't stand in for every case: the absent case is named missing.
    present = _bundle(
        "checks/v4/fea-bracket", BundleKind.checks, producer="cad-analysis", case="bracket_load"
    )
    elsewhere = _bundle(
        "checks/v4/fea-other", BundleKind.checks, producer="cad-analysis", case="retired_case"
    )
    cases = {"fea.all_cases": ("bracket_load", "hinge_torque")}
    evidence = match_expected(_expect("fea.all_cases"), (present, elsewhere), cases, SHA)
    assert evidence is not None
    assert evidence.missing_cases == (MissingCase("fea.all_cases", "hinge_torque"),)
    assert [facts.present for facts in evidence.expected_checks] == [False]
    assert [result.bundle for result in evidence.results] == [present.path]

    both = _bundle("checks/v4/fea-hinge", BundleKind.checks, producer="cad-analysis-2", case="hinge_torque")
    evidence = match_expected(_expect("fea.all_cases"), (present, both), cases, SHA)
    assert evidence is not None and evidence.missing_cases == ()
    assert [facts.present for facts in evidence.expected_checks] == [True]


def test_an_analysis_check_whose_cases_werent_enumerated_fails_closed() -> None:
    assert match_expected(_expect("fea.stale_cases"), (), {"fea.all_cases": ()}, SHA) is None
    assert match_expected(_expect("fea.stale_cases"), (), {"fea.stale_cases": None}, SHA) is None
    evidence = match_expected(_expect("fea.stale_cases"), (), {"fea.stale_cases": ()}, SHA)
    assert evidence is not None and evidence.missing_cases == ()


def test_expected_checks_not_derived_give_no_facts() -> None:
    assert (
        match_expected(None, (_bundle("checks/v4/validate", BundleKind.checks, kind="validate"),), {}, SHA)
        is None
    )


def test_a_check_id_the_contract_doesnt_allow_gives_no_facts() -> None:
    assert match_expected(_expect("Not A Check"), (), {}, SHA) is None


def test_every_bundle_of_a_check_must_be_bound_sealed_and_complete() -> None:
    good = _bundle("checks/v4/validate-1", BundleKind.checks, kind="validate")
    flaws = {
        "bound": SealedBundle(
            ".benchhand/sealed/checks/v4/validate-2",
            BundleKind.checks,
            OTHER_SHA,
            True,
            True,
            kind="validate",
        ),
        "sealed": SealedBundle(
            ".benchhand/sealed/checks/v4/validate-2", BundleKind.checks, SHA, False, True, kind="validate"
        ),
        "complete": SealedBundle(
            ".benchhand/sealed/checks/v4/validate-2", BundleKind.checks, SHA, True, False, kind="validate"
        ),
    }
    for flag, flawed in flaws.items():
        evidence = match_expected(_expect("validate"), (good, flawed), {}, SHA)
        assert evidence is not None
        facts = evidence.expected_checks[0].model_dump()
        assert {name for name in ("present", "bound", "sealed", "complete") if not facts[name]} == {flag}


def test_no_bundle_is_bound_to_an_unsealed_version() -> None:
    evidence = match_expected(
        _expect("validate"), (_bundle("checks/v4/v", BundleKind.checks, kind="validate"),), {}, None
    )
    assert evidence is not None
    assert (evidence.expected_checks[0].present, evidence.expected_checks[0].bound) == (True, False)


@pytest.mark.parametrize(("due", "in_scope"), [(False, True), (True, False)])
def test_a_fail_outside_either_scope_isnt_failed(due: bool, in_scope: bool) -> None:
    bundle = _bundle(
        "checks/v4/validate",
        BundleKind.checks,
        _row(ResultOutcome.fail, due=due, in_scope=in_scope),
        kind="validate",
    )
    evidence = match_expected(_expect("validate"), (bundle,), {}, SHA)
    assert evidence is not None and evidence.failed == ()
    assert [result.outcome for result in evidence.results] == [ResultOutcome.fail]


def test_a_check_expected_at_two_iterations_has_its_results_once() -> None:
    bundle = _bundle("checks/v4/validate", BundleKind.checks, kind="validate")
    expected = (ExpectedCheck(Iteration.full, "validate"), ExpectedCheck(Iteration.design_freeze, "validate"))
    evidence = match_expected(expected, (bundle,), {}, SHA)
    assert evidence is not None
    assert [facts.iteration for facts in evidence.expected_checks] == [
        Iteration.full,
        Iteration.design_freeze,
    ]
    assert len(evidence.results) == 1


def test_a_bundles_options_are_copied_in() -> None:
    options: dict[str, object] = dict(SWEEP_OPTIONS)
    bundle = SealedBundle(
        ".benchhand/sealed/motion/v4/s",
        BundleKind.motion,
        SHA,
        True,
        True,
        operation="sweep",
        options=options,
    )
    options["smoke"] = True
    evidence = match_expected(_expect("sweep.full"), (bundle,), {}, SHA)
    assert evidence is not None and evidence.expected_checks[0].present
