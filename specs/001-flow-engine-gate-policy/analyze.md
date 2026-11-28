<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# Analyze: Flow engine and gate policy

**Date**: 2026-11-28
**Spec**: [spec.md](spec.md) | **Plan**: [plan.md](plan.md) | **Tasks**: implement step `bhn-mol-g7o`, graph in
[tasks.graph.json](tasks.graph.json)
**Inputs**: [critique.md](critique.md) (C1 to C8), [security-review.md](security-review.md) (S1 to S5),
[checklists/](checklists/), [task-review.md](task-review.md) (T1 to T13), the cross-spec ledger's 001 section and
lead decisions, and the spec 011 conformance checklist.

**Verdict**: ready for the lead's review. Every finding is fixed or deferred with a phase, every checklist item
passes, and every active FR has a task. Two owner questions remain, both on behaviour a user sees.

## Findings

Dispositions: 55 fixed, 2 deferred, 1 lead-approved exception, 0 rejected.

Severity: the two lows, C8 and T13, are fixed in the text. Under the owner's rule for lows, they are also tracked in
bead `bhn-oqqy`, "001 low review findings" (P3, `review-low`), with one acceptance line each and `related` links to
the tasks that carry them. Every high and medium is fixed here, or deferred below with its phase.

### Plan critique

| Source | Disposition |
| --- | --- |
| C1, release approval | Fixed: spec FR-057, FR-046, US7 scenario 5, SC-008; data-model, `StageCheckActivation.gates`; tasks `bhn-9fbb` (the step), `bhn-ixp` (the check), `bhn-cqv` (the condition) |
| C2, build dependencies | Fixed: plan, Build order B3 and B8; B3 publishes fragment names and `bhn-51k4` checks the files; `bhn-ixp` builds on 011's declared signature; `bhn-ibwg` waits on `bhn-ixp` |
| C3, Phase 3 binding | Fixed: spec FR-052 (binding paragraph); plan B11; tasks `bhn-3ki5`, `bhn-gxp0`, with spec 009 and spec 24 downstream |
| C4, SC-005 | Fixed: spec SC-005, US5 scenario 4; task `bhn-4hxg` |
| C5, loader aggregation | Fixed: spec FR-004, FR-042, SC-003, US2 scenario 4; task `bhn-5xx` |
| C6, VOID timing | Fixed: spec FR-017, US3 scenarios 4 and 5; research R10; data-model, staged gate; tasks `bhn-bq8`, `bhn-pfx`, `bhn-qgpq` |
| C7, Phase 2 evidence inputs | Fixed: spec FR-060, SC-006; research R2; data-model, `RecordFacts` and `FactReader`; tasks `bhn-bmzl`, `bhn-lnu`, `bhn-fl87` (final SC-006 run on the real adapter) |
| C7, real producers of the late facts | Deferred: Phase 4. Check orchestration, the critique verdicts and IR-172's handoff aren't filed. Swap `bhn-e3aj`, gate `bhn-atn9` |
| C8, block coverage | Fixed: FR-037 and FR-055 map to `bhn-3ki5`'s chain and audit-absent cases; FR-033 is marked met on `main` (spec FR-033), with a regression case in `bhn-et3` |

### Security review

| Source | Disposition |
| --- | --- |
| S1, writes across files | Fixed: spec FR-061, SC-012; research R17; tasks `bhn-sbmn` (boundary: `test_boundary_conflict`, `test_boundary_failure_between_writes`), `bhn-v4jn` (consumers: `test_*_failure_then_retry`, `test_overlapping_policy_set_and_transition`) |
| S2, file boundary | Fixed: spec FR-062; task `bhn-sbmn` (`test_read_escapes_project_root`, `test_read_escapes_provider_package`, `test_read_through_symlinked_parent`, `test_read_non_regular_file`, `test_write_to_symlink_target`) |
| S3, resource bounds | Fixed: spec FR-063; research R18; task `bhn-jg26` (`test_flow_file_over_size_bound`, `test_flow_file_over_depth_bound`, `test_policy_file_over_size_bound`, `test_diagnostics_cap`, `test_activation_list_over_bound`, `test_shipped_flow_within_bounds`) |
| S3, CEL cost budget | Deferred with spec 002, which leaves cost budgets out of scope (002, Assumptions), with no phase set. The activation-list bound of FR-063 caps a comprehension's work meanwhile |
| S4, diagnostic disclosure | Fixed: spec FR-064; tasks `bhn-zmw6` (`test_finding_paths_not_host_paths`, `test_excerpt_bounds`, `test_excerpt_omits_sensitive_value`, `test_logs_hold_no_source`), `bhn-8y9r` (reruns them on 008's finding) |
| S5, evidence consistency | Fixed: spec FR-065; research R16; task `bhn-u6w` (`test_freeze_bytes_changed`, `test_freeze_manifest_changed`) |

### Checklist items that failed

| Source | Disposition |
| --- | --- |
| api CHK002 | Fixed: FR-050, FR-052, FR-053, FR-056 |
| api CHK005 | Fixed: FR-054 |
| api CHK007 | Fixed: FR-004, FR-042, SC-003 |
| api CHK009 | Fixed: FR-052 |
| flow CHK004 | Fixed: SC-005 |
| flow CHK005 | Fixed: FR-017 |
| flow CHK008 | Fixed: FR-004, FR-060 |
| flow CHK009 | Fixed: FR-058, FR-059 |
| security CHK003 | Fixed: FR-062 |
| security CHK004 | Fixed: FR-064 |
| security CHK005 | Fixed: FR-063 |
| security CHK007 | Fixed: FR-047 |
| security CHK008 | Fixed: FR-061, SC-012 |
| security CHK009 | Fixed: FR-057 |

### Task review

| Source | Disposition |
| --- | --- |
| T1, swaps outside the gates | Fixed: `bhn-ur0w` waits on every Phase 2 task, all eight Phase 2 swaps included. `bhn-1mgn` waits on `bhn-ur0w`, and the new final gate `bhn-atn9` waits on all 42 other tasks. `bhn-3ki5` waits on `bhn-bnny` and `bhn-6en6`, and `bhn-gxp0` on `bhn-6en6`. Smoke commands: `uv run python -m flow_run --record-copy <copy>`, with `--through-chain` at Phase 3 and `--facts producers` at Phase 4. Deferred past Phase 2: `bhn-e3aj` only |
| T2, loader and end-to-end order | Fixed: `bhn-5xx` waits on `bhn-sock` and `bhn-occu`; `bhn-lnu` reaches `bhn-9fbb` through `bhn-ixp` and `bhn-qgpq` |
| T3, interpreter scope | Fixed: `bhn-fcc` is the transition core; new `bhn-qgpq` wires next actions, obligations and the merge into the public transition. No edge reversed |
| T4, S1 recovery | Fixed: `bhn-sbmn` holds the writer and boundary; new `bhn-v4jn` tests failure, fresh read and retry on policy, transition and freeze, and the overlapping CLI and agent calls |
| T5, C7 interfaces | Fixed: `bhn-lnu` names each source; gated advances write a decision and plain edges none; `bhn-fl87` reruns the end-to-end test on the real adapter |
| T6, approval baseline | Fixed: `bhn-ixp` holds the whole stage-check acceptance and waits on `bhn-9fbb`; `test_release_unapproved`, `test_sealed_bundle_writer_is_none`. FR-044, FR-046 and SC-008 reconciled |
| T6, `bhn-ibwg` blocks on `bhn-ixp` | Lead-approved exception: the single authorized 011 edge, kept |
| T7, edges and producers | Fixed: the edge to `bhn-eua` is removed, and `bhn-sock` has its `external_dependency`. Swap texts say `related`, never blocks. Live producers linked: `bhn-635k`, `bhn-4wby`, `bhn-hzwe`, `bhn-vmhn`, `bhn-jyf5`. `bhn-58gb` and `bhn-e3aj` keep a note, because their producers aren't filed |
| T8, frozen-marker reader | Fixed: spec FR-047; `bhn-u6w` adds `frozen()` and `test_frozen_reader`; related to 003's `bhn-psgd`, `bhn-csex`, `bhn-h9md` |
| T9, S2, S4, S5 cases | Fixed: `bhn-sbmn`, `bhn-zmw6`, `bhn-8y9r` (waits on `bhn-zmw6`), `bhn-u6w` |
| T10, binding acceptance | Fixed: `bhn-3ki5`, `bhn-gxp0` (argument budget, outbound commit, audit and provenance, audit-absent, unchanged state on reads); the job `ResultFinaliser` is marked not applicable |
| T11, partial acceptance | Fixed, one case per task: hand-edited stage, `bhn-fcc` (`test_hand_edited_stage`). Approved user VOID, `bhn-bq8`. Omitted obligations, `bhn-5yn`. CONCEPT, `bhn-ice`. "First", `bhn-pfx`. `benchhand policy get`, linked to 009's `bhn-xooa` |
| T12, profile placement | Fixed: spec FR-059; `bhn-cqv`, new `bhn-3srt` (`test_profile_findings_block_from_specify`) |
| T13, implicit tests | Fixed: `bhn-jg26`, `bhn-8y9r`, `bhn-1mgn` and `bhn-ur0w` name their tests and commands |

### Cross-spec ledger, 001 section

| Source | Disposition |
| --- | --- |
| 001-Q1 | Fixed: plan, Build order B4 and B5, Questions; swaps `bhn-6en6`, `bhn-bnny` |
| 001-Q2 | Fixed: spec FR-052, FR-053, Assumptions; plan, Contracts; data-model, guide section |
| 001-Q3 | Fixed: spec FR-030, FR-050, FR-052; data-model, descriptors |
| 001-Q4, 007-M6 | Fixed: spec FR-020; research R12; swap `bhn-bwew` on 007's `bhn-vmhn` |
| 001-Q5, 007-M3 | Fixed: spec FR-058; tasks `bhn-occu`, `bhn-cqv` |
| 001-Q6 | Fixed: plan, Build order B10; swap `bhn-58gb` |
| 001-M4 | Fixed: spec FR-004 |
| 001-M10 | Fixed: spec FR-054; task `bhn-3ki5` |
| 003-M1 | Fixed: spec FR-047; task `bhn-u6w`. Read against 003's plan M1: this spec names the reader, and 003's baselines read it |
| 003-M2 | Fixed: spec FR-044, worded as 003's plan M2 proposes; `test_sealed_bundle_writer_is_none` |
| 005-M10, 001-M12 | Fixed: spec FR-059; IR-166 stays with spec 008 |
| 002-M1 | Fixed: spec Assumptions; plan B3; task `bhn-cqv` names the lists 002's B8 writes |
| 002-M2 | Fixed: research R6; data-model `FlowCel`; task `bhn-5xx` |
| 002-M3 | Fixed: spec FR-060; research R2; tasks `bhn-sock`, `bhn-cqv` |
| 002-M4 | Fixed: spec FR-007 |

## Decisions made at analyze

These are technical and ownership calls, recorded here and in research R17 and R18:

- **VOID timing (FR-017).** The transition service processes a pending automatic VOID at the next transition
  call for the project, before that call's step. The producing check writes nothing.
- **Write boundary (FR-061).** Decision first, then effect. A content-hash check refuses an overlapping write,
  because spec 003 forbids lock files and a lease in `state.sqlite` wouldn't survive SC-009's deletion.
- **Bounds (FR-063).** 1 MiB and 64 levels, as spec 011's arguments; 100 issues per load; 10,000 entries per
  activation list.
- **Excerpts (FR-064).** One line of the located expression, at most 200 characters, never a non-expression value
  or an approval quote.
- **Late facts (FR-060).** One `FactReader` seam, a Phase 4 swap and, by lead ruling 1, a Phase 4 gate
  `bhn-atn9`, which is now this spec's final gate.
- **Frozen-marker reader.** This spec owns `frozen()`, as 003's plan M1 and its swap `bhn-psgd` expect.
- **Breaking changes (lead ruling 6).** No task removes or renames a generated model. `flow/flow` 0.2.0
  (`bhn-occu`) is additive. `record/policy` 2.0.0 (`bhn-4hxg`) is a major bump only because it narrows
  `design_freeze.mode` and `release.mode` to refuse `auto`, which FR-027 already forbids, so it needs no split.
  The guide contract was never on `main`, so dropping it removes nothing.
- **Hand-edited stage.** The engine reports `flow.stage.unapproved` when it derives the gate state. A transition
  from there is refused.
- **Graph file.** It keeps its key scheme: T001 to T025 as created, T026 to T030 for the new tasks, and the 13
  enrolled beads by id. It is a record of the live graph and must not be fed to `bd create --graph` again.

## Checklist counts

| Checklist | Before: pass / fail | After: pass / fail |
| --- | --- | --- |
| api | 5 / 4 | 9 / 0 |
| flow | 5 / 4 | 9 / 0 |
| security | 3 / 6 | 9 / 0 |
| requirements | 16 / 0 | 16 / 0 |

## Coverage

Every active FR maps to at least one task. FR-024 was removed at clarification.

| FR | Tasks |
| --- | --- |
| FR-001 | `bhn-occu`, `bhn-sock`, `bhn-cqv` |
| FR-002 | `bhn-cqv` |
| FR-003 | `bhn-5xx` |
| FR-004 | `bhn-5xx`, `bhn-sock`, `bhn-fl87` |
| FR-005 | `bhn-5xx`, `bhn-fl87` |
| FR-006 | `bhn-0yrk` |
| FR-007 | `bhn-5xx` |
| FR-008 | `bhn-fcc`, `bhn-bnny` |
| FR-009 | `bhn-fcc` |
| FR-010 | `bhn-fcc`, `bhn-qgpq` |
| FR-011 | `bhn-fcc` |
| FR-012 | `bhn-fcc`, `bhn-bmzl`, `bhn-9fbb` |
| FR-013 | `bhn-fcc` |
| FR-014, FR-015 | `bhn-glzn` |
| FR-016 | `bhn-glzn`, `bhn-bnny` |
| FR-017 | `bhn-bq8`, `bhn-pfx`, `bhn-qgpq` |
| FR-018 | `bhn-fcc`, `bhn-sbmn`, `bhn-bnny` |
| FR-019 | `bhn-5yn`, `bhn-qgpq` |
| FR-020 | `bhn-5yn`, `bhn-bwew` |
| FR-021 | `bhn-5yn`, `bhn-qgpq` |
| FR-022 | `bhn-crd` |
| FR-023 | `bhn-5yn` |
| FR-025, FR-026 | `bhn-et3` |
| FR-027 | `bhn-4hxg`, `bhn-et3`, `bhn-ice`, `bhn-9fbb` |
| FR-028 | `bhn-et3`, `bhn-4hxg` |
| FR-029 | `bhn-et3`, `bhn-cqv` |
| FR-030 | `bhn-et3`, `bhn-gxp0`, `bhn-v4jn` |
| FR-031 | `bhn-et3`, `bhn-crd` |
| FR-032 | `bhn-ice`, `bhn-bnny` |
| FR-033 | `bhn-et3`, regression only (met on `main`) |
| FR-034 | `bhn-dgln` |
| FR-035, FR-036 | `bhn-crd`, `bhn-qgpq` |
| FR-037 | `bhn-3ki5`, backed by spec 008's builder |
| FR-038 | `bhn-pfx`, `bhn-qgpq` |
| FR-039 to FR-041 | `bhn-pfx` |
| FR-042 | `bhn-5xx`, `bhn-8y9r` |
| FR-043, FR-044 | `bhn-ixp` |
| FR-045 | `bhn-occu`, `bhn-sock`, `bhn-ixp` |
| FR-046 | `bhn-cqv`, `bhn-ixp` |
| FR-047, FR-048 | `bhn-u6w` |
| FR-049 | `bhn-g9x` |
| FR-050 | `bhn-ftjx`, `bhn-gxp0` |
| FR-051 | `bhn-lnu`, `bhn-58gb` |
| FR-052, FR-053 | `bhn-p7y1` |
| FR-054 | `bhn-3ki5`, `bhn-gxp0` |
| FR-055 | `bhn-3ki5`, `bhn-gxp0`, backed by spec 011's chain |
| FR-056 | `bhn-ftjx` |
| FR-057 | `bhn-9fbb`, `bhn-ixp`, `bhn-cqv` |
| FR-058 | `bhn-occu`, `bhn-cqv` |
| FR-059 | `bhn-sock`, `bhn-cqv`, `bhn-3srt` |
| FR-060 | `bhn-sock`, `bhn-bmzl`, `bhn-cqv`, `bhn-lnu`, `bhn-e3aj` |
| FR-061 | `bhn-sbmn`, `bhn-v4jn` |
| FR-062 | `bhn-sbmn` |
| FR-063 | `bhn-jg26` |
| FR-064 | `bhn-zmw6`, `bhn-8y9r` |
| FR-065 | `bhn-u6w` |

Success criteria, each with its tasks:

- SC-001: `bhn-fcc`.
- SC-002: `bhn-cqv`.
- SC-003: `bhn-5xx`, `bhn-fl87`.
- SC-004: `bhn-5yn`.
- SC-005: `bhn-4hxg`, `bhn-et3`, `bhn-ice`.
- SC-006: `bhn-lnu`, `bhn-fl87`.
- SC-007: `bhn-pfx`, `bhn-qgpq`.
- SC-008: `bhn-ixp`.
- SC-009: `bhn-bmzl`, `bhn-lnu`.
- SC-010: `bhn-p7y1`, `bhn-gxp0`.
- SC-011: `bhn-5yn` (IR-001), `bhn-bwew` (IR-048), `bhn-ice` (IR-061), `bhn-58gb` (IR-083).
- SC-012: `bhn-v4jn`.

## needs-011

These are written against spec 011's current FRs. The lead reconciles them after 011's second fix pass.

1. `bhn-3ki5`'s argument case uses 011 FR-069: 1 MiB, 64 levels, `chain.validation.arguments_too_large`. FR-063
   reuses the same two numbers for flow and policy files. If 011 changes its wire-size bound, decide whether
   FR-063 follows.
2. `bhn-3ki5` and `bhn-gxp0` assert one audit entry per call, refusals included (011 FR-043). The flow tools are
   `sync` and start no job, so a change to the audit job id doesn't reach them.
3. The job `ResultFinaliser` (011 FR-062) is marked not applicable to all three tools. A change to its signature
   doesn't reach this spec.
4. FR-062 cites 011 FR-065's allowed roots for the engine's own reads.
5. `bhn-ibwg` still waits on `bhn-ixp`, which now waits on `bhn-9fbb`, so 011's swap lands one task later.

## Owner questions

1. **The release approval step (FR-057).** The user approves release through `flow.transition` at stage
   `release`, and the stage doesn't move. Until then a `release` ask is refused with that step as the next action.
   Recommended: accept. It is the one place the existing rule that release needs the user (FR-027) can be checked.
2. **Profile findings block from `specify` on (FR-059).** An open finding of spec 005's profile check blocks the
   edge out of `specify` and every later gate. Recommended: accept. It follows the prototype's "from specify on",
   which 005 FR-008 quotes.

## Graph-file check

`tasks.graph.json` was regenerated from the live beads (`bd list --parent bhn-mol-g7o --all --json`, 43 tasks).
A script resolved each key to its id. T001 to T025 come from their original titles, and T026 to T030 from
`bd create --graph`'s output. It then compared every node's fields with the live bead and the file's 225 `blocks`
and `related` edges with the live set: equal, with all 43 tasks covered (30 as nodes, 13 enrolled beads by id). The
same pass confirmed that `bhn-atn9` waits on all 42 other tasks and `bhn-ur0w` on all 35 other Phase 2 tasks, that
no 001 task has an outgoing cross-spec `blocks` edge, and that the only incoming one is `bhn-ibwg` to `bhn-ixp`.
`bd dep cycles` found no cycle.
