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
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest
from benchhand_core.record.store import flow_lock, flow_read_lock
from benchhand_core.storage import fences as fences_module

FLOW = Path(".benchhand") / "flow"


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


def test_a_reader_inside_its_read_holds_the_lock_shared_and_nothing_of_the_writer_fence(tmp_path: Path) -> None:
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
        if threading.current_thread().name == "writer" and operation == fcntl.LOCK_EX:
            try:
                return real_flock(fd, operation | fcntl.LOCK_NB)
            except BlockingIOError:
                waiting.set()  # the reader holds the lock: this writer waits for it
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

