# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""One named local probe of a doctor check, run under a time limit and an output cap (spec 009, FR-066;
security S6; CWE-400, CWE-426).

A probe is a program looked up on the absolute entries of ``PATH`` and run with fixed arguments, no input, a
minimal environment and a session of its own. It ends within its time limit and its output is read up to its
cap; past either, its whole process group is killed. The runner never interprets the output: the check does."""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import threading
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import Enum

__all__ = [
    "DEFAULT_PROBE_LIMITS",
    "PROBE_MAX_OUTPUT_BYTES",
    "PROBE_TIMEOUT_S",
    "Probe",
    "ProbeLimits",
    "ProbeOutcome",
    "ProbeResult",
    "probe_environment",
    "resolve_program",
    "run_probe",
]

PROBE_TIMEOUT_S = (
    5.0  # STUB(bhn-5gsb): the registry entry doctor.probe_timeout_s (ceiling 80), from bhn-9ljy.
)
PROBE_MAX_OUTPUT_BYTES = (
    64 * 1024
)  # STUB(bhn-5gsb): doctor.probe_max_output_bytes (ceiling 1 MiB), from bhn-9ljy.

_READ_CHUNK = 8192
_REAP_S = 1.0
"""How long the runner waits for a killed probe and its reader to end."""
_ENVIRONMENT_NAMES = ("HOME",)
"""The only names a probe's environment copies, beside ``PATH``: no secret and no tool configuration."""


@dataclass(frozen=True)
class ProbeLimits:
    """A probe's time limit and output cap (FR-066)."""

    timeout_s: float
    max_output_bytes: int

    def __post_init__(self) -> None:
        if not self.timeout_s > 0 or self.max_output_bytes < 1:
            raise ValueError("a probe limit must be positive")

    def within(self, budget: ProbeLimits) -> ProbeLimits:
        """These limits, lowered to ``budget`` where it is smaller: a check keeps a smaller limit it declares."""
        return ProbeLimits(
            timeout_s=min(self.timeout_s, budget.timeout_s),
            max_output_bytes=min(self.max_output_bytes, budget.max_output_bytes),
        )


DEFAULT_PROBE_LIMITS = ProbeLimits(timeout_s=PROBE_TIMEOUT_S, max_output_bytes=PROBE_MAX_OUTPUT_BYTES)


@dataclass(frozen=True)
class Probe:
    """The one named local probe a check declares: its program, its fixed arguments and, optionally, limits of
    its own below the doctor's budget."""

    program: str
    args: tuple[str, ...] = ()
    limits: ProbeLimits | None = None

    def limits_within(self, budget: ProbeLimits) -> ProbeLimits:
        return budget if self.limits is None else self.limits.within(budget)


class ProbeOutcome(Enum):
    done = "done"
    """The probe ended within both limits."""
    timeout = "timeout"
    """The probe didn't end within its time limit."""
    output = "output"
    """The probe wrote more than its output cap."""


@dataclass(frozen=True)
class ProbeResult:
    outcome: ProbeOutcome
    returncode: int | None = None
    output: bytes = b""


def search_path(environ: Mapping[str, str]) -> str:
    """The absolute entries of ``environ``'s ``PATH``: an empty or relative entry would search the working
    directory (CWE-426)."""
    entries = environ.get("PATH", "").split(os.pathsep)
    return os.pathsep.join(entry for entry in entries if os.path.isabs(entry))


def resolve_program(program: str, environ: Mapping[str, str]) -> str | None:
    """The absolute path of ``program`` on ``environ``'s absolute ``PATH`` entries, or ``None``."""
    return shutil.which(program, path=search_path(environ))


def probe_environment(environ: Mapping[str, str]) -> dict[str, str]:
    """A probe's minimal environment: the absolute ``PATH`` entries and the home folder, nothing else."""
    minimal = {name: environ[name] for name in _ENVIRONMENT_NAMES if name in environ}
    minimal["PATH"] = search_path(environ)
    return minimal


def run_probe(command: Sequence[str], limits: ProbeLimits, environment: Mapping[str, str]) -> ProbeResult:
    """Run ``command`` and give its outcome. ``OSError`` from starting it propagates; the doctor service turns it
    into the check's ``unknown`` with the errno name."""
    process = subprocess.Popen(  # noqa: S603 - a fixed, resolved argv, never a shell.
        list(command),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        env=dict(environment),
        start_new_session=True,
        close_fds=True,
    )
    assert process.stdout is not None
    deadline = time.monotonic() + limits.timeout_s
    output = bytearray()
    reader = threading.Thread(
        target=_read_capped, args=(process.stdout.fileno(), limits.max_output_bytes + 1, output), daemon=True
    )
    reader.start()
    try:
        reader.join(limits.timeout_s)
        if reader.is_alive():
            return ProbeResult(ProbeOutcome.timeout)
        if len(output) > limits.max_output_bytes:
            return ProbeResult(ProbeOutcome.output)
        try:
            returncode = process.wait(max(0.0, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            return ProbeResult(ProbeOutcome.timeout)
        return ProbeResult(ProbeOutcome.done, returncode, bytes(output))
    finally:
        _end(process, reader)


def _read_capped(fd: int, cap: int, into: bytearray) -> None:
    """Read ``fd`` until its end or ``cap`` bytes, whichever comes first."""
    while len(into) < cap:
        chunk = os.read(fd, min(_READ_CHUNK, cap - len(into)))
        if not chunk:
            return
        into.extend(chunk)


def _end(process: subprocess.Popen[bytes], reader: threading.Thread) -> None:
    """Kill the probe's process group, so nothing it started outlives it, reap it, and close its pipe once the
    reader is done. POSIX keeps a group's id from reuse while any member lives, so the kill after the leader ended
    reaches only the probe's own descendants. A reader still blocked (a process outside the group holds the pipe)
    keeps its pipe; it is a daemon thread."""
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        if process.poll() is None:
            process.kill()
    try:
        process.wait(_REAP_S)
    except subprocess.TimeoutExpired:
        process.kill()
    reader.join(_REAP_S)
    if not reader.is_alive() and process.stdout is not None:
        process.stdout.close()
