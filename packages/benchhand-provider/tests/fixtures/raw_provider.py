"""A provider written straight on stdio, without the runtime, with one protocol violation chosen by
``argv[1]``. Each mode is a defect the runtime itself prevents, so only a hand-written provider (or one in
another language) can make it; the kit must fail every one.

Without a defect it serves ``initialize``, ``shutdown``, ``exit`` and ``cli/run``: an input with ``sleep``
waits for a cancel, anything else returns at once with no artifacts.
"""

from __future__ import annotations

import os
import sys
import threading
import time
from pathlib import Path
from typing import Any

from benchhand_provider import contract, framing

MODE = sys.argv[1]
OUT = os.fdopen(os.dup(1), "wb", buffering=0)
WRITE = threading.Lock()
CANCELLED: dict[int, threading.Event] = {}
WORKERS: list[threading.Thread] = []
STATE = {"shutdown": False}
LEFTOVERS: list[Path] = []
IN_FLIGHT = [0]
OVERLAP_ACCEPTED = 4
"""In ``rejects-fifth`` the provider declares 16 in flight but takes only this many."""


def send(message: dict[str, Any]) -> None:
    with WRITE:
        OUT.write(framing.encode_frame(framing.dumps(message)))


def error(request_id: Any, code: str) -> dict[str, Any]:
    number = contract.error_codes()[code] - (1 if MODE == "wrong-error-code" else 0)
    return {
        "jsonrpc": "2.0",
        "id": request_id,
        "error": {"code": number, "message": code, "data": {"code": code}},
    }


def result(request_id: int, output: Any = None) -> dict[str, Any]:
    body: dict[str, Any] = {"coverage": {"status": "pass"}, "artifacts": []}
    if output is not None:
        body["output"] = output
    wire_id: Any = float(request_id) if MODE == "float-id" else request_id
    return {"jsonrpc": "2.0", "id": wire_id, "result": body}


def initialize_result(request_id: int) -> dict[str, Any]:
    in_flight = {"no-max-in-flight": None, "rejects-fifth": 16}.get(MODE, 4)
    limits = {} if in_flight is None else {"maxInFlight": in_flight}
    return {
        "jsonrpc": "2.0",
        "id": request_id,
        "result": {
            "protocolVersion": 1,
            "provider": {"name": "raw", "version": "0.0.0"},
            "hooks": [{"kind": "cli", "id": "run"}],
            "features": {"required": [], "optional": ["progress", "artifacts", "cancel"]},
            "limits": limits,
            "needs": {"freecad": False, "chromium": False, "network": False},
        },
    }


def cancelled_reply(request_id: int, out_dir: Path) -> None:
    if MODE == "late-cancel":
        time.sleep(contract.CANCEL_GRACE_SECONDS + 1)  # past the host's cancel grace
    if MODE == "delete-after-cancel":
        partial = out_dir / "partial.txt"
        partial.write_text("partial output", encoding="utf-8")
        LEFTOVERS.append(partial)  # removed once the next request arrives, after the reply was read
    send(error(request_id, "request-cancelled"))
    if MODE == "duplicate-reply":
        send(result(request_id))
    if MODE == "work-after-cancel":
        time.sleep(0.2)  # kept working after answering, then wrote its output
        (out_dir / "late.txt").write_text("written after the reply", encoding="utf-8")


def hook(request_id: int, params: dict[str, Any]) -> None:
    out_dir = Path(params["outDir"])
    event = CANCELLED[request_id]
    if MODE == "rejects-fifth" and params["input"].get("barrier"):
        IN_FLIGHT[0] += 1
        if IN_FLIGHT[0] > OVERLAP_ACCEPTED:
            send(error(request_id, "internal-error"))
            return
        event.wait(60)  # the barrier never fills
        cancelled_reply(request_id, out_dir)
        return
    if params["input"].get("sleep"):
        if MODE == "log-flood":
            while True:  # ignores the deadline and the cancel, but never stops talking
                send({"jsonrpc": "2.0", "method": "$/log", "params": {"level": "info", "message": "working"}})
                time.sleep(0.02)
        event.wait(60)
        cancelled_reply(request_id, out_dir)
        return
    if MODE == "unknown-notification":  # a protocol method, but not one a provider may send (section 5)
        send({"jsonrpc": "2.0", "method": "$/cancelRequest", "params": {"id": request_id}})
    if MODE == "sends-request":
        send({"jsonrpc": "2.0", "id": 1, "method": "$/log", "params": {}})
    send(result(request_id, {"n": 2**53} if MODE == "unsafe-int-output" else None))
    if MODE == "progress-after-reply":
        send({"jsonrpc": "2.0", "method": "$/progress", "params": {"id": request_id, "fraction": 1.0}})
    if MODE == "unsolicited-null-error":
        send(error(None, "internal-error"))


def on_shutdown(request_id: int) -> None:
    STATE["shutdown"] = True
    if MODE == "reply-after-shutdown":
        send({"jsonrpc": "2.0", "id": request_id, "result": None})
        for event in CANCELLED.values():
            event.set()
        return
    if MODE == "progress-after-shutdown":  # abandons its calls, then still reports on them
        send({"jsonrpc": "2.0", "id": request_id, "result": None})
        for pending in list(CANCELLED):
            send({"jsonrpc": "2.0", "method": "$/progress", "params": {"id": pending, "message": "still"}})
        return
    for event in CANCELLED.values():
        event.set()
    for worker in WORKERS:
        worker.join(5)
    send({"jsonrpc": "2.0", "id": request_id, "result": None})


def on_request(message: dict[str, Any]) -> None:
    request_id, method = message["id"], message["method"]
    if method == "initialize":
        send(initialize_result(request_id))
        if MODE == "early-notify":
            send({"jsonrpc": "2.0", "method": "$/log", "params": {"level": "info", "message": "too early"}})
        if MODE == "close-stdout":
            OUT.close()
            os.close(1)
            time.sleep(3600)  # still running, reading nothing
    elif method == "shutdown":
        on_shutdown(request_id)
    elif method == "cli/run":
        CANCELLED[request_id] = threading.Event()
        worker = threading.Thread(target=hook, args=(request_id, message["params"]), daemon=True)
        WORKERS.append(worker)
        worker.start()
    else:
        for leftover in LEFTOVERS:
            leftover.unlink()
        LEFTOVERS.clear()
        send(error(request_id, "method-not-found"))


def main() -> int:
    stdin = sys.stdin.buffer
    while True:
        body = framing.read_frame(stdin, lambda: framing.DEFAULT_MAX_MESSAGE_BYTES)
        if body is None:
            return 0 if STATE["shutdown"] else 1
        message = framing.loads_strict(body)
        if "id" in message and "method" in message:
            on_request(message)
        elif message.get("method") == "exit":
            return 0 if STATE["shutdown"] else 1
        elif message.get("method") == "$/cancelRequest":
            event = CANCELLED.get(message["params"]["id"])
            if event is not None:
                event.set()


if __name__ == "__main__":
    os._exit(main())
