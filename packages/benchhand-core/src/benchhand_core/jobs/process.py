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
import re
import signal
import subprocess
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import IO

from benchhand_core.jobs.identity import Unsupported, process_identity, require_posix
from benchhand_core.jobs.supervisor import PROVIDER_MODE, REFUSED, SUPERVISOR_SCRIPT

RECORD_BYTES = 256  # the longest status record the supervisor sends, its newline included
_STARTED = re.compile(rb"started ([1-9][0-9]{0,9})\n")
_ERROR = re.compile(rb"error ([0-9]{1,5}) ([^\n]*)\n")
MALFORMED_RECORD = "the supervisor sent a malformed status record"
REFUSED_ENVIRONMENT = "the supervisor refused the provider's environment"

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
            self._await_start(read_fd)
            identity = process_identity(self.pid)  # the unreaped supervisor still has it
            if identity is None:
                raise Unsupported(f"the supervisor {self.pid} ended before it could be identified")
            self.identity = identity
        except BaseException:
            self.terminate()
            raise

    def _await_start(self, read_fd: int) -> None:
        # A job's start report, parsed exactly as before provider mode existed: provider mode has a
        # parser of its own, `read_start`, and changes nothing here.
        with os.fdopen(read_fd, encoding="utf-8", errors="replace") as status:
            line = status.readline().strip()
        if line == "started":
            return
        code = self._popen.wait()
        kind, _, rest = line.partition(" ")
        number, _, message = rest.partition(" ")
        if kind == "error" and number.isdecimal() and int(number) > 0:
            raise OSError(int(number), message, self.command[0])
        raise OSError(f"the supervisor ended with status {code} before it started {self.command[0]}")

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
        if self._popen.returncode is None:
            try:
                self._popen.send_signal(signal.SIGTERM)  # a no-op once the supervisor is reaped
                return self._popen.wait(timeout=self.grace_seconds + STOP_MARGIN_SECONDS)
            except subprocess.TimeoutExpired:
                self._popen.kill()  # the supervisor's anchor then kills the group
        return self._popen.wait()


def supervisor_argv(
    grace_seconds: float, status_fd: int, command: Sequence[str], *, provider: bool = False
) -> list[str]:
    """The command line that starts `command` under the supervisor, owned by this process. With
    `provider`, the supervisor runs in provider mode and execs exactly the environment payload."""
    return [
        sys.executable,
        "-I",
        "-S",
        "-B",
        str(SUPERVISOR_SCRIPT),
        *([PROVIDER_MODE] if provider else []),
        str(os.getpid()),
        str(grace_seconds),
        str(status_fd),
        *command,
    ]


def read_start(supervisor: subprocess.Popen[bytes], status_fd: int, program: str) -> int:
    """Read the supervisor's start report from `status_fd` and leave the fd open. Returns the id of
    the process group the command runs in. Raises OSError, with the errno the supervisor reported
    when it has one, when the command did not start, and with a fixed message when the supervisor
    refused the environment or sent anything but an exact record of at most RECORD_BYTES."""
    line = _read_line(status_fd)
    if started := _STARTED.fullmatch(line):
        return int(started.group(1))
    if line and line != f"{REFUSED}\n".encode() and not _ERROR.fullmatch(line):
        raise OSError(MALFORMED_RECORD)  # the caller kills the supervisor; waiting could block
    code = supervisor.wait()
    if line == f"{REFUSED}\n".encode():
        raise OSError(REFUSED_ENVIRONMENT)
    if (error := _ERROR.fullmatch(line)) and int(error.group(1)) > 0:
        message = error.group(2).decode("utf-8", errors="replace")
        raise OSError(int(error.group(1)), message, program)
    raise OSError(f"the supervisor ended with status {code} before it started {program}")


def _read_line(fd: int) -> bytes:
    """One line from `fd` with its newline, read a byte at a time so that nothing after it is
    consumed, and at most RECORD_BYTES: a longer line is returned cut short, without a newline."""
    data = bytearray()
    while not data.endswith(b"\n") and len(data) < RECORD_BYTES and (byte := os.read(fd, 1)):
        data += byte
    return bytes(data)
