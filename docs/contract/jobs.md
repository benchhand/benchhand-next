# Job contract

Decisions: [ADR-0017](../adr/0017-contracts.md), [ADR-0023](../adr/0023-storage-layout.md), [ADR-0024](../adr/0024-settings-tunable-limits.md). Schema: [`job.schema.json`](../../packages/benchhand-contracts/src/benchhand_contracts/schemas/jobs/job.schema.json), generated from [`contracts/jobs/job.tsp`](../../contracts/jobs/job.tsp). The schema is the source of truth for the shapes of a job handle and a journal entry. This page states the rules a schema can't hold.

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
