# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""One named local probe of a doctor check, run under a time limit and an output cap (spec 009, FR-066;
security S6; CWE-400, CWE-426).

A probe is a program looked up on the absolute entries of ``PATH`` and run with fixed arguments, no input, a
minimal environment and a session of its own. It ends within its time limit, and its stdout and stderr are read
as they fill, up to one output cap they share; past either limit, its whole process group is killed. Only
stdout reaches the result, and the runner never interprets it: the check does. Stderr is counted and dropped."""

from __future__ import annotations

import os
import selectors
import shutil
import signal
import subprocess
import threading
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import Enum

from benchhand_core.env.limits import ENTRIES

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

PROBE_TIMEOUT_S = float(ENTRIES["doctor.probe_timeout_s"].default)
"""A probe's time limit, in seconds: the default of the registry's entry ``doctor.probe_timeout_s``."""
PROBE_MAX_OUTPUT_BYTES = ENTRIES["doctor.probe_max_output_bytes"].default
"""A probe's output cap, in bytes: the default of the registry's entry ``doctor.probe_max_output_bytes``."""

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
    """The probe wrote more than its output cap, on stdout and stderr together."""


@dataclass(frozen=True)
class ProbeResult:
    outcome: ProbeOutcome
    returncode: int | None = None
    output: bytes = b""
    """The probe's stdout; its stderr never leaves the runner."""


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
        stderr=subprocess.PIPE,
        env=dict(environment),
        start_new_session=True,
        close_fds=True,
    )
    assert process.stdout is not None and process.stderr is not None
    deadline = time.monotonic() + limits.timeout_s
    output = _Output()
    reader = threading.Thread(
        target=_read_capped,
        args=(process.stdout.fileno(), process.stderr.fileno(), limits.max_output_bytes + 1, output),
        daemon=True,
    )
    try:
        reader.start()  # inside the try: a thread that can't start still ends the child
        reader.join(limits.timeout_s)
        if reader.is_alive():
            return ProbeResult(ProbeOutcome.timeout)
        if output.total > limits.max_output_bytes:
            return ProbeResult(ProbeOutcome.output)
        try:
            returncode = process.wait(max(0.0, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            return ProbeResult(ProbeOutcome.timeout)
        return ProbeResult(ProbeOutcome.done, returncode, bytes(output.stdout))
    finally:
        _end(process, reader)


@dataclass
class _Output:
    """What the reader has read: the probe's stdout, and the bytes of both pipes together."""

    stdout: bytearray = field(default_factory=bytearray)
    total: int = 0


def _read_capped(stdout: int, stderr: int, cap: int, into: _Output) -> None:
    """Read both pipes as either fills, so a probe never blocks on one while the other is read, until both end or
    ``cap`` bytes between them, whichever comes first. Only stdout is kept."""
    with selectors.DefaultSelector() as selector:
        selector.register(stdout, selectors.EVENT_READ, into.stdout)
        selector.register(stderr, selectors.EVENT_READ, None)
        while selector.get_map() and into.total < cap:
            for key, _ in selector.select():
                if into.total >= cap:
                    break
                chunk = os.read(key.fd, min(_READ_CHUNK, cap - into.total))
                if not chunk:
                    selector.unregister(key.fd)
                    continue
                into.total += len(chunk)
                if key.data is not None:
                    key.data.extend(chunk)


def _end(process: subprocess.Popen[bytes], reader: threading.Thread) -> None:
    """Kill the probe's process group, so nothing it started outlives it, reap it, and close its pipes once the
    reader is done. POSIX keeps a group's id from reuse while any member lives, so the kill after the leader ended
    reaches only the probe's own descendants. A reader still blocked (a process outside the group holds a pipe)
    keeps its pipes; it is a daemon thread."""
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        if process.poll() is None:
            process.kill()
    try:
        process.wait(_REAP_S)
    except subprocess.TimeoutExpired:
        process.kill()
    if reader.ident is not None:  # a reader that never started has nothing to join
        reader.join(_REAP_S)
    if not reader.is_alive():
        for pipe in (process.stdout, process.stderr):
            if pipe is not None:
                pipe.close()
