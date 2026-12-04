# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The main-line check on real git checkouts: the recorded branch, another branch, a detached `HEAD`, no
recorded branch, a linked worktree, a submodule, outside git, and the `gitdir:` targets and metadata that refuse
the seal (spec 003, FR-023; research R8; plan-review S7; analyze check S7; CWE-22, CWE-59, CWE-400).

git builds the fixtures; the check itself reads the metadata and starts no process."""

from __future__ import annotations

import inspect
import os
import subprocess
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from benchhand_core.storage import ProjectLayout
from benchhand_core.storage.limits import ENTRIES
from benchhand_core.storage.mainline import (
    GIT_UNREADABLE,
    GIT_UNSUPPORTED,
    MAIN_LINE_UNSET,
    NOT_MAIN_LINE,
    MainLineCheck,
    check_main_line,
)
from benchhand_core.storage.paths import PATH_REFUSED, ProjectAnchor

_GIT_ENV = {
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_AUTHOR_NAME": "Test",
    "GIT_AUTHOR_EMAIL": "test@example.invalid",
    "GIT_COMMITTER_NAME": "Test",
    "GIT_COMMITTER_EMAIL": "test@example.invalid",
}
_SMALL_LIMIT = 64
_HEAD_MAIN = b"ref: refs/heads/main\n"


def _git(cwd: Path, *args: str) -> None:
    env = {**os.environ, **_GIT_ENV}
    subprocess.run(
        ["git", "-c", "protocol.file.allow=always", *args], cwd=cwd, env=env, check=True, capture_output=True
    )


def _repository(path: Path) -> Path:
    path.mkdir()
    _git(path, "init", "-q", "-b", "main")
    _git(path, "commit", "-q", "--allow-empty", "-m", "start")
    return path


def _check(project: Path, recorded: str | None = "main", limit: int | None = None) -> MainLineCheck:
    with ProjectAnchor.open(ProjectLayout(project)) as anchor:
        if limit is None:
            return check_main_line(anchor, recorded)
        return check_main_line(anchor, recorded, max_git_file_bytes=limit)


def _codes(check: MainLineCheck) -> list[str]:
    return [finding.code for finding in check.findings]


@pytest.fixture
def base(tmp_path: Path) -> Path:
    """`tmp_path` with its links resolved, as git writes the paths it records."""
    return tmp_path.resolve()


@pytest.fixture
def repo(base: Path) -> Path:
    return _repository(base / "repo")


@pytest.fixture
def worktree(repo: Path, base: Path) -> Path:
    """A linked worktree of `repo` on the branch `wt`; its admin folder is `repo/.git/worktrees/wt`."""
    _git(repo, "worktree", "add", "-q", "-b", "wt", str(base / "wt"))
    return base / "wt"


@pytest.fixture
def submodule(base: Path) -> Path:
    """The checkout of a submodule `sub` in `super`, on the branch `subline`; its folder is
    `super/.git/modules/sub`."""
    source = _repository(base / "source")
    superproject = _repository(base / "super")
    _git(superproject, "submodule", "add", "-q", str(source), "sub")
    _git(superproject / "sub", "switch", "-q", "-c", "subline")
    return superproject / "sub"


# --- the main line ------------------------------------------------------------------------------------------


def test_a_seal_on_the_recorded_branch_is_allowed(repo: Path) -> None:
    check = _check(repo, "main")

    assert check.allowed
    assert check.findings == ()


def test_another_branch_is_not_the_main_line_and_the_finding_names_the_recorded_branch(repo: Path) -> None:
    _git(repo, "switch", "-q", "-c", "feature-x")

    check = _check(repo, "main")

    assert not check.allowed
    assert _codes(check) == [NOT_MAIN_LINE]
    assert "main" in check.findings[0].message
    assert "feature-x" not in check.findings[0].message


def test_a_detached_head_is_not_the_main_line_even_at_the_main_line_commit(repo: Path) -> None:
    _git(repo, "switch", "-q", "--detach", "main")

    check = _check(repo, "main")

    assert _codes(check) == [NOT_MAIN_LINE]
    assert "main" in check.findings[0].message


def test_a_branch_named_like_the_full_ref_is_not_the_main_line(repo: Path) -> None:
    """The branch is compared without `refs/heads/`, so a recorded `refs/heads/main` matches no branch."""
    assert _codes(_check(repo, "refs/heads/main")) == [NOT_MAIN_LINE]


def test_in_git_with_no_recorded_branch_the_main_line_is_unset(repo: Path) -> None:
    check = _check(repo, None)

    assert _codes(check) == [MAIN_LINE_UNSET]
    assert check.findings[0].action is not None
    assert "benchhand setup" in check.findings[0].action


def test_outside_git_the_seal_is_allowed_with_or_without_a_recorded_branch(project: Path) -> None:
    assert _check(project, "main").allowed
    assert _check(project, None).allowed


def test_a_linked_worktree_resolves_its_own_branch(worktree: Path) -> None:
    assert _check(worktree, "wt").allowed
    assert _codes(_check(worktree, "main")) == [NOT_MAIN_LINE]


def test_a_submodule_resolves_its_own_branch(submodule: Path) -> None:
    assert (submodule / ".git").is_file()

    assert _check(submodule, "subline").allowed
    assert _codes(_check(submodule, "main")) == [NOT_MAIN_LINE]


# --- unsupported gitdir: targets ----------------------------------------------------------------------------


def test_a_gitdir_naming_the_git_folder_of_another_repository_is_unsupported(
    project: Path, base: Path
) -> None:
    other = _repository(base / "other")
    (project / ".git").write_text(f"gitdir: {other / '.git'}\n")

    check = _check(project)

    assert _codes(check) == [GIT_UNSUPPORTED]
    assert check.findings[0].host_path == (other / ".git").as_posix()


def test_a_worktree_admin_folder_that_names_another_worktree_back_is_unsupported(
    worktree: Path, repo: Path, base: Path
) -> None:
    _git(repo, "worktree", "add", "-q", "-b", "other", str(base / "other"))
    (worktree / ".git").write_text(f"gitdir: {repo / '.git' / 'worktrees' / 'other'}\n")

    check = _check(worktree, "other")

    assert _codes(check) == [GIT_UNSUPPORTED]


def test_a_worktree_admin_folder_whose_commondir_leads_elsewhere_is_unsupported(
    worktree: Path, repo: Path
) -> None:
    (repo / ".git" / "worktrees" / "wt" / "commondir").write_text("..\n")

    assert _codes(_check(worktree, "wt")) == [GIT_UNSUPPORTED]


def test_any_other_target_with_valid_metadata_is_unsupported_and_named_with_the_home_folder(
    project: Path, base: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(base))
    target = base / "elsewhere" / "gitdir"
    target.mkdir(parents=True)
    (target / "HEAD").write_bytes(_HEAD_MAIN)
    (project / ".git").write_text(f"gitdir: {target}\n")

    check = _check(project)

    assert _codes(check) == [GIT_UNSUPPORTED]
    assert check.findings[0].host_path == "~/elsewhere/gitdir"
    assert str(base) not in check.findings[0].message


# --- refusals that never count as outside git ---------------------------------------------------------------


def _refused(check: MainLineCheck, base: Path) -> None:
    """A refusal by `version.git_unreadable` or `storage.path_refused`, never the allowed answer of a project
    outside git, and no host path in its messages."""
    assert not check.allowed
    assert check.findings[0].code in (GIT_UNREADABLE, PATH_REFUSED)
    assert set(_codes(check)) <= {GIT_UNREADABLE, PATH_REFUSED}
    assert all(str(base) not in finding.message for finding in check.findings)


@pytest.mark.parametrize(
    "content",
    [
        b"gitdir:/nowhere\n",
        b"gitdir: \n",
        b"gitdir ../repo/.git\n",
        b"",
        b"gitdir: ../repo/.git\ngitdir: ../other/.git\n",
        b"gitdir: \xff\xfe\n",
        b"gitdir: ../repo/\x1b[2J.git\n",
    ],
    ids=["no-space", "empty-path", "no-colon", "empty-file", "two-lines", "not-utf8", "control-character"],
)
def test_a_malformed_gitdir_line_is_unreadable(project: Path, base: Path, content: bytes) -> None:
    (project / ".git").write_bytes(content)

    check = _check(project)

    _refused(check, base)
    assert check.findings[0].code == GIT_UNREADABLE
    assert check.findings[0].path == ".git"


def test_a_gitdir_target_without_head_is_unreadable(worktree: Path, repo: Path, base: Path) -> None:
    (repo / ".git" / "worktrees" / "wt" / "HEAD").unlink()

    check = _check(worktree, "wt")

    _refused(check, base)
    assert "(ENOENT)" in check.findings[0].message


def test_a_gitdir_target_that_is_absent_is_unreadable(project: Path, base: Path) -> None:
    (project / ".git").write_text(f"gitdir: {base / 'gone' / '.git'}\n")

    _refused(_check(project), base)


def test_a_head_over_the_limit_is_unreadable_and_one_at_the_limit_is_read(repo: Path, base: Path) -> None:
    head = repo / ".git" / "HEAD"
    head.write_bytes(_HEAD_MAIN.ljust(_SMALL_LIMIT, b"\n"))
    assert _check(repo, limit=_SMALL_LIMIT).allowed

    head.write_bytes(_HEAD_MAIN.ljust(_SMALL_LIMIT + 1, b"\n"))
    check = _check(repo, limit=_SMALL_LIMIT)

    _refused(check, base)
    assert "read limit" in check.findings[0].message


def test_a_gitdir_file_over_the_limit_is_unreadable(worktree: Path, base: Path) -> None:
    line = (worktree / ".git").read_bytes()
    (worktree / ".git").write_bytes(line.ljust(_SMALL_LIMIT + 1, b"\n"))

    _refused(_check(worktree, "wt", limit=_SMALL_LIMIT), base)


def test_a_worktree_back_reference_over_the_limit_is_unreadable(
    worktree: Path, repo: Path, base: Path
) -> None:
    back = repo / ".git" / "worktrees" / "wt" / "gitdir"
    back.write_bytes(back.read_bytes().ljust(4096, b"\n"))

    _refused(_check(worktree, "wt", limit=len((worktree / ".git").read_bytes()) + 1), base)


@pytest.mark.parametrize(
    "content", [b"ref: refs/remotes/origin/main\n", b"ref: refs/heads/\n", b"main\n", b"0" * 39]
)
def test_a_malformed_head_is_unreadable(repo: Path, base: Path, content: bytes) -> None:
    (repo / ".git" / "HEAD").write_bytes(content)

    _refused(_check(repo), base)


def test_a_git_entry_that_is_a_link_is_refused(project: Path, repo: Path, base: Path) -> None:
    (project / ".git").symlink_to(repo / ".git")

    check = _check(project)

    _refused(check, base)
    assert PATH_REFUSED in _codes(check)


def test_a_git_file_that_is_a_link_is_refused(worktree: Path, base: Path) -> None:
    real = base / "pointer"
    (worktree / ".git").rename(real)
    (worktree / ".git").symlink_to(real)

    _refused(_check(worktree, "wt"), base)


@pytest.mark.parametrize("linked", ["repo", ".git", "worktrees", "wt"])
def test_a_link_at_any_part_of_the_gitdir_target_path_is_refused(
    worktree: Path, repo: Path, base: Path, linked: str
) -> None:
    """The target `repo/.git/worktrees/wt`, reached through a link at one of its parts, with valid metadata."""
    admin = repo / ".git" / "worktrees" / "wt"
    parts = admin.relative_to(base).parts
    index = parts.index(linked)
    real = base.joinpath(*parts[: index + 1])
    alias = real.with_name(f"{linked}-alias")
    alias.symlink_to(real)
    target = alias.joinpath(*parts[index + 1 :])
    (worktree / ".git").write_text(f"gitdir: {target}\n")

    check = _check(worktree, "wt")

    _refused(check, base)
    assert check.findings[0].code == GIT_UNREADABLE


def test_an_unreadable_git_file_is_refused_not_outside_git(worktree: Path, base: Path) -> None:
    (worktree / ".git").chmod(0)
    try:
        check = _check(worktree, "wt")
    finally:
        (worktree / ".git").chmod(0o644)

    _refused(check, base)
    assert "(EACCES)" in check.findings[0].message


def test_an_unreadable_git_folder_is_refused_not_outside_git(repo: Path, base: Path) -> None:
    (repo / ".git").chmod(0)
    try:
        check = _check(repo)
    finally:
        (repo / ".git").chmod(0o755)

    _refused(check, base)
    assert "(EACCES)" in check.findings[0].message


# --- what the check opens and starts ------------------------------------------------------------------------


@pytest.fixture
def opened(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[str]]:
    """Every name `os.open` is given while the check runs, after its project anchor is open."""
    names: list[str] = []
    real_open = os.open

    def recording(path: str | os.PathLike[str], flags: int, *args: object, **kwargs: object) -> int:
        names.append(os.fspath(path))
        return real_open(path, flags, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(os, "open", recording)
    yield names


def _check_recording(project: Path, recorded: str, opened: list[str]) -> MainLineCheck:
    with ProjectAnchor.open(ProjectLayout(project)) as anchor:
        opened.clear()
        return check_main_line(anchor, recorded)


def test_a_worktree_check_opens_only_the_git_file_its_target_and_the_three_files(
    worktree: Path, repo: Path, opened: list[str]
) -> None:
    assert _check_recording(worktree, "wt", opened).allowed

    admin = str(repo / ".git" / "worktrees" / "wt")
    assert sorted(opened) == sorted([".git", admin, "gitdir", "commondir", "HEAD"])


def test_a_submodule_check_opens_only_the_git_file_its_target_and_head(
    submodule: Path, base: Path, opened: list[str]
) -> None:
    assert _check_recording(submodule, "subline", opened).allowed

    assert sorted(opened) == sorted([".git", str(base / "super" / ".git" / "modules" / "sub"), "HEAD"])


def test_an_unsupported_target_is_opened_but_nothing_under_it_is_read(
    project: Path, base: Path, opened: list[str]
) -> None:
    other = _repository(base / "other")
    (project / ".git").write_text(f"gitdir: {other / '.git'}\n")

    assert _codes(_check_recording(project, "main", opened)) == [GIT_UNSUPPORTED]
    assert opened == [".git", str(other / ".git")]


def test_a_git_folder_check_opens_only_the_git_folder_and_head(repo: Path, opened: list[str]) -> None:
    assert _check_recording(repo, "main", opened).allowed

    assert opened == [".git", "HEAD"]


def _no_process(*args: object, **kwargs: object) -> None:
    raise AssertionError("the main-line check started a process")


@pytest.mark.parametrize("fixture", ["repo", "worktree", "submodule"])
def test_the_check_starts_no_process(
    fixture: str, request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> None:
    project: Path = request.getfixturevalue(fixture)
    recorded = {"repo": "main", "worktree": "wt", "submodule": "subline"}[fixture]
    starters: list[tuple[object, str]] = [
        (subprocess, "Popen"),
        (os, "posix_spawn"),
        (os, "posix_spawnp"),
        (os, "fork"),
        (os, "system"),
        (os, "execv"),
        (os, "execve"),
    ]
    for owner, name in starters:
        monkeypatch.setattr(owner, name, _no_process)

    assert _check(project, recorded).allowed


# --- the limit ----------------------------------------------------------------------------------------------


def test_the_git_file_limit_is_the_registry_entry_of_research_r18() -> None:
    entry = ENTRIES["storage.max_git_file_bytes"]
    default: Callable[..., MainLineCheck] = check_main_line

    assert (entry.default, entry.ceiling, entry.project_may_raise) == (65_536, 1_048_576, False)
    assert inspect.signature(default).parameters["max_git_file_bytes"].default == 65_536
