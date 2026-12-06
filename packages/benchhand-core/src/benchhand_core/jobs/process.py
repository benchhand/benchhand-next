# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""A command in a process group of its own, under a supervisor that ends the group with it.

`SupervisedProcess` starts the supervisor (see supervisor.py), which starts the command and kills
the whole group when the command ends or this process does. The supervisor stays unreaped until
it exits, so its pid cannot be reused and signals to it never reach another process. This module
never signals a process group: the supervisor, which holds the group's id, does.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import IO

from benchhand_core.jobs.identity import Unsupported, process_identity, require_posix
from benchhand_core.jobs.supervisor import SUPERVISOR_SCRIPT

DEFAULT_GRACE_SECONDS = 2.0  # TERM to KILL
STOP_MARGIN_SECONDS = 5.0  # beyond the grace, for a stuck supervisor to end before it is killed


class SupervisedProcess:
    """`pid` is the supervisor's and `identity` its start identity."""

    def __init__(
        self,
        command: Sequence[str],
        *,
        cwd: Path,
        env: Mapping[str, str],
        output: IO[bytes],
        grace_seconds: float = DEFAULT_GRACE_SECONDS,
    ) -> None:
        """Raises what `subprocess.Popen` raises when the command cannot be executed from `cwd`,
        for example FileNotFoundError or PermissionError."""
        require_posix()
        if not command:
            raise ValueError("a supervised process needs a command")
        self.command = tuple(command)
        self.grace_seconds = grace_seconds
        read_fd, write_fd = os.pipe()
        try:
            self._popen = subprocess.Popen(
                supervisor_argv(grace_seconds, write_fd, self.command),
                cwd=cwd,
                env=dict(env),
                stdin=subprocess.DEVNULL,
                stdout=output,
                stderr=subprocess.STDOUT,
                pass_fds=(write_fd,),
                start_new_session=True,
            )
        except BaseException:
            os.close(read_fd)
            raise
        finally:
            os.close(write_fd)
        try:
            await_start(self._popen, read_fd, self.command[0])
            identity = process_identity(self.pid)  # the unreaped supervisor still has it
            if identity is None:
                raise Unsupported(f"the supervisor {self.pid} ended before it could be identified")
            self.identity = identity
        except BaseException:
            self.terminate()
            raise

    @property
    def pid(self) -> int:
        return self._popen.pid

    def exited(self) -> bool:
        """Whether the command is over and its group gone: the supervisor ended. Reaps it."""
        return self._popen.poll() is not None

    def terminate(self) -> int:
        """Ask the supervisor to stop the command: TERM to its group, KILL after the grace period.
        Returns the command's exit status (a negative status is the signal that ended it).
        Idempotent."""
        return stop_supervisor(self._popen, self.grace_seconds)


def supervisor_argv(grace_seconds: float, status_fd: int, command: Sequence[str]) -> list[str]:
    """The command line that starts `command` under the supervisor, owned by this process."""
    return [
        sys.executable,
        "-I",
        "-S",
        "-B",
        str(SUPERVISOR_SCRIPT),
        str(os.getpid()),
        str(grace_seconds),
        str(status_fd),
        *command,
    ]


def await_start(supervisor: subprocess.Popen[bytes], status_fd: int, program: str) -> int:
    """`read_start`, and close `status_fd`."""
    try:
        return read_start(supervisor, status_fd, program)
    finally:
        os.close(status_fd)


def read_start(supervisor: subprocess.Popen[bytes], status_fd: int, program: str) -> int:
    """Read the supervisor's start report from `status_fd` and leave the fd open. Returns the id of
    the process group the command runs in. Raises OSError, with the errno the supervisor reported
    when it has one, when the command did not start."""
    line = _read_line(status_fd)
    kind, _, rest = line.partition(" ")
    if kind == "started" and rest.isdecimal():
        return int(rest)
    code = supervisor.wait()
    number, _, message = rest.partition(" ")
    if kind == "error" and number.isdecimal() and int(number) > 0:
        raise OSError(int(number), message, program)
    raise OSError(f"the supervisor ended with status {code} before it started {program}")


def _read_line(fd: int) -> str:
    """One line from `fd`, read a byte at a time so that nothing after it is consumed."""
    data = bytearray()
    while not data.endswith(b"\n") and (byte := os.read(fd, 1)):
        data += byte
    return data.decode("utf-8", errors="replace").strip()


def stop_supervisor(supervisor: subprocess.Popen[bytes], grace_seconds: float) -> int:
    """TERM to the supervisor, which sends TERM to its group and KILL after `grace_seconds`; KILL
    to the supervisor should it not end in time, after which its anchor kills the group. Signals
    only while the supervisor is unreaped. Returns the command's status. Idempotent."""
    if supervisor.returncode is None:
        try:
            supervisor.send_signal(signal.SIGTERM)  # a no-op once the supervisor is reaped
            return supervisor.wait(timeout=grace_seconds + STOP_MARGIN_SECONDS)
        except subprocess.TimeoutExpired:
            supervisor.kill()  # the supervisor's anchor then kills the group
    return supervisor.wait()
