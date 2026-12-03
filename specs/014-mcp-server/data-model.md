<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# Data model: MCP server

Two kinds of entity: the contracts this spec owns under `contracts/`, and the in-memory state of the server, which
has no contract because nothing outside the process reads it.

## Contracts

### `ProjectOpenInput` and `ProjectOpenPayload`

Source: `contracts/server/project-open.tsp`, new at `0.1.0`, provisional (C1).

| Field | Meaning | Rule | FR |
| --- | --- | --- | --- |
| `folder` (input) | the folder to bind | optional; absolute path; a closed object otherwise | FR-027 |
| `root` (payload) | the bound project's folder | absent when no project is bound | FR-027 |
| `source` (payload) | what set it | `option`, `root`, `working_directory` or `project_open` | FR-027 |
| `read_only` (payload) | the host reports a read-only sandbox | boolean | FR-029 |

Refusals are envelopes with status `refused` (FR-028): a folder with no record, and a folder other than the bound
project. The descriptor:

| Field | Value |
| --- | --- |
| name | `project.open` |
| access | `read` |
| stage-gate class | `none` |
| execution mode | `sync` |
| phase | 3 |
| flag | none |
| annotations | read-only, not destructive, idempotent, closed world |

### `DescribeInput` and `DescribePayload`

Source: `contracts/server/contracts-describe.tsp`, new at `0.1.0`, provisional (C2).

| Field | Meaning | Rule | FR |
| --- | --- | --- | --- |
| `schema_id` (input) | a published schema's `$id` | required; matches the published `$id` pattern | FR-048 |
| `field` (input) | a JSON Pointer into that schema to an enumerated property | optional | FR-048 |
| `schema_id` (payload) | the schema described | as asked | FR-048 |
| `version` (payload) | its `x-version` | semver | FR-048 |
| `digest` (payload) | sha256 of the schema, from the shared digest helper | sha256 pattern | FR-048 |
| `schema` (payload) | the whole published schema | present without `field` | FR-048 |
| `values` (payload) | the accepted values of `field`, in schema order | present with `field` | FR-048 |

The descriptor is `contracts.describe`, `read`, `none`, `sync`, phase 3, no flag, read-only, idempotent and closed
world. An unknown `$id`, or a `field` that isn't an enumerated property, is `refused` with `flow.guide` as the next
action.

### `ServerSettings`, the `server` table

Source: `contracts/config/benchhand.tsp`, a minor bump (C3). Each field is a limit entry in spec 009's registry,
owner `014-mcp-server`, `project may raise` false (FR-040). The ceiling is the registry's derived one, 16 times the
default, which matches the spec's numbers.

| Entry | Unit | Default | Minimum | Ceiling | FR |
| --- | --- | --- | --- | --- | --- |
| `server.max_request_bytes` | bytes | 2 MiB | 1 MiB | 32 MiB | FR-038 |
| `server.max_in_flight_calls` | entries | 8 | 1 | 64 (stated) | FR-039 |
| `server.max_waiting_calls` | entries | 64 | 0 | 1024 | FR-039 |
| `server.shutdown_grace_s` | seconds | 10 | 1 | 160 | FR-006 |

`server.max_in_flight_calls` would derive a ceiling of 128. The spec says 64, so the entry states 64 as its
ceiling.
At start the server also refuses a `server.max_request_bytes` below the chain's argument bound in force plus 64 KiB
(FR-038). That bound comes from a `--limit` or the user's file, so the contract's static minimum can't express it.

## Server state (memory only)

### ServerSession

One per process (FR-025, FR-050).

- `session_id`: 32 random bytes, URL-safe, made at start. It holds no path, time or count.
- `binding`: the ProjectBinding, or none.
- `clients`: one ClientProfile per connection. stdio has one connection, and HTTP may have several (plan M7).
- `read_only`: from the client profile that reported a sandbox state.
- `shutting_down`: set once, at the first end signal.

### ProjectBinding

- `root`: the resolved folder.
- `source`: as in `ProjectOpenPayload`.

State transitions: unbound → bound, once. Bound → bound accepts only the same folder. Nothing unbinds; the session
ends with the process.

### ClientProfile

- `protocol_version`: the negotiated revision.
- `capabilities`: as advertised, from `initialize` or from each request on 2026-07-28.
- `client_info`: name and version.
- `override`: the known-host correction, if any, from one table (FR-008).

### RequestBudget

The four `server.*` values in force, read once at start from the limit registry.

### ToolPorts

What `bound_registry()` hands the bodies (research R3). Each is a protocol defined in `benchhand_core.tools.ports`,
implemented by the edge:

- `ProjectSession`: `binding()` and `bind(folder)`, used by `project.open`;
- `JobServicePort`: the process's job service, used by the four job bodies. `jobs.start`'s body is bound behind the
  flag `jobs-start` on its descriptor (ruling D2; `STUB(bhn-xh0h)` until spec 004's flag lands);
- `debug call` passes a one-shot session with no binding change after start.

### Baseline table

One row per resource or prompt: its URI or name, the baseline tool, and how its arguments map to the tool's input.
A row is listed only when its tool is in the `mcp` view (FR-030).

| Resource or prompt | Baseline tool | Block |
| --- | --- | --- |
| `schema://<dir>/<name>` | `contracts.describe` | B3 |
| `values://<dir>/<name>{pointer}` | `contracts.describe` | B3 |
| `guide://stage/<stage>` | `flow.guide`, with `stage` set to `<stage>` (ruling D1; current stage only under `STUB(bhn-rfso)` until spec 008's argument lands) | B4 |
| prompt `stage` (`/benchhand:stage`) | `flow.guide`, the same mapping | B4 |
| the record resources | `record.read` (epic `bhn-32ac`) | B4b |

## Telemetry boundary

The fields that may leave the process are spec 011 FR-066's telemetry allowlist: tool name, access, class, status,
finding codes, duration and `cached`. Phase 3 ships no exporter, and the SDK's own span middleware is removed
(research R6).
