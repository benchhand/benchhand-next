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
- **Recovering the bytes**: the reader parses the line once with `json.loads(object_pairs_hook=..., parse_constant=
  ...)`, which keeps duplicate pairs and `NaN` tokens, and writes the `arguments` member back as bytes from those
  pairs. That isn't a byte copy of the line, but it keeps every duplicate key and non-finite value that the chain
  must refuse, which is what FR-015 is for (assumption, to be shown by the B2 tests).
- **Over the bound**: the reader stops buffering at the bound, discards to the end of the line, writes one stderr
  line with no content from the request, and keeps serving. It answers a JSON-RPC error only when the kept 64 KiB
  prefix shows a top-level `id` (the edge case of the spec). Arguments between the chain's bound and the request
  bound reach the chain, which refuses them with its audit entry (FR-038).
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
  body, the call completes with its audit entry, and the response is dropped (FR-020).
- **Open point**: the chain's steps and bodies must be safe in threads. The audit step locks its file (011 FR-068).
  The job service and the state database are checked in B2 and B5, and a body that isn't safe is serialised behind
  its own lock, never by lowering the budget to 1.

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
  to bind anything to.
- **SDK header validation**: on 2026-07-28 HTTP the SDK checks `Mcp-Param-*` headers against the tool's input
  schema before middleware (`server/_streamable_http_modern.py:343`). The server sets `get_tool_input_schema` to
  return `None`, so that check never refuses a call the chain hasn't seen.
- **Sources**: ADR-0010; design plan §3; the MCP transport rules that a local server binds to localhost and checks
  `Origin`.
- **Not here**: a listen address, TLS and remote tokens (bead `bhn-3ca0.2`).

## R8. Project resolution

- **Decision**: a folder holds a record when `ProjectLayout(root).design` holds the product file, spec 003's rule.
  Each candidate is resolved with `Path.resolve(strict=True)` before the test, so a symlinked folder binds its
  target (ported case, plan). Roots arrive as `file://` URIs; any other scheme is ignored. Resolution runs at
  start for `--project` and the working directory, and again on the first call after the client sends its roots.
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

- **Decision**: one task group owns the transport and the calls. End of input or SIGTERM, SIGINT or SIGHUP stops
  intake, waits up to `server.shutdown_grace_s` for calls in flight, then closes the job service (spec 004, which
  ends every process group) and the provider host (spec 010), and exits 0. A second signal skips the wait.
- **Rationale**: ADR-0004 and 004 FR-031. The SDK diverts file descriptor 1 to stderr while it serves
  (`server/stdio.py:178`), and the reader of R2 does the same for 0, so a child process can't write to the wire
  (FR-005).
