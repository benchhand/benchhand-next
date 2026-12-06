# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Helpers for the job service tests: real processes that ignore SIGTERM, and contract examples."""

from __future__ import annotations

import copy
import json
import subprocess
import sys
import textwrap
import time
from collections.abc import Callable
from importlib.resources import files
from pathlib import Path
from typing import Any

CONTRACT = files("benchhand_contracts") / "schemas" / "jobs" / "job.schema.json"

# A job gets this long to start on a loaded host. A test that waits longer gives up.
STARTUP_SECONDS = 120.0

# A child and its grandchild that ignore SIGTERM and run for ten minutes; the child writes both pids.
FAMILY = textwrap.dedent("""
    import os, signal, subprocess, sys, time
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    grandchild = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])
    with open(sys.argv[1] + ".tmp", "w") as out:
        out.write(f"{os.getpid()} {grandchild.pid}")
    os.replace(sys.argv[1] + ".tmp", sys.argv[1])
    time.sleep(600)
""")

# A child that dies on SIGTERM and a grandchild that ignores it. The child writes both pids once the
# grandchild reports that it ignores SIGTERM.
LINGERER = textwrap.dedent("""
    import os, signal, subprocess, sys, time
    ready = sys.argv[1] + ".ready"
    grandchild = subprocess.Popen([sys.executable, "-c", "import signal, sys, time; "
                                   "signal.signal(signal.SIGTERM, signal.SIG_IGN); "
                                   "open(sys.argv[1], 'w').close(); time.sleep(600)", ready])
    deadline = time.monotonic() + 60
    while not os.path.exists(ready):
        if time.monotonic() > deadline:
            sys.exit("the grandchild never reported that it ignores SIGTERM")
        time.sleep(0.01)
    with open(sys.argv[1] + ".tmp", "w") as out:
        out.write(f"{os.getpid()} {grandchild.pid}")
    os.replace(sys.argv[1] + ".tmp", sys.argv[1])
    time.sleep(600)
""")

# A command that leaves a grandchild behind and ends at once. It writes the pid the way the other
# scripts do (a temp file, then os.replace), so a reader sees the file whole or not at all. The optional
# second argument is a handshake prefix: once the output file is open the command creates "<prefix>.opened"
# (atomically), then waits for "<prefix>.go" before filling it. The test decides how long the file stays
# open and empty, with no sleeps.
LEAVER = textwrap.dedent("""
    import os, subprocess, sys, time
    grandchild = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])
    with open(sys.argv[1] + ".tmp", "w") as out:
        if len(sys.argv) > 2:
            open(sys.argv[2] + ".opened.tmp", "w").close()
            os.replace(sys.argv[2] + ".opened.tmp", sys.argv[2] + ".opened")
            deadline = time.monotonic() + 120
            while not os.path.exists(sys.argv[2] + ".go"):
                if time.monotonic() > deadline:
                    sys.exit("the test never said go")
                time.sleep(0.01)
        out.write(str(grandchild.pid))
    os.replace(sys.argv[1] + ".tmp", sys.argv[1])
""")


def running(pid: int) -> bool:
    """Whether `pid` runs: a zombie waiting to be reaped has ended."""
    ps = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True, check=False)
    state = ps.stdout.strip()
    return bool(state) and not state.startswith("Z")


def wait_until(predicate: Callable[[], Any], timeout: float = 10.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.05)
    return bool(predicate())


def example_record(**overrides: Any) -> dict[str, Any]:
    """The contract's first example (a running JobRecord) with `overrides`."""
    record = copy.deepcopy(json.loads(CONTRACT.read_text())["examples"][0])
    record.update(overrides)
    return record


def python(code: str, *args: str) -> list[str]:
    return [sys.executable, "-c", code, *args]


class Pids:
    """Process ids a test learned of, killed at the end whatever the test did."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.known: list[int] = []

    def family(self, path: Path, timeout: float = STARTUP_SECONDS) -> tuple[int, int]:
        assert wait_until(path.exists, timeout), f"the job did not write its pids to {path} within {timeout}s"
        child, grandchild = (int(pid) for pid in path.read_text().split())
        self.known += [child, grandchild]
        return child, grandchild

    def sleeper(self) -> subprocess.Popen[bytes]:
        """A live session leader that is no job."""
        sleep = [sys.executable, "-c", "import time; time.sleep(600)"]
        process = subprocess.Popen(sleep, start_new_session=True)
        self.known.append(process.pid)
        return process

    def ended_pid(self) -> int:
        process = subprocess.Popen([sys.executable, "-c", "pass"])
        process.wait()
        return process.pid

    def assert_gone(self, *pids: int) -> None:
        for pid in pids:
            assert wait_until(lambda pid=pid: not running(pid)), f"process {pid} survived"
