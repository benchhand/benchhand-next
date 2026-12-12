# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The provider runtime's side of the protocol (spec 010 FR-009, FR-022, FR-055, FR-056, FR-069).

Rules about the process run a real provider process (``fixtures/runtime_provider.py``). The ordering rules
drive a provider over pipes in this process, synchronised with events, not sleeps.
"""

from __future__ import annotations

import contextlib
import ctypes
import errno
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import IO, Any, ClassVar, cast

import pytest
from benchhand_provider import (
    Artifact,
    Context,
    Coverage,
    HookParamsBase,
    HookResultBase,
    Provider,
    ProviderOptions,
    RequestCancelled,
    RuleViolation,
    contract,
    framing,
)
from benchhand_provider.context import Request

WAIT = 10.0
PACKAGE = Path(__file__).resolve().parents[1]
REPO = PACKAGE.parents[1]
FIXTURE = Path(__file__).parent / "fixtures" / "runtime_provider.py"


@pytest.fixture(autouse=True)
def _umask_022() -> Iterator[None]:
    """The folders a test makes aren't writable by their group or others, as the root rule asks of outDir."""
    previous = os.umask(0o022)
    yield
    os.umask(previous)


@pytest.fixture(autouse=True)
def _close_wires() -> Iterator[None]:
    """Closes every :class:`Wire` the test opened, its pipes and its threads, when the test ends. One wire
    that fails to close doesn't stop the others: each failure is reported once all were attempted."""
    yield
    failures = _close_each(Wire.opened)
    if failures:
        pytest.fail("; ".join(failures))


def _close_each(wires: list[Any]) -> list[str]:
    """Close and drop every wire in ``wires``, whatever one of them raises; what each close raised."""
    failures = []
    while wires:
        try:
            wires.pop().close()
        except (Exception, pytest.fail.Exception) as exc:
            failures.append(str(exc))
    return failures


def _initialize(request_id: int = 1, **extra: Any) -> dict[str, Any]:
    params = {
        "protocolVersion": 1,
        "host": {"name": "benchhand", "version": "0"},
        "capabilities": {"hooks": ["cli", "store"], "features": ["progress", "cancel", "artifacts"]},
        "limits": {},
        **extra,
    }
    return {"jsonrpc": "2.0", "id": request_id, "method": "initialize", "params": params}


def _call(request_id: int, out_dir: Path, method: str = "store/put") -> dict[str, Any]:
    params = {"projectRoot": str(out_dir.parent), "outDir": str(out_dir), "input": {}}
    return {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params}


def _cli(request_id: int, out_dir: Path, command: str, args: list[str]) -> dict[str, Any]:
    params = {
        "projectRoot": str(out_dir.parent),
        "outDir": str(out_dir),
        "input": {"command": command, "args": args},
    }
    return {"jsonrpc": "2.0", "id": request_id, "method": "cli/run", "params": params}


INITIALIZED = {"jsonrpc": "2.0", "method": "initialized"}


def _frame(message: dict[str, Any]) -> bytes:
    return framing.encode_frame(framing.dumps(message))


def _code(frame: dict[str, Any]) -> str | None:
    return frame.get("error", {}).get("data", {}).get("code")


def _pass() -> HookResultBase:
    return HookResultBase(coverage=Coverage.model_validate({"status": "pass"}), artifacts=[])


class _Pipe:
    """The provider's standard output in a test. A write and the teardown's close hold one lock, so a write
    never reaches a descriptor number the close freed for reuse."""

    def __init__(self, fd: int) -> None:
        self._fd, self._lock = fd, threading.Lock()

    def write(self, data: bytes | memoryview) -> int:
        with self._lock:
            if self._fd < 0:
                raise ValueError("the test closed the provider's standard output")
            return os.write(self._fd, data)

    def flush(self) -> None:
        pass

    def close(self) -> None:
        with self._lock:
            if self._fd >= 0:
                os.close(self._fd)
                self._fd = -1


def _left(deadline: float) -> float:
    return max(0.0, deadline - time.monotonic())


def _join(thread: threading.Thread, deadline: float, failure: str) -> None:
    thread.join(_left(deadline))
    if thread.is_alive():
        raise RuntimeError(failure)


class Wire:
    """A provider served on pipes in this process, with every frame it writes collected in order.

    Each wait has one absolute deadline that a new frame doesn't move. The ``_close_wires`` fixture closes
    every wire a test opened: end of input stops the provider's loop, the provider's writer is stopped and
    joined, then end of output stops the reader. All of it runs by one deadline, and every step is tried
    even when one before it failed."""

    opened: ClassVar[list[Wire]] = []

    def __init__(self, provider: Provider) -> None:
        in_read, in_write = os.pipe()
        out_read, out_write = os.pipe()
        self._provider = provider
        self._to = os.fdopen(in_write, "wb", buffering=0)
        self._stdin, self._stdout = os.fdopen(in_read, "rb"), _Pipe(out_write)
        self._from = os.fdopen(out_read, "rb")
        self.frames: queue.Queue[dict[str, Any]] = queue.Queue()
        stdout = cast(IO[bytes], self._stdout)
        self._serving = threading.Thread(target=provider._serve, args=(self._stdin, stdout), daemon=True)
        self._reading = threading.Thread(target=self._read, args=(self._from,), daemon=True)
        Wire.opened.append(self)
        self._serving.start()
        self._reading.start()

    def _read(self, stream: IO[bytes]) -> None:
        while (body := framing.read_frame(stream, lambda: framing.DEFAULT_MAX_MESSAGE_BYTES)) is not None:
            self.frames.put(framing.loads_strict(body))

    def send(self, message: dict[str, Any]) -> None:
        self._to.write(_frame(message))

    def until_reply(self, request_id: int | None) -> list[dict[str, Any]]:
        """Every frame up to and including the first response with ``request_id``, within one deadline. The
        clock is read before each dequeue: ``get(timeout=0)`` still hands back a queued frame, so without it
        a provider that keeps writing could hold the wait past its deadline."""
        seen, deadline = [], time.monotonic() + WAIT
        while True:
            left = _left(deadline)
            if left <= 0:
                pytest.fail(f"no reply with id {request_id} within {WAIT} s")
            try:
                frame = self.frames.get(timeout=left)
            except queue.Empty:
                pytest.fail(f"no reply with id {request_id} within {WAIT} s")
            seen.append(frame)
            if "method" not in frame and frame.get("id") == request_id:
                return seen

    def close(self) -> None:
        """Every teardown step in order, each tried even when one before it failed; then one failure naming
        each step that failed."""
        deadline = time.monotonic() + WAIT
        steps: list[Callable[[], None]] = [
            self._to.close,  # end of input: the provider's loop returns, pending hooks or not (FR-022)
            lambda: _join(self._serving, deadline, "the provider didn't stop after the end of its input"),
            lambda: self._stop_writer(deadline),
            self._stdin.close,
            self._stdout.close,  # end of output: the reader returns
            lambda: _join(self._reading, deadline, "the frame reader didn't stop after the end of output"),
            self._from.close,
        ]
        failures = []
        for step in steps:
            try:
                step()
            except Exception as exc:
                failures.append(str(exc))
        if failures:
            pytest.fail(f"the wire didn't close within {WAIT} s: {'; '.join(failures)}")

    def _stop_writer(self, deadline: float) -> None:
        writer = self._provider._writer
        if writer is not None and not writer.stop(_left(deadline)):
            raise RuntimeError("the provider's writer didn't stop")

    def barrier(self, request_id: int) -> list[dict[str, Any]]:
        """Every frame the provider queued before it read this point: an unknown method's reply comes after."""
        self.send({"jsonrpc": "2.0", "id": request_id, "method": "x-test/unknown"})
        return self.until_reply(request_id)

    def ready(self, *, initialized: bool = True) -> None:
        self.send(_initialize())
        self.until_reply(1)
        if initialized:
            self.send(INITIALIZED)


def _methods(frames: list[dict[str, Any]], method: str) -> list[dict[str, Any]]:
    return [f for f in frames if f.get("method") == method]


class Recorder:
    """Runs one step inside a hook and keeps what it raised."""

    def __init__(self) -> None:
        self.raised: list[BaseException] = []

    def attempt(self, step: Any) -> None:
        try:
            step()
        except RuleViolation as exc:
            self.raised.append(exc)


# The harness itself: one deadline per wait ------------------------------------------------------------------


def test_a_reply_wait_stops_at_its_deadline_even_with_frames_still_queued(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    wire = cast(Wire, object.__new__(Wire))
    wire.frames = queue.Queue()
    for _ in range(3):
        wire.frames.put({"jsonrpc": "2.0", "method": "x-test/noise"})
    ticks = iter([0.0, WAIT, WAIT, WAIT, WAIT, WAIT])  # the wait starts, then the clock is past its deadline
    monkeypatch.setattr(time, "monotonic", lambda: next(ticks))
    with pytest.raises(pytest.fail.Exception, match="no reply with id 7"):
        wire.until_reply(7)
    monkeypatch.undo()
    assert wire.frames.qsize() == 3  # nothing was taken after the deadline


def _served() -> tuple[Provider, Wire]:
    provider = Provider("teardown", "0")

    @provider.hook("store", "put")
    def put(params: HookParamsBase, ctx: Context) -> HookResultBase:
        return _pass()

    wire = Wire(provider)
    wire.ready()
    return provider, wire


def _started_since(before: set[threading.Thread]) -> list[threading.Thread]:
    """The threads started since ``before`` that are still alive."""
    return [thread for thread in threading.enumerate() if thread not in before]


def test_closing_a_wire_leaves_none_of_its_threads_running_the_providers_writer_included() -> None:
    before = set(threading.enumerate())
    _, wire = _served()
    assert {thread.name for thread in _started_since(before)} >= {"writer"}
    wire.close()
    assert _started_since(before) == []


class _Stuck:
    """A serving thread that never stops, as after a serve timeout."""

    def join(self, timeout: float | None = None) -> None:
        pass

    def is_alive(self) -> bool:
        return True


def test_a_wire_whose_provider_doesnt_stop_still_closes_its_pipes_and_threads() -> None:
    before = set(threading.enumerate())
    _, wire = _served()
    serving, wire._serving = wire._serving, cast(threading.Thread, _Stuck())
    with pytest.raises(pytest.fail.Exception, match="the provider didn't stop"):
        wire.close()
    wire._serving = serving  # the real loop did stop: the fixture's second close finds nothing left
    assert wire._from.closed and wire._stdin.closed and wire._to.closed
    assert _started_since(before) == []  # the reader and the writer stopped too


class _Closing:
    def __init__(self, fails: bool) -> None:
        self.fails, self.closed = fails, False

    def close(self) -> None:
        self.closed = True
        if self.fails:
            pytest.fail("this wire didn't close")


def test_one_wire_that_fails_to_close_doesnt_stop_the_others_closing() -> None:
    wires = [_Closing(fails=False), _Closing(fails=True), _Closing(fails=False)]
    opened = list(wires)
    assert _close_each(opened) == ["this wire didn't close"]
    assert opened == [] and all(wire.closed for wire in wires)


# FR-056: the provider's side of the protocol, each rule refused by the runtime ----------------------------


def test_a_notification_before_initialized_is_refused(tmp_path: Path) -> None:
    provider, seen = Provider("early", "0"), Recorder()

    @provider.hook("store", "put")
    def put(params: HookParamsBase, ctx: Context) -> HookResultBase:
        seen.attempt(lambda: ctx.log("info", "too early"))
        seen.attempt(lambda: ctx.progress(0.1))
        return _pass()

    wire = Wire(provider)
    wire.ready(initialized=False)
    wire.send(_call(2, tmp_path))
    frames = wire.until_reply(2)
    assert len(seen.raised) == 2
    assert _methods(frames, "$/log") == [] and _methods(frames, "$/progress") == []


def test_progress_about_a_request_that_is_no_longer_in_flight_is_refused(tmp_path: Path) -> None:
    provider, kept = Provider("stale", "0"), []

    @provider.hook("store", "put")
    def put(params: HookParamsBase, ctx: Context) -> HookResultBase:
        kept.append(ctx)
        return _pass()

    wire = Wire(provider)
    wire.ready()
    wire.send(_call(2, tmp_path))
    wire.until_reply(2)
    with pytest.raises(RuleViolation, match="isn't in flight"):
        kept[0].progress(0.5, message="after the reply")
    with pytest.raises(RuleViolation, match="isn't in flight"):
        kept[0].log("info", "after the reply")
    frames = wire.barrier(3)
    assert _methods(frames, "$/progress") == [] and _methods(frames, "$/log") == []


def test_no_progress_follows_the_reply_it_is_about(tmp_path: Path) -> None:
    provider = Provider("race", "0")
    reply_read, after_reply = threading.Event(), threading.Event()
    refused: list[RuleViolation] = []

    @provider.hook("store", "put")
    def put(params: HookParamsBase, ctx: Context) -> HookResultBase:
        def keep_reporting() -> None:
            try:
                while not reply_read.is_set():
                    ctx.progress(message="working")
            except RuleViolation as exc:  # the reply was queued while this thread reported
                refused.append(exc)
            after_reply.set()

        threading.Thread(target=keep_reporting, daemon=True).start()
        return _pass()

    wire = Wire(provider)
    wire.ready()
    wire.send(_call(2, tmp_path))
    wire.until_reply(2)
    reply_read.set()
    assert after_reply.wait(WAIT)
    assert _methods(wire.barrier(3), "$/progress") == []


def test_a_decreasing_progress_fraction_is_refused(tmp_path: Path) -> None:
    provider, seen = Provider("backwards", "0"), Recorder()

    @provider.hook("store", "put")
    def put(params: HookParamsBase, ctx: Context) -> HookResultBase:
        ctx.progress(0.5)
        seen.attempt(lambda: ctx.progress(0.25))
        ctx.progress(0.5)  # equal is not a decrease
        return _pass()

    wire = Wire(provider)
    wire.ready()
    wire.send(_call(2, tmp_path))
    fractions = [f["params"]["fraction"] for f in _methods(wire.until_reply(2), "$/progress")]
    assert fractions == [0.5, 0.5]
    assert [type(exc) for exc in seen.raised] == [RuleViolation]


def test_a_request_gets_exactly_one_answer_when_its_id_arrives_twice(tmp_path: Path) -> None:
    provider, started, release = Provider("once", "0"), threading.Event(), threading.Event()

    @provider.hook("store", "put")
    def put(params: HookParamsBase, ctx: Context) -> HookResultBase:
        started.set()
        release.wait(WAIT)
        return _pass()

    wire = Wire(provider)
    wire.ready()
    wire.send(_call(2, tmp_path))
    assert started.wait(WAIT)
    wire.send(_call(2, tmp_path))
    wire.send({"jsonrpc": "2.0", "id": 2, "method": "shutdown"})
    refusals = wire.until_reply(None) + wire.until_reply(None)
    assert [_code(f) for f in refusals] == ["invalid-request", "invalid-request"]
    release.set()
    frames = wire.until_reply(2) + wire.barrier(3)
    answers = [f for f in refusals + frames if f.get("id") == 2]
    assert len(answers) == 1 and "result" in answers[0]


def test_a_replayed_id_of_a_settled_request_is_refused_and_its_hook_runs_once(tmp_path: Path) -> None:
    provider, runs = Provider("replay", "0"), []

    @provider.hook("store", "put")
    def put(params: HookParamsBase, ctx: Context) -> HookResultBase:
        runs.append(ctx.request_id)
        return _pass()

    wire = Wire(provider)
    wire.ready()
    wire.send(_call(3, tmp_path))
    assert "result" in wire.until_reply(3)[-1]
    wire.send(_call(3, tmp_path))  # the same id, settled
    wire.send(_call(2, tmp_path))  # an id below the highest, never used
    refusals = wire.until_reply(None) + wire.until_reply(None)
    assert [_code(f) for f in refusals] == ["invalid-request", "invalid-request"]
    frames = wire.barrier(4)
    assert [f.get("id") for f in frames] == [4]  # neither was dispatched, so neither has a reply of its own
    assert runs == [3]


@pytest.mark.parametrize("envelope", [{"jsonrpc": "2.0", "id": 2}, {"jsonrpc": "2.0", "id": 2, "error": "x"}])
def test_an_envelope_with_no_method_never_answers_a_settled_request_again(
    envelope: dict[str, Any], tmp_path: Path
) -> None:
    provider = Provider("settled", "0")
    provider.hook("store", "put")(lambda params, ctx: _pass())
    wire = Wire(provider)
    wire.ready()
    wire.send(_call(2, tmp_path))
    assert "result" in wire.until_reply(2)[-1]
    wire.send(envelope)  # it claims no request, so its refusal names none
    frames = wire.barrier(3)
    assert [(f.get("id"), _code(f)) for f in frames] == [(None, "invalid-request"), (3, "method-not-found")]


def test_an_envelope_with_no_method_never_settles_a_pending_shutdown(tmp_path: Path) -> None:
    provider, started, release = Provider("pending", "0"), threading.Event(), threading.Event()

    @provider.hook("store", "put")
    def put(params: HookParamsBase, ctx: Context) -> HookResultBase:
        started.set()
        release.wait(WAIT)  # ignores the cancel, so shutdown stays pending
        return _pass()

    wire = Wire(provider)
    wire.ready()
    wire.send(_call(2, tmp_path))
    assert started.wait(WAIT)
    wire.send({"jsonrpc": "2.0", "id": 3, "method": "shutdown"})
    wire.send({"jsonrpc": "2.0", "id": 3})
    frames = wire.barrier(4)
    assert [(f.get("id"), _code(f)) for f in frames] == [(None, "invalid-request"), (4, "invalid-request")]
    release.set()
    rest = wire.until_reply(3)
    assert [f.get("id") for f in rest] == [2, 3] and rest[-1]["result"] is None


def _context(out_dir: Path) -> Context:
    return Context(
        Request(2, out_dir, frozenset({"artifacts"}), threading.Event()), lambda method, params: None
    )


def _refusal(call: Any) -> BaseException | None:
    """What ``call`` raised, or None when it returned."""
    try:
        call()
    except Exception as exc:
        return exc
    return None


def _write_by_open_out(ctx: Context, name: str, data: bytes = b"x") -> None:
    with ctx.open_out(name) as handle:
        handle.write(data)


def _tree(folder: Path) -> list[str]:
    return sorted(str(path.relative_to(folder)) for path in folder.rglob("*"))


def test_a_link_at_the_leaf_or_on_the_way_is_refused_wherever_it_points(tmp_path: Path) -> None:
    out_dir, outside = tmp_path / "out", tmp_path / "outside.txt"
    out_dir.mkdir()
    (out_dir / "inside.txt").write_bytes(b"kept")
    (out_dir / "escapes").symlink_to(outside)
    (out_dir / "stays").symlink_to(out_dir / "inside.txt")
    (out_dir / "folder").symlink_to(tmp_path)
    ctx = _context(out_dir)
    writes = (
        lambda name: ctx.write_artifact(name, b"x", "text/plain", "report"),
        lambda name: _write_by_open_out(ctx, name),
    )
    for write in writes:
        for name in ("escapes", "stays", "folder/outside.txt"):
            refused = _refusal(lambda write=write, name=name: write(name))
            assert not outside.exists() and (out_dir / "inside.txt").read_bytes() == b"kept"
            assert isinstance(refused, RuleViolation), name
            assert str(tmp_path) not in str(refused)  # the message names the relative name only
    assert (out_dir / "escapes").is_symlink() and (out_dir / "stays").is_symlink()
    assert _tree(out_dir) == ["escapes", "folder", "inside.txt", "stays"]  # no temporary file is left
    _write_by_open_out(ctx, "inside.txt", b"new")  # a plain file under outDir is still writable
    _write_by_open_out(ctx, "made/fresh.txt", b"new")  # and a missing folder is made
    assert (out_dir / "made" / "fresh.txt").read_bytes() == b"new" == (out_dir / "inside.txt").read_bytes()


def test_open_out_refuses_a_file_with_another_name_that_may_lie_outside(tmp_path: Path) -> None:
    out_dir, outside = tmp_path / "out", tmp_path / "outside.txt"
    out_dir.mkdir()
    outside.write_bytes(b"secret")
    (out_dir / "hard.txt").hardlink_to(outside)
    refused = _refusal(lambda: _write_by_open_out(_context(out_dir), "hard.txt"))
    assert outside.read_bytes() == b"secret"  # neither emptied nor written through the second name
    assert isinstance(refused, RuleViolation)


def test_a_folder_on_the_way_that_is_a_link_is_refused_by_every_route(tmp_path: Path) -> None:
    out_dir, outside = tmp_path / "out", tmp_path / "outside"
    out_dir.mkdir()
    outside.mkdir()
    (outside / "read.txt").write_bytes(b"secret")
    (out_dir / "sub").symlink_to(outside, target_is_directory=True)
    ctx = _context(out_dir)
    routes = (
        lambda: ctx.write_artifact("sub/file.txt", b"x", "text/plain", "report"),
        lambda: ctx.artifact("sub/read.txt", "text/plain", "report"),
        lambda: _write_by_open_out(ctx, "sub/file.txt"),
    )
    for route in routes:
        refused = _refusal(route)
        assert _tree(outside) == ["read.txt"]
        assert isinstance(refused, RuleViolation)
        assert str(tmp_path) not in str(refused)


def test_a_folder_swapped_for_a_link_after_the_name_was_checked_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out_dir, outside = tmp_path / "out", tmp_path / "outside"
    (out_dir / "sub").mkdir(parents=True)
    outside.mkdir()
    real_open = os.open

    def swap_then_open(*args: Any, **kwargs: Any) -> int:
        if not (out_dir / "moved").exists():  # once, at the first open after the name was checked
            (out_dir / "sub").rename(out_dir / "moved")
            (out_dir / "sub").symlink_to(outside, target_is_directory=True)
        return real_open(*args, **kwargs)

    monkeypatch.setattr(os, "open", swap_then_open)
    refused = _refusal(lambda: _context(out_dir).write_artifact("sub/file.txt", b"x", "text/plain", "report"))
    monkeypatch.undo()
    assert _tree(outside) == []  # nothing landed outside outDir
    assert isinstance(refused, RuleViolation)


def test_a_leaf_swapped_for_a_link_between_the_walk_and_the_open_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from benchhand_provider import _safe_open

    out_dir, secret = tmp_path / "out", tmp_path / "secret.txt"
    (out_dir / "sub").mkdir(parents=True)
    (out_dir / "sub" / "read.txt").write_bytes(b"inside")
    secret.write_bytes(b"secret")
    real_open_leaf = _safe_open._open_leaf

    def swap_then_open(folder: int, leaf: str, flags: int, mode: int) -> int:
        target = out_dir / "sub" / leaf
        if target.exists() and not target.is_symlink():
            target.unlink()
        if not target.is_symlink():
            target.symlink_to(secret)
        return real_open_leaf(folder, leaf, flags, mode)

    monkeypatch.setattr(_safe_open, "_open_leaf", swap_then_open)
    ctx = _context(out_dir)
    wrote = _refusal(lambda: _write_by_open_out(ctx, "sub/out.txt"))
    read = _refusal(lambda: ctx.artifact("sub/read.txt", "text/plain", "report"))
    monkeypatch.undo()
    assert secret.read_bytes() == b"secret"  # never written through the link
    assert isinstance(wrote, RuleViolation) and isinstance(read, RuleViolation)  # nor read through it


def test_write_artifact_renames_in_its_folder_and_a_failed_write_leaves_no_temporary_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import resource
    import signal

    out_dir, elsewhere = tmp_path / "out", tmp_path / "cwd"
    (out_dir / "sub").mkdir(parents=True)
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    ctx = _context(out_dir)
    artifact = ctx.write_artifact("sub/a.txt", b"first", "text/plain", "report")
    assert (artifact.path, artifact.bytes) == (str(out_dir / "sub" / "a.txt"), 5)
    assert _tree(out_dir) == ["sub", "sub/a.txt"] and _tree(elsewhere) == []
    soft, hard = resource.getrlimit(resource.RLIMIT_FSIZE)
    previous = signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
    resource.setrlimit(resource.RLIMIT_FSIZE, (1024, hard))  # the write past it fails with EFBIG
    try:
        failed = _refusal(lambda: ctx.write_artifact("sub/a.txt", b"y" * 4096, "text/plain", "report"))
    finally:
        resource.setrlimit(resource.RLIMIT_FSIZE, (soft, hard))
        signal.signal(signal.SIGXFSZ, previous)
    assert isinstance(failed, OSError)
    assert _tree(out_dir) == ["sub", "sub/a.txt"]  # no temporary file is left
    assert (out_dir / "sub" / "a.txt").read_bytes() == b"first"


_ROOT_ROUTES: dict[str, Callable[[Context], object]] = {
    "open_out": lambda ctx: _write_by_open_out(ctx, "a.txt"),
    "write_artifact": lambda ctx: ctx.write_artifact("a.txt", b"x", "text/plain", "report"),
    "artifact": lambda ctx: ctx.artifact("a.txt", "text/plain", "report"),
}


def _folder(path: Path, mode: int = 0o700) -> Path:
    path.mkdir(parents=True)
    path.chmod(mode)
    return path


def _root_refusal(out_dir: Path, route: str = "open_out") -> BaseException | None:
    return _refusal(lambda: _ROOT_ROUTES[route](_context(out_dir)))


def _assert_root_refused(refused: BaseException | None, tmp_path: Path) -> None:
    assert isinstance(refused, RuleViolation)
    assert "pass a fresh private outDir" in str(refused)  # the safe next step
    assert str(tmp_path) not in str(refused)  # never the host path


@pytest.mark.parametrize("route", sorted(_ROOT_ROUTES))
def test_an_out_dir_that_is_a_link_is_refused_and_its_target_is_untouched(route: str, tmp_path: Path) -> None:
    target = _folder(tmp_path / "parent" / "private")
    (target / "a.txt").write_bytes(b"kept")
    out_dir = tmp_path / "parent" / "out"
    out_dir.symlink_to(target, target_is_directory=True)
    refused = _root_refusal(out_dir, route)
    assert _tree(target) == ["a.txt"] and (target / "a.txt").read_bytes() == b"kept"
    _assert_root_refused(refused, tmp_path)


def test_an_out_dir_owned_by_another_user_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from benchhand_provider import _safe_open

    out_dir = _folder(tmp_path / "out")

    def foreign(status: os.stat_result) -> tuple[int, int]:
        return os.getuid() + 1, status.st_mode

    # raising=False: a runtime without the seam fails the assertions below, not the patch
    monkeypatch.setattr(_safe_open, "owner_and_mode", foreign, raising=False)
    refused = _root_refusal(out_dir)
    monkeypatch.undo()
    assert _tree(out_dir) == []
    _assert_root_refused(refused, tmp_path)


@pytest.mark.parametrize("mode", [0o770, 0o703])
def test_an_out_dir_its_group_or_others_can_write_is_refused(mode: int, tmp_path: Path) -> None:
    out_dir = _folder(tmp_path / "out", mode)
    refused = _root_refusal(out_dir)
    assert _tree(out_dir) == []
    _assert_root_refused(refused, tmp_path)


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="POSIX ACLs and their mask are Linux's")
def test_an_acl_that_grants_another_user_write_is_refused_through_its_mask(tmp_path: Path) -> None:
    setfacl = shutil.which("setfacl")
    if setfacl is None:
        pytest.skip("setfacl is not installed")
    out_dir = _folder(tmp_path / "out")
    grant = [setfacl, "-m", f"u:{os.getuid() + 1}:rwx", str(out_dir)]
    if subprocess.run(grant, capture_output=True, timeout=WAIT, check=False).returncode != 0:
        pytest.skip("this file system has no POSIX ACLs")
    refused = _root_refusal(out_dir)
    assert _tree(out_dir) == []
    _assert_root_refused(refused, tmp_path)


# Darwin's extended ACLs: the real calls on macOS, and the same check over a stand-in libSystem anywhere -------

_DARWIN_ACL = pytest.mark.skipif(sys.platform != "darwin", reason="Darwin ACL")
_OWNER, _OTHER_USER = "owner", "another user"
"""Who an entry names, resolved to (id, ID_TYPE_UID) by the ``posix_ids`` fixture, not at import: native
Windows has no ``os.getuid`` and must still collect this module (FR-069)."""
_EVERYONE = (12, 1)  # the everyone group, as mbr_uuid_to_id reports it: (id, ID_TYPE_GID)
_Who = tuple[int, int] | str | None


@pytest.fixture
def posix_ids() -> dict[str, tuple[int, int]]:
    """This user's id and another one, for the stand-in libSystem. POSIX only: the check opens by ``dir_fd``."""
    if sys.platform == "win32":
        pytest.skip("the Darwin check needs POSIX ids and dir_fd opens")
    return {_OWNER: (os.getuid(), 0), _OTHER_USER: (os.getuid() + 1, 0)}


class _FakeLibSystem:
    """libSystem's ACL calls over a list of entries, so the Darwin check runs on any platform. An entry is
    ``(tag, perms, who)``; ``who`` is ``(id, id type)``, a name ``ids`` resolves, or None for a qualifier with
    no member. ``faults`` names the calls that fail: ``"acl_valid"`` (with ``EINVAL``), and ``"free acl"``
    or ``"free qualifier"`` for that handle's ``acl_free``. With ``only`` set, only that folder has an ACL."""

    def __init__(
        self,
        entries: list[tuple[int, set[int], _Who]],
        ids: dict[str, tuple[int, int]],
        *,
        lookup: int = 0,
        faults: frozenset[str] = frozenset(),
    ) -> None:
        self.entries, self.ids, self.lookup, self.faults = entries, ids, lookup, faults
        self.only: Path | None = None
        self.made: list[int] = []
        self.freed: list[int] = []
        self.validated: list[int] = []
        self._at = -1

    def acl_get_fd_np(self, fd: int, kind: int) -> int | None:
        if self.only is not None and os.fstat(fd).st_ino != self.only.stat().st_ino:
            ctypes.set_errno(errno.ENOENT)  # this folder has no ACL
            return None
        if self.lookup:
            ctypes.set_errno(self.lookup)
            return None
        self.made.append(1000)
        return 1000

    def acl_valid(self, acl: int) -> int:
        self.validated.append(acl)
        if "acl_valid" in self.faults:
            ctypes.set_errno(errno.EINVAL)
            return -1
        return 0

    def acl_get_entry(self, acl: int, which: int, out: Any) -> int:
        self._at = 0 if which == 0 else self._at + 1
        if self._at >= len(self.entries):
            ctypes.set_errno(errno.EINVAL)  # the end of the list, and what an invalid ACL answers too
            return -1
        out[0] = 2000 + self._at
        return 0

    def _entry(self, handle: int) -> tuple[int, set[int], _Who]:
        return self.entries[handle % 1000]

    def acl_get_tag_type(self, entry: int, out: Any) -> int:
        out[0] = self._entry(entry)[0]
        return 0

    def acl_get_permset(self, entry: int, out: Any) -> int:
        out[0] = entry
        return 0

    def acl_get_perm_np(self, permset: int, perm: int) -> int:
        return int(perm in self._entry(permset)[1])

    def acl_get_qualifier(self, entry: int) -> int:
        self.made.append(entry + 1000)
        return entry + 1000

    def mbr_uuid_to_id(self, qualifier: int, ident: Any, kind: Any) -> int:
        who = self._entry(qualifier)[2]
        if who is None:
            return errno.ENOENT
        ident[0], kind[0] = self.ids[who] if isinstance(who, str) else who
        return 0

    def acl_free(self, handle: int) -> int:
        self.freed.append(handle)
        return -1 if ("free acl" if handle == 1000 else "free qualifier") in self.faults else 0


_ALLOW, _DENY, _WRITE, _READ, _CHOWN = 1, 2, 1 << 2, 1 << 1, 1 << 13
_ACL_CASES: dict[str, tuple[list[tuple[int, set[int], _Who]], bool]] = {
    "everyone may write": ([(_ALLOW, {_WRITE}, _EVERYONE)], True),
    "another user may change the owner": ([(_ALLOW, {_READ, _CHOWN}, _OTHER_USER)], True),
    "a member that can't be resolved may write": ([(_ALLOW, {_WRITE}, None)], True),
    "a later entry grants write": ([(_ALLOW, {_READ}, _EVERYONE), (_ALLOW, {_WRITE}, _EVERYONE)], True),
    "no entries": ([], False),
    "only the owner may write": ([(_ALLOW, {_WRITE}, _OWNER)], False),
    "another user is denied write": ([(_DENY, {_WRITE}, _OTHER_USER)], False),
    "everyone may only read": ([(_ALLOW, {_READ}, _EVERYONE)], False),
}


def _assert_acl_refused(refused: BaseException | None, tmp_path: Path) -> None:
    _assert_root_refused(refused, tmp_path)
    assert "chmod -N" in str(refused)  # the next step that removes an extended ACL
    assert "failed" not in str(refused) and "Errno" not in str(refused)  # never the OS error text


def _darwin_check_with(
    library: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[Path, BaseException | None]:
    """One write under a fresh outDir, with the platform taken as Darwin and, unless ``library`` is None, the
    ACL calls taken from ``library()``."""
    from benchhand_provider import _safe_open

    out_dir = _folder(tmp_path / "out")
    monkeypatch.setattr(sys, "platform", "darwin")
    if library is not None:
        # raising=False: a runtime without the loader fails the assertions below, not the patch
        monkeypatch.setattr(_safe_open, "_acl_library", library, raising=False)
    refused = _root_refusal(out_dir)
    monkeypatch.undo()
    return out_dir, refused


def _assert_freed_once(library: _FakeLibSystem) -> None:
    """Every ACL and qualifier the check got had exactly one ``acl_free`` attempt."""
    assert len(library.made) >= 1 and sorted(library.freed) == sorted(library.made)


@pytest.mark.parametrize("case", sorted(_ACL_CASES))
def test_an_acl_that_lets_anyone_but_the_owner_write_is_refused_on_darwin(
    case: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, posix_ids: dict[str, tuple[int, int]]
) -> None:
    entries, refuses = _ACL_CASES[case]
    library = _FakeLibSystem(entries, posix_ids)
    out_dir, refused = _darwin_check_with(lambda: library, tmp_path, monkeypatch)
    if refuses:
        assert _tree(out_dir) == []
        _assert_acl_refused(refused, tmp_path)
    else:
        assert refused is None and _tree(out_dir) == ["a.txt"]
    _assert_freed_once(library)


@pytest.mark.parametrize("entries", [[], [(_ALLOW, {_READ}, _EVERYONE)]], ids=["no entries", "a read entry"])
def test_an_acl_that_acl_valid_rejects_is_refused_even_when_its_walk_would_pass(
    entries: list[tuple[int, set[int], _Who]],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    posix_ids: dict[str, tuple[int, int]],
) -> None:
    """An invalid ACL answers ``EINVAL`` from ``acl_get_entry``, the same as the end of the list: with no
    entries this is an invalid handle that walks nothing."""
    library = _FakeLibSystem(entries, posix_ids, faults=frozenset({"acl_valid"}))
    out_dir, refused = _darwin_check_with(lambda: library, tmp_path, monkeypatch)
    assert _tree(out_dir) == []
    _assert_acl_refused(refused, tmp_path)
    assert library.validated == [
        1000
    ]  # the first ACL (the parent's) refused, before any walk    _assert_freed_once(library)


def test_einval_after_a_valid_acl_ends_the_walk_and_the_write_goes_ahead(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, posix_ids: dict[str, tuple[int, int]]
) -> None:
    library = _FakeLibSystem([(_ALLOW, {_READ}, _EVERYONE), (_DENY, {_WRITE}, _OTHER_USER)], posix_ids)
    out_dir, refused = _darwin_check_with(lambda: library, tmp_path, monkeypatch)
    assert refused is None and _tree(out_dir) == ["a.txt"]
    assert library.validated == [1000, 1000]  # the parent's ACL and outDir's, each before its walk
    assert library._at == 2  # both entries walked, then EINVAL ended it
    _assert_freed_once(library)


@pytest.mark.parametrize("handle", ["acl", "qualifier"])
def test_an_acl_free_that_fails_refuses_after_one_attempt(
    handle: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, posix_ids: dict[str, tuple[int, int]]
) -> None:
    """The ACL passes the walk (only its owner may write), so only the failed free refuses."""
    library = _FakeLibSystem([(_ALLOW, {_WRITE}, _OWNER)], posix_ids, faults=frozenset({f"free {handle}"}))
    out_dir, refused = _darwin_check_with(lambda: library, tmp_path, monkeypatch)
    assert _tree(out_dir) == []
    _assert_acl_refused(refused, tmp_path)
    _assert_freed_once(library)
    assert len(library.freed) == len(set(library.freed))  # no retry


def test_a_failed_free_does_not_replace_the_grant_refusal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, posix_ids: dict[str, tuple[int, int]]
) -> None:
    fails = frozenset({"free acl", "free qualifier"})
    library = _FakeLibSystem([(_ALLOW, {_WRITE}, _OTHER_USER)], posix_ids, faults=fails)
    _, refused = _darwin_check_with(lambda: library, tmp_path, monkeypatch)
    _assert_acl_refused(refused, tmp_path)
    assert "lets someone other than its owner write" in str(refused)
    _assert_freed_once(library)


class _Symbol:
    """One resolved C function: a stand-in call that takes the ``argtypes`` and ``restype`` the loader sets."""

    def __init__(self, call: Callable[..., Any]) -> None:
        self.call, self.argtypes, self.restype = call, None, None

    def __call__(self, *args: Any) -> Any:
        return self.call(*args)


class _LoadedLibSystem:
    """What ``ctypes.CDLL`` gives for libSystem: each of the stand-in's calls, except ``missing``, which
    doesn't resolve."""

    def __init__(self, library: _FakeLibSystem, missing: str | None) -> None:
        self._library, self._missing = library, missing

    def __getattr__(self, name: str) -> _Symbol:
        if name == self._missing or name.startswith("_"):
            raise AttributeError(name)
        return _Symbol(getattr(self._library, name))


@pytest.mark.parametrize("missing", ["acl_valid", None], ids=["acl_valid unresolved", "every call resolved"])
def test_an_acl_valid_that_cant_be_resolved_refuses_and_is_never_skipped(
    missing: str | None,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    posix_ids: dict[str, tuple[int, int]],
) -> None:
    """The real loader over a libSystem whose other calls all work and whose ACL would pass the walk."""
    from benchhand_provider import _safe_open

    library = _FakeLibSystem([], posix_ids)
    loader = cast(Any, _safe_open._acl_library)
    loader.cache_clear()
    monkeypatch.setattr(ctypes, "CDLL", lambda *_, **__: _LoadedLibSystem(library, missing))
    try:
        out_dir, refused = _darwin_check_with(None, tmp_path, monkeypatch)
    finally:
        loader.cache_clear()
    if missing is None:
        assert refused is None and _tree(out_dir) == ["a.txt"] and library.validated == [1000, 1000]
    else:
        assert _tree(out_dir) == []
        _assert_acl_refused(refused, tmp_path)


@pytest.mark.parametrize("folder", ["outDir", "its non-sticky parent"])
def test_an_acl_on_the_out_dir_or_on_its_non_sticky_parent_alone_is_refused(
    folder: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, posix_ids: dict[str, tuple[int, int]]
) -> None:
    holder = tmp_path / "out" if folder == "outDir" else tmp_path
    library = _FakeLibSystem([(_ALLOW, {_WRITE}, _EVERYONE)], posix_ids)
    library.only = holder
    out_dir, refused = _darwin_check_with(lambda: library, tmp_path, monkeypatch)
    assert _tree(out_dir) == []
    _assert_acl_refused(refused, tmp_path)


@pytest.mark.parametrize("lookup", [errno.ENOENT, errno.EACCES, errno.ENOMEM])
def test_an_acl_lookup_that_fails_refuses_except_where_there_is_no_acl(
    lookup: int, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, posix_ids: dict[str, tuple[int, int]]
) -> None:
    library = _FakeLibSystem([], posix_ids, lookup=lookup)
    out_dir, refused = _darwin_check_with(lambda: library, tmp_path, monkeypatch)
    if lookup == errno.ENOENT:  # no extended ACL
        assert refused is None
    else:
        _assert_acl_refused(refused, tmp_path)


@pytest.mark.parametrize("failure", [OSError("no libSystem"), AttributeError("no acl_get_fd_np")])
def test_an_acl_library_that_cant_load_refuses_and_leaves_a_retry_working(
    failure: Exception, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unloadable() -> Any:
        raise failure

    out_dir, refused = _darwin_check_with(unloadable, tmp_path, monkeypatch)
    assert _tree(out_dir) == []
    _assert_root_refused(refused, tmp_path)
    assert _root_refusal(out_dir) is None  # with the library back, the same outDir works


@contextlib.contextmanager
def _granting(folder: Path, who: str) -> Iterator[None]:
    """``folder`` with an extended ACL entry that lets ``who`` write, removed again on exit."""
    grant = ["chmod", "+a", f"{who} allow write", str(folder)]
    subprocess.run(grant, check=True, capture_output=True, timeout=WAIT)
    try:
        yield
    finally:
        subprocess.run(["chmod", "-N", str(folder)], check=False, capture_output=True, timeout=WAIT)


@_DARWIN_ACL
def test_darwin_an_out_dir_whose_acl_lets_everyone_write_is_refused(tmp_path: Path) -> None:
    out_dir = _folder(tmp_path / "out")
    with _granting(out_dir, "everyone"):
        refused = _root_refusal(out_dir)
        assert _tree(out_dir) == []
    _assert_root_refused(refused, tmp_path)


@_DARWIN_ACL
def test_darwin_an_out_dir_in_a_non_sticky_parent_whose_acl_lets_everyone_write_is_refused(
    tmp_path: Path,
) -> None:
    parent = _folder(tmp_path / "parent")
    out_dir = _folder(parent / "out")
    with _granting(parent, "everyone"):
        refused = _root_refusal(out_dir)
        assert _tree(out_dir) == []
    _assert_root_refused(refused, tmp_path)


@_DARWIN_ACL
def test_darwin_an_acl_that_lets_only_the_owner_write_passes(tmp_path: Path) -> None:
    import pwd

    out_dir = _folder(tmp_path / "out")
    with _granting(out_dir, f"user:{pwd.getpwuid(os.getuid()).pw_name}"):
        assert _root_refusal(out_dir) is None
    assert _tree(out_dir) == ["a.txt"]


@_DARWIN_ACL
def test_darwin_a_stock_mkdtemp_out_dir_passes() -> None:
    out_dir = Path(tempfile.mkdtemp())
    try:
        _write_by_open_out(_context(out_dir), "a.txt", b"new")
        assert (out_dir / "a.txt").read_bytes() == b"new"
    finally:
        shutil.rmtree(out_dir)


def test_an_out_dir_whose_parent_others_can_write_and_is_not_sticky_is_refused(tmp_path: Path) -> None:
    shared = _folder(tmp_path / "shared", 0o770)
    refused = _root_refusal(_folder(shared / "out"))
    assert _tree(shared) == ["out"]
    _assert_root_refused(refused, tmp_path)


def test_a_private_out_dir_in_a_sticky_world_writable_parent_works_as_under_tmp(tmp_path: Path) -> None:
    out_dir = _folder(_folder(tmp_path / "tmp", 0o1777) / "out")
    _write_by_open_out(_context(out_dir), "a.txt", b"new")
    assert (out_dir / "a.txt").read_bytes() == b"new"


def test_an_out_dir_reached_through_a_system_link_above_it_still_works(tmp_path: Path) -> None:
    private = _folder(tmp_path / "private")  # macOS: /tmp -> /private/tmp, /var -> /private/var
    _folder(private / "tmp", 0o1777)
    _folder(private / "var" / "folders")
    for name in ("tmp", "var"):
        (tmp_path / name).symlink_to(private / name, target_is_directory=True)
    for out_dir in (tmp_path / "tmp" / "out", tmp_path / "var" / "folders" / "out"):
        ctx = _context(_folder(out_dir))
        _write_by_open_out(ctx, "a.txt", b"new")
        ctx.write_artifact("b.txt", b"art", "text/plain", "report")
        assert ctx.artifact("a.txt", "text/plain", "report").bytes == 3
        assert _tree(out_dir) == ["a.txt", "b.txt"] and (out_dir / "b.txt").read_bytes() == b"art"


@pytest.mark.parametrize("name", ["../escape.txt", "a//b.txt", "a/", "", "./a.txt", "/abs.txt"])
def test_a_name_that_isnt_plain_is_refused_before_any_open(
    name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    ctx, opened = _context(out_dir), []
    real_open = os.open
    monkeypatch.setattr(os, "open", lambda *args, **kwargs: opened.append(args) or real_open(*args, **kwargs))
    absolute = name.replace("/abs.txt", str(tmp_path / "abs.txt"))
    refusals = [
        _refusal(lambda: ctx.out_path(absolute)),
        _refusal(lambda: _write_by_open_out(ctx, absolute)),
        _refusal(lambda: ctx.write_artifact(absolute, b"x", "text/plain", "report")),
    ]
    monkeypatch.undo()
    assert opened == [] and _tree(tmp_path) == ["out"]
    assert not any(str(tmp_path) in str(refused) for refused in refusals)  # the relative name only
    assert all(isinstance(refused, RuleViolation) for refused in refusals)


def test_the_opener_refuses_native_windows_and_names_the_container(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = _context(tmp_path)
    monkeypatch.setattr(sys, "platform", "win32")
    refused = _refusal(lambda: ctx.write_artifact("a.txt", b"x", "text/plain", "report"))
    monkeypatch.undo()
    assert _tree(tmp_path) == []
    assert isinstance(refused, RuleViolation) and "benchhand mcp --container" in str(refused)


def test_the_opener_imports_without_the_posix_flags_and_refuses_native_windows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import importlib
    import types

    import benchhand_provider

    stub = types.ModuleType("os")  # native Windows' os: no O_DIRECTORY, no O_NOFOLLOW
    stub.__dict__.update({k: v for k, v in vars(os).items() if k not in ("O_DIRECTORY", "O_NOFOLLOW")})
    monkeypatch.setitem(sys.modules, "os", stub)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.delitem(sys.modules, "benchhand_provider._safe_open")
    monkeypatch.setattr(benchhand_provider, "_safe_open", None, raising=False)  # restored on undo
    try:
        fresh = importlib.import_module("benchhand_provider._safe_open")
        refusals = [_refusal(lambda: fresh.opened_dir(tmp_path).__enter__())]
        refusals.append(_refusal(lambda: fresh.parent_of(3, "a.txt", create=True).__enter__()))
        assert fresh.os is stub
    finally:
        monkeypatch.undo()
    assert _tree(tmp_path) == []
    assert all(isinstance(r, RuleViolation) and "benchhand mcp --container" in str(r) for r in refusals)


def test_a_write_outside_out_dir_is_refused(tmp_path: Path) -> None:
    provider, seen = Provider("escape", "0"), Recorder()
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    @provider.hook("store", "put")
    def put(params: HookParamsBase, ctx: Context) -> HookResultBase:
        seen.attempt(lambda: ctx.write_artifact("../escape.txt", b"x", "text/plain", "report"))
        seen.attempt(lambda: ctx.artifact(tmp_path / "elsewhere.txt", "text/plain", "report"))
        return _pass()

    @provider.hook("store", "get")
    def get(params: HookParamsBase, ctx: Context) -> HookResultBase:
        outside = tmp_path / "outside.txt"
        outside.write_bytes(b"x")
        artifact = Artifact.model_validate(
            {
                "path": str(outside),
                "mediaType": "text/plain",
                "role": "report",
                "bytes": 1,
                "sha256": "0" * 64,
            }
        )
        return HookResultBase(coverage=Coverage.model_validate({"status": "pass"}), artifacts=[artifact])

    wire = Wire(provider)
    wire.ready()
    wire.send(_call(2, out_dir))
    assert "result" in wire.until_reply(2)[-1]
    assert [type(exc) for exc in seen.raised] == [RuleViolation, RuleViolation]
    assert not (tmp_path / "escape.txt").exists()
    wire.send(_call(3, out_dir, "store/get"))
    assert _code(wire.until_reply(3)[-1]) == "internal-error"


def test_request_cancelled_follows_the_hooks_that_stopped_and_shutdown_waits_for_them(tmp_path: Path) -> None:
    started = threading.Barrier(3)
    provider = Provider("shutdown", "0", ProviderOptions(max_in_flight=2))

    @provider.hook("store", "put")
    def put(params: HookParamsBase, ctx: Context) -> HookResultBase:
        started.wait(WAIT)
        ctx.wait_cancelled(WAIT)
        ctx.raise_if_cancelled()
        return _pass()

    wire = Wire(provider)
    wire.ready()
    wire.send(_call(2, tmp_path / "a"))
    wire.send(_call(3, tmp_path / "b"))
    started.wait(WAIT)
    wire.send({"jsonrpc": "2.0", "id": 4, "method": "shutdown"})
    replies = [(f["id"], _code(f)) for f in wire.until_reply(4)]
    assert sorted(replies[:2]) == [(2, "request-cancelled"), (3, "request-cancelled")]
    assert replies[2:] == [(4, None)]


def test_a_hook_that_ignores_a_cancel_stays_pending_until_it_stops(tmp_path: Path) -> None:
    provider, started, release = Provider("stubborn", "0"), threading.Event(), threading.Event()

    @provider.hook("store", "put")
    def put(params: HookParamsBase, ctx: Context) -> HookResultBase:
        started.set()
        release.wait(WAIT)
        if ctx.cancelled:
            raise RequestCancelled()
        return _pass()

    wire = Wire(provider)
    wire.ready()
    wire.send(_call(2, tmp_path))
    assert started.wait(WAIT)
    wire.send({"jsonrpc": "2.0", "method": "$/cancelRequest", "params": {"id": 2}})
    assert [f.get("id") for f in wire.barrier(3)] == [3]  # no answer yet: the hook hasn't stopped
    release.set()
    assert _code(wire.until_reply(2)[-1]) == "request-cancelled"


# FR-009: what the runtime receives ---------------------------------------------------------------------


def test_a_receiver_drops_undefined_properties_and_never_coerces_the_rest() -> None:
    message = _initialize(**{"x-unknown": True})["params"]
    value, found = contract.receive("InitializeParams", message)
    assert found == [] and "x-unknown" not in value
    assert "x-unknown" in message  # the caller's value is left as it was

    wrong = _initialize()["params"]
    wrong["protocolVersion"] = "1"
    value, found = contract.receive("InitializeParams", wrong)
    assert value["protocolVersion"] == "1"
    assert found and found[0].schema_path.startswith(contract.PROTOCOL_SCHEMA_ID)


def test_invalid_params_are_answered_with_their_schema_path(tmp_path: Path) -> None:
    provider = Provider("strict", "0")
    provider.hook("store", "put")(lambda params, ctx: _pass())
    wire = Wire(provider)
    wire.ready()
    bad = _call(2, tmp_path)
    bad["params"]["outDir"] = "relative"
    wire.send(bad)
    reply = wire.until_reply(2)[-1]
    assert _code(reply) == "invalid-params"
    assert reply["error"]["data"]["detail"]["schemaPath"].startswith(contract.PROTOCOL_SCHEMA_ID)


# Process rules ------------------------------------------------------------------------------------------


class Process:
    """The fixture provider as a real process. Every read has a deadline: a reader thread collects frames,
    and a read waits on that queue with a timeout, so a provider that stops answering fails the test."""

    def __init__(self, mode: str, *, reading: bool = True) -> None:
        self.popen = subprocess.Popen(
            [sys.executable, str(FIXTURE), mode],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        assert self.popen.stdin is not None and self.popen.stdout is not None
        self.stdin = self.popen.stdin
        self._frames: queue.Queue[dict[str, Any] | BaseException | None] = queue.Queue()
        self._reader = threading.Thread(target=self._read, args=(self.popen.stdout,), daemon=True)
        if reading:  # a host that never reads standard output starts none
            self._reader.start()
        else:
            self._frames.put(None)

    def _read(self, stream: IO[bytes]) -> None:
        try:
            while (body := framing.read_frame(stream, lambda: framing.DEFAULT_MAX_MESSAGE_BYTES)) is not None:
                self._frames.put(framing.loads_strict(body))
        except Exception as exc:  # bytes that are no frame: kept for the test to see
            self._frames.put(exc)
        self._frames.put(None)

    def send(self, *messages: dict[str, Any]) -> None:
        self.stdin.write(b"".join(_frame(m) for m in messages))
        self.stdin.flush()

    def reply(self) -> dict[str, Any]:
        try:
            item = self._frames.get(timeout=WAIT)
        except queue.Empty:
            pytest.fail(f"no frame from the provider within {WAIT} s")
        assert isinstance(item, dict), f"expected a frame, got {item!r}"
        return item

    def finish(self) -> tuple[list[Any], bytes]:
        """Close standard input, wait for the exit, and return what followed the frames read so far on
        standard output (frames, or what wasn't one), and standard error."""
        if not self.stdin.closed:
            self.stdin.close()
        self.popen.wait(timeout=WAIT)
        if self._reader.is_alive():
            self._reader.join(timeout=WAIT)
        rest = []
        while (item := self._frames.get(timeout=WAIT)) is not None:
            rest.append(item)
        assert self.popen.stderr is not None
        return rest, self.popen.stderr.read()


def _stderr_lines(process: Process) -> queue.Queue[bytes]:
    """The provider's standard error, line by line; ``b""`` once it closes."""
    stderr = process.popen.stderr
    assert stderr is not None
    lines: queue.Queue[bytes] = queue.Queue()

    def drain() -> None:
        for line in iter(stderr.readline, b""):
            lines.put(line)
        lines.put(b"")

    threading.Thread(target=drain, daemon=True).start()
    return lines


def _wait_for_line(lines: queue.Queue[bytes], marker: bytes) -> None:
    while True:
        line = lines.get(timeout=WAIT)
        assert line, f"the provider exited before it wrote {marker!r}"
        if marker in line:
            return


def test_a_provider_exits_within_a_second_once_its_standard_input_closes() -> None:
    process = Process("probe")
    try:
        process.send(_initialize())
        assert process.reply()["id"] == 1  # the provider is serving
        process.stdin.close()
        assert process.popen.wait(timeout=1.0) == 1  # behaves as if it got exit without shutdown
    finally:
        process.popen.kill()
        process.finish()


def test_end_of_input_exits_within_a_second_while_a_hook_is_blocked(tmp_path: Path) -> None:
    process = Process("blocks")
    lines = _stderr_lines(process)
    try:
        process.send(_initialize(), INITIALIZED, _cli(2, tmp_path, "probe", []))
        assert process.reply()["id"] == 1
        _wait_for_line(lines, b"entered")  # the hook is pending and will never return
        process.stdin.close()
        assert process.popen.wait(timeout=1.0) == 1  # FR-022
    finally:
        process.popen.kill()


def test_end_of_input_exits_although_the_writer_is_blocked_on_a_host_that_stopped_reading(
    tmp_path: Path,
) -> None:
    process = Process("floods", reading=False)
    lines = _stderr_lines(process)
    try:
        process.send(_initialize(), INITIALIZED, _cli(2, tmp_path, "probe", []))
        # The host reads nothing, so the writer blocks long before the hook is done queuing.
        _wait_for_line(lines, b"flooding")
        process.stdin.close()
        assert process.popen.wait(timeout=1.0) == 1
    finally:
        process.popen.kill()


def test_a_failed_initialize_never_lets_a_hook_run(tmp_path: Path) -> None:
    process = Process("huge-init")
    try:
        process.send(_initialize(), INITIALIZED, _cli(2, tmp_path, "probe", []))
        assert _code(process.reply()) == "message-too-large"
        reply = process.reply()
        assert reply["id"] == 2 and _code(reply) == "not-initialized"
    finally:
        process.finish()


def test_a_cli_run_handler_receives_the_command_and_its_args(tmp_path: Path) -> None:
    process = Process("probe")
    try:
        process.send(_initialize(), INITIALIZED, _cli(2, tmp_path, "probe", ["--verbose", "two words"]))
        assert process.reply()["id"] == 1
        reply = process.reply()
        assert reply["id"] == 2 and reply["result"]["coverage"]["reason"] == "probe --verbose two words"
        process.send(_cli(3, tmp_path, "missing", []))
        assert _code(process.reply()) == "invalid-params"
    finally:
        process.finish()


def test_stray_output_after_the_guard_never_reaches_the_frame_stream(tmp_path: Path) -> None:
    process = Process("stray")
    process.send(
        _initialize(),
        INITIALIZED,
        _cli(2, tmp_path, "probe", []),
        {"jsonrpc": "2.0", "id": 3, "method": "shutdown"},
    )
    replies = [process.reply() for _ in range(3)]
    process.send({"jsonrpc": "2.0", "method": "exit"})
    out, err = process.finish()
    assert [r["id"] for r in replies] == [1, 2, 3]
    assert out == []  # nothing after the frames: every byte on stdout was a frame
    assert b"stray output at import time" in err and b"stray output from a hook" in err
    assert process.popen.returncode == 0


def test_the_runtime_refuses_to_start_on_native_windows() -> None:
    process = Process("windows")
    out, err = process.finish()
    assert process.popen.returncode != 0
    assert b"benchhand mcp --container" in err
    assert out == []


# The package ---------------------------------------------------------------------------------------------


def test_the_framing_and_the_validator_load_without_the_rest_of_the_runtime() -> None:
    loaded = "import sys, benchhand_provider.framing, benchhand_provider.contract; print(*sys.modules, sep=chr(10))"
    result = subprocess.run(
        [sys.executable, "-c", loaded], capture_output=True, text=True, check=True, timeout=WAIT
    )
    modules = set(result.stdout.splitlines())
    assert {"benchhand_provider.framing", "benchhand_provider.contract"} <= modules
    rest = {f"benchhand_provider.{name}" for name in ("provider", "context", "errors", "cli")}
    assert modules.isdisjoint(rest)


def test_the_only_runtime_dependency_is_benchhand_contracts() -> None:
    project = tomllib.loads((PACKAGE / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert project["dependencies"] == ["benchhand-contracts"]
    assert project["requires-python"] == ">=3.11"


def test_the_rust_echo_provider_is_not_merged() -> None:
    assert (REPO / "packages" / "benchhand-provider").is_dir()
    assert not (REPO / "research" / "rust-echo-provider").exists()
