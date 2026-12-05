# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The main-line check on real git checkouts: the recorded branch, another branch, a detached `HEAD`, no
recorded branch, a linked worktree, a submodule, outside git, and the `gitdir:` targets and metadata that refuse
the seal (spec 003, FR-023; research R8; plan-review S7; analyze check S7; CWE-22, CWE-59, CWE-400).

git builds the fixtures; the check itself reads the metadata and starts no process."""

from __future__ import annotations

import builtins
import inspect
import io
import os
import shutil
import subprocess
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path
from typing import Any

import pytest
from benchhand_core.storage import ProjectLayout
from benchhand_core.storage._gitconfig import parse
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
_MALFORMED = "is malformed"
# A config within `_SMALL_LIMIT`, so a test of another file's read limit isn't refused for the config first.
_COMPACT_CONFIG = b"[core]\n\trepositoryformatversion = 0\n"


def _git(cwd: Path, *args: str) -> None:
    env = {**os.environ, **_GIT_ENV}
    subprocess.run(
        ["git", "-c", "protocol.file.allow=always", *args], cwd=cwd, env=env, check=True, capture_output=True
    )


def _git_branch(cwd: Path) -> str:
    """The current branch as git itself reads it, the oracle for the framing tests."""
    env = {**os.environ, **_GIT_ENV}
    done = subprocess.run(
        ["git", "symbolic-ref", "--short", "HEAD"], cwd=cwd, env=env, check=True, capture_output=True
    )
    return done.stdout.decode("utf-8").removesuffix("\n")


def _git_dir(cwd: Path) -> Path | None:
    """The repository git itself uses when run in `cwd`, or None when git finds none: the oracle for the bare
    git folder tests."""
    env = {**os.environ, **_GIT_ENV}
    done = subprocess.run(
        ["git", "rev-parse", "--absolute-git-dir"], cwd=cwd, env=env, check=False, capture_output=True
    )
    return Path(done.stdout.decode("utf-8").removesuffix("\n")) if done.returncode == 0 else None


def _repository(path: Path) -> Path:
    path.mkdir()
    _git(path, "init", "-q", "-b", "main")
    _git(path, "commit", "-q", "--allow-empty", "-m", "start")
    return path


def _check(
    project: Path,
    recorded: str | None = "main",
    limit: int | None = None,
    environ: Mapping[str, str] | None = None,
) -> MainLineCheck:
    """The check on `project`, with the defaults of `check_main_line` for any argument left out."""
    options: dict[str, Any] = {}
    if limit is not None:
        options["max_git_file_bytes"] = limit
    if environ is not None:
        options["environ"] = environ
    with ProjectAnchor.open(ProjectLayout(project)) as anchor:
        return check_main_line(anchor, recorded, **options)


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
    _git(repo, "switch", "-q", "-c", "trunk-7q")
    _git(repo, "switch", "-q", "-c", "feature-x")

    check = _check(repo, "trunk-7q")

    assert not check.allowed
    assert _codes(check) == [NOT_MAIN_LINE]
    assert "trunk-7q" in check.findings[0].message
    assert "feature-x" not in check.findings[0].message


def test_a_detached_head_is_not_the_main_line_even_at_the_main_line_commit(repo: Path) -> None:
    _git(repo, "switch", "-q", "-c", "trunk-7q")
    _git(repo, "switch", "-q", "--detach", "trunk-7q")

    check = _check(repo, "trunk-7q")

    assert _codes(check) == [NOT_MAIN_LINE]
    assert "trunk-7q" in check.findings[0].message


def test_a_branch_name_with_a_zero_width_joiner_is_read_and_compared(repo: Path) -> None:
    """git and the contract pattern of `storage.main_line` allow any character but ASCII controls, a space and
    `~^:?*[\\`, so a joiner is part of the name."""
    _git(repo, "switch", "-q", "-c", "trunk\u200dline")

    assert _check(repo, "trunk\u200dline").allowed
    assert _codes(_check(repo, "trunkline")) == [NOT_MAIN_LINE]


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


def test_a_submodule_whose_folder_ends_in_worktrees_and_a_name_is_a_submodule(base: Path) -> None:
    """Its git folder is `super/.git/modules/worktrees/inner`, shaped like a worktree's admin folder but with
    no back-reference: the submodule layout is judged first."""
    source = _repository(base / "source")
    superproject = _repository(base / "super")
    _git(superproject, "submodule", "add", "-q", str(source), "worktrees/inner")
    checkout = superproject / "worktrees" / "inner"
    _git(checkout, "switch", "-q", "-c", "innerline")
    assert (superproject / ".git" / "modules" / "worktrees" / "inner" / "HEAD").is_file()

    assert _check(checkout, "innerline").allowed
    assert _codes(_check(checkout, "main")) == [NOT_MAIN_LINE]


def test_a_worktree_with_relative_paths_resolves_its_own_branch(repo: Path, base: Path) -> None:
    """git's `worktree.useRelativePaths` writes the `gitdir:` line and the back-reference relative, so both are
    walked from the folder they were read in."""
    _git(
        repo, "-c", "worktree.useRelativePaths=true", "worktree", "add", "-q", "-b", "rel", str(base / "rel")
    )
    if (base / "rel" / ".git").read_text().startswith("gitdir: /"):
        pytest.skip("this git writes no relative worktree paths")

    assert _check(base / "rel", "rel").allowed
    assert _codes(_check(base / "rel", "main")) == [NOT_MAIN_LINE]


# --- a project below a repository's top level (research R8; lead ruling (b) on PR #185) ---------------------


@pytest.mark.parametrize("fixture", ["repo", "worktree", "submodule"])
def test_a_project_below_the_top_level_reads_the_nearest_git(
    fixture: str, request: pytest.FixtureRequest
) -> None:
    top: Path = request.getfixturevalue(fixture)
    recorded = {"repo": "main", "worktree": "wt", "submodule": "subline"}[fixture]
    project = top / "designs" / "bracket"
    project.mkdir(parents=True)

    assert _check(project, recorded).allowed
    assert _codes(_check(project, "trunk-7q")) == [NOT_MAIN_LINE]


def test_a_project_below_the_top_level_on_another_branch_is_not_the_main_line(repo: Path) -> None:
    project = repo / "designs" / "bracket"
    project.mkdir(parents=True)
    _git(repo, "switch", "-q", "-c", "feature-x")

    check = _check(project, "main")

    assert _codes(check) == [NOT_MAIN_LINE]
    assert check.findings[0].path is None


@pytest.mark.parametrize("breach", ["unreadable", "link", "oversized"])
def test_a_git_above_the_project_that_cant_be_read_refuses_and_is_never_outside_git(
    repo: Path, base: Path, breach: str
) -> None:
    holder = base / "holder"
    project = holder / "designs" / "bracket"
    project.mkdir(parents=True)
    if breach == "unreadable":
        (repo / ".git").rename(holder / ".git")
    elif breach == "link":
        (holder / ".git").symlink_to(repo / ".git")
    else:
        (holder / ".git").write_bytes(b"gitdir: ../repo/.git\n".ljust(_SMALL_LIMIT + 1, b"\n"))
    if breach == "unreadable":
        (holder / ".git").chmod(0)
    try:
        check = _check(project, limit=_SMALL_LIMIT)
    finally:
        if breach == "unreadable":
            (holder / ".git").chmod(0o755)

    _refused(check, base)
    assert all(finding.path is None for finding in check.findings)
    assert (PATH_REFUSED in _codes(check)) == (breach == "link")


def test_a_folder_above_the_project_that_cant_be_searched_refuses_and_is_never_outside_git(
    base: Path,
) -> None:
    """The climb can't tell whether the folder holds a `.git` or is a bare git folder, so it refuses."""
    holder = base / "holder"
    project = holder / "designs" / "bracket"
    project.mkdir(parents=True)
    with ProjectAnchor.open(ProjectLayout(project)) as anchor:
        holder.chmod(0)
        try:
            check = check_main_line(anchor, "main", environ={})
        finally:
            holder.chmod(0o755)

    _refused(check, base)
    assert "(EACCES)" in check.findings[0].message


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


def test_a_worktree_admin_folder_outside_a_worktrees_folder_is_unsupported(
    worktree: Path, repo: Path
) -> None:
    """Both pointers still name this `.git` and `<common>` back, but FR-023's layout is
    `<common>/worktrees/<name>/`."""
    moved = repo / ".git" / "elsewhere" / "wt"
    moved.parent.mkdir()
    (repo / ".git" / "worktrees" / "wt").rename(moved)
    (worktree / ".git").write_text(f"gitdir: {moved}\n")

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


def test_an_unsupported_target_is_shown_with_its_format_characters_escaped(
    project: Path, base: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A right-to-left override in a folder's name is valid in a `gitdir:` line and escaped in `host_path`."""
    monkeypatch.setenv("HOME", str(base))
    target = base / "else\u202ewhere"
    target.mkdir()
    (project / ".git").write_text(f"gitdir: {target}\n")

    check = _check(project)

    assert _codes(check) == [GIT_UNSUPPORTED]
    assert check.findings[0].host_path == "~/else%E2%80%AEwhere"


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
    (repo / ".git" / "config").write_bytes(_COMPACT_CONFIG)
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
    "content",
    [
        b"ref: refs/remotes/origin/main\n",
        b"ref: refs/heads/\n",
        b"main\n",
        b"0" * 39,
        b"ref: refs/heads/ma\x01in\n",
        b"ref: refs/heads/ma\x7fin\n",
        b"ref: refs/heads/a b\n",
        b"ref: refs/heads/main.lock\n",
        b"ref: refs/heads/a..b\n",
    ],
    ids=["remote", "no-branch", "no-ref", "short-id", "control", "delete", "space", "lock", "dot-dot"],
)
def test_a_malformed_head_is_unreadable(repo: Path, base: Path, content: bytes) -> None:
    (repo / ".git" / "HEAD").write_bytes(content)

    check = _check(repo)

    _refused(check, base)
    assert _MALFORMED in check.findings[0].message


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


def test_a_dot_dot_after_a_link_in_the_gitdir_target_is_refused(worktree: Path, base: Path) -> None:
    """`hop/..` folds to `base` only on paper: `hop` is a link, so the kernel's `..` would leave it from the
    folder it points at. The walk refuses `hop` rather than fold it away."""
    elsewhere = base / "elsewhere" / "deep"
    elsewhere.mkdir(parents=True)
    (base / "hop").symlink_to(elsewhere)
    (worktree / ".git").write_text(f"gitdir: {base}/hop/../repo/.git/worktrees/wt\n")

    check = _check(worktree, "wt")

    _refused(check, base)
    assert PATH_REFUSED in _codes(check)


@pytest.mark.parametrize("pointer", ["gitdir", "commondir"])
def test_a_worktree_pointer_through_a_link_is_refused(
    worktree: Path, repo: Path, base: Path, pointer: str
) -> None:
    """The back-reference and `commondir` are walked like the target: each names the right file or folder,
    but through the link `alias`."""
    (base / "alias").symlink_to(base)
    admin = repo / ".git" / "worktrees" / "wt"
    if pointer == "gitdir":
        (admin / "gitdir").write_text(f"{base}/alias/wt/.git\n")
    else:
        (admin / "commondir").write_text(f"{base}/alias/repo/.git\n")

    check = _check(worktree, "wt")

    _refused(check, base)
    assert PATH_REFUSED in _codes(check)


def _fd_identity(fd: int) -> tuple[int, int]:
    found = os.fstat(fd)
    return (found.st_dev, found.st_ino)


def _path_identity(path: Path) -> tuple[int, int]:
    found = path.stat()
    return (found.st_dev, found.st_ino)


def _on_open(monkeypatch: pytest.MonkeyPatch, folder: Path, act: Callable[[], object]) -> list[str]:
    """Runs `act` once, right before the check opens `folder` by its name in its parent or by its path. The
    list it returns holds the name once `act` has run."""
    real_open = os.open
    parent = _path_identity(folder.parent)
    done: list[str] = []

    def opening(path: str | os.PathLike[str], flags: int, *args: object, **kwargs: object) -> int:
        name = os.fspath(path)
        dir_fd = kwargs.get("dir_fd")
        by_name = name == folder.name and isinstance(dir_fd, int) and _fd_identity(dir_fd) == parent
        if not done and (by_name or name == str(folder)):
            act()
            done.append(name)
        return real_open(path, flags, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(os, "open", opening)
    return done


@pytest.mark.parametrize("swapped", ["repo", ".git", "worktrees", "wt"])
def test_a_target_part_swapped_for_a_link_during_the_walk_is_refused(
    worktree: Path, repo: Path, base: Path, monkeypatch: pytest.MonkeyPatch, swapped: str
) -> None:
    """Between the walk's steps another process swaps one part of `repo/.git/worktrees/wt` for a link to the
    same folder moved aside, so a check made on the path before the open would pass (CWE-367)."""
    git = repo / ".git"
    folders = {"repo": repo, ".git": git, "worktrees": git / "worktrees", "wt": git / "worktrees" / "wt"}
    folder = folders[swapped]

    def swap() -> None:
        aside = folder.with_name(f"{folder.name}-aside")
        folder.rename(aside)
        folder.symlink_to(aside)

    done = _on_open(monkeypatch, folder, swap)
    check = _check(worktree, "wt")

    assert done
    _refused(check, base)
    assert PATH_REFUSED in _codes(check)


@pytest.mark.parametrize("fixture", ["repo", "worktree"])
def test_a_git_entry_removed_after_it_was_found_is_unreadable_not_outside_git(
    fixture: str, request: pytest.FixtureRequest, base: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The `.git` folder or file is there when the check looks for it and gone when it opens it."""
    project: Path = request.getfixturevalue(fixture)
    recorded = {"repo": "main", "worktree": "wt"}[fixture]
    done = _on_open(monkeypatch, project / ".git", lambda: (project / ".git").rename(base / "gone"))

    check = _check(project, recorded)

    assert done
    _refused(check, base)
    assert check.findings[0].path == ".git"
    assert "(ENOENT)" in check.findings[0].message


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


# --- byte framing, as git frames each file (round 2, finding 1) ---------------------------------------------

_NBSP = "\u00a0"


@pytest.mark.parametrize(
    ("current", "recorded", "allowed"),
    [
        ("trunk", f"trunk{_NBSP}", False),
        (f"trunk{_NBSP}", "trunk", False),
        (f"trunk{_NBSP}", f"trunk{_NBSP}", True),
    ],
    ids=["recorded-only", "head-only", "both"],
)
def test_a_branch_ending_in_a_no_break_space_is_compared_unchanged(
    repo: Path, current: str, recorded: str, *, allowed: bool
) -> None:
    """git trims only its ASCII spaces from `HEAD`, so a trailing U+00A0, which the contract pattern of
    `storage.main_line` allows, is part of the branch name."""
    _git(repo, "switch", "-q", "-c", current)
    assert _git_branch(repo) == current

    check = _check(repo, recorded)

    assert check.allowed is allowed
    assert _codes(check) == ([] if allowed else [NOT_MAIN_LINE])


def test_a_head_with_git_spaces_after_ref_and_at_the_end_is_read(repo: Path) -> None:
    """`parse_loose_ref_contents` skips spaces and tabs after `ref:`, and `strbuf_rtrim` drops trailing ones."""
    (repo / ".git" / "HEAD").write_bytes(b"ref:\t refs/heads/main \t\r\n")

    assert _check(repo, "main").allowed


def test_a_gitdir_pointer_whose_target_ends_in_a_space_is_followed_to_that_exact_name(
    worktree: Path, repo: Path
) -> None:
    """`read_gitfile_raw` drops only trailing LF and CR, so the space is part of the target's name."""
    admin = repo / ".git" / "worktrees" / "wt"
    spaced = admin.with_name("wt ")
    admin.rename(spaced)
    (worktree / ".git").write_bytes(f"gitdir: {spaced}\n".encode())
    assert _git_branch(worktree) == "wt"

    assert _check(worktree, "wt").allowed


def test_a_commondir_ending_in_a_space_is_walked_with_it(worktree: Path, repo: Path, base: Path) -> None:
    """`get_common_dir_noenv` drops only trailing LF and CR, so `../.. ` names a folder `.. `, which is
    absent."""
    (repo / ".git" / "worktrees" / "wt" / "commondir").write_bytes(b"../.. \n")

    check = _check(worktree, "wt")

    _refused(check, base)
    assert "(ENOENT)" in check.findings[0].message


# --- a linked worktree of a submodule (round 2, finding 2) --------------------------------------------------


@pytest.fixture(params=["in-super", "outside"])
def submodule_worktree(submodule: Path, base: Path, request: pytest.FixtureRequest) -> Path:
    """A linked worktree of the submodule `sub` on the branch `subwt`, inside the superproject or outside it;
    its admin folder is `super/.git/modules/sub/worktrees/subwt`. Inside, its `.git` file lies below `<super>`,
    so its target also matches the submodule layout by path."""
    folder = base / "super" / "wts" if request.param == "in-super" else base
    _git(submodule, "worktree", "add", "-q", "-b", "subwt", str(folder / "subwt"))
    return folder / "subwt"


def _submodule_admin(base: Path, name: str) -> Path:
    return base / "super" / ".git" / "modules" / "sub" / "worktrees" / name


def test_a_linked_worktree_of_a_submodule_resolves_its_own_branch(
    submodule_worktree: Path, base: Path
) -> None:
    assert (_submodule_admin(base, "subwt") / "commondir").is_file()

    assert _check(submodule_worktree, "subwt").allowed
    assert _codes(_check(submodule_worktree, "subline")) == [NOT_MAIN_LINE]


def test_a_submodule_worktree_whose_back_reference_names_another_worktree_is_unsupported(
    submodule_worktree: Path, submodule: Path, base: Path
) -> None:
    _git(submodule, "worktree", "add", "-q", "-b", "other", str(base / "other"))
    (_submodule_admin(base, "subwt") / "gitdir").write_text(f"{base / 'other' / '.git'}\n")

    assert _codes(_check(submodule_worktree, "subwt")) == [GIT_UNSUPPORTED]


def test_a_submodule_worktree_with_a_malformed_commondir_is_unreadable(
    submodule_worktree: Path, base: Path
) -> None:
    (_submodule_admin(base, "subwt") / "commondir").write_bytes(b"../..\x01\n")

    check = _check(submodule_worktree, "subwt")

    _refused(check, base)
    assert check.findings[0].code == GIT_UNREADABLE
    assert _MALFORMED in check.findings[0].message


# --- git's repository signature (round 2, finding 3) --------------------------------------------------------


@pytest.mark.parametrize("enclosing", ["feature-x", "main"])
def test_a_nested_git_folder_holding_only_head_refuses_and_masks_nothing(
    repo: Path, base: Path, enclosing: str
) -> None:
    """git rejects the incomplete `.git` and goes on to the enclosing repository; the check refuses there
    rather than go on, whichever branch the enclosing repository is on."""
    if enclosing != "main":
        _git(repo, "switch", "-q", "-c", enclosing)
    project = repo / "designs" / "bracket"
    (project / ".git").mkdir(parents=True)
    (project / ".git" / "HEAD").write_bytes(_HEAD_MAIN)

    check = _check(project, "main")

    _refused(check, base)
    assert _codes(check) == [GIT_UNREADABLE]
    assert "not a complete git folder" in check.findings[0].message
    assert check.findings[0].path == ".git"


def test_a_complete_nested_repository_is_read_inside_one_on_another_branch(repo: Path) -> None:
    _git(repo, "switch", "-q", "-c", "feature-x")
    nested = _repository(repo / "nested")

    assert _check(nested, "main").allowed
    assert _codes(_check(nested, "feature-x")) == [NOT_MAIN_LINE]


@pytest.mark.parametrize("missing", ["objects", "refs"])
def test_a_submodule_folder_without_objects_or_refs_is_unreadable(
    submodule: Path, base: Path, missing: str
) -> None:
    folder = base / "super" / ".git" / "modules" / "sub" / missing
    folder.rename(folder.with_name(f"{missing}-aside"))

    check = _check(submodule, "subline")

    _refused(check, base)
    assert "not a complete git folder" in check.findings[0].message


def test_a_worktree_whose_common_folder_lacks_refs_is_unreadable(
    worktree: Path, repo: Path, base: Path
) -> None:
    (repo / ".git" / "refs").rename(repo / ".git" / "refs-aside")

    _refused(_check(worktree, "wt"), base)


@pytest.mark.parametrize("fixture", ["repo", "submodule"])
def test_a_stray_commondir_in_an_ordinary_git_folder_is_unreadable(
    fixture: str, request: pytest.FixtureRequest, base: Path
) -> None:
    project: Path = request.getfixturevalue(fixture)
    recorded = {"repo": "main", "submodule": "subline"}[fixture]
    folder = project / ".git" if fixture == "repo" else base / "super" / ".git" / "modules" / "sub"
    (folder / "commondir").write_bytes(b".\n")

    check = _check(project, recorded)

    _refused(check, base)
    assert _codes(check) == [GIT_UNREADABLE]
    assert "commondir" in check.findings[0].message


# --- positive shape only: each classification step refuses what it can't classify (bhn-ji8c r4) -------------

_NOT_AS_ROOT = pytest.mark.skipif(
    os.geteuid() == 0,
    reason="root searches any folder whatever its mode, so search permission can't be withheld when run as root",
)
_NOT_FILES = "files ref backend"
_UNCLASSIFIED = "neither a linked worktree's admin folder nor a plain git folder"


def _make(path: Path, kind: str, target: Path | None = None) -> None:
    """An entry of `kind` at `path`: a folder, a regular file, a FIFO, or a link to `target`."""
    if kind == "folder":
        path.mkdir()
    elif kind == "file":
        path.write_bytes(b"x\n")
    elif kind == "fifo":
        os.mkfifo(path)
    else:
        path.symlink_to(target or path.parent)


@_NOT_AS_ROOT
@pytest.mark.parametrize("folder", ["objects", "refs"])
@pytest.mark.parametrize("fixture", ["repo", "worktree"])
def test_a_signature_folder_without_search_permission_refuses(
    fixture: str, request: pytest.FixtureRequest, base: Path, folder: str
) -> None:
    """`is_git_directory` (setup.c) asks `access(X_OK)` of the common folder's `objects` and `refs`; without it
    git takes no repository there, so the check refuses rather than read `HEAD`."""
    project: Path = request.getfixturevalue(fixture)
    recorded = {"repo": "main", "worktree": "wt"}[fixture]
    held = base / "repo" / ".git" / folder
    held.chmod(0o600)
    try:
        assert _git_dir(project) is None
        check = _check(project, recorded)
    finally:
        held.chmod(0o755)

    _refused(check, base)
    assert _codes(check) == [GIT_UNREADABLE]
    assert "can't be searched" in check.findings[0].message


@pytest.mark.parametrize(
    ("padding", "allowed"), [(246, True), (247, False)], ids=["refs-ends-at-255", "past-255"]
)
def test_a_symbolic_head_is_taken_only_with_refs_within_its_first_255_bytes(
    repo: Path, base: Path, padding: int, *, allowed: bool
) -> None:
    """`validate_headref` (setup.c) reads 255 bytes of `HEAD` and needs `ref:`, git spaces and `refs/` within
    them; past that git takes no repository there, though its files backend would read the branch."""
    (repo / ".git" / "HEAD").write_bytes(b"ref:" + b" " * padding + b"refs/heads/main\n")
    assert (_git_dir(repo) == repo / ".git") is allowed

    check = _check(repo, "main")

    assert check.allowed is allowed
    if not allowed:
        _refused(check, base)
        assert _codes(check) == [GIT_UNREADABLE]
        assert "first 255 bytes" in check.findings[0].message


def test_a_head_whose_ref_prefix_starts_after_byte_255_refuses(repo: Path, base: Path) -> None:
    (repo / ".git" / "HEAD").write_bytes(b" " * 256 + _HEAD_MAIN)
    assert _git_dir(repo) is None

    check = _check(repo, "main")

    _refused(check, base)
    assert _codes(check) == [GIT_UNREADABLE]


def test_a_reftable_repository_refuses_even_with_the_recorded_branch_in_head(base: Path) -> None:
    """git's reftable backend keeps a `HEAD` placeholder (`ref: refs/heads/.invalid`), a `reftable` folder and
    a `refs/heads` file; the branch is in the reftable, which the check never reads."""
    repo = base / "repo"
    repo.mkdir()
    try:
        _git(repo, "init", "-q", "-b", "main", "--ref-format=reftable")
    except subprocess.CalledProcessError:
        pytest.skip("the installed git can't create a reftable repository (git 2.45 or later can)")
    _git(repo, "commit", "-q", "--allow-empty", "-m", "start")
    assert (repo / ".git" / "reftable").is_dir()
    assert _git_branch(repo) == "main"
    (repo / ".git" / "HEAD").write_bytes(_HEAD_MAIN)

    check = _check(repo, "main")

    _refused(check, base)
    assert _codes(check) == [GIT_UNREADABLE]
    assert _NOT_FILES in check.findings[0].message


@pytest.mark.parametrize("kind", ["folder", "file", "fifo", "link"])
def test_a_reftable_entry_of_any_type_in_a_files_repository_refuses(
    repo: Path, base: Path, kind: str
) -> None:
    _make(repo / ".git" / "reftable", kind, repo / ".git" / "refs")

    check = _check(repo, "main")

    _refused(check, base)
    assert _codes(check) == [GIT_UNREADABLE]
    assert _NOT_FILES in check.findings[0].message


@pytest.mark.parametrize("fixture", ["worktree", "submodule"])
def test_a_reftable_entry_in_the_common_folder_of_a_worktree_or_submodule_refuses(
    fixture: str, request: pytest.FixtureRequest, base: Path
) -> None:
    project: Path = request.getfixturevalue(fixture)
    recorded = {"worktree": "wt", "submodule": "subline"}[fixture]
    common = base / "repo" / ".git" if fixture == "worktree" else base / "super" / ".git" / "modules" / "sub"
    (common / "reftable").mkdir()

    check = _check(project, recorded)

    _refused(check, base)
    assert _NOT_FILES in check.findings[0].message


@pytest.mark.parametrize("kind", ["file", "fifo", "link", "absent"])
def test_a_refs_heads_that_is_no_folder_refuses(repo: Path, base: Path, kind: str) -> None:
    """The reftable backend writes `refs/heads` as a file; the files backend has it as a folder."""
    heads = repo / ".git" / "refs" / "heads"
    aside = heads.rename(heads.with_name("heads-aside"))
    if kind != "absent":
        _make(heads, kind, aside)

    check = _check(repo, "main")

    _refused(check, base)
    assert _codes(check) == [GIT_UNREADABLE]
    assert _NOT_FILES in check.findings[0].message


def test_a_git_entry_of_an_unknown_type_refuses(project: Path, base: Path) -> None:
    os.mkfifo(project / ".git")

    check = _check(project, "main")

    _refused(check, base)
    assert GIT_UNREADABLE in _codes(check)


@pytest.mark.parametrize(
    ("commondir", "gitdir"),
    [("file", None), (None, "file"), ("folder", "file"), ("file", "link"), ("fifo", "file")],
    ids=["commondir-only", "gitdir-only", "commondir-folder", "gitdir-link", "commondir-fifo"],
)
def test_a_worktree_admin_folder_of_an_unexpected_shape_is_unreadable(
    worktree: Path, repo: Path, base: Path, commondir: str | None, gitdir: str | None
) -> None:
    admin = repo / ".git" / "worktrees" / "wt"
    for name, kind in (("commondir", commondir), ("gitdir", gitdir)):
        if kind != "file":
            (admin / name).unlink()
        if kind not in (None, "file"):
            _make(admin / name, kind, worktree / ".git")

    check = _check(worktree, "wt")

    _refused(check, base)
    assert _codes(check) == [GIT_UNREADABLE]
    assert _UNCLASSIFIED in check.findings[0].message


@pytest.mark.parametrize("name", ["gitdir", "commondir"])
def test_a_submodule_folder_holding_one_worktree_pointer_is_unreadable(
    submodule: Path, base: Path, name: str
) -> None:
    """A submodule's folder holds neither pointer; one alone is a shape the check can't classify."""
    (base / "super" / ".git" / "modules" / "sub" / name).write_bytes(f"{submodule / '.git'}\n".encode())

    check = _check(submodule, "subline")

    _refused(check, base)
    assert _codes(check) == [GIT_UNREADABLE]
    assert _UNCLASSIFIED in check.findings[0].message


@pytest.mark.parametrize("kind", ["file", "fifo", "link"])
@pytest.mark.parametrize("folder", ["objects", "refs"])
def test_a_signature_entry_of_another_type_refuses(repo: Path, base: Path, folder: str, kind: str) -> None:
    entry = repo / ".git" / folder
    aside = entry.rename(entry.with_name(f"{folder}-aside"))
    _make(entry, kind, aside)

    check = _check(repo, "main")

    _refused(check, base)
    assert _codes(check) == [GIT_UNREADABLE]
    assert "not a complete git folder" in check.findings[0].message


@pytest.mark.parametrize("kind", ["folder", "fifo", "link"])
def test_a_head_of_another_type_refuses(repo: Path, base: Path, kind: str) -> None:
    head = repo / ".git" / "HEAD"
    aside = head.rename(head.with_name("HEAD-aside"))
    _make(head, kind, aside)

    _refused(_check(repo, "main"), base)


# --- a bare git folder on the climb, and git's environment (lead ruling 2026-12-04, bhn-ji8c r2b) -----------


def _bare(path: Path, branch: str) -> Path:
    """A bare repository at `path` whose `HEAD` names `branch`."""
    _git(path.parent, "init", "-q", "--bare", "-b", branch, str(path))
    return path


def test_a_bare_repository_folder_above_the_project_on_another_branch_refuses(base: Path) -> None:
    """git, run in the project, uses the bare folder two levels up as its repository, on `feature-x`; the check
    refuses there rather than count the project as outside git."""
    bare = _bare(base / "bare.git", "feature-x")
    project = bare / "designs" / "bracket"
    project.mkdir(parents=True)
    assert _git_dir(project) == bare

    check = _check(project, "main")

    _refused(check, base)
    assert _codes(check) == [GIT_UNREADABLE]
    assert "an enclosing folder" in check.findings[0].message
    assert check.findings[0].path is None


@pytest.mark.parametrize("where", ["own-folder", "below-it"])
def test_a_project_inside_the_own_folder_of_a_bare_repository_refuses_even_on_the_main_line(
    base: Path, where: str
) -> None:
    """The bare folder is named `.` only when it is the project folder itself, the one folder of the climb that
    is inside the project."""
    bare = _bare(base / "bare.git", "main")
    project = bare if where == "own-folder" else bare / "designs" / "bracket"
    project.mkdir(parents=True, exist_ok=True)
    assert _git_dir(project) == bare

    check = _check(project, "main")

    _refused(check, base)
    assert _codes(check) == [GIT_UNREADABLE]
    if where == "own-folder":
        assert "found at .," in check.findings[0].message
        assert check.findings[0].path == "."
    else:
        assert "an enclosing folder" in check.findings[0].message
        assert check.findings[0].path is None


@pytest.mark.parametrize("variant", ["head-link", "objects-link", "commondir"])
def test_a_bare_git_folder_git_takes_through_a_link_or_a_commondir_refuses(base: Path, variant: str) -> None:
    """git follows a link at `HEAD` or `objects`, and takes `objects` and `refs` from the folder a `commondir`
    names, so each such folder counts as a bare git folder too."""
    real = _bare(base / "real.git", "main")
    folder = base / "folder"
    folder.mkdir()
    if variant == "head-link":
        (folder / "refs" / "heads").mkdir(parents=True)
        (folder / "refs" / "heads" / "main").write_bytes(b"0" * 40 + b"\n")
        (folder / "HEAD").symlink_to("refs/heads/main")
        (folder / "objects").mkdir()
    else:
        (folder / "HEAD").write_bytes(_HEAD_MAIN)
    if variant == "objects-link":
        (folder / "refs").mkdir()
        (folder / "objects").symlink_to(real / "objects")
    elif variant == "commondir":
        (folder / "commondir").write_bytes(f"{real}\n".encode())
    project = folder / "designs" / "bracket"
    project.mkdir(parents=True)
    assert _git_dir(project) == folder

    check = _check(project, "main")

    _refused(check, base)
    assert _codes(check) == [GIT_UNREADABLE]
    assert "an enclosing folder" in check.findings[0].message


@pytest.mark.parametrize("missing", ["refs", "head-folder"])
def test_a_folder_without_gits_signature_is_no_bare_git_folder(base: Path, missing: str) -> None:
    """A folder git doesn't take as a repository leaves the project outside git."""
    folder = base / "folder"
    (folder / "objects").mkdir(parents=True)
    if missing == "refs":
        (folder / "HEAD").write_bytes(_HEAD_MAIN)
    else:
        (folder / "refs").mkdir()
        (folder / "HEAD").mkdir()
    project = folder / "designs" / "bracket"
    project.mkdir(parents=True)
    assert _git_dir(project) is None

    assert _check(project, "main").allowed


def test_a_bare_git_folder_is_refused_with_nothing_opened_in_it(
    base: Path, opened: list[tuple[str, int]]
) -> None:
    bare = _bare(base / "bare.git", "main")
    project = bare / "designs" / "bracket"
    project.mkdir(parents=True)

    assert _codes(_check_recording(project, "main", opened)) == [GIT_UNREADABLE]
    assert _files(opened) == []


_OVERRIDES = [
    "GIT_DIR",
    "GIT_COMMON_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_OBJECT_DIRECTORY",
    "GIT_REFERENCE_BACKEND",
]


@pytest.mark.parametrize("value", ["set", "empty"])
@pytest.mark.parametrize("name", _OVERRIDES)
@pytest.mark.parametrize("fixture", ["repo", "project"])
def test_a_git_environment_override_present_refuses_in_git_and_outside_it(
    fixture: str, request: pytest.FixtureRequest, base: Path, name: str, value: str
) -> None:
    """Each override moves what git reads away from the `.git` the check finds, so its presence, empty included,
    refuses before anything is read, outside git too (lead ruling 2026-12-04, bhn-ji8c r4)."""
    project: Path = request.getfixturevalue(fixture)
    setting = {"set": str(base / "other" / ".git"), "empty": ""}[value]
    if name == "GIT_REFERENCE_BACKEND" and value == "set":
        setting = "reftable"

    check = _check(project, "main", environ={name: setting})

    _refused(check, base)
    assert _codes(check) == [GIT_UNREADABLE]
    assert check.findings[0].message.startswith("git environment overrides are set,")
    assert check.findings[0].path is None


def test_a_git_variable_that_only_stops_discovery_is_no_override(repo: Path, project: Path) -> None:
    """`GIT_CEILING_DIRECTORIES` and `GIT_DISCOVERY_ACROSS_FILESYSTEM` are fail-closed stated limits: they are
    not read, so the check reads as it does without them."""
    other = {"GIT_CEILING_DIRECTORIES": str(repo), "GIT_DISCOVERY_ACROSS_FILESYSTEM": "0"}

    assert _check(repo, "main", environ=other).allowed
    assert _check(project, "main", environ=other).allowed
    assert _codes(_check(repo, "trunk-7q", environ=other)) == [NOT_MAIN_LINE]


def test_the_environment_is_the_process_environment_by_default(
    repo: Path, base: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GIT_DIR", str(base / "other" / ".git"))

    check = _check(repo, "main")

    assert _codes(check) == [GIT_UNREADABLE]
    assert check.findings[0].message.startswith("git environment overrides are set,")


# --- the size is checked before the read (round 2, finding 4) -----------------------------------------------


def test_a_file_over_the_limit_is_refused_before_any_read(
    repo: Path, base: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (repo / ".git" / "config").write_bytes(_COMPACT_CONFIG)
    (repo / ".git" / "HEAD").write_bytes(_HEAD_MAIN.ljust(_SMALL_LIMIT + 1, b"\n"))
    head = (repo / ".git" / "HEAD").stat().st_ino
    real_read = os.read
    reads: list[int] = []

    def reading(fd: int, size: int) -> bytes:
        reads.append(os.fstat(fd).st_ino)
        return real_read(fd, size)

    with ProjectAnchor.open(ProjectLayout(repo)) as anchor:
        monkeypatch.setattr(os, "read", reading)
        check = check_main_line(anchor, "main", max_git_file_bytes=_SMALL_LIMIT)

    _refused(check, base)
    assert "read limit" in check.findings[0].message
    assert head not in reads
    assert reads


def test_a_file_that_grows_past_the_limit_after_its_size_was_checked_is_refused(
    repo: Path, base: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`HEAD` is at the limit when its size is checked and grows by a byte before its first read."""
    (repo / ".git" / "config").write_bytes(_COMPACT_CONFIG)
    head = repo / ".git" / "HEAD"
    head.write_bytes(_HEAD_MAIN.ljust(_SMALL_LIMIT, b"\n"))
    inode = head.stat().st_ino
    real_read = os.read
    grown: list[int] = []

    def reading(fd: int, size: int) -> bytes:
        if not grown and os.fstat(fd).st_ino == inode:
            with head.open("ab") as appending:
                appending.write(b"\n")
            grown.append(fd)
        return real_read(fd, size)

    monkeypatch.setattr(os, "read", reading)
    check = _check(repo, limit=_SMALL_LIMIT)

    assert grown
    _refused(check, base)
    assert "read limit" in check.findings[0].message


# --- what the check opens and starts ------------------------------------------------------------------------


@pytest.fixture
def opened(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[tuple[str, int]]]:
    """Every open while the check runs: each name `os.open` is given, with its flags, and each file that
    `open`, `io.open` or `Path.open` is given (`Path.read_bytes` and `Path.read_text` go through `io.open`),
    with the flags -1."""
    names: list[tuple[str, int]] = []
    real_os_open = os.open
    real_io_open = io.open

    def recording(path: str | os.PathLike[str], flags: int, *args: object, **kwargs: object) -> int:
        names.append((os.fspath(path), flags))
        return real_os_open(path, flags, *args, **kwargs)  # type: ignore[arg-type]

    def recording_file(file: object, *args: object, **kwargs: object) -> object:
        names.append((str(file), -1))
        return real_io_open(file, *args, **kwargs)  # type: ignore[call-overload]

    monkeypatch.setattr(os, "open", recording)
    monkeypatch.setattr(io, "open", recording_file)
    monkeypatch.setattr(builtins, "open", recording_file)
    yield names


def _check_recording(project: Path, recorded: str, opened: list[tuple[str, int]]) -> MainLineCheck:
    """The check, recorded on its second run, so the contracts it loads on its first aren't counted."""
    with ProjectAnchor.open(ProjectLayout(project)) as anchor:
        check_main_line(anchor, recorded)
        opened.clear()
        return check_main_line(anchor, recorded)


def _files(opened: list[tuple[str, int]]) -> list[str]:
    """The names opened as files, sorted, after checking that every folder was opened by one part, or as the
    file system's root, with no link followed."""
    for name, flags in opened:
        assert flags == -1 or flags & os.O_NOFOLLOW, name
        assert name == "/" or "/" not in name, name
    return sorted(name for name, flags in opened if flags == -1 or not flags & os.O_DIRECTORY)


def test_a_worktree_check_opens_only_the_git_file_the_three_files_and_the_config(
    worktree: Path, opened: list[tuple[str, int]]
) -> None:
    assert _check_recording(worktree, "wt", opened).allowed

    assert _files(opened) == [".git", "HEAD", "commondir", "config", "gitdir"]


def test_a_submodule_check_opens_only_the_git_file_head_and_the_config(
    submodule: Path, opened: list[tuple[str, int]]
) -> None:
    assert _check_recording(submodule, "subline", opened).allowed

    assert _files(opened) == [".git", "HEAD", "config"]


def test_an_unsupported_target_is_walked_but_nothing_under_it_is_read(
    project: Path, base: Path, opened: list[tuple[str, int]]
) -> None:
    other = _repository(base / "other")
    (project / ".git").write_text(f"gitdir: {other / '.git'}\n")

    assert _codes(_check_recording(project, "main", opened)) == [GIT_UNSUPPORTED]
    assert _files(opened) == [".git"]


def test_a_git_folder_check_opens_only_head_and_the_config(repo: Path, opened: list[tuple[str, int]]) -> None:
    assert _check_recording(repo, "main", opened).allowed

    assert _files(opened) == ["HEAD", "config"]
    assert (".git", os.O_DIRECTORY) in [(name, flags & os.O_DIRECTORY) for name, flags in opened]


def test_a_check_below_the_top_level_opens_only_head_and_the_config(
    repo: Path, opened: list[tuple[str, int]]
) -> None:
    project = repo / "designs" / "bracket"
    project.mkdir(parents=True)

    assert _check_recording(project, "main", opened).allowed
    assert _files(opened) == ["HEAD", "config"]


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


# --- the repository config (lead ruling 2026-12-04, bhn-ji8c r5) --------------------------------------------

_CONFIG_SHAPE = "The repository config is not a supported shape,"
_CORE_DEFAULT = (
    b"[core]\n\trepositoryformatversion = 0\n\tfilemode = true\n\tbare = false\n\tlogallrefupdates = true\n"
)
_CORE_V1 = _CORE_DEFAULT.replace(b"repositoryformatversion = 0", b"repositoryformatversion = 1")


def _git_list(path: Path) -> list[str] | None:
    """Each entry git reads from the config file at `path` (`git config --file --list -z`), `key` or
    `key\\nvalue`; None when git rejects the file. The oracle for the parser."""
    env = {**os.environ, **_GIT_ENV}
    done = subprocess.run(
        ["git", "config", "--file", str(path), "--list", "-z"], env=env, check=False, capture_output=True
    )
    if done.returncode != 0:
        return None
    return done.stdout.decode("utf-8").split("\0")[:-1]


def _git_get(path: Path, name: str) -> str:
    """The value git reads for `name` from the config file at `path`."""
    env = {**os.environ, **_GIT_ENV}
    done = subprocess.run(
        ["git", "config", "--file", str(path), "--get", name], env=env, check=True, capture_output=True
    )
    return done.stdout.decode("utf-8").removesuffix("\n")


def _git_head_branch(cwd: Path) -> str | None:
    """The branch git itself reads `HEAD` as naming, or None when git reads no symbolic `HEAD`."""
    env = {**os.environ, **_GIT_ENV}
    done = subprocess.run(
        ["git", "symbolic-ref", "--short", "-q", "HEAD"], cwd=cwd, env=env, check=False, capture_output=True
    )
    return done.stdout.decode("utf-8").removesuffix("\n") if done.returncode == 0 else None


def _config_refused(check: MainLineCheck, base: Path) -> None:
    """The config shape refusal: one fixed finding, naming no key, value or path."""
    _refused(check, base)
    assert _codes(check) == [GIT_UNREADABLE]
    assert check.findings[0].message.startswith(_CONFIG_SHAPE)
    assert check.findings[0].path is None


def _with_config(repo: Path, data: bytes) -> MainLineCheck:
    (repo / ".git" / "config").write_bytes(data)
    return _check(repo, "main")


def test_a_reftable_config_refuses_though_the_layout_and_head_are_files_shaped(base: Path) -> None:
    """The round-4 finding: `extensions.refStorage = reftable` makes git read refs from a reftable while the
    folder keeps a files-shaped layout and a loose `HEAD` naming the recorded branch. The `reftable` folder is
    removed and `refs/heads` made a folder, so only the config tells."""
    repo = base / "repo"
    repo.mkdir()
    try:
        _git(repo, "init", "-q", "-b", "trunk", "--ref-format=reftable")
    except subprocess.CalledProcessError:
        pytest.skip("the installed git can't create a reftable repository (git 2.45 or later can)")
    _git(repo, "commit", "-q", "--allow-empty", "-m", "start")
    git_folder = repo / ".git"
    assert _git_branch(repo) == "trunk"
    shutil.rmtree(git_folder / "reftable")
    (git_folder / "refs" / "heads").unlink()
    (git_folder / "refs" / "heads").mkdir()
    (git_folder / "HEAD").write_bytes(_HEAD_MAIN)

    assert _git_head_branch(repo) != "main"
    _config_refused(_check(repo, "main"), base)


def test_a_default_git_init_config_passes(repo: Path) -> None:
    """The config the installed git writes: format 0 and its default `[core]` keys."""
    config = repo / ".git" / "config"
    assert _git_get(config, "core.repositoryformatversion") == "0"

    assert _check(repo, "main").allowed


def test_a_partial_clone_config_passes(repo: Path, base: Path) -> None:
    """A real `git clone --filter=blob:none`: format 1 and `remote` and `branch` sections, which are ignored.
    A git that records the clone as `remote.origin.promisor` writes no `extensions.partialClone`, so that form
    is also built by hand."""
    clone = base / "clone"
    _git(repo, "config", "uploadpack.allowFilter", "true")
    _git(base, "clone", "-q", "--filter=blob:none", repo.as_uri(), str(clone))
    config = clone / ".git" / "config"
    assert _git_get(config, "core.repositoryformatversion") == "1"
    assert _git_get(config, "remote.origin.partialclonefilter") == "blob:none"

    assert _check(clone, "main").allowed
    assert _codes(_check(clone, "trunk-7q")) == [NOT_MAIN_LINE]

    config.write_bytes(config.read_bytes() + b"[extensions]\n\tpartialClone = origin\n")
    assert _git_get(config, "extensions.partialclone") == "origin"
    assert _check(clone, "main").allowed


def test_a_relative_worktrees_extension_passes_and_must_be_a_boolean(repo: Path, base: Path) -> None:
    """git 2.48 and later write `extensions.relativeWorktrees` for `worktree.useRelativePaths`; the reader walks
    relative worktree paths itself."""
    assert _with_config(repo, _CORE_V1 + b"[extensions]\n\trelativeWorktrees = true\n").allowed
    _config_refused(_with_config(repo, _CORE_V1 + b"[extensions]\n\trelativeWorktrees = maybe\n"), base)


_REFUSED_CONFIGS = {
    "bare-true": _CORE_DEFAULT.replace(b"bare = false", b"bare = true"),
    "core-worktree": _CORE_DEFAULT + b"\tworktree = ../elsewhere\n",
    "core-hooks-path": _CORE_DEFAULT + b"\thooksPath = hooks2\n",
    "core-shared-repository": _CORE_DEFAULT + b"\tsharedRepository = group\n",
    "worktree-config": _CORE_V1 + b"[extensions]\n\tworktreeConfig = true\n",
    "sha256": _CORE_V1 + b"[extensions]\n\tobjectFormat = sha256\n",
    "reftable": _CORE_V1 + b"[extensions]\n\trefStorage = reftable\n",
    "unknown-extension": _CORE_V1 + b"[extensions]\n\tsomethingNew = true\n",
    "extensions-in-format-0": _CORE_DEFAULT + b"[extensions]\n\trefStorage = files\n",
    "format-2": _CORE_DEFAULT.replace(b"repositoryformatversion = 0", b"repositoryformatversion = 2"),
    "format-bare-key": b"[core]\n\trepositoryformatversion\n",
    "include": _CORE_DEFAULT + b"[include]\n\tpath = other.config\n",
    "include-if": _CORE_DEFAULT + b'[includeIf "gitdir:/"]\n\tpath = other.config\n',
    "empty-include": _CORE_DEFAULT + b"[include]\n",
    "duplicate-key": _CORE_DEFAULT + b"\tbare = false\n",
    "duplicate-extension": _CORE_V1
    + b"[extensions]\n\trefStorage = files\n[extensions]\n\trefstorage = files\n",
    "core-subsection": _CORE_DEFAULT + b'[core "x"]\n\tfilemode = true\n',
    "core-dot-subsection": _CORE_DEFAULT + b"[core.x]\n\tfilemode = true\n",
    "extensions-subsection": _CORE_V1 + b'[extensions "x"]\n\tnoop = 1\n',
    "unterminated-quote": _CORE_DEFAULT + b'[user]\n\tname = "open\n',
    "bad-escape": _CORE_DEFAULT + b"[user]\n\tname = a\\qb\n",
    "unknown-line": _CORE_DEFAULT + b"%not a line\n",
    "control-byte": _CORE_DEFAULT + b"[user]\n\tname = a\x01b\n",
    "byte-order-mark": b"\xef\xbb\xbf" + _CORE_DEFAULT,
}


@pytest.mark.parametrize("name", sorted(_REFUSED_CONFIGS))
def test_a_config_outside_the_files_backend_shape_refuses(repo: Path, base: Path, name: str) -> None:
    _config_refused(_with_config(repo, _REFUSED_CONFIGS[name]), base)


@pytest.mark.parametrize("name", ["unterminated-quote", "bad-escape", "unknown-line"])
def test_config_syntax_git_rejects_is_refused(repo: Path, base: Path, name: str) -> None:
    config = repo / ".git" / "config"
    config.write_bytes(_REFUSED_CONFIGS[name])
    assert _git_list(config) is None

    assert parse(_REFUSED_CONFIGS[name]) is None
    _config_refused(_check(repo, "main"), base)


@pytest.mark.parametrize("fixture", ["repo", "worktree", "submodule"])
def test_the_common_config_is_checked_in_each_layout(
    fixture: str, request: pytest.FixtureRequest, base: Path
) -> None:
    """A linked worktree's and a submodule's common folder have their config checked too, before `HEAD`."""
    project: Path = request.getfixturevalue(fixture)
    recorded = {"repo": "main", "worktree": "wt", "submodule": "subline"}[fixture]
    common = base / "super" / ".git" / "modules" / "sub" if fixture == "submodule" else base / "repo" / ".git"
    config = common / "config"
    original = config.read_bytes()
    assert _check(project, recorded).allowed

    config.write_bytes(original.replace(b"repositoryformatversion = 0", b"repositoryformatversion = 1"))
    config.write_bytes(config.read_bytes() + b"[extensions]\n\trefStorage = reftable\n")

    _config_refused(_check(project, recorded), base)


def test_core_worktree_passes_only_in_a_submodules_folder(submodule: Path, repo: Path, base: Path) -> None:
    """git writes `core.worktree` in a submodule's folder; anywhere else it is no known shape."""
    assert _git_get(base / "super" / ".git" / "modules" / "sub" / "config", "core.worktree")
    assert _check(submodule, "subline").allowed

    _config_refused(_with_config(repo, _CORE_DEFAULT + b"\tworktree = ../repo\n"), base)


@pytest.mark.parametrize("kind", ["absent", "link", "fifo", "folder"])
def test_a_config_that_is_no_regular_file_is_unreadable(repo: Path, base: Path, kind: str) -> None:
    config = repo / ".git" / "config"
    copy = base / "copy.config"
    copy.write_bytes(config.read_bytes())
    config.unlink()
    if kind != "absent":
        _make(config, kind, copy)

    check = _check(repo, "main")

    _refused(check, base)
    assert check.findings[0].code == GIT_UNREADABLE
    assert check.findings[0].message.startswith("The git file config ")


def test_a_config_over_the_limit_is_unreadable_and_one_at_the_limit_is_read(repo: Path, base: Path) -> None:
    config = repo / ".git" / "config"
    config.write_bytes(_COMPACT_CONFIG.ljust(_SMALL_LIMIT, b"\n"))
    assert _check(repo, limit=_SMALL_LIMIT).allowed

    config.write_bytes(_COMPACT_CONFIG.ljust(_SMALL_LIMIT + 1, b"\n"))
    check = _check(repo, limit=_SMALL_LIMIT)

    _refused(check, base)
    assert check.findings[0].message.startswith("The git file config is larger than its read limit")


# --- the config parser against git's own (config.c) ---------------------------------------------------------


def test_a_semicolon_inside_quotes_is_part_of_the_value(repo: Path, base: Path) -> None:
    data = _CORE_V1 + b'[extensions]\n\tnoop = "a;b"\n\trefStorage = files\n'
    config = repo / ".git" / "config"
    config.write_bytes(data)
    assert _git_get(config, "extensions.noop") == "a;b"
    assert _git_get(config, "extensions.refstorage") == "files"

    assert _check(repo, "main").allowed


@pytest.mark.parametrize(("value", "allowed"), [(b"files ; reftable", True), (b"reftable # files", False)])
def test_a_comment_after_a_value_is_dropped(repo: Path, base: Path, value: bytes, allowed: bool) -> None:
    config = repo / ".git" / "config"
    config.write_bytes(_CORE_V1 + b"[extensions]\n\trefStorage = " + value + b"\n")
    assert _git_get(config, "extensions.refstorage") == ("files" if allowed else "reftable")

    assert _check(repo, "main").allowed is allowed


@pytest.mark.parametrize(("value", "allowed"), [(b"fi\\\nles", True), (b"ref\\\ntable", False)])
def test_a_backslash_newline_continues_the_value(repo: Path, base: Path, value: bytes, allowed: bool) -> None:
    config = repo / ".git" / "config"
    config.write_bytes(_CORE_V1 + b"[extensions]\n\trefStorage = " + value + b"\n")
    assert _git_get(config, "extensions.refstorage") == ("files" if allowed else "reftable")

    assert _check(repo, "main").allowed is allowed


def test_section_and_key_names_fold_case(repo: Path, base: Path) -> None:
    config = repo / ".git" / "config"
    assert _with_config(repo, b"[Core] RepositoryFormatVersion = 0\n").allowed

    _config_refused(
        _with_config(repo, b"[Core] RepositoryFormatVersion = 1\n[EXTENSIONS]\n\tRefStorage = reftable\n"),
        base,
    )
    assert _git_get(config, "extensions.refstorage") == "reftable"
    _config_refused(_with_config(repo, b"[CORE]\n\tHooksPath = x\n"), base)


def test_the_parser_reads_what_git_reads(base: Path) -> None:
    """Comments, case rules, quoted and dot-form subsections, escapes, continuation, bare keys, inner spaces and
    a key on its header's line, read by `git config --list` and by the parser alike."""
    data = (
        b"# a comment\n; another\n"
        b"[Core]\n\tRepositoryFormatVersion = 0 ; trailing\n\tBare\n"
        b'[remote "Origin"]\n\tURL = "a;b"  # c\n\tfetch = x\\\ny\n'
        b'[Section.SubName]\n\tkey = "q\\"t\\\\b\\tc\\n"\n\tspaced =   a  \tb   \n'
        b'[branch "Ma\\"In"] merge = refs/heads/x\r\n'
        b'[user]\n\tname = ""  lead\n\tempty =\n'
    )
    config = base / "config"
    config.write_bytes(data)
    parsed = parse(data)
    assert parsed is not None

    ours = []
    for entry in parsed.entries:
        parts = [entry.section, *([entry.subsection] if entry.subsection is not None else []), entry.key]
        name = b".".join(parts).decode("utf-8")
        ours.append(name if entry.value is None else f"{name}\n{entry.value.decode('utf-8')}")

    assert ours == _git_list(config)
    assert "remote.Origin.url\na;b" in ours
    assert 'section.subname.key\nq"t\\b\tc\n' in ours
