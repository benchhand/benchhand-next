<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# Quickstart: validating the MCP server

Each scenario names the block that makes it pass, the command, and the outcome. Shapes are in
[data-model.md](data-model.md), and the reasons are in [research.md](research.md).

## Prerequisites

- `uv sync --all-packages` in the repository root.
- A synthetic project fixture under `packages/benchhand/tests/fixtures/`, or a copy of the public lamp-arm record for
  the phase review. No test-project data.

## Scenarios

| # | Block | Command | Expected |
| --- | --- | --- | --- |
| 1 | B1 | `uv run pytest -q tests/test_call_path_imports.py` | Passes with the server modules in the walk; `bound_registry()` is the only route to a body. |
| 2 | B1 | `uv run pytest -q packages/benchhand-core/tests/config/test_limits.py` | The four `server.*` entries are listed with the defaults, minima and ceilings of data-model.md. |
| 3 | B2 | `uv run pytest -q packages/benchhand/tests/api/test_server_stdio.py` | A scripted client starts the server as a child, `initialize` returns spec 008's instructions byte for byte, `tools/list` equals the `mcp` view with the bundled schemas, and one call returns the envelope as structured content and as equal text. |
| 4 | B2 | same file, `-k refused_start` | A fixture registry with a body lacking a descriptor: the process exits non-zero, stderr names the finding code, and no tool is listed. |
| 5 | B2 | `uv run pytest -q packages/benchhand/tests/server/test_stdio_reader.py` | A request of exactly `server.max_request_bytes` is read, one byte more is refused with the server still serving; a duplicate key in `arguments` reaches the chain and gets its refusal. |
| 6 | B2 | `uv run pytest -q packages/benchhand/tests/api/test_server_lifecycle.py` | End of input, SIGTERM and SIGINT each leave no process of the session 15 s later. |
| 7 | B3 | `uv run pytest -q packages/benchhand/tests/api/test_project_session.py` | `--project`, one root, the working directory and `project.open` each bind with their source; a second folder is refused and the binding stays. |
| 8 | B3 | same file, `-k describe` | `schema://record/part` equals `contracts.describe` for that `$id`; an unknown `$id` is refused. |
| 9 | B4 | `uv run pytest -q packages/benchhand/tests/api/test_guide_resources.py` | `guide://stage/ground` equals `flow.guide` with `stage` `ground` (ruling D1). Before spec 008's `stage` argument lands (`STUB(bhn-rfso)`), the current stage's resource equals `flow.guide` and another stage is refused. |
| 10 | B5 | `uv run pytest -q packages/benchhand/tests/api/test_jobs_tools.py` | A job's starting call is dropped, a new client fetches its status and result by id, and the outer `jobs.result` has its own audit entry while the inner digest is unchanged. With the flag `jobs-start` off (ruling D2), and once spec 004's flag replaces `STUB(bhn-xh0h)`, `jobs.start` is not in `tools/list` and a call to it is refused. |
| 11 | B6 | `uv run pytest -q packages/benchhand/tests/api/test_server_http.py` | Two clients share one session; a request with no token, a foreign `Host` or a foreign `Origin` is refused before MCP handling; the token never appears on stderr. |
| 12 | B7 | `uv run pytest -q packages/benchhand/tests/api/test_server_conformance.py` | Every tool of the `mcp` view, once valid and once invalid, on each supported protocol revision: an envelope that validates, its audit entry and its stamp, and no protocol error. The seeded secret is found nowhere outside its result. |

## By hand, for the phase review

1. `uv run benchhand mcp --project <copy of a record>` from a terminal, with a client such as the MCP inspector
   attached over stdio.
2. Call `project.open`, `flow.guide` and one record write, then approve one gate in chat with `flow.transition`
   (SC-010).
3. Close stdin and check that no process remains.
4. Record the timings of SC-004 and SC-005 in `docs/phases/phase-3.md`, with the named gaps: FR-016 where a
   transport keeps no bytes, and the unaudited `server.busy` refusal of FR-039.
