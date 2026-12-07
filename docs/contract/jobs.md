<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek
SPDX-License-Identifier: MPL-2.0
-->
# Job contract

Decisions: [ADR-0017](../adr/0017-contracts.md), [ADR-0023](../adr/0023-storage-layout.md), [ADR-0024](../adr/0024-settings-tunable-limits.md), [ADR-0026](../adr/0026-threat-model.md). Schema: [`job.schema.json`](../../packages/benchhand-contracts/src/benchhand_contracts/schemas/jobs/job.schema.json), generated from [`contracts/jobs/job.tsp`](../../contracts/jobs/job.tsp). The schema is the source of truth for the shapes of a job handle, a journal entry and the job settings. This page states the rules a schema can't hold. Its sources are [spec 004](../../specs/004-jobs/spec.md) (FR-020, FR-023, FR-028, FR-033 to FR-038, FR-050 to FR-052, FR-057), its [data model](../../specs/004-jobs/data-model.md), its [research](../../specs/004-jobs/research.md) (R4, R5, R8) and the code in `benchhand_core.jobs`. Where the code has moved past the spec, this page follows the code.

## The journal row

The journal is the `jobs` table of the project's state database. One row holds the columns that SQL indexes or constrains, and `entry`, the JSON of one `JobJournalEntry`. The entry is the row's one shape (ADR-0017), so the table's DDL copies none of its fields. `journal.py` copies `job_id`, `status` and `finished_at` from the validated entry on every write.

`claim_key` is the fourth column and it is not a copy. It is UNIQUE and nullable, and it holds the key that the row claims. The entry's `idempotencyKey` is the request key: the key the job was started with. The two are kept apart (critique C1):

- the entry keeps its request key for good, so a finished job's id still answers with the key it ran under;
- the claim names the one row that a new start with the key is judged against, and it moves to a fresh run (the key table below).

### Row rules

`journal.py` enforces these on every write, and checks the read rules again on every read. `RowRule` in the same module names each one.

| Rule | Fails when | Applies to | FR |
| --- | --- | --- | --- |
| Valid entry (`valid_entry`) | the `entry` bytes aren't UTF-8 JSON that validates against `JobJournalEntry`, or nest deeper than the chain's argument depth allows plus the entry's own two levels | write, read | FR-003 |
| Columns agree (`columns_agree`) | `job_id`, `status` or `finished_at` differs from the entry, or `claim_key` is set and differs from the entry's `idempotencyKey` | write, read | research R2 |
| Request key fixed (`request_key_fixed`) | a write would change the `idempotencyKey` of an existing entry | write | critique C1 |
| One live claim (`one_live_claim`) | a second row would hold the same `claim_key` | write | FR-023, FR-028 |
| Final stays final (`final_stays_final`) | an update would move a final status (`succeeded`, `failed`, `cancelled`, `interrupted`) to another | write | FR-018 |

A start inserts only a `queued` entry (`not_queued`). A change to a row needs a row that passes the read rules (`no_row`, `row_unverifiable`), and an insert needs a job id that has no row yet (`duplicate_job`).

A row that fails a read rule is unverifiable. The journal reports it by its rule, with the job id only when that matches `JobId`, and leaves it as written (FR-016). Pruning keeps such a row and reports it too.

## The key table

A keyed start finds the row that holds the key's claim (`claim_key`). It judges that row first when it has no finish (research R6). An unfinished row counts as `interrupted` for this table only once the judging service holds the row's job fence, `.benchhand/jobs/<jobId>.fence`, exclusive and taken without waiting (spec 004 FR-014). With the fence held elsewhere, the row counts as `queued` or `running` and replays, so the claim never moves off a row whose worker may live.

| Row that holds the claim | Same tool and same inputs digest | Any other tool or digest |
| --- | --- | --- |
| none | start; insert the new row with the claim | start; insert the new row with the claim |
| `queued` or `running` | replay: return that job's handle, start nothing | refuse with `jobs.key_conflict` |
| `succeeded` | replay: return that job's handle, with a `jobs.result` next action; start nothing | refuse with `jobs.key_conflict` |
| `failed`, `cancelled` or `interrupted` | start fresh: the claim moves from the old row to the new one | refuse with `jobs.key_conflict` |

This table amends research R5. R5 looked a key up in the entries. A lookup now goes through the claim column, because an old row that gave up its claim still carries the key in its entry. A start skips that row: it neither replays it nor conflicts with it. The `jobs.key_conflict` reason names the key, and its next action is `jobs.status` of the claiming job.

### The order in which a fresh run moves the claim

SQLite checks a UNIQUE column per statement, so the old claim must go before the new one arrives. One `BEGIN IMMEDIATE` transaction runs these steps in this order (spec 004 FR-028, FR-050; `StartTransaction.insert_queued` with `move_claim_from`):

1. Clear the old row's `claim_key`. Its entry keeps its request key. The journal refuses the clear (`claim_not_movable`) unless the old row holds that claim, ended `failed`, `cancelled` or `interrupted`, and has the same tool and digest as the new entry.
2. Insert the new row as `queued`, with the claim, the key in its entry and no process.
3. Commit.

A transaction that fails before its commit rolls back both writes. The claim is then back on the old row, and the old row's kept result stays retrievable (FR-024). Nothing is spawned before the commit is confirmed:

- a reread of the committed row must show this job id, `queued`, and this service as the owner;
- a commit that raised, or a reread that failed, answers `jobs.start_undetermined` and spawns nothing. A retry of the same call spawns a confirmed `queued` row once, or starts fresh when no row exists;
- only then does the service take the job's fence, spawn the worker with the fence inherited, and record `running` and the process in a transaction of its own (FR-050).

## The inputs digest

`inputsDigest` is the sha256 of the starting call's arguments in RFC 8785 (JCS) canonical JSON, with the idempotency key field left out (spec 004 FR-020; research R4; lead decision 004-Q5). For `jobs.start` the digested object holds the kind and the arguments, which is the call without `idempotency_key`. The digest function is `benchhand_core.middleware.digest.arguments_digest(arguments, idempotency_key_field)` of spec 011. It leaves out only the top-level field of that name, and a nested field of the same name stays in. The key has to stay out of the digest, or a retry under a new key would never match its first run.

The tool is compared on its own, beside the digest. Two tools that share arguments and a key never replay each other's job.

A journal digest and the audit's arguments digest of the same call agree, because both come from that one function (spec 011 FR-049). `canonical_sha` of the evidence service sorts keys in plain JSON, which is another rule, and doesn't apply. A value outside the I-JSON domain of RFC 8785 raises `rfc8785.CanonicalizationError`. The validation step of the chain refuses such a value before the digest sees it.

## The staging folder

Spec 003 states the staging folder and its complete mark once, in [spec 003 FR-022](../../specs/003-project-storage/spec.md) with FR-058 (the seal removes the builds it sealed). This page cites that statement and defines no second rule:

- the folder is `.benchhand/staging/<job-id>/`, one per job, named by the job's id and written by the job that owns that id;
- `build.json` marks the build complete, and the build writes it last, by atomic rename.

### How a folder's job is told

Only a direct child of `.benchhand/staging/` whose name matches `JobId` is judged. Any other name is kept and named in the start report, as is a name that matches `JobId` but has no journal entry. The service judges the rest at its start, in this order (spec 004 research R8; FR-033 to FR-035):

1. The folder holds `build.json`: keep it. Spec 003's seal removes it later.
2. Its job runs in this service's memory: keep it.
3. Its journal entry has an owner judged `gone`, by process id and start identity together: remove it (FR-014, FR-034).
4. The owner is `owned` or `orphaned`: keep it.
5. In every other case, keep the folder and name it in the start report with the reason and the action: delete it by hand once no server runs for the project. The cases are: no entry, an unavailable journal, an `unverifiable` entry (another host, or an identity that can't be read), and a name that doesn't match `JobId`.

`staging_state(job_id)` reports `complete`, `running`, `stale` or `unverifiable` by this order. Spec 003's garbage collection calls it, so one rule serves the version store, the garbage collection and the service (FR-038). The service start doesn't run spec 003's garbage collection (ledger 003-M5). A leftover folder of a gone owner doesn't block that collection (FR-037).

### Coordination with the staging writer

Spec 004 FR-052 states this rule, and spec 003 cites it in FR-022 (also spec 003 FR-061, FR-069):

- The writer works only inside a running job. It creates its folder once, when the build starts, and writes `build.json` last, by atomic rename, while it holds the project lock, the exclusive `fcntl.flock` on `.benchhand/lock` (spec 003 FR-069). A later write finds the folder by name. A folder that is gone fails the build with `staging.build_gone` and no `build.json`.
- The service removes a folder under the same project lock. A judged-gone owner authorises the removal. Under the lock it checks again that the folder holds no `build.json`, then removes it with `shutil.rmtree`, which doesn't follow links.
- A lock wait that times out keeps the folder and names it in the start report with `storage.busy`.
- The removal takes the project lock only. The job fence (`.benchhand/jobs/<jobId>.fence`) belongs to the job lifecycle and the idempotency claim.
- The removal touches only the store's staging folders. `.benchhand/sealed/` stays as it is (FR-036).
- `.benchhand/flow/` is spec 001's and lies outside `staging/`, so the removal doesn't read it (spec 001 FR-061; spec 003 FR-070).

[ADR-0026](../adr/0026-threat-model.md) supersedes the staged-build fence, the two-lock order and a rename of the folder to a `.removing-` name that earlier drafts of spec 003 research R5 and spec 004 FR-052 described. `build.json` says the build is ready. Spec 003 still verifies its bytes before a seal.

## The finaliser seam

Each start carries a `ResultFinaliser` with one method (spec 004 FR-057, research R10; spec 011 FR-062):

```python
finalise(finished: FinishedJob) -> bytes
```

`FinishedJob` holds the job id, the tool, the validated call arguments, the final status (`succeeded`, `failed` or `cancelled`) and the worker's output, or none. The returned bytes are the RFC 8785 canonical JSON of the finalised envelope, and their sha256 is `resultSha256`.

- The service calls it once, when it reaps a `succeeded`, `failed` or `cancelled` job. It skips an `interrupted` job.
- It writes the bytes to `.benchhand/logs/jobs/<jobId>.result.json` by atomic rename, records `resultSha256`, then writes the journal's finish (FR-051).
- A later read serves the kept file and doesn't compare its sha256 with the journal's. The journal keeps the digest as written at finalisation.
- A finalised result over the fixed 8 MiB cap isn't kept. `resultSha256` is set, `resultPath` is null, and `jobs.result` answers `jobs.result_too_large`, also after a restart.
- Spec 011's `CallState.job_finaliser()` builds the real finaliser for each start. The Phase 2 stand-in, `KeepOutput`, returns RFC 8785 JSON of an object that holds the final status and the output, null when there is none. That object is no envelope.

## Finding codes

Each code is stable and has the finding contract's code pattern. Result is the envelope status.

| Code | When | Result |
| --- | --- | --- |
| `jobs.unknown_job` | the id is in neither memory nor the journal | `error` |
| `jobs.unknown_kind` | `jobs.start` names an unregistered kind | `error` |
| `jobs.executable_not_approved` | a kind's factory names an executable outside its registration | `refused`, nothing spawned |
| `jobs.provider_not_approved` | a kind's factory returns work whose provider id is outside its registration | `refused`, nothing journaled or run |
| `jobs.kind_requires_own_tool` | `jobs.start` names `version/seal` or `release/package` | `refused`; next action: the kind's own tool |
| `jobs.key_conflict` | the key's claim is held by another tool or digest | `refused`; the reason names the key; next action: `jobs.status` of the claiming job |
| `jobs.journal_unavailable` | a keyed start while the journal is unavailable | `refused`; next action: the same start once the journal is back, or `jobs.status` of earlier work |
| `jobs.journal_busy` | a start waited on or held the writer past its limit | `error`, nothing spawned |
| `jobs.start_undetermined` | the commit raised, or the reread after it failed, or the fence was taken elsewhere | `error`, nothing spawned; next action: the same call with the same key |
| `jobs.launch_failed` | the worker failed to launch after a confirmed commit | `error`; the row is `failed` with this code, written in its own transaction |
| `jobs.too_many_running` | `max_running_jobs` jobs already run | `refused`, no row; next action: `jobs.status` of a running job |
| `jobs.owned_elsewhere` | `jobs.cancel` of a job that another live server owns | `refused`; next action: `jobs.status` |
| `jobs.unverifiable` | a job journaled on another host | `error` |
| `jobs.not_finalised` | `jobs.result` of a `queued`, `running` or `interrupted` job | `refused`; next action: `jobs.status`, or the re-run call for `interrupted` |
| `jobs.result_missing` | `jobs.result` of a finished job whose result file is gone | `refused`; next action: the entry's `recoveryAction`, or the original call under a fresh key when it is null |
| `jobs.result_too_large` | the finalised result was over the fixed 8 MiB cap, or the file read is over it | `refused`, the content isn't served |

Two codes are retired and no code raises them: `jobs.arguments_too_large` (a start's argument size is the chain's bound, spec 011 FR-069) and `jobs.result_changed` (a read doesn't compare the result's sha256 with the journal's).

## Job settings

`JobSettings` in the contract holds these fields. Each has the default and the minimum that the contract gives it.

| Field | Default | Over the limit |
| --- | --- | --- |
| `journal_retention_days` | 30, at least 1 | finished rows older than this are pruned at start and after each final write |
| `journal_max_rows` | 20,000 finished rows | the oldest finished rows, and their files, are pruned at start and after each final write |
| `max_running_jobs` | 8 per service | `jobs.too_many_running` |
| `log_max_bytes` | 16 MiB | the log is cut, ending with the line `benchhand: log truncated at <N> bytes` |
| `writer_wait_ms` | 5,000 | `jobs.journal_busy`, nothing spawned |
| `writer_hold_ms` | 2,000, for the start transaction, which holds no spawn | the transaction rolls back, nothing is spawned, `jobs.journal_busy` |

Unfinished rows are never pruned. Three values are fixed:

- the result cap, `RESULT_MAX_BYTES` in `benchhand_core.jobs.limits`, is 8 MiB. A worker output over it isn't read, so a job that would have succeeded ends `failed` and is finalised with no output. A finalised result over it isn't kept (the finaliser section);
- the handle's budget (the next section);
- a start's argument size is the chain's bound (spec 011 FR-069). The retired keys `jobs.max_arguments_bytes` and `jobs.result_max_bytes` have no field.

## The handle's budget

`JOB_HANDLE_MAX_BYTES` in `benchhand_core.jobs.limits` is the reserved budget of one `JobHandle` in RFC 8785 JSON: 11,264 bytes (11 KiB, spec 004 FR-058). Spec 011's cut imports it and reserves that many bytes inside spec 008's result bound (spec 011 FR-063). It is a wire budget, not a tunable limit, and it has no entry in spec 009's limit registry (spec 004 research R21).

The largest handle is a different number. It is the most bytes that a handle the contract accepts takes, which the field bounds fix. Under `jobs/job.schema.json` 2.0.0 it is 10,729 bytes, 535 under the reserved budget. RFC 8785 can write every handle the contract accepts. Its strings are I-JSON, a rule of the validation boundary ([versioning](versioning.md#generated-outputs)), and its integers are bounded well inside the range a double holds exactly. `tests/test_contracts_job_handle_bounds.py` builds it from the published schema and prints its size. Each optional field is present and each nullable field takes its longer branch. Each string has its maximum length in the character that RFC 8785 writes longest among those its pattern accepts:

| Field | Largest value | Bytes |
| --- | --- | --- |
| `progress` | `fraction` 0.0000012345678901234567, the longest number in 0 to 1, and `message` 500 C0 controls, each written `\u00XX` | 3,050 |
| `error` | 500 C0 controls | 3,002 |
| `resultPath`, `logPath` | a `/` and 511 characters outside the BMP, 4 bytes each | 2,047 each |
| `idempotencyKey` | 128 characters | 130 |
| `jobId`, `kind`, `inputsDigest` | 64 characters | 66 each |
| `createdAt`, `startedAt`, `finishedAt` | `9999-12-31T23:59:60.999Z` | 26 each |
| `status` | `interrupted` | 13 |
| `exitCode` | -255 | 4 |

The quoted keys, colons, commas and braces add the other 160 bytes. Each new field or wider bound must keep the largest handle inside the reserved budget. When a change would push it over, narrow a bound in the contract instead. A larger reserved budget is the lead's call, because spec 011's fallback budget includes it.

The reserved budget covers the handle only. `JobJournalEntry` shares the bounded scalars (`UtcTimestamp`, `JobFilePath`, `JobText` and the exit status), but no budget covers it.
