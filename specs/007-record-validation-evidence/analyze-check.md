<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek
SPDX-License-Identifier: MPL-2.0
-->

# Analyze check: 007-record-validation-evidence

Reviewer: GPT-6.2-sol, read-only (run `e5c1fb2c`). The analyze fix pass applies the high and medium findings; lows go to the spec's review-low bead.

**Blocked for owner approval.** Read-only check of spec 007 at `a0a4430e`; no files or beads changed.

| ID | Severity | Where | Problem | Fix |
|---|---|---|---|---|
| S2 / T1 | High | `spec.md:332`, `data-model.md:234`, `bhn-cv54` | The credit dependency and hash-mismatch tests are fixed, but the model describes two reads while FR-039 requires one. The task does not explicitly require no digest for a changed read or version/build mismatch. | Define unstable-read detection without reopening for parse; assert no credit or digest for every integrity refusal. |
| S1 | Medium | FR-044/045, `bhn-f9nh`, `bhn-w38s`, 011 FR-062 at `9fee8f37` | Offline input reconciliation exists. The pending path opens packets after job start, but 011 only stamps inputs reported before start. | Reconcile the job input-reporting contract with 011 and test the completed job’s stamp against the files it actually opened. |
| S3 / T7 | Medium | FR-004/040, `bhn-i1k9` | A secret or host path in the first 120 characters of either criteria string can still be quoted. The test seeds its only criteria secret after the cutoff. | Specify safe comparison text and test sensitive data inside the quoted span, across returned, saved and logged output. |
| S5 | Medium | FR-042, `bhn-d1xj` | An absolute executable path outside the project is not necessarily trusted. The test rejects only a project-local candidate. | Define a trusted source for the executable and test rejection of candidates outside that source. |
| C1 | Medium | FR-014, `quickstart.md:67`, `bhn-bnir` | The named input, skips and swap are in place. The real-record smoke script still calls `validate(root)` without the shipped map, so that probe can exercise the fallback. | Pass the shared map in the shipped-flow smoke script; keep fallback testing separate. |
| C2 / T6 | Medium | FR-044, plan B12, `bhn-f9nh`, `bhn-w38s` | The tool bodies and job do not wait on carried-check credit (`bhn-o3te`) or all of B3. The digest next action exists only in the data model; acceptance omits it, tests only the byte argument limit, and checks repeat finaliser bytes but not a single commit. | Align waits with B12 and assert the refusal actions, depth limit and one finalisation commit. |
| T4 / T8 | Medium | `bhn-2lv`, `bhn-mol-opew.2` | Matrix cases exist but assert `line`, not the applicable field pointer. The cumulative hash test asserts no digest, not no credit. | Add those two assertions. |
| Deferrals / T2 | Medium | `analyze.md:114`, `bhn-otl0.1` | Both gates cover their implement children and both swaps. The four lows have an owner-approved reason and a Phase 2 label, but their open epic-level bead is only `related`; neither gate nor `bhn-1q4` waits for it. | Give the work a Phase 2 completion dependency or explicitly record that it may remain open at both gates. |
| 007-Q3 | Low | `spec.md:307`, `data-model.md:134` | FR-029 still calls both changes additive despite the verification-row major bump. The matrix table conflates “neither” for `not_applicable` with “either missing” for `waived`. | State why no migrate fixture is needed and split the matrix predicates. |

C3, T3 and T9–T11 checked out. **Graph:** 32 live tasks: 20 graph nodes match the tasks created by the graph, and all 128 non-parent edges match. Phase 2 waits on all 27 other Phase 2 children; final waits on all 31 other children. `bd dep cycles`: no cycles.

**Checklist sample — eight former failures:** API CHK004 and CHK005 pass; CHK009 is partial (digest next action), CHK010 is partial (job inputs). Record-evidence CHK002 and CHK006 pass at requirement level. Security CHK004 is partial (one read vs. two), and CHK006 fails (criteria exposure).

**Estimates and citations:** `plan.md:69–73` explicitly marks every FR-041 value as an estimate; FR-041 itself presents them as mandatory defaults. At 005 `601d310d`, FR-077 confirms descriptor ownership and FR-082 confirms safe labels but is stricter about free text. At 006 `3d0d4640`, FR-002 is the role order and FR-055 is the resolver refusal/5,000-*occurrence* cap, not a folder cap; 007 should describe its 5,000-folder estimate as separate. The reverse citations to FR-048 remain stale in 006’s spec and plan M1.

**Owner calls before approval:** Confirm the user-visible bounds and refusal behavior (FR-041/042), the `pending` threshold and refusal actions (FR-044), and what criteria text users may see (FR-004/040). Then recheck the affected requirements and beads.
