# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The job supervisor: runs one command in a process group of its own and ends that group with it.

Stdlib only, and run by path (`python -I -S -B supervisor.py <owner> <grace> <status fd> <command...>`),
so a job starts without importing benchhand.

The supervisor leads its own session. It forks an anchor that leads a second process group and does
nothing but stay in it, then starts the command in that group, so everything the command starts
stays there. The supervisor reaps the anchor only after it has killed the group. Until then the
anchor, alive or a zombie, holds the group id, so no signal to the group can reach another process.

The supervisor reports on the status fd whether the command started, or `error <errno> <message>`
when it could not be executed. A job's supervisor reports `started` and closes the fd, as it did
before provider mode existed. A provider's supervisor reports `started <group>`, with the id of the
process group the command runs in, keeps the fd open until it exits, so its end of file tells the
owner that the supervisor is gone, and reports `ended` once the group is gone and its anchor
reaped. It then waits for the command and kills the whole group when the command ends, when its
owner ends, however abruptly, and `grace` seconds after it was asked to stop; at the first request it
sends TERM to the group.
It exits with the command's status, or dies of the same signal. Should the supervisor itself be
killed outright, the anchor sees it go and kills the group; the anchor ignores TERM, INT and HUP so
that a stop request to the group cannot take the anchor away before then.

When it is started with `--provider` before its owner, the supervisor is in provider mode: the
variable `BENCHHAND_SUPERVISED_ENVIRONMENT` must hold the command's whole environment as a JSON
object of strings to strings, every name in `PROVIDER_VARIABLES` (research R17). The supervisor
execs the command with exactly that mapping, never merged with its own environment, so nothing its
own interpreter added (a coerced `LC_CTYPE`, the macOS `__CF_USER_TEXT_ENCODING`) reaches the
command. A missing, empty or malformed payload, one that names the variable itself, a name outside
the allowlist, or a value or command argument an exec cannot take (a NUL, or a character the
filesystem encoding cannot encode) is refused before anything is forked: the supervisor reports
`refused` and exits with START_FAILED. Without `--provider` (a job) the supervisor never reads the variable, and
the command inherits the supervisor's environment as it is.
"""

from __future__ import annotations

import json
import os
import resource
import signal
import subprocess
import sys
import time
from contextlib import suppress
from pathlib import Path

SUPERVISOR_SCRIPT = Path(__file__).resolve()
POLL_SECONDS = 0.1  # how often the supervisor checks its owner and the stop request
ANCHOR_POLL_SECONDS = 0.25  # how often the anchor checks its supervisor
START_FAILED = 127
STOP_SIGNALS = (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)
ENVIRONMENT_VARIABLE = "BENCHHAND_SUPERVISED_ENVIRONMENT"
PROVIDER_MODE = "--provider"
REFUSED = "refused"
# Research R17: passed on to a provider when set in the host's own environment.
INHERITED_VARIABLES = ("PATH", "HOME", "LANG", "LC_ALL", "LC_CTYPE", "TZ", "TMPDIR")
# Research R17: the variables the host sets for a provider. No proxy variable and no secret (A-4).
HOST_VARIABLES = frozenset({"BENCHHAND_ENV_KEY", "BENCHHAND_PROVIDER_FILES", "FREECADCMD", "QT_QPA_PLATFORM"})
PROVIDER_VARIABLES = frozenset(INHERITED_VARIABLES) | HOST_VARIABLES


def executable(text: str) -> bool:
    """Whether `text` can reach an exec: no NUL, and encodable in the filesystem encoding."""
    if "\0" in text:
        return False
    try:
        os.fsencode(text)
    except UnicodeError:
        return False
    return True


def provider_payload(encoded: str | None) -> dict[str, str] | None:
    """The provider's environment decoded from `encoded`, or None when it must be refused: missing,
    not JSON, not a non-empty object of strings to strings, naming a variable outside
    PROVIDER_VARIABLES (the payload's own variable is never in it), or holding a value an exec
    cannot take (a NUL, or a character the filesystem encoding cannot encode)."""
    if not encoded:
        return None
    try:
        decoded = json.loads(encoded)
    except ValueError:
        return None
    if not isinstance(decoded, dict) or not decoded:
        return None
    for name, value in decoded.items():
        if name not in PROVIDER_VARIABLES or not isinstance(value, str) or not executable(value):
            return None
    return decoded


def provider_start(encoded: str | None, command: list[str]) -> dict[str, str] | None:
    """The environment a provider is started with, or None when its start must be refused: a
    payload `provider_payload` refuses, or a command argument an exec cannot take."""
    if not command or not all(executable(argument) for argument in command):
        return None
    return provider_payload(encoded)


def _install_stop_handler() -> list[float]:
    """Record when the first stop request came in; the wait loop acts on it."""
    stopping: list[float] = []

    def stop(_signum: int, _frame: object) -> None:
        if not stopping:
            stopping.append(time.monotonic())

    for sig in STOP_SIGNALS:
        signal.signal(sig, stop)
    return stopping


def _end_like(code: int) -> None:
    """End the same way the command did, so the owner reads the command's own status."""
    if code < 0:
        with suppress(OSError, ValueError):  # the command's crash left its own core; add none
            resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        with suppress(OSError, ValueError):
            signal.signal(-code, signal.SIG_DFL)
        os.kill(os.getpid(), -code)
        os._exit(128 - code)
    os._exit(code)


def _hold_group(supervisor: int, status_fd: int) -> None:
    """The anchor: lead a process group, and kill it when the supervisor is gone."""
    os.close(status_fd)
    for sig in STOP_SIGNALS:
        signal.signal(sig, signal.SIG_IGN)  # a stop request to the group must not end the anchor
    os.setpgid(0, 0)
    while os.getppid() == supervisor:
        time.sleep(ANCHOR_POLL_SECONDS)
    os.killpg(0, signal.SIGKILL)


def _fork_anchor(status_fd: int) -> int:
    supervisor = os.getpid()
    anchor = os.fork()
    if anchor == 0:
        try:
            _hold_group(supervisor, status_fd)
        finally:
            os._exit(0)
    with suppress(OSError):  # the anchor does this too; whoever is first wins the race
        os.setpgid(anchor, anchor)
    return anchor


def _report(status_fd: int, line: str) -> None:
    with suppress(OSError):  # the owner stopped listening
        os.write(status_fd, f"{line}\n".encode())


def _end_group(anchor: int) -> None:
    """Kill everything in the anchor's group, the anchor included, and reap the anchor. The
    anchor is unreaped until now, so its id is still the group's."""
    with suppress(OSError):
        os.killpg(anchor, signal.SIGKILL)
    with suppress(OSError):
        os.kill(anchor, signal.SIGKILL)
    with suppress(ChildProcessError):
        os.waitpid(anchor, 0)


def _wait_for(
    child: subprocess.Popen[bytes], owner: int, grace_seconds: float, group: int, stopping: list[float]
) -> int:
    asked_to_stop = False
    while True:
        try:
            return child.wait(POLL_SECONDS)
        except subprocess.TimeoutExpired:
            pass
        if stopping and not asked_to_stop:
            asked_to_stop = True
            with suppress(OSError):
                os.killpg(group, signal.SIGTERM)
        grace_over = bool(stopping) and time.monotonic() - stopping[0] > grace_seconds
        if os.getppid() != owner or grace_over:
            with suppress(OSError):
                os.killpg(group, signal.SIGKILL)


def supervise(
    owner: int, grace_seconds: float, status_fd: int, command: list[str], *, provider: bool = False
) -> None:
    stopping = _install_stop_handler()
    if os.getppid() != owner:
        os._exit(START_FAILED)
    environment = None
    if provider:
        environment = provider_start(os.environ.get(ENVIRONMENT_VARIABLE), command)
        if environment is None:
            _report(status_fd, REFUSED)
            os._exit(START_FAILED)
    anchor = _fork_anchor(status_fd)
    try:
        if environment is None:
            child = subprocess.Popen(command, process_group=anchor)
        else:
            child = subprocess.Popen(command, process_group=anchor, env=environment)
    except OSError as error:
        _report(status_fd, f"error {error.errno or 0} {str(error.strerror or error).splitlines()[0]}")
        _end_group(anchor)
        os._exit(START_FAILED)
    _report_started(status_fd, anchor, provider=provider)
    code = _wait_for(child, owner, grace_seconds, anchor, stopping)
    _end_group(anchor)
    if provider:
        _report(status_fd, "ended")
    _end_like(code)


def _report_started(status_fd: int, anchor: int, *, provider: bool) -> None:
    """A provider's owner learns the group and keeps the fd to its end; a job's owner gets
    `started` and the fd's end at once, as before provider mode existed."""
    if provider:
        _report(status_fd, f"started {anchor}")
        return
    _report(status_fd, "started")
    os.close(status_fd)


if __name__ == "__main__":
    arguments = sys.argv[1:]
    provider_mode = arguments[:1] == [PROVIDER_MODE]
    if provider_mode:
        arguments = arguments[1:]
    supervise(
        int(arguments[0]), float(arguments[1]), int(arguments[2]), arguments[3:], provider=provider_mode
    )
