# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""A provider's process lifetime with real processes (spec 010 FR-002, FR-004, FR-024, FR-025, SC-003).

The oracle cases are ported from the prototype's process_lifecycle tests: a family that ignores SIGTERM,
a server killed outright, and a worker whose server dies mid-call. A test waits on an event (a line
on a pipe, a pipe's end of file, a process ending) and fails at its bound.
"""

from __future__ import annotations

import os
import random
import signal
import subprocess
import sys
import textwrap
import threading
import time
from pathlib import Path

import pytest
from benchhand_core.providers import ProviderProcess, provider_environment
from benchhand_core.providers import process as provider_process
from conftest import Pids
from job_support import python, wait_until

HANG_WITH_CHILD = Path(__file__).resolve().parent.parent / "fixtures" / "hang_with_child.py"
GROUP_GONE_SECONDS = 10.0  # SC-003
KILL_SECONDS = 2.0
FLOOD = 1 << 20  # what the stderr flood writes, 1 MiB

# The server: it starts the hung provider and prints the supervisor's pid and the provider's line,
# then sleeps, or with `call` first writes a request the provider never answers and waits for it.
SERVER = textwrap.dedent("""
    import sys, time
    from pathlib import Path
    from benchhand_core.providers import ProviderProcess
    provider = ProviderProcess([sys.executable, sys.argv[1], sys.argv[2]], project_root=Path(sys.argv[3]))
    line = provider.stdout.readline().decode().strip()
    print(provider.pid, line, flush=True)
    if sys.argv[4] == "call":
        provider.stdin.write(b'{"jsonrpc": "2.0", "id": 1, "method": "check"}\\n')
        provider.stdout.readline()
    time.sleep(600)
""")
# Writes FLOOD seeded random bytes to standard error in one write, then ends.
FLOODER = (
    "import random, sys; sys.stderr.buffer.write(random.Random(7).randbytes(1 << 20)); sys.stderr.flush()"
)


class Family:
    """The pids a hung provider reported: the supervisor, the provider, its group and its child."""

    def __init__(self, supervisor: int, line: str) -> None:
        self.supervisor = supervisor
        self.provider, self.group, self.child = (int(field) for field in line.split())


def group_members(group: int) -> list[int]:
    """The live processes in process group `group`; a zombie has ended."""
    ps = subprocess.run(["ps", "-A", "-o", "pid=,pgid=,stat="], capture_output=True, text=True, check=True)
    rows = (line.split() for line in ps.stdout.splitlines())
    return [
        int(row[0]) for row in rows if len(row) == 3 and int(row[1]) == group and not row[2].startswith("Z")
    ]


def start_server(tmp_path: Path, pids: Pids, mode: str, after: str) -> tuple[subprocess.Popen[str], Family]:
    server = subprocess.Popen(
        [sys.executable, "-c", SERVER, str(HANG_WITH_CHILD), mode, str(tmp_path), after],
        stdout=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    assert server.stdout is not None
    supervisor, _, line = server.stdout.readline().partition(" ")
    family = Family(int(supervisor), line)
    pids.known += [family.supervisor, family.provider, family.child]
    return server, family


def kill_outright(server: subprocess.Popen[str]) -> None:
    """SIGKILL the server and its own group: nothing of it can clean up."""
    try:
        os.killpg(server.pid, signal.SIGKILL)
    finally:
        server.wait()
        assert server.stdout is not None
        server.stdout.close()


def assert_group_gone(group: int) -> float:
    """Wait for process group `group` to have no live process; fail at the SC-003 bound."""
    started = time.monotonic()
    assert wait_until(lambda: not group_members(group), GROUP_GONE_SECONDS), "the provider's group survived"
    return time.monotonic() - started


def test_terminating_kills_a_provider_family_that_ignores_sigterm(tmp_path: Path, pids: Pids) -> None:
    with ProviderProcess(
        [sys.executable, str(HANG_WITH_CHILD), "sleep"], project_root=tmp_path, grace_seconds=0.5
    ) as provider:
        family = Family(provider.pid, provider.stdout.readline().decode())
        pids.known += [family.provider, family.child]
        started = time.monotonic()
        code = provider.terminate()
        assert time.monotonic() - started < 5
        assert code == -signal.SIGKILL
        pids.assert_gone(family.provider, family.child)
        assert provider.terminate() == code  # idempotent


def test_the_group_dies_when_its_server_is_killed_outright(tmp_path: Path, pids: Pids) -> None:
    server, family = start_server(tmp_path, pids, "sleep", "sleep")
    kill_outright(server)
    pids.assert_gone(family.supervisor, family.provider, family.child)


def test_a_provider_dies_with_its_server_killed_mid_call(tmp_path: Path, pids: Pids) -> None:
    server, family = start_server(tmp_path, pids, "sleep", "call")
    try:
        server.kill()  # the server alone, waiting on the provider's answer
    finally:
        server.wait()
        assert server.stdout is not None
        server.stdout.close()
    pids.assert_gone(family.supervisor, family.provider, family.child)


@pytest.mark.parametrize("run", range(20))
def test_no_group_process_is_left_after_the_server_is_killed_outright(
    tmp_path: Path, pids: Pids, run: int
) -> None:
    server, family = start_server(tmp_path, pids, "sleep", "sleep")
    assert sorted(group_members(family.group)) == sorted([family.group, family.provider, family.child])
    kill_outright(server)
    assert assert_group_gone(family.group) < GROUP_GONE_SECONDS


def test_a_provider_holding_the_gil_dies_with_its_killed_server(tmp_path: Path, pids: Pids) -> None:
    server, family = start_server(tmp_path, pids, "gil", "sleep")
    kill_outright(server)
    assert_group_gone(family.group)


def test_a_provider_runs_in_the_project_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root, elsewhere = tmp_path / "project", tmp_path / "elsewhere"
    root.mkdir()
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    with ProviderProcess(python("import os; print(os.getcwd())"), project_root=root) as provider:
        assert Path(provider.stdout.read().decode().strip()) == root.resolve()
        assert provider.wait(30) == 0


def test_a_provider_sees_only_the_allowlisted_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("BENCHHAND_TEST_SECRET", "s")
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.invalid")
    monkeypatch.setenv("TZ", "UTC")
    host = {"BENCHHAND_ENV_KEY": "k"}
    printer = python("import os; print('\\n'.join(os.environ))")
    with ProviderProcess(printer, project_root=tmp_path, host_variables=host) as provider:
        names = set(provider.stdout.read().decode().split())
        assert provider.wait(30) == 0
    assert "BENCHHAND_TEST_SECRET" not in names and "HTTPS_PROXY" not in names
    assert {"BENCHHAND_ENV_KEY", "PATH", "HOME", "TZ"} <= names
    assert names <= set(provider_process.INHERITED_VARIABLES) | provider_process.HOST_VARIABLES


def test_a_variable_the_host_does_not_set_is_refused_before_anything_starts(tmp_path: Path) -> None:
    marker = tmp_path / "started"
    with pytest.raises(ValueError, match="HTTPS_PROXY"):
        ProviderProcess(
            python(f"open({str(marker)!r}, 'w')"), project_root=tmp_path, host_variables={"HTTPS_PROXY": "p"}
        )
    assert not marker.exists()
    with pytest.raises(ValueError, match="BENCHHAND_TEST_SECRET"):
        provider_environment({"BENCHHAND_TEST_SECRET": "s"})


def flood(tmp_path: Path) -> ProviderProcess:
    """Run FLOODER to its end; it never blocks on its standard error."""
    provider = ProviderProcess(python(FLOODER), project_root=tmp_path)
    assert provider.wait(30) == 0
    assert provider.stderr.wait_closed(30)
    return provider


def test_a_provider_flooding_stderr_never_blocks_and_the_ring_keeps_the_last_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(provider_process, "STDERR_RING_BYTES", 1000)
    monkeypatch.setattr(provider_process, "STDERR_TAIL_BYTES", 100)
    written = random.Random(7).randbytes(FLOOD)
    with flood(tmp_path) as provider:
        assert provider.stderr.contents() == written[-1000:]
        assert provider.stderr.tail() == written[-100:]


def test_the_ring_and_the_tail_have_research_r9s_defaults(tmp_path: Path) -> None:
    assert provider_process.STDERR_RING_BYTES == 64 * 1024
    assert provider_process.STDERR_TAIL_BYTES == 4 * 1024
    written = random.Random(7).randbytes(FLOOD)
    with flood(tmp_path) as provider:
        assert provider.stderr.contents() == written[-64 * 1024 :]
        assert provider.stderr.tail() == written[-4 * 1024 :]


def test_kill_ends_a_provider_that_never_reads_and_has_filled_its_output(tmp_path: Path) -> None:
    code = (
        "import signal, sys\n"
        "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
        "sys.stdout.buffer.write(b'ready\\n'); sys.stdout.flush()\n"
        "while True: sys.stdout.buffer.write(b'x' * 65536)\n"
    )
    with ProviderProcess(python(code), project_root=tmp_path) as provider:
        assert provider.stdout.readline() == b"ready\n"
        writer = threading.Thread(target=write_until_broken, args=(provider,), daemon=True)
        writer.start()  # a protocol write the provider never reads, blocked on a full pipe
        started = time.monotonic()
        provider.kill()
        while provider.stdout.read(65536):
            pass  # the end of file: every process holding the pipe is gone
        assert time.monotonic() - started < KILL_SECONDS
        writer.join(KILL_SECONDS)
        assert not writer.is_alive()


def write_until_broken(provider: ProviderProcess) -> None:
    try:
        while True:
            provider.stdin.write(b"y" * 65536)
    except OSError:
        pass  # the provider is gone


def test_a_missing_provider_program_raises_like_subprocess(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        ProviderProcess([str(tmp_path / "missing")], project_root=tmp_path)
