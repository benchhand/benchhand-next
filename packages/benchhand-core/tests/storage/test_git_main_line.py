# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The main-line check reads the current branch through real git (spec 003, FR-023; security cut S8)."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest
from benchhand_core.storage.git import (
    GIT_UNAVAILABLE,
    MAIN_LINE_UNSET,
    NOT_A_REPOSITORY,
    NOT_MAIN_LINE,
    GitUnavailable,
    check_main_line,
    current_branch,
)

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")

_IDENTITY = ("-c", "user.name=Test", "-c", "user.email=test@example.invalid", "-c", "commit.gpgsign=false")


@pytest.fixture(autouse=True)
def _plain_git_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Git reads its repository from the environment first; a developer's own settings must not leak in."""
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE"):
        monkeypatch.delenv(name, raising=False)


def _git(folder: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(folder), *_IDENTITY, *args], capture_output=True, text=True, check=True
    )
    return done.stdout.strip()


def _repository(folder: Path, branch: str = "main") -> Path:
    """A repository at `folder` with one commit, on `branch`."""
    folder.mkdir(parents=True, exist_ok=True)
    _git(folder, "init", "-q", "-b", branch)
    _git(folder, "commit", "-q", "--allow-empty", "-m", "first")
    return folder


def _codes(root: Path, recorded: str | None) -> list[str]:
    return [finding.code for finding in check_main_line(root, recorded).findings]


def test_a_seal_on_the_recorded_branch_is_allowed_from_the_repository_or_a_folder_below_it(
    tmp_path: Path,
) -> None:
    root = _repository(tmp_path / "project")
    folder = root / "design"
    folder.mkdir()

    assert current_branch(root) == "main"
    assert check_main_line(root, "main").allowed
    assert check_main_line(folder, "main").allowed


def test_a_seal_on_another_branch_is_refused_naming_the_recorded_branch(tmp_path: Path) -> None:
    root = _repository(tmp_path / "project")
    _git(root, "switch", "-q", "-c", "feature")

    (finding,) = check_main_line(root, "main").findings

    assert finding.code == NOT_MAIN_LINE
    assert "another branch" in finding.message
    assert "main" in finding.message


def test_a_seal_on_a_detached_head_is_refused_naming_the_recorded_branch(tmp_path: Path) -> None:
    root = _repository(tmp_path / "project")
    _git(root, "checkout", "-q", "--detach")

    (finding,) = check_main_line(root, "main").findings

    assert current_branch(root) is None
    assert finding.code == NOT_MAIN_LINE
    assert "detached" in finding.message
    assert "main" in finding.message


def test_a_seal_with_no_recorded_main_line_in_git_is_refused(tmp_path: Path) -> None:
    root = _repository(tmp_path / "project")

    assert _codes(root, None) == [MAIN_LINE_UNSET]


def test_a_folder_with_no_git_entry_above_it_counts_as_on_the_main_line(tmp_path: Path) -> None:
    root = tmp_path / "project"
    root.mkdir()

    assert current_branch(root) is NOT_A_REPOSITORY
    assert check_main_line(root, None).allowed
    assert check_main_line(root, "main").allowed


def test_a_git_environment_override_stops_a_folder_counting_as_a_non_repository(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "project"
    root.mkdir()
    repository = _repository(tmp_path / "elsewhere", branch="trunk")
    monkeypatch.setenv("GIT_DIR", str(repository / ".git"))

    assert current_branch(root) == "trunk"


def test_a_git_entry_with_no_git_executable_is_refused_not_treated_as_outside_git(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _repository(tmp_path / "project")
    empty = tmp_path / "empty-path"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))

    (finding,) = check_main_line(root, "main").findings

    assert finding.code == GIT_UNAVAILABLE
    assert finding.action is not None
    assert "git" in finding.action


def test_a_git_that_times_out_is_refused_as_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _repository(tmp_path / "project")
    seen: dict[str, object] = {}

    def slow(argv: list[str], **options: object) -> object:
        seen.update(argv=argv, **options)
        raise subprocess.TimeoutExpired(argv, 5)

    monkeypatch.setattr(subprocess, "run", slow)

    with pytest.raises(GitUnavailable):
        current_branch(root)
    assert _codes(root, "main") == [GIT_UNAVAILABLE]
    assert seen["timeout"] == 5
    assert seen["argv"] == ["git", "-C", str(root), "symbolic-ref", "-q", "HEAD"]


def test_a_git_that_fails_is_refused_as_unavailable(tmp_path: Path) -> None:
    root = tmp_path / "project"
    (root / ".git").mkdir(parents=True)

    assert _codes(root, "main") == [GIT_UNAVAILABLE]


def test_a_branch_is_read_through_its_full_ref_when_its_short_name_is_ambiguous(tmp_path: Path) -> None:
    root = _repository(tmp_path / "project")
    _git(root, "switch", "-q", "-c", "heads/x")

    assert current_branch(root) == "heads/x"
    assert _codes(root, "x") == [NOT_MAIN_LINE]
    assert check_main_line(root, "heads/x").allowed

    _git(root, "switch", "-q", "-c", "release")
    _git(root, "tag", "main")

    assert current_branch(root) == "release"
    assert _codes(root, "main") == [NOT_MAIN_LINE]
