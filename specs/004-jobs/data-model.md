<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek
SPDX-License-Identifier: MPL-2.0
-->
# Data model: Jobs

**Spec**: [spec.md](spec.md) | **Plan**: [plan.md](plan.md) | **Date**: 2026-11-28

This file describes the entities in prose. Their shapes have one source, the TypeSpec files that [plan.md, Contracts](plan.md#contracts-typespec-under-contracts) lists. Nothing here is a schema, and no shape may be copied from here into code (ADR-0017). Field names below are the planned TypeSpec names. The job contract keeps its camelCase fields; the tool input models use snake_case, as the envelope does and as FR-019 names `idempotency_key`.

## Wire and record entities, which have contracts

All of them are in `contracts/jobs/job.tsp`, namespace `Jobs.Job`, apart from the tool descriptors in `contracts/jobs/tools.tsp`.

### Job status

`JobStatus` gains `interrupted`: the job started and never finished, and its owner is gone. It is final, like `succeeded`, `failed` and `cancelled` (FR-011, FR-018).

```text
queued ─ running ─┬─ succeeded
                  ├─ failed
                  ├─ cancelled          (cancel, or the session ended)
                  └─ interrupted        (owner gone, judged after a restart)
```

`queued` exists only inside the start transaction (research R3). No committed entry is `queued` unless its writer died before the commit, and then the row is rolled back.

### Idempotency key

`IdempotencyKey`, a scalar string: `^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$` (FR-026, research R5). Spec 003's `version.seal` input uses the same scalar for its `idempotency_key` field.

### Job journal entry

`JobJournalEntry` replaces `JobRecord`. One entry is the `entry` column of one row of the `jobs` table (research R2).

| Field | Meaning | Rule | FR |
| --- | --- | --- | --- |
| `jobId` | the job's id | `JobId` | FR-003 |
| `tool` | the tool whose call started the job, such as `jobs.start` or `version.seal` | the `ToolName` pattern of spec 011 | FR-012 |
| `kind` | what the job does | `JobKind` | FR-003 |
| `arguments` | the starting call's arguments, the key included | a JSON object | FR-003, FR-012 |
| `idempotencyKey` | the key, or null | `IdempotencyKey` or null | FR-019 |
| `inputsDigest` | sha256 of the arguments without the key, in RFC 8785 JSON | `Provider.Protocol.Sha256` | FR-020 |
| `status` | as above | `JobStatus` | FR-003 |
| `host` | the host the job ran on | non-empty | FR-005, FR-016 |
| `owner` | the server process that started the job | `ProcessIdentity` | FR-005 |
| `process` | the supervisor, null while queued | `ProcessIdentity` or null; judged, never signalled | FR-015 |
| `logPath` | the log file | absolute; under `.benchhand/logs/jobs/` by default | FR-006 |
| `resultPath` | the finalised result file, once written | absolute, or null | FR-032, FR-049 |
| `exitCode` | the exit status, negative for a signal | `ExitCode` | FR-003 |
| `error` | why it failed, was cancelled or was interrupted | string or null | FR-003 |
| `createdAt`, `startedAt`, `finishedAt` | as today | `Timestamp`, `OptionalTimestamp` | FR-003 |

Left out, because only the per-job files needed them (FR-043): `progress` (A-7), `argv` and `cwd` (a re-run starts from `tool` and `arguments`), and the default `.result` path under `runs/`.

**Row rules**, enforced by `journal.py`:

| Rule | Fails when | FR |
| --- | --- | --- |
| Valid entry | the `entry` JSON doesn't validate against `JobJournalEntry`, on write or read | FR-003 |
| Columns agree | `job_id`, `idempotency_key`, `status` or `finished_at` differs from the entry | research R2 |
| One live key | a second row would hold the same `idempotency_key` column (UNIQUE) | FR-023 |
| Final stays final | an update would move a final status to another | FR-018 |

A failed read rule makes the row unverifiable: it is reported and left as written (FR-016).

### Job handle

`JobHandle` keeps its fields and gains two (FR-044):

| Field | Meaning | Rule |
| --- | --- | --- |
| `idempotencyKey` | the key the job runs under, or null | `IdempotencyKey` or null |
| `inputsDigest` | as in the entry | `Provider.Protocol.Sha256` |

A replayed start returns the handle of the job that ran: the same `jobId`, with that job's `createdAt`. `status` may now be `interrupted`. `resultPath` is set only while the job succeeded and its result file exists (FR-032).

### Jobs that only their own tool starts

`OwnToolJobKind`, a union of `"version/seal"` and `"release/package"`. The tool to call is the kind with `/` read as `.` (FR-048, research R12).

### Job settings

`JobSettings`: `journal_retention_days`, an integer of at least 1, defaulting to 30 (FR-009, A-4). Spec 009 composes it into `benchhand.toml` (plan M8).

### Tool inputs and payloads

| Model | Fields | Used by |
| --- | --- | --- |
| `JobStartInput` | `kind`: `JobKind`; `arguments`: a JSON object; `idempotency_key`: optional `IdempotencyKey` | `jobs.start` |
| `JobIdInput` | `job_id`: `JobId` | `jobs.status`, `jobs.result`, `jobs.cancel` |
| `JobResult` | `job`: `JobHandle`; `result`: the kept, finalised result as a JSON object | the payload of `jobs.result` (research R11, owner question Q4) |

`jobs.status` and `jobs.cancel` name `JobHandle` as their payload. `jobs.start` names `Tool.Descriptor.NoPayload`: its handle travels in the envelope's `job` field, because its result is `pending`.

### Tool descriptors

Source: `contracts/jobs/tools.tsp`. Each is a TypeSpec `const` typed by `Tool.Descriptor.ToolDescriptor` and attached to its input model with `@extension("x-tool", …)` and `@extension("x-tool-payload", …)` (spec 011 research R2).

| Field | `jobs.start` | `jobs.status` | `jobs.result` | `jobs.cancel` |
| --- | --- | --- | --- | --- |
| `title` | Start a job | Job status | Job result | Cancel a job |
| `description` | Starts a registered job kind with its arguments and returns its handle. The same idempotency key with the same inputs returns the job that already ran. Seal and release kinds are refused. | Returns a job's handle by id, including a job that a restart interrupted, with its re-run call. | Returns a finished job's kept result and its handle. Needs a job that succeeded and whose result file still exists. | Stops a running job of this server: TERM to its group, the grace period, then KILL. A job that already ended keeps its status. |
| `access` | `write` | `read` | `read` | `write` |
| `stage_gate_class` | `none` | `none` | `none` | `none` |
| `execution_mode` | `job` | `sync` | `sync` | `sync` |
| `idempotency_key` | `idempotency_key` | absent | absent | absent |
| `phase` | 3 | 3 | 3 | 3 |
| `flag` | absent | absent | absent | absent |
| input contract | `JobStartInput` | `JobIdInput` | `JobIdInput` | `JobIdInput` |
| payload contract | `NoPayload` | `JobHandle` | `JobResult` | `JobHandle` |
| `read_only` | false | true | true | false |
| `destructive` | false | false | false | true |
| `idempotent` | false | true | true | true |
| `open_world` | false | false | false | false |

`jobs.start` isn't idempotent as a hint, because the key is optional: without one, a second call starts a second job. `jobs.cancel` is destructive, because it ends work, and idempotent, because a second call returns the same status (US4 scenario 4).

## In-process entities, which are not wire shapes

These are Python types in `benchhand_core.jobs`. They cross no process boundary and aren't written to disk, so ADR-0017 doesn't apply. Whatever of them reaches the wire goes through a contract above.

| Entity | Holds | Notes |
| --- | --- | --- |
| `JobSpec` | kind, argv, cwd, env, output path | as today (`service.py:53`) |
| `JobStart` | tool, call arguments, key, kind, `JobSpec` or `JobWork`, `ResultFinaliser` | what a tool body passes to `JobService.start` |
| `StartOutcome` | `Started(handle)`, `Replayed(handle)` or `Refused(code, reason, next_action)` | FR-021, FR-022, FR-025, FR-048 |
| `JobWork` | identity, `exited()`, `terminate(grace)`, exit status | research R18, owner question Q2; `SupervisedProcess` implements it |
| `JobKinds` | kind to a function from arguments to `JobSpec` | research R13, owner question Q3 |
| `ResultFinaliser` | `finalise(finished) -> bytes` | research R10; `KeepOutput` is the stub |
| `JobJournal` | the `jobs` table over spec 003's database, or unavailable with a reason | research R2, R3, R14 |
| `OwnerState` | `owned`, `orphaned`, `gone`, `unverifiable` | research R6 |
| `StagingState` | `complete`, `running`, `stale`, `unverifiable` | research R8 |
| `StartReport` | interrupted ids, unverifiable entries, staging folders removed and kept with reasons, the legacy run folder, the journal's availability, entries pruned | replaces `Recovery`; FR-007, FR-035 |
| `ReRunCall` | tool and arguments | becomes an envelope next action; FR-012 |
| `CheckpointScope` | inputs digest, code digest | FR-040 |
| `CheckpointStore` | `get(scope, unit)`, `put(scope, unit, value)` | `MemoryCheckpointStore` until the fact cache; FR-039 |
| `Checkpoints` | `done(unit)`, `record(unit, value)`, `resumed` | FR-042 |

## Finding codes

Stable codes in `findings.py`, each under the finding contract's code pattern (`contracts/common/finding.tsp:18`):

| Code | When | Result |
| --- | --- | --- |
| `jobs.unknown_job` | the id is in neither memory nor the journal | `error` |
| `jobs.unknown_kind` | `jobs.start` names an unregistered kind | `error` |
| `jobs.kind_requires_own_tool` | `jobs.start` names an `OwnToolJobKind` | `refused`, next action: the kind's tool |
| `jobs.key_conflict` | the key exists with another tool or digest | `refused`, next action: `jobs.status` of the existing job |
| `jobs.journal_unavailable` | a keyed start while the journal is unavailable | `refused`, next action: the same start without a key |
| `jobs.owned_elsewhere` | `jobs.cancel` of a job that another live server owns | `refused`, next action: `jobs.status` |
| `jobs.unverifiable` | a job journaled on another host | `error` |
| `jobs.not_succeeded` | `jobs.result` of a job that hasn't succeeded | `refused`, next action: `jobs.status`, or the re-run call for a final status |
| `jobs.result_missing` | `jobs.result` of a succeeded job whose result file is gone | `refused`, next action: the re-run call |

A refusal's finding names a tool argument, not a project file. It needs spec 008's argument finding (plan M9).

## State of one keyed start

```text
jobs.start(kind, arguments, key)
  ├─ kind is an OwnToolJobKind ─────────────────────────── refused: kind_requires_own_tool
  ├─ kind not registered ───────────────────────────────── error: unknown_kind
  ├─ journal unavailable ───────────────────────────────── refused: journal_unavailable
  └─ BEGIN IMMEDIATE; read the row with the key; judge it if unfinished
       ├─ no row ───────────────────────────────────────── insert, spawn, running, commit ─ pending
       ├─ same tool and digest, queued/running/succeeded ── commit nothing ─ pending (replayed handle)
       ├─ same tool and digest, failed/cancelled/interrupted ─ clear old key, insert, spawn, commit ─ pending
       └─ other tool or digest ─────────────────────────── refused: key_conflict
     a spawn that fails rolls back: no row, the key stays free
```
