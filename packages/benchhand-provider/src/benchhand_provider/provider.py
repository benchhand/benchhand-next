"""The provider runtime: lifecycle, dispatch, cancellation and hook registration (protocol sections 2-9).

Three kinds of thread share the work:

- the main thread reads and dispatches the host's messages and never writes, so a cancel, ``exit`` or end
  of input is never stuck behind a slow hook or a host that stopped reading;
- each hook request runs on a thread of its own;
- one writer thread owns standard output. Every frame goes through its queue, so queue order is wire order.

A hook request is ``running`` until its reply is queued (``replying``) and ``answered`` once the writer has
written that frame. Whether a reply or a notification may still be sent is decided under one lock, in the
same step that queues it, so no ``$/progress`` follows its request's reply and no reply follows the answer
to ``shutdown``. ``request-cancelled`` is sent only when the hook has stopped: a hook that ignores a cancel
leaves its request pending, and the host's kill rule applies (protocol section 8).
"""

from __future__ import annotations

import logging
import os
import queue
import sys
import threading
import time
import traceback
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO, Any, NoReturn

from benchhand_contracts.models.provider.protocol_schema import (
    HookDecl,
    HookParamsBase,
    HookResultBase,
    InitializeParams,
    InitializeResult,
    Limits,
    Needs,
)
from pydantic import RootModel

from . import contract, framing
from .context import Context
from .errors import ProtocolError

log = logging.getLogger("benchhand_provider")

Hook = Callable[[HookParamsBase, Context], HookResultBase]

PROTOCOL_MIN = 1
PROTOCOL_MAX = contract.protocol_version()
DEFAULT_MIN_PROTOCOL_VERSION = 1
SHUTDOWN_ANSWER_SECONDS = contract.SHUTDOWN_SECONDS - 1.0
"""One deadline for every hook in flight at ``shutdown``, one second inside the host's shutdown timer.
Hooks still running then are abandoned: their requests are never answered."""

EXIT_AFTER_SHUTDOWN = 0
EXIT_OTHERWISE = 1

RUNNING, REPLYING, ANSWERED, ABANDONED = "running", "replying", "answered", "abandoned"


@dataclass
class _Call:
    """A hook request the host is waiting on."""

    request_id: int
    method: str
    cancelled: threading.Event = field(default_factory=threading.Event)
    state: str = RUNNING
    settled: threading.Event = field(default_factory=threading.Event)
    """Set once the reply is written or the call is abandoned."""


@dataclass(frozen=True)
class _Frame:
    body: bytes
    call: _Call | None = None
    """The hook request this frame answers; it counts as answered once the frame is written."""


class _Writer:
    """The only writer of standard output."""

    def __init__(self, stdout: IO[bytes], lock: threading.Lock, settle: Callable[[_Call], None]) -> None:
        self._out = stdout
        self._lock = lock
        self._settle = settle
        self._queue: queue.SimpleQueue[_Frame] = queue.SimpleQueue()
        self._broken = False
        threading.Thread(target=self._run, name="writer", daemon=True).start()

    def put(self, frame: _Frame) -> None:
        """Queue a frame. Callers that decide whether a frame may go hold the runtime's lock."""
        self._queue.put(frame)

    def _run(self) -> None:
        while True:
            frame = self._queue.get()
            if not self._broken:
                self._write(framing.encode_frame(frame.body))
            if frame.call is not None:
                self._settle(frame.call)

    def _write(self, data: bytes) -> None:
        view = memoryview(data)
        try:
            while view:
                written = self._out.write(view)
                view = view[written if written is not None else len(view) :]
            self._out.flush()
        except (OSError, ValueError):
            log.error("the host closed standard output")
            self._broken = True


class Provider:
    """Register hooks with :meth:`hook`, then call :meth:`run`.

    The hooks, ``needs`` and the features must agree with the provider's ``benchhand-provider.toml``
    (protocol section 3, manifest agreement).
    """

    def __init__(  # noqa: PLR0913 - each is a separate initialize field, and all but two have defaults
        self,
        name: str,
        version: str,
        *,
        needs: Needs | None = None,
        required_features: tuple[str, ...] = (),
        optional_features: tuple[str, ...] = ("progress", "artifacts", "cancel", "project-root"),
        max_in_flight: int = 1,
        max_message_bytes: int = framing.DEFAULT_MAX_MESSAGE_BYTES,
        shutdown_answer_seconds: float = SHUTDOWN_ANSWER_SECONDS,
    ) -> None:
        self.name, self.version = name, version
        self.needs = needs or Needs(freecad=False, chromium=False, network=False)
        self.required_features = tuple(required_features)
        self.optional_features = tuple(optional_features)
        self.max_in_flight = max_in_flight
        self.max_message_bytes = max_message_bytes
        self.shutdown_answer_seconds = shutdown_answer_seconds
        self._hooks: dict[str, tuple[HookDecl, Hook]] = {}
        self._limit = framing.PRE_INITIALIZE_LIMIT
        self._state = "new"  # new -> ready -> initialized -> shutdown
        self._granted: frozenset[str] = frozenset()
        self._calls: dict[int, _Call] = {}
        self._lock = threading.Lock()
        self._writer: _Writer | None = None
        self._dropped_methods: set[str] = set()
        self._limits(max_message_bytes)  # fails at construction on limits initialize can't declare

    # Registration -------------------------------------------------------------

    def hook(self, kind: str, hook_id: str) -> Callable[[Hook], Hook]:
        """Register ``fn(params, ctx) -> HookResultBase`` as the hook ``<kind>/<hook_id>``."""
        decl = HookDecl.model_validate({"kind": kind, "id": hook_id})
        method = contract.hook_method(kind, hook_id)
        if method not in contract.HOOK_METHODS:
            raise ValueError(f"{method} is not a hook method of the provider protocol")

        def register(fn: Hook) -> Hook:
            if method in self._hooks:
                raise ValueError(f"hook registered twice: {method}")
            self._hooks[method] = (decl, fn)
            return fn

        return register

    # Entry points ---------------------------------------------------------------

    def run(self) -> NoReturn:
        """Serve on the process's standard streams and exit with the protocol's exit status."""
        frames = claim_stdout()
        logging.basicConfig(stream=sys.stderr, level=logging.INFO)
        # Exit at once (protocol section 2): hook threads may still run, and the writer may be blocked on a
        # host that stopped reading; neither may hold up the exit.
        os._exit(self.serve(sys.stdin.buffer, frames))

    def serve(self, stdin: IO[bytes], stdout: IO[bytes]) -> int:
        """Run the lifecycle on the given streams and return the exit status. Frames may still be queued
        for ``stdout`` when it returns."""
        if not self._hooks:
            raise ValueError("register at least one hook before serving")
        self._writer = _Writer(stdout, self._lock, self._settle)
        while True:
            try:
                body = framing.read_frame(stdin, lambda: self._limit)
                if body is None:
                    return self._exit_status()
                message = framing.loads_strict(body)
            except framing.ParseError as exc:
                self._send_error(None, ProtocolError("parse-error", str(exc)))
                continue
            except framing.FramingError as exc:
                log.error("framing error from the host: %s", exc)
                return EXIT_OTHERWISE
            except (OSError, ValueError):
                return self._exit_status()
            status = self._dispatch(message)
            if status is not None:
                return status

    # Dispatch -------------------------------------------------------------------

    def _exit_status(self) -> int:
        return EXIT_AFTER_SHUTDOWN if self._state == "shutdown" else EXIT_OTHERWISE

    def _dispatch(self, message: Any) -> int | None:
        if not isinstance(message, dict):
            what = "a batch is not a valid message" if isinstance(message, list) else "a message is an object"
            self._send_error(None, ProtocolError("invalid-request", what))
            return None
        if "method" in message:
            if "id" in message:
                self._dispatch_request(message)
                return None
            return self._notification(message)
        if "id" in message and ("result" in message or "error" in message) and _is_response(message):
            log.info("dropped a response: v1 providers send no requests")
        else:
            self._send_error(_request_id(message), ProtocolError("invalid-request", "no method"))
        return None

    def _dispatch_request(self, message: dict[str, Any]) -> None:
        try:
            self._request(message)
        except ProtocolError as exc:
            self._send_error(_request_id(message), exc)

    def _request(self, message: dict[str, Any]) -> None:
        method = message.get("method")
        message, found = contract.receive("Request", message)
        # An unknown method string is method-not-found below, not an invalid envelope.
        problems = [v for v in found if not (v.pointer == "/method" and isinstance(method, str))]
        transport = framing.transport_problem(message)
        if problems or transport is not None or not framing.is_integer(message.get("id")):
            reason = problems[0].message if problems else transport or "the id must be an integer"
            raise ProtocolError("invalid-request", f"not a valid request: {reason}")
        assert isinstance(method, str)
        request_id: int = message["id"]
        params = message.get("params")
        if method == "initialize":
            self._initialize(request_id, params)
        elif self._state == "new":
            raise ProtocolError("not-initialized", "send initialize first")
        elif self._state == "shutdown":
            raise ProtocolError("invalid-request", "the provider is shut down")
        elif method == "shutdown":
            self._shutdown(request_id)
        elif method in self._hooks:
            self._start_call(request_id, method, params)
        elif method in contract.METHODS and method not in contract.HOOK_METHODS:
            raise ProtocolError("invalid-request", f"{method} is not a request")
        else:
            raise ProtocolError("method-not-found", f"no hook {method}")

    def _notification(self, message: dict[str, Any]) -> int | None:
        method = str(message.get("method"))
        message, found = contract.receive("Notification", message)
        if found or framing.transport_problem(message) is not None:
            if method not in self._dropped_methods:
                self._dropped_methods.add(method)
                log.info("dropped the notification %s", method)
            return None
        if method == "exit":
            return self._exit_status()
        if method == "initialized" and self._state == "ready":
            self._state = "initialized"
        elif method == "$/cancelRequest":
            self._cancel(message.get("params"))
        return None

    # Lifecycle ------------------------------------------------------------------

    def _initialize(self, request_id: int, params: Any) -> None:
        if self._state != "new":
            raise ProtocolError("invalid-request", "initialize was already answered")
        params, found = contract.receive("InitializeParams", params)
        if found:
            raise ProtocolError("invalid-params", f"initialize params: {found[0]}", detail=_where(found[0]))
        init = InitializeParams.model_validate(params)
        highest = init.protocol_version
        lowest = init.min_protocol_version or DEFAULT_MIN_PROTOCOL_VERSION
        if highest < PROTOCOL_MIN or lowest > PROTOCOL_MAX or lowest > highest:
            raise ProtocolError(
                "protocol-version-unsupported",
                f"no common protocol version with {lowest}..{highest}",
                supported=(PROTOCOL_MIN, PROTOCOL_MAX),
            )
        offered = set(init.capabilities.features)
        missing = [f for f in self.required_features if f not in offered]
        if missing:
            raise ProtocolError(
                "required-feature-missing",
                f"the host lacks the required feature {missing[0]}",
                detail={"features": missing},
            )
        proposed = init.limits.max_message_bytes or framing.DEFAULT_MAX_MESSAGE_BYTES
        limit = min(proposed, self.max_message_bytes)
        self._granted = frozenset(
            f for f in (*self.required_features, *self.optional_features) if f in offered
        )
        result = InitializeResult.model_validate(
            {
                "protocolVersion": min(highest, PROTOCOL_MAX),
                "provider": {"name": self.name, "version": self.version},
                "hooks": [contract.to_wire(decl) for decl, _ in self._hooks.values()],
                "features": {
                    "required": list(self.required_features),
                    "optional": list(self.optional_features),
                },
                "limits": contract.to_wire(self._limits(limit)),
                "needs": contract.to_wire(self.needs),
            }
        )
        self._send_result(request_id, "InitializeResult", contract.to_wire(result))
        self._limit = limit  # the lower value binds both directions once initialize completes
        self._state = "ready"

    def _limits(self, limit: int) -> Limits:
        return Limits.model_validate({"maxMessageBytes": limit, "maxInFlight": self.max_in_flight})

    def _shutdown(self, request_id: int) -> None:
        """Cancel every hook in flight and answer ``null`` after their replies, by one shared deadline."""
        self._state = "shutdown"
        with self._lock:
            pending = list(self._calls.values())
        for call in pending:
            call.cancelled.set()
        threading.Thread(
            target=self._finish_shutdown, args=(request_id, pending), name="shutdown", daemon=True
        ).start()

    def _finish_shutdown(self, request_id: int, pending: list[_Call]) -> None:
        deadline = time.monotonic() + self.shutdown_answer_seconds
        for call in pending:
            call.settled.wait(max(0.0, deadline - time.monotonic()))
        body = self._encode({"jsonrpc": "2.0", "id": request_id, "result": None})
        with self._lock:
            for call in pending:
                if call.state == RUNNING:  # a reply already queued (REPLYING) is written before the null
                    call.state = ABANDONED
                    self._calls.pop(call.request_id, None)
                    call.settled.set()
                    log.warning("abandoned %s request %d at shutdown", call.method, call.request_id)
            self._put(_Frame(body))

    # Hook calls -------------------------------------------------------------------

    def _start_call(self, request_id: int, method: str, params: Any) -> None:
        params, found = contract.receive(contract.params_definition(method), params)
        if found:
            raise ProtocolError("invalid-params", f"{method} params: {found[0]}", detail=_where(found[0]))
        with self._lock:
            if request_id in self._calls:
                raise ProtocolError("invalid-request", f"request {request_id} is already in flight")
            call = self._calls[request_id] = _Call(request_id, method)
        parsed = contract.params_model(method).model_validate(params)
        hook_params: HookParamsBase = parsed.root if isinstance(parsed, RootModel) else parsed  # type: ignore[assignment]
        threading.Thread(
            target=self._run_call, args=(call, hook_params), name=f"hook-{request_id}", daemon=True
        ).start()

    def _run_call(self, call: _Call, params: HookParamsBase) -> None:
        _, fn = self._hooks[call.method]
        ctx = Context(
            call.request_id,
            Path(params.out_dir),
            self._granted,
            call.cancelled,
            lambda method, notification: self._notify_about(call, method, notification),
        )
        try:
            result = contract.to_wire(fn(params, ctx))
            self._check_artifacts(result, Path(params.out_dir))
            self._answer(call, result=result)
        except ProtocolError as exc:
            self._answer(call, error=exc)
        except Exception as exc:  # a hook bug must not kill the provider
            log.error("%s failed:\n%s", call.method, "".join(traceback.format_exception(exc)))
            self._answer(
                call, error=ProtocolError("internal-error", f"{call.method} failed: {type(exc).__name__}")
            )

    def _check_artifacts(self, result: Any, out_dir: Path) -> None:
        """Artifacts need the ``artifacts`` feature (section 3), and writes stay in ``outDir`` (section 4)."""
        artifacts = result.get("artifacts", []) if isinstance(result, dict) else []
        if artifacts and "artifacts" not in self._granted:
            raise ValueError("the result carries artifacts, but the host didn't offer the artifacts feature")
        for artifact in artifacts:
            path = Path(str(artifact.get("path", "")))
            if not path.resolve().is_relative_to(out_dir.resolve()):
                raise ValueError(f"artifact {path} is not under outDir {out_dir}")

    def _cancel(self, params: Any) -> None:
        params, found = contract.receive("CancelParams", params)
        if found or not framing.is_integer(params.get("id")):
            log.info("dropped an invalid $/cancelRequest")
            return
        with self._lock:
            call = self._calls.get(params["id"])
        if call is not None:
            call.cancelled.set()

    def _answer(self, call: _Call, *, result: Any = None, error: ProtocolError | None = None) -> None:
        """Queue the one reply to a hook request; dropped if the call was abandoned at shutdown."""
        if error is None:
            message = self._checked_result(call.request_id, contract.result_definition(call.method), result)
        else:
            message = {"jsonrpc": "2.0", "id": call.request_id, "error": error.to_wire()}
        body = self._encode(message)
        with self._lock:
            if call.state != RUNNING:
                log.warning(
                    "dropped the reply to %s request %d: %s", call.method, call.request_id, call.state
                )
                return
            call.state = REPLYING
            self._put(_Frame(body, call))

    def _settle(self, call: _Call) -> None:
        """Called by the writer once a reply frame is written."""
        with self._lock:
            call.state = ANSWERED
            self._calls.pop(call.request_id, None)
        call.settled.set()

    # Writing --------------------------------------------------------------------------

    def _notify_about(self, call: _Call, method: str, params: dict[str, Any]) -> None:
        """Send a notification about a hook in flight: only after ``initialized`` and before its reply."""
        found = contract.check("ProgressParams" if method == "$/progress" else "LogParams", params)
        message = {"jsonrpc": "2.0", "method": method, "params": params}
        problem = str(found[0]) if found else framing.transport_problem(message)
        body = framing.dumps(message)
        if problem is None and len(body) > self._limit:
            problem = f"it exceeds {self._limit} bytes"
        if problem is not None:
            log.error("dropped an invalid %s: %s", method, problem)
            return
        with self._lock:
            if call.state == RUNNING and self._state in ("initialized", "shutdown"):
                self._put(_Frame(body))

    def _checked_result(self, request_id: int, definition: str, result: Any) -> dict[str, Any]:
        found = contract.check(definition, result)
        problem = str(found[0]) if found else framing.transport_problem(result)
        if problem is not None:
            log.error("refusing to send an invalid %s: %s", definition, problem)
            error = ProtocolError("internal-error", f"the provider produced an invalid {definition}")
            return {"jsonrpc": "2.0", "id": request_id, "error": error.to_wire()}
        return {"jsonrpc": "2.0", "id": request_id, "result": result}

    def _send_result(self, request_id: int, definition: str, result: Any) -> None:
        body = self._encode(self._checked_result(request_id, definition, result))
        with self._lock:
            self._put(_Frame(body))

    def _send_error(self, request_id: int | None, error: ProtocolError) -> None:
        body = self._encode({"jsonrpc": "2.0", "id": request_id, "error": error.to_wire()})
        with self._lock:
            self._put(_Frame(body))

    def _encode(self, message: dict[str, Any]) -> bytes:
        """The body of a reply, checked whole: the envelope against the contract, its depth and integers
        (protocol section 1), and its size. A reply that fails becomes an ``internal-error``, or
        ``message-too-large``, for the same id, so nothing invalid reaches standard output."""
        found = contract.check("", message)
        problem = str(found[0]) if found else framing.transport_problem(message)
        if problem is not None:
            log.error("refusing to send an invalid reply: %s", problem)
            unsendable = ProtocolError(
                "internal-error", "the provider produced a reply that can't go on the wire"
            )
            message = {"jsonrpc": "2.0", "id": _request_id(message), "error": unsendable.to_wire()}
        body = framing.dumps(message)
        if len(body) > self._limit:
            too_large = ProtocolError("message-too-large", f"the reply exceeds {self._limit} bytes")
            body = framing.dumps({"jsonrpc": "2.0", "id": message.get("id"), "error": too_large.to_wire()})
        return body

    def _put(self, frame: _Frame) -> None:
        assert self._writer is not None
        self._writer.put(frame)


_CLAIMED: list[IO[bytes]] = []
_CLAIM_LOCK = threading.Lock()


def claim_stdout() -> IO[bytes]:
    """Keep standard output for frames and point everything else that writes there at standard error.

    Descriptor 1 is duplicated for frames first, then made a copy of descriptor 2, and only then is Python's
    ``sys.stdout`` buffer flushed, so output buffered during imports or registration lands on standard
    error. Output already flushed to descriptor 1 (``print(..., flush=True)``, ``python -u``, a C library)
    can't be recalled: a provider whose imports may write there calls this first, before them. Later calls,
    including the one in :meth:`Provider.run`, return the same stream."""
    with _CLAIM_LOCK:
        if not _CLAIMED:
            frames = os.dup(1)
            os.dup2(2, 1)
            sys.stdout.flush()
            sys.stdout = sys.stderr
            _CLAIMED.append(os.fdopen(frames, "wb", buffering=0))
        return _CLAIMED[0]


def _is_response(message: dict[str, Any]) -> bool:
    """Whether ``message`` is a well-formed response, unknown fields aside (protocol section 9)."""
    definition = "SuccessResponse" if "result" in message else "ErrorResponse"
    return not contract.receive(definition, message)[1]


def _request_id(message: dict[str, Any]) -> int | None:
    value = message.get("id")
    if isinstance(value, int) and framing.is_integer(value) and 1 <= value <= framing.MAX_SAFE_INT:
        return value
    return None


def _where(violation: Any) -> dict[str, str]:
    return {"pointer": violation.pointer, "schemaPath": violation.schema_path}
