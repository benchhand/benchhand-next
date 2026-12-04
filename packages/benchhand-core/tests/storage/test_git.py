# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The storage layer's git runner: the exact argument list with no shell, the scrubbed environment, the output
bound, the timeout and each failure, against a stand-in `git` first on `PATH` (spec 003, FR-063; CWE-78,
CWE-400; lead ruling 2026-12-04, bhn-mol-9jv.8)."""

from __future__ import annotations

import os
import stat
from collections.abc import Callable
from pathlib import Path

import pytest
from benchhand_core.storage import git as git_module
from benchhand_core.storage.git import GitFailure, GitRunError, git_environment, run_git

# Every variable the lead's ruling removes, with a later member of each removed prefix.
_REMOVED = [
    "GIT_DIR",
    "GIT_COMMON_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_OBJECT_DIRECTORY",
    "GIT_REFERENCE_BACKEND",
    "GIT_CONFIG_GLOBAL",
    "GIT_CONFIG_SYSTEM",
    "GIT_CONFIG_NOSYSTEM",
    "GIT_CONFIG_COUNT",
    "GIT_CONFIG_KEY_0",
    "GIT_CONFIG_VALUE_0",
    "GIT_CONFIG_PARAMETERS",
    "GIT_ATTR_NOSYSTEM",
    "GIT_ATTR_SOURCE",
    "GIT_ATTR_SOMETHING_LATER",
]
_KEPT = ["PATH", "HOME", "GIT_AUTHOR_NAME", "BENCHHAND_PROBE_KEPT"]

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


def _variables(output: bytes) -> set[str]:
    return {line.split("=", 1)[0] for line in output.decode().splitlines() if "=" in line}


def test_the_child_sees_none_of_the_removed_variables(
    fake_git: FakeGit, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in [*_REMOVED, *_KEPT[2:]]:
        monkeypatch.setenv(name, str(tmp_path / "elsewhere"))
    fake_git("exec env")
    seen = _variables(run_git(tmp_path, ["status"]))
    assert seen & set(_REMOVED) == set()
    assert set(_KEPT) <= seen


@pytest.mark.parametrize("name", _REMOVED)
def test_each_removed_variable_is_dropped(name: str) -> None:
    assert git_environment({name: "x", "GIT_AUTHOR_NAME": "a", "PATH": "/bin"}) == {
        "GIT_AUTHOR_NAME": "a",
        "PATH": "/bin",
    }


def test_the_argument_list_reaches_git_whole_and_no_shell_runs(fake_git: FakeGit, tmp_path: Path) -> None:
    root = tmp_path / "a project; $(touch pwned) `touch pwned` | x"
    root.mkdir()
    fake_git("printf '%s\\0' \"$@\"")
    args = ["check-ignore", "--stdin", "a b", "$(touch pwned)"]
    output = run_git(root, args)
    assert output.split(b"\0")[:-1] == [
        arg.encode() for arg in ["-C", str(root), "-c", "core.fsmonitor=false", *args]
    ]
    assert not (tmp_path / "pwned").exists() and not (root / "pwned").exists()
    assert not (Path.cwd() / "pwned").exists()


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


def test_endless_output_is_cut_at_the_limit(
    fake_git: FakeGit, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(git_module, "GIT_OUTPUT_LIMIT", 1000)
    fake_git("exec cat /dev/zero")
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
