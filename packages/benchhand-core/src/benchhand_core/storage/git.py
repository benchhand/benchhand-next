# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The storage layer's git runner: one fixed argument list, no shell, bounded output, a timeout and a scrubbed
environment (spec 003, FR-063, FR-065; CWE-78, CWE-400; lead ruling 2026-12-04, bhn-mol-9jv.8).

`run_git(root, args)` runs `git -C <root> -c core.fsmonitor=false <args>` as an argument list, never a string, so
no shell sees a path. It feeds `stdin` from a temporary file, reads at most `GIT_OUTPUT_LIMIT` bytes plus one
from git's standard output and discards its standard error, unread. It returns the output when git exits with an
accepted status. Every other outcome raises `GitRunError`, whose `reason` is one fixed `GitFailure`: git can't be
started, it runs past `GIT_TIMEOUT_SECONDS`, it writes more than the limit, or it exits with another status. A
caller turns that into a fail-closed refusal; no git text reaches a finding. `core.fsmonitor=false` keeps a
repository's configured monitor command from running.

The child's environment is the caller's with every variable removed that would point git at another repository,
index or object store, or change which configuration and attributes it reads: `SCRUBBED_VARIABLES`, and every
name that starts with one of `SCRUBBED_PREFIXES` (`GIT_CONFIG_GLOBAL`, `GIT_CONFIG_SYSTEM`, `GIT_CONFIG_NOSYSTEM`,
`GIT_CONFIG_COUNT` with its `GIT_CONFIG_KEY_<n>` and `GIT_CONFIG_VALUE_<n>`, `GIT_CONFIG_PARAMETERS`,
`GIT_ATTR_NOSYSTEM`, `GIT_ATTR_SOURCE` and the rest). Git then reads the repository at `root` and the user's own
configuration, as the user's git does when it later adds and checks out the files.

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

__all__ = [
    "GIT_OUTPUT_LIMIT",
    "GIT_TIMEOUT_SECONDS",
    "SCRUBBED_PREFIXES",
    "SCRUBBED_VARIABLES",
    "GitFailure",
    "GitRunError",
    "git_environment",
    "run_git",
]

# STUB(no limit-registry entry, ADR-0024): the bytes of standard output one git call may write. Spec 009's
# registry has no entry for it, and this change adds none; the value is a fixed estimate until one is named.
GIT_OUTPUT_LIMIT = 4 * 1024 * 1024
# STUB(no limit-registry entry, ADR-0024): the seconds one git call may run, start to exit. As above.
GIT_TIMEOUT_SECONDS = 30.0

SCRUBBED_VARIABLES = frozenset(
    {
        "GIT_DIR",
        "GIT_COMMON_DIR",
        "GIT_WORK_TREE",
        "GIT_INDEX_FILE",
        "GIT_OBJECT_DIRECTORY",
        "GIT_REFERENCE_BACKEND",
        "GIT_CONFIG",
    }
)
SCRUBBED_PREFIXES = ("GIT_CONFIG_", "GIT_ATTR_")

_HARDENING = ("-c", "core.fsmonitor=false")
_CHUNK = 65536


class GitFailure(enum.StrEnum):
    """Why git gave no answer. The values are fixed text, safe to show in a finding."""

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


def _scrubbed(name: str) -> bool:
    return name in SCRUBBED_VARIABLES or name.startswith(SCRUBBED_PREFIXES)


def git_environment(source: Mapping[str, str]) -> dict[str, str]:
    """`source` without the variables the runner removes."""
    return {name: value for name, value in source.items() if not _scrubbed(name)}


def _collect(fd: int, deadline: float) -> bytes:
    """Git's standard output up to its end: at most `GIT_OUTPUT_LIMIT` bytes plus one are ever read."""
    chunks: list[bytes] = []
    size = 0
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0 or not select.select([fd], [], [], remaining)[0]:
            raise GitRunError(GitFailure.timeout)
        chunk = os.read(fd, min(_CHUNK, GIT_OUTPUT_LIMIT + 1 - size))
        if not chunk:
            return b"".join(chunks)
        chunks.append(chunk)
        size += len(chunk)
        if size > GIT_OUTPUT_LIMIT:
            raise GitRunError(GitFailure.too_long)


def _start(argv: list[str], stdin: bytes) -> subprocess.Popen[bytes]:
    with tempfile.TemporaryFile() as feed:
        feed.write(stdin)
        feed.seek(0)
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
