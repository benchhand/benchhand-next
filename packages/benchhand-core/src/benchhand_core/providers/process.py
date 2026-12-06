# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""One provider process: the job service's supervisor, the provider under it, and three pipes.

`ProviderProcess` starts the job supervisor (`benchhand_core.jobs.supervisor`), which starts the
provider in a process group of its own and kills that group when the provider ends, when this
process ends however abruptly, or when it is asked to stop; should the supervisor itself be killed,
its anchor kills the group (research R3, FR-024). The provider runs in the project root (FR-002)
with exactly the allowlisted environment of research R17 (A-4): the supervisor execs it with that
mapping, so nothing the supervisor's own interpreter adds reaches it. Standard error is read
continuously into a ring of its last bytes (FR-004) and never parsed.

Teardown (FR-024, FR-025). `kill()` and `close()` send SIGKILL to the provider's group and to the
supervisor's, by the two group ids recorded at start, and reap the supervisor without blocking
within `TEARDOWN_SECONDS`; past it they raise `subprocess.TimeoutExpired`. Every signal and every
reap runs under one lock, and no signal follows the supervisor's reap. The provider's group is
signalled only while its id is the provider's: while the supervisor runs (its anchor holds the id
until the supervisor has killed the group), or once the supervisor died without reporting that it
ended the group, while the provider's standard error is still open. A reap that finds the supervisor
died that way kills the group first, so the provider never outlives the reap. A process that left
the group with `setsid` is outside this guarantee (bead bhn-arv0).
"""

from __future__ import annotations

import json
import os
import select
import signal
import subprocess
import threading
import time
from collections.abc import Mapping, Sequence
from contextlib import suppress
from pathlib import Path
from types import TracebackType
from typing import IO

from benchhand_core.jobs.identity import require_posix
from benchhand_core.jobs.process import (
    DEFAULT_GRACE_SECONDS,
    STOP_MARGIN_SECONDS,
    read_start,
    supervisor_argv,
)
from benchhand_core.jobs.supervisor import ENVIRONMENT_VARIABLE

STDERR_RING_BYTES = 64 * 1024  # STUB(bhn-mol-psm3.7): providers.stderr_ring_bytes, research R9's default
STDERR_TAIL_BYTES = 4 * 1024  # STUB(bhn-mol-psm3.7): providers.stderr_tail_bytes, research R9's default
TEARDOWN_SECONDS = 5.0  # from the kill to the supervisor's reap; past it the teardown raises
READER_SECONDS = 4.0  # how long kill() waits for the stderr reader: half for end of file, then a drain
_POLL_SECONDS = 0.01  # between two non-blocking reaps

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
    """The last `ring_bytes` bytes a pipe delivered, read on a thread of its own until end of file
    or until `stop()`.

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
        self._stop_by: float | None = None
        self._wake_read, self._wake_write = os.pipe()  # closing the write end wakes the reader
        self._thread = threading.Thread(target=self._drain, name="provider-stderr", daemon=True)
        try:
            self._thread.start()
        except BaseException:
            os.close(self._wake_read)
            os.close(self._wake_write)
            raise

    def _drain(self) -> None:
        poller = select.poll()
        poller.register(self._pipe.fileno(), select.POLLIN)
        poller.register(self._wake_read, select.POLLIN)
        try:
            while self._read_some(poller):
                pass
        except OSError:
            pass  # the pipe broke; what was read stays
        finally:
            self._pipe.close()
            os.close(self._wake_read)

    def _read_some(self, poller: select.poll) -> bool:
        """Read one chunk when the pipe has one. Whether to go on: not at end of file, and either
        not stopped or stopped with data still waiting and time left to drain it."""
        stop_by = self._stop_by
        if stop_by is not None and time.monotonic() >= stop_by:
            return False
        ready = dict(poller.poll(None if stop_by is None else 0))
        if self._pipe.fileno() not in ready:
            return stop_by is None  # woken by stop(); the next round drains or ends
        chunk = os.read(self._pipe.fileno(), self._ring_bytes)
        if not chunk:
            return False
        with self._lock:
            self._buffer += chunk
            del self._buffer[: -self._ring_bytes]
        return True

    def contents(self) -> bytes:
        """Everything the ring holds: at most the last `ring_bytes` bytes."""
        with self._lock:
            return bytes(self._buffer)

    def tail(self) -> bytes:
        """The failure tail: the last `tail_bytes` bytes."""
        with self._lock:
            return bytes(self._buffer[-self._tail_bytes :])

    def wait_closed(self, timeout: float) -> bool:
        """Wait up to `timeout` seconds for the reader to end: at end of file, which comes once every
        process holding the pipe is gone, or after `stop()`. Whether it ended."""
        self._thread.join(timeout)
        return not self._thread.is_alive()

    def stop(self, timeout: float = READER_SECONDS) -> bool:
        """End the reader within `timeout` seconds. It waits half of that for end of file, which comes
        once every process holding the pipe is gone. Should a process outside the provider's group
        still hold the pipe, it then reads what the pipe holds for a quarter more, closes its read
        end and ends. Whether it ended. Idempotent."""
        if self.wait_closed(timeout / 2):
            return True
        with self._lock:
            if self._stop_by is None:
                self._stop_by = time.monotonic() + timeout / 4
                os.close(self._wake_write)
        return self.wait_closed(timeout / 2)


class ProviderProcess:
    """A provider started under the job supervisor, with pipes on its standard input, output and
    error. `pid` is the supervisor's.

    `stdin` and `stdout` are unbuffered and belong to the caller, who speaks the protocol over them.
    Standard error goes to `stderr`, a `StderrRing` of `providers.stderr_ring_bytes`; its `tail()`
    is the failure tail of `providers.stderr_tail_bytes`. That tail is raw: host code may read it,
    but no sink may show it unfiltered (FR-073's filter, a later bead)."""

    stdin: IO[bytes]
    stdout: IO[bytes]
    stderr: StderrRing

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
                env={**environment, ENVIRONMENT_VARIABLE: json.dumps(environment)},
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
        self._lock = threading.Lock()  # every signal and every reap
        self._status_fd: int | None = read_fd  # open until the supervisor's end of file
        self._status = b""  # what the supervisor reported after its start
        self._supervisor_group = self._popen.pid  # it leads its own session
        self._provider_group: int | None = None
        self._ring: StderrRing | None = None
        try:
            self._start(ring_bytes, tail_bytes)
        except BaseException:
            self._abandon()
            raise

    def _start(self, ring_bytes: int, tail_bytes: int) -> None:
        stdin, stdout, stderr = self._popen.stdin, self._popen.stdout, self._popen.stderr
        assert stdin is not None and stdout is not None and stderr is not None  # three pipes asked for
        self.stdin, self.stdout = stdin, stdout
        assert self._status_fd is not None
        self._provider_group = read_start(self._popen, self._status_fd, self.command[0])
        os.set_blocking(self._status_fd, False)
        self._ring = self.stderr = StderrRing(stderr, ring_bytes, tail_bytes)

    def _abandon(self) -> None:
        """Undo a start that failed after the spawn: kill, reap, and close every fd."""
        with suppress(subprocess.TimeoutExpired):
            self._kill_and_reap()
        for pipe in (self._popen.stdin, self._popen.stdout):
            if pipe is not None:
                pipe.close()
        if self._ring is not None:
            self._ring.stop()
        elif self._popen.stderr is not None:
            self._popen.stderr.close()
        self._close_status()

    @property
    def pid(self) -> int:
        return self._popen.pid

    def wait(self, timeout: float | None = None) -> int:
        """Wait for the provider to end and its group to be gone, reaping without blocking. Returns
        the provider's status (a negative status is the signal that ended it); raises
        subprocess.TimeoutExpired after `timeout` seconds."""
        deadline = None if timeout is None else time.monotonic() + timeout
        while (code := self._poll()) is None:
            if deadline is not None and time.monotonic() >= deadline:
                raise subprocess.TimeoutExpired(self.command, timeout or 0.0)
            time.sleep(_POLL_SECONDS)
        return code

    def terminate(self) -> int:
        """Stop the provider: TERM to its group, KILL after the grace period, by the supervisor's
        rules, then `kill()` should the supervisor not end in time. Returns the provider's status
        once its group is gone. Idempotent."""
        with self._lock:
            if self._popen.returncode is None:
                with suppress(ProcessLookupError):
                    os.kill(self._supervisor_group, signal.SIGTERM)  # unreaped, so still ours
        try:
            code = self.wait(self.grace_seconds + STOP_MARGIN_SECONDS)
        except subprocess.TimeoutExpired:
            return self.kill()
        self.stderr.stop()
        return code

    def kill(self) -> int:
        """End the provider now: SIGKILL to its group and the supervisor's, a non-blocking reap of
        the supervisor, and then the end of the stderr reader, which comes at the pipe's end of file
        once the provider's whole group has exited. The provider is dead when this returns.
        Holds the lock only for a signal or a reap, writes nothing and waits for no protocol reader,
        so a provider that never reads its input and has filled its output cannot hold it up
        (security review S6). Returns the supervisor's status. Raises subprocess.TimeoutExpired when
        the supervisor is not reaped within TEARDOWN_SECONDS. Idempotent."""
        code = self._kill_and_reap()
        self.stderr.stop()
        return code

    def close(self) -> None:
        """`kill()`, then close the caller's pipes before the stderr reader ends. The pipes and the
        reader are closed even when the reap passed its deadline."""
        try:
            self._kill_and_reap()
        finally:
            for pipe in (self.stdin, self.stdout):
                with suppress(OSError):
                    pipe.close()
            self.stderr.stop()
            with self._lock:
                self._close_status()

    def _kill_and_reap(self) -> int:
        with self._lock:
            if self._popen.returncode is None:
                self._kill_provider_group()
                with suppress(ProcessLookupError):
                    os.killpg(self._supervisor_group, signal.SIGKILL)  # its unreaped leader holds it
        return self.wait(TEARDOWN_SECONDS)

    def _poll(self) -> int | None:
        """Reap the supervisor without blocking. One that died without ending the provider's group
        has the group killed first."""
        with self._lock:
            if self._popen.returncode is None:
                running, ended = self._read_status()
                if not running and not ended:
                    self._kill_provider_group()
            return self._popen.poll()

    def _kill_provider_group(self) -> None:
        """SIGKILL to the provider's group while its id is the provider's. Under the lock."""
        if self._provider_group is not None and self._provider_group_held():
            with suppress(ProcessLookupError):
                os.killpg(self._provider_group, signal.SIGKILL)

    def _provider_group_held(self) -> bool:
        running, ended = self._read_status()
        if running:
            return True  # the anchor holds the id until the supervisor has killed the group
        return not ended and self._ring is not None and not self._ring.wait_closed(0)

    def _read_status(self) -> tuple[bool, bool]:
        """Whether the supervisor still runs (its status fd is open) and whether it reported that it
        ended the provider's group. Reads without blocking."""
        if self._status_fd is not None:
            with suppress(BlockingIOError):
                while chunk := os.read(self._status_fd, 64):
                    self._status += chunk
                self._close_status()
        return self._status_fd is not None, b"ended" in self._status.split()

    def _close_status(self) -> None:
        if self._status_fd is not None:
            os.close(self._status_fd)
            self._status_fd = None

    def __enter__(self) -> ProviderProcess:
        return self

    def __exit__(
        self, kind: type[BaseException] | None, error: BaseException | None, traceback: TracebackType | None
    ) -> None:
        self.close()
