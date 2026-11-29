<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# Analyze verification: Tool contract and middleware

**Verdict: Partly resolved.** Commit `95509e6b` addresses all 17 findings: six are resolved and eleven are partly resolved. The job finalisation, file containment, and wire-size rules still leave high-severity gaps. The task graph has no blocking cycles, but some tasks can start before their prerequisites.

Inputs: `011-analyze.md`, the commit, [critique](critique.md), [security review](security-review.md), and live tasks under `bhn-mol-fvtx`. This review checks requirements and acceptance criteria. Later-phase checks remain unrun.

## Findings

| Finding | Status | Evidence |
| --- | --- | --- |
| C1: Only one call path | Resolved | FR-022/060 and T023/T030 require an import test, no public body getter, and a Phase 2 entry check for audit and stamp. Specs 24 and 009 own the MCP, debug, and CLI checks. Spec 46 retires the only exception, `record migrate`. |
| C2: Failure outcomes | Partly resolved | FR-031 to FR-034, FR-037, FR-061, SC-007, T008, and quickstart §9 distinguish a failed check from an invalid result and log telemetry failures without changing the envelope. The matrix still says the body runs for outbound failures even when refusal or a cache hit skipped it. SC-007 asks for each pass; T008 tests only the rows in the matrix. |
| C3: Job finalisation | Partly resolved | FR-062 and T024 name the finaliser, schema, stamp, audits, duplicate refusal, and interruption behavior. Its signature does not pass the starting context, argument digest, or tool report; no handoff supplies them. The audit model allows `job_id` only on `pending`, not on completion as FR-062 requires. Spec 004 FR-049 does not distinguish the outer lookup call from the saved result when it says not to run the chain again. T024 does not test repeated lookup or persistence. |
| C4: Final wire size | Partly resolved | FR-037/063, SC-012, and T025 place the cut and test schema, size, verdict, and continuation with an audit warning. Outbound validation can also add a warning after the cut, but only the commit warning gets a reservation. T025 checks the fallback's finding code, not its size, schema, or usable handle. FR-029 still forbids dropping the findings that fallback drops. |
| C5: Phase 2 conformance | Resolved | FR-055/056 separate T009's wiring test, T030's real-step test, and T021's `chain_run` invocation on a record copy outside pytest. Spec 24 owns registered-tool coverage and startup refusal in Phase 3. Task ordering still needs the edges below. |
| C6: Path scalar and retention | Partly resolved | T011 checks temporary equality; T031 switches to spec 008 FR-044 and removes the copy and test. T013/T012 name M1/M2 readiness checks. FR-047 and T015 name a loaded `benchhand.toml` case; spec 009 FR-062 owns the setting. Plan B3 lists spec 009 as a wait, but T015 can pass using direct configuration and links only to the epic, not the producer acceptance case. |
| C7: Generator task split | Resolved | T003 owns extension lifting and registry generation. T022 owns schema bundling and tests accepted and refused instances, including a refusal without `payload`. T004 waits for the registry; T007 waits for both generated artifacts. |
| C8: Argument visibility | Partly resolved | FR-024 and T006 require validated arguments or refusal codes and pointers, and test that later steps see no raw values. The data model still passes the same `CallState` with `raw_arguments` to every step and does not say how later steps are denied access. |
| C9: Job cutoff and cache equality | Partly resolved | FR-011 and T005 make the tool decide before starting and cite ADR-0018. The cutoff remains “about 30 s”; the envelope guide still lists 30 s and 50 s and defers the choice. FR-050, SC-005, and T020 resolve cache equality: only `cached` may differ. |
| S1: Admin dispatch | Resolved | FR-007/064 and T007 deny MCP, debug, and provider-forwarded requests and ignore client-supplied surface values. The trusted CLI route is allowed; the spec disclaims proof of human presence for a process running as the user. |
| S2: File containment | Partly resolved | FR-051/065, SC-010, and T026 name trusted roots, regular files, and refusal tests. Research R18's `realpath` and `O_NOFOLLOW` do not establish containment of the opened file if a parent path changes; `fstat` verifies type, not ancestry. Checking `ToolReport.input_file` does not show that the tool body used a contained open. |
| S3: Sensitive outputs | Partly resolved | FR-043/049/066, SC-009, and T027 add separate allowlists and seeded-secret tests. They remove refusal text, ban credential fields, and omit digests on invalid input. Provider names, versions, and reported relative paths still need trusted or constrained sources; an allowed field can contain a secret. A plain digest does not protect sensitive accepted argument values. |
| S4: Strict JSON | Partly resolved | FR-067 and T013 specify I-JSON, one parse, and named refusals. Spec 24 owns the Phase 3 parser. T013 asks for the same object that schema validation saw but also builds a generated model for the body after validation. It does not identify the shared representation or require fixtures against the real edge parser. |
| S5: Audit integrity | Partly resolved | FR-068 and T005/T015/T021 record the owner's decision: best-effort history, not tamper evidence. They cover private modes, generated JSON, and a visible partial-write failure. T015 does not test concurrent appends or say what happens to a partial line before the next append. |
| S6: Work and saved-result limits | Partly resolved | FR-069 and T007 cap arguments at 1 MiB and 64 levels and pass project/session to retrieval. Spec 24 owns transport and concurrency budgets; spec 008 owns saved results. Spec 008 defines session lifetime and reconnect but not project scope, byte/handle limits, or exhausted-capacity behavior. T007 tests input limits, not cross-project or cross-session denial. |
| S7: Installed registry integrity | Resolved | FR-070 and T028 refuse missing or out-of-package schemas, non-local references, identity/version mismatches, invalid registries, and unpaired bodies. T028 installs fresh wheels and requires a missing-schema wheel to fail. |
| S8: Audit growth | Resolved | FR-047/071, SC-011, and T029 set the 64 MiB budget, rotate at 8 MiB or UTC day change, prune at startup and rotation, and test a long run and write refusal without changing the tool outcome. |

## Task graph

`bd list --parent bhn-mol-fvtx --json` returned 32 open tasks: all 31 graph tasks (T001 through T031) and the pre-existing catalogue task `bhn-9rf`, which appears in two graph edges. Descriptions and acceptance criteria match for the 31 graph tasks. All 32 have acceptance text. The committed and live graphs agree on all 73 `blocks` edges. A topological sort placed all 32 tasks: no blocking cycles. The 13 `related` links and 32 `parent-child` links do not order implementation.

### Acceptance gaps

- **T008 (`bhn-43ib`):** Define which passes apply and whether the body ran, was refused, or was skipped on a hit. One case per matrix row does not demonstrate SC-007 as written.
- **T024 (`bhn-zjg6`):** A synthetic run proves duplicate refusal only in that run. Identify the job-service tests for persisted results, repeated lookup, and interrupted restart.
- **T025 (`bhn-ozek`):** Assert schema, measured bytes, status, verdict, and continuation on the fallback as well as the ordinary cut. Cover every post-cut warning that can affect size.
- **T013 (`bhn-prte`) and T026 (`bhn-u5hi`):** Define the representation shared by policy and the body. Test containment on the file actually opened, including changes to path parents.
- **T015 (`bhn-mjd7`) and T027 (`bhn-2wgf`):** An in-memory setting does not verify the file-loading handoff. Test concurrent audit appends and handling after a partial append. Seed a sensitive value in allowed metadata, not just fields the projection drops.
- **T007 (`bhn-hrzx`):** The input size/depth cases are testable; they do not demonstrate handle scope or saved-result capacity behavior.
- **`bhn-9rf`:** “Every other writing tool” applies only to the existing catalogue subset before T004 adds the `seal`-class `version.seal` (FR-017/059). The bead description also uses the retired `stage-checked` vocabulary.

### Missing prerequisites

The consumer has no direct or transitive `blocks` path to the prerequisite in each row.

| Consumer | Prerequisite | Evidence |
| --- | --- | --- |
| T016 | T008 and T030 | The finding-order swap must rerun `test_chain_failures.py` and `test_chain_acceptance.py`. T030 already brings in T009's wiring test. |
| T025 | T015 | The seam test expects the audit commit to add `chain.audit.not_written`, but the audit step need not exist yet. |
| T030 | T008 and T029 | The task claims to run after B3 through B5 and cites SC-007. It can start before chain failure handling or the B3 audit budget. T021 waiting on all three does not order them. |
| T024 | T012, T013, and T015, if it uses real steps | B2 precedes these B3 steps, but T024 claims real output validation, stamping, and an audit write. If it uses stand-ins, say so and require the real assertions in T030. |

Cross-spec `related` links do not enforce readiness. T013/T012 explicitly wait for spec 008's finding/provenance changes (M1/M2), and T025 needs its B6 cut and retrieval work. T015 needs spec 009's loaded-configuration case, and T024 calls for a spec 004 B5 dependency when that consumer task exists. Track these at task level once the producer or consumer tasks exist, without blocking on entire epics. The 004 (`d1f45543`), 008 (`b3ad71e7`), and 009 (`1c5a9e04`) branch tips were checked for the relevant requirements, not for completed implementation.

## Lead amendment for 008, after the approval packet

Spec 008's analyze (at `8524b8b3`, `analyze.md` For other specs and `analyze-check.md`) found that this spec
promised more than spec 008 can keep. The owner's approval of this spec was pending, so the lead made one
narrow change on top of `9fee8f37`:

- FR-029, FR-063 and SC-012: the handle returns the saved result while spec 008's store keeps it. Its other
  outcomes are spec 008's `envelope.handle_not_saved`, `envelope.handle_expired` and `envelope.part_unshowable`.
  The fallback always carries the handle.
- FR-028: findings added after the cut, or after `refresh_guidance()` on the command line, are appended.
  Outbound validation's error goes first, and no later finding comes before a more severe one.
- FR-063: the `error` fallback trigger, `warm` and `warm_reason`, `synthetic: true` on `chain.result.over_bound`,
  the pending job follow-up call, and the `cli` call to `refresh_guidance()`. Research R17 rechecks the byte
  budget. The estimated largest fallback plus the reserve is about 15,750 bytes, against the 20,000-byte bound.
- Beads: `bhn-ozek`, whose seam test asserts both refusals and the later-finding order, and `bhn-lplr`, which
  adds the `cli` refresh.

## Owner decisions

Recorded from the Plannotator Inbox reply `msg_01M8JM09P9ZTKBQ7B5S5PGW0FB`, 2026-11-28. The owner approved this spec for implementation.

- Approval: approved for implementation, starting at B1 `bhn-py0d`, including the lead's amendment for 008 (`cc89a263` to `e1a6c22e`).
- Owner direction for every spec's limits: tuneable, configurable per project and through the CLI, and re-verified later (spec 009 registry).
