# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The phase replay (tools/replay) on a copy of the gem-harness-anchor record, under both flow models.

The real record is the test project at ``~/personal/dev/benchhand-test-project/hw`` (or
``$BENCHHAND_TEST_PROJECT``). It is copied once per session and never written. Each regression edits its own
copy: it builds a synthetic candidate ``v37`` from v36, with every run rebound to the new version, then breaks
the one thing the case is about. Without the test project the tests that need it skip.
"""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest
import yaml
from phase_replay.profile import HYBRID_PROFILE, load_profile
from phase_replay.record import copy_record, sha256_file
from phase_replay.replay import HYBRID_RECORD, Replay

SOURCE = Path(
    os.environ.get("BENCHHAND_TEST_PROJECT", Path.home() / "personal/dev/benchhand-test-project/hw")
)
needs_record = pytest.mark.skipif(not SOURCE.is_dir(), reason=f"the test project record is not at {SOURCE}")

ACCESS_FAILS = ("assembly.access@op:s-tie-1", "assembly.access@op:s-tie-2")


@pytest.fixture(scope="session")
def slim_copy(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return copy_record(SOURCE, tmp_path_factory.mktemp("record") / "hw")


@pytest.fixture(scope="session")
def replayed(slim_copy: Path) -> Replay:
    replay = Replay(slim_copy, load_profile())
    replay.observe_all()
    return replay


@pytest.fixture
def record(slim_copy: Path, tmp_path: Path) -> Path:
    """A per-test copy that hard-links the session copy. Every edit below writes a new file or one under the
    synthetic candidate, which make_candidate copies, so no edit writes through a link."""
    return Path(shutil.copytree(slim_copy, tmp_path / "hw", symlinks=True, copy_function=os.link))


def _write_json(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, indent=2))


def _rebind(bundle: Path, sha: str, keep: tuple[str, ...]) -> None:
    """Binds a copied run to the candidate and turns every result but those in ``keep`` into a pass."""
    manifest = json.loads((bundle / "manifest.json").read_text())
    result_path = bundle / "result.json"
    result = json.loads(result_path.read_text()) if result_path.is_file() else {}
    for outcome in result.get("outcomes", []):
        if outcome["obligation"] not in keep and outcome["outcome"] in ("fail", "unknown"):
            outcome["outcome"] = "pass"
    if "outcomes" in result:
        result["findings"] = [f for f in result["findings"] if f.get("obligation") in keep]
        worst = {o["outcome"] for o in result["outcomes"]}
        result["result"] = next((r for r in ("fail", "unknown") if r in worst), "pass")
        _write_json(result_path, result)
    manifest["version_manifest_sha256"] = sha
    manifest["status"] = result.get("result", "pass")
    _write_json(bundle / "manifest.json", manifest)


def make_candidate(
    root: Path, label: str = "v37", keep: tuple[str, ...] = (), skip: tuple[str, ...] = ()
) -> str:
    """Seals ``label`` as a copy of v36 whose runs all pass, except the obligations in ``keep``.

    It adds the process run (from v19) and the stop-reaction run (from v10) that v36 lacks, and leaves out
    the run kinds in ``skip``.
    """
    shutil.copytree(root / "versions" / "v36", root / "versions" / label)
    manifest_path = root / "versions" / label / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest |= {"label": label, "number": int(label[1:])}
    _write_json(manifest_path, manifest)
    sha = sha256_file(manifest_path)
    sources = [
        (top, b) for top in ("checks", "motion", "drawings") for b in sorted((root / top / "v36").iterdir())
    ]
    sources += [
        ("checks", root / "checks" / "v19" / "process"),
        ("checks", root / "checks" / "v10" / "stop-reaction"),
    ]
    for top, bundle in sources:
        kind = bundle.name if top == "checks" else top
        if kind in skip or not (bundle / "manifest.json").is_file():
            continue
        target = Path(shutil.copytree(bundle, root / top / label / bundle.name))
        _rebind(target, sha, keep)
    return label


def set_stage(root: Path, label: str, stage: str) -> None:
    path = root / "versions" / label / "record" / "product.yaml"
    product = yaml.safe_load(path.read_text())
    product["flow"]["stage"] = stage
    path.write_text(yaml.safe_dump(product, sort_keys=False))


def add_to_hybrid_record(root: Path, key: str, entries: list[dict] | dict) -> None:
    path = root / HYBRID_RECORD
    data = yaml.safe_load(path.read_text()) if path.is_file() else {}
    data = data or {}
    if isinstance(entries, dict):
        data[key] = entries
    else:
        data.setdefault(key, []).extend(entries)
    path.write_text(yaml.safe_dump(data, sort_keys=False))


def replay_of(root: Path) -> Replay:
    replay = Replay(root, load_profile())
    replay.observe_all()
    return replay


def test_copy_refuses_a_destination_inside_the_record(tmp_path: Path) -> None:
    (tmp_path / "hw").mkdir()
    with pytest.raises(ValueError, match="outside the record"):
        copy_record(tmp_path / "hw", tmp_path / "hw" / "copy")


def test_a_profile_that_leaves_a_stage_without_a_phase_is_refused(tmp_path: Path) -> None:
    draft = yaml.safe_load(HYBRID_PROFILE.read_text())
    draft["phases"][0]["stages"].remove("intent")
    (tmp_path / "hybrid.yaml").write_text(yaml.safe_dump(draft))
    with pytest.raises(ValueError, match=r"miss stages \['intent'\]"):
        load_profile(hybrid=tmp_path / "hybrid.yaml")


@needs_record
def test_v36_can_neither_freeze_nor_issue_in_either_model(replayed: Replay) -> None:
    v36 = replayed.assess("v36")
    assert not any(
        v.allowed for v in (v36.legacy_freeze, v36.legacy_issue, v36.hybrid_freeze, v36.hybrid_issue)
    )
    assert "stage check: freeze runs only at design_freeze; the stage is detail" in v36.legacy_freeze.reasons
    assert "failed on v36 (assembly-access); only a new candidate can qualify" in v36.hybrid_freeze.reasons
    assert {"2 failed results", "6 unverified results not accepted"} <= set(v36.hybrid_freeze.reasons)


@needs_record
def test_v11_to_v36_project_to_develop_and_verify(replayed: Replay) -> None:
    phases = {replayed.assess(f"v{n}").phase for n in range(11, 37)}
    assert phases == {"Develop and verify"}


@needs_record
def test_layout_versions_project_to_choose_and_parts_versions_to_develop(replayed: Replay) -> None:
    assert [replayed.assess(f"v{n}").phase for n in range(1, 5)] == ["Choose a design"] * 4
    assert [replayed.assess(f"v{n}").phase for n in range(5, 11)] == ["Develop and verify"] * 6


@needs_record
def test_no_real_version_is_eligible_and_the_approach_goes_stale_after_v4(replayed: Replay) -> None:
    assessments = [replayed.assess(f"v{n}") for n in range(1, 37)]
    assert not any(a.hybrid_freeze.allowed or a.legacy_freeze.allowed for a in assessments)
    assert [c.text for c in assessments[3].commitments] == [
        "approach: approved on v4 (migrated from DR-024, unconfirmed)"
    ]
    assert assessments[35].stale == (
        "approach: approved on v4 (migrated from DR-024, unconfirmed) · 1 result changed since",
    )


@needs_record
def test_a_clean_candidate_may_freeze(record: Path) -> None:
    make_candidate(record)
    assert replay_of(record).assess("v37").hybrid_freeze.reasons == ()


@needs_record
def test_a_missing_expected_run_refuses_freeze_that_legacy_allows(record: Path) -> None:
    make_candidate(record, skip=("process",))
    set_stage(record, "v37", "design_freeze")
    for n, gate in ((901, "DETAIL"), (902, "ANALYSIS")):
        (record / "decisions" / f"DR-{n}-synthetic.md").write_text(
            f"---\nstatus: accepted\n---\n\n# {gate} gate on v37\n"
        )
    v37 = replay_of(record).assess("v37")
    assert v37.hybrid_freeze.reasons == ("expected run missing: process",)
    assert v37.legacy_freeze.allowed


@needs_record
def test_a_failed_version_rerun_and_waived_stays_ineligible(record: Path) -> None:
    make_candidate(record, keep=ACCESS_FAILS)
    replay = replay_of(record)
    for bundle in (record / "checks" / "v37").iterdir():
        _rebind(bundle, sha256_file(record / "versions" / "v37" / "manifest.json"), ())
    waivers = [
        {"version": "v37", "obligation": ob, "disposition": "waived", "decision": "DR-903"}
        for ob in ACCESS_FAILS
    ]
    add_to_hybrid_record(record, "dispositions", waivers)
    replay.observe("v37")
    assert replay.assess("v37").hybrid_freeze.reasons == (
        "failed on v37 (assembly-access); only a new candidate can qualify",
    )
    make_candidate(record, label="v38")
    replay.observe("v38")
    assert replay.assess("v38").hybrid_freeze.allowed


@needs_record
def test_a_changed_output_marks_freeze_stale(record: Path) -> None:
    make_candidate(record)
    set_stage(record, "v37", "design_freeze")
    replay = replay_of(record)
    assert replay.commit("freeze", "v37", "DR-904").allowed
    assert replay.assess("v37").phase == "Issue a revision"
    output = record / "versions" / "v37" / "manufacturing" / "GHA-0001" / "part.3mf"
    regenerated = output.read_bytes() + b"\n"
    output.unlink()
    output.write_bytes(regenerated)
    v37 = replay.assess("v37")
    assert v37.stale == ("freeze: approved on v37 (DR-904) · 1 result changed since",)
    assert v37.phase == "Develop and verify"
    assert "the freeze on v37 is stale: 1 results changed" in v37.hybrid_issue.reasons


@needs_record
def test_a_trial_claimed_at_release_without_trial_evidence_is_refused(record: Path) -> None:
    make_candidate(record)
    replay = replay_of(record)
    assert replay.commit("freeze", "v37", "DR-905").allowed
    add_to_hybrid_record(record, "release", {"revision": "A", "claims_trial_evidence": True})
    refused = replay.commit("issue", "v37", "DR-906")
    assert refused.reasons == (
        "the release claims trial evidence; no trial of revision A on v37 names a specimen",
    )
    trial = {"version": "v37", "revision": "A", "specimen": "S1", "requirement": "REQ-007", "result": "pass"}
    add_to_hybrid_record(record, "trials", [trial])
    assert replay.commit("issue", "v37", "DR-906").allowed


@needs_record
def test_an_unverified_result_accepted_by_decision_may_freeze(record: Path) -> None:
    unknown = "assembly.access@op:s-bolt"
    make_candidate(record, keep=(unknown,))
    accepted = {"version": "v37", "obligation": unknown, "requirement": "REQ-004", "decision": "DR-907"}
    add_to_hybrid_record(record, "dispositions", [accepted | {"version": "v36"}])
    assert replay_of(record).assess("v37").hybrid_freeze.reasons == ("1 unverified results not accepted",)
    add_to_hybrid_record(record, "dispositions", [accepted | {"disposition": "accepted_not_verified"}])
    v37 = replay_of(record).assess("v37")
    assert v37.hybrid_freeze.allowed
    assert v37.accepted_not_verified == (f"REQ-004 {unknown}: accepted, not verified (DR-907)",)


@needs_record
def test_a_fail_accepted_by_decision_may_not_freeze(record: Path) -> None:
    make_candidate(record, keep=ACCESS_FAILS[:1])
    accepted = {
        "version": "v37",
        "obligation": ACCESS_FAILS[0],
        "requirement": "REQ-004",
        "decision": "DR-908",
    }
    add_to_hybrid_record(record, "dispositions", [accepted | {"disposition": "accepted_not_verified"}])
    reasons = replay_of(record).assess("v37").hybrid_freeze.reasons
    assert f"a failed result can't be accepted: {ACCESS_FAILS[0]} (DR-908)" in reasons
    assert "1 failed results" in reasons
