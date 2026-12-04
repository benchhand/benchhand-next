# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The storage layer's git runner: the exact argument list with no shell, the allowlisted environment, the output
bound, the timeout and each failure, against a stand-in `git` first on `PATH` or real git where git decides
(spec 003, FR-063; CWE-78, CWE-400; lead ruling 2026-12-04 and round-1 finding 3, bhn-mol-9jv.8)."""

from __future__ import annotations

import os
import stat
import subprocess
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from benchhand_core.storage import git as git_module
from benchhand_core.storage.git import GitFailure, GitRunError, git_environment, run_git

# What the parent may hold that the child must never see: every kind of `GIT_*` variable, and an ordinary one.
_DROPPED = [
    "GIT_DIR",
    "GIT_COMMON_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_OBJECT_DIRECTORY",
    "GIT_CONFIG_GLOBAL",
    "GIT_CONFIG_NOSYSTEM",
    "GIT_CONFIG_COUNT",
    "GIT_CONFIG_PARAMETERS",
    "GIT_ATTR_SOURCE",
    "GIT_LITERAL_PATHSPECS",
    "GIT_GLOB_PATHSPECS",
    "GIT_NOGLOB_PATHSPECS",
    "GIT_ICASE_PATHSPECS",
    "GIT_CEILING_DIRECTORIES",
    "GIT_AUTHOR_NAME",
    "BENCHHAND_PROBE_DROPPED",
]
_PASSED = {"PATH", "HOME", "XDG_CONFIG_HOME", "TMPDIR"}
_SHELL = {"PWD", "OLDPWD", "SHLVL", "_"}  # what `/bin/sh` adds of its own

FakeGit = Callable[[str], None]


@pytest.fixture
def fake_git(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeGit:
    """Installs a `git` shell script with the given body first on `PATH`."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()

    def install(body: str) -> None:
        script = bin_dir / "git"
        script.write_text(f"#!/bin/sh\n{body}\n")
        script.chmod(script.stat().st_mode | stat.S_IXUSR)
        monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")

    return install


def _variables(output: bytes) -> dict[str, str]:
    return dict(line.split("=", 1) for line in output.decode().splitlines() if "=" in line)


def test_the_child_sees_only_the_allowlist_and_the_c_locale(
    fake_git: FakeGit, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in [*_DROPPED, "HOME", "XDG_CONFIG_HOME", "TMPDIR"]:
        monkeypatch.setenv(name, str(tmp_path / "elsewhere"))
    monkeypatch.setenv("LANG", "fr_FR.UTF-8")
    monkeypatch.setenv("LC_ALL", "fr_FR.UTF-8")
    fake_git("exec env")
    seen = _variables(run_git(tmp_path, ["status"]))
    assert set(seen) - _SHELL == {*_PASSED, "LANG", "LC_ALL"}
    assert (seen["LANG"], seen["LC_ALL"]) == ("C", "C")
    assert seen["HOME"] == str(tmp_path / "elsewhere")


def test_the_environment_keeps_only_the_allowlisted_variables_that_are_set() -> None:
    source = {name: "x" for name in _DROPPED} | {"PATH": "/bin", "HOME": "/h", "LANG": "fr_FR.UTF-8"}
    assert git_environment(source) == {"PATH": "/bin", "HOME": "/h", "LANG": "C", "LC_ALL": "C"}


def _plain_git(root: Path, *args: str, **extra: str) -> str:
    """Real git as the parent would run it, with `extra` in its environment and no user configuration."""
    environment = {"PATH": os.environ["PATH"], "HOME": str(root), "GIT_CONFIG_NOSYSTEM": "1", **extra}
    found = subprocess.run(
        ["git", "-C", str(root), *args], capture_output=True, text=True, env=environment, check=False
    )
    return found.stdout


@pytest.fixture
def probe_repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A repository that tracks `a/b.txt`, and another one whose configuration sets `benchhand.probe`."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    repo = tmp_path / "repo"
    (repo / "a").mkdir(parents=True)
    (repo / "a" / "b.txt").write_text("b\n")
    _plain_git(repo, "init", "-q")
    _plain_git(repo, "add", "--", "a/b.txt")
    other = tmp_path / "other"
    other.mkdir()
    _plain_git(other, "init", "-q")
    _plain_git(other, "config", "benchhand.probe", "override")
    return repo


# For each variable, a real git query whose answer the variable changes: what the runner must answer, and what
# git answers with the variable set.
_OVERRIDES = [
    ("GIT_LITERAL_PATHSPECS", "1", ["ls-files", "--", "*.txt"], "a/b.txt\n", ""),
    ("GIT_GLOB_PATHSPECS", "1", ["ls-files", "--", "*.txt"], "a/b.txt\n", ""),
    ("GIT_NOGLOB_PATHSPECS", "1", ["ls-files", "--", "*.txt"], "a/b.txt\n", ""),
    ("GIT_ICASE_PATHSPECS", "1", ["ls-files", "--", "A/B.TXT"], "", "a/b.txt\n"),
    (
        "GIT_CONFIG_PARAMETERS",
        "'benchhand.probe'='override'",
        ["config", "--get", "benchhand.probe"],
        "",
        "override\n",
    ),
    ("GIT_DIR", "other/.git", ["config", "--get", "benchhand.probe"], "", "override\n"),
]


@pytest.mark.parametrize("override", _OVERRIDES, ids=[override[0] for override in _OVERRIDES])
def test_a_git_variable_of_the_parent_never_changes_real_gits_answer(
    probe_repo: Path, monkeypatch: pytest.MonkeyPatch, override: tuple[str, str, list[str], str, str]
) -> None:
    name, value, args, answer, overridden = override
    value = str(probe_repo.parent / value) if name == "GIT_DIR" else value
    assert (
        _plain_git(probe_repo, *args, **{name: value}) == overridden
    )  # the variable does change git's answer
    assert _plain_git(probe_repo, *args) == answer
    monkeypatch.setenv(name, value)
    assert run_git(probe_repo, args, accept=(0, 1)).decode() == answer


def test_the_argument_list_reaches_git_whole_and_no_shell_runs(
    fake_git: FakeGit, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)  # where a shell would run the planted command
    root = tmp_path / "a project; $(touch pwned) `touch pwned` | x"
    root.mkdir()
    fake_git("printf '%s\\0' \"$@\"")
    args = ["check-ignore", "--stdin", "a b", "$(touch pwned)"]
    output = run_git(root, args)
    assert output.split(b"\0")[:-1] == [
        arg.encode() for arg in ["-C", str(root), "-c", "core.fsmonitor=false", *args]
    ]
    assert list(tmp_path.rglob("pwned")) == []


def test_stdin_is_fed_whole(fake_git: FakeGit, tmp_path: Path) -> None:
    fake_git("exec cat")
    data = b"a\0b\0" * 40000  # larger than a pipe's buffer
    assert run_git(tmp_path, ["check-ignore"], stdin=data) == data


def test_output_up_to_the_limit_is_returned(
    fake_git: FakeGit, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(git_module, "GIT_OUTPUT_LIMIT", 70000)
    fake_git("head -c 70000 /dev/zero")
    assert run_git(tmp_path, ["ls-files"]) == b"\0" * 70000


def test_output_past_the_limit_is_refused(
    fake_git: FakeGit, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(git_module, "GIT_OUTPUT_LIMIT", 70000)
    fake_git("head -c 70001 /dev/zero")
    with pytest.raises(GitRunError) as raised:
        run_git(tmp_path, ["ls-files"])
    assert raised.value.reason is GitFailure.too_long


def test_a_git_that_hangs_is_stopped_at_the_timeout(
    fake_git: FakeGit, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(git_module, "GIT_TIMEOUT_SECONDS", 0.3)
    fake_git("exec sleep 60")
    with pytest.raises(GitRunError) as raised:
        run_git(tmp_path, ["ls-files"])
    assert raised.value.reason is GitFailure.timeout


def test_a_git_that_closes_its_output_and_hangs_is_stopped_at_the_timeout(
    fake_git: FakeGit, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(git_module, "GIT_TIMEOUT_SECONDS", 0.3)
    fake_git("exec sleep 60 >/dev/null")
    with pytest.raises(GitRunError) as raised:
        run_git(tmp_path, ["ls-files"])
    assert raised.value.reason is GitFailure.timeout


def test_an_unexpected_exit_is_refused_and_an_accepted_one_is_not(fake_git: FakeGit, tmp_path: Path) -> None:
    fake_git("echo some output; exit 3")
    with pytest.raises(GitRunError) as raised:
        run_git(tmp_path, ["check-ignore"])
    assert raised.value.reason is GitFailure.exit
    assert run_git(tmp_path, ["check-ignore"], accept=(0, 3)) == b"some output\n"


def test_a_missing_git_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))
    with pytest.raises(GitRunError) as raised:
        run_git(tmp_path, ["status"])
    assert raised.value.reason is GitFailure.unavailable


def test_the_failure_text_is_fixed(fake_git: FakeGit, tmp_path: Path) -> None:
    fake_git(f"echo {tmp_path} >&2; exit 128")
    with pytest.raises(GitRunError) as raised:
        run_git(tmp_path, ["status"])
    assert str(raised.value) == GitFailure.exit.value
    assert str(tmp_path) not in str(raised.value)


# --- every OSError is a fixed reason (round-1 finding 4) ----------------------------------------------------


def _raise_os_error(*_args: Any, **_kwargs: Any) -> Any:
    raise OSError(28, "No space left on device")


def _failure(root: Path) -> GitFailure:
    with pytest.raises(GitRunError) as raised:
        run_git(root, ["ls-files"], stdin=b"a\0")
    return raised.value.reason


def test_a_temporary_file_that_cant_be_made_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(git_module.tempfile, "TemporaryFile", _raise_os_error)
    assert _failure(tmp_path) is GitFailure.no_input


def test_a_temporary_file_that_cant_be_written_is_refused_and_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    made: list[Any] = []
    real = tempfile.TemporaryFile

    def full_disk() -> Any:
        feed = real()
        feed.write = _raise_os_error
        made.append(feed)
        return feed

    monkeypatch.setattr(git_module.tempfile, "TemporaryFile", full_disk)
    assert _failure(tmp_path) is GitFailure.no_input
    assert [feed.closed for feed in made] == [True]


def test_a_git_that_cant_be_executed_is_refused(
    fake_git: FakeGit, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_git("exit 0")
    (tmp_path / "bin" / "git").chmod(0o644)
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))  # the only `git`, so starting it raises PermissionError
    assert _failure(tmp_path) is GitFailure.unavailable


def test_output_that_cant_be_read_is_refused(
    fake_git: FakeGit, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_git("exec cat")
    real = subprocess.Popen

    def started(*args: Any, **kwargs: Any) -> Any:
        process = real(*args, **kwargs)
        monkeypatch.setattr(git_module.os, "read", _raise_os_error)  # once git runs, reading its output fails
        return process

    monkeypatch.setattr(git_module.subprocess, "Popen", started)
    assert _failure(tmp_path) is GitFailure.unreadable


def test_output_that_cant_be_waited_on_is_refused(
    fake_git: FakeGit, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_git("exec cat")
    monkeypatch.setattr(git_module.select, "select", _raise_os_error)
    assert _failure(tmp_path) is GitFailure.unreadable
