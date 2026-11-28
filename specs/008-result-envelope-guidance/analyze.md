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
goes to bead `bhn-rfso.1`.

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

Every FR has a task. The phase gates `bhn-p6rr`, `bhn-ean7` and `bhn-y7cl` and the final gate `bhn-3lan` carry
the built-code runs.

## needs-011

These meet spec 011's current FRs at `9fee8f37`. The lead reconciles them; this pass edits no spec 011 file.

1. **The cut's signature.** This spec writes `bound(envelope, context, budget)`, which saves the whole, issues the
   handle and reports when the kept parts don't fit, so that the chain sends its fallback (011 FR-063). 011's
   seam test `bhn-ozek` should call that signature.
2. **A handle that can't be used.** 011 FR-063 asks every cut result to carry a usable handle. This spec's FR-048
   keeps nothing for a result over 16 MiB, or for a failed save, and refuses its handle with
   `envelope.handle_not_saved`. 011 should accept that refusal as the handle's defined outcome.
3. **Findings after the cut.** FR-036 orders and names the findings present at the cut. The outbound audit,
   policy and validation steps add theirs later (011 FR-063's reserve). 011 should place them with
   `order_findings` and say whether the guidance names them.
4. **The stand-in finding.** FR-049 shows `envelope.part_unshowable` in place of an item too large for any part.
   The item stays in the saved result, so it isn't dropped under 011 FR-029, and 011's wording should allow it.
5. **The session as the caller.** FR-040 binds a handle to the project and session that 011 FR-069 passes. No
   per-client identity exists below the session. 011 needs no change if the lead accepts that.

## Owner questions

None new. The pass decided every technical and ownership call, as recorded in the findings and in the spec's
"Decisions applied at analyze". One open question elsewhere affects this spec: spec 001's owner question 7,
whether `GateState` gets a Phase 2 split. If it doesn't, `bhn-c1dt` and `bhn-m4f1` move to Phase 3 and leave the
Phase 2 gate `bhn-p6rr`.

## For other specs

- **Spec 001**: the guide needs the engine's state to say which gates and next actions concern a record item
  (FR-016, FR-017; `bhn-78ka`, `bhn-zpzs`). `bhn-pfx` and `bhn-bmzl` are the producers.
- **Spec 003**: `result_handles` relies on the private permissions of `state.sqlite` and its `-wal` and `-shm`
  files (`bhn-4upx`).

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

`bd dep cycles` found no cycle.
