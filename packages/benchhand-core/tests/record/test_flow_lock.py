# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The flow lock's writer intent (spec 001, FR-061; bead bhn-15up): a writer holds an exclusive flock on its
handle of `.benchhand/flow/` from before it waits for `.benchhand/flow/.lock` until it releases it, and a reader
passes that fence before it takes the lock shared and holds nothing of it while it reads.

Every probe is a non-blocking flock on an open of its own, which conflicts with any other open in this process
too. A writer blocked on the flock says so through a non-blocking try of the same lock first, not a timer."""

from __future__ import annotations

import contextlib
import fcntl
import os
import signal
import stat
import subprocess
import sys
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest
from benchhand_core.record.store import flow_lock, flow_read_lock
from benchhand_core.storage import fences as fences_module

FLOW = Path(".benchhand") / "flow"

_HOLDER = """
import sys
from pathlib import Path

from benchhand_core.record.store import flow_lock

with flow_lock(Path(sys.argv[1])):
    print("held", flush=True)
    sys.stdin.read()
"""
"""A writer process: it holds the flow lock, says so on its output, and waits for its input to close."""


@contextlib.contextmanager
def _opened(path: Path) -> Iterator[int]:
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        yield fd
    finally:
        os.close(fd)


def _held(path: Path) -> bool:
    """Whether another open holds `path`, the flow folder or its lock file, under any flock."""
    with _opened(path) as fd:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        fcntl.flock(fd, fcntl.LOCK_UN)
        return False


def test_a_reader_inside_its_read_holds_the_lock_shared_and_nothing_of_the_writer_fence(
    tmp_path: Path,
) -> None:
    """A reader that held the writer fence while it read would keep a writer from declaring its intent, so
    overlapping reads could hold a writer off again."""
    with flow_lock(tmp_path):
        pass  # a writer has run: the lock file exists

    with flow_read_lock(tmp_path) as held:
        assert held
        inside = (_held(tmp_path / FLOW / ".lock"), _held(tmp_path / FLOW))

    assert inside == (True, False)
    assert (_held(tmp_path / FLOW / ".lock"), _held(tmp_path / FLOW)) == (False, False)


def test_a_writer_holds_its_intent_while_it_waits_for_the_lock_and_until_it_releases_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A reader holds the lock shared; a writer then waits for it. While it waits, and while it holds the lock,
    it holds the flow folder's fence, which a new reader would wait out; once it is done it holds neither."""
    with flow_lock(tmp_path):
        pass
    waiting, inside, release = threading.Event(), threading.Event(), threading.Event()
    real_flock = fences_module.fcntl.flock

    def flock(fd: int, operation: int) -> None:
        if threading.current_thread().name == "writer" and operation & fcntl.LOCK_EX:
            try:
                return real_flock(fd, operation | fcntl.LOCK_NB)
            except BlockingIOError:
                waiting.set()  # the reader holds the lock: this writer waits for it
                if operation & fcntl.LOCK_NB:
                    raise  # a try of the bounded wait, which tries again
        return real_flock(fd, operation)

    def write() -> None:
        with flow_lock(tmp_path):
            inside.set()
            assert release.wait(60)

    monkeypatch.setattr(fences_module.fcntl, "flock", flock)
    with contextlib.ExitStack() as stack:
        writer = threading.Thread(target=write, name="writer")
        with flow_read_lock(tmp_path) as held:
            assert held
            writer.start()
            stack.callback(writer.join, 60)
            stack.callback(release.set)
            assert waiting.wait(60)
            intent_while_waiting = _held(tmp_path / FLOW)
        assert inside.wait(60)
        intent_while_holding = (_held(tmp_path / FLOW), _held(tmp_path / FLOW / ".lock"))

    assert intent_while_waiting
    assert intent_while_holding == (True, True)
    assert (_held(tmp_path / FLOW), _held(tmp_path / FLOW / ".lock")) == (False, False)


@pytest.mark.parametrize("present", [(), (".benchhand",)], ids=["no .benchhand", "no flow folder"])
def test_a_reader_without_a_flow_folder_holds_nothing_and_creates_nothing(
    tmp_path: Path, present: tuple[str, ...]
) -> None:
    """FR-052: the reader opens folders read-only and creates none, so the flow folder stays absent."""
    for name in present:
        (tmp_path / name).mkdir()
    before = sorted(tmp_path.rglob("*"))

    with flow_read_lock(tmp_path) as held:
        assert not held

    assert not (tmp_path / FLOW).exists()
    assert sorted(tmp_path.rglob("*")) == before


def test_a_writer_killed_while_it_holds_its_intent_lets_the_waiting_reader_in(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A writer process holds the flow folder's fence and the lock, and a reader waits at the fence. SIGKILL
    ends the writer without its release: the kernel drops its flocks, and the reader takes the lock shared."""
    blocked, inside = threading.Event(), threading.Event()
    real_flock = fences_module.fcntl.flock
    results: list[bool] = []
    waited_on: list[bool] = []  # whether each lock the reader waited for was a folder's

    def flock(fd: int, operation: int) -> None:
        if threading.current_thread().name == "reader" and not operation & fcntl.LOCK_UN:
            try:
                return real_flock(fd, operation | fcntl.LOCK_NB)
            except BlockingIOError:
                waited_on.append(stat.S_ISDIR(os.fstat(fd).st_mode))
                blocked.set()  # the writer holds its intent: this reader waits at the fence
                if operation & fcntl.LOCK_NB:
                    raise  # a try of the bounded wait, which tries again
        return real_flock(fd, operation)

    def read() -> None:
        with flow_read_lock(tmp_path) as held:
            results.append(held)
            inside.set()

    command = [sys.executable, "-c", _HOLDER, str(tmp_path)]
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as writer:
        try:
            assert writer.stdout is not None
            assert writer.stdout.readline() == "held\n"
            held_by_writer = (_held(tmp_path / FLOW), _held(tmp_path / FLOW / ".lock"))
            monkeypatch.setattr(fences_module.fcntl, "flock", flock)
            reader = threading.Thread(target=read, name="reader")
            reader.start()
            assert blocked.wait(60)
            entered_before_kill = inside.is_set()
            writer.send_signal(signal.SIGKILL)
            assert writer.wait(60) == -signal.SIGKILL
        finally:
            if writer.poll() is None:
                writer.kill()
    assert inside.wait(60)
    reader.join(60)

    assert held_by_writer == (True, True)
    assert not entered_before_kill
    assert set(waited_on) == {True}  # it waited at the flow folder's fence, not at the lock
    assert results == [True]
    assert (_held(tmp_path / FLOW), _held(tmp_path / FLOW / ".lock")) == (False, False)
