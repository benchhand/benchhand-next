"""The runtime's ordering guarantees, driven in-process over pipes and synchronised with events, not sleeps."""

from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest
from benchhand_provider import (
    Context,
    Coverage,
    HookParamsBase,
    HookResultBase,
    Provider,
    RequestCancelled,
    framing,
)

WAIT = 10.0
FAULTY = Path(__file__).parent / "fixtures" / "faulty_provider.py"


def _initialize(request_id: int = 1) -> dict[str, Any]:
    params = {
        "protocolVersion": 1,
        "host": {"name": "benchhand", "version": "0"},
        "capabilities": {"hooks": ["cli"], "features": ["progress", "cancel"]},
        "limits": {},
    }
    return {"jsonrpc": "2.0", "id": request_id, "method": "initialize", "params": params}


def _call(request_id: int, out_dir: Path) -> dict[str, Any]:
    params = {"projectRoot": str(out_dir.parent), "outDir": str(out_dir), "input": {}}
    return {"jsonrpc": "2.0", "id": request_id, "method": "cli/run", "params": params}


class Wire:
    """A provider served on pipes in this process, with every frame it writes collected in order."""

    def __init__(self, provider: Provider) -> None:
        in_read, in_write = os.pipe()
        out_read, out_write = os.pipe()
        self._to = os.fdopen(in_write, "wb", buffering=0)
        self.frames: queue.Queue[dict[str, Any]] = queue.Queue()
        stdin, stdout = os.fdopen(in_read, "rb"), os.fdopen(out_write, "wb", buffering=0)
        threading.Thread(target=provider.serve, args=(stdin, stdout), daemon=True).start()
        threading.Thread(target=self._read, args=(os.fdopen(out_read, "rb"),), daemon=True).start()

    def _read(self, stream: Any) -> None:
        while (body := framing.read_frame(stream, lambda: framing.DEFAULT_MAX_MESSAGE_BYTES)) is not None:
            self.frames.put(framing.loads_strict(body))

    def send(self, message: dict[str, Any]) -> None:
        self._to.write(framing.encode_frame(framing.dumps(message)))

    def until_reply(self, request_id: int) -> list[dict[str, Any]]:
        """Every frame up to and including the reply to ``request_id``."""
        seen = []
        while True:
            frame = self.frames.get(timeout=WAIT)
            seen.append(frame)
            if frame.get("id") == request_id and "method" not in frame:
                return seen

    def ready(self) -> None:
        self.send(_initialize())
        self.until_reply(1)
        self.send({"jsonrpc": "2.0", "method": "initialized"})


def _pass() -> HookResultBase:
    return HookResultBase(coverage=Coverage.model_validate({"status": "pass"}), artifacts=[])


def test_no_progress_follows_the_reply_it_is_about(tmp_path: Path) -> None:
    provider = Provider("race", "0")
    reply_read, after_reply = threading.Event(), threading.Event()

    @provider.hook("cli", "run")
    def run(params: HookParamsBase, ctx: Context) -> HookResultBase:
        def keep_reporting() -> None:
            while not reply_read.is_set():
                ctx.progress(message="working")
            ctx.progress(message="after the reply")  # certainly after the reply was on the wire
            after_reply.set()

        threading.Thread(target=keep_reporting, daemon=True).start()
        return _pass()

    wire = Wire(provider)
    wire.ready()
    wire.send(_call(2, tmp_path))
    wire.until_reply(2)
    reply_read.set()
    assert after_reply.wait(WAIT)
    wire.send({"jsonrpc": "2.0", "id": 3, "method": "x-test/unknown"})
    assert [f for f in wire.until_reply(3) if f.get("method") == "$/progress"] == []


def _blocking_provider(
    started: threading.Barrier, release: threading.Event | None, seconds: float
) -> Provider:
    """Two hooks in flight: they stop on a cancel, or with ``release`` given, only when it is set."""
    provider = Provider("shutdown", "0", max_in_flight=2, shutdown_answer_seconds=seconds)

    @provider.hook("cli", "run")
    def run(params: HookParamsBase, ctx: Context) -> HookResultBase:
        started.wait(WAIT)
        if release is None:
            ctx.wait_cancelled(WAIT)
            raise RequestCancelled()
        release.wait(WAIT)
        return _pass()

    return provider


def _two_in_flight(wire: Wire, started: threading.Barrier, tmp_path: Path) -> None:
    wire.ready()
    wire.send(_call(2, tmp_path / "a"))
    wire.send(_call(3, tmp_path / "b"))
    started.wait(WAIT)


def test_shutdown_answers_after_the_replies_of_the_hooks_it_stopped(tmp_path: Path) -> None:
    started = threading.Barrier(3)
    wire = Wire(_blocking_provider(started, None, WAIT))
    _two_in_flight(wire, started, tmp_path)
    wire.send({"jsonrpc": "2.0", "id": 4, "method": "shutdown"})
    replies = [(f["id"], f.get("error", {}).get("data", {}).get("code")) for f in wire.until_reply(4)]
    assert sorted(replies[:2]) == [(2, "request-cancelled"), (3, "request-cancelled")]
    assert replies[2:] == [(4, None)]


def test_shutdown_abandons_hooks_that_ignore_the_cancel_by_one_shared_deadline(tmp_path: Path) -> None:
    started, release = threading.Barrier(3), threading.Event()
    seconds = 1.0
    wire = Wire(_blocking_provider(started, release, seconds))
    _two_in_flight(wire, started, tmp_path)
    begun = time.monotonic()
    wire.send({"jsonrpc": "2.0", "id": 4, "method": "shutdown"})
    assert [f["id"] for f in wire.until_reply(4)] == [4]
    assert time.monotonic() - begun < 2 * seconds  # one deadline for both calls, not one each
    release.set()
    for thread in threading.enumerate():
        if thread.name in ("hook-2", "hook-3"):
            thread.join(WAIT)
    # Any reply to an abandoned call would be queued before this one; there is none.
    wire.send({"jsonrpc": "2.0", "id": 5, "method": "x-test/late"})
    assert [f["id"] for f in wire.until_reply(5)] == [5]


def test_an_artifact_replaces_a_symlink_at_its_name_instead_of_writing_through_it(tmp_path: Path) -> None:
    outside = tmp_path / "outside.txt"
    outside.write_text("keep", encoding="utf-8")
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    (out_dir / "a.json").symlink_to(outside)
    ctx = Context(1, out_dir, frozenset({"artifacts"}), threading.Event(), lambda method, params: None)
    artifact = ctx.write_artifact("a.json", b"new", "application/json", "report")
    assert outside.read_text(encoding="utf-8") == "keep"
    assert not (out_dir / "a.json").is_symlink()
    assert (artifact.path, artifact.bytes) == (str(out_dir / "a.json"), 3)
    with pytest.raises(ValueError, match="not a plain path"):
        ctx.out_path("../escape.txt")


def test_an_artifact_needs_the_artifacts_feature(tmp_path: Path) -> None:
    ctx = Context(1, tmp_path, frozenset(), threading.Event(), lambda method, params: None)
    with pytest.raises(RuntimeError, match="artifacts feature"):
        ctx.write_artifact("a.json", b"{}", "application/json", "report")


def test_end_of_input_exits_although_the_writer_is_blocked_on_a_host_that_stopped_reading(
    tmp_path: Path,
) -> None:
    process = subprocess.Popen(
        [sys.executable, str(FAULTY), "floods"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert process.stdin is not None and process.stderr is not None
    messages = [_initialize(), {"jsonrpc": "2.0", "method": "initialized"}, _call(2, tmp_path)]
    process.stdin.write(b"".join(framing.encode_frame(framing.dumps(m)) for m in messages))
    process.stdin.flush()
    lines: queue.Queue[bytes] = queue.Queue()
    stderr = process.stderr
    threading.Thread(
        target=lambda: [lines.put(line) for line in iter(stderr.readline, b"")] + [lines.put(b"")],
        daemon=True,
    ).start()
    try:
        while True:  # wait until the hook has queued far more than a pipe holds
            line = lines.get(timeout=WAIT)
            assert line, "the provider exited before it flooded its output"
            if b"flooding" in line:
                break
        process.stdin.close()
        assert process.wait(timeout=WAIT) == 1
    finally:
        process.kill()
