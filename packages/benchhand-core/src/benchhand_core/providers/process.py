# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""One provider process: the job service's supervisor, the provider under it, and three pipes.

`ProviderProcess` starts the job supervisor (`benchhand_core.jobs.supervisor`), which starts the
provider in a process group of its own and kills that group when the provider ends, when this
process ends however abruptly, or when it is asked to stop; should the supervisor itself be killed,
its anchor kills the group (research R3, FR-024). The provider runs in the project root (FR-002)
with a fixed allowlist of environment variables (research R17, A-4). Standard error is read
continuously into a ring of its last bytes (FR-004) and never parsed.

This module signals only the supervisor it started and has not reaped, never a recorded pid and
never a process group (FR-025): the supervisor, which holds the group, does.
"""

from __future__ import annotations

import os
import subprocess
import threading
from collections.abc import Mapping, Sequence
from contextlib import suppress
from pathlib import Path
from types import TracebackType
from typing import IO

from benchhand_core.jobs.identity import require_posix
from benchhand_core.jobs.process import DEFAULT_GRACE_SECONDS, await_start, stop_supervisor, supervisor_argv

STDERR_RING_BYTES = 64 * 1024  # STUB(bhn-mol-psm3.7): providers.stderr_ring_bytes, research R9's default
STDERR_TAIL_BYTES = 4 * 1024  # STUB(bhn-mol-psm3.7): providers.stderr_tail_bytes, research R9's default

# Research R17: passed on when set in the host's own environment.
INHERITED_VARIABLES = ("PATH", "HOME", "LANG", "LC_ALL", "LC_CTYPE", "TZ", "TMPDIR")
# Research R17: the variables the host sets for a provider. No proxy variable and no secret (A-4).
HOST_VARIABLES = frozenset({"BENCHHAND_ENV_KEY", "BENCHHAND_PROVIDER_FILES", "FREECADCMD", "QT_QPA_PLATFORM"})


def provider_environment(
    host: Mapping[str, str], inherited: Mapping[str, str] | None = None
) -> dict[str, str]:
    """A provider's whole environment: the allowlisted variables of `inherited` (by default this
    process's environment) that are set, and the host-set variables `host`. Raises ValueError for
    a name in `host` that research R17 does not list, so nothing else can reach a provider."""
    unknown = sorted(set(host) - HOST_VARIABLES)
    if unknown:
        raise ValueError(f"not a host-set provider variable: {', '.join(unknown)}")
    source = os.environ if inherited is None else inherited
    environment = {name: source[name] for name in INHERITED_VARIABLES if name in source}
    environment.update(host)
    return environment


def _check_sizes(ring_bytes: int, tail_bytes: int) -> None:
    if not 0 < tail_bytes <= ring_bytes:
        raise ValueError(
            f"the stderr tail ({tail_bytes} B) must be positive and fit the ring ({ring_bytes} B)"
        )


class StderrRing:
    """The last `ring_bytes` bytes a pipe delivered, read on a thread of its own until end of file.

    The bytes are raw provider output and may hold anything, secrets included. They are for host
    code only: no sink (a log, a finding, a tool result) may show them before FR-073's filter has
    run over them."""

    def __init__(self, pipe: IO[bytes], ring_bytes: int, tail_bytes: int) -> None:
        _check_sizes(ring_bytes, tail_bytes)
        self._pipe = pipe
        self._ring_bytes = ring_bytes
        self._tail_bytes = tail_bytes
        self._buffer = bytearray()
        self._lock = threading.Lock()
        self._thread = threading.Thread(target=self._drain, name="provider-stderr", daemon=True)
        self._thread.start()

    def _drain(self) -> None:
        fd = self._pipe.fileno()
        try:
            while chunk := os.read(fd, self._ring_bytes):
                with self._lock:
                    self._buffer += chunk
                    del self._buffer[: -self._ring_bytes]
        except OSError:
            pass  # the pipe broke; what was read stays
        finally:
            self._pipe.close()

    def contents(self) -> bytes:
        """Everything the ring holds: at most the last `ring_bytes` bytes."""
        with self._lock:
            return bytes(self._buffer)

    def tail(self) -> bytes:
        """The failure tail: the last `tail_bytes` bytes."""
        with self._lock:
            return bytes(self._buffer[-self._tail_bytes :])

    def wait_closed(self, timeout: float) -> bool:
        """Wait up to `timeout` seconds for end of file, which comes once every process holding the
        pipe is gone. Whether it came."""
        self._thread.join(timeout)
        return not self._thread.is_alive()


class ProviderProcess:
    """A provider started under the job supervisor, with pipes on its standard input, output and
    error. `pid` is the supervisor's.

    `stdin` and `stdout` are unbuffered and belong to the caller, who speaks the protocol over them.
    Standard error goes to `stderr`, a `StderrRing` of `providers.stderr_ring_bytes`; its `tail()`
    is the failure tail of `providers.stderr_tail_bytes`. That tail is raw: host code may read it,
    but no sink may show it unfiltered (FR-073's filter, a later bead)."""

    def __init__(
        self,
        command: Sequence[str],
        *,
        project_root: Path,
        host_variables: Mapping[str, str] | None = None,
        grace_seconds: float = DEFAULT_GRACE_SECONDS,
    ) -> None:
        """Raises ValueError for a variable `provider_environment` refuses, and what
        `subprocess.Popen` raises when the command cannot be executed, for example
        FileNotFoundError or PermissionError."""
        require_posix()
        if not command:
            raise ValueError("a provider process needs a command")
        ring_bytes, tail_bytes = STDERR_RING_BYTES, STDERR_TAIL_BYTES
        _check_sizes(ring_bytes, tail_bytes)
        self.command = tuple(command)
        self.grace_seconds = grace_seconds
        environment = provider_environment(host_variables or {})
        read_fd, write_fd = os.pipe()
        try:
            # STUB(bhn-iqe2): SupervisedProcess has no pipes mode yet (ledger 010-M2), so this starts
            # the supervisor itself with SupervisedProcess's arguments; swap to the pipes mode.
            self._popen = subprocess.Popen(
                supervisor_argv(grace_seconds, write_fd, self.command),
                cwd=project_root,
                env=environment,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                bufsize=0,
                pass_fds=(write_fd,),
                start_new_session=True,
            )
        except BaseException:
            os.close(read_fd)
            raise
        finally:
            os.close(write_fd)
        stdin, stdout, stderr = self._popen.stdin, self._popen.stdout, self._popen.stderr
        assert stdin is not None and stdout is not None and stderr is not None  # three pipes asked for
        self.stdin: IO[bytes] = stdin
        self.stdout: IO[bytes] = stdout
        self.stderr = StderrRing(stderr, ring_bytes, tail_bytes)
        try:
            await_start(self._popen, read_fd, self.command[0])
        except BaseException:
            self.close()
            raise

    @property
    def pid(self) -> int:
        return self._popen.pid

    def wait(self, timeout: float | None = None) -> int:
        """Wait for the provider to end and its group to be gone. Returns the provider's status (a
        negative status is the signal that ended it); raises subprocess.TimeoutExpired."""
        return self._popen.wait(timeout)

    def terminate(self) -> int:
        """Stop the provider: TERM to its group, KILL after the grace period, by the supervisor's
        rules. Returns the provider's status once its group is gone. Idempotent."""
        return stop_supervisor(self._popen, self.grace_seconds)

    def kill(self) -> int:
        """End the provider's group now: KILL to the supervisor, a no-op once it is reaped. The
        supervisor's anchor then kills the group within its poll period. Takes no lock, writes
        nothing and waits for no reader, so a provider that never reads its input and has filled its
        output cannot hold it up (security review S6). Returns the supervisor's status. Idempotent."""
        self._popen.kill()
        return self._popen.wait()

    def close(self) -> None:
        """Kill the provider and close the caller's pipes. Standard error closes at its end of file."""
        self.kill()
        for pipe in (self.stdin, self.stdout):
            with suppress(OSError):
                pipe.close()

    def __enter__(self) -> ProviderProcess:
        return self

    def __exit__(
        self, kind: type[BaseException] | None, error: BaseException | None, traceback: TracebackType | None
    ) -> None:
        self.close()
