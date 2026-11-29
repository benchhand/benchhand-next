<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# Analyze: Result envelope and guidance

**Date**: 2026-11-28. **Molecule**: root `bhn-mol-lh6d`, implement step `bhn-mol-w7gg`, analyze step
`bhn-mol-ltx4`. **Written against**: spec 011 at `9fee8f37`, spec 001's analyze at `061aca3c`, spec 005's analyze
at `7640b579`.

This pass fixes every high and medium finding from the plan-level and task-level reviews, applies the cross-spec
ledger's 008 section, and applies the handoffs that specs 001 and 005 left for this spec. The one low finding
goes to bead `bhn-rfso.1`. Fix pass 2 applies the analyze check (`analyze-check.md`, GPT-6.2-sol) and the lead's
rulings on it; see "Analyze check, fix pass 2".

## Findings

| Source | Disposition |
| --- | --- |
| C1 (high), terminal cut | Fixed. Spec FR-037 (spec 011's fallback), FR-041 (first finding that doesn't fit) and the new FR-049 (an item too large for any part, and every part advances or is last); research R11; data-model.md, The life of one result. Tests in `bhn-nro4`, `bhn-bsas` and `bhn-pmpp`. |
| C2 (high), valid slices and joining | Fixed. FR-037 (every prefix of a marked list validates against the resolved contract), FR-039 (join rule), SC-012; data-model.md, Payload marks and Joining; research R11, R13. Tests in `bhn-nhlq` (conditional, `contains` and every-prefix fixtures) and `bhn-bsas` (cut `refused` and `error` originals). |
| C3 (high), dependencies and settled decisions | Fixed. Spec Clarifications, Boundary, FR-019, FR-037, FR-039, FR-043, FR-047 and Assumptions apply 008-Q1 to Q5, 010-Q3 and 005-M2. Task-level links replace epic links (T8 row). 011's stamp contract `bhn-6kr3` stays a `related` producer of `bhn-2sa4`. |
| C4 (medium), replay availability | Fixed. FR-040 (no row: no project, deleted table, unavailable database); research R12; quickstart scenario 8. Tests in `bhn-z864`. |
| C5 (medium), unit guidance | Fixed. FR-016, FR-017, SC-006; research R15. New task `bhn-78ka`; swap `bhn-zpzs` compares unit and global calls separately. |
| C6 (medium), guidance after middleware | Fixed. FR-036 (location by kind, nothing-blocks case, order and guidance follow the findings present at the cut); data-model.md, guidance rules. Tests in `bhn-9l9` and `bhn-f1ap`. Findings added after the cut are a needs-011 item. |
| C7 (medium), package inputs | Fixed. New FR-052; plan conformance item 8; research R15. Tests in `bhn-ncvu`, `bhn-itwi` and `bhn-w4kj`. |
| C8 (medium), task homes and phases | Fixed. The tasks step had split B6, B9 and B10. This pass adds the binding tasks `bhn-itwi` and `bhn-q0xm`, the store task `bhn-4zxb` and three phase gates, and moves `bhn-j8x5` to Phase 4 with its producer. |
| S1 (high), handle access | Fixed. FR-039 (opaque handle), FR-040 (bound to project and session, same refusal for another project); data-model.md, `RetrieveHandle`; research R12. Tests in `bhn-bsas`, `bhn-4zxb` and `bhn-q0xm`. |
| S2 (high), sensitive diagnostics and replay | Fixed. FR-035 (200-character quote, redaction, no log), FR-040 (allowed fields, private, retention); research R8, R12. Tests in `bhn-hzwe` and `bhn-z864`. |
| S3 (medium), guide containment | Fixed. New FR-050; research R15. New task `bhn-ncvu`, with fragment and tool-notes symlink tests. |
| S4 (high), storage limits | Fixed. New FR-048; research R12; data-model.md, `ResultStore`. New producer task `bhn-4zxb`. |
| S5 (medium), replay checks | Fixed. FR-039 (retrieval never runs the call) and FR-040 (project, registration, surface, access and contract checks before a re-run; none for a write or admin tool). Tests in `bhn-z864`. |
| S6 (medium), untrusted text | Fixed. New FR-051; data-model.md, guidance rules. Tests in `bhn-9l9` and `bhn-gnok`. |
| CHK007 to CHK012 | Fixed; see Checklists. |
| CHK015 to CHK021 | Fixed; see Checklists. |
| CHK029, CHK030 | Fixed; see Checklists. |
| T1 (high), one wire behaviour for oversize | Fixed. `envelope.bound_exceeded` is dropped; the wire behaviour is spec 011's FR-063 fallback with `chain.result.over_bound` (FR-037). `bhn-nro4` and `bhn-pmpp` test final wire size, validation, original outcome and advance-or-stop for all three cases. |
| T2 (high), prefixes and reconstruction | Fixed with C2. |
| T3 (high), handle scope | Fixed with S1. Benchhand serves one person (owner, 003-Q1), so the caller scope is the session: another session in the same project gets the expired path. `bhn-bsas` tests live and ended lookups from another project, independent handles and reconnect. |
| T4 (high), store limits in a read task | Fixed. New producer `bhn-4zxb`, which `bhn-nro4`, `bhn-bsas` and `bhn-z864` wait on. It tests the limits, cleanup after a failed save, and that earlier handles still work. |
| T5 (high), logs, replay and permissions | Fixed with S2 and S5. No re-run for write or admin tools, so the `needs_user: true` wording is gone. `bhn-z864` asserts mode 0600 on `state.sqlite` and its `-wal` and `-shm` files. |
| T6 (high), 011 conformance at task level | Fixed. `bhn-y44h` and `bhn-nhlq` assert all four annotation values. `bhn-w4kj` and `bhn-pmpp` assert the arguments budget refusal before the body, the audit entry and stamp on success and refusal, and the cut seam. New binding tasks `bhn-itwi` and `bhn-q0xm`; neither tool has a finaliser. |
| T7 (medium), edges | Fixed. `bhn-yhdw` waits on `bhn-gnok`, `bhn-ihej` and `bhn-9kpa`; `bhn-fj35` no longer waits on `bhn-2sa4` and relates to 011's `bhn-py0d`; `bhn-1et` waits on `bhn-pmpp` and runs the real chain. |
| T8 (medium), producer links | Fixed. `external_dependency` notes on `bhn-bhj6`, `bhn-9l9` and `bhn-nro4`. Epic links replaced by tasks: `bhn-c1dt` to 001's `bhn-p7y1`, `bhn-yhdw` to `bhn-cqv`, `bhn-zpzs` to `bhn-bmzl`, `bhn-kr3j` to 004's `bhn-1i5p`, `bhn-j8x5` to 010's `bhn-funs`, `bhn-z864` to 003's `bhn-n5h2` and `bhn-4upx`, `bhn-0jw2` to 005's `bhn-6g32` only. `bhn-bsas` keeps 004's epic, because no single 004 task delivers the session lifetime; its note says so. |
| T9 (medium), guide criteria | Fixed. `bhn-gnok` (shared gates, gate contents against the engine state, profile and policy suppression, filled project-open action), `bhn-78ka` (no applicable unit action, separate unit and global comparison), `bhn-w4kj` (synchronous, `tools.md` provenance, no mutation, text only). |
| T10 (medium), register and security fixtures | Fixed. FR-024 and FR-025 amended. `bhn-635k` (`test_intent_answers_recorded`), `bhn-9l9` (`test_no_gate_shortcut_in_guidance`, labelled bounded diagnostics), `bhn-ncvu` (tool-notes escape). |
| T11 (medium), single source | Fixed. `bhn-gnok`'s `test_single_render_path`, with `related` links to spec 24 (`bhn-3ca0`) and spec 41 (`bhn-udyv`) for the delivery-side parity tests. |
| T12 (medium), review size and contract splits | Fixed. The guides split into `bhn-635k`, `bhn-ihej` and `bhn-9kpa`, and the service into `bhn-ncvu`, `bhn-gnok` and `bhn-78ka`. `bhn-c1dt` splits into the contract and `bhn-m4f1`. `bhn-0jw2` splits into the contract, with its migration-note check, and `bhn-h84y`. |
| T13 (medium), phase gates | Fixed. New gates `bhn-p6rr` (Phase 2), `bhn-ean7` (Phase 3) and `bhn-y7cl` (Phase 4), each naming its smoke command against a mktemp record copy. `bhn-3lan` stays the final gate and waits on all 43 other tasks. |
| T14 (low), vague criteria | Collected in `bhn-rfso.1`. |
| Ledger 005-M2 | Fixed. Clarifications and Assumptions: spec 005 owns the quantity type. |
| Ledger 004-M9 | Fixed. FR-043 names other specs' refusal findings. |
| Ledger 008-Q1, Q2, Q4, Q5; owner 008-Q3 | Fixed. Clarifications, Decisions applied at analyze; FR-019, FR-037, FR-039, FR-040; Assumptions, Phases; plan, Questions for the owner. |
| Ledger 010-M3, 009-M1, 002-M6 | Fixed. FR-043 and the new FR-047; data-model.md, Finding. `bhn-ivuq` already carried them. |
| Ledger 011-A6 | Fixed. FR-037 and FR-036 (the fallback keeps the guidance and a long reason in the saved result); research R11. |
| Ledger 011-A7 | Fixed. FR-040 (project binding) and FR-048 (limits and refusals). |
| Handoff 005, `bhn-0jw2` | Fixed. `Common.Quantity.quantity` in the bead, plan and data model. |
| Handoff 001, `bhn-c1dt` | Fixed. The link and note name `bhn-p7y1`, which delivers `GateState`. FR-017 and `bhn-gnok`/`bhn-zpzs` read gate state through 001's gate-state reader (`bhn-bmzl`). |
| Handoff 005 Q7 | Fixed. FR-004: warnings never lower a verdict, and a warnings-only check passes. Tests in `bhn-4vc` and `bhn-9l9`. |

**Counts**: 58 sources (the CHK and ledger rows group several). Fixed 57, low collected 1, deferred 0, rejected 0.

## Analyze check, fix pass 2

The check found the spec blocked at `ffc7c824`. The lead ruled on C1, C2 and S1 (2026-11-28). Spec 011's fallback
is the one over-bound shape. Retrieval is exact for saved items and flagged when lossy. A wrong-project row gets
the unknown-handle refusal. Spec 011 owns the fallback shape, so where a fix needs 011 to change, the line is
under "For other specs" and this spec doesn't contradict 011's text at `9fee8f37`.

| Check finding | Disposition |
| --- | --- |
| C1 / T1 / 011-A6 (high), fallback per status | Fixed. New FR-053 is the one table of what the fallback carries and which ordinary guarantees it overrides, per status. It places `warm`, `truncated`'s counts and payload size, the stamp or `chain.provenance.stamp_saved`, the artifacts and the pending job follow-up. FR-041: an `error` result whose first finding doesn't fit gets the fallback and its one `chain.result.over_bound` finding, never zero findings. FR-003: `warm_reason` is at most 200 characters, so the fallback has a fixed maximum. Edge cases, research R11, data-model.md (codes, life of one result). Tests: `bhn-pmpp` `test_fallback_per_status`; `bhn-nro4` `test_error_first_finding_too_large_reports_fallback`; `bhn-bhj6` and `bhn-9l9` for the reason's length. |
| C1 / T1 (high), admission below the bound | Fixed. FR-037: the cut is decided against the budget the chain passes, the bound less 011's reserve, and a result between the two is cut. Data-model.md, `bound()` and the life of one result; research R11; quickstart. Tests: `bhn-nro4` `test_just_under_budget_not_cut` and `test_between_budget_and_bound_cut`; `bhn-pmpp` `test_budget_boundary_with_later_findings` (at, one over, and one under the bound, with every later addition singly and together). |
| C2 / T2 (high), exact or lossy retrieval | Fixed. FR-039: exact for every saved item a part shows; the join leaves out `synthetic: true` findings; a lossy part says so. FR-049: the stand-in carries `synthetic: true`, its part `lossy: true`. `Finding.synthetic` (B1) and `RetrievedPart.lossy`, `guidance`, `reason`, `next_actions` and `artifacts` (B6), the last four only in the first part after a fallback (lead, on this pass's question). SC-012; data-model.md, Joining; research R13. Tests: `bhn-ivuq`, `bhn-nhlq`, `bhn-bsas` `test_lossy_join` and `test_fallback_first_part_saved_fields`, `bhn-pmpp` `test_fallback_first_part_returns_saved`. |
| S1 / T3 (high), wrong-project rows | Fixed. FR-040: a row naming another project gets the unknown-handle refusal, with no replay data and no tool name, live or ended; the "row names the current project" replay condition is removed. Another session of the same project gets the expired refusal. SC-015; research R12; data-model.md codes. Tests: `bhn-z864` `test_other_project_row_unknown` (and `test_replay_checks` names no tool for it); `bhn-bsas` asserts no tool name; `bhn-q0xm` tests both context fields through the chain. |
| S4 / T4 / 011-A7 (high), eviction and failed saves | Fixed on this side. FR-048: a result that isn't kept leaves a fixed-size marker of handle, project and session. Markers count toward both session limits and are dropped oldest first, so the refusal state is bounded. A handle is usable while the store keeps its result. Research R12; data-model.md, `ResultStore`. Test: `bhn-4zxb` `test_not_saved_markers_bounded`. 011's usable-handle and no-dropped-finding wording and its seam test: For other specs, needs-011 item 2. The policy a user sees: owner question 4. |
| S2 / T5 (high), retention at lookup | Fixed. FR-040: the lookup applies the retention itself; a row past it counts as no row. Research R12; data-model.md, `result_handles`; quickstart. Test: `bhn-z864` `test_retention_at_lookup`. |
| C6 (medium), seam for uncut results; later findings | Fixed on this side. FR-036 names `refresh_guidance()`, the seam `bhn-f1ap` already described: `bound()` calls it on every MCP result, cut or not, and 011's chain calls it on the command line. Findings added after the cut don't change the part shown's order or guidance. Tests: `bhn-f1ap` `test_cli_surface_refreshed` and `test_uncut_mcp_refreshed`; `bhn-nro4`. 011's call on `cli` and the later findings' place: needs-011 items 3 and 7; whether guidance names them: owner question 3. |
| 001-Q7 (medium), `GateState` in Phase 2 | Owner question 1, open. Either answer moves work between phases, so the graph stays as it is until the owner answers. |
| Deferrals: needs-011 without a home | Fixed. Each needs-011 item names its 011 task and phase. |
| Deferrals: T14 bead's phase label | Fixed. `bhn-rfso.1` loses `phase-2` and says each line runs in its task's phase: 2, 3 or 7. |
| Owner calls: 005-Q7, recovery policy, later findings | Owner questions 2, 3 and 4. 008-Q3 is not reopened. |

**Counts**: 11 check findings. Fixed 9; for C1, C2, S4 and C6 the 011 side is under For other specs. Owner
question 1, and the owner-calls row as questions 2 to 4. Deferred 0, rejected 0. The check had no low findings
beyond T14's label, which `bhn-rfso.1` now covers.

**Checklists re-marked**: CHK009 and CHK010 (`api-contract.md`) and CHK015, CHK016 and CHK019 (`security.md`),
which the check found partial, pass again with the new FRs cited. Counts are unchanged: 46 pass, 0 fail.

## Re-check of fix pass 2

GPT's re-check of `8524b8b3` was blocked. The lead's rulings (2026-11-28) and their dispositions:

| Re-check item | Disposition |
| --- | --- |
| Wire blocker: saved metadata larger than one part | Fixed. New FR-054: after a fallback, the leading parts carry the guidance, reason, next actions, artifacts and stamp, in that fixed order and up to each part's budget. Strings split at character boundaries, lists between items, and the stamp stays whole. Each part before the metadata ends sets `metadata_continues: true`. `RetrievedPart` gains `stamp` and `metadata_continues`. FR-039, FR-053, SC-012, data-model.md (`RetrievedPart`, Joining), research R13, quickstart. Tests: `bhn-bsas` `test_metadata_larger_than_one_part`, `bhn-pmpp` `test_fallback_first_part_returns_saved`, `bhn-nhlq` examples. |
| Owner questions 1 and 2 | Fixed. Each is now a cross-reference to 001-Q7 and 005-Q7, not a new question. |
| Owner question 4 | Fixed. The claim that every refusal names the command line is corrected per code, and the re-run is conditional, as FR-040 requires. |
| Names shared with 011 | Fixed. 008 defines `envelope.handle_not_saved`, `envelope.handle_expired` and the stand-in `envelope.part_unshowable`. The stand-in's `subject` names the item by an RFC 6901 JSON Pointer into the saved whole (`/findings/<index>`, `/payload/<pointer>/<index>`, `/payload/<field>`, `/next_actions/<index>`, `/artifacts/<index>`), and its message gives the item's size in RFC 8785 bytes (FR-049; lead). 011's amendment references these names. |
| `after_cut`, 011 amendment `cc89a263` | Fixed. `Finding.after_cut` (B1): optional, only ever `true`, set by 011's chain on findings added after the cut, never on a saved finding. FR-039's join skips `synthetic` and `after_cut` findings. FR-036 and owner question 3 follow 011 FR-028, with outbound validation's error first. FR-053's `pending` row keeps the job follow-up call, as 011 FR-063 now does. Tests: `bhn-ivuq` and `bhn-pmpp`. |
| A stamp too large for an empty part | Fixed. FR-049 and FR-054: it gets the `envelope.part_unshowable` stand-in with the pointer `/stamp`, its RFC 8785 size and the saved stamp's sha256, so retrieval always makes progress. The recovery is the same as for every unshowable item: run the call again on the command line. That run prints its own stamp, which the sha256 lets the agent compare with the saved one (lead; no `result.retrieve --whole` is added). Data-model.md, `RetrievedPart.stamp` and the pointer list; research R13. Tests: `bhn-bsas` `test_stamp_unshowable`, `bhn-pmpp` `test_stamp_unshowable_through_chain`. |
## Checklists

| File | Before | After |
| --- | --- | --- |
| `requirements.md` | 16 pass, 0 fail | 16 pass, 0 fail |
| `api-contract.md` | 6 pass, 6 fail | 12 pass, 0 fail |
| `guidance.md` | 7 pass, 2 fail | 9 pass, 0 fail |
| `security.md` | 2 pass, 7 fail | 9 pass, 0 fail |
| **Total** | 31 pass, 15 fail | 46 pass, 0 fail |

## Coverage

| FR | Tasks |
| --- | --- |
| FR-001 | `bhn-ivuq`, `bhn-bhj6`, `bhn-2sa4`, `bhn-nhlq`, `bhn-0jw2` |
| FR-002, FR-003 | `bhn-bhj6`, `bhn-9l9`, `bhn-j8x5` |
| FR-004 | `bhn-4vc`, `bhn-bhj6`, `bhn-9l9` |
| FR-005, FR-013, FR-034 | `bhn-9l9` (FR-034 also `bhn-bhj6`) |
| FR-006 | `bhn-9l9`, `bhn-kr3j` |
| FR-007 | `bhn-ivuq`, `bhn-nbb5` |
| FR-008, FR-009 | `bhn-4vc` |
| FR-010, FR-011 | `bhn-9mh` |
| FR-012 | `bhn-yft`, `bhn-0jw2`, `bhn-h84y` |
| FR-014 | `bhn-gnok`, `bhn-fj35`, `bhn-c1dt`, `bhn-m4f1` |
| FR-015 | `bhn-gnok` |
| FR-016 | `bhn-78ka` |
| FR-017 | `bhn-gnok`, `bhn-78ka`, `bhn-zpzs`, `bhn-w4kj` |
| FR-018 | `bhn-gnok`, `bhn-dxvf`, `bhn-zpzs` |
| FR-019 | `bhn-y44h`, `bhn-itwi`, `bhn-w4kj` |
| FR-020 | `bhn-gnok`, `bhn-dxvf` |
| FR-021 to FR-023, FR-027 | `bhn-635k`, `bhn-ihej`, `bhn-9kpa`, `bhn-yhdw` (FR-021 also `bhn-ncvu`; FR-027 also `bhn-dxvf`) |
| FR-024 | `bhn-635k`, `bhn-9l9` |
| FR-025, FR-026 | `bhn-635k` |
| FR-028 | `bhn-gnok`; delivery parity with spec 24 (`bhn-3ca0`) and spec 41 (`bhn-udyv`), `related` |
| FR-029 | `bhn-a6dy` |
| FR-030, FR-031 | `bhn-ubhz` |
| FR-032 | `bhn-dxvf`, `bhn-gnok` |
| FR-033 | `bhn-w4kj`, `bhn-b6w9` |
| FR-035 | `bhn-hzwe` |
| FR-036 | `bhn-9l9`, `bhn-9mh`, `bhn-f1ap` |
| FR-037 | `bhn-nro4`, `bhn-nhlq`, `bhn-pmpp`, `bhn-1et` |
| FR-038, FR-041 | `bhn-nro4` |
| FR-039 | `bhn-bsas`, `bhn-nhlq`, `bhn-q0xm`, `bhn-pmpp` |
| FR-040 | `bhn-bsas`, `bhn-z864` |
| FR-042 | `bhn-nro4`, `bhn-1et` |
| FR-043, FR-047 | `bhn-ivuq`, `bhn-nbb5` |
| FR-044 | `bhn-ivuq` |
| FR-045, FR-046 | `bhn-2sa4` |
| FR-048 | `bhn-4zxb`, `bhn-z864` |
| FR-049 | `bhn-nro4`, `bhn-bsas` |
| FR-050 | `bhn-ncvu` |
| FR-051 | `bhn-9l9`, `bhn-gnok` |
| FR-052 | `bhn-ncvu`, `bhn-itwi`, `bhn-w4kj` |
| FR-053 | `bhn-nro4`, `bhn-pmpp`, `bhn-bsas`, `bhn-bhj6`, `bhn-9l9` |
| FR-054 | `bhn-nhlq`, `bhn-bsas`, `bhn-pmpp` |

Every FR has a task. The phase gates `bhn-p6rr`, `bhn-ean7` and `bhn-y7cl` and the final gate `bhn-3lan` carry
the built-code runs.

## needs-011

These were written against spec 011 at `9fee8f37`. The lead's amendment `cc89a263` applies items 2, 3, 4, 6 and 7
in 011 FR-028, FR-029 and FR-063, and 008 now agrees with that text. Each item names the 011 task that carries
it and that task's phase.

1. **The cut's signature.** This spec writes `bound(envelope, context, budget)`, which saves the whole, issues the
   handle and reports when the result doesn't fit, so that the chain sends its fallback (011 FR-063). Task:
   011's swap `bhn-ozek`, which lands with 008's B6 in Phase 3.
2. **A handle that can't be used.** 011 FR-063 asks every cut result to carry a usable handle, and FR-029 that no
   finding is dropped. This spec's FR-048 refuses a handle whose result wasn't kept (`envelope.handle_not_saved`,
   with a bounded marker) or was dropped at the session limits (`envelope.handle_expired`). The command line
   prints the whole. 011 should accept those refusals as the handle's defined outcomes, and `bhn-ozek`'s seam
   test should assert them. Task: `bhn-ozek`, Phase 3.
3. **Findings after the cut.** FR-036 orders and names the findings present at the cut, and later findings
   don't change the part shown. Applied in 011 FR-028 at `cc89a263`: the chain appends them after the part
   shown in step order with `after_cut: true`, except outbound validation's error, which goes first. FR-039's
   join leaves them out. Tasks: `bhn-lplr` (order, Phase 2) and `bhn-ozek` (Phase 3). Whether guidance names
   them is owner question 3.
4. **The stand-in finding.** FR-049 shows `envelope.part_unshowable` in place of an item too large for any part.
   The item stays in the saved result and the command line prints it, so it isn't dropped under 011 FR-029, and
   011's wording should allow it. Task: `bhn-ozek`, Phase 3.
5. **The session as the caller.** FR-040 binds a handle to the project and session that 011 FR-069 passes. No
   per-client identity exists below the session. 011 needs no change if the lead accepts that. Task: 011's chain
   core `bhn-wksz` (the call context), Phase 2; 008's `bhn-q0xm` tests both fields.
6. **The fallback's trigger and finding.** FR-053 sends the fallback also when an `error` result's first
   finding doesn't fit, and expects its `chain.result.over_bound` finding to carry `synthetic: true` and an
   action that names the retrieve call. Task: `bhn-ozek`, Phase 3.
7. **`refresh_guidance()` on the command line.** FR-036 asks 011's chain to call it after the outbound
   provenance step on `cli`, where it never calls the cut. Task: `bhn-lplr`, Phase 2.

## Owner questions

Each changes what a user sees, so this pass doesn't decide it.

1. **Spec 001's question 7** (`GateState` in Phase 2) is 001's question, not a new one. See 001's `analyze.md`,
   owner question 7. It decides whether `bhn-c1dt` and `bhn-m4f1` stay in Phase 2; the graph stays as it is until
   it is answered.
2. **Spec 005's question 7** (a valid warnings-only profile check gives `ok` with `pass`) is 005's question.
   FR-004 and `bhn-4vc` apply the lead's recommendation until the owner confirms it there.
3. **Does a cut result's guidance name findings with `after_cut: true`?** These are the findings that spec
   011's chain adds after the cut (its FR-028). Recommended: no. The guidance names the findings present at
   the cut, so the part shown and the saved result agree. The `after_cut` findings still appear in the
   envelope after the part shown, except outbound validation's error, which goes first.
4. **The recovery policy of a cut result.** A tool result reaches these limits:
   - a result over 16 MiB, or one whose save failed, gives a handle refused with `envelope.handle_not_saved`,
     whose reason says the command line prints the result whole;
   - at the session limits, the oldest saved results are dropped, and their handles are refused with
     `envelope.handle_expired`;
   - an item too large for any part comes back only on the command line. Its stand-in names it by a JSON
     Pointer and its size;
   - after the session ends, `envelope.handle_expired` never returns the saved result. It offers a re-run of
     the original call only when that tool is still registered for the surface with access `read` and its
     saved arguments still validate. Otherwise the next action is `flow.guide`: with no row, or for a row older
     than 14 days or past the newest 1,000 (FR-040);
   - a handle unknown to the store, or from another project, gets `envelope.handle_unknown` with `flow.guide`
     and no other recovery.

   Recommended: accept, because each limit bounds memory or disk use, and the command line prints the whole
   result for every call it can run again.

## For other specs

- **Spec 001**: the guide needs the engine's state to say which gates and next actions concern a record item
  (FR-016, FR-017; `bhn-78ka`, `bhn-zpzs`). `bhn-pfx` and `bhn-bmzl` are the producers.
- **Spec 003**: `result_handles` relies on the private permissions of `state.sqlite` and its `-wal` and `-shm`
  files (`bhn-4upx`).

The spec 011 lines below are applied in 011's amendment `cc89a263` (FR-028, FR-029, FR-063). 008 FR-036,
FR-039, FR-053 and the `Finding.after_cut` field follow it. That includes the job follow-up call, which the
`pending` fallback now keeps.
- **Spec 011, fallback trigger** (FR-063, `bhn-ozek`): send the fallback also when `bound()` reports that an
  `error` result's first finding doesn't fit beside the kept parts, so no `error` result shows zero findings
  (008 FR-041, FR-053). Lead ruling, analyze check C1.
- **Spec 011, fallback fields** (FR-063, `bhn-ozek`): name `warm` and `warm_reason` among the fields the status
  requires, and count `warm_reason`'s 200-character maximum in the fallback's size (008 FR-003). Give the
  `chain.result.over_bound` finding `synthetic: true` and an action that names the retrieve call, so FR-039's
  join can leave it out (analyze check C2).
- **Spec 011, pending fallback** (FR-063, `bhn-ozek`): keep the job follow-up call (`jobs.status` or
  `jobs.result` with the job id) in a `pending` fallback, so 008's FR-006 holds there too. Until then, FR-053
  places it in the saved result (lead, 2026-11-28).
- **Spec 011, usable handle** (FR-063 and FR-029, `bhn-ozek`): a handle is usable while spec 008's store keeps
  its result. `envelope.handle_not_saved` and `envelope.handle_expired` (008 FR-048) are the defined outcomes
  otherwise, with the command line as the recovery. The seam test should assert both refusals after a cut whose
  save fails and after a drop at the session limits (analyze check S4).
- **Spec 011, later findings** (FR-063, `bhn-lplr` and `bhn-ozek`): place the findings that the outbound audit,
  policy and validation steps and the commit add after the cut, and keep them distinguishable from the saved
  result's findings (008 FR-036, FR-039; analyze check C6).
- **Spec 011, guidance on the command line** (`bhn-lplr`): call 008's `refresh_guidance()` after the outbound
  provenance step on `cli`, as `bound()` does on `mcp` (008 FR-036; analyze check C6).
- **Spec 011, shared names** (FR-063, `bhn-ozek`): use 008's codes `envelope.handle_not_saved`,
  `envelope.handle_expired` and `envelope.part_unshowable`. Name an item too large to retrieve by 008's JSON
  Pointer into the saved whole, with its size in RFC 8785 bytes (008 FR-049). A stamp that
  `chain.provenance.stamp_saved` replaces comes back in `RetrievedPart.stamp` (008 FR-054). A stamp too large
  for an empty part gets the stand-in with the pointer `/stamp`, which 011 FR-029's pointer list should add.

## Graph-file check

`tasks.graph.json` was regenerated from the live beads (`bd list --parent bhn-mol-w7gg --all --json`, 44 tasks).
The original keys T001 to T027 map to their beads by title, and T028 to T039 come from `bd create --graph`'s
output. The five enrolled beads (`bhn-9l9`, `bhn-4vc`, `bhn-9mh`, `bhn-yft`, `bhn-1et`) are referenced by id. A
script compared the file's `blocks` and `related` edges with the live set: equal, 192 edges. The same pass
confirmed that:

- `bhn-3lan` waits on all 43 other tasks;
- `bhn-p6rr`, `bhn-ean7` and `bhn-y7cl` wait on every task of their phase;
- no 008 task has an outgoing cross-spec `blocks` edge, and the incoming ones are the approved `bhn-ozek` (on
  `bhn-nro4` and `bhn-bsas`), `bhn-8uoz` and `bhn-prte` (on `bhn-ivuq`);
- no task keeps the `needs-analyze` label.

Fix pass 2 changed the acceptance and notes of `bhn-ivuq`, `bhn-bhj6`, `bhn-f1ap`, `bhn-nhlq`, `bhn-nro4`,
`bhn-bsas`, `bhn-z864`, `bhn-pmpp`, `bhn-4zxb` and `bhn-q0xm`, and patched the same fields in the file. The
enrolled `bhn-9l9` gained the reason-length test, and `bhn-rfso.1` lost its `phase-2` label; neither is a node
in the file. No edge changed. A script then compared every node's acceptance, notes, description and labels
with its live bead, and the edges again: all equal, 192 edges.

`bd dep cycles` found no cycle.

## Owner decisions

Recorded from the Plannotator Inbox reply `msg_01M8JM09P9ZTKBQ7B5S5PGW0FB`, 2026-11-28. The owner approved this spec for implementation.

- Q1 and Q2: answered as 001-Q7 (`GateState` split into a Phase 2 task) and 005-Q7 (pass with warnings listed).
- Q3 guidance names only the saved first finding, not `after_cut` ones: chosen.
- Q4 recovery policy: accepted.
- Approval: approved for implementation.
