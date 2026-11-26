"""The conformance kit's fake host: one provider process, driven over stdio and judged message by message.

Every frame the provider writes is read strictly (protocol section 1) and checked against the contract:
the envelope, each result against its method's definition, error codes against ``$defs/ErrorCodes``,
and ``$/progress`` and ``$/log`` against theirs and the rules of protocol section 5. A breach ends the case.
"""

from __future__ import annotations

import collections
import contextlib
import os
import queue
import signal
import subprocess
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .. import contract, framing

STDERR_KEEP = 64 * 1024
STDERR_SHOW = 4 * 1024
BASE_ENV = ("PATH", "LANG", "LC_ALL", "HOME", "TMPDIR", "SYSTEMROOT")
SENTINEL_METHOD = "x-conformance/sentinel"


class CaseFailure(Exception):
    """The provider broke the protocol."""


class CaseSkip(Exception):
    """The case doesn't apply to this provider, or needs an input the kit wasn't given."""


class SuiteError(Exception):
    """The kit can't run: the command doesn't start, or a kit input is invalid."""


@dataclass(frozen=True)
class Timers:
    """The host timers of protocol section 8, in seconds. ``hook`` overrides every hook deadline."""

    initialize: float = contract.INITIALIZE_SECONDS
    hook: float | None = None
    cancel_grace: float = contract.CANCEL_GRACE_SECONDS
    shutdown: float = contract.SHUTDOWN_SECONDS
    exit: float = contract.EXIT_SECONDS
    manifest_timeouts: dict[str, float] = field(default_factory=dict)

    def hook_seconds(self, method: str) -> float:
        if self.hook is not None:
            return self.hook
        return self.manifest_timeouts.get(method, contract.default_hook_seconds(method))


@dataclass
class _Stream:
    """What the stdout reader thread hands over."""

    message: Any = None
    violation: str | None = None
    eof: bool = False


class Session:
    """A provider process started the way the host starts one (protocol section 2, step 1)."""

    def __init__(
        self, command: list[str], *, project_root: Path, env: dict[str, str], timers: Timers
    ) -> None:
        self.project_root = project_root
        self.timers = timers
        try:
            self.process = subprocess.Popen(
                command,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=project_root,
                env=env,
                start_new_session=True,  # its own process group, so a kill reaches its children
            )
        except OSError as exc:
            raise SuiteError(f"provider-spawn-failed: {command[0]}: {exc}") from exc
        self._inbox: queue.Queue[_Stream] = queue.Queue()
        self._stderr: collections.deque[bytes] = collections.deque()
        self._stderr_bytes = 0
        self._limit = framing.PRE_INITIALIZE_LIMIT
        self._next_id = 1
        self.pending: dict[int, str] = {}
        self.responses: dict[int, dict[str, Any]] = {}
        self.null_id_errors: list[dict[str, Any]] = []
        self.notifications: list[dict[str, Any]] = []
        self.features: frozenset[str] = frozenset()
        self.initialized_sent = False
        self._fractions: dict[int, float] = {}
        self.ended = False
        threading.Thread(target=self._read_stdout, daemon=True).start()
        threading.Thread(target=self._drain_stderr, daemon=True).start()

    # Reader threads -----------------------------------------------------------

    def _read_stdout(self) -> None:
        assert self.process.stdout is not None
        stream = self.process.stdout
        try:
            while True:
                body = framing.read_frame(stream, lambda: self._limit)
                if body is None:
                    self._inbox.put(_Stream(eof=True))
                    return
                self._inbox.put(self._judge_frame(body))
        except (framing.FramingError, framing.ParseError) as exc:
            self._inbox.put(_Stream(violation=f"standard output: {exc}"))
        except (OSError, ValueError):
            self._inbox.put(_Stream(eof=True))

    @staticmethod
    def _judge_frame(body: bytes) -> _Stream:
        message = framing.loads_strict(body)
        if isinstance(message, list):
            return _Stream(violation="the provider sent a batch array")
        found = contract.check("", message)
        if found:
            return _Stream(violation=f"an invalid message: {found[0]}")
        pointer = framing.unsafe_integer(message)
        if pointer is not None:
            return _Stream(violation=f"an integer outside ±(2^53−1) at {pointer}")
        return _Stream(message=message)

    def _drain_stderr(self) -> None:
        assert self.process.stderr is not None
        for chunk in iter(lambda: self.process.stderr.read1(4096), b""):  # type: ignore[union-attr]
            self._stderr.append(chunk)
            self._stderr_bytes += len(chunk)
            while self._stderr_bytes > STDERR_KEEP and len(self._stderr) > 1:
                self._stderr_bytes -= len(self._stderr.popleft())

    def stderr_tail(self) -> str:
        return b"".join(self._stderr)[-STDERR_SHOW:].decode("utf-8", "replace")

    # Sending --------------------------------------------------------------------

    def send(self, message: Any, *, check: bool = True) -> None:
        """Send one message. ``check=False`` sends a deliberately invalid one."""
        if check:
            found = contract.check("", message)
            if found:
                raise AssertionError(f"the kit built an invalid message: {found[0]}")
        self.send_bytes(framing.encode_frame(framing.dumps(message)))

    def send_bytes(self, raw: bytes) -> None:
        assert self.process.stdin is not None
        try:
            self.process.stdin.write(raw)
            self.process.stdin.flush()
        except (BrokenPipeError, ValueError):
            pass  # the provider is gone; reading its output reports that

    def next_id(self) -> int:
        request_id = self._next_id
        self._next_id += 1
        return request_id

    def request(self, method: str, params: Any = None, *, check: bool = True) -> int:
        """Start a request and return its id."""
        request_id = self.next_id()
        message: dict[str, Any] = {"jsonrpc": "2.0", "id": request_id, "method": method}
        if params is not None:
            message["params"] = params
        self.pending[request_id] = method
        self.send(message, check=check)
        return request_id

    def notify(self, method: str, params: Any = None, *, check: bool = True) -> None:
        message: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            message["params"] = params
        if method == "initialized":
            self.initialized_sent = True
        self.send(message, check=check)

    def close_stdin(self) -> None:
        assert self.process.stdin is not None
        with contextlib.suppress(OSError):
            self.process.stdin.close()

    # Receiving -------------------------------------------------------------------

    def pump(self, deadline: float) -> bool:
        """Handle one item from the provider. False when the deadline passed first."""
        try:
            item = self._inbox.get(timeout=max(0.0, deadline - time.monotonic()))
        except queue.Empty:
            return False
        if item.violation is not None:
            raise CaseFailure(f"provider-protocol-violation: {item.violation}")
        if item.eof:
            self.ended = True
            status = self.process.wait()
            raise CaseFailure(f"provider-exited with status {status}; stderr:\n{self.stderr_tail()}")
        self._take(item.message)
        return True

    def _take(self, message: dict[str, Any]) -> None:
        if "method" in message and "id" in message:
            self.send({"jsonrpc": "2.0", "id": message["id"], "error": _invalid_request()})
            raise CaseFailure(f"the provider sent the request {message['method']}; v1 providers send none")
        if "method" in message:
            self._take_notification(message)
            return
        _check_error_code(message)
        request_id = message["id"]
        if request_id is None:
            self.null_id_errors.append(message)
            return
        method = self.pending.pop(request_id, None)
        if method is None:
            raise CaseFailure(f"a response to request {request_id}, which isn't pending")
        if "result" in message:
            _check_result(method, message["result"])
        self.responses[request_id] = message

    def _take_notification(self, message: dict[str, Any]) -> None:
        method, params = message["method"], message.get("params")
        if not self.initialized_sent:
            raise CaseFailure(f"{method} arrived before the host sent initialized")
        if method == "$/log":
            _require_valid("LogParams", params, "$/log")
        elif method == "$/progress":
            self._take_progress(params)
        else:
            raise CaseFailure(
                f"the provider sent the notification {method}; section 5 allows $/progress and $/log"
            )
        self.notifications.append(message)

    def _take_progress(self, params: Any) -> None:
        _require_valid("ProgressParams", params, "$/progress")
        if "progress" not in self.features:
            raise CaseFailure("$/progress arrived, but the host didn't offer the progress feature")
        request_id = params["id"]
        if self.pending.get(request_id) not in contract.HOOK_METHODS:
            raise CaseFailure(f"$/progress about request {request_id}, which isn't a hook request in flight")
        fraction = params.get("fraction")
        if fraction is not None:
            if fraction < self._fractions.get(request_id, 0.0):
                raise CaseFailure(f"$/progress fraction for request {request_id} decreased to {fraction}")
            self._fractions[request_id] = fraction

    def response(self, request_id: int, seconds: float) -> dict[str, Any] | None:
        """The response to ``request_id``, or None if none arrives within ``seconds``."""
        deadline = time.monotonic() + seconds
        while request_id not in self.responses:
            if not self.pump(deadline):
                return None
        return self.responses.pop(request_id)

    def require_response(self, request_id: int, seconds: float, what: str) -> dict[str, Any]:
        reply = self.response(request_id, seconds)
        if reply is None:
            raise CaseFailure(f"provider-timeout: no answer to {what} within {seconds:g} s")
        return reply

    def call(self, method: str, params: Any, *, check: bool = True) -> dict[str, Any]:
        """A hook request under its section 8 deadline: on expiry ``$/cancelRequest``, then the cancel grace."""
        request_id = self.request(method, params, check=check)
        reply = self.response(request_id, self.timers.hook_seconds(method))
        if reply is None:
            return self.cancel_and_wait(request_id, f"{method} past its deadline")
        return reply

    def cancel_and_wait(self, request_id: int, what: str) -> dict[str, Any]:
        self.notify("$/cancelRequest", {"id": request_id})
        reply = self.response(request_id, self.timers.cancel_grace)
        if reply is None:
            self.kill()
            raise CaseFailure(
                f"provider-timeout: {what} got no answer within the {self.timers.cancel_grace:g} s cancel grace"
            )
        return reply

    def sentinel(self) -> None:
        """Prove the provider is alive and sent nothing it shouldn't: a request only it answers, now."""
        request_id = self.request(SENTINEL_METHOD, check=False)
        reply = self.require_response(request_id, self.timers.cancel_grace, "a sentinel request")
        expect_error(reply, "method-not-found", "an unknown method")
        if self.null_id_errors:
            raise CaseFailure(f"an unexpected error with a null id: {self.null_id_errors[0]['error']}")
        if self.responses:
            raise CaseFailure(f"unexpected responses to requests {sorted(self.responses)}")

    def wait_exit(self, seconds: float) -> int | None:
        """The exit status, or None if the provider is still running after ``seconds``."""
        try:
            return self.process.wait(timeout=seconds)
        except subprocess.TimeoutExpired:
            return None

    def expect_no_more_output(self, seconds: float, what: str) -> None:
        deadline = time.monotonic() + seconds
        while True:
            try:
                item = self._inbox.get(timeout=max(0.0, deadline - time.monotonic()))
            except queue.Empty:
                return
            if item.eof:
                return
            raise CaseFailure(f"the provider wrote output after {what}")

    def kill(self) -> None:
        """Kill the provider's whole process group (protocol section 2, step 7)."""
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(self.process.pid, signal.SIGKILL)
        with contextlib.suppress(subprocess.TimeoutExpired):
            self.process.wait(timeout=self.timers.exit)

    def close(self) -> None:
        self.kill()
        for pipe in (self.process.stdin, self.process.stdout, self.process.stderr):
            with contextlib.suppress(OSError):
                if pipe is not None:
                    pipe.close()

    def initialized(self, result: dict[str, Any], proposed_limit: int) -> None:
        """Apply the negotiated limit and send ``initialized`` (protocol section 2, step 3)."""
        self._limit = min(proposed_limit, result["limits"].get("maxMessageBytes", proposed_limit))
        self.notify("initialized")


def provider_environment(names: list[str]) -> dict[str, str]:
    """The allowlisted environment a provider gets: the basics and the names asked for."""
    return {name: os.environ[name] for name in (*BASE_ENV, *names) if name in os.environ}


@contextlib.contextmanager
def started(command: list[str], project_root: Path, env: dict[str, str], timers: Timers) -> Iterator[Session]:
    session = Session(command, project_root=project_root, env=env, timers=timers)
    try:
        yield session
    except CaseFailure as exc:
        tail = session.stderr_tail()
        if tail and "stderr:" not in str(exc):
            raise CaseFailure(f"{exc}\nstderr tail:\n{tail}") from exc
        raise
    finally:
        session.close()


def expect_error(reply: dict[str, Any], code: str, what: str) -> dict[str, Any]:
    """The error object of ``reply``, which must carry ``data.code == code``."""
    error = reply.get("error")
    if error is None:
        raise CaseFailure(f"{what} must get {code}, not a result")
    if error["data"]["code"] != code:
        raise CaseFailure(f"{what} must get {code}, not {error['data']['code']}: {error['message']}")
    return error


def _invalid_request() -> dict[str, Any]:
    code = "invalid-request"
    return {
        "code": contract.error_codes()[code],
        "message": "v1 providers send no requests",
        "data": {"code": code},
    }


def _check_error_code(message: dict[str, Any]) -> None:
    error = message.get("error")
    if error is None:
        return
    expected = contract.error_codes()[error["data"]["code"]]
    if error["code"] != expected:
        raise CaseFailure(f"error {error['data']['code']} must have code {expected}, not {error['code']}")


def _check_result(method: str, result: Any) -> None:
    if method == "initialize":
        _require_valid("InitializeResult", result, "the initialize result")
    elif method == "shutdown":
        if result is not None:
            raise CaseFailure(f"shutdown must answer null, not {result!r}")
    elif method in contract.HOOK_METHODS:
        _require_valid(contract.result_definition(method), result, f"the {method} result")


def _require_valid(definition: str, instance: Any, what: str) -> None:
    found = contract.check(definition, instance)
    if found:
        raise CaseFailure(f"{what} doesn't match $defs/{definition}: {found[0]}")
