# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The storage layer's git runner: one fixed argument list, no shell, bounded output, a timeout and an
allowlisted environment (spec 003, FR-063, FR-065; CWE-78, CWE-400; lead ruling 2026-12-04, bhn-mol-9jv.8).

`run_git(root, args)` runs `git -C <root> -c core.fsmonitor=false <args>` as an argument list, never a string, so
no shell sees a path. It feeds `stdin` from a temporary file, reads at most `GIT_OUTPUT_LIMIT` bytes plus one
from git's standard output and discards its standard error, unread. It returns the output when git exits with an
accepted status. Every other outcome raises `GitRunError`, whose `reason` is one fixed `GitFailure`: the input
can't be prepared, git can't be started, its output can't be read, it runs past `GIT_TIMEOUT_SECONDS`, it writes
more than the limit, or it exits with another status. Every `OSError` of preparing the input, starting git and
reading its output is one of those reasons, never an `OSError` of its own. A caller turns that into a
fail-closed refusal; no git text reaches a finding. `core.fsmonitor=false` keeps a repository's configured
monitor command from running.

The child's environment is built from an allowlist, never from the caller's environment minus a list (round 1,
finding 3): a removal list misses the next variable git learns to read, as `GIT_LITERAL_PATHSPECS` showed. Only
these reach git, each only when the caller has it set:

- `PATH`, so the `git` the user runs is found, and with it its helpers;
- `HOME` and `XDG_CONFIG_HOME`, so git finds the user's global configuration, and through it
  `core.attributesFile` and `core.excludesFile`, which the check must see as the user's git later will (lead
  ruling 3);
- `TMPDIR`, where git and its helpers put their temporary files.

`LANG` and `LC_ALL` are always `C`, so git's output is in one locale and parses. No `GIT_*` variable reaches
git: none that points it at another repository, index or object store, none that adds or replaces
configuration (`GIT_CONFIG_*`, `GIT_CONFIG_PARAMETERS`), and none that changes how a pathspec matches
(`GIT_LITERAL_PATHSPECS`, `GIT_GLOB_PATHSPECS`, `GIT_NOGLOB_PATHSPECS`, `GIT_ICASE_PATHSPECS`). Git then reads
the repository at `root`, its system file and the user's own configuration, as the user's git does when it later
adds and checks out the files.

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
import os
import select
import subprocess
import tempfile
import time
from collections.abc import Collection, Mapping, Sequence
from pathlib import Path
from typing import IO

__all__ = [
    "GIT_OUTPUT_LIMIT",
    "GIT_TIMEOUT_SECONDS",
    "PASSED_VARIABLES",
    "GitFailure",
    "GitRunError",
    "git_environment",
    "run_git",
]

# STUB(bhn-mol-9jv.9): the bytes of standard output one git call may write; default 4 MiB, ceiling 64 MiB. Spec
# 009's registry has no entry for it yet (ADR-0024); the value is a fixed estimate until the swap.
GIT_OUTPUT_LIMIT = 4 * 1024 * 1024
# STUB(bhn-mol-9jv.9): the seconds one git call may run, start to exit; default 30, ceiling 300. As above.
GIT_TIMEOUT_SECONDS = 30.0

# The only variables of the caller's environment git sees; the module docstring says why each is kept.
PASSED_VARIABLES = ("PATH", "HOME", "XDG_CONFIG_HOME", "TMPDIR")
_LOCALE = {"LANG": "C", "LC_ALL": "C"}

_HARDENING = ("-c", "core.fsmonitor=false")
_CHUNK = 65536


class GitFailure(enum.StrEnum):
    """Why git gave no answer. The values are fixed text, safe to show in a finding."""

    no_input = "git's input could not be prepared"
    unavailable = "git could not be started"
    timeout = "git ran past its time limit"
    too_long = "git wrote more than its output limit"
    exit = "git exited with an unexpected status"
    unreadable = "git's answer could not be read"


class GitRunError(Exception):
    """Git gave no usable answer; `reason` says why, in fixed text."""

    def __init__(self, reason: GitFailure) -> None:
        super().__init__(reason.value)
        self.reason = reason


def git_environment(source: Mapping[str, str]) -> dict[str, str]:
    """The child's environment: the `PASSED_VARIABLES` that `source` sets, and the `C` locale."""
    return {**{name: source[name] for name in PASSED_VARIABLES if name in source}, **_LOCALE}


def _collect(fd: int, deadline: float) -> bytes:
    """Git's standard output up to its end: at most `GIT_OUTPUT_LIMIT` bytes plus one are ever read."""
    chunks: list[bytes] = []
    size = 0
    while True:
        remaining = deadline - time.monotonic()
        try:
            ready = remaining > 0 and select.select([fd], [], [], remaining)[0]
            chunk = os.read(fd, min(_CHUNK, GIT_OUTPUT_LIMIT + 1 - size)) if ready else None
        except OSError:
            raise GitRunError(GitFailure.unreadable) from None
        if chunk is None:
            raise GitRunError(GitFailure.timeout)
        if not chunk:
            return b"".join(chunks)
        chunks.append(chunk)
        size += len(chunk)
        if size > GIT_OUTPUT_LIMIT:
            raise GitRunError(GitFailure.too_long)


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


def _start(argv: list[str], stdin: bytes) -> subprocess.Popen[bytes]:
    with _feed(stdin) as feed:
        try:
            return subprocess.Popen(
                argv,
                stdin=feed,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                env=git_environment(os.environ),
                close_fds=True,
            )
        except OSError:
            raise GitRunError(GitFailure.unavailable) from None


def _wait(process: subprocess.Popen[bytes], deadline: float) -> int:
    try:
        return process.wait(timeout=max(deadline - time.monotonic(), 0.0))
    except subprocess.TimeoutExpired:
        raise GitRunError(GitFailure.timeout) from None


def run_git(root: Path, args: Sequence[str], *, stdin: bytes = b"", accept: Collection[int] = (0,)) -> bytes:
    """Git's standard output for `git -C <root> <args>`, when it exits with a status in `accept`; otherwise
    `GitRunError`. `stdin` is fed to git whole."""
    argv = ["git", "-C", str(root), *_HARDENING, *args]
    deadline = time.monotonic() + GIT_TIMEOUT_SECONDS
    process = _start(argv, stdin)
    try:
        assert process.stdout is not None  # stdout=PIPE
        output = _collect(process.stdout.fileno(), deadline)
        status = _wait(process, deadline)
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
        if process.stdout is not None:
            process.stdout.close()
    if status not in accept:
        raise GitRunError(GitFailure.exit)
    return output
