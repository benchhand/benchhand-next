# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Judge each path a ledger cites against the project's filesystem and git: the observation half of the path
rules (prototype evidence_paths.py `ProjectPaths`, lines 112-163, at release.toml reference_commit 412b5d9).

Only the reader calls this; the assessment reads the verdicts it returns
(benchhand_core.record.evidence.paths).
"""

from __future__ import annotations

import os
import re
import subprocess
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from benchhand_core.record import documents
from benchhand_core.record.evidence.paths import (
    BUNDLE_KINDS,
    HOME,
    SEALED_ROOT,
    PathQuery,
    Verdict,
    project_location,
)
from benchhand_core.record.evidence.problems import refused

# STUB(bhn-9rr9): a record-managed result location is a sealed bundle below hw/ until that bead lands.
_MANAGED_VERSION = re.compile(rf"^{SEALED_ROOT}/versions/v[1-9][0-9]*/.+")
_VERSION = re.compile(r"v[1-9][0-9]*")
# A relative citation names a file below the authored record, else a sealed bundle below SEALED_ROOT: the
# legacy root is a fallback for recognised sealed history only, so a stale authored copy left under hw/ never
# stands in for a file missing from design/ (FR-005).
_RECORD_ROOTS = (f"{documents.DESIGN}/", f"{SEALED_ROOT}/")


@dataclass(frozen=True)
class GitView:
    """What git says about the project root. `tracked` lists the files a work tree tracks (empty for a work
    tree with no tracked files, which then refuses every unmanaged citation, as the prototype does);
    `not_worktree` is set when git confirmed the root is no work tree and no .git exists at it or above it,
    so only the layout and scratch rules apply; `unavailable` says why git could not be read (no git, an
    unreadable index, a broken .git), which refuses every unmanaged citation instead of letting it through."""

    tracked: frozenset[str] = frozenset()
    not_worktree: bool = False
    unavailable: str | None = None


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[bytes]:
    env = {**os.environ, "LC_ALL": "C"}  # the not-a-repository message is matched in English
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, check=False, env=env)


def _marker_place(levels: int) -> str:
    """Where a .git is, relative to the project root: its own, or a number of folders above it."""
    return "the project root's .git" if levels == 0 else f"the .git {levels} folder(s) above the project root"


def _git_marker(root: Path) -> str | None:
    """The first .git at `root` or an ancestor up to the filesystem root, the directories git's discovery
    walks; or why one could not be looked for. None when there is no .git anywhere. It is named by its place
    relative to the root, never by its path, which is a host path."""
    start = root.resolve()
    for levels, directory in enumerate((start, *start.parents)):
        try:
            (directory / ".git").lstat()
        except FileNotFoundError:
            continue
        except OSError as error:
            return f"{_marker_place(levels)} cannot be read: {refused(error)}"
        return f"{_marker_place(levels)} exists"
    return None


def git_view(root: Path) -> GitView:
    """Observe git at `root` (evidence_paths.py:119-128). The prototype reads any `git ls-files` failure as
    "no work tree"; here only a rev-parse that says so, with no .git at the root or above it, is. git says the
    same of a .git that does not resolve (a gitfile naming a missing directory: setup.c
    READ_GITFILE_ERR_NOT_A_REPO), which leaves git unavailable, as does any other failure. The reason names git's
    exit status, never its output, which can name a host path."""
    try:
        inside = _git(root, "rev-parse", "--is-inside-work-tree")
    except OSError as error:
        return GitView(unavailable=f"git cannot run: {refused(error)}")
    stderr = inside.stderr.decode("utf-8", "replace").strip()
    if inside.returncode != 0 and "not a git repository" in stderr:
        marker = _git_marker(root)
        if marker is None:
            return GitView(not_worktree=True)
        return GitView(unavailable=f"git says the root is in no git repository, but {marker}")
    if inside.returncode != 0 or inside.stdout.strip() != b"true":
        return GitView(
            unavailable=f"git rev-parse --is-inside-work-tree did not say true (exit status {inside.returncode})"
        )
    listed = _git(root, "ls-files", "-z")
    if listed.returncode != 0:
        return GitView(unavailable=f"git ls-files failed (exit status {listed.returncode})")
    return GitView(frozenset(name for name in listed.stdout.decode("utf-8", "replace").split("\0") if name))


def managed(rel: str) -> bool:
    """A record-managed result location: a sealed hw/versions/<V>/ or a bundle hw/<kind>/<V>/<S>/."""
    parts = PurePosixPath(rel).parts
    if any(part.startswith(".") for part in parts):
        return False
    if _MANAGED_VERSION.match(rel):
        return True
    if len(parts) < 4 or parts[0] != SEALED_ROOT or parts[1] not in BUNDLE_KINDS:
        return False
    return _VERSION.fullmatch(parts[2]) is not None


class PathJudge:
    """The inside rule for one project root (evidence_paths.py:112)."""

    def __init__(self, root: Path, git: GitView) -> None:
        self.root = Path(root).resolve()
        self.git = git

    def _is_tracked(self, rel: str) -> bool:
        tracked = self.git.tracked
        return rel in tracked or any(name.startswith(f"{rel}/") for name in tracked)

    def judge(self, query: PathQuery) -> Verdict:
        """evidence_paths.py:135 `judge`. A structured path that does not exist is not refused here: the
        inventory reports it missing."""
        cited = query.cited
        if cited.startswith("~"):
            return Verdict(None, HOME)
        candidates = [cited]
        if not query.structured and not cited.startswith(("/", "..", ".cad-work", *_RECORD_ROOTS)):
            candidates.append(f"{documents.DESIGN}/{cited}")
            if managed(f"{SEALED_ROOT}/{cited}"):
                candidates.append(f"{SEALED_ROOT}/{cited}")
        resolved = [(self.root / c).resolve() for c in candidates]
        full = next((found for found in resolved if found.exists()), (self.root / cited).resolve())
        location = project_location(self.root, cited, full)
        if location.problem is not None or location.rel is None:
            return Verdict(location.rel, location.problem)
        rel = location.rel
        is_managed = managed(rel)
        if not full.exists():
            return Verdict(rel, None if query.structured else "does not exist", is_managed)
        if is_managed or self.git.not_worktree:
            return Verdict(rel, None, is_managed)
        if self.git.unavailable is not None:
            return Verdict(
                rel, f"cannot be checked against git ({self.git.unavailable}) and is not a record result"
            )
        if not self._is_tracked(rel):
            return Verdict(rel, "is not tracked by git and not a record result")
        return Verdict(rel, None, is_managed)


def judge_all(root: Path, queries: Iterable[PathQuery]) -> dict[PathQuery, Verdict]:
    judge = PathJudge(root, git_view(root))
    return {query: judge.judge(query) for query in sorted(queries, key=lambda q: (q.cited, q.structured))}
