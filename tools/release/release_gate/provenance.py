# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The provenance rule of a stable tag (docs/release/candidates.md, "Promote to stable").

A stable ``vX.Y.Z`` is released only when a candidate ``rc/vX.Y.Z-rc.N`` exists whose tree equals the stable
tag's tree, and the candidate workflow's push run for that candidate tag, at that commit, finished with success.
A squash merge keeps a tree, so a candidate cut from a release branch's head proves the merged commit too.
"""

from __future__ import annotations

import json
import subprocess
from collections.abc import Callable, Sequence

from .tags import RC_TAG, STABLE, parse_tag

CANDIDATE_WORKFLOW = "release-candidate.yml"
PER_PAGE = 100
MAX_PAGES = 10

Runner = Callable[[Sequence[str]], str]


def run_command(argv: Sequence[str]) -> str:
    """Run `argv` and return its output; a non-zero exit raises RuntimeError."""
    done = subprocess.run(argv, capture_output=True, text=True, check=False, timeout=120)
    if done.returncode != 0:
        raise RuntimeError(f"{' '.join(argv)} failed: {done.stderr.strip()}")
    return done.stdout


def _run_proves(run: dict, candidate: str, sha: str) -> bool:
    """A run proves a candidate only when it is the candidate workflow's push run of that tag at that commit."""
    return (
        run.get("conclusion") == "success"
        and run.get("status") == "completed"
        and run.get("event") == "push"
        and run.get("head_sha") == sha
        and run.get("head_branch") == candidate
        and run.get("path") == f".github/workflows/{CANDIDATE_WORKFLOW}"
    )


def candidate_runs(repo: str, sha: str, runner: Runner) -> list[dict]:
    """Every completed push run of the candidate workflow at `sha`, page by page. Raises ValueError when there are
    more pages than it reads or a page isn't what the API returns."""
    runs: list[dict] = []
    for page in range(1, MAX_PAGES + 1):
        url = (
            f"repos/{repo}/actions/workflows/{CANDIDATE_WORKFLOW}/runs"
            f"?head_sha={sha}&event=push&status=completed&per_page={PER_PAGE}&page={page}"
        )
        try:
            data = json.loads(runner(["gh", "api", url]))
        except json.JSONDecodeError as err:
            raise ValueError(f"{url}: output is not JSON ({err.msg})") from err
        batch = data.get("workflow_runs") if isinstance(data, dict) else None
        if not isinstance(batch, list) or not all(isinstance(run, dict) for run in batch):
            raise ValueError(f"{url}: no workflow_runs list")
        runs += batch
        if len(batch) < PER_PAGE:
            return runs
    raise ValueError(f"more than {MAX_PAGES * PER_PAGE} candidate runs at {sha}; refusing to guess")


def _rev(runner: Runner, ref: str) -> str:
    return runner(["git", "rev-parse", "--verify", "--quiet", ref]).strip()


def check_stable(tag: str, repo: str, event_sha: str, runner: Runner = run_command) -> str:
    """The candidate tag that proves `tag`, or raise ValueError naming each candidate's miss.

    `event_sha` is the commit the workflow runs on. The tag must still point at it, so a tag moved after the
    event can't borrow this check.
    """
    release = parse_tag(tag)
    if release.kind != STABLE:
        raise ValueError(f"not a stable tag (expected vX.Y.Z): {tag}")
    stable_commit = _rev(runner, f"refs/tags/{tag}^{{commit}}")
    if stable_commit != event_sha:
        raise ValueError(f"{tag} points at {stable_commit}, not the workflow commit {event_sha}")
    stable_tree = _rev(runner, f"refs/tags/{tag}^{{tree}}")
    listed = runner(["git", "tag", "--list", f"rc/v{release.base}-rc.*"]).split()
    found = [name for name in listed if RC_TAG.fullmatch(name)]
    if not found:
        raise ValueError(f"no candidate tag rc/v{release.base}-rc.N exists")
    # Newest first, so the message leads with the closest miss.
    found.sort(key=lambda name: parse_tag(name).candidate or 0, reverse=True)
    problems: list[str] = []
    for candidate in found:
        if _rev(runner, f"refs/tags/{candidate}^{{tree}}") != stable_tree:
            problems.append(f"{candidate}: its tree differs from {tag}")
            continue
        sha = _rev(runner, f"refs/tags/{candidate}^{{commit}}")
        if any(_run_proves(run, candidate, sha) for run in candidate_runs(repo, sha, runner)):
            return candidate
        problems.append(f"{candidate}: no successful {CANDIDATE_WORKFLOW} push run of that tag at {sha}")
    raise ValueError("no passed candidate has the stable tag's tree: " + "; ".join(problems))
