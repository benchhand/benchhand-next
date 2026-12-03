<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# Research: MCP server

Facts about the SDK come from `mcp` 2.3.0 and `mcp-types` 2.3.0 in the local uv cache, the version the probe pins.
Each is rechecked when the dependency is added.

## R1. Which SDK layer serves the tools

- **Decision**: the low-level `mcp.server.lowlevel.Server`, with one `tools/call` handler and one `tools/list`
  handler for every tool. FastMCP and the `mcpserver` decorated tools aren't used.
- **Facts**: the low-level server validates the request's params against `CallToolRequestParams` and hands the
  handler `arguments: dict[str, Any] | None` (`mcp_types/_types.py:1449`). It doesn't check the arguments against
  the tool's input schema or the result against its output schema: no `jsonschema` call is in
  `server/lowlevel/server.py`, and `validate_input` from 1.x is gone. The decorated tools build pydantic models
  from function signatures, which can coerce (011 research R13).
- **Rationale**: validation is the chain's (011 FR-036). A second check answers some calls with an SDK
  error instead of an envelope.
- **Alternatives**: FastMCP with `validate_input=False`. Rejected: it still builds argument models.

## R2. The original argument bytes and the request bound

- **Decision**: benchhand owns the input side of the stdio transport. Its reader claims file descriptor 0 the same
  way the SDK does (a private duplicate, `/dev/null` on 0), reads one line at a time up to `server.max_request_bytes`,
  and for each `tools/call` keeps the original bytes of the `arguments` member, keyed by connection and request id.
  It then hands the SDK the parsed `SessionMessage`, as `stdio_server` does. The call handler takes the kept bytes
  and passes them to `Chain.call`. The write side stays the SDK's.
- **Facts**: the SDK's `stdio_server` reads `async for line in stdin` with no bound and parses each line with
  `jsonrpc_message_adapter.validate_json` (`server/stdio.py:187`). A duplicate key keeps its last value there, so
  the chain's duplicate-key refusal (011 FR-067) can't see it. `stdio_server` takes its own `stdin` stream, so a
  replacement reader fits its interface.
- **Recovering the bytes**: the reader keeps the line as received and finds the span of the `arguments` value in
  it with a structural scan of the JSON-RPC envelope. The scan tracks string, escape and nesting state and records
  the start and end offsets of `params.arguments`. The kept bytes are that slice of the line, byte for byte, with
  the client's whitespace, escapes, duplicate keys and non-finite tokens as sent. Nothing is re-serialised, so the
  chain's argument bound (011 FR-069) counts the bytes the client sent. When the envelope repeats `params` or
  `arguments`, the slice is the last occurrence, the one the SDK's parse dispatches, so the name and the bytes
  belong to one call. The SDK then parses the line for its own dispatch, unchanged.
- **Two bounds, tested apart**: the transport bound (`server.max_request_bytes`) applies to the whole line, and the
  chain's argument bound to the slice. The B2 tests cover each one alone:
  - a line of exactly the transport bound is read, and one byte more is refused at the edge;
  - an `arguments` slice one byte over the chain's bound, inside the transport bound, gets the chain's audited
    `chain.validation.arguments_too_large` refusal;
  - a whitespace-heavy `arguments` value whose compact form is under the chain's bound and whose sent form is over
    it is refused by the chain, which shows that the sent bytes are counted;
  - the slice equals the sent bytes for values with escapes, duplicate keys and `NaN`.
- **Over the bound**: the reader stops buffering at the bound, discards to the end of the line, writes one stderr
  line with no content from the request, and keeps serving. It answers a JSON-RPC error only when the kept 64 KiB
  prefix shows a top-level `id` (the edge case of the spec). Arguments between the chain's bound and the request
  bound reach the chain, which refuses them with its audit entry (FR-038).
- **The 64 KiB prefix is a bounded tradeoff**: an over-bound request whose `id` comes after its first 64 KiB gets no
  reply, and its client sees its own timeout. The server's memory for that line stays at the bound, and the line
  ends at the next newline, so the next request is read normally. A B2 test sends an over-bound line with its `id`
  past the prefix, then a valid request, and checks that only the valid one is answered.
- **Keeping the framing narrow**: the reader owns only the line read, the bound and the slice. Dispatch, result
  writing and the write side stay the SDK's, and each SDK bump reruns the transport conformance of B7 (R10).
- **FR-016's gap** then applies only where a transport gives no bytes: none in Phase 3 over stdio, and HTTP gets
  the same treatment from the request body (R7). The phase doc names the gap in any case.
- **Alternatives**: the SDK's reader with the gap of FR-016 everywhere. Rejected: FR-038 needs a bounded read on
  stdio anyway, and the same reader then gives the bytes almost for free.

## R3. The binding seam

- **Decision**: `benchhand_core.middleware.bound.bound_registry(enabled_flags, ports)` returns the loaded
  `ToolRegistry`. It imports `benchhand_core.tools.bindings` inside the function, and that module builds the
  name-to-body table and calls `ToolRegistry.load`. `ports` holds what a body needs from its edge: the session's
  project binding and the job service (data-model.md).
- **Facts**: the import rule (`tests/test_call_path_imports.py`) counts a module that calls `ToolRegistry.load` or
  any module under `benchhand_core.tools` as a body module, and doesn't walk into `benchhand_core.middleware`, the
  gate. The edge packages are `benchhand` and `benchhand-server`.
- **Rationale**: the server and `debug call` both import only the gate, so the rule passes without a new
  exception, and 009 plan M13 gets its library call. Ports keep the edge's state, such as the session, out of
  `CallContext`, whose fields spec 011 fixes.
- **Alternatives**: entry points that load bodies by name. Rejected: they hide the table from the import rule and
  from review.

## R4. Running a synchronous chain in an async server

- **Decision**: each call runs `Chain.call` in a worker thread through `anyio.to_thread.run_sync`, with
  `abandon_on_cancel=False` and a `CapacityLimiter` of `server.max_in_flight_calls`. A counter in front of the
  limiter refuses a call when `server.max_waiting_calls` are already waiting (FR-039). The waiting calls keep
  arrival order because the limiter is fair (anyio documents FIFO borrowing; to be shown by a test).
- **Rationale**: `Chain.call` is synchronous. With `abandon_on_cancel=False`, a client cancel doesn't stop the
  body, the call completes with its audit entry, and the response is dropped (FR-020). Shutdown isn't a client
  cancel and doesn't wait on these workers past the grace (R11).
- **Connection ownership**: an SQLite connection is used only in the thread that opened it. `sqlite3.connect` runs
  with its default `check_same_thread`, and the state database opens its connections that way
  (`packages/benchhand-core/src/benchhand_core/storage/state.py:676`). A lock serialises use but doesn't move a
  connection between threads, so the server never shares one across worker threads:
  - the job service, with its journal connection, lives on one dedicated job thread that the server starts. The
    `JobServicePort` hands each operation to that thread and waits for its answer, so every job operation from any
    worker thread runs on the thread that owns the connection (data-model.md);
  - any other body that opens the state database opens, uses and closes its connection inside its call, in the
    worker thread that runs the call (spec 003's rule for its owners).
  The audit step locks its file (011 FR-068). A B5 test runs `jobs.status`, `jobs.result` and `jobs.cancel` from
  `server.max_in_flight_calls` worker threads at once on live jobs, and checks every answer and that no
  `sqlite3.ProgrammingError` is raised.

## R5. Result delivery

- **Decision**: one `CallToolResult` with `structuredContent` set to the envelope, one `TextContent` holding the
  same envelope as compact JSON (`separators=(",", ":")`), and `isError` true exactly for status `error`
  (FR-021 to FR-023). Both come from one serialisation of the envelope.
- **Rationale**: owner clarify Q4. A host that shows text only gets every field.

## R6. Telemetry

- **Decision**: the server removes the SDK's `OpenTelemetryMiddleware` from `Server.middleware`. Spec 011's
  telemetry slot stays a pass-through in Phase 3 (011 research R14). No exporter ships.
- **Facts**: the SDK installs `OpenTelemetryMiddleware` by default and documents it as a no-op until an exporter
  is installed (`server/lowlevel/server.py:445`). It depends on `opentelemetry-api`.
- **Rationale**: FR-043 allows only the 011 FR-066 allowlist out, and only with an exporter the user's own file
  turns on. A default span per message would leave the boundary to whatever exporter the environment provides.
- **Later**: an exporter, when the owner wants one, fills 011's slot with the allowlist fields.

## R7. Loopback HTTP

- **Decision**: `--http` serves the SDK's streamable HTTP app under uvicorn on `127.0.0.1` with an ephemeral port.
  Three ASGI layers run before any MCP handling, in this order:
  1. the SDK's `TransportSecuritySettings` with DNS-rebinding protection on, `allowed_hosts` set to
     `127.0.0.1:<port>` and `localhost:<port>`, and `allowed_origins` to the same with `http://`;
  2. a bearer check that compares the `Authorization` header with the token in constant time;
  3. the bounded body reader of R2, which keeps the argument bytes.
- **Token**: 32 bytes from `secrets.token_urlsafe`, written to `server/<pid>.token` in the user's state folder
  (`platformdirs`), mode 0600, removed at exit. stderr prints the URL and the file path, never the token.
- **Session**: one per process (FR-050). With the 2026-07-28 stateless envelope there is no per-client MCP session
  to bind anything to. A client's capabilities and identity on that revision come from each request's own metadata
  and live only for that request. An initialisation profile is kept only for a legacy logical MCP session: the
  stdio connection, or one `Mcp-Session-Id` on an earlier HTTP revision. It is never keyed by TCP connection
  (data-model.md).
- **SDK header validation**: on 2026-07-28 HTTP the SDK checks `Mcp-Param-*` headers against the tool's input
  schema before middleware (`server/_streamable_http_modern.py:343`). The server sets `get_tool_input_schema` to
  return `None`, so that check never refuses a call the chain hasn't seen.
- **No header-mirrored parameters**: that check is the only place the SDK reads `x-mcp-header` annotations
  (`shared/inbound.py:69`). Turning it off is safe only while no published tool declares one, so the plan requires
  that no bundled input schema carries `x-mcp-header`, and a B6 test walks every bundled schema to show it. This
  option is chosen over keeping the SDK's check for annotated tools, because that check answers a mismatch with an
  HTTP 400 before the chain, without an envelope or an audit entry (FR-017, 011 FR-036). A tool that needs a
  mirrored header reopens this decision.
- **Sources**: ADR-0010; design plan §3; the MCP transport rules that a local server binds to localhost and checks
  `Origin`.
- **Not here**: a listen address, TLS and remote tokens (bead `bhn-3ca0.2`).

## R8. Project resolution

- **Decision**: a folder holds a record when `ProjectLayout(root).design` holds the product file, spec 003's rule.
  Each candidate is resolved with `Path.resolve(strict=True)` before the test, so a symlinked folder binds its
  target (ported case, plan). Roots arrive as `file://` URIs; any other scheme is ignored.
- **Order of binding**: `--project` binds at start. The working directory never binds at start, because a client
  root that holds a record outranks it (FR-026). Resolution after start runs in this order:
  1. root discovery runs outside any tool call, right after initialisation. On a legacy revision the server sends
     one `roots/list` request after the client's `initialized` notification, when the client advertised `roots`,
     and again on `notifications/roots/list_changed` while nothing is bound. On 2026-07-28 the roots come with
     the request's own metadata.
  2. discovery is complete when that answer arrives, and unavailable when the client advertised no `roots`, the
     request fails, or it takes longer than one call's wait. Only then does the working directory bind, as the
     fallback of FR-026's third step.
  3. a tool call that arrives before discovery ends waits for it, within that same bound, so it never binds the
     working directory ahead of a root.
  A B3 test has a client advertise `roots` and answer late with a root that holds a record, while the working
  directory holds another record; the root wins. A second test has a client with no `roots` capability bind the
  working directory.
- **Spec 014's own back channel**: the `roots/list` request goes out between calls, never inside one, so FR-009's
  rule against a request in the middle of a call holds.
- **Read-only state**: from Codex's `codex/sandbox-state` experimental capability when present, else false.
  Reported only (FR-029).

## R9. `contracts.describe` and its resources

- **Decision**: the body reads the schemas bundled in `benchhand_contracts` and nothing else. A schema resource is
  `schema://<dir>/<name>` for `<dir>/<name>.schema.json`. An accepted-values resource is a template
  `values://<dir>/<name>{pointer}`, where the pointer names a property whose schema is an `enum` or a union of
  `const` values. The payload carries the schema's digest from
  `benchhand_core.record.evidence.fingerprints.digest`.
- **Rationale**: the bundled schemas are what every listing already serves (FR-011), so the resource and the
  listing can't disagree. The URI schemes are reversible until the contracts go to `1.0.0`.

## R10. The dependency

- **Decision**: `mcp==2.3.0`, exact, in `packages/benchhand` only. Renovate proposes each bump, and each bump reruns
  B7 and rechecks R1, R2 and R7. The pin and its transitive dependencies (`starlette`, `uvicorn`, `pyjwt`,
  `opentelemetry-api`) wait on the owner's go-ahead at implement, bead `bhn-3ca0.speckit.implement.1`.
- **Facts**: `mcp` 2.3.0 is MIT. Its server middleware interface is marked provisional in 2.x
  (`server/lowlevel/server.py:448`), which is why the pin is exact.
- **Licences**: `tests/test_package_licences.py` checks the new transitive packages when the dependency is added.

## R11. Shutdown

- **Decision**: shutdown and client cancellation are separate paths.
  - A client cancel only drops the response of its call (R4, FR-020).
  - Shutdown starts on end of input, or on SIGTERM, SIGINT or SIGHUP. It stops intake and waits for calls in
    flight on a counter, not by joining their workers, for at most `server.shutdown_grace_s`.
  - At the end of the grace, whether or not a worker shielded by `abandon_on_cancel=False` is still blocked, it
    closes the job service on its job thread (spec 004, which ends every process group) and the provider host
    (spec 010). It writes one stderr line per abandoned call, naming only the tool, then flushes and exits 0 with
    `os._exit`. The interpreter's join of worker threads at exit would otherwise wait on the blocked worker.
  - A second signal skips the wait.
  - An abandoned call has no audit entry; the phase doc names that gap beside FR-039's.
- **Bound on the cleanup**: job operations on the job thread are bounded by the journal's writer wait (spec 004), so
  a blocked tool body can't hold the job thread, and the close starts within that bound after the grace
  (assumption, shown by the test below).
- **Test**: a B2 lifecycle test registers a fixture body that blocks on an event it never gets, starts a job and a
  provider, calls the body, then sends SIGTERM. The process exits 0 within the grace plus 5 s, and no process of the
  session remains (SC-005).
- **Rationale**: ADR-0004 and 004 FR-031. The SDK diverts file descriptor 1 to stderr while it serves
  (`server/stdio.py:178`), and the reader of R2 does the same for 0, so a child process can't write to the wire
  (FR-005).
