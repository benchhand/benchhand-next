# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The provenance rule of a stable tag (tools/release/release_gate/provenance.py), and the workflow it looks up."""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path

import pytest
import yaml
from release_gate import provenance
from release_gate.provenance import CANDIDATE_WORKFLOW, check_stable

ROOT = Path(__file__).resolve().parents[1]
REPO = "benchhand/benchhand-next"
STABLE_SHA, RC1_SHA, RC2_SHA = "a" * 40, "b" * 40, "c" * 40


def passed_run(tag: str, sha: str, **changes: object) -> dict:
    run = {
        "conclusion": "success",
        "status": "completed",
        "event": "push",
        "head_sha": sha,
        "head_branch": tag,
        "path": f".github/workflows/{CANDIDATE_WORKFLOW}",
    }
    return run | changes


class Repo:
    """git and gh answers for a stable tag v0.3.0 and two candidates of it."""

    def __init__(self, *, rc2_tree: str = "tree-stable", runs: dict[str, list[dict]] | None = None) -> None:
        self.refs = {
            "refs/tags/v0.3.0^{commit}": STABLE_SHA,
            "refs/tags/v0.3.0^{tree}": "tree-stable",
            "refs/tags/rc/v0.3.0-rc.1^{commit}": RC1_SHA,
            "refs/tags/rc/v0.3.0-rc.1^{tree}": "tree-old",
            "refs/tags/rc/v0.3.0-rc.2^{commit}": RC2_SHA,
            "refs/tags/rc/v0.3.0-rc.2^{tree}": rc2_tree,
        }
        self.tags = ["rc/v0.3.0-rc.1", "rc/v0.3.0-rc.2", "rc/v0.3.0-rc.x"]
        self.runs = runs if runs is not None else {RC2_SHA: [passed_run("rc/v0.3.0-rc.2", RC2_SHA)]}

    def __call__(self, argv: Sequence[str]) -> str:
        if argv[:2] == ["git", "rev-parse"]:
            return self.refs[argv[-1]] + "\n"
        if argv[:2] == ["git", "tag"]:
            return "\n".join(self.tags) + "\n"
        if argv[:2] == ["gh", "api"]:
            sha = argv[2].split("head_sha=")[1].split("&")[0]
            return json.dumps({"workflow_runs": self.runs.get(sha, [])})
        raise AssertionError(argv)


def test_a_stable_tag_is_proved_by_a_passed_candidate_with_its_tree() -> None:
    assert check_stable("v0.3.0", REPO, STABLE_SHA, Repo()) == "rc/v0.3.0-rc.2"


def test_a_candidate_with_another_tree_proves_nothing() -> None:
    with pytest.raises(ValueError) as refused:
        check_stable("v0.3.0", REPO, STABLE_SHA, Repo(rc2_tree="tree-other"))
    assert str(refused.value) == (
        "no passed candidate has the stable tag's tree: rc/v0.3.0-rc.2: its tree differs from v0.3.0; "
        "rc/v0.3.0-rc.1: its tree differs from v0.3.0"
    )


@pytest.mark.parametrize(
    "change",
    [
        {"conclusion": "failure"},
        {"status": "in_progress"},
        {"event": "workflow_dispatch"},
        {"head_branch": "main"},
        {"head_sha": RC1_SHA},
        {"path": ".github/workflows/ci.yml"},
    ],
)
def test_only_the_candidate_workflows_passed_push_run_of_that_tag_counts(change: dict) -> None:
    runs = {RC2_SHA: [passed_run("rc/v0.3.0-rc.2", RC2_SHA, **change)]}
    with pytest.raises(ValueError, match="rc/v0.3.0-rc.2: no successful release-candidate.yml push run"):
        check_stable("v0.3.0", REPO, STABLE_SHA, Repo(runs=runs))


def test_a_tag_moved_after_the_event_is_refused() -> None:
    with pytest.raises(ValueError, match="points at a+, not the workflow commit d+"):
        check_stable("v0.3.0", REPO, "d" * 40, Repo())


def test_a_stable_tag_without_a_candidate_is_refused() -> None:
    repo = Repo()
    repo.tags = []
    with pytest.raises(ValueError, match=r"no candidate tag rc/v0.3.0-rc.N exists"):
        check_stable("v0.3.0", REPO, STABLE_SHA, repo)


def test_a_candidate_tag_is_not_promoted() -> None:
    with pytest.raises(ValueError, match="not a stable tag"):
        check_stable("rc/v0.3.0-rc.2", REPO, RC2_SHA, Repo())


def test_more_runs_than_it_reads_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(provenance, "PER_PAGE", 1)
    monkeypatch.setattr(provenance, "MAX_PAGES", 2)
    runs = {RC2_SHA: [passed_run("rc/v0.3.0-rc.2", RC2_SHA, conclusion="failure")]}
    with pytest.raises(ValueError, match="more than 2 candidate runs"):
        check_stable("v0.3.0", REPO, STABLE_SHA, Repo(runs=runs))


def test_the_candidate_workflow_runs_on_the_tags_the_rule_looks_up() -> None:
    workflow = yaml.safe_load((ROOT / ".github/workflows" / CANDIDATE_WORKFLOW).read_text(encoding="utf-8"))
    # PyYAML reads the `on:` key as True.
    tags = workflow[True]["push"]["tags"]
    assert tags == ["rc/v[0-9]*", "v[0-9]*"]
