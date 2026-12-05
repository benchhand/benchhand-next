# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The fences of FR-069 and spec 001's flow lock (FR-070): advisory `flock` locks on handles the project anchor
opened, held by real processes. A child says on its output when it holds a fence and waits on its input, so every
step here waits on an event, never on a timer; the bounded wait runs on an injected clock."""

from __future__ import annotations

import contextlib
import errno
import fcntl
import os
import signal
import stat
import subprocess
import sys
import threading
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from benchhand_core.record.store import flow_lock
from benchhand_core.storage import BundleKind, ProjectLayout, fences
from benchhand_core.storage.fences import (
    FENCE_BUSY,
    FENCE_UNSUPPORTED,
    FenceError,
    FenceName,
    FenceRefusal,
    Held,
    fd_fence,
    file_fence,
    hold,
    make_flow_lock,
    pass_fence,
    shared_file_fence,
)
from benchhand_core.storage.paths import PATH_REFUSED, PathRefusal, ProjectAnchor

JOB = "job-1"

_HOLDER = """
import sys
from pathlib import Path

from benchhand_core.storage.fences import FenceName, hold
from benchhand_core.storage.layout import ProjectLayout
from benchhand_core.storage.paths import ProjectAnchor

root, fence, job, mode = sys.argv[1:5]
with ProjectAnchor.open(ProjectLayout(Path(root))) as anchor:
    held = hold(anchor, FenceName(fence), job_id=job or None, exclusive=mode == "exclusive")
with held:
    print("held", flush=True)
    sys.stdin.readline()
print("released", flush=True)
"""
"""A process that holds one fence, says so, and releases it when a line arrives on its input."""

_SEAL = """
import subprocess
import sys
from pathlib import Path

from benchhand_core.storage.fences import FenceName, hold
from benchhand_core.storage.layout import ProjectLayout
from benchhand_core.storage.paths import ProjectAnchor

root, job = sys.argv[1:3]
with ProjectAnchor.open(ProjectLayout(Path(root))) as anchor:
    held = hold(anchor, FenceName.staged_build_fence, job_id=job, exclusive=True)
with held:
    assert held.folder.replace("seal.json", b"{}") is None
    print("intent", flush=True)
    # a child that keeps running until the test kills it, and keeps no handle it wasn't given
    child = subprocess.Popen([sys.executable, "-c", "import signal; signal.pause()"], close_fds=False,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
    print(child.pid, flush=True)
    sys.stdin.readline()
    assert held.folder.remove("seal.json") is None
    print("cleaned", flush=True)
    sys.stdin.readline()
print("released", flush=True)
"""
"""A seal's span: the staged build's fence held exclusively from its intent, `seal.json`, until its staging cleanup
ends, with a child process started while it holds the fence."""


@pytest.fixture
def project(tmp_path: Path) -> Path:
    """A project with every fenced folder and the flow lock's file."""
    layout = ProjectLayout(tmp_path)
    for folder in (layout.objects, layout.staged_build(JOB), layout.sealed(BundleKind.versions)):
        folder.mkdir(parents=True)
    with ProjectAnchor.open(layout) as anchor:
        assert make_flow_lock(anchor) is None
    return tmp_path


@pytest.fixture
def anchor(project: Path) -> Iterator[ProjectAnchor]:
    with ProjectAnchor.open(ProjectLayout(project)) as opened:
        yield opened


def _job(fence: FenceName) -> str | None:
    return JOB if fence is FenceName.staged_build_fence else None


def _held(path: Path) -> bool:
    """Whether another open holds `path` under any flock: a non-blocking exclusive probe of a new open."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        fcntl.flock(fd, fcntl.LOCK_UN)
        return False
    finally:
        os.close(fd)


def _named(project: Path, fence: FenceName) -> Path:
    """The path the layout member `fence` names."""
    layout = ProjectLayout(project)
    member = getattr(layout, fence.value)
    named = member(JOB) if callable(member) else member
    assert isinstance(named, Path)
    return named


def _taken(result: object) -> Held:
    assert isinstance(result, Held), result
    return result


def _open_fds() -> int:
    return len(os.listdir("/dev/fd"))


@contextlib.contextmanager
def _holder(project: Path, fence: FenceName, *, exclusive: bool) -> Iterator[subprocess.Popen[str]]:
    """A process that holds `fence` once this yields; `_release` ends its hold, and the block's end kills it."""
    mode = "exclusive" if exclusive else "shared"
    command = [sys.executable, "-c", _HOLDER, str(project), fence.value, _job(fence) or "", mode]
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as child:
        try:
            assert child.stdout is not None
            assert child.stdout.readline() == "held\n"
            yield child
        finally:
            if child.poll() is None:
                child.kill()


def _release(child: subprocess.Popen[str]) -> None:
    assert child.stdin is not None and child.stdout is not None
    child.stdin.write("\n")
    child.stdin.flush()
    assert child.stdout.readline() == "released\n"
    assert child.wait() == 0


def _kill(child: subprocess.Popen[str]) -> None:
    child.send_signal(signal.SIGKILL)
    assert child.wait() == -signal.SIGKILL


class _Clock:
    """The bounded wait's clock and pause: a pause moves the clock on at once. A wait that never ends fails."""

    def __init__(self) -> None:
        self.now = 0.0

    def clock(self) -> float:
        return self.now

    def pause(self, seconds: float) -> None:
        assert self.now < 60, "the wait has no bound"
        self.now += seconds


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> _Clock:
    fake = _Clock()
    monkeypatch.setattr(fences, "_clock", fake.clock)
    monkeypatch.setattr(fences, "_pause", fake.pause)
    return fake


def _never_waits(seconds: float) -> None:
    raise AssertionError("a non-blocking request waited")


def _signalling_pause(waiting: threading.Event) -> Callable[[float], None]:
    """The real pause, which first says that a request has found its fence held and waits."""
    real = fences._pause

    def pause(seconds: float) -> None:
        waiting.set()
        real(seconds)

    return pause


# --- what a fence is --------------------------------------------------------------------------------------


def test_the_bounded_wait_is_ten_seconds() -> None:
    """The lead's estimate, until bead bhn-mol-9jv.7 names it in the limit registry."""
    assert fences.FENCE_WAIT_MS == 10_000


@pytest.mark.parametrize("fence", list(FenceName))
def test_each_fence_is_a_layout_member_and_locks_the_handle_of_what_it_names(
    anchor: ProjectAnchor, project: Path, fence: FenceName
) -> None:
    """FR-069, FR-070: the layout names the fence, and the lock lies on that folder or file."""
    named = _named(project, fence)

    with _taken(hold(anchor, fence, job_id=_job(fence), exclusive=True)) as held:
        found = os.fstat(held.fd)
        locked = _held(named)
        cloexec = fcntl.fcntl(held.fd, fcntl.F_GETFD) & fcntl.FD_CLOEXEC

    placed = os.stat(named, follow_symlinks=False)
    assert (found.st_dev, found.st_ino) == (placed.st_dev, placed.st_ino)
    assert stat.S_ISREG(found.st_mode) == (fence is FenceName.flow_lock)
    assert locked
    assert cloexec
    assert not _held(named)


@pytest.mark.parametrize(
    ("fence", "linked"),
    [
        (FenceName.objects_fence, ".benchhand"),
        (FenceName.staged_build_fence, ".benchhand/staging"),
        (FenceName.sealed_versions_fence, ".benchhand/sealed/versions"),
        (FenceName.flow_lock, ".benchhand/flow/.lock"),
    ],
)
def test_a_fence_is_reached_through_the_anchor_and_a_link_on_its_path_is_refused(
    tmp_path: Path, project: Path, fence: FenceName, linked: str
) -> None:
    """FR-063: the fence's folder or file is walked to from the project anchor without following a link, so a
    link to the real place, anywhere on the way, is refused and nothing is locked."""
    elsewhere = tmp_path.parent / f"{tmp_path.name}-moved"
    (project / linked).rename(elsewhere)
    (project / linked).symlink_to(elsewhere)
    before = _open_fds()

    with ProjectAnchor.open(ProjectLayout(project)) as anchor:
        refused = hold(anchor, fence, job_id=_job(fence), exclusive=True)

    assert isinstance(refused, PathRefusal)
    assert refused.finding.code == PATH_REFUSED
    assert _open_fds() == before
    assert not _held(elsewhere)


def test_a_fence_on_an_absent_folder_creates_nothing(anchor: ProjectAnchor, project: Path) -> None:
    """FR-069: a fence locks a folder that already exists; it never makes one."""
    with pytest.raises(FileNotFoundError):
        hold(anchor, FenceName.staged_build_fence, job_id="job-2", exclusive=True)

    assert not (project / ".benchhand/staging/job-2").exists()


def _tree(root: Path) -> list[tuple[str, int, int]]:
    """Every entry below `root` by name, type and inode."""
    return sorted(
        (path.relative_to(root).as_posix(), stat.S_IFMT(found.st_mode), found.st_ino)
        for path in root.rglob("*")
        for found in [path.lstat()]
    )


def test_a_fence_creates_no_file_anywhere(anchor: ProjectAnchor, project: Path) -> None:
    """FR-049: a fence is no lock file. Taking, holding and releasing each fence, shared and exclusive, leaves
    every entry of the project as it was, the flow lock's file included."""
    before = _tree(project)

    for fence in FenceName:
        for exclusive in (False, True):
            with _taken(hold(anchor, fence, job_id=_job(fence), exclusive=exclusive)):
                during = _tree(project)
            assert during == before, (fence, exclusive)

    assert _tree(project) == before


def test_the_flow_lock_file_is_made_once_and_never_removed(anchor: ProjectAnchor, project: Path) -> None:
    """FR-070: a second make keeps the file it finds, mode 0600, and no fence removes it."""
    lock = project / ".benchhand/flow/.lock"
    made = lock.stat()

    assert make_flow_lock(anchor) is None
    with _taken(hold(anchor, FenceName.flow_lock, exclusive=True)):
        pass

    found = lock.stat()
    assert (found.st_ino, stat.S_IMODE(found.st_mode)) == (made.st_ino, 0o600)


def _a_link(lock: Path) -> None:
    target = lock.parent.parent / "target"
    target.write_bytes(b"kept")
    lock.symlink_to(target)


_NOT_REGULAR: dict[str, Callable[[Path], None]] = {
    "link": _a_link,
    "folder": Path.mkdir,
    "fifo": os.mkfifo,
}


@pytest.mark.parametrize("entry", sorted(_NOT_REGULAR))
def test_an_existing_flow_lock_that_is_not_a_regular_file_is_refused_and_kept(
    tmp_path: Path, entry: str
) -> None:
    """FR-063, FR-070: `make_flow_lock` checks a name it finds with the walk's no-follow regular-file open, so a
    link, a folder or a FIFO at `.lock` gives `storage.path_refused`, as `hold` would, and stays as it was: the
    link still points where it did, and its target is untouched."""
    layout = ProjectLayout(tmp_path)
    layout.flow.mkdir(parents=True)
    lock = layout.flow_lock
    _NOT_REGULAR[entry](lock)
    before = os.lstat(lock)
    with ProjectAnchor.open(layout) as anchor:
        refused = make_flow_lock(anchor)

    assert isinstance(refused, PathRefusal)
    assert refused.finding.code == PATH_REFUSED
    after = os.lstat(lock)
    assert (after.st_ino, after.st_mode) == (before.st_ino, before.st_mode)
    if entry == "link":
        assert os.readlink(lock) == str(tmp_path / ".benchhand" / "target")
        assert (tmp_path / ".benchhand" / "target").read_bytes() == b"kept"


_AS_ROOT = pytest.mark.skipif(
    os.geteuid() == 0, reason="root opens a mode-000 entry, so only another user is denied it"
)


def _folder(mode: int) -> Callable[[Path], None]:
    def make(lock: Path) -> None:
        lock.mkdir()
        lock.chmod(mode)

    return make


# What a file fence's name may hold besides a regular file; each is refused before anything opens it.
_ENTRIES: dict[str, Callable[[Path], None]] = {
    "link": _a_link,
    "folder": _folder(0o700),
    "folder mode 000": _folder(0o000),
    "fifo": os.mkfifo,
}


@_AS_ROOT
@pytest.mark.parametrize("entry", sorted(_ENTRIES))
def test_a_flow_lock_entry_that_is_not_a_regular_file_is_refused_before_it_is_opened(
    tmp_path: Path, entry: str
) -> None:
    """FR-063, FR-070: `make_flow_lock` and `hold` classify the entry at `.lock` with the walk's anchored no-follow
    lookup before they open it. A link, a folder at any mode or a FIFO gives the fence's fixed
    `storage.path_refused`, never a raw `PermissionError`, and stays as it was. Skipped as root, whom mode 000
    doesn't stop."""
    layout = ProjectLayout(tmp_path)
    layout.flow.mkdir(parents=True)
    lock = layout.flow_lock
    _ENTRIES[entry](lock)
    before = os.lstat(lock)
    with ProjectAnchor.open(layout) as anchor:
        made = make_flow_lock(anchor)
        held = hold(anchor, FenceName.flow_lock, exclusive=True, wait=False)

    for refused in (made, held):
        assert isinstance(refused, PathRefusal), refused
        assert refused.finding.code == PATH_REFUSED
        assert "EACCES" not in refused.finding.message
    after = os.lstat(lock)
    assert (after.st_ino, after.st_mode) == (before.st_ino, before.st_mode)


@_AS_ROOT
@pytest.mark.parametrize("entry", sorted(_ENTRIES))
@pytest.mark.parametrize("call", ["file_fence", "shared_file_fence"])
def test_spec_001_file_fences_refuse_an_entry_that_is_not_a_regular_file_before_opening_it(
    tmp_path: Path, entry: str, call: str
) -> None:
    """FR-070: spec 001's file fences classify `.lock` before they open it, so a link, a folder at any mode or a
    FIFO gives `FenceNotRegularError`, an `OSError` as their callers expect, and a reader never waits on a FIFO.
    Skipped as root."""
    flow = tmp_path / "flow"
    flow.mkdir()
    _ENTRIES[entry](flow / ".lock")
    before = os.lstat(flow / ".lock")
    folder = os.open(flow, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        with pytest.raises(fences.FenceNotRegularError):
            with _FLOW_FENCES[call](folder):
                pass
    finally:
        os.close(folder)

    after = os.lstat(flow / ".lock")
    assert (after.st_ino, after.st_mode) == (before.st_ino, before.st_mode)


@_AS_ROOT
def test_a_flow_lock_file_this_user_cannot_open_is_refused_with_a_fixed_finding(tmp_path: Path) -> None:
    """FR-063, FR-069: a regular `.lock` of mode 000 is kept as it is, and `make_flow_lock` and `hold` give
    `storage.path_refused` naming `EACCES` and no path, never a raw `PermissionError`. Skipped as root."""
    layout = ProjectLayout(tmp_path)
    layout.flow.mkdir(parents=True)
    lock = layout.flow_lock
    lock.write_bytes(b"")
    lock.chmod(0o000)
    before = os.lstat(lock)
    with ProjectAnchor.open(layout) as anchor:
        opened = _open_fds()
        made = make_flow_lock(anchor)
        held = hold(anchor, FenceName.flow_lock, exclusive=True)
        fds_after = _open_fds()

    for refused in (made, held):
        assert isinstance(refused, PathRefusal), refused
        assert refused.finding.code == PATH_REFUSED
        assert "flow_lock" in refused.finding.message and "EACCES" in refused.finding.message
        assert str(tmp_path) not in refused.finding.model_dump_json()
    assert fds_after == opened
    after = os.lstat(lock)
    assert (after.st_ino, after.st_mode) == (before.st_ino, before.st_mode)


@_AS_ROOT
@pytest.mark.parametrize(
    ("fence", "denied"),
    [
        (FenceName.objects_fence, ".benchhand/objects"),
        (FenceName.staged_build_fence, ".benchhand/staging"),
        (FenceName.staged_build_fence, f".benchhand/staging/{JOB}"),
        (FenceName.sealed_versions_fence, ".benchhand/sealed/versions"),
        (FenceName.flow_lock, ".benchhand/flow"),
    ],
)
def test_a_fence_folder_this_user_cannot_open_is_refused_with_a_fixed_finding(
    project: Path, fence: FenceName, denied: str
) -> None:
    """FR-063, FR-069: a fence's folder, or a folder on its path, of mode 000 gives `storage.path_refused` naming
    `EACCES`, never a raw `PermissionError`, and leaves no handle open. Skipped as root."""
    (project / denied).chmod(0o000)
    try:
        with ProjectAnchor.open(ProjectLayout(project)) as anchor:
            before = _open_fds()
            refused = hold(anchor, fence, job_id=_job(fence), exclusive=True)
            fds_after = _open_fds()
    finally:
        (project / denied).chmod(0o700)

    assert isinstance(refused, PathRefusal), refused
    assert refused.finding.code == PATH_REFUSED
    assert fence.value in refused.finding.message and "EACCES" in refused.finding.message
    assert fds_after == before


# --- shared, exclusive, and a holder's death --------------------------------------------------------------


def test_release_unlocks_the_handle_even_while_a_duplicate_of_it_stays_open(
    anchor: ProjectAnchor, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`Held.release` takes `LOCK_UN` itself: a flock belongs to the open file description, so closing the fence's
    handle wouldn't free it while a duplicate (`os.dup` of the public `fd`) is open. Pins that call."""
    held = _taken(hold(anchor, FenceName.flow, exclusive=True, wait=False))
    duplicate = os.dup(held.fd)
    try:
        held.release()
        free = hold(anchor, FenceName.flow, exclusive=True, wait=False)
        assert isinstance(free, Held)  # the contender acquires: the unlock was explicit
        free.release()

        again = _taken(hold(anchor, FenceName.flow, exclusive=True, wait=False))
        again_duplicate = os.dup(again.fd)
        try:
            real_flock = fcntl.flock

            def no_unlock(fd: int, operation: int) -> None:
                if operation != fcntl.LOCK_UN:
                    real_flock(fd, operation)

            monkeypatch.setattr(fences.fcntl, "flock", no_unlock)
            again.release()
            monkeypatch.undo()
            blocked = hold(anchor, FenceName.flow, exclusive=True, wait=False)
            assert not isinstance(blocked, Held)  # the duplicate keeps the lock: nothing else unlocked it
        finally:
            os.close(again_duplicate)
    finally:
        os.close(duplicate)


def test_two_shared_holders_coexist_and_an_exclusive_request_waits_for_both(
    anchor: ProjectAnchor, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FR-069, the object store's fence: writers share it, and a collection's exclusive request gets it only once
    every writer has released it."""
    waiting = threading.Event()
    results: list[object] = []
    with _holder(project, FenceName.objects_fence, exclusive=False) as first:
        with _holder(project, FenceName.objects_fence, exclusive=False) as second:
            shared = hold(anchor, FenceName.objects_fence, exclusive=False, wait=False)
            assert isinstance(shared, Held)
            shared.release()
            while_both = hold(anchor, FenceName.objects_fence, exclusive=True, wait=False)
            _release(first)
            while_one = hold(anchor, FenceName.objects_fence, exclusive=True, wait=False)
            monkeypatch.setattr(fences, "_pause", _signalling_pause(waiting))
            waiter = threading.Thread(
                target=lambda: results.append(hold(anchor, FenceName.objects_fence, exclusive=True))
            )
            waiter.start()
            assert waiting.wait(60)  # the exclusive request found the fence held and waits
            _release(second)
            waiter.join(60)

    assert (while_both, while_one) == (None, None)
    [taken] = results
    _taken(taken).release()


@pytest.mark.parametrize("fence", [FenceName.staged_build_fence, FenceName.sealed_versions_fence])
def test_a_holder_killed_with_sigkill_releases_its_fence(
    anchor: ProjectAnchor, project: Path, fence: FenceName
) -> None:
    """FR-069: the kernel drops the lock with its process, so a crashed holder leaves nothing to clear and the
    next request takes the fence at once."""
    with _holder(project, fence, exclusive=True) as child:
        while_alive = hold(anchor, fence, job_id=_job(fence), exclusive=True, wait=False)
        _kill(child)
        after = hold(anchor, fence, job_id=_job(fence), exclusive=True, wait=False)

    assert while_alive is None
    _taken(after).release()


def test_two_processes_holding_the_flow_lock_exclusively_serialise(
    anchor: ProjectAnchor, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FR-069, FR-070: `.benchhand/flow/.lock`, a regular file the anchor's walk opens, is fenced like a folder:
    a second exclusive holder waits for the first, and spec 001's `flow_lock` takes the same lock."""
    lock = project / ".benchhand/flow/.lock"
    made = lock.stat().st_ino
    waiting = threading.Event()
    results: list[object] = []
    with _holder(project, FenceName.flow_lock, exclusive=True) as child:
        while_held = hold(anchor, FenceName.flow_lock, exclusive=False, wait=False)
        monkeypatch.setattr(fences, "_pause", _signalling_pause(waiting))
        waiter = threading.Thread(
            target=lambda: results.append(hold(anchor, FenceName.flow_lock, exclusive=True))
        )
        waiter.start()
        assert waiting.wait(60)
        _release(child)
        waiter.join(60)
    [taken] = results
    with _taken(taken):
        spec_001_while_held = _held(lock)
    with flow_lock(project):
        flow_lock_held = _held(lock)

    assert while_held is None
    assert spec_001_while_held and flow_lock_held
    assert lock.stat().st_ino == made


def test_a_flow_lock_holder_killed_with_sigkill_releases_it(anchor: ProjectAnchor, project: Path) -> None:
    """FR-070: the flow lock is a fence: SIGKILL drops it, and the file stays."""
    lock = project / ".benchhand/flow/.lock"
    made = lock.stat().st_ino
    with _holder(project, FenceName.flow_lock, exclusive=True) as child:
        while_alive = hold(anchor, FenceName.flow_lock, exclusive=True, wait=False)
        _kill(child)
        after = hold(anchor, FenceName.flow_lock, exclusive=True, wait=False)

    assert while_alive is None
    _taken(after).release()
    assert lock.stat().st_ino == made


# --- the seal's span and its children ---------------------------------------------------------------------


def test_a_seal_holds_its_fence_from_its_intent_to_its_cleanup_and_its_child_does_not_keep_it(
    anchor: ProjectAnchor, project: Path
) -> None:
    """FR-060, FR-069: recovery's non-blocking request sees a live seal through its intent and its cleanup. Once
    the seal dies, its fence is free at once, though a child it started still runs: the handle is O_CLOEXEC, so
    the child kept none of it."""
    intent = project / ".benchhand/staging" / JOB / "seal.json"
    command = [sys.executable, "-c", _SEAL, str(project), JOB]
    grandchild: int | None = None

    def recovery() -> Held | FenceRefusal | PathRefusal | None:
        return hold(anchor, FenceName.staged_build_fence, job_id=JOB, exclusive=True, wait=False)

    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as seal:
        assert seal.stdin is not None and seal.stdout is not None
        try:
            assert seal.stdout.readline() == "intent\n"
            grandchild = int(seal.stdout.readline())
            at_intent = (intent.exists(), recovery())
            seal.stdin.write("\n")
            seal.stdin.flush()
            assert seal.stdout.readline() == "cleaned\n"
            at_cleanup = (intent.exists(), recovery())
            _kill(seal)
            after = recovery()
            os.kill(grandchild, 0)  # the child still runs
        finally:
            if seal.poll() is None:
                seal.kill()
            if grandchild is not None:
                with contextlib.suppress(ProcessLookupError):
                    os.kill(grandchild, signal.SIGKILL)

    assert at_intent == (True, None)
    assert at_cleanup == (False, None)
    _taken(after).release()


# --- the bounded wait, the non-blocking request and an unsupported lock -----------------------------------


@pytest.mark.parametrize(
    "fence", [FenceName.staged_build_fence, FenceName.sealed_versions_fence, FenceName.flow_lock]
)
@pytest.mark.parametrize("exclusive", [False, True], ids=["shared", "exclusive"])
def test_a_bounded_wait_that_runs_out_gives_fence_busy_naming_the_fence(
    anchor: ProjectAnchor, project: Path, clock: _Clock, fence: FenceName, exclusive: bool
) -> None:
    """FR-069: a step waits `FENCE_WAIT_MS` for its fence, then refuses with `storage.fence_busy`, naming the fence
    by its layout name and no path; it holds nothing."""
    before = _open_fds()
    with _holder(project, fence, exclusive=True) as child:
        refused = hold(anchor, fence, job_id=_job(fence), exclusive=exclusive)
        _release(child)

    assert isinstance(refused, FenceRefusal)
    assert refused.finding.code == FENCE_BUSY
    assert fence.value in refused.finding.message
    assert str(project) not in refused.finding.model_dump_json()
    assert refused.finding.path is None and refused.finding.host_path is None
    assert clock.now == pytest.approx(10.0)
    assert _open_fds() == before


def test_the_bounded_wait_follows_its_constant(
    anchor: ProjectAnchor, project: Path, clock: _Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(fences, "FENCE_WAIT_MS", 250)
    with _holder(project, FenceName.objects_fence, exclusive=True) as child:
        refused = hold(anchor, FenceName.objects_fence, exclusive=True)
        _release(child)

    assert isinstance(refused, FenceRefusal) and refused.finding.code == FENCE_BUSY
    assert clock.now == pytest.approx(0.25)


@pytest.mark.parametrize("fence", [FenceName.objects_fence, FenceName.flow_lock])
def test_a_wake_past_the_deadline_refuses_though_the_holder_released_meanwhile(
    anchor: ProjectAnchor, project: Path, clock: _Clock, monkeypatch: pytest.MonkeyPatch, fence: FenceName
) -> None:
    """FR-069: a request descheduled past its deadline, during which the holder releases the fence, refuses with
    `storage.fence_busy` on waking and makes no further try: the step never runs past its bound. The injected
    pause oversleeps to 20 s of a 10 s bound and releases the holder while it sleeps."""
    pauses: list[float] = []
    with _holder(project, fence, exclusive=True) as child:

        def oversleep(seconds: float) -> None:
            pauses.append(seconds)
            _release(child)
            clock.now = 20.0

        monkeypatch.setattr(fences, "_pause", oversleep)
        tries: list[int] = []
        monkeypatch.setattr(fences.fcntl, "flock", _counting(tries))
        before = _open_fds()
        refused = hold(anchor, fence, exclusive=True)
        fds_after = _open_fds()

    assert isinstance(refused, FenceRefusal), refused
    assert refused.finding.code == FENCE_BUSY
    assert fence.value in refused.finding.message
    assert len(pauses) == 1
    assert len(tries) == 1  # the try before the pause, and none after the wake
    assert fds_after == before
    assert not _held(_named(project, fence))


def _counting(tries: list[int]) -> Callable[[int, int], None]:
    """The real `flock`, recording each non-blocking try's operation in `tries`."""
    real = fcntl.flock

    def flock(fd: int, operation: int) -> None:
        if operation & fcntl.LOCK_NB:
            tries.append(operation)
        real(fd, operation)

    return flock


def _late_grant(clock: _Clock, on_try: int) -> Callable[[int, int], None]:
    """The real `flock`, with the caller descheduled during its `on_try`-th non-blocking try: that try takes the
    lock, and when it returns the injected clock reads 20 s of a 10 s bound."""
    real = fcntl.flock
    tries = 0

    def flock(fd: int, operation: int) -> None:
        nonlocal tries
        if operation & fcntl.LOCK_NB:
            tries += 1
        real(fd, operation)
        if operation & fcntl.LOCK_NB and tries == on_try:
            clock.now = 20.0

    return flock


def _releasing_pause(
    clock: _Clock, child: subprocess.Popen[str], pauses: list[float]
) -> Callable[[float], None]:
    """The injected pause, which releases `child`'s hold on its first call, so the next try takes the fence."""

    def pause(seconds: float) -> None:
        if not pauses:
            _release(child)
        pauses.append(seconds)
        clock.now += seconds

    return pause


@contextlib.contextmanager
def _granted_late(
    project: Path, clock: _Clock, monkeypatch: pytest.MonkeyPatch, fence: FenceName, on_try: int
) -> Iterator[list[float]]:
    """A fence granted past its deadline on try `on_try`: the first try finds it free, or, for a retry, a holder
    keeps it through the first try and releases it during the first pause. Yields the pauses taken."""
    pauses: list[float] = []
    with contextlib.ExitStack() as stack:
        if on_try > 1:
            child = stack.enter_context(_holder(project, fence, exclusive=True))
            monkeypatch.setattr(fences, "_pause", _releasing_pause(clock, child, pauses))
        monkeypatch.setattr(fences.fcntl, "flock", _late_grant(clock, on_try))
        yield pauses


_TRIES = pytest.mark.parametrize("on_try", [1, 2], ids=["first try", "retry"])
_GrantLate = Callable[[FenceName, int], contextlib.AbstractContextManager[list[float]]]


@pytest.fixture
def grant_late(project: Path, clock: _Clock, monkeypatch: pytest.MonkeyPatch) -> _GrantLate:
    """`_granted_late` on the project and the injected clock."""
    return lambda fence, on_try: _granted_late(project, clock, monkeypatch, fence, on_try)


@_TRIES
@pytest.mark.parametrize(
    "fence", [FenceName.objects_fence, FenceName.staged_build_fence, FenceName.flow_lock]
)
def test_a_fence_granted_past_its_deadline_is_released_and_refused(
    anchor: ProjectAnchor, project: Path, grant_late: _GrantLate, fence: FenceName, on_try: int
) -> None:
    """FR-069: the deadline governs the moment the fence is granted. A request descheduled during a try that takes
    the lock, and resumed past its bound, releases the lock and refuses with `storage.fence_busy`: no `Held`, so
    the step doesn't run, and a second request takes the fence at once."""
    with grant_late(fence, on_try) as pauses:
        before = _open_fds()
        refused = hold(anchor, fence, job_id=_job(fence), exclusive=True)
        fds_after = _open_fds()

    assert isinstance(refused, FenceRefusal), refused
    assert refused.finding.code == FENCE_BUSY
    assert fence.value in refused.finding.message
    assert len(pauses) == on_try - 1
    assert fds_after == before
    assert not _held(_named(project, fence))
    _taken(hold(anchor, fence, job_id=_job(fence), exclusive=True, wait=False)).release()


@_TRIES
@pytest.mark.parametrize(
    ("call", "holds"),
    [
        ("file_fence", FenceName.flow_lock),
        ("shared_file_fence", FenceName.flow_lock),
        ("fd_fence", FenceName.flow),
        ("pass_fence", FenceName.flow),
    ],
)
def test_a_spec_001_flow_fence_granted_past_its_deadline_runs_nothing_and_keeps_nothing(
    project: Path, grant_late: _GrantLate, call: str, holds: FenceName, on_try: int
) -> None:
    """FR-069, FR-070: spec 001's flow fences check the grant too. `FenceError` carries `storage.fence_busy`, the
    critical section never runs, and the caller's own handle of the flow folder, still open, holds no lock."""
    ran: list[bool] = []
    folder = os.open(project / ".benchhand/flow", os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        with grant_late(holds, on_try):
            with pytest.raises(FenceError) as raised:
                with _FLOW_FENCES[call](folder):
                    ran.append(True)
        still_held = _held(project / ".benchhand/flow"), _held(project / ".benchhand/flow/.lock")
    finally:
        os.close(folder)

    assert raised.value.refusal.finding.code == FENCE_BUSY
    assert ran == []
    assert still_held == (False, False)


@contextlib.contextmanager
def _passing(folder: int) -> Iterator[None]:
    pass_fence(folder)
    yield


# Spec 001's flow fences, each on the flow folder's handle, which its own walk opened.
_FLOW_FENCES: dict[str, Callable[[int], contextlib.AbstractContextManager[object]]] = {
    "file_fence": lambda folder: file_fence(folder, ".lock"),
    "shared_file_fence": lambda folder: shared_file_fence(folder, ".lock"),
    "fd_fence": fd_fence,
    "pass_fence": _passing,
}


@pytest.mark.parametrize(
    ("call", "holds", "named"),
    [
        ("file_fence", FenceName.flow_lock, "flow_lock"),
        ("shared_file_fence", FenceName.flow_lock, "flow_lock"),
        ("fd_fence", FenceName.flow, "flow"),
        ("pass_fence", FenceName.flow, "flow"),
    ],
)
def test_spec_001_flow_fences_give_fence_busy_once_the_bounded_wait_runs_out(
    project: Path, clock: _Clock, call: str, holds: FenceName, named: str
) -> None:
    """Spec 001's flow lock keeps its contract, a context manager that raises an OSError, and gets the bounded
    wait: `FenceError` carries `storage.fence_busy`, and the step doesn't run."""
    ran: list[bool] = []
    folder = os.open(project / ".benchhand/flow", os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        with _holder(project, holds, exclusive=True) as child:
            with pytest.raises(FenceError) as raised:
                with _FLOW_FENCES[call](folder):
                    ran.append(True)
            _release(child)
    finally:
        os.close(folder)

    assert isinstance(raised.value, OSError)
    assert raised.value.refusal.finding.code == FENCE_BUSY
    assert named in raised.value.refusal.finding.message
    assert ran == []
    assert clock.now == pytest.approx(10.0)


@pytest.mark.parametrize("exclusive", [False, True], ids=["shared", "exclusive"])
def test_a_non_blocking_request_on_a_held_fence_returns_at_once_without_the_lock(
    anchor: ProjectAnchor, project: Path, monkeypatch: pytest.MonkeyPatch, exclusive: bool
) -> None:
    """FR-060, FR-069: recovery and a collection try once; while the fence is held they get None at once, keep no
    handle, and the holder keeps the fence."""
    monkeypatch.setattr(fences, "_pause", _never_waits)
    with _holder(project, FenceName.objects_fence, exclusive=True) as child:
        before = _open_fds()
        result = hold(anchor, FenceName.objects_fence, exclusive=exclusive, wait=False)
        fds_after = _open_fds()
        still_held = _held(project / ".benchhand/objects")
        _release(child)

    assert result is None
    assert fds_after == before
    assert still_held


def _unsupported(code: int) -> Callable[[int, int], None]:
    def flock(fd: int, operation: int) -> None:
        raise OSError(code, f"raw system text at {fd} /host/secret/path")

    return flock


_UNSUPPORTED = sorted({errno.ENOLCK, errno.EOPNOTSUPP, errno.ENOTSUP})


@pytest.mark.parametrize("code", _UNSUPPORTED, ids=[errno.errorcode[code] for code in _UNSUPPORTED])
@pytest.mark.parametrize("fence", [FenceName.objects_fence, FenceName.flow_lock])
def test_a_file_system_without_the_lock_refuses_the_step(
    anchor: ProjectAnchor, monkeypatch: pytest.MonkeyPatch, code: int, fence: FenceName
) -> None:
    """FR-069: the step is refused with `storage.fence_unsupported` and never runs unfenced. The finding holds the
    errno's name, not the system's text."""
    monkeypatch.setattr(fences.fcntl, "flock", _unsupported(code))
    before = _open_fds()

    refused = hold(anchor, fence, exclusive=True)

    assert isinstance(refused, FenceRefusal)
    assert refused.finding.code == FENCE_UNSUPPORTED
    assert errno.errorcode[code] in refused.finding.message
    assert "secret" not in refused.finding.model_dump_json()
    assert _open_fds() == before


@pytest.mark.parametrize("code", _UNSUPPORTED, ids=[errno.errorcode[code] for code in _UNSUPPORTED])
def test_the_flow_lock_on_a_file_system_without_the_lock_runs_nothing(
    project: Path, monkeypatch: pytest.MonkeyPatch, code: int
) -> None:
    """FR-069, FR-070: spec 001's flow lock refuses as an OSError carrying `storage.fence_unsupported`, so its
    critical section never runs."""
    monkeypatch.setattr(fences.fcntl, "flock", _unsupported(code))
    ran: list[bool] = []

    with pytest.raises(FenceError) as raised:
        with flow_lock(project):
            ran.append(True)

    assert raised.value.refusal.finding.code == FENCE_UNSUPPORTED
    assert raised.value.errno == code
    assert ran == []
