"""The conformance cases. Each starts fresh provider processes and fails on the first breach.

The example cases come from the packaged fixtures, which ``tools/gen`` generates from the ``examples`` in
the schema (protocol section 11): every valid example of a message the host sends must be accepted, and
every generated invalid mutation of it refused with the matching protocol error.
"""

from __future__ import annotations

import contextlib
import copy
import hashlib
import json
import shutil
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from functools import cache
from importlib.resources import files
from pathlib import Path
from typing import Any

from .. import contract, framing
from .session import CaseFailure, CaseSkip, Session, Timers, expect_error, started

ALL_FEATURES = ("progress", "artifacts", "project-root", "cancel")
HOST_VERSION = "0.0.0-conformance"
PROPOSED_LIMIT = framing.DEFAULT_MAX_MESSAGE_BYTES
EARLY_NOTIFICATION_WAIT = 0.2
"""How long the kit listens between the initialize reply and ``initialized`` for a premature notification."""


@dataclass(frozen=True)
class Case:
    name: str
    summary: str
    run: Callable[[Kit], str | None]


CASES: list[Case] = []


def case(name: str, summary: str) -> Callable[[Callable[[Kit], str | None]], Callable[[Kit], str | None]]:
    def register(fn: Callable[[Kit], str | None]) -> Callable[[Kit], str | None]:
        CASES.append(Case(name, summary, fn))
        return fn

    return register


@dataclass
class Kit:
    """What every case gets: the command, the kit inputs and a scratch directory for project roots."""

    command: list[str]
    scratch: Path
    env: dict[str, str]
    timers: Timers = field(default_factory=Timers)
    manifest: dict[str, Any] | None = None
    inputs: dict[str, dict[str, Any]] = field(default_factory=dict)
    probe_deadline: float = 0.5
    _roots: int = 0
    _declared: list[str] | None = None

    @contextlib.contextmanager
    def session(self) -> Iterator[Session]:
        self._roots += 1
        root = self.scratch / f"project-{self._roots}"
        root.mkdir(parents=True)
        with started(self.command, root, self.env, self.timers) as session:
            yield session

    def initialize_params(
        self,
        session: Session,
        *,
        features: tuple[str, ...] = ALL_FEATURES,
        versions: tuple[int, int] | None = None,
    ) -> dict[str, Any]:
        low, high = versions or (1, contract.protocol_version())
        params: dict[str, Any] = {
            "protocolVersion": high,
            "minProtocolVersion": low,
            "host": {"name": "benchhand", "version": HOST_VERSION},
            "capabilities": {"hooks": list(contract.HOOK_KINDS), "features": list(features)},
            "limits": {"maxMessageBytes": PROPOSED_LIMIT, "maxInFlight": contract.MAX_IN_FLIGHT_CAP},
        }
        if "project-root" in features:
            params["projectRoot"] = str(session.project_root)
        return params

    def initialize(self, session: Session, **options: Any) -> dict[str, Any]:
        """Run initialize; the reply must be a result. ``initialized`` isn't sent yet."""
        params = self.initialize_params(session, **options)
        session.features = frozenset(params["capabilities"]["features"])
        reply = session.require_response(
            session.request("initialize", params), self.timers.initialize, "initialize"
        )
        if "error" in reply:
            raise CaseFailure(
                f"initialize failed: {reply['error']['data']['code']}: {reply['error']['message']}"
            )
        return reply["result"]

    @contextlib.contextmanager
    def ready(self, **options: Any) -> Iterator[tuple[Session, dict[str, Any]]]:
        """A provider after initialize and initialized (protocol section 2, steps 2 and 3)."""
        with self.session() as session:
            result = self.initialize(session, **options)
            session.initialized(result, PROPOSED_LIMIT)
            yield session, result

    def declared_hooks(self) -> list[str]:
        """The hook methods the provider declares, from one initialize."""
        if self._declared is None:
            with self.ready() as (_, result):
                self._declared = [contract.hook_method(h["kind"], h["id"]) for h in result["hooks"]]
        return self._declared

    def hook_params(self, session: Session, method: str, which: str = "call") -> dict[str, Any]:
        """Params for one call, in a fresh empty ``outDir`` under the session's project root."""
        out_dir = session.project_root / "out" / f"{session.next_id()}"
        out_dir.mkdir(parents=True)
        return {
            "projectRoot": str(session.project_root),
            "outDir": str(out_dir),
            "input": self.input_for(method, which) or {},
        }

    def input_for(self, method: str, which: str) -> dict[str, Any] | None:
        return self.inputs.get(method, {}).get(which)


# Examples ------------------------------------------------------------------------


@cache
def _examples() -> dict[str, dict[str, Any]]:
    path = files("benchhand_contracts") / "examples" / "provider" / "protocol.examples.json"
    cases = json.loads(path.read_text(encoding="utf-8"))["cases"]
    return {entry["schema_id"].rpartition("/")[2]: entry for entry in cases}


def examples(definition: str) -> tuple[list[Any], list[dict[str, Any]]]:
    """The valid examples of ``$defs/<definition>`` and the generated invalid mutations."""
    entry = _examples()[definition]
    return entry["valid"], entry["invalid"]


def _mutation(invalid: dict[str, Any]) -> str:
    return f"{invalid['mutation']} {invalid['pointer']}"


@case("request-examples", "every invalid Request example gets invalid-request; Notification ones get silence")
def request_examples(kit: Kit) -> str:
    _, root_invalid = examples("protocol.schema.json")
    _, request_invalid = examples("Request")
    _, notification_invalid = examples("Notification")
    root_valid, _ = examples("protocol.schema.json")
    requests = [
        m for m in root_invalid if "id" in root_valid[m["example"]] and "method" in root_valid[m["example"]]
    ]
    with kit.ready() as (session, _):
        for invalid in [*requests, *request_invalid]:
            message = invalid["instance"]
            session.send(message, check=False)
            request_id = message.get("id") if isinstance(message.get("id"), int) else None
            if request_id is not None:
                session.pending[request_id] = "x-conformance/invalid"
            reply = _reply_by_id_or_null(session, request_id, f"a Request with {_mutation(invalid)}")
            expect_error(reply, "invalid-request", f"a Request with {_mutation(invalid)}")
        for invalid in notification_invalid:
            session.send(invalid["instance"], check=False)
        session.sentinel()
    return f"{len(requests) + len(request_invalid)} requests, {len(notification_invalid)} notifications"


def _reply_by_id_or_null(session: Session, request_id: int | None, what: str) -> dict[str, Any]:
    """The answer to an invalid request: under its id, or under a null id when the id was unreadable."""
    deadline = time.monotonic() + session.timers.cancel_grace
    while time.monotonic() < deadline:
        if request_id is not None and request_id in session.responses:
            return session.responses.pop(request_id)
        if session.null_id_errors:
            if request_id is not None:
                session.pending.pop(request_id, None)
            return session.null_id_errors.pop(0)
        session.pump(min(deadline, time.monotonic() + 0.05))
    raise CaseFailure(f"provider-timeout: no answer to {what}")


@case(
    "initialize-examples", "the InitializeParams example is accepted and each invalid one gets invalid-params"
)
def initialize_examples(kit: Kit) -> str:
    valid, invalid = examples("InitializeParams")
    for example in valid:
        with kit.session() as session:
            reply = session.require_response(
                session.request("initialize", example), kit.timers.initialize, "initialize"
            )
            if "error" in reply:
                raise CaseFailure(f"the InitializeParams example got {reply['error']['data']['code']}")
    for mutation in invalid:
        with kit.session() as session:
            request_id = session.request("initialize", mutation["instance"], check=False)
            reply = session.require_response(request_id, kit.timers.initialize, "initialize")
            expect_error(reply, "invalid-params", f"InitializeParams with {_mutation(mutation)}")
    return f"{len(valid)} valid, {len(invalid)} invalid"


@case("hook-examples", "each declared hook accepts the HookParamsBase example and refuses each invalid one")
def hook_examples(kit: Kit) -> str:
    valid, invalid = examples("HookParamsBase")
    hooks = kit.declared_hooks()
    with kit.ready() as (session, _):
        for method in hooks:
            for example in valid:
                params = _on_scratch(kit, session, method, example)
                reply = session.call(method, params)
                if "error" in reply and reply["error"]["data"]["code"] in _REFUSALS:
                    raise CaseFailure(
                        f"{method} refused the HookParamsBase example: {reply['error']['message']}"
                    )
            for mutation in invalid:
                reply = session.call(method, mutation["instance"], check=False)
                expect_error(reply, "invalid-params", f"{method} with {_mutation(mutation)}")
    return f"{len(hooks)} hooks, {len(valid)} valid and {len(invalid)} invalid params each"


_REFUSALS = ("invalid-request", "invalid-params", "method-not-found", "internal-error")


def _on_scratch(kit: Kit, session: Session, method: str, example: dict[str, Any]) -> dict[str, Any]:
    """The example with its paths moved onto the session's scratch project, which exists."""
    params = copy.deepcopy(example)
    fresh = kit.hook_params(session, method)
    params["projectRoot"], params["outDir"] = fresh["projectRoot"], fresh["outDir"]
    return params


@case("cancel-examples", "a $/cancelRequest with invalid params, or for an id not in flight, gets no answer")
def cancel_examples(kit: Kit) -> str:
    valid, invalid = examples("CancelParams")
    with kit.ready() as (session, _):
        for mutation in invalid:
            session.notify("$/cancelRequest", mutation["instance"], check=False)
        for example in valid:
            session.notify("$/cancelRequest", {"id": example["id"] + 1000})
        session.sentinel()
    return f"{len(valid)} valid, {len(invalid)} invalid"


# Initialize ------------------------------------------------------------------------


@case("before-initialize", "a request before initialize gets not-initialized, and initialize still works")
def before_initialize(kit: Kit) -> None:
    with kit.session() as session:
        reply = session.require_response(session.request("shutdown"), kit.timers.shutdown, "shutdown")
        expect_error(reply, "not-initialized", "shutdown before initialize")
        params = {"projectRoot": str(session.project_root), "outDir": str(session.project_root), "input": {}}
        reply = session.require_response(
            session.request("kernel/build", params), kit.timers.cancel_grace, "kernel/build"
        )
        expect_error(reply, "not-initialized", "kernel/build before initialize")
        kit.initialize(session)


@case(
    "version-range",
    "a version range with no overlap gets protocol-version-unsupported and the provider's range",
)
def version_range(kit: Kit) -> None:
    beyond = contract.protocol_version() + 1000
    with kit.session() as session:
        params = kit.initialize_params(session, versions=(beyond, beyond))
        reply = session.require_response(
            session.request("initialize", params), kit.timers.initialize, "initialize"
        )
        error = expect_error(reply, "protocol-version-unsupported", f"the version range {beyond}..{beyond}")
        supported = error["data"].get("supported")
        if supported is None:
            raise CaseFailure("protocol-version-unsupported must carry data.supported")
        if supported["min"] <= beyond <= supported["max"]:
            raise CaseFailure(f"data.supported {supported} includes the refused version {beyond}")


@case(
    "initialize", "the reply fixes version, hooks, features and limits, agrees with the manifest, and waits"
)
def initialize(kit: Kit) -> str:
    with kit.session() as session:
        result = kit.initialize(session)
        if result["protocolVersion"] != contract.protocol_version():
            raise CaseFailure(
                f"the highest common version is {contract.protocol_version()}, not {result['protocolVersion']}"
            )
        _check_declaration(result)
        if kit.manifest is not None:
            _check_manifest(kit.manifest, result)
        session.pump(time.monotonic() + EARLY_NOTIFICATION_WAIT)  # a notification here fails the case
        session.initialized(result, PROPOSED_LIMIT)
        session.sentinel()
    hooks = ", ".join(contract.hook_method(h["kind"], h["id"]) for h in result["hooks"])
    return f"hooks {hooks}" + ("; manifest agrees" if kit.manifest is not None else "; no manifest given")


def _check_declaration(result: dict[str, Any]) -> None:
    methods = [contract.hook_method(h["kind"], h["id"]) for h in result["hooks"]]
    unknown = [m for m in methods if m not in contract.HOOK_METHODS]
    if unknown:
        raise CaseFailure(f"declared hooks with no protocol method: {unknown} (section 4: <kind>/<hook>)")
    if len(set(methods)) != len(methods):
        raise CaseFailure(f"a hook is declared twice: {methods}")
    if result["limits"].get("maxMessageBytes", PROPOSED_LIMIT) > PROPOSED_LIMIT:
        raise CaseFailure(f"maxMessageBytes was raised above the proposed {PROPOSED_LIMIT}")


def _check_manifest(manifest: dict[str, Any], result: dict[str, Any]) -> None:
    """Protocol section 3, manifest agreement: the same kinds, no unlisted hooks, the same needs."""
    kinds = {h["kind"] for h in result["hooks"]}
    if kinds != set(manifest["kinds"]):
        raise CaseFailure(
            f"provider-declaration-mismatch: kinds {sorted(kinds)}, manifest {sorted(manifest['kinds'])}"
        )
    listed = {(h["kind"], h["id"]) for h in manifest["hooks"]}
    extra = [h for h in result["hooks"] if (h["kind"], h["id"]) not in listed]
    if extra:
        raise CaseFailure(f"provider-declaration-mismatch: hooks the manifest doesn't list: {extra}")
    if result["needs"] != manifest["needs"]:
        raise CaseFailure(
            f"provider-declaration-mismatch: needs {result['needs']}, manifest {manifest['needs']}"
        )
    if not manifest["protocol"]["min"] <= result["protocolVersion"] <= manifest["protocol"]["max"]:
        raise CaseFailure(f"version {result['protocolVersion']} is outside the manifest's protocol range")


@case(
    "required-features",
    "with no features offered, a provider that requires one gets required-feature-missing",
)
def required_features(kit: Kit) -> str:
    with kit.ready() as (_, result):
        required = result["features"]["required"]
    with kit.session() as session:
        params = kit.initialize_params(session, features=())
        reply = session.require_response(
            session.request("initialize", params), kit.timers.initialize, "initialize"
        )
        if required:
            expect_error(reply, "required-feature-missing", f"a host without {required}")
            return f"requires {required}"
        if "error" in reply:
            raise CaseFailure(
                f"a provider that requires no feature refused a host without any: {reply['error']}"
            )
    return "requires none"


@case(
    "unknown-method",
    "an unknown or undeclared method gets method-not-found; an unknown notification, silence",
)
def unknown_method(kit: Kit) -> str:
    hooks = kit.declared_hooks()
    undeclared = [m for m in contract.HOOK_METHODS if m not in hooks][:1]
    with kit.ready() as (session, _):
        reply = session.require_response(
            session.request("x-conformance/unknown", check=False),
            kit.timers.cancel_grace,
            "an unknown method",
        )
        expect_error(reply, "method-not-found", "an unknown method")
        for method in undeclared:
            reply = session.call(method, kit.hook_params(session, method))
            expect_error(reply, "method-not-found", f"the undeclared hook {method}")
        session.notify("x-conformance/unknown", check=False)
        session.sentinel()
    return f"undeclared hook {undeclared[0]}" if undeclared else "every hook method is declared"


# Calls -------------------------------------------------------------------------------


@case(
    "call", "each hook answers under its deadline; artifacts check out; writes stay in outDir; results repeat"
)
def call(kit: Kit) -> str:
    notes = []
    with kit.ready() as (session, _):
        for method in kit.declared_hooks():
            params = kit.hook_params(session, method)
            first = _checked_call(session, method, params)
            shutil.rmtree(params["outDir"])
            Path(params["outDir"]).mkdir()
            second = _checked_call(session, method, params)
            if (
                "result" in first
                and not first["result"].get("nondeterministic")
                and first != _same_id(second, first)
            ):
                raise CaseFailure(
                    f"{method} gave different results for the same request (section 4, reproducible)"
                )
            notes.append(f"{method}: {_outcome(first)}")
    return "; ".join(notes)


def _same_id(reply: dict[str, Any], like: dict[str, Any]) -> dict[str, Any]:
    return {**reply, "id": like["id"]}


def _outcome(reply: dict[str, Any]) -> str:
    if "error" in reply:
        return f"error {reply['error']['data']['code']}"
    return f"coverage {reply['result']['coverage']['status']}, {len(reply['result']['artifacts'])} artifacts"


def _checked_call(session: Session, method: str, params: dict[str, Any]) -> dict[str, Any]:
    before = _files(session.project_root)
    reply = session.call(method, params)
    out_dir = Path(params["outDir"])
    strays = [p for p in _files(session.project_root) - before if not p.is_relative_to(out_dir)]
    if strays:
        raise CaseFailure(f"{method} wrote outside outDir: {sorted(map(str, strays))[:5]}")
    if "error" in reply:
        if reply["error"]["data"]["code"] in ("internal-error", "invalid-request"):
            raise CaseFailure(f"{method} failed: {reply['error']['message']}")
        return reply
    for artifact in reply["result"]["artifacts"]:
        _check_artifact(method, artifact, out_dir)
    return reply


def _files(root: Path) -> set[Path]:
    return {p for p in root.rglob("*") if not p.is_dir()}


def _check_artifact(method: str, artifact: dict[str, Any], out_dir: Path) -> None:
    """Protocol section 6: the path exists under outDir, and the size and digest match."""
    path = Path(artifact["path"])
    if not path.resolve().is_relative_to(out_dir.resolve()):
        raise CaseFailure(f"provider-output-invalid: {method} artifact {path} is not under outDir")
    if not path.is_file():
        raise CaseFailure(f"provider-output-invalid: {method} artifact {path} doesn't exist")
    data = path.read_bytes()
    if len(data) != artifact["bytes"] or hashlib.sha256(data).hexdigest() != artifact["sha256"]:
        raise CaseFailure(
            f"provider-output-invalid: {method} artifact {path} doesn't match its bytes or sha256"
        )


@case(
    "coverage",
    "a hook given an input outside its coverage returns unknown with a reason, or input-unsupported",
)
def coverage(kit: Kit) -> str:
    hooks = [m for m in kit.declared_hooks() if kit.input_for(m, "outside") is not None]
    if not hooks:
        raise CaseSkip("no `outside` input given for any hook (--inputs)")
    with kit.ready() as (session, _):
        for method in hooks:
            reply = _checked_call(session, method, kit.hook_params(session, method, "outside"))
            if "error" in reply:
                expect_error(reply, "input-unsupported", f"{method} outside its coverage")
            elif reply["result"]["coverage"]["status"] != "unknown":
                raise CaseFailure(
                    f"{method} outside its coverage returned {reply['result']['coverage']['status']}"
                )
    return ", ".join(hooks)


@case("progress-unoffered", "with progress not offered, no $/progress arrives")
def progress_unoffered(kit: Kit) -> None:
    features = tuple(f for f in ALL_FEATURES if f != "progress")
    with kit.ready(features=features) as (session, _):
        for method in kit.declared_hooks():
            _checked_call(session, method, kit.hook_params(session, method))


def _slow_or_call(kit: Kit, method: str) -> str:
    return "slow" if kit.input_for(method, "slow") is not None else "call"


# Cancel, timeout, crash --------------------------------------------------------------------


@case(
    "cancel",
    "a cancelled call is answered within the cancel grace; then the provider serves the next request",
)
def cancel(kit: Kit) -> str:
    method = kit.declared_hooks()[0]
    which = _slow_or_call(kit, method)
    with kit.ready() as (session, _):
        request_id = session.request(method, kit.hook_params(session, method, which))
        reply = session.cancel_and_wait(request_id, f"a cancelled {method}")
        session.sentinel()
    return f"{method} ({which} input): {_outcome(reply)}"


@case("timeout", "a call past its deadline gets $/cancelRequest and is answered within the grace")
def timeout(kit: Kit) -> str:
    method = kit.declared_hooks()[0]
    if kit.input_for(method, "slow") is None:
        raise CaseSkip(f"no `slow` input given for {method} (--inputs), so no call outlives a deadline")
    with kit.ready() as (session, _):
        request_id = session.request(method, kit.hook_params(session, method, "slow"))
        if session.response(request_id, kit.probe_deadline) is not None:
            raise CaseSkip(f"the slow {method} finished within the {kit.probe_deadline:g} s probe deadline")
        reply = session.cancel_and_wait(request_id, f"{method} past a {kit.probe_deadline:g} s deadline")
        session.sentinel()
    return f"{method}: {_outcome(reply)}"


@case("crash", "when the host goes away mid-request (end of input), the provider exits at once")
def crash(kit: Kit) -> str:
    method = kit.declared_hooks()[0]
    with kit.ready() as (session, _):
        session.request(method, kit.hook_params(session, method, _slow_or_call(kit, method)))
        session.close_stdin()
        status = session.wait_exit(kit.timers.exit)
        if status is None:
            raise CaseFailure(f"the provider still ran {kit.timers.exit:g} s after its input closed")
    return f"exit status {status}"


# Framing and shutdown ------------------------------------------------------------------------


def _fatal_frames(limit: int) -> dict[str, bytes]:
    return {
        "a missing Content-Length": b"Content-Type: application/json\r\n\r\n{}",
        "a duplicate Content-Length": b"Content-Length: 2\r\nContent-Length: 2\r\n\r\n{}",
        "a body over maxMessageBytes": b"Content-Length: %d\r\n\r\n" % (limit + 1),
        "a duplicate key": framing.encode_frame(b'{"jsonrpc":"2.0","jsonrpc":"2.0","method":"exit"}'),
        "nesting deeper than 64": framing.encode_frame(
            b'{"jsonrpc":"2.0","method":"x","params":' + b"[" * 64 + b"]" * 64 + b"}"
        ),
    }


@case("framing", "a framing error from the host ends the provider with status 1; bad JSON and batches don't")
def framing_errors(kit: Kit) -> str:
    with kit.ready() as (session, result):
        session.send_bytes(framing.encode_frame(b'{"jsonrpc": "2.0", '))
        expect_error(_null_error(session, "a body that isn't JSON"), "parse-error", "a body that isn't JSON")
        session.send_bytes(framing.encode_frame(b'[{"jsonrpc":"2.0","id":1,"method":"shutdown"}]'))
        expect_error(_null_error(session, "a batch"), "invalid-request", "a batch")
        session.send({"jsonrpc": "2.0", "id": framing.MAX_SAFE_INT + 1, "method": "shutdown"}, check=False)
        expect_error(_null_error(session, "an unsafe integer id"), "invalid-request", "an id above 2^53−1")
        session.sentinel()
        limit = result["limits"].get("maxMessageBytes", PROPOSED_LIMIT)
    frames = _fatal_frames(limit)
    for what, raw in frames.items():
        with kit.ready() as (session, _):
            session.send_bytes(raw)
            status = session.wait_exit(kit.timers.exit)
            if status != 1:
                raise CaseFailure(f"{what} must end the provider with status 1, not {status}")
            session.expect_no_more_output(kit.timers.exit, what)
    return f"3 recoverable, {len(frames)} fatal"


def _null_error(session: Session, what: str) -> dict[str, Any]:
    deadline = time.monotonic() + session.timers.cancel_grace
    while not session.null_id_errors:
        if not session.pump(deadline):
            raise CaseFailure(f"provider-timeout: no answer to {what}")
    return session.null_id_errors.pop(0)


@case("shutdown", "shutdown answers null, a later request invalid-request, exit gives 0; exit alone gives 1")
def shutdown(kit: Kit) -> None:
    with kit.ready() as (session, _):
        reply = session.require_response(session.request("shutdown"), kit.timers.shutdown, "shutdown")
        if "error" in reply:
            raise CaseFailure(f"shutdown failed: {reply['error']['message']}")
        reply = session.require_response(
            session.request("shutdown"), kit.timers.shutdown, "a second shutdown"
        )
        expect_error(reply, "invalid-request", "a request after shutdown")
        session.notify("exit")
        status = session.wait_exit(kit.timers.exit)
        if status != 0:
            raise CaseFailure(f"exit after shutdown must give status 0, not {status}")
    with kit.ready() as (session, _):
        session.notify("exit")
        status = session.wait_exit(kit.timers.exit)
        if status != 1:
            raise CaseFailure(f"exit without shutdown must give status 1, not {status}")
