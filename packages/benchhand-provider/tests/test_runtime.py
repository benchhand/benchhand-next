# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The provider runtime's side of the protocol (spec 010 FR-009, FR-022, FR-055, FR-056, FR-069).

Rules about the process run a real provider process (``fixtures/runtime_provider.py``). The ordering rules
drive a provider over pipes in this process, synchronised with events, not sleeps.
"""

from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
import tomllib
from pathlib import Path
from typing import IO, Any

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

WAIT = 10.0
PACKAGE = Path(__file__).resolve().parents[1]
REPO = PACKAGE.parents[1]
FIXTURE = Path(__file__).parent / "fixtures" / "runtime_provider.py"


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


class Wire:
    """A provider served on pipes in this process, with every frame it writes collected in order."""

    def __init__(self, provider: Provider) -> None:
        in_read, in_write = os.pipe()
        out_read, out_write = os.pipe()
        self._to = os.fdopen(in_write, "wb", buffering=0)
        self.frames: queue.Queue[dict[str, Any]] = queue.Queue()
        stdin, stdout = os.fdopen(in_read, "rb"), os.fdopen(out_write, "wb", buffering=0)
        threading.Thread(target=provider._serve, args=(stdin, stdout), daemon=True).start()
        threading.Thread(target=self._read, args=(os.fdopen(out_read, "rb"),), daemon=True).start()

    def _read(self, stream: IO[bytes]) -> None:
        while (body := framing.read_frame(stream, lambda: framing.DEFAULT_MAX_MESSAGE_BYTES)) is not None:
            self.frames.put(framing.loads_strict(body))

    def send(self, message: dict[str, Any]) -> None:
        self._to.write(_frame(message))

    def until_reply(self, request_id: int | None) -> list[dict[str, Any]]:
        """Every frame up to and including the first response with ``request_id``."""
        seen = []
        while True:
            frame = self.frames.get(timeout=WAIT)
            seen.append(frame)
            if "method" not in frame and frame.get("id") == request_id:
                return seen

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
    """The fixture provider as a real process."""

    def __init__(self, mode: str, *, stdout: int | None = subprocess.PIPE) -> None:
        self.popen = subprocess.Popen(
            [sys.executable, str(FIXTURE), mode],
            stdin=subprocess.PIPE,
            stdout=stdout,
            stderr=subprocess.PIPE,
        )
        assert self.popen.stdin is not None
        self.stdin = self.popen.stdin

    def send(self, *messages: dict[str, Any]) -> None:
        self.stdin.write(b"".join(_frame(m) for m in messages))
        self.stdin.flush()

    def reply(self) -> dict[str, Any]:
        assert self.popen.stdout is not None
        body = framing.read_frame(self.popen.stdout, lambda: framing.DEFAULT_MAX_MESSAGE_BYTES)
        assert body is not None, self.popen.stderr.read() if self.popen.stderr else ""
        return framing.loads_strict(body)

    def finish(self) -> tuple[bytes, bytes]:
        """Close standard input, wait for the exit and return what the process wrote."""
        if not self.stdin.closed:
            self.stdin.close()
        self.popen.wait(timeout=WAIT)
        assert self.popen.stdout is not None and self.popen.stderr is not None
        return self.popen.stdout.read(), self.popen.stderr.read()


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


def test_end_of_input_exits_although_the_writer_is_blocked_on_a_host_that_stopped_reading(
    tmp_path: Path,
) -> None:
    process = Process("floods")
    stderr = process.popen.stderr
    assert stderr is not None
    lines: queue.Queue[bytes] = queue.Queue()

    def drain() -> None:
        for line in iter(stderr.readline, b""):
            lines.put(line)
        lines.put(b"")

    threading.Thread(target=drain, daemon=True).start()
    try:
        process.send(_initialize(), INITIALIZED, _cli(2, tmp_path, "probe", []))
        while True:  # the host reads nothing, so the writer blocks long before the hook is done queuing
            line = lines.get(timeout=WAIT)
            assert line, "the provider exited before it flooded its output"
            if b"flooding" in line:
                break
        process.stdin.close()
        assert process.popen.wait(timeout=1.0) == 1
    finally:
        process.popen.kill()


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
    assert out == b""  # nothing after the frames: every byte on stdout was a frame
    assert b"stray output at import time" in err and b"stray output from a hook" in err
    assert process.popen.returncode == 0


def test_the_runtime_refuses_to_start_on_native_windows() -> None:
    process = Process("windows")
    out, err = process.finish()
    assert process.popen.returncode != 0
    assert b"benchhand mcp --container" in err
    assert out == b""


# The package ---------------------------------------------------------------------------------------------


def test_the_only_runtime_dependency_is_benchhand_contracts() -> None:
    project = tomllib.loads((PACKAGE / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert project["dependencies"] == ["benchhand-contracts"]
    assert project["requires-python"] == ">=3.11"


def test_the_rust_echo_provider_is_not_merged() -> None:
    assert (REPO / "packages" / "benchhand-provider").is_dir()
    assert not (REPO / "research" / "rust-echo-provider").exists()
