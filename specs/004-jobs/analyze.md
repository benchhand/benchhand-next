<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek
SPDX-License-Identifier: MPL-2.0
-->

# Analyze: 004-jobs

The analyze pass for 2026-11-28. It applies the plan-level critique and security review, the checklists, the task-level review (`task-review.md`), the ledger's 004 section, and spec 011's changes A1 to A5 and A8 (spec 011 plan, "Changes listed for other specs' analyze"). Spec 011 is settled, so its items are fixes here, not `needs-011` items.

Every high and medium finding is fixed. The three low findings sit in one bead, `bhn-mol-zg6.8` (lead ruling 0).

## Findings

| Source | Sev. | Disposition |
| --- | --- | --- |
| C1 | High | Fixed: spec FR-028; data-model.md row rules and keyed-start diagram; research R2, R5 (`claim_key` apart from the request key); tasks `bhn-7bs9`, `bhn-55v`, `bhn-10c0` (failed replacement launch) |
| C2 | High | Fixed: new FR-050; data-model.md diagram; `bhn-10c0` |
| C3 | High | Fixed: FR-032 (fresh key for a repeatable kind, otherwise the start's recovery action); data-model.md `JobStart`, `JobKinds`, `jobs.result_missing`; `bhn-mol-zg6.4`, `bhn-hnix` |
| C4 | Medium | Fixed: FR-049 (`succeeded`, `failed` and `cancelled` are served; `jobs.not_finalised` for the rest); data-model.md `StartOutcome`; `bhn-rgjg`, `bhn-mol-zg6.3`, `bhn-mol-zg6.4`, spec 24 handoff `bhn-3ca0.1` |
| C5 | Medium | Fixed: FR-007; research R14; `bhn-7bs9`, `bhn-mol-zg6.5` |
| C6 | Medium | Fixed: SC-001, SC-007; `bhn-5qa`, `bhn-mol-zg6.5`, `bhn-55v` |
| C7 | Medium | Fixed: plan B3, B4 waits (011's digest is in its B1, related; the staging text cites spec 003's statement); graph: `bhn-mol-zg6.1` waits on `bhn-sehm`, `bhn-5qa` relates to `bhn-9rut` |
| C8 | Medium | Fixed: FR-046 ownership; FR-049 (spec 011 A4); `bhn-1i5p`, `bhn-3rzy` |
| C9 | Medium | Fixed: FR-033, FR-035, FR-037, FR-038, SC-006; `bhn-mol-zg6.1` |
| C10 | Low | Low bead `bhn-mol-zg6.8` |
| C11 | Low | Low bead `bhn-mol-zg6.8` |
| S1 | High | Fixed: new FR-051 and FR-032, data-model.md (`resultSha256`, `jobs.result_changed`), research R9, tasks `bhn-mol-zg6.3` and `bhn-mol-zg6.4` |
| S2 | High | Fixed: new FR-052; research R8; `bhn-mol-zg6.1` (changed-identity test) |
| S3 | High | Fixed: new FR-053; `bhn-g0wh` (progress, worker output, key policy) |
| S4 | Medium | Fixed: new FR-054; data-model.md `JobKinds`, `jobs.executable_not_approved`; `bhn-hnix` |
| S5 | Medium | Fixed: new FR-055; data-model.md Job settings (defaults and outcomes); `bhn-vtvb` (fields), `bhn-bfou` (admission, writer), `bhn-mol-zg6.6` (storage) |
| S6 | Medium | Fixed: FR-025; data-model.md `jobs.journal_unavailable`; `bhn-55v` |
| T1 | High | Fixed: plan Contracts, three steps 1.1.0, 2.0.0, 3.0.0; FR-043; `bhn-vtvb` is additive, `bhn-5qa` carries the removal |
| T2 | High | Fixed on the 004 side: the graph file is regenerated from the live beads; `bhn-mol-zg6.1` relates to `bhn-l9w` and `bhn-98o` with notes. Cross-spec request below for `bhn-98o` |
| T3 | High | Fixed: `bhn-f2xh` is the Phase 2 gate and waits on both Phase 2 swaps; new Phase 4 gate `bhn-mol-zg6.7` waits on `bhn-07n7` and `bhn-f2xh` |
| T4 | High | Fixed: data-model.md per-tool input anchors; `bhn-1i5p` |
| T5 | High | Fixed: `bhn-dpom` is the protocol only (FR-057), and `bhn-mol-zg6.3` the reap-time consumer; `bhn-3rzy` tests the descriptor and the completion audit |
| T6 | High | Fixed: `bhn-3ca0.1` under the spec 24 epic, related from `bhn-rgjg` and `bhn-mol-zg6.4` |
| T7 | High | Fixed: `bhn-10c0` names `test_job_start_transaction.py` with overlapping services |
| T8 | Medium | Fixed: `bhn-5qa` (row fields, digest equality), `bhn-55v` (reason names the key, replay across services) |
| T9 | Medium | Fixed: `bhn-55v` waits on `bhn-f2f5` and holds the keyed re-run; `bhn-sehm` writes the signature, so `bhn-dpom` doesn't touch `jobs.md`; `bhn-3hdo` waits on `bhn-5qa`, relates to `bhn-n5h2` |
| T10 | Medium | Fixed: `bhn-rgjg` (fresh-service status, SC-009 on `job_status`), `bhn-mol-zg6.4` (absent results, both branches) |
| T11 | Medium | Fixed: `bhn-mol-zg6.1` |
| T12 | Medium | Fixed: `bhn-g0wh`, `bhn-hnix`; `bhn-bfou` split into the settings (`bhn-vtvb`), admission and writer (`bhn-bfou`) and storage (`bhn-mol-zg6.6`) |
| T13 | Medium | Fixed: `bhn-rgjg` split (`bhn-mol-zg6.4`); `bhn-5qa` split (`bhn-mol-zg6.5`); `bhn-1i5p` waits on `bhn-vtvb`, not on `bhn-rgjg` |
| T14 | Low | Low bead `bhn-mol-zg6.8` |
| Checklists, 16 fails | (none) | Fixed, each re-marked with its FR (counts below) |
| Ledger 003-M5 | (none) | Fixed: FR-033, FR-038; research R8 |
| Ledger 003-M6 | (none) | Fixed: already in `bhn-vtvb` |
| Ledger 004-M11, M12 | (none) | Fixed: the edge case on old run files; SC-011 |
| Ledger 004-Q1 to Q5 | (none) | Fixed: Q1 in the edge case and plan, Q2 in FR-056, Q3 in FR-054, Q4 in FR-049. FR-020 stands for Q5, which spec 011 applied |
| Ledger 010-M1 | (none) | Fixed: new FR-056; data-model.md `JobWork` |
| Ledger 010-M2 | (none) | Fixed: already in `bhn-vkwi` |
| 011 A1, A2, A3 | (none) | Fixed: new FR-057; data-model.md `FinishedJob`, `ResultFinaliser`; research R10; `bhn-dpom` drops the retired signature |
| 011 A4 | (none) | Fixed: FR-049 |
| 011 A5 | (none) | Fixed: new FR-059; `bhn-mol-zg6.4` |
| 011 A8 | (none) | Fixed: new FR-058; data-model.md bounds; `bhn-mol-zg6.2` (2.0.0, after `bhn-vtvb`; `bhn-ozek` waits on it, a lead-approved exception) |

Counts: 58 fixed (9 C, 6 S, 13 T, 16 CHK, 14 ledger and 011 rows), 3 low in the bead, none deferred, none rejected.

## Checklists

| File | Before (pass / fail) | After |
| --- | --- | --- |
| `api-contract.md` | 5 / 5 | 10 / 0 |
| `job-lifecycle.md` | 5 / 5 | 10 / 0 |
| `security.md` | 2 / 6 | 8 / 0 |
| `requirements.md` | 16 / 0 | 16 / 0 |

## Coverage

| FR | Tasks |
| --- | --- |
| FR-001, FR-002, FR-005, FR-006, FR-031, FR-045 | `bhn-5qa` |
| FR-003, FR-004 | `bhn-7bs9`, `bhn-5qa`, `bhn-10c0` |
| FR-007, FR-008, FR-009 | `bhn-7bs9`, `bhn-mol-zg6.5` |
| FR-010 | `bhn-7bs9`, `bhn-3hdo` |
| FR-011 to FR-018 | `bhn-f2f5` (FR-016, FR-018 also `bhn-7bs9`; FR-017 also `bhn-rgjg`) |
| FR-019, FR-044 | `bhn-vtvb`, `bhn-55v` |
| FR-020 | `bhn-5qa`, `bhn-sehm` |
| FR-021, FR-022, FR-025, FR-027 | `bhn-55v` |
| FR-023, FR-028 | `bhn-7bs9`, `bhn-55v` |
| FR-024, FR-050 | `bhn-10c0` |
| FR-026 | `bhn-vtvb`, `bhn-1i5p` |
| FR-029, FR-030 | `bhn-rgjg`, `bhn-3ca0.1` (Phase 3) |
| FR-032 | `bhn-rgjg`, `bhn-mol-zg6.4` |
| FR-033 to FR-037, FR-052 | `bhn-mol-zg6.1` |
| FR-038 | `bhn-sehm`, `bhn-mol-zg6.1` |
| FR-039 to FR-042 | `bhn-kzf4`, `bhn-07n7` (Phase 4) |
| FR-043 | `bhn-vtvb`, `bhn-mol-zg6.2`, `bhn-5qa` |
| FR-046 | `bhn-1i5p`, `bhn-rgjg`, `bhn-3ca0.1` |
| FR-047 | `bhn-rgjg`, `bhn-hinx` |
| FR-048, FR-054 | `bhn-hnix` |
| FR-049 | `bhn-mol-zg6.4`, `bhn-3rzy` |
| FR-051 | `bhn-mol-zg6.3`, `bhn-mol-zg6.4` |
| FR-053 | `bhn-g0wh` |
| FR-055 | `bhn-vtvb`, `bhn-bfou`, `bhn-mol-zg6.6` |
| FR-056 | `bhn-16jl`, `bhn-vkwi` |
| FR-057 | `bhn-dpom`, `bhn-mol-zg6.3`, `bhn-3rzy` |
| FR-058 | `bhn-mol-zg6.2` |
| FR-059 | `bhn-mol-zg6.4` |

Every SC has a task:

| SC | Tasks |
| --- | --- |
| SC-001, SC-010 | `bhn-5qa` |
| SC-002, SC-003 | `bhn-55v` |
| SC-004, SC-005 | `bhn-f2f5` |
| SC-006 | `bhn-mol-zg6.1` |
| SC-007 | `bhn-mol-zg6.5`, `bhn-55v` |
| SC-008 | `bhn-kzf4` |
| SC-009 | `bhn-rgjg` |
| SC-011 | `bhn-hnix`, `bhn-mol-zg6.4` |

## The graph

- Review gates: `bhn-f2xh` (Phase 2) waits on all 26 Phase 2 tasks, the swaps `bhn-3hdo` and `bhn-3rzy` and the low bead included. `bhn-mol-zg6.7` (Phase 4) waits on `bhn-07n7` and `bhn-f2xh`.
- Cross-spec `blocks` edges: only `bhn-zjg6` → `bhn-dpom` and `bhn-ozek` → `bhn-mol-zg6.2`, both lead-approved exceptions. The live-only edge `bhn-5qa` → `bhn-eua` (a closed ADR bead) is T14 in the low bead.
- `bd dep cycles`: none.
- `tasks.graph.json` is regenerated from the live beads, not hand-edited. Its nodes are `bd list --parent bhn-mol-zg6 --all --json` (29). Its edges are each node's non-parent dependencies plus every inbound edge from `bd dep list <id> --direction up` (112). Nodes use the live id as their key.

## needs-011

- FR-058's test compares against spec 011's `JOB_HANDLE_MAX_BYTES`. The constant's module isn't named in spec 011's plan; `bhn-mol-zg6.2` imports it from wherever `bhn-ozek` defines it.
- `bhn-3rzy` expects the completion audit entry to carry the job id from `FinishedJob.job_id` (the audit job id of spec 011's second pass).

## Cross-spec requests

- **Spec 003, `bhn-98o`**: it expects the job service's start to run garbage collection. This spec's start doesn't (FR-033, ledger 003-M5). Its acceptance should run spec 003's collection itself, and prove that a known-stale staging folder removed by this service doesn't block it (task-level review T2). The ledger's 004 section asked for this decision; spec 003 owns the bead.

## Owner questions

None. Each call here is technical, ownership or wording: the version steps, the limit defaults, the recovery branch and the finding codes. None changes what a user sees beyond the specified tools.
