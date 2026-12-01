# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The phase replay (tools/replay) under the pinned legacy flow and the draft hybrid profile.

The invariant cases run on a copy of the checked-in synthetic record ``tests/fixtures/replay/hw``. It has one
made part, a moving joint and two sealed versions. v1 is at ``layout``, and v2 is the candidate, sealed at
``reconcile``, with the project at ``design_freeze``. v2 holds a passing, sealed result for every check the
pinned list expects of a freeze and an issue, and the staged gates are approved on it. Each case breaks one
thing and reseals the way a producer would, except where an unsealed change is the point.

The real-record replay runs only when ``BENCHHAND_TEST_PROJECT`` names a copy of the gem-harness-anchor ``hw/``.
It copies that once, and never writes the source.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest
import yaml
from phase_replay.policy import VersionFacts
from phase_replay.profile import HYBRID_PROFILE, commitment_modes, load_profile
from phase_replay.record import copy_record, sha256_file
from phase_replay.replay import Replay, Verdict
from replay_fixture import (
    FIXTURE,
    add_to_hybrid_record,
    edit_result,
    make_candidate,
    read_json,
    reseal_bundle,
    seal_version,
    set_project_stage,
    write_decision,
    write_json,
)

ACCESS = "checks/v2/assembly-access"
OP_1 = "assembly.access@op:op-1"


@pytest.fixture
def root(tmp_path: Path) -> Path:
    return Path(shutil.copytree(FIXTURE, tmp_path / "hw"))


def fresh(root: Path, hybrid: Path = HYBRID_PROFILE) -> Replay:
    replay = Replay(root, load_profile(hybrid=hybrid))
    replay.observe_all()
    return replay


OWNER_APPROVAL = {"channel": "chat", "by": "A. Owner", "quote": "Yes, commit it."}


def approve(replay: Replay, kind: str, label: str, number: int, change: dict | None = None) -> Verdict:
    """Records the project owner's approval in chat, scoped to a ``kind`` commitment on ``label`` and its current
    basis, then asks the replay to commit it. ``change`` replaces the decision's ``approval`` or ``commits``."""
    scope = {"kind": kind, "version": label, "basis": replay.basis_digest(kind, label)}
    front = {"commits": scope, "approval": OWNER_APPROVAL} | (change or {})
    decision = write_decision(replay.root, number, f"The {kind} of {label} agreed", front)
    return replay.commit(kind, label, decision)


def confirmed(root: Path) -> Replay:
    """A fresh replay with the brief and the approach committed on v1 by scoped owner decisions."""
    replay = fresh(root)
    assert approve(replay, "brief", "v1", 6).allowed
    assert approve(replay, "approach", "v1", 7).allowed
    return replay


def test_copy_refuses_a_destination_inside_the_record(tmp_path: Path) -> None:
    (tmp_path / "hw").mkdir()
    with pytest.raises(ValueError, match="outside the record"):
        copy_record(tmp_path / "hw", tmp_path / "hw" / "copy")


def _drop_intent(draft: dict) -> None:
    draft["phases"][0]["stages"].remove("intent")


def _smoke_full_sweep(draft: dict) -> None:
    draft["check_evidence"]["sweep.full"]["options"]["smoke"] = True


def _drop_brief(draft: dict) -> None:
    del draft["commitments"]["brief"]


def _approach_on_variant(draft: dict) -> None:
    draft["commitments"]["approach"]["gate"] = "variant"


@pytest.mark.parametrize("gate", ["brief", "layout_freeze", "design_freeze", "release"])
def test_a_profile_that_delegates_a_commitment_is_refused(tmp_path: Path, gate: str) -> None:
    draft = yaml.safe_load(HYBRID_PROFILE.read_text())
    assert load_profile().approach_gate == "layout_freeze"
    draft["asks_user"].remove(gate)
    (tmp_path / "hybrid.yaml").write_text(yaml.safe_dump(draft))
    with pytest.raises(ValueError, match=rf"\['{gate}'\] must ask the user"):
        load_profile(hybrid=tmp_path / "hybrid.yaml")


@pytest.mark.parametrize("gate", ["brief", "layout_freeze", "design_freeze", "release"])
def test_a_policy_that_sets_a_commitment_to_auto_is_refused(root: Path, gate: str) -> None:
    policy = {"policy_version": 1, "gates": {gate: {"mode": "auto", "decision": "DR-006"}}}
    (root / "policy.yaml").write_text(yaml.safe_dump(policy))
    with pytest.raises(ValueError, match=rf"commitment gates \['{gate}'\]"):
        fresh(root)


def test_a_default_auto_policy_leaves_every_commitment_asking(root: Path) -> None:
    policy = {
        "policy_version": 1,
        "default": "auto",
        "decision": "DR-006",
        "gates": {"variant": {"mode": "auto"}},
    }
    assert commitment_modes(policy) == dict.fromkeys(
        ("brief", "layout_freeze", "design_freeze", "release"), "ask"
    )
    (root / "policy.yaml").write_text(yaml.safe_dump(policy))
    assert fresh(root).evidence("v2", "freeze").allowed


@pytest.mark.parametrize(
    ("edit", "message"),
    [
        (_drop_intent, r"miss stages \['intent'\]"),
        (lambda d: d.update(invariant=False), r"unknown keys \['invariant'\]"),
        (lambda d: d["asks_user"].remove("release"), r"\['release'\] must ask the user"),
        (_smoke_full_sweep, "a smoke sweep would satisfy it"),
        (_drop_brief, "the commitments must be"),
        (_approach_on_variant, "the commitments must be"),
    ],
    ids=[
        "stage-without-phase",
        "unknown-key",
        "release-delegated",
        "smoke-as-full-sweep",
        "brief-dropped",
        "approach-moved",
    ],
)
def test_a_profile_that_weakens_the_rules_is_refused(tmp_path: Path, edit, message: str) -> None:
    draft = yaml.safe_load(HYBRID_PROFILE.read_text())
    edit(draft)
    (tmp_path / "hybrid.yaml").write_text(yaml.safe_dump(draft))
    with pytest.raises(ValueError, match=message):
        load_profile(hybrid=tmp_path / "hybrid.yaml")


def test_the_pinned_list_selects_the_full_check_by_stage_and_joint() -> None:
    policy = load_profile().check_policy
    detail = policy.checks("full", VersionFacts("detail", True))
    assert {"sweep.full", "drawings.all", "form_check.due"} <= set(detail)
    assert "fea.all_cases" not in detail
    assert "drawings.all" not in policy.checks("full", VersionFacts("layout", True))
    assert "sweep.full" not in policy.checks("full", VersionFacts("detail", False))
    assert "fea.all_cases" in policy.checks("full", VersionFacts("analysis", True))


def test_a_clean_candidate_at_design_freeze_freezes_then_issues(root: Path) -> None:
    replay = confirmed(root)
    assert approve(replay, "freeze", "v2", 8).reasons == ()
    assert replay.assess("v2").phase == "Issue a revision"
    set_project_stage(root, "release")
    assert approve(replay, "issue", "v2", 9).reasons == ()


def test_a_candidate_at_detail_can_neither_freeze_nor_issue(root: Path) -> None:
    set_project_stage(root, "detail")
    replay = confirmed(root)
    freeze, issue = replay.hybrid_freeze("v2"), replay.hybrid_issue("v2")
    assert freeze.reasons == ("stage check: freeze runs only at design_freeze; the stage is detail",)
    assert issue.reasons[:2] == (
        "stage check: release runs only at release; the stage is detail",
        "no freeze commitment on v2",
    )
    assert not approve(replay, "freeze", "v2", 8).allowed


def _missing_result(root: Path) -> None:
    (root / "checks/v2/process/result.json").unlink()
    reseal_bundle(root / "checks/v2/process")


def _wrong_binding(root: Path) -> None:
    reseal_bundle(root / "checks/v2/process", sha256_file(root / "versions/v1/manifest.json"))


def _changed_drawing(root: Path) -> None:
    (root / "drawings/v2/SYN-0001/sheet-1.pdf").write_text("a different sheet\n")


def _not_assessed(root: Path) -> None:
    edit_result(root, ACCESS, OP_1, outcome="not_assessed")


def _unknown_status(root: Path) -> None:
    bundle = root / "motion/v2/sweep-v2-full"
    write_json(bundle / "manifest.json", read_json(bundle / "manifest.json") | {"status": "warn"})


@pytest.mark.parametrize(
    ("break_it", "reasons"),
    [
        (_missing_result, ("checks/v2/process result missing", "1 unverified results not accepted")),
        (_wrong_binding, ("checks/v2/process is bound to another version",)),
        (_changed_drawing, ("drawings/v2/SYN-0001 seal broken: sheet-1.pdf changed",)),
        (_not_assessed, ("1 unverified results not accepted",)),
        (_unknown_status, ("1 unverified results not accepted",)),
    ],
    ids=["missing-result", "wrong-binding", "changed-drawing", "not-assessed", "unknown-status"],
)
def test_incomplete_or_changed_evidence_refuses_the_freeze(
    root: Path, break_it, reasons: tuple[str, ...]
) -> None:
    assert fresh(root).evidence("v2", "freeze").allowed
    break_it(root)
    assert fresh(root).evidence("v2", "freeze").reasons == reasons


@pytest.mark.parametrize(
    "recipe",
    [
        {"options": {"smoke": True, "changed_only": None}},
        {"options": {"smoke": False, "changed_only": {"baseline": "v1"}}},
        {"case": "sweep-smoke"},
    ],
    ids=["smoke", "changed-only", "named-smoke"],
)
def test_a_smoke_sweep_cannot_stand_in_for_the_full_sweep(root: Path, recipe: dict) -> None:
    bundle = root / "motion/v2/sweep-v2-full"
    manifest = read_json(bundle / "manifest.json")
    manifest["recipe"] = manifest["recipe"] | {k: v for k, v in recipe.items() if k != "options"}
    manifest["recipe"]["options"] = manifest["recipe"]["options"] | recipe.get("options", {})
    write_json(bundle / "manifest.json", manifest)
    assert fresh(root).evidence("v2", "freeze").reasons == ("expected checks missing: sweep.full",)


def _fail_rerun_and_waive(root: Path) -> None:
    edit_result(root, ACCESS, OP_1, outcome="fail")
    rerun = Path(shutil.copytree(root / ACCESS, root / "checks/v2/assembly-access-rerun"))
    write_json(rerun / "manifest.json", read_json(rerun / "manifest.json") | {"replaces": f"hw/{ACCESS}"})
    edit_result(root, "checks/v2/assembly-access-rerun", OP_1, outcome="pass")
    waiver = {"version": "v2", "obligation": OP_1, "disposition": "waived", "decision": "DR-008"}
    add_to_hybrid_record(root, "dispositions", [waiver])


def test_a_failed_version_stays_failed_after_a_rerun_a_waiver_and_a_profile_change(
    root: Path, tmp_path: Path
) -> None:
    _fail_rerun_and_waive(root)
    failed = ("failed on v2 (assembly-access); only a new candidate can qualify",)
    assert fresh(root).evidence("v2", "freeze").reasons == failed
    draft = yaml.safe_load(HYBRID_PROFILE.read_text()) | {"make_and_test": True, "escalate_after": 9}
    (tmp_path / "other.yaml").write_text(yaml.safe_dump(draft))
    assert fresh(root, tmp_path / "other.yaml").evidence("v2", "freeze").reasons == failed
    make_candidate(root, "v2", "v3")
    shutil.rmtree(root / "checks/v3/assembly-access")
    rerun = root / "checks/v3/assembly-access-rerun"
    write_json(rerun / "manifest.json", read_json(rerun / "manifest.json") | {"replaces": None})
    replay = confirmed(root)
    assert replay.evidence("v3", "freeze").allowed
    assert approve(replay, "freeze", "v3", 8).allowed


@pytest.mark.parametrize(("stage", "failed"), [("detail", ("assembly-access",)), ("release", ())])
def test_only_a_fail_due_by_the_versions_stage_makes_it_ineligible(
    root: Path, stage: str, failed: tuple
) -> None:
    edit_result(root, ACCESS, OP_1, outcome="fail", stage=stage)
    replay = fresh(root)
    assert replay.view("v2").failed() == failed
    assert replay.evidence("v2", "freeze").allowed is (not failed)


@pytest.mark.parametrize(
    "output",
    [
        "versions/v2/manufacturing/SYN-0001/part.3mf",
        "versions/v2/manufacturing/SYN-0001/part.stl",
        "versions/v2/manufacturing/SYN-0001/manufacturing.json",
        "drawings/v2/SYN-0001/sheet-1.pdf",
        "motion/v2/sweep-v2-full/result.json",
    ],
)
def test_a_changed_output_invalidates_the_freeze_until_it_is_reconfirmed(root: Path, output: str) -> None:
    replay = confirmed(root)
    assert approve(replay, "freeze", "v2", 8).allowed
    path = root / output
    original = path.read_bytes()
    path.unlink()
    path.write_bytes(original + b"\n")
    replay.observe("v2")
    stale = "freeze: approved on v2 (DR-008) · 1 item changed since"
    set_project_stage(root, "release")
    assert f"the freeze is not current: {stale}" in fresh(root).hybrid_issue("v2").reasons
    path.write_bytes(original)
    restored = fresh(root).assess("v2")
    assert restored.not_current == (stale,)
    assert restored.evidence.allowed
    set_project_stage(root, "design_freeze")
    replay = fresh(root)
    assert approve(replay, "freeze", "v2", 10).allowed
    assert replay.assess("v2").not_current == ()


def _edit_interface(root: Path, label: str, interface: str, **changes: str) -> None:
    path = root / "versions" / label / "record" / "interfaces.yaml"
    data = yaml.safe_load(path.read_text())
    found = [i for i in data["interfaces"] if i["id"] == interface]
    if found:
        found[0].update(changes)
    else:
        data["interfaces"].append({"id": interface} | changes)
    path.write_text(yaml.safe_dump(data, sort_keys=False))
    seal_version(root, label)


def test_the_approach_stays_stale_after_its_interface_is_restored(root: Path) -> None:
    confirmed(root)
    make_candidate(root, "v2", "v3")
    _edit_interface(root, "v3", "IF-002", description="Clamp bore moved 2 mm.")
    stale = ("approach: approved on v1 (DR-007) · 1 item changed since",)
    assert fresh(root).assess("v3").not_current == stale
    make_candidate(root, "v3", "v4")
    _edit_interface(root, "v4", "IF-002", description="Clamp bore on the base.")
    replay = fresh(root)
    assert replay.assess("v4").not_current == stale
    approach = replay.latest("approach", "v4")
    assert approach is not None and approach.changed == ("interface:IF-002",)
    assert approve(replay, "approach", "v4", 11).allowed
    assert replay.assess("v4").not_current == ()


def test_a_new_interface_doesnt_stale_the_approach(root: Path) -> None:
    confirmed(root)
    make_candidate(root, "v2", "v3")
    _edit_interface(root, "v3", "IF-003", description="A new cable clip.")
    assert fresh(root).assess("v3").not_current == ()


def test_a_changed_score_of_an_alternative_stales_the_approach(root: Path) -> None:
    confirmed(root)
    make_candidate(root, "v2", "v3")
    path = root / "versions/v3/record/manufacturing/selection.yaml"
    selection = yaml.safe_load(path.read_text())
    selection["candidates"][1]["preference_scores"][0]["score"] = 5
    path.write_text(yaml.safe_dump(selection, sort_keys=False))
    seal_version(root, "v3")
    approach = fresh(root).latest("approach", "v3")
    assert approach is not None and approach.changed == ("scores:slide",)


def test_a_changed_chosen_variant_stales_the_approach_with_all_else_unchanged(root: Path) -> None:
    confirmed(root)
    make_candidate(root, "v2", "v3")
    path = root / "versions/v3/record/manufacturing/selection.yaml"
    selection = yaml.safe_load(path.read_text())
    selection["recommendation"]["primary"] = "slide"
    path.write_text(yaml.safe_dump(selection, sort_keys=False))
    seal_version(root, "v3")
    approach = fresh(root).latest("approach", "v3")
    assert approach is not None and approach.changed == ("variant:chosen",)


@pytest.mark.parametrize(
    ("change", "refusal"),
    [
        ({"approval": {"channel": "auto"}}, "DR-008 is not approved in chat (channel auto)"),
        (
            {"approval": OWNER_APPROVAL | {"by": "the cad-flow lead"}},
            "DR-008 is not the project owner's quoted approval",
        ),
        (
            {"approval": OWNER_APPROVAL | {"quote": " \t\n"}},
            "DR-008 is not the project owner's quoted approval",
        ),
        (
            {"commits": {"kind": "freeze", "version": "v2", "basis": "0" * 64}},
            "DR-008 doesn't scope a freeze commitment on v2 with its current basis",
        ),
    ],
    ids=["automatic", "not-the-owner", "blank-quote", "wrong-basis"],
)
def test_a_freeze_needs_the_owners_approval_in_chat_on_its_basis(
    root: Path, change: dict, refusal: str
) -> None:
    replay = confirmed(root)
    assert approve(replay, "freeze", "v2", 8, change).reasons == (refusal,)
    assert replay.latest("freeze", "v2") is None


def test_an_unrelated_accepted_decision_doesnt_authorize_a_freeze(root: Path) -> None:
    replay = confirmed(root)
    assert replay.commit("freeze", "v2", "DR-006").reasons == (
        "DR-006 doesn't scope a freeze commitment on v2 with its current basis",
    )
    scope = {"kind": "freeze", "version": "v1", "basis": replay.basis_digest("freeze", "v2")}
    other = write_decision(
        root, 30, "The freeze of v1 agreed", {"commits": scope, "approval": OWNER_APPROVAL}
    )
    assert replay.commit("freeze", "v2", other).reasons == (
        f"{other} doesn't scope a freeze commitment on v2 with its current basis",
    )
    record = yaml.safe_load((root / "hybrid.yaml").read_text())
    brief = record["commitments"][0]
    entry = {"kind": "freeze", "version": "v2", "decision": brief["decision"]}
    entry["basis"] = fresh(root)._basis("freeze", "v2")
    add_to_hybrid_record(root, "commitments", [entry])
    frozen = fresh(root).latest("freeze", "v2")
    assert frozen is not None and frozen.unconfirmed and not frozen.current


@pytest.mark.parametrize(
    ("trial", "allowed"),
    [
        ({"revision": "A", "specimen": ""}, False),
        ({"revision": "", "specimen": "S1"}, False),
        ({"revision": "A", "specimen": "S1"}, True),
    ],
    ids=["no-specimen", "no-revision", "identified-trial"],
)
def test_a_trial_due_by_the_sealed_requirements_needs_its_revision_and_specimen(
    root: Path, trial: dict, allowed: bool
) -> None:
    for label in ("v1", "v2"):
        path = root / "versions" / label / "record" / "requirements.yaml"
        sealed = yaml.safe_load(path.read_text())
        sealed["requirements"][1]["verification"]["trial"] = "freeze"
        path.write_text(yaml.safe_dump(sealed, sort_keys=False))
        seal_version(root, label)
    confirmed(root)
    add_to_hybrid_record(
        root, "trials", [{"version": "v2", "requirement": "REQ-002", "result": "pass"} | trial]
    )
    reasons = fresh(root).hybrid_freeze("v2").reasons
    assert reasons == (() if allowed else ("trial missing before freeze: REQ-002",))


def test_a_migrated_approval_blocks_the_freeze_until_the_owner_confirms_it(root: Path) -> None:
    replay = fresh(root)
    assert approve(replay, "brief", "v1", 6).allowed
    assert replay.hybrid_freeze("v2").reasons == (
        "not current: approach: approved on v1 (migrated from DR-002, unconfirmed)",
    )
    assert approve(replay, "approach", "v1", 7).allowed
    assert fresh(root).hybrid_freeze("v2").allowed


def _accept(
    root: Path,
    version: str = "v2",
    requirement: str = "REQ-001",
    result: str | None = None,
    bundle: str = ACCESS,
) -> None:
    """Accepts the OP_1 row of the access check, scoped as given; the disposition always names that row."""
    identity = result or next(b.identity for b in fresh(root).bundles("v2") if b.path == ACCESS)
    scope = {"requirement": requirement, "obligation": OP_1, "version": version, "bundle": bundle}
    write_decision(
        root, 20, "Access of op-1 accepted, not verified", {"accepts": scope | {"result": identity}}
    )
    disposition = {"version": version, "bundle": ACCESS, "obligation": OP_1, "requirement": "REQ-001"}
    disposition |= {"decision": "DR-020", "disposition": "accepted_not_verified"}
    add_to_hybrid_record(root, "dispositions", [disposition])


def test_an_unverified_result_accepted_by_a_scoped_decision_may_freeze(root: Path) -> None:
    edit_result(root, ACCESS, OP_1, outcome="unknown")
    assert confirmed(root).hybrid_freeze("v2").reasons == ("1 unverified results not accepted",)
    _accept(root)
    replay = fresh(root)
    assert replay.hybrid_freeze("v2").allowed
    accepted = (f"REQ-001 {OP_1} in {ACCESS}: accepted, not verified (DR-020)",)
    assert replay.accepted_not_verified("v2") == accepted


def test_an_acceptance_clears_only_the_row_it_names(root: Path) -> None:
    edit_result(root, ACCESS, OP_1, outcome="unknown")
    process = root / "checks/v2/process"
    result = read_json(process / "result.json")
    result["expected"].append({"id": OP_1, "stage": "detail"})
    result["outcomes"].append({"obligation": OP_1, "outcome": "unknown"})
    write_json(process / "result.json", result)
    edit_result(root, "checks/v2/process", OP_1, outcome="unknown")
    confirmed(root)
    _accept(root)
    replay = fresh(root)
    assert replay.hybrid_freeze("v2").reasons == ("1 unverified results not accepted",)
    assert len(replay.accepted_not_verified("v2")) == 1


def test_a_pass_is_never_shown_as_accepted(root: Path) -> None:
    confirmed(root)
    _accept(root)
    replay = fresh(root)
    refusal = f"only an unknown result can be accepted: {OP_1} reads pass (DR-020)"
    assert replay.hybrid_freeze("v2").reasons == (refusal,)
    assert replay.accepted_not_verified("v2") == ()


@pytest.mark.parametrize(
    ("scope", "refusal"),
    [
        ({"version": "v1"}, None),
        ({"requirement": "REQ-002"}, f"DR-020 doesn't cover REQ-001 {OP_1} on its current result"),
        ({"result": "0" * 64}, f"DR-020 doesn't cover REQ-001 {OP_1} on its current result"),
        ({"bundle": "checks/v2/process"}, f"DR-020 doesn't cover REQ-001 {OP_1} on its current result"),
    ],
    ids=["other-version", "other-requirement", "other-result", "other-bundle"],
)
def test_an_acceptance_that_doesnt_cover_the_current_result_doesnt_count(
    root: Path, scope: dict, refusal: str | None
) -> None:
    edit_result(root, ACCESS, OP_1, outcome="unknown")
    confirmed(root)
    _accept(root, **scope)
    replay = fresh(root)
    expected = (refusal,) if refusal else ()
    assert replay.hybrid_freeze("v2").reasons == (*expected, "1 unverified results not accepted")
    assert replay.accepted_not_verified("v2") == ()


def test_an_acceptance_without_its_decision_doesnt_count(root: Path) -> None:
    edit_result(root, ACCESS, OP_1, outcome="unknown")
    confirmed(root)
    _accept(root)
    (root / "decisions/DR-020-synthetic.md").unlink()
    reasons = fresh(root).hybrid_freeze("v2").reasons
    assert reasons == (
        "DR-020 is not an accepted decision in the record",
        "1 unverified results not accepted",
    )


def test_a_fail_accepted_by_a_decision_may_not_freeze_and_isnt_shown_accepted(root: Path) -> None:
    edit_result(root, ACCESS, OP_1, outcome="fail")
    confirmed(root)
    _accept(root)
    replay = fresh(root)
    reasons = replay.hybrid_freeze("v2").reasons
    assert f"a failed result can't be accepted: {OP_1} (DR-020)" in reasons
    assert "1 failed results" in reasons
    assert replay.accepted_not_verified("v2") == ()


@pytest.mark.parametrize(
    ("trial", "allowed"),
    [
        (None, False),
        ({"revision": "B", "specimen": "S1"}, False),
        ({"revision": "A", "specimen": ""}, False),
        ({"revision": "A", "specimen": "S1", "result": "fail"}, False),
        ({"revision": "A", "specimen": "S1"}, True),
    ],
    ids=["no-trial", "wrong-revision", "no-specimen", "failed-trial", "trial-of-the-revision"],
)
def test_a_release_that_claims_trial_evidence_needs_a_passing_trial_of_its_revision(
    root: Path, trial: dict | None, allowed: bool
) -> None:
    replay = confirmed(root)
    assert approve(replay, "freeze", "v2", 8).allowed
    add_to_hybrid_record(root, "release", {"revision": "A", "claims_trial_evidence": True})
    if trial is not None:
        add_to_hybrid_record(
            root, "trials", [{"version": "v2", "requirement": "REQ-002", "result": "pass"} | trial]
        )
    set_project_stage(root, "release")
    reasons = fresh(root).hybrid_issue("v2").reasons
    refusal = "the release claims trial evidence; no passing trial of revision A on v2 names a specimen"
    assert reasons == (() if allowed else (refusal,))


def _open_finding(root: Path, label: str) -> None:
    bundle = root / "checks" / label / "assembly-access"
    result = read_json(bundle / "result.json")
    finding = {
        "code": "assembly.access_unknown",
        "subject": {"assembly_operation": "op-1"},
        "obligation": OP_1,
    }
    result["findings"] = [finding | {"outcome": "unknown"}]
    write_json(bundle / "result.json", result)
    edit_result(root, f"checks/{label}/assembly-access", OP_1, outcome="unknown")


def test_a_rerun_on_unchanged_inputs_is_not_an_attempt(root: Path) -> None:
    _open_finding(root, "v2")
    make_candidate(root, "v2", "v3")
    make_candidate(root, "v3", "v4")
    manifest = read_json(root / "versions/v4/manifest.json")
    manifest["parts"]["SYN-0001"]["source_sha256"] = "4" * 64
    write_json(root / "versions/v4/manifest.json", manifest)
    seal_version(root, "v4")
    add_to_hybrid_record(root, "limits", {"flow.escalate_after_attempts": 2})
    replay = fresh(root)
    attempts = [(f.attempts, f.activity) for label in ("v2", "v3", "v4") for f in replay.routed[label]]
    owner = "chat (owner), after 2 attempts"
    assert attempts == [(1, "detail/cad-part-designer"), (1, "detail/cad-part-designer"), (2, owner)]


@pytest.mark.parametrize(("revision", "allowed"), [("B", False), ("A", True)])
def test_a_trial_due_before_issue_must_be_of_the_issued_revision(
    root: Path, revision: str, allowed: bool
) -> None:
    for label in ("v1", "v2"):
        path = root / "versions" / label / "record" / "requirements.yaml"
        sealed = yaml.safe_load(path.read_text())
        sealed["requirements"][1]["verification"]["trial"] = "issue"
        path.write_text(yaml.safe_dump(sealed, sort_keys=False))
        seal_version(root, label)
    replay = confirmed(root)
    assert approve(replay, "freeze", "v2", 8).allowed
    add_to_hybrid_record(root, "release", {"revision": "A", "claims_trial_evidence": False})
    trial = {
        "version": "v2",
        "requirement": "REQ-002",
        "revision": revision,
        "specimen": "S1",
        "result": "pass",
    }
    add_to_hybrid_record(root, "trials", [trial])
    set_project_stage(root, "release")
    reasons = fresh(root).hybrid_issue("v2").reasons
    assert reasons == (() if allowed else ("trial missing before issue: REQ-002",))


# The real record, opt-in

SOURCE = os.environ.get("BENCHHAND_TEST_PROJECT")
needs_record = pytest.mark.skipif(
    not SOURCE, reason="set BENCHHAND_TEST_PROJECT to a copy of the test project's hw/"
)


@pytest.fixture(scope="session")
def real(tmp_path_factory: pytest.TempPathFactory) -> Replay:
    replay = Replay(copy_record(Path(str(SOURCE)), tmp_path_factory.mktemp("record") / "hw"), load_profile())
    replay.observe_all()
    return replay


@needs_record
def test_v36_can_neither_freeze_nor_issue_in_either_model(real: Replay) -> None:
    v36 = real.assess("v36")
    assert not any(
        v.allowed for v in (v36.legacy_freeze, v36.legacy_issue, v36.hybrid_freeze, v36.hybrid_issue)
    )
    assert "stage check: freeze runs only at design_freeze; the stage is detail" in v36.legacy_freeze.reasons
    assert v36.failed == ("assembly-access",)
    assert {"2 failed results", "6 unverified results not accepted"} <= set(v36.evidence.reasons)


@needs_record
def test_the_real_versions_project_to_their_phases(real: Replay) -> None:
    phases = [real.assess(f"v{n}").phase for n in range(1, 37)]
    assert phases == ["Choose a design"] * 4 + ["Develop and verify"] * 32


@needs_record
def test_no_real_version_is_eligible_and_the_approach_is_unconfirmed(real: Replay) -> None:
    assert not any(
        real.hybrid_freeze(f"v{n}").allowed or real.legacy_freeze(f"v{n}").allowed for n in range(1, 37)
    )
    approach = real.latest("approach", "v36")
    assert approach is not None and approach.migrated and approach.decision == "DR-024"
    assert all(item.startswith(("interface:", "variant:")) for item in approach.changed)
