# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The storage layer's git runner: one fixed argument list, no shell, bounded output, a timeout and an
allowlisted environment (spec 003, FR-063, FR-065; CWE-78, CWE-400; lead ruling 2026-12-04, bhn-mol-9jv.8).

`run_git(root, args)` runs `git -C <root> -c core.hooksPath=<hooks> -c core.fsmonitor=false <args>` as an argument
list, never a string, so no shell sees a path. `<hooks>` is an empty private folder (`tempfile.mkdtemp`, mode 0700)
the call makes for itself and removes once git has exited, so no hook of the repository or of the user's
configuration runs: git 2.39's `write_locked_index` runs `post-index-change` for any index it writes, a throwaway
one too (round-3 finding, lead ruling 2026-12-05). Its `stdin` is either bytes, fed from a temporary file, or a
descriptor the caller opened, which git reads as it stands. Git's standard output is read through a poll selector
(no descriptor ceiling, unlike `select.select`), at most `GIT_OUTPUT_LIMIT` bytes plus one. Its standard error is
read alongside it, so git never blocks on it, and only its first 4 KiB are kept, for one purpose: when git exits
with another status, a line that starts with git's refusal of a repository it takes for someone else's ("detected
dubious ownership", or 2.35.2's "unsafe repository") makes the reason `ownership` (bhn-gqey.4, rulings 5 and 10).
No byte of it reaches a reason or a finding. It returns the output when git exits with an accepted status.
`digest_git` is the
same run, but it keeps only the size and the sha256 of the output, up to a limit the caller gives, so a file's
checkout bytes are compared without holding them. Every other outcome raises `GitRunError`, whose `reason` is one
fixed `GitFailure`: the input or the hooks folder can't be prepared, git can't be started, its output can't be
read, it runs past `GIT_TIMEOUT_SECONDS`, it writes more than the limit, or it exits with another status. Every
`OSError` and `ValueError` of preparing the input, starting git, polling and reading its output is one of those
reasons, never an error of its own; on any of them git is killed and reaped. A caller turns that into a
fail-closed refusal; no git text reaches a finding. `core.fsmonitor=false` keeps a repository's configured
monitor command from running: git runs it from any index it reads, the absent throwaway index of an attribute
view too (fsmonitor.c `tweak_fsmonitor`). Benchhand never sets `safe.directory`, in any file or `-c` (ruling
10): the user decides whose repository git may read. `git_version` gives the version of the `git` it starts.

The child's environment is built from an allowlist, never from the caller's environment minus a list (round 1,
finding 3): a removal list misses the next variable git learns to read, as `GIT_LITERAL_PATHSPECS` showed. Only
these reach git, each only when the caller has it set:

- `PATH`, so the `git` the user runs is found, and with it its helpers;
- `HOME` and `XDG_CONFIG_HOME`, so git finds the user's global configuration, and through it
  `core.attributesFile` and `core.excludesFile`, which the check must see as the user's git later will (lead
  ruling 3);
- `TMPDIR`, where git and its helpers put their temporary files.

`LANG` and `LC_ALL` are always `C`, so git's output is in one locale and parses. `GIT_TRACE2`, `GIT_TRACE2_PERF`
and `GIT_TRACE2_EVENT` are always `0`, so no Trace2 target writes a file while the check runs, inside the
repository or anywhere else (round 6, finding 7). Trace2 reads its targets from these variables first and only
then from `trace2.normalTarget`, `trace2.perfTarget` and `trace2.eventTarget`, and git 2.39's
`Documentation/config/trace2.txt` says each "may be overridden by" its variable and that "Trace2 config settings
are only read from the system and global config files; repository local and worktree config files and `-c`
command line arguments are not respected". Its `git.txt` (`GIT_TRACE2`) says a value of "0" disables the
target. So the variables switch every target off whatever any configuration file holds. `GIT_NO_LAZY_FETCH` is
always `1`, so a git that knows it (2.45 and later, `Documentation/RelNotes/2.45.0.txt` l.120) never fetches an
object a partial clone lacks: the read fails instead (bhn-gqey.4, ruling 9). No other `GIT_*`
variable of the
caller reaches git: none that points it at another repository, index or object store, none that adds or
replaces configuration (`GIT_CONFIG_*`, `GIT_CONFIG_PARAMETERS`), and none that changes how a pathspec matches
(`GIT_LITERAL_PATHSPECS`, `GIT_GLOB_PATHSPECS`, `GIT_NOGLOB_PATHSPECS`, `GIT_ICASE_PATHSPECS`). Git then reads
the repository at `root`, its system file and the user's own configuration, as the user's git does when it later
adds and checks out the files.

The one exception is a `GitStore` the caller passes for one call: the runner itself then sets
`GIT_OBJECT_DIRECTORY`, `GIT_INDEX_FILE`, `GIT_DIR` and `GIT_WORK_TREE` to the folders it names, so the byte
oracle of `storage.oracle` writes its objects and indexes there, never into the repository, and asks git about
a throwaway working tree that holds one attribute view. No call ever sets `GIT_ALTERNATE_OBJECT_DIRECTORIES` or
writes an `objects/info/alternates` file (round 6, finding 10): a call that reads a throwaway blob names its
throwaway object folder as the only one. A store with `user_config=False`
also sets `GIT_CONFIG_NOSYSTEM=1`, `GIT_CONFIG_GLOBAL=/dev/null` and `GIT_NO_REPLACE_OBJECTS=1`, so git reads
neither the system nor the user's configuration, only the repository's own and the command line, and honours
no replace ref: every call in a view, and every call that builds an index or reads an object, uses it (lead
ruling 1, rounds 4 and 5). The user's conversion settings reach those calls only as `-c` settings that
`storage.oracle.isolation` reads from the real configuration first (lead ruling H3). Every other call reads
both, as the user's git does.

The bounds (ADR-0024). STUB(bhn-mol-9jv.9): spec 009's limit registry has no entry for either yet; that task
swaps each constant for its registry entry. Until then each is a fixed estimate:

| Bound | Constant | Default | Ceiling |
|---|---|---|---|
| bytes of standard output one git call may write | `GIT_OUTPUT_LIMIT` | 4 MiB | 64 MiB |
| seconds one git call may run, start to exit | `GIT_TIMEOUT_SECONDS` | 30 | 300 |

What this runner doesn't guard against (single-user threat model, FR-063): the `git` it runs is the first on the
caller's `PATH`, and the user's own configuration files are read as they stand.
"""

from __future__ import annotations

import enum
import hashlib
import os
import re
import selectors
import shutil
import subprocess
import tempfile
import time
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Protocol

__all__ = [
    "GIT_FLOOR",
    "GIT_FLOOR_2_35",
    "GIT_OUTPUT_LIMIT",
    "GIT_TIMEOUT_SECONDS",
    "NO_LAZY_FETCH_SINCE",
    "PASSED_VARIABLES",
    "GitFailure",
    "GitRunError",
    "GitStore",
    "digest_git",
    "git_environment",
    "git_supported",
    "git_version",
    "parse_git_version",
    "run_git",
]

# STUB(bhn-mol-9jv.9): the bytes of standard output one git call may write; default 4 MiB, ceiling 64 MiB. Spec
# 009's registry has no entry for it yet (ADR-0024); the value is a fixed estimate until the swap.
GIT_OUTPUT_LIMIT = 4 * 1024 * 1024
# STUB(bhn-mol-9jv.9): the seconds one git call may run, start to exit; default 30, ceiling 300. As above.
GIT_TIMEOUT_SECONDS = 30.0

# The oldest git the check runs on (bhn-gqey.4, ruling 6, raised in its final round, F2): Ubuntu 22.04's line, against
# whose source every command the check runs is proven to read no index of the repository, convert no byte and write
# nowhere but its scratch folder, at the first patch release that enforces `safe.directory` ownership (2.34.2, and
# 2.35.2 on the 2.35 line: CVE-2022-24765, `Documentation/RelNotes/2.34.2.txt` and `2.35.2.txt`). Any 2.36 or later
# passes. `git_supported` reads it.
GIT_FLOOR = (2, 34, 2)
# The 2.35 line's first release with the ownership check; 2.35.0 and 2.35.1 lack it.
GIT_FLOOR_2_35 = (2, 35, 2)
# The first git that honours `GIT_NO_LAZY_FETCH` (`Documentation/RelNotes/2.45.0.txt` l.120; git 2.44's git(1) has no
# such variable). Below it a partial clone is refused, as any read could fetch (ruling 9).
NO_LAZY_FETCH_SINCE = (2, 45)

# The only variables of the caller's environment git sees; the module docstring says why each is kept.
PASSED_VARIABLES = ("PATH", "HOME", "XDG_CONFIG_HOME", "TMPDIR")
_LOCALE = {"LANG": "C", "LC_ALL": "C"}
# Every Trace2 target off (round 6, finding 7); the module docstring says why the variables win over any file.
_NO_TRACE = {"GIT_TRACE2": "0", "GIT_TRACE2_PERF": "0", "GIT_TRACE2_EVENT": "0"}
# No lazy fetch of a missing object from a promisor remote (git 2.45 and later, `Documentation/RelNotes/2.45.0.txt`
# l.120 and git(1) `GIT_NO_LAZY_FETCH`); an older git ignores it, so `storage.repository` refuses a partial clone
# there (bhn-gqey.4, ruling 9).
_NO_LAZY_FETCH = {"GIT_NO_LAZY_FETCH": "1"}
# How much of git's standard error is kept, only to name a cause by the start of one of its lines.
_ERRORS_KEPT = 4096
# The start of git's refusal of a repository it takes for someone else's, in the `C` locale: git 2.35.2's
# setup.c `unsafe repository ('%s' is owned by someone else)`, and 2.36 and later's `detected dubious ownership`.
_OWNERSHIP = (b"fatal: detected dubious ownership in repository at ", b"fatal: unsafe repository (")
# `git version` prints `git version <major>.<minor>.<patch>`, and a build may add its own suffix (`.windows.1`,
# ` (Apple Git-146)`); the leading three numbers are read and the rest is ignored. Anything else is unreadable.
_VERSION = re.compile(rb"git version (\d+)\.(\d+)\.(\d+)(?![0-9])[^\n]*\n")

_FSMONITOR = ("-c", "core.fsmonitor=false")
_CHUNK = 65536


class GitFailure(enum.StrEnum):
    """Why git gave no answer. The values are fixed text, safe to show in a finding."""

    no_input = "git's input could not be prepared"
    unavailable = "git could not be started"
    timeout = "git ran past its time limit"
    too_long = "git wrote more than its output limit"
    exit = "git exited with an unexpected status"
    unreadable = "git's answer could not be read"
    ownership = "git refused the repository as owned by someone else"


class GitRunError(Exception):
    """Git gave no usable answer; `reason` says why, in fixed text."""

    def __init__(self, reason: GitFailure) -> None:
        super().__init__(reason.value)
        self.reason = reason


def git_environment(source: Mapping[str, str]) -> dict[str, str]:
    """The child's environment: the `PASSED_VARIABLES` that `source` sets, the `C` locale, no Trace2 target and no
    lazy fetch."""
    return {
        **{name: source[name] for name in PASSED_VARIABLES if name in source},
        **_LOCALE,
        **_NO_TRACE,
        **_NO_LAZY_FETCH,
    }


@dataclass(frozen=True)
class GitStore:
    """Throwaway folders for one git call, in place of the repository's own: `objects` as its only object
    folder, `index` as its index file, `work_tree` as its working tree, with `git_dir` the repository's own git
    folder named outright. `None` keeps the repository's. `user_config=False` keeps the system and the user's
    configuration, and every replace ref, from git."""

    objects: Path | None = None
    index: Path | None = None
    user_config: bool = True
    git_dir: Path | None = None
    work_tree: Path | None = None

    def environment(self) -> dict[str, str]:
        """The variables the runner sets for the call, each only for a folder given."""
        found: dict[str, str] = {}
        if self.objects is not None:
            found["GIT_OBJECT_DIRECTORY"] = str(self.objects)
        if self.index is not None:
            found["GIT_INDEX_FILE"] = str(self.index)
        if self.git_dir is not None:
            found["GIT_DIR"] = str(self.git_dir)
        if self.work_tree is not None:
            found["GIT_WORK_TREE"] = str(self.work_tree)
        if not self.user_config:
            found["GIT_CONFIG_NOSYSTEM"] = "1"
            found["GIT_CONFIG_GLOBAL"] = os.devnull
            found["GIT_NO_REPLACE_OBJECTS"] = "1"
        return found


class _Sink(Protocol):
    def room(self) -> int:
        """How many more bytes it takes before it refuses: its limit plus one, less what it holds."""
        raise NotImplementedError

    def add(self, chunk: bytes) -> None:
        """Take `chunk`; `too_long` once past the limit."""
        raise NotImplementedError


class _Buffer:
    """Git's output, kept whole up to `limit` bytes; one byte more is `too_long`."""

    def __init__(self, limit: int) -> None:
        self._limit = limit
        self._chunks: list[bytes] = []
        self._size = 0

    def room(self) -> int:
        return self._limit + 1 - self._size

    def add(self, chunk: bytes) -> None:
        self._chunks.append(chunk)
        self._size += len(chunk)
        if self._size > self._limit:
            raise GitRunError(GitFailure.too_long)

    def value(self) -> bytes:
        return b"".join(self._chunks)


class _Digest:
    """The size and sha256 of git's output, up to `limit` bytes; one byte more is `too_long`."""

    def __init__(self, limit: int) -> None:
        self._limit = limit
        self._hash = hashlib.sha256()
        self._size = 0

    def room(self) -> int:
        return self._limit + 1 - self._size

    def add(self, chunk: bytes) -> None:
        self._hash.update(chunk)
        self._size += len(chunk)
        if self._size > self._limit:
            raise GitRunError(GitFailure.too_long)

    def value(self) -> tuple[int, bytes]:
        return self._size, self._hash.digest()


def _ready(selector: selectors.BaseSelector, deadline: float) -> set[int]:
    """The descriptors with something to read, once one has; past the deadline is `timeout`."""
    remaining = deadline - time.monotonic()
    try:
        events = selector.select(remaining) if remaining > 0 else []
    except (OSError, ValueError):
        raise GitRunError(GitFailure.unreadable) from None
    if not events:
        raise GitRunError(GitFailure.timeout)
    return {key.fd for key, _ in events}


def _read(fd: int, room: int) -> bytes:
    try:
        return os.read(fd, min(_CHUNK, room))
    except (OSError, ValueError):
        raise GitRunError(GitFailure.unreadable) from None


class _Errors:
    """The first `_ERRORS_KEPT` bytes of git's standard error, read only to name a cause by a stable prefix
    (`failure`); the rest is read and dropped, and no byte of it reaches a finding."""

    def __init__(self) -> None:
        self.head = b""

    def add(self, chunk: bytes) -> None:
        self.head = (self.head + chunk)[:_ERRORS_KEPT]

    def failure(self) -> GitFailure:
        """Why git exited with another status: `ownership` for git's refusal of a repository it takes for someone
        else's, by the start of one of its lines, else `exit`."""
        lines = self.head.split(b"\n")
        if any(line.startswith(_OWNERSHIP) for line in lines):
            return GitFailure.ownership
        return GitFailure.exit


def _drain(fd: int, errors: _Errors, selector: selectors.BaseSelector) -> None:
    """One read of git's standard error; at its end it is no longer waited on."""
    chunk = _read(fd, _CHUNK)
    if chunk:
        errors.add(chunk)
        return
    try:
        selector.unregister(fd)
    except (OSError, ValueError, KeyError):
        raise GitRunError(GitFailure.unreadable) from None


def _collect(fds: tuple[int, int], deadline: float, sink: _Sink, errors: _Errors) -> None:
    """Git's standard output up to its end, into `sink`, which refuses more than its limit, and what git writes
    to its standard error meanwhile, into `errors`. A poll selector waits, so a descriptor past `select.select`'s
    ceiling is read like any other."""
    out, err = fds
    try:
        selector = selectors.DefaultSelector()
    except (OSError, ValueError):
        raise GitRunError(GitFailure.unreadable) from None
    with selector:
        try:
            selector.register(out, selectors.EVENT_READ)
            selector.register(err, selectors.EVENT_READ)
        except (OSError, ValueError):
            raise GitRunError(GitFailure.unreadable) from None
        while True:
            ready = _ready(selector, deadline)
            if err in ready:
                _drain(err, errors, selector)
            if out in ready:
                chunk = _read(out, sink.room())
                if not chunk:
                    return
                sink.add(chunk)


def _rest(fd: int, errors: _Errors) -> None:
    """What git left in its standard error once it has exited, without waiting on a writer it may have left
    behind: at most `_ERRORS_KEPT` bytes more."""
    try:
        os.set_blocking(fd, False)
        while len(errors.head) < _ERRORS_KEPT and (chunk := os.read(fd, _CHUNK)):
            errors.add(chunk)
    except (OSError, ValueError):
        return  # nothing more to read now: the cause stays `exit`


def _feed(stdin: bytes) -> IO[bytes]:
    """A temporary file holding `stdin`, at its start."""
    try:
        feed = tempfile.TemporaryFile()
    except OSError:
        raise GitRunError(GitFailure.no_input) from None
    try:
        feed.write(stdin)
        feed.seek(0)
    except OSError:
        feed.close()
        raise GitRunError(GitFailure.no_input) from None
    return feed


def _spawn(argv: list[str], stdin: IO[bytes] | int, environment: dict[str, str]) -> subprocess.Popen[bytes]:
    try:
        return subprocess.Popen(
            argv,
            stdin=stdin,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=environment,
            close_fds=True,
        )
    except (OSError, ValueError):
        raise GitRunError(GitFailure.unavailable) from None


def _start(argv: list[str], stdin: bytes | int, environment: dict[str, str]) -> subprocess.Popen[bytes]:
    """Git started on `stdin`: a descriptor as it stands, or bytes through a temporary file."""
    if isinstance(stdin, int):
        return _spawn(argv, stdin, environment)
    with _feed(stdin) as feed:
        return _spawn(argv, feed, environment)


def _wait(process: subprocess.Popen[bytes], deadline: float) -> int:
    try:
        return process.wait(timeout=max(deadline - time.monotonic(), 0.0))
    except subprocess.TimeoutExpired:
        raise GitRunError(GitFailure.timeout) from None


@dataclass(frozen=True)
class _Call:
    stdin: bytes | int
    accept: Collection[int]
    store: GitStore | None


def _hooks() -> str:
    """An empty private folder for `core.hooksPath`, made for one call."""
    try:
        return tempfile.mkdtemp(prefix="benchhand-hooks-")
    except OSError:
        raise GitRunError(GitFailure.no_input) from None


def _run(root: Path, args: Sequence[str], sink: _Sink, call: _Call) -> None:
    hooks = _hooks()
    try:
        _run_with(root, ["-c", f"core.hooksPath={hooks}", *_FSMONITOR, *args], sink, call)
    finally:
        shutil.rmtree(hooks, ignore_errors=True)  # a temporary folder left behind is no refusal


def _run_with(root: Path, args: Sequence[str], sink: _Sink, call: _Call) -> None:
    argv = ["git", "-C", str(root), *args]
    environment = {**git_environment(os.environ), **(call.store.environment() if call.store else {})}
    process = _start(argv, call.stdin, environment)
    deadline = time.monotonic() + GIT_TIMEOUT_SECONDS  # from the start of git to its exit
    errors = _Errors()
    try:
        assert process.stdout is not None and process.stderr is not None  # stdout=PIPE, stderr=PIPE
        _collect((process.stdout.fileno(), process.stderr.fileno()), deadline, sink, errors)
        status = _wait(process, deadline)
        if status not in call.accept:
            _rest(process.stderr.fileno(), errors)
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
        for stream in (process.stdout, process.stderr):
            if stream is not None:
                stream.close()
    if status not in call.accept:
        raise GitRunError(errors.failure())


def run_git(
    root: Path,
    args: Sequence[str],
    *,
    stdin: bytes | int = b"",
    accept: Collection[int] = (0,),
    store: GitStore | None = None,
) -> bytes:
    """Git's standard output for `git -C <root> <args>`, when it exits with a status in `accept`; otherwise
    `GitRunError`. `stdin` is fed to git whole: bytes, or a descriptor read from where it stands. `store` names
    the throwaway folders this one call uses."""
    sink = _Buffer(GIT_OUTPUT_LIMIT)
    _run(root, args, sink, _Call(stdin, accept, store))
    return sink.value()


def digest_git(
    root: Path,
    args: Sequence[str],
    *,
    limit: int,
    stdin: bytes | int = b"",
    store: GitStore | None = None,
) -> tuple[int, bytes]:
    """The size and sha256 of git's standard output, as for `run_git`; more than `limit` bytes is `too_long`."""
    sink = _Digest(limit)
    _run(root, args, sink, _Call(stdin, (0,), store))
    return sink.value()


def parse_git_version(printed: bytes) -> tuple[int, int, int] | None:
    """The leading `major.minor.patch` of what `git version` printed, or `None` when it isn't in that form."""
    found = _VERSION.fullmatch(printed)
    return None if found is None else (int(found[1]), int(found[2]), int(found[3]))


def git_supported(version: tuple[int, int, int]) -> bool:
    """Whether `version` is at or above the floor: 2.34.2 on the 2.34 line, 2.35.2 on the 2.35 line, any 2.36 or
    later (`GIT_FLOOR`, `GIT_FLOOR_2_35`)."""
    if version[:2] == GIT_FLOOR_2_35[:2]:
        return version >= GIT_FLOOR_2_35
    return version >= GIT_FLOOR


def git_version(root: Path) -> tuple[int, int, int]:
    """The version of the `git` the runner starts, from `git version`, which reads no repository; any other
    answer is `unreadable`."""
    found = parse_git_version(run_git(root, ["version"]))
    if found is None:
        raise GitRunError(GitFailure.unreadable)
    return found
