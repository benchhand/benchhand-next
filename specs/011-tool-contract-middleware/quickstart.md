<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# Quickstart: validating the tool contract and middleware

**Spec**: [spec.md](spec.md) | **Plan**: [plan.md](plan.md) | **Data model**: [data-model.md](data-model.md)

Each scenario below names its commands and expected outcomes, not code.
The test files are the ones in [plan.md, Project Structure](plan.md#source-code-repository-root).

## Prerequisites

- The tools that `mise.toml` pins: `mise install`.
- The Python workspace: `uv sync --all-packages`.
- The TypeSpec toolchain: `pnpm --dir contracts install --frozen-lockfile`.

## 1. The descriptor contract compiles and generates (B1; US1; FR-001 to FR-014)

```sh
just contracts          # compile, normalise, generate
just contracts-drift    # fails if a generated file differs from the tree
uv run pytest tests/test_tool_contracts.py tests/test_contracts_gen_tools.py
```

Expected:

- `packages/benchhand-contracts/src/benchhand_contracts/tools/registry.json` exists and validates against
  `tool/registry`.
- Each tool in it has a bundled input schema and a bundled output schema with no remote `$ref`.
- The generator test shows a descriptor `const` with an unknown access value failing to compile (`unassignable`),
  and one with an extra field failing too (`unexpected-property`).
- The published input schemas no longer carry `x-tool` or `x-tool-payload`.

## 2. The descriptor checks refuse what the spec refuses (B1; US1 scenarios 2 to 5)

```sh
uv run pytest packages/benchhand-core/tests/middleware/test_descriptors.py
```

Expected: each of these is refused with a finding that names the tool:

- a body with no descriptor;
- a read tool marked destructive;
- a read tool that isn't read-only;
- a read tool of class `release`;
- an idempotency key naming a missing input field;
- an unknown flag;
- two descriptors with one name;
- an admin descriptor offered for MCP.

A tool whose flag is off is absent from the registry's MCP view.

## 3. The catalogue agrees with the descriptors (B1; FR-015 to FR-019, FR-059; SC-003)

```sh
just capabilities
uv run pytest tests/test_capability_catalogue.py
```

Expected:

- `just capabilities` passes;
- no writing tool has `gate: unspecified`, and `job-handle` is gone;
- `policy.set` is no longer an MCP tool;
- `middleware-chain` is phase 2;
- `version.seal` and `result.retrieve` are listed;
- the test shows the check failing when a registry entry disagrees with its catalogue entry on access, class, mode,
  phase or flag.

## 4. Every call passes all six steps, in order (B2; US3; FR-020 to FR-030; SC-001)

```sh
uv run pytest packages/benchhand-core/tests/api/test_chain_conformance.py
```

Expected: for every registry tool and every synthetic test tool:

- a recording step shows validation, policy, audit, provenance, cache and telemetry acting inbound in that order,
  outbound in reverse, then commit;
- a refused call shows the later inbound steps and the body not running, while audit, provenance and telemetry
  still act.

The test also reports the chain's overhead per call, the plan's under-5-ms goal.

## 5. Bad input gives a named finding (B3; US2; FR-035 to FR-037; SC-002)

```sh
uv run pytest packages/benchhand-core/tests/middleware/test_validation_step.py
```

Expected:

- every invalid conformance fixture of every input contract gives status `error`, with one finding per violation,
  each carrying its pointer and schema path;
- the body never runs, and the project folder is unchanged;
- an unknown argument is a finding;
- a tool that returns a payload its contract refuses gives `error` with no payload.

This scenario needs spec 008's argument finding (plan, M1). Until then the test is marked as blocked on it, not
skipped silently.

## 6. Stamps are deterministic (B3; US5; FR-048 to FR-051; SC-005)

```sh
uv run pytest packages/benchhand-core/tests/middleware/test_provenance_step.py
```

Expected:

- two identical calls on unchanged files give equal stamps;
- changing one input file changes only that file's digest;
- changing one argument changes only `arguments_sha256`;
- a refused call carries a stamp that names no provider;
- the RFC 8785 test vectors pass in `test_digest.py`.

## 7. The audit records every call and decides nothing (B3; US6; FR-043 to FR-047; SC-006)

```sh
uv run pytest packages/benchhand-core/tests/middleware/test_audit_step.py
```

Expected:

- each call, including a refused and a failed one, writes one line to `.benchhand/logs/audit/<date>.jsonl`;
- every line validates against `tool/audit`;
- no line holds an argument value;
- an unwritable logs folder leaves the call's status and payload as they were and adds the warning
  `chain.audit.not_written`;
- deleting the audit folder before a sequence of gate steps, with the stand-in stage check, gives the same
  envelopes as with the folder present;
- files older than the retention setting are removed at chain start.

## 8. Unknown refuses at the stage check (B4; US4; FR-039 to FR-042; SC-004)

```sh
uv run pytest packages/benchhand-core/tests/middleware/test_policy_step.py
```

Expected:

- with the stand-in that follows spec 001, FR-043, at every stage of the shipped flow, class `none` is never refused
  and an out-of-stage `release` is refused with a reason and a next action;
- a synthetic `sync-or-job` release started as a job meets the same refusal, and no job runs;
- with the default `StageCheckUnavailable`, every `seal`, `freeze` and `release` call is refused with
  `chain.policy.stage_unknown`.

## 9. A failing step is named and never crashes (B2 and B3; FR-031 to FR-034; SC-007)

```sh
uv run pytest packages/benchhand-core/tests/middleware/test_chain_failures.py
```

Expected, when each of the six steps is made to raise in turn:

- each failure gives an envelope with the code `chain.<step>.failed`, and no traceback reaches it;
- a validation or policy failure stops the body;
- a cache failure runs the body;
- an audit or provenance failure after a successful write keeps `ok` and the payload, and adds a warning;
- a telemetry failure leaves the envelope unchanged.

## 10. The empty slots change nothing (B5; US7; FR-053, FR-054)

```sh
uv run pytest packages/benchhand-core/tests/api/test_chain_conformance.py -k slots
```

Expected:

- the envelopes with empty cache and telemetry slots equal those with recording stand-ins;
- a refused call never reaches the cache slot.

## 11. The Phase 2 review gate: a copy of a real record

The design plan requires running the built code against a copy of a real project record (`docs/design-plan.md`,
Steps). The conformance API test takes an optional `--record-copy DIR` option, planned in its `conftest.py`. With
the option, a synthetic read tool and a synthetic write tool run through the chain on that copy, and the test
writes their envelopes and audit lines to the test's temporary folder.

```sh
cp -R <real project> "$(mktemp -d)/record"
uv run pytest packages/benchhand-core/tests/api/test_chain_conformance.py --record-copy <that copy>
```

Expected: the envelopes validate, each audit line names only digests and codes, and the copy's `hw/` is
byte-identical before and after the read tool. The phase doc records the commands and their output, never the
record's content (constitution X).

## 12. Everything together

```sh
just check
```

Expected: exit 0, including `lint`, which enforces the ruff complexity limits, `typecheck`, `contracts-check`,
`capabilities`, `reuse` and `spell`.
