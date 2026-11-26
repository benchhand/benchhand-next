"""The conformance kit's fake host: one provider process, driven over stdio and judged frame by frame.

Every frame the provider writes is read strictly (protocol section 1), stamped with its arrival time and
checked against the contract: the envelope, each result against its method's definition, error codes
against ``$defs/ErrorCodes``, ``$/progress`` and ``$/log`` against theirs and the rules of section 5, and
replies against the requests in flight (no second reply, none after the answer to ``shutdown``). A deadline
is a point in time: a frame stamped after it is late, however long the kit took to read it. Every wait is
bounded, so a provider that hangs, floods or closes standard output fails a case instead of stalling it.
"""

from __future__ import annotations

import collections
import contextlib
import hashlib
import os
import queue
import signal
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .. import contract, framing
from . import watch

STDERR_KEEP = 64 * 1024
STDERR_SHOW = 4 * 1024
BASE_ENV = ("PATH", "LANG", "LC_ALL", "HOME", "SYSTEMROOT")
SENTINEL_METHOD = "x-conformance/sentinel"
WRITE_SECONDS_PER_MIB = 1.0


class CaseFailure(Exception):
    """The provider broke the protocol."""


class CaseIncomplete(Exception):
    """The case couldn't reach a verdict: a kit input is missing, or the provider couldn't run it."""


class CaseNotApplicable(Exception):
    """The case doesn't apply to this provider."""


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


@dataclass(frozen=True)
class _Item:
    """One thing read from the provider's standard output, stamped on arrival."""

    at: float
    wall_ns: int
    message: Any = None
    violation: str | None = None
    eof: bool = False


@dataclass(frozen=True)
class Reply:
    message: dict[str, Any]
    at: float
    wall_ns: int

    @property
    def code(self) -> str:
        """``result``, or the error's ``data.code``."""
        return "result" if "result" in self.message else self.message["error"]["data"]["code"]


@dataclass
class CallRecord:
    """A hook request the kit sent, and its reply once one arrived."""

    method: str
    params: Any
    reply: Reply | None = None

    @property
    def out_dir(self) -> Path | None:
        value = self.params.get("outDir") if isinstance(self.params, dict) else None
        return Path(value) if isinstance(value, str) else None


class Session:
    """A provider process started the way the host starts one (protocol section 2, step 1)."""

    def __init__(
        self, command: list[str], *, project_root: Path, tmp_dir: Path, env: dict[str, str], timers: Timers
    ) -> None:
        self.project_root = project_root
        self.tmp_dir = tmp_dir
        self.timers = timers
        self.kit_paths: set[Path] = set()
        self.start_snapshot = watch.snapshot(self.watch_roots)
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
        self._inbox: queue.Queue[_Item] = queue.Queue()
        self._backlog: collections.deque[_Item] = collections.deque()
        self._stderr: collections.deque[bytes] = collections.deque()
        self._stderr_bytes = 0
        self._limit = framing.PRE_INITIALIZE_LIMIT
        self._initialize_id: int | None = None
        self.proposed_limit = framing.DEFAULT_MAX_MESSAGE_BYTES
        self._next_id = 1
        self.pending: dict[int, str] = {}
        self.answered: dict[int, Reply] = {}
        self._unclaimed: dict[int, Reply] = {}
        self.records: dict[int, CallRecord] = {}
        self.null_id_errors: list[dict[str, Any]] = []
        self.notifications: list[dict[str, Any]] = []
        self.features: frozenset[str] = frozenset()
        self.initialized_ok = False
        self.initialized_at: float | None = None
        self.shutdown_answered_at: float | None = None
        self.exit_sent = False
        self.ended = False
        self.exit_status: int | None = None
        self._fractions: dict[int, float] = {}
        threading.Thread(target=self._read_stdout, daemon=True).start()
        threading.Thread(target=self._drain_stderr, daemon=True).start()

    @property
    def watch_roots(self) -> tuple[Path, Path]:
        return (self.project_root, self.tmp_dir)

    # Reader threads -----------------------------------------------------------

    def _read_stdout(self) -> None:
        assert self.process.stdout is not None
        stream = self.process.stdout
        try:
            while True:
                body = framing.read_frame(stream, lambda: self._limit)
                if body is None:
                    self._arrive(eof=True)
                    return
                self._arrive(**self._judge_frame(body))
        except (framing.FramingError, framing.ParseError) as exc:
            self._arrive(violation=f"standard output: {exc}")
        except (OSError, ValueError):
            self._arrive(eof=True)

    def _arrive(self, **fields: Any) -> None:
        self._inbox.put(_Item(at=time.monotonic(), wall_ns=time.time_ns(), **fields))

    def _judge_frame(self, body: bytes) -> dict[str, Any]:
        message = framing.loads_strict(body)
        if isinstance(message, list):
            return {"violation": "the provider sent a batch array"}
        found = contract.check("", message)
        if found:
            return {"violation": f"an invalid message: {found[0]}"}
        problem = framing.transport_problem(message)
        if problem is not None:
            return {"violation": problem}
        if message.get("id") == self._initialize_id and isinstance(message.get("result"), dict):
            # The negotiated limit binds the next frame, which this thread may read before the main one
            # has looked at this reply.
            stated = message["result"].get("limits", {}).get("maxMessageBytes", self.proposed_limit)
            self._limit = min(self.proposed_limit, stated)
        return {"message": message}

    def _drain_stderr(self) -> None:
        stream = self.process.stderr
        assert stream is not None
        while chunk := os.read(stream.fileno(), 4096):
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
        """Write to the provider's input, failing the case if it stops reading."""
        done = threading.Event()

        def write() -> None:
            try:
                assert self.process.stdin is not None
                self.process.stdin.write(raw)
                self.process.stdin.flush()
            except (OSError, ValueError):
                pass  # the provider is gone; reading its output reports that
            finally:
                done.set()

        threading.Thread(target=write, daemon=True).start()
        if not done.wait(self.timers.cancel_grace + WRITE_SECONDS_PER_MIB * len(raw) / (1 << 20)):
            self.kill()
            raise CaseFailure("the provider stopped reading its standard input")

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
        self.expect(request_id, method, params)
        if method == "initialize":
            self._initialize_id = request_id
        self.send(message, check=check)
        return request_id

    def expect(self, request_id: int, method: str, params: Any = None) -> None:
        """Register a request the kit sends itself, so its reply is judged."""
        self.pending[request_id] = method
        if method in contract.HOOK_METHODS:
            self.records[request_id] = CallRecord(method, params)

    def notify(self, method: str, params: Any = None, *, check: bool = True) -> None:
        message: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            message["params"] = params
        if method == "exit":
            self.exit_sent = True
        self.send(message, check=check)

    def initialized(self) -> None:
        """Send ``initialized`` (protocol section 2, step 3). A notification stamped earlier is premature."""
        self.initialized_at = time.monotonic()
        self.notify("initialized")

    def close_stdin(self) -> None:
        self.exit_sent = True  # end of input has the effect of exit (protocol section 2, step 6)
        assert self.process.stdin is not None
        with contextlib.suppress(OSError):
            self.process.stdin.close()

    # Receiving -------------------------------------------------------------------

    def _next(self, deadline: float) -> _Item | None:
        """The next item that arrived by ``deadline``, or None. A later one stays for the next wait."""
        if not self._backlog:
            try:
                self._backlog.append(self._inbox.get(timeout=max(0.0, deadline - time.monotonic())))
            except queue.Empty:
                return None
        if self._backlog[0].at > deadline:
            return None
        return self._backlog.popleft()

    def pump(self, deadline: float) -> bool:
        """Judge one item that arrived by ``deadline``. False when none did."""
        item = self._next(deadline)
        if item is None:
            return False
        self._take(item)
        return True

    def _take(self, item: _Item, *, eof_expected: bool = False) -> None:
        if item.violation is not None:
            raise CaseFailure(f"provider-protocol-violation: {item.violation}")
        if item.eof:
            self.ended = True
            self.exit_status = self._reap()
            if not eof_expected:
                raise CaseFailure(f"provider-exited with status {self.exit_status}")
            return
        message = item.message
        if "method" in message and "id" in message:
            self.send({"jsonrpc": "2.0", "id": message["id"], "error": _error("invalid-request")})
            raise CaseFailure(f"the provider sent the request {message['method']}; v1 providers send none")
        if "method" in message:
            self._take_notification(message, item)
        else:
            self._take_response(message, item)

    def _reap(self) -> int:
        """The exit status after standard output closed, waiting no longer than the exit timer."""
        status = self.wait_exit(self.timers.exit)
        if status is None:
            self.kill()
            raise CaseFailure(
                f"the provider closed its standard output but still ran {self.timers.exit:g} s later"
            )
        return status

    def _take_response(self, message: dict[str, Any], item: _Item) -> None:
        _check_error(message)
        request_id = message["id"]
        if request_id is None:
            self.null_id_errors.append(message)
            return
        if request_id in self.answered:
            raise CaseFailure(f"a second reply to request {request_id}")
        method = self.pending.pop(request_id, None)
        if method is None:
            raise CaseFailure(f"a reply to request {request_id}, which the kit never sent")
        if self.shutdown_answered_at is not None and method in contract.HOOK_METHODS:
            raise CaseFailure(f"a reply to {method} request {request_id} after the answer to shutdown")
        if "result" in message:
            _check_result(method, message["result"])
        reply = Reply(message, item.at, item.wall_ns)
        self.answered[request_id] = self._unclaimed[request_id] = reply
        if request_id in self.records:
            self.records[request_id].reply = reply
        if method == "shutdown" and "result" in message:
            self.shutdown_answered_at = item.at

    def _take_notification(self, message: dict[str, Any], item: _Item) -> None:
        method, params = message["method"], message.get("params")
        if self.initialized_at is None or item.at < self.initialized_at:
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

    def response(self, request_id: int, deadline: float) -> Reply | None:
        """The reply to ``request_id`` that arrived by ``deadline``, or None."""
        while request_id not in self._unclaimed:
            if not self.pump(deadline):
                return None
        return self._unclaimed.pop(request_id)

    def require(self, request_id: int, seconds: float, what: str) -> dict[str, Any]:
        reply = self.response(request_id, time.monotonic() + seconds)
        if reply is None:
            raise CaseFailure(f"provider-timeout: no answer to {what} within {seconds:g} s")
        return reply.message

    def call(self, method: str, params: Any, *, check: bool = True) -> Reply:
        """A hook request under its section 8 deadline: on expiry ``$/cancelRequest``, then the cancel grace."""
        request_id = self.request(method, params, check=check)
        return self.await_call(request_id, time.monotonic() + self.timers.hook_seconds(method))

    def await_call(self, request_id: int, deadline: float) -> Reply:
        reply = self.response(request_id, deadline)
        if reply is None:
            return self.cancel_and_wait(request_id, f"{self.pending.get(request_id)} past its deadline")
        return reply

    def cancel_and_wait(self, request_id: int, what: str) -> Reply:
        self.notify("$/cancelRequest", {"id": request_id})
        reply = self.response(request_id, time.monotonic() + self.timers.cancel_grace)
        if reply is None:
            self.kill()
            raise CaseFailure(
                f"provider-timeout: {what} got no answer within the {self.timers.cancel_grace:g} s cancel grace"
            )
        return reply

    def take_null_id_error(self, what: str) -> dict[str, Any]:
        deadline = time.monotonic() + self.timers.cancel_grace
        while not self.null_id_errors:
            if not self.pump(deadline):
                raise CaseFailure(f"provider-timeout: no answer to {what}")
        return self.null_id_errors.pop(0)

    def sentinel(self) -> None:
        """Prove the provider is alive and sent nothing it shouldn't: a request only it answers, now."""
        request_id = self.request(SENTINEL_METHOD, check=False)
        reply = self.require(request_id, self.timers.cancel_grace, "a sentinel request")
        expect_error(reply, "method-not-found", "an unknown method")
        if self.null_id_errors:
            raise CaseFailure(f"an unexpected error with a null id: {self.null_id_errors[0]['error']}")
        if self._unclaimed:
            raise CaseFailure(f"unexpected replies to requests {sorted(self._unclaimed)}")

    def drain_to_eof(self, seconds: float, what: str, *, silent: bool = False) -> int:
        """Judge every frame until standard output closes, within ``seconds``; the exit status."""
        deadline = time.monotonic() + seconds
        while not self.ended:
            item = self._next(deadline)
            if item is None:
                self.kill()
                raise CaseFailure(f"the provider still ran {seconds:g} s after {what}")
            if silent and not item.eof:
                raise CaseFailure(f"the provider wrote output after {what}")
            self._take(item, eof_expected=True)
        assert self.exit_status is not None
        return self.exit_status

    def wait_exit(self, seconds: float) -> int | None:
        """The exit status, or None if the provider is still running after ``seconds``."""
        try:
            return self.process.wait(timeout=seconds)
        except subprocess.TimeoutExpired:
            return None

    # Ending -----------------------------------------------------------------------

    def finish(self) -> None:
        """End the session gracefully and judge what is left: shutdown, exit, every frame up to end of
        output, status 0 after shutdown, and the provider's writes since the session started."""
        if not self.ended:
            if not self.exit_sent and self.initialized_ok and self.shutdown_answered_at is None:
                reply = self.require(self.request("shutdown"), self.timers.shutdown, "shutdown")
                if "error" in reply:
                    raise CaseFailure(f"shutdown failed: {reply['error']['data']['code']}")
            if not self.exit_sent:
                self.notify("exit")
            status = self.drain_to_eof(self.timers.exit, "exit")
            if self.shutdown_answered_at is not None and status != 0:
                raise CaseFailure(f"exit after shutdown must give status 0, not {status}")
        self.judge_writes(self.start_snapshot, watch.snapshot(self.watch_roots), final=True)

    def judge_writes(self, before: watch.Snapshot, after: watch.Snapshot, *, final: bool = False) -> None:
        """Protocol sections 4 and 6: writes stay in their request's outDir, and a result lists every file
        it wrote there, each with its true size and sha256. ``final`` also fails a file changed after its
        request was answered."""
        paths = watch.changed(before, after) - self.kit_paths
        records = [r for r in self.records.values() if r.out_dir is not None]
        for path in sorted(paths):
            if not any(path.is_relative_to(r.out_dir) for r in records if r.out_dir is not None):
                raise CaseFailure(f"a write outside outDir: {path} was {_how(before, after, path)}")
        for record in records:
            if record.reply is not None and "result" in record.reply.message:
                self._reconcile(record, after, paths)
            if final and record.reply is not None:
                _after_reply(record, after)

    def _reconcile(self, record: CallRecord, after: watch.Snapshot, paths: set[Path]) -> None:
        assert record.reply is not None and record.out_dir is not None
        artifacts = record.reply.message["result"]["artifacts"]
        if artifacts and "artifacts" not in self.features:
            raise CaseFailure(f"provider-output-invalid: {record.method} sent artifacts without the feature")
        listed = set()
        for artifact in artifacts:
            _check_artifact(record.method, artifact, record.out_dir)
            listed.add(Path(artifact["path"]))
        unlisted = sorted(
            str(p) for p in paths if p.is_relative_to(record.out_dir) and watch.is_file_like(after.get(p))
        )
        unlisted = [p for p in unlisted if Path(p) not in listed]
        if unlisted:
            raise CaseFailure(
                f"provider-output-invalid: {record.method} wrote {unlisted[:3]} in outDir without listing them"
            )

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


def provider_environment(names: list[str]) -> dict[str, str]:
    """The allowlisted environment a provider gets: the basics and the names asked for. Each session adds
    a ``TMPDIR`` of its own."""
    return {name: os.environ[name] for name in (*BASE_ENV, *names) if name in os.environ}


def expect_error(reply: dict[str, Any], code: str, what: str) -> dict[str, Any]:
    """The error object of ``reply``, which must carry ``data.code == code``."""
    error = reply.get("error")
    if error is None:
        raise CaseFailure(f"{what} must get {code}, not a result")
    if error["data"]["code"] != code:
        raise CaseFailure(f"{what} must get {code}, not {error['data']['code']}: {error['message']}")
    return error


def _error(code: str) -> dict[str, Any]:
    return {
        "code": contract.error_codes()[code],
        "message": "v1 providers send no requests",
        "data": {"code": code},
    }


def _how(before: watch.Snapshot, after: watch.Snapshot, path: Path) -> str:
    if path not in before:
        return "created"
    return "deleted" if path not in after else "modified"


def _after_reply(record: CallRecord, after: watch.Snapshot) -> None:
    assert record.reply is not None and record.out_dir is not None
    for path, signature in after.items():
        modified = watch.modified_ns(signature)
        if path.is_relative_to(record.out_dir) and modified is not None and modified > record.reply.wall_ns:
            raise CaseFailure(
                f"{path} changed after the reply to {record.method} (the provider kept working)"
            )


def _check_artifact(method: str, artifact: dict[str, Any], out_dir: Path) -> None:
    """Protocol section 6: the path exists under outDir, and the size and digest match."""
    path = Path(artifact["path"])
    if not path.resolve().is_relative_to(out_dir.resolve()):
        raise CaseFailure(f"provider-output-invalid: {method} artifact {path} is not under outDir")
    if path.is_symlink() or not path.is_file():
        raise CaseFailure(f"provider-output-invalid: {method} artifact {path} isn't a regular file")
    data = path.read_bytes()
    if len(data) != artifact["bytes"] or hashlib.sha256(data).hexdigest() != artifact["sha256"]:
        raise CaseFailure(
            f"provider-output-invalid: {method} artifact {path} doesn't match its bytes or sha256"
        )


def _check_error(message: dict[str, Any]) -> None:
    error = message.get("error")
    if error is None:
        return
    code = error["data"]["code"]
    expected = contract.error_codes()[code]
    if error["code"] != expected:
        raise CaseFailure(f"error {code} must have code {expected}, not {error['code']}")
    if code == "external-missing" and not error["data"].get("fix"):
        raise CaseFailure("external-missing must say what to do in data.fix (section 10)")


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
