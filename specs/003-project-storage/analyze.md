<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# Analyze: 003-project-storage

The analyze step applied every review finding to the spec and the task graph, on 2026-11-28. The inputs were
`plan-review.md` (C1 to C8 and S1 to S9), `task-review.md` (T1 to T14), the cross-spec ledger's 003 section
and its lead and owner decisions, and the spec 011 conformance checklist. The live tasks are the children of
the implement step `bhn-mol-9jv`.

Under the owner's severity rule (2026-11-28), every high and medium finding is fixed in this pass. The low
findings are collected in one bead, `bhn-zv5a`.

## Findings

Paths are relative to `specs/003-project-storage/`. A task is named by its graph key and its bead.

### Plan-level review

| Source | Severity | Disposition |
|---|---|---|
| C1 | High | Fixed. spec.md FR-060 defines the publish order, with the version folder as the commit point, when a reader may use a version, and how the next seal completes an interrupted one; SC-013 counts recoveries. Task T042 `bhn-mol-9jv.3` tests a kill at every boundary. |
| C2 | High | Fixed. spec.md FR-027 un-ignores every file of each record snapshot, whatever its extension; only generated binaries follow the storage choice (FR-028). FR-029 marks the sealed folders `-text`, so checkout conversion can't change a hashed byte. T025 `bhn-lzm6` tests the managed files with `git check-ignore` and `git check-attr`. |
| C3 | Medium | Fixed. data-model.md, Staged build, adds `parts.<PN>.outputs`; an output that no part lists is assembly-wide (spec.md FR-054, FR-050). T001 `bhn-1pt9` and T032 `bhn-g52d` cover both output classes, and so does T004 `bhn-hw5u`'s payload example. |
| C4 | Medium | Fixed. spec.md FR-061 gives one total order, completion time then job id, and the cutoff for late check results; FR-058 applies the same order to cleanup. T041 `bhn-mol-9jv.2` builds the order and the cutoff before the seal consumes them. |
| C5 | Medium | Fixed. spec.md FR-066 names the Phase 2 storage setup entry point that records `storage.main_line`; the CLI stays Phase 3 (plan.md, Build order and phases). T026 `bhn-xqpt`; the Phase 2 gate T040 `bhn-nsrm` calls it. |
| C6 | Medium | Fixed. spec.md FR-050 gives `version.seal` its typed key field and the pre-work choice by spec 011's FR-011 threshold; data-model.md, `version.seal`, types the key by spec 004's `IdempotencyKey` (`bhn-vtvb`). T036 `bhn-cgqc` delivers the descriptor with its key. |
| C7 | Medium | Fixed. spec.md FR-059 defines the version digest, the sha256 of the raw `manifest.json` bytes, used by claims, carried results, tool payloads and approvals, apart from the RFC 8785 build digest (FR-054). Tasks T001, T003 `bhn-3ng5` and T028 `bhn-9fx2`. |
| C8 | Medium | Fixed. Migrate's work is removed (T1 below); plan.md names the audit path under `.benchhand/logs/`, the table registration and unavailable interface (FR-043), and the staging and digest references; quickstart.md drops deprecated apply, keeping only its refusal (FR-002). |
| S1 | High | Fixed. spec.md FR-063 sets the allowed roots, relative member paths and regular-file rule, opened from a root handle without following links, legacy reads included; FR-010 reports a link at any part of the path. T014 `bhn-kumu` is the primitive; each consumer task tests its adoption. |
| S2 | High | Fixed. spec.md FR-062: the seal hashes the bytes it writes, refuses an output changed since the staged manifest with `version.build_changed`, and carries a staged result only when the `staged_results` table shows benchhand's writer published it; no audit entry is the trust source. T022 `bhn-spyq` and T028 `bhn-9fx2`. |
| S3 | High | Fixed. spec.md FR-034 and FR-035 protect an object from `put` until a durable reference, through copy fallback and with no database. T019 `bhn-xgdg` forces the scan-before-publication interleaving with the database unavailable. |
| S4 | Medium | Fixed. spec.md FR-064 sets byte, entry and depth budgets, and named refusals on a full disk and on cancellation that delete no live or cited artifact; plan.md and research.md R17 hold the values. T021 `bhn-fn9s`. |
| S5 | Medium | Fixed. spec.md FR-065: private folder and file modes, home paths shown as `~`, control characters escaped, and no credential-bearing value in a finding, manifest, claim or row. Audit rules stay with spec 011. T011 `bhn-4upx`. |
| S6 | Medium | Fixed. spec.md FR-011 counts an entry absent only when its file is a well-formed LFS pointer whose object ID equals the manifest's sha256; any other pointer is reported as changed. T018 `bhn-iiwk`. |
| S7 | Medium | Fixed. spec.md FR-023 bounds the `.git` metadata reads to the named files, each a regular file under a size limit, and tells a malformed or unreadable repository apart from a non-git project. The read still runs no subprocess. T023 `bhn-ji8c`. |
| S8 | Medium | Fixed. spec.md FR-047 ties renew and release to one acquisition's token, so a stale holder stops before it publishes; correctness doesn't depend on a lease or the database. T012 `bhn-3smg`. |
| S9 | Medium | Fixed. spec.md FR-008 refuses to publish over any existing target, an empty folder included, and the edge cases say how to recover. T017 `bhn-q6ve`. |

### Task-level review

| Source | Severity | Disposition |
|---|---|---|
| T1 | High | Fixed. `bhn-89wu` (T007) and `bhn-ncv6` (T013) are closed. The apply refusal, the future copy rule and the no-write-under-`hw/` check moved to `bhn-aef`. spec.md FR-002, FR-045 and FR-049 no longer build anything for migrate. |
| T2 | High | Fixed. Build order and the check cutoff split out as T041 `bhn-mol-9jv.2`, which the seal T027 `bhn-4wby` waits on. Publication and recovery are T042 `bhn-mol-9jv.3`, with reader-visibility and retry tests at each FR-060 boundary, carried-check publication included. |
| T3 | High | Fixed. spec.md FR-062 defines writer trust and byte binding. T022 and T028 verify trusted results after a restart, reject a self-consistent result with no writer row, and refuse a changed output with `version.build_changed`. |
| T4 | High | Fixed. The tool body is split: T037 `bhn-90es` for `version.parts`, T043 `bhn-mol-9jv.4` for `version.seal`. T043 tests both descriptors and annotations, an over-budget call with no body effect, the stage refusal before seal work, both refusal shapes and finding order, and exactly-once finalisation of an async seal. It is `related` to 011's finaliser `bhn-zjg6`, with an `external_dependency` note. |
| T5 | High | Fixed. The Phase 2 gate T040 `bhn-nsrm` waits on every Phase 2 task, the jobs swap T009 `bhn-fz5a` included; the frozen-reader swap was closed (T10). The Phase 3 gate T044 `bhn-mol-9jv.5` waits on both tool bodies and the Phase 2 gate. The final gate, T045 `bhn-mol-9jv.6`, waits through `blocks` on every other open child, 45 of 45, the Phase 4 swap T020 included. |
| T6 | Medium | Fixed. The safe-path primitive T014 `bhn-kumu` and bounded I/O T021 `bhn-fn9s` are split from adoption, which each consumer tests. T006 `bhn-3gd1` waits on T014. Scratch classification moved to T034 `bhn-9rr9`, whose staged-result test waits on T022. T038 `bhn-exmc` waits on T021 and checks its own docs. |
| T7 | Medium | Fixed. T025 keeps the managed-file renderer and the `git check-ignore` and `git check-attr` tests. The ten real seals and the clone checks, with a supplier STEP fixture, moved to T039 `bhn-x94n`, which waits on setup T026. spec.md FR-027 and FR-029 and SC-003 tell required snapshot bytes apart from optional binaries. |
| T8 | Medium | Fixed. T019 forces each interleaving across pin, copy, publish and collect, a live staged reference included. T033 `bhn-phpm` forces the database-unavailable path in the seal race. `bhn-l9w` and T012 assert build acquire, heartbeat and release, and that a stale holder stops. |
| T9 | Medium | Fixed. Spec 003 runs its own collection (spec.md FR-068, ledger 003-M5): the seal runs it after cleanup. Spec 004's start removes stale staging without collecting. `bhn-98o`'s kill test now runs `storage.collect(layout)` (`bhn-xgdg`), and its link to `bhn-mol-zg6.1` is `related`, with no hard edge. |
| T10 | Medium | Fixed, with one part deferred. The jobs swap T009 `bhn-fz5a` is `related` to `bhn-3hdo`, and the key scalar T036 to `bhn-vtvb`. The frozen-reader swap `bhn-psgd` (T031) is closed: no stub is needed, because the frozen marker's contract is on main and spec 003 owns its reader (ledger 003-M1), now in T030 `bhn-csex`, which is `related` to `bhn-u6w`. The `staging_state()` switch is tested in T019, `related` to `bhn-mol-zg6.1`, and the job-id switch in `bhn-l9w`. T036's hard edge is now `related`. Deferred: T020 `bhn-t5xe` stays `related` to spec 33's epic `bhn-agwd` until spec 33's tasks step files the borrowing task (Phase 4); its criteria say to move the link then. |
| T11 | Medium | Fixed. T015 `bhn-btc7` and T018 have parameterized snapshot and post-seal cases for every junk pattern and a pre-rule-change fixture (FR-018). T027 has a multi-version seal that verifies each version and counts one stored object (SC-005). |
| T12 | Medium | Fixed. T004's payload example holds both output classes; T021 injects cancellation; T011 asserts credential omission and private database and log files; T023 tests the scope and size of worktree metadata beside the valid worktree case. |
| T13 | Low | Collected in `bhn-zv5a`. The criteria already name their pytest files and real stub ids; the bead verifies them at each task's close. |
| T14 | Low | Collected in `bhn-zv5a`. The `bhn-aef` to `bhn-eua` hard edge is removed, and the enrolled beads' related links are recorded below, under Graph file. |
| A1 | Low | Found at analyze and collected in `bhn-zv5a`. Four FRs are tested but not cited by their beads (Coverage). |

### Cross-spec ledger, 003 items

| Source | Disposition |
|---|---|
| 001-M11 | Fixed. spec.md FR-053 cites spec 001's FR-043 and FR-046. |
| 003-M3, 005-M5 | Fixed. No task waits on spec 005 for a part's `rev`; plan.md, Cross-spec interfaces, row M3. |
| 005-M4 | Fixed. spec.md FR-059, the version digest that `approval.manifest_sha256` cites. T001, T002 `bhn-1lo4` and T038. |
| 004-M6 | Fixed. spec.md FR-022 names `.benchhand/staging/<job-id>/` and `build.json` in one place. `bhn-l9w` and T038. |
| 004-M7 | Fixed. spec.md FR-043 gives table registration and the unavailable signal. T008 `bhn-n5h2`. |
| 004-M5 | Fixed. spec.md FR-003 and FR-043 sanction `.benchhand/logs/jobs/`. T005 `bhn-w6h0`. |
| 003-M11, 010-M5 | Fixed. spec.md FR-042: one helper names the user state folder and the user cache folder. T010 `bhn-e1u0`. |
| 003-M14, 003-Q4 | Fixed. spec.md FR-002: migrate's apply, `--resume` and `--undo` refuse and write nothing, and the future copy rule is documented. `bhn-aef`. |
| 003-Q2 | Fixed. spec.md FR-023 and FR-066: `design/product.yaml` `storage.main_line`, written at setup. T002 and T026. |
| 002-M5, 002-Q1 | Fixed. spec.md FR-003 places compiled rule bundles under `.benchhand/rules/`. T005 and T025. |
| 003-M13 | Deferred to merge, as the ledger says: T015 `bhn-btc7` changes the design plan and the catalogue's "project ignore rules" to the fixed junk rule set. |
| 003-M5 (004's section) | Fixed. spec.md FR-068; see T9. |
| 003-M6 (004's section) | Fixed on this side. T036 types the key by `bhn-vtvb`; spec 004 delivers the scalar. |
| 003-M4 (005's section) | Fixed on this side. T002 `bhn-1lo4` replaces the boolean with the three-value storage choice. |
| 003-Q1, 003-Q3 | Applied. spec.md FR-024 and T024 `bhn-h9md` (the losing claim is deleted in git); plan.md, Complexity Tracking (the object store). |

**Counts by disposition.** Review findings: 29 fixed (17 plan-level, 12 task-level), one with a deferred part
(T10, Phase 4, spec 33's producer task), 3 low collected in `bhn-zv5a` (T13, T14, A1), none rejected. Ledger
items: 15 applied, one deferred to merge (003-M13).

## Checklists

| Checklist | Before | After |
|---|---|---|
| `checklists/requirements.md` | 16 pass, 0 fail | 16 pass, 0 fail; each item re-marked with the FRs it rests on |
| plan-review, API and contract | 5 pass, 3 fail (C3, C6, C7) | 8 pass (FR-054, FR-050, FR-059) |
| plan-review, Security | 3 pass, 9 fail (S1 to S9) | 12 pass (FR-063, FR-062, FR-034 and FR-035, FR-064, FR-065, FR-011, FR-023, FR-047, FR-008) |
| plan-review, Storage lifecycle | 5 pass, 5 fail (C1, C2, C4, C5, C8) | 10 pass (FR-060, FR-027 and FR-029, FR-061, FR-066, FR-002) |
| **Total** | **29 pass, 17 fail** | **46 pass, 0 fail** |

No checklist item fails, so none needs a deferral.

## Coverage

Each FR and SC maps to the tasks whose criteria test it. Keys are graph keys; enrolled beads keep their ids.

| Requirement | Tasks |
|---|---|
| FR-001 | T005, `bhn-aef` |
| FR-002 | T006, `bhn-aef` |
| FR-003 | T005 |
| FR-004 | T005 for the path. Deferred to Phase 4: release packaging writes `releases/<REV>/` (plan.md, Build order and phases). |
| FR-005 | T006 |
| FR-006 | T001, T005 |
| FR-007 | T001, T017 |
| FR-008 | T017, T033 |
| FR-009 | T015, T018 |
| FR-010 | T018 (`bhn-iiwk` tests it, uncited: A1) |
| FR-011 | T018 |
| FR-012 | T034 |
| FR-013 | T006, T034 |
| FR-014 | T005 and T035 for the layout. Deferred to Phase 4: the docset producer publishes through B5. |
| FR-015 | T001, T025, T027 |
| FR-016 | T003, T024, T027 |
| FR-017 | T015 |
| FR-018 | T015, T018 |
| FR-019 | T027, `bhn-dap` |
| FR-020 | T018, T039 |
| FR-021 | T030 |
| FR-022 | `bhn-l9w`, `bhn-98o` |
| FR-023 | T002, T023, T027 |
| FR-024 | T003, T024, T027, T030 |
| FR-025 | T005 for the path. Deferred to the phase that brings the scratch workspaces (plan.md, "Phase open"). |
| FR-026 | T025 |
| FR-027 | T025 |
| FR-028 | T002 |
| FR-029 | T025 |
| FR-030 | T027 |
| FR-031 | T025 |
| FR-032 | T016, T025 |
| FR-033 | T016 (`bhn-5852` tests the copy fallback, uncited: A1) |
| FR-034 | T016, T019 |
| FR-035 | T019 |
| FR-036 | T016 |
| FR-037 | T030. The release-side call is deferred to Phase 4. |
| FR-038 | T020 (Phase 4 swap) |
| FR-039 | T008 |
| FR-040 | T008 (`bhn-n5h2` tests the deleted database, uncited: A1) |
| FR-041 | T008 (`bhn-n5h2` tests the reset, uncited: A1) |
| FR-042 | T010 |
| FR-043 | T008, T009 |
| FR-044 | T005, T039 |
| FR-045 | `bhn-l9w` |
| FR-046 | T012 |
| FR-047 | T012, `bhn-l9w` |
| FR-048 | T012, T017, T033, T043 |
| FR-049 | T027 |
| FR-050 | T004, T032, T035, T036, T037, T043 |
| FR-051 | T032, T037, T043 |
| FR-052 | T037 |
| FR-053 | T027, T028, T037, T043 |
| FR-054 | T001, T032, `bhn-l9w` |
| FR-055 | T001, T022, T034 |
| FR-056 | T028 |
| FR-057 | T028 |
| FR-058 | T029, T041 |
| FR-059 | T001, T003, T024, T027, T028 |
| FR-060 | T024, T027, T038, T042, T043 |
| FR-061 | T022, T027, T041, `bhn-l9w` |
| FR-062 | T008, T022, T027, T028 |
| FR-063 | T014 |
| FR-064 | T021, T029 |
| FR-065 | T011 |
| FR-066 | T026 |
| FR-067 | T017 |
| FR-068 | T019, T029, `bhn-98o` |
| SC-001, SC-002 | T039 |
| SC-003 | T025, T039 |
| SC-004 | T015, T018 |
| SC-005 | T016, T027 |
| SC-006 | T008, T039 |
| SC-007 | `bhn-98o` |
| SC-008 | T033 |
| SC-009 | T024 |
| SC-010 | T019 |
| SC-011 | T028 |
| SC-012 | T029 |
| SC-013 | T042 |

## needs-011

Spec 011 is in its second fix pass. These points are written against 011's current FRs; the lead reconciles
them.

1. **The no-follow walk.** spec.md FR-063 opens every member from a root handle without following links
   (T014 `bhn-kumu`). Spec 011's FR-065 (`bhn-u5hi`) applies the same walk to the files a tool reports. Should
   one module serve both? See plan.md, Spec 011 conformance, row 8, and research.md R16.
2. **The wire-size bound.** A large `version.parts` payload is cut by spec 008's builder through the chain,
   never by the body (T037 `bhn-90es`). 011's bound is changing.
3. **The finaliser signature and the audit job id.** An async `version.seal` is finalised exactly once
   through 011's finaliser `bhn-zjg6` (011 FR-062), and its audit entries carry the job id (T043
   `bhn-mol-9jv.4`). Both are changing in 011's pass.

## Owner questions

None. Each finding was a technical, ownership or wording call, decided and recorded above. The user-visible
change is migrate's refusal (FR-002), and it follows the owner's answer 003-Q4.

## Graph file

`tasks.graph.json` holds the 42 open children created at the tasks step and since, keyed T001 to T045
(T007, T013 and T031 are dropped), and their 224 edges. It was checked against the live beads
(`bd list --parent bhn-mol-9jv --all --json`): each node matched an open child by title, with the
`parent_id` `bhn-mol-9jv` and the spec id `003-project-storage`. The graph's 224 edges are the 211 live
non-parent edges from those nodes, plus the 13 from the enrolled beads below, written with `from_id`. Each
graph edge exists live. Each live non-parent edge from an open child is in the graph. The check found no edge
missing from either side.

Closed children kept out of the graph: `bhn-mol-9jv.1` (a duplicate of `bhn-l9w`), `bhn-89wu` and `bhn-ncv6`
(migrate, T1) and `bhn-psgd` (T10).

**Enrolled beads.** These were enrolled at the tasks step and aren't graph nodes. Their edges are in the graph
file under `from_id`, and this table is their enrollment record (T14):

| Bead | Blocks on | Related |
|---|---|---|
| `bhn-aef` | `bhn-w6h0` | none |
| `bhn-dap` | `bhn-l9w` | none |
| `bhn-l9w` | `bhn-1pt9`, `bhn-3smg`, `bhn-btc7`, `bhn-fn9s`, `bhn-q6ve` | `bhn-mol-zg6.1`, `bhn-9rut`, `bhn-xh0h` |
| `bhn-98o` | `bhn-l9w`, `bhn-xgdg` | `bhn-mol-zg6.1` |

`bhn-mol-zg6.1` belongs to spec 004; its links from `bhn-l9w` and `bhn-98o` are advisory. `bd dep cycles` found
no cycle.

## Low findings

`bhn-zv5a`, "003 low review findings", priority 3, labels `spec-003` and `review-low`, holds one acceptance
line each for T13, T14 and A1, and is `related` to the tasks they touch.
