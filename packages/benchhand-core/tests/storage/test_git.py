# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The storage layer's git runner: the exact argument list with no shell, the allowlisted environment, the output
bound, the timeout and each failure, against a stand-in `git` first on `PATH` or real git where git decides
(spec 003, FR-063; CWE-78, CWE-400; lead ruling 2026-12-04 and round-1 finding 3, bhn-mol-9jv.8)."""

from __future__ import annotations

import hashlib
import os
import resource
import selectors
import stat
import subprocess
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from benchhand_core.storage import git as git_module
from benchhand_core.storage.git import (
    GitFailure,
    GitRunError,
    GitStore,
    digest_git,
    git_environment,
    git_supported,
    git_version,
    parse_git_version,
    run_git,
)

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
# Every Trace2 target, switched off on every call (round 6, finding 7).
_NO_TRACE = {"GIT_TRACE2": "0", "GIT_TRACE2_PERF": "0", "GIT_TRACE2_EVENT": "0"}
# No lazy fetch from a promisor remote, on every call (bhn-gqey.4, ruling 9).
_NO_LAZY_FETCH = {"GIT_NO_LAZY_FETCH": "1"}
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
    for name in [*_DROPPED, "HOME", "XDG_CONFIG_HOME", "TMPDIR", *_NO_TRACE, *_NO_LAZY_FETCH]:
        monkeypatch.setenv(name, str(tmp_path / "elsewhere"))
    monkeypatch.setenv("LANG", "fr_FR.UTF-8")
    monkeypatch.setenv("LC_ALL", "fr_FR.UTF-8")
    fake_git("exec env")
    seen = _variables(run_git(tmp_path, ["status"]))
    assert set(seen) - _SHELL == {*_PASSED, "LANG", "LC_ALL", *_NO_TRACE, *_NO_LAZY_FETCH}
    assert (seen["LANG"], seen["LC_ALL"]) == ("C", "C")
    assert {name: seen[name] for name in _NO_TRACE} == _NO_TRACE  # the caller's targets never reach git
    assert seen["GIT_NO_LAZY_FETCH"] == "1"
    assert seen["HOME"] == str(tmp_path / "elsewhere")


def test_the_environment_keeps_only_the_allowlisted_variables_that_are_set() -> None:
    source = {name: "x" for name in _DROPPED} | {"PATH": "/bin", "HOME": "/h", "LANG": "fr_FR.UTF-8"}
    assert git_environment(source) == {
        "PATH": "/bin",
        "HOME": "/h",
        "LANG": "C",
        "LC_ALL": "C",
        **_NO_TRACE,
        **_NO_LAZY_FETCH,
    }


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
    output = run_git(root, args).split(b"\0")[:-1]
    hooks = output[3].decode().removeprefix("core.hooksPath=")
    assert output == [
        arg.encode()
        for arg in ["-C", str(root), "-c", f"core.hooksPath={hooks}", "-c", "core.fsmonitor=false", *args]
    ]
    assert list(tmp_path.rglob("pwned")) == []


def test_each_call_runs_with_an_empty_private_hooks_folder_it_then_removes(
    fake_git: FakeGit, tmp_path: Path
) -> None:
    # Round 3, P1 at git.py:92: git 2.39 runs `post-index-change` for any index it writes, a throwaway one too.
    fake_git(
        'hooks=${4#core.hooksPath=}; ls -A "$hooks" | wc -l; ls -ld "$hooks" | cut -c1-10; printf "%s" "$hooks"'
    )
    count, mode, hooks = run_git(tmp_path, ["status"]).decode().split("\n")
    assert (int(count), mode) == (0, "drwx------")
    assert not Path(hooks).exists()
    assert hooks != run_git(tmp_path, ["status"]).decode().split("\n")[2]  # one of its own for each call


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


def test_output_past_the_limit_is_refused_and_git_is_killed_and_reaped(
    fake_git: FakeGit, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(git_module, "GIT_OUTPUT_LIMIT", 70000)
    beat, started = _beating(fake_git, tmp_path, monkeypatch, "head -c 70001 /dev/zero")
    with pytest.raises(GitRunError) as raised:
        run_git(tmp_path, ["ls-files"])
    assert raised.value.reason is GitFailure.too_long
    _assert_killed_and_reaped(beat, started)


def _beating(
    fake_git: FakeGit, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, first: str
) -> tuple[Path, list[Any]]:
    """A git that writes a first heartbeat, signals that it runs, runs `first`, then writes a heartbeat every
    50 ms for about ten seconds and marks its end; and the list of every git the runner starts. The runner gets
    git back only once git has signalled through a FIFO, so the timeout window, which starts once git has
    started, opens after the child is known to run: an event, not a delay (round 4, P2 at test_git.py:249)."""
    beat = tmp_path / "beat"
    ready = tmp_path / "ready"
    os.mkfifo(ready)
    fake_git(
        f"echo x >> '{beat}'; printf r > '{ready}'; {first}; i=0; while [ $i -lt 200 ]; do echo x >> '{beat}'; "
        f"sleep 0.05; i=$((i+1)); done; echo end > '{beat}.end'"
    )
    started: list[Any] = []
    real = subprocess.Popen

    def tracked(*args: Any, **kwargs: Any) -> Any:
        started.append(real(*args, **kwargs))
        with open(ready, "rb") as signal:  # opens once the child opens it to write, after its first beat
            assert signal.read(1) == b"r"
        return started[-1]

    monkeypatch.setattr(git_module.subprocess, "Popen", tracked)
    return beat, started


def _beats(beat: Path) -> int:
    return beat.stat().st_size if beat.exists() else 0


def _assert_killed_and_reaped(beat: Path, started: list[Any]) -> None:
    """The git that `_beating` made was stopped before its end, writes nothing more, and is no zombie."""
    assert not Path(f"{beat}.end").exists()  # stopped, not waited out
    seen = _beats(beat)
    time.sleep(0.4)
    assert _beats(beat) == seen
    assert not Path(f"{beat}.end").exists()
    [process] = started
    with pytest.raises(ChildProcessError):  # already reaped: no child of that pid is left to wait on
        os.waitpid(process.pid, os.WNOHANG)


def test_a_git_that_hangs_is_stopped_at_the_timeout_and_killed_and_reaped(
    fake_git: FakeGit, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(git_module, "GIT_TIMEOUT_SECONDS", 0.3)
    beat, started = _beating(fake_git, tmp_path, monkeypatch, "true")
    with pytest.raises(GitRunError) as raised:
        run_git(tmp_path, ["ls-files"])
    assert raised.value.reason is GitFailure.timeout
    assert _beats(beat) > 0  # it ran: its first beat comes before its signal
    _assert_killed_and_reaped(beat, started)


def test_a_git_that_closes_its_output_and_hangs_is_stopped_at_the_timeout_and_killed_and_reaped(
    fake_git: FakeGit, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(git_module, "GIT_TIMEOUT_SECONDS", 0.3)
    beat, started = _beating(fake_git, tmp_path, monkeypatch, "exec >/dev/null")
    with pytest.raises(GitRunError) as raised:
        run_git(tmp_path, ["ls-files"])
    assert raised.value.reason is GitFailure.timeout
    _assert_killed_and_reaped(beat, started)


def test_the_timeout_window_opens_once_git_has_started(
    fake_git: FakeGit, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Round 5: the window runs from git's start to its exit, so time spent before git runs isn't charged to it.
    # Starting git here returns only once git has exited, past the window, so a window that opened before the
    # start would already be closed. An event (the exit), not a delay, orders the two.
    monkeypatch.setattr(git_module, "GIT_TIMEOUT_SECONDS", 0.3)
    fake_git("sleep 0.5; echo done")
    real = subprocess.Popen

    def exited(*args: Any, **kwargs: Any) -> Any:
        process = real(*args, **kwargs)
        process.wait()  # its five bytes of output wait in the pipe
        return process

    monkeypatch.setattr(git_module.subprocess, "Popen", exited)
    assert run_git(tmp_path, ["ls-files"]) == b"done\n"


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
    monkeypatch.setattr(git_module.selectors, "DefaultSelector", _broken_selector("select", OSError(4, "x")))
    assert _failure(tmp_path) is GitFailure.unreadable


# --- descriptors (round-2 finding P2) ---------------------------------------------------------------------


def _broken_selector(where: str, error: Exception) -> type[selectors.BaseSelector]:
    """The platform's selector, failing with `error` when it is made, given git's output, or polled."""
    real = selectors.DefaultSelector

    class Broken(real):  # type: ignore[valid-type,misc]
        def __init__(self) -> None:
            if where == "make":
                raise error
            super().__init__()

        def register(self, *args: Any, **kwargs: Any) -> Any:
            if where == "register":
                raise error
            return super().register(*args, **kwargs)

        def select(self, timeout: float | None = None) -> Any:
            if where == "select":
                raise error
            return super().select(timeout)

    return Broken


@pytest.mark.parametrize("where", ["make", "register", "select"])
@pytest.mark.parametrize(
    "error",
    [OSError(24, "Too many open files"), ValueError("filedescriptor out of range")],
    ids=["os", "value"],
)
def test_a_poll_that_fails_is_refused_and_git_is_reaped(
    fake_git: FakeGit, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, where: str, error: Exception
) -> None:
    fake_git("exec sleep 60")
    started: list[Any] = []
    real = subprocess.Popen

    def tracked(*args: Any, **kwargs: Any) -> Any:
        started.append(real(*args, **kwargs))
        return started[-1]

    monkeypatch.setattr(git_module.subprocess, "Popen", tracked)
    monkeypatch.setattr(git_module.selectors, "DefaultSelector", _broken_selector(where, error))
    assert _failure(tmp_path) is GitFailure.unreadable
    assert [process.returncode is not None for process in started] == [True]  # killed and waited on


def test_starting_git_without_a_free_descriptor_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def exhausted(*_args: Any, **_kwargs: Any) -> Any:
        raise OSError(24, "Too many open files")

    monkeypatch.setattr(git_module.subprocess, "Popen", exhausted)
    assert _failure(tmp_path) is GitFailure.unavailable


def _descriptor_limit(wanted: int) -> tuple[int, int]:
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    if hard != resource.RLIM_INFINITY and hard < wanted:
        pytest.skip("the hard descriptor limit is below what the test needs")
    resource.setrlimit(resource.RLIMIT_NOFILE, (max(soft, wanted), hard))
    return soft, hard


def test_output_on_a_descriptor_past_selects_ceiling_is_read(fake_git: FakeGit, tmp_path: Path) -> None:
    # Round 2, P2: `select.select` raises ValueError for a descriptor at or past FD_SETSIZE (1024 on Linux).
    fake_git("exec cat")
    limit = _descriptor_limit(2048)
    held: list[int] = []
    try:
        while not held or held[-1] < 1100:
            held.append(os.open(os.devnull, os.O_RDONLY))
        assert run_git(tmp_path, ["ls-files"], stdin=b"past the ceiling\0") == b"past the ceiling\0"
    finally:
        for fd in held:
            os.close(fd)
        resource.setrlimit(resource.RLIMIT_NOFILE, limit)


def _highest_open_descriptor(ceiling: int) -> int:
    """The highest descriptor this process holds below `ceiling`, probed with `os.fstat` (no `/proc`)."""
    highest = -1
    for fd in range(ceiling):
        try:
            os.fstat(fd)
        except OSError:
            continue
        highest = fd
    return highest


def test_real_descriptor_exhaustion_is_refused(fake_git: FakeGit, tmp_path: Path) -> None:
    fake_git("exec cat")
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    ceiling = soft if soft != resource.RLIM_INFINITY else 65536
    highest = _highest_open_descriptor(min(ceiling, 65536))
    resource.setrlimit(resource.RLIMIT_NOFILE, (highest + 32, hard))
    held: list[int] = []
    try:
        with pytest.raises(OSError):
            while True:
                held.append(os.open(os.devnull, os.O_RDONLY))
        with pytest.raises(GitRunError):
            run_git(tmp_path, ["ls-files"], stdin=b"a\0")
    finally:
        for fd in held:
            os.close(fd)
        resource.setrlimit(resource.RLIMIT_NOFILE, (soft, hard))


# --- a descriptor as input, the digest and the throwaway store (round 3) ------------------------------------


def test_a_descriptor_is_fed_from_where_it_stands(fake_git: FakeGit, tmp_path: Path) -> None:
    fake_git("exec cat")
    source = tmp_path / "source"
    source.write_bytes(b"skipped|kept")
    fd = os.open(source, os.O_RDONLY)
    try:
        os.lseek(fd, len(b"skipped|"), os.SEEK_SET)
        assert run_git(tmp_path, ["hash-object"], stdin=fd) == b"kept"
    finally:
        os.close(fd)


def test_the_digest_is_the_outputs_size_and_sha256_up_to_its_limit(fake_git: FakeGit, tmp_path: Path) -> None:
    fake_git("printf 'abc'")
    assert digest_git(tmp_path, ["cat-file"], limit=3) == (3, hashlib.sha256(b"abc").digest())
    with pytest.raises(GitRunError) as raised:
        digest_git(tmp_path, ["cat-file"], limit=2)
    assert raised.value.reason is GitFailure.too_long


def test_a_store_sets_only_its_own_folders_for_the_call(
    fake_git: FakeGit, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GIT_INDEX_FILE", str(tmp_path / "the callers index"))
    fake_git("exec env")
    assert not {"GIT_OBJECT_DIRECTORY", "GIT_INDEX_FILE"} & set(_variables(run_git(tmp_path, ["status"])))
    store = GitStore(objects=tmp_path / "o", index=tmp_path / "i")
    seen = _variables(run_git(tmp_path, ["status"], store=store))
    assert seen["GIT_OBJECT_DIRECTORY"] == str(tmp_path / "o")
    assert seen["GIT_INDEX_FILE"] == str(tmp_path / "i")
    assert not {"GIT_DIR", "GIT_WORK_TREE", "GIT_CONFIG_GLOBAL", "GIT_NO_REPLACE_OBJECTS"} & set(seen)
    assert "GIT_ALTERNATE_OBJECT_DIRECTORIES" not in seen  # round 6, finding 10: no call names an alternate
    view = GitStore(git_dir=tmp_path / "g", work_tree=tmp_path / "w", user_config=False)
    seen = _variables(run_git(tmp_path, ["status"], store=view))
    assert {name: seen[name] for name in seen if name.startswith("GIT_")} == {
        "GIT_DIR": str(tmp_path / "g"),
        "GIT_WORK_TREE": str(tmp_path / "w"),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_NO_REPLACE_OBJECTS": "1",
        **_NO_TRACE,
        **_NO_LAZY_FETCH,
    }


def test_real_git_writes_into_and_reads_from_a_store_whose_path_holds_a_colon(
    probe_repo: Path, tmp_path: Path
) -> None:
    objects = tmp_path / 'throw:away"objects'
    objects.mkdir()
    before = sorted(path.relative_to(probe_repo) for path in (probe_repo / ".git").rglob("*"))
    written = run_git(
        probe_repo, ["hash-object", "-w", "--stdin"], stdin=b"only here\n", store=GitStore(objects)
    )
    blob = written.decode().strip()
    with pytest.raises(GitRunError):
        run_git(probe_repo, ["cat-file", "blob", blob])  # the repository itself doesn't hold it
    assert run_git(probe_repo, ["cat-file", "blob", blob], store=GitStore(objects)) == b"only here\n"
    assert sorted(path.relative_to(probe_repo) for path in (probe_repo / ".git").rglob("*")) == before
    assert not list(objects.rglob("alternates"))


# --- the cause of a failure, by git's exit status and a stable prefix only (bhn-gqey.4, rulings 5 and 10) -------


@pytest.mark.parametrize(
    "line",
    [
        "fatal: detected dubious ownership in repository at '/x'",
        "fatal: unsafe repository ('/x' is owned by someone else)",
    ],
)
def test_gits_ownership_refusal_is_its_own_reason_and_quotes_nothing(
    fake_git: FakeGit, tmp_path: Path, line: str
) -> None:
    fake_git(f"echo 'warning: something first' >&2; echo \"{line}\" >&2; exit 128")
    with pytest.raises(GitRunError) as raised:
        run_git(tmp_path, ["rev-parse"])
    assert raised.value.reason is GitFailure.ownership
    assert "/x" not in str(raised.value)


@pytest.mark.parametrize(
    "body",
    [
        "echo 'fatal: something else' >&2; exit 128",
        "echo 'detected dubious ownership in repository at' >&2; exit 128",  # not at a line's start
        "echo 'fatal: detected dubious ownership in repository at /x'; exit 128",  # on standard output
    ],
)
def test_any_other_failure_stays_an_unexpected_exit(fake_git: FakeGit, tmp_path: Path, body: str) -> None:
    fake_git(body)
    with pytest.raises(GitRunError) as raised:
        run_git(tmp_path, ["rev-parse"])
    assert raised.value.reason is GitFailure.exit


def test_a_flood_on_standard_error_never_blocks_git(fake_git: FakeGit, tmp_path: Path) -> None:
    # Far past a pipe's buffer: git would block on a standard error no one reads, and run into the timeout.
    fake_git("head -c 2000000 /dev/zero >&2; echo done")
    assert run_git(tmp_path, ["status"]) == b"done\n"


def test_a_writer_left_on_standard_error_never_holds_the_answer(
    fake_git: FakeGit, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A child git leaves behind keeps standard error open; the answer comes once git itself has exited.
    monkeypatch.setattr(git_module, "GIT_TIMEOUT_SECONDS", 5.0)
    fake_git(
        "(exec >/dev/null; sleep 3) & echo 'fatal: detected dubious ownership in repository at x' >&2; exit 128"
    )
    with pytest.raises(GitRunError) as raised:
        run_git(tmp_path, ["status"])
    assert raised.value.reason is GitFailure.ownership


@pytest.mark.parametrize(
    ("printed", "version"),
    [
        ("git version 2.34.1", (2, 34, 1)),
        ("git version 2.39.3 (Apple Git-145)", (2, 39, 3)),
        ("git version 2.43.0.windows.1", (2, 43, 0)),
    ],
)
def test_the_version_is_read_from_git_version(
    fake_git: FakeGit, tmp_path: Path, printed: str, version: tuple[int, int, int]
) -> None:
    fake_git(f'[ "$6 $7" = "core.fsmonitor=false version" ] || exit 9\necho "{printed}"')
    assert git_version(tmp_path) == version


@pytest.mark.parametrize(
    "printed",
    ["", "git version", "version 2.40.0", "git version two", "git version 3.0", "git version 2.36.x"],
)
def test_a_version_git_doesnt_print_is_unreadable(fake_git: FakeGit, tmp_path: Path, printed: str) -> None:
    fake_git(f"echo '{printed}'")
    with pytest.raises(GitRunError) as raised:
        git_version(tmp_path)
    assert raised.value.reason is GitFailure.unreadable


def test_real_gits_version_is_read(tmp_path: Path) -> None:
    printed = subprocess.run(["git", "version"], capture_output=True, text=True, check=True).stdout
    major, minor, _ = git_version(tmp_path)
    assert printed.startswith(f"git version {major}.{minor}.")


@pytest.mark.parametrize(
    ("printed", "supported"),
    [
        ("git version 2.34.1", False),
        ("git version 2.34.2", True),
        ("git version 2.35.1", False),
        ("git version 2.35.2", True),
        ("git version 2.36.0", True),
        ("git version 2.34.1.windows.1", False),
        ("git version 2.39.3 (Apple Git-146)", True),
        ("git version 2.50.1", True),
        ("garbage", None),
    ],
)
def test_the_version_floor_is_2_34_2_or_2_35_2_on_the_2_35_line(printed: str, supported: bool | None) -> None:
    # bhn-gqey.4 final round, F2: 2.34.1 and 2.35.1 lack safe.directory ownership enforcement (CVE-2022-24765,
    # fixed in 2.34.2 and 2.35.2); a vendor suffix is ignored; an answer that doesn't parse is refused (None).
    version = parse_git_version(f"{printed}\n".encode())
    assert (None if version is None else git_supported(version)) is supported
