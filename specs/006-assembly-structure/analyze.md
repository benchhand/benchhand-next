<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# Analyze: Assembly structure and steps

**Date**: 2026-11-28. **Molecule**: `bhn-mol-8k9`; analyze step `bhn-mol-dmg`, implement step `bhn-mol-592`.

**Verdict: ready for the lead's review.** Every review finding has a disposition, every checklist item passes,
and every FR maps to a task or to a named Phase 4 owner. Fix pass 2 applies the analyze check's
([analyze-check.md](analyze-check.md)) high and medium findings. It also records the check's two owner calls and
one item for spec 007. The `needs-011` list is empty.

**Inputs**: [spec](spec.md), [plan](plan.md), [data model](data-model.md), [research](research.md),
[quickstart](quickstart.md), the [critique](critique.md), the [security review](security-review.md), the
[task review](task-review.md), the four checklists, the cross-spec ledger's 006 section and lead decisions, the 011
conformance checklist and the live task beads. The spec has no `contracts/` folder of its own; the contract changes
are in `contracts/record/` and are tasks, not edits made here.

## Findings

| Source | Finding | Disposition |
| --- | --- | --- |
| C1 | Migrate apply still delivered | Fixed in spec.md FR-031, FR-032, FR-033, User Story 7 and SC-006, research R12 and R16, data-model.md "Migrate rows", quickstart.md section 6 and plan.md B6. Tasks `bhn-y8ap`, `bhn-7w98` and `bhn-956u`. |
| C2 | Phase 4 B7 inside the Phase 2 implement step | Fixed: plan.md "Build order and phases" drops B7 and adds "Phase 4 owner trace"; spec.md Assumptions, "Phases". Task `bhn-inqx` carries a fixture and an expected result per item, with no `blocks` edge. |
| C3 | `[Final assembly]` position and repeated titles | Fixed: spec.md FR-013 and FR-036; data-model.md Subassembly and `ResolvedOccurrence`; research R11. Tasks `bhn-x88m` and `bhn-trjk` (new). |
| C4 | Customer equipment in a forbidden group; downstream pose and check coverage | Fixed: spec.md FR-042 (`assembly.customer_group`) and FR-010; data-model.md rules table. Task `bhn-3c8x`; the checks half is in `bhn-inqx` for spec 31. |
| C5 | Placement reason for known, open and exempt retainers | Fixed: spec.md FR-020; data-model.md evidence rows. Task `bhn-l6sx`. |
| C6 | Document freshness has no consumer | Fixed: spec.md FR-027 names spec 37. Tasks `bhn-bg8s` (negative check) and `bhn-inqx` (spec 37 case). |
| C7 | Visible, hidden and absent per file; first hand-check phase | Fixed: spec.md FR-045, FR-046, SC-004 and User Story 5 scenario 4; quickstart.md section 8. Task `bhn-inqx`; `bhn-956u` records the hand checks as not applicable in Phase 2. |
| C8 | Settled Q1 and Q2 shown as open; M1 shown unresolved | Fixed: spec.md FR-051; research R5, R13; plan.md M1, M7 and "Questions for the owner". |
| C9 | Private test-project counts in tracked prose | Fixed: spec.md User Stories 4 and 8, "Why this priority"; plan.md Scale/Scope and Constitution X; spec.md Assumptions, "Fixtures". Task `bhn-956u` forbids counts in the phase document. |
| S1 | Release not bound to the sealed bytes and allowed contents | Fixed: spec.md FR-050. Phase 4 test owned by spec 36, through `bhn-inqx`, with its fixture and expected refusals. |
| S2 | No resource budget for valid oversized records | Fixed: spec.md FR-055; research R20; data-model.md. Task `bhn-sccr` (new), with a test per limit, a deep chain under a low recursion limit, and a spy proving no expansion after refusal. |
| S3 | Authored text not kept inert downstream | Fixed: spec.md FR-056. Phase 4 test owned by specs 29, 36, 37 and 39, through `bhn-inqx`, with a markup, link, credential and host-path fixture. |
| S4 | No rooted read boundary for sealed and legacy paths | Fixed: spec.md FR-033 and SC-006. Task `bhn-y8ap` tests that the upgrade opens no path; it relates to spec 003's `bhn-kumu`, which owns symlink and out-of-root refusal. `bhn-956u` runs a containment check on the copy. |
| S5 | Post-pin oracles lack immutable revisions | Fixed: spec.md FR-057; research R13. Each porting task (`bhn-0iz0`, `bhn-iabc`, `bhn-bwpw`, `bhn-yauh`, `bhn-jv5p`, `bhn-b120`, `bhn-6eef`, `bhn-l6sx`, `bhn-g76c`) requires the revision in each ported test's docstring, and `bhn-956u` writes the case-to-test inventory. |
| T1 | Three `bhn-0hfs` `blocks` edges | Lead-approved exception: kept on `bhn-pjjo`, `bhn-ygtv` and `bhn-1j9m`, and stated in plan.md. |
| T1 | `bhn-cc12` tied to the 006 epic, not the resolver | Fixed: `bhn-ygtv` is now `related` to `bhn-cc12`. |
| T1 | `bhn-0hfs` asserts no stable identity; `bhn-cc12` names no producer in its criterion | Deferred to the lead: both are other specs' beads (005, 007), and this step can't claim them. Proposed text: `bhn-0hfs` asserts that `ResolvedOccurrence` identities equal `PN@occurrence`; `bhn-cc12`'s swap criterion names `bhn-ygtv`. |
| T2 | Missing hard edges; units wait note | Fixed: `bhn-gh8m` now blocks on `bhn-yauh` and `bhn-6eef` on `bhn-b120`; `bhn-6eef`'s `external_dependency` names spec 005 B2's FR-055 and FR-056; `bhn-ghx`'s `related` link to `bhn-uoc5` is now in `tasks.graph.json`. |
| T3 | S2 limits, refusal and partial output not settled | Fixed: FR-055 and task `bhn-sccr`. `bhn-x88m` and `bhn-02o2` drop their budget halves. |
| T4 | `bhn-yauh` and `bhn-ygtv` too large | Fixed: split into `bhn-yauh` (per-build state, bench, main base, key) and `bhn-jv5p` (unit install, sub-build id as part, existing equipment); `bhn-ygtv` (role, groups, category, stowed, identity) and `bhn-trjk` (tree paths). `bhn-ygtv` keeps the identity, so `bhn-0hfs`'s edge still points at its producer. |
| T5 | Missing negative and source cases | Fixed: `bhn-pjjo` (missing range, basis, source), `bhn-iabc` (source-only fingerprint), `bhn-ygtv` (stated, inherited and default context groups), `bhn-3c8x` (both forbidden groups, stated and inherited; zero and two categories; product and kit counted, context and tooling not). |
| T6 | Unnamed order cases | Fixed: `bhn-1j9m` (13 kinds; empty, duplicate and open `retained_by` forms), `bhn-yauh` (pinned main-base regression), `bhn-jv5p` (before and after install, joint end not at the base), `bhn-02o2` (unit with no retainer; retained after the install). |
| T7 | Hold access and retention evidence | Fixed: FR-026 assigns the advisory row and the measurement to spec 31. `bhn-l6sx` tests every hold's obligation, the authored reason, no coverage from an invalid id and a row per joining kind. |
| T8 | Handoff notes not test-specific; ledger items | Fixed: `bhn-inqx` gives a fixture and an expected result per item, including scene and product routing, the stowed-kit skip with the collision, sweep and access checks kept, the nested final node, S1, C6 and C7. The FR-010 amendment and #64 and #73 are applied (ledger rows below). |
| T9 | S4 copy containment; producer link | Fixed: `bhn-y8ap` relates to `bhn-kumu`, and its read-boundary test patches file opening to raise. `bhn-956u` runs the containment check on the copy and keeps the hashes as write checks. |
| T10 | "Every ported case" not checkable; SC-001 duplicate port | Fixed: FR-057 and SC-001; each porting task names its revision per test; `bhn-bwpw` maps `JointTests` to `evidence/joints.py`; `bhn-956u` writes the inventory. |
| T11 | Private counts; hand-edited copy versus SC-006 | Fixed: C9 above; SC-006 now states the hand-edited copy; `bhn-956u` names the read-only validation and containment commands and excludes counts. |
| Ledger, IR-025 (tool issue #67) | FR-010 kit amendment | Fixed: spec.md FR-010, Edge Cases, Assumptions; research R18. Tasks `bhn-ygtv` (stowed flag) and `bhn-inqx` (spec 31 checks). |
| Ledger, tool issue #64 (IR-237) | A tool envelope that cites a project part | Fixed: spec.md FR-053; research R19; data-model.md. Tasks `bhn-1j9m` (field), `bhn-osfn` (rules, new), `bhn-bg8s` (fingerprint) and `bhn-inqx` (spec 31 resolution). |
| Ledger, tool issue #73 (IR-242) | The frame an envelope is placed in, stated and checked | Fixed: spec.md FR-054; research R19. Tasks `bhn-1j9m` (descriptions), `bhn-osfn` (placement) and `bhn-inqx` (spec 31 bounding box). |
| Ledger, 006-M1 | 007 FR-017 counts product and kit | Already done in 007 (`83d68bc8`); plan.md M1 marked applied. B2's rule is `bhn-3c8x`. |
| Ledger, 006-M2, 006-M9 | Assumptions wording | Already done (`a3bc94d3`). |
| Ledger, 006-M3, 006-M4 | `warning()` helper; units | Kept as before: `bhn-ghx` requires one `warning()`; `bhn-6eef` uses `record/units.py`. |
| Ledger, 006-M5 | 005 B10's swap links | Lead-approved exception, as T1. |
| Ledger, 006-M6, 006-M7 / Q1, 006-Q2 | Phase 4 specs; the pin; categories | Settled; plan.md records each, and `bhn-956u` writes the pin-move map entries. |
| Lead ruling 1 | One gate per phase, with a smoke command | Fixed: `bhn-956u` blocks on all 24 other tasks and names the `mktemp -d` commands. Spec 006 has one phase in this step and no swap task. |

Counts by disposition, over the 36 rows: 29 fixed, 2 lead-approved exceptions (T1's edges, 006-M5), 2 already
done (006-M1, 006-M2 and M9), 2 settled with no change needed (006-M3 and M4; 006-M6, M7 and Q2), 1 deferred to
the lead (T1's acceptance text on other specs' beads) and 0 rejected. The 13 failed checklist items all pass now
(below).

## Analyze check (fix pass 2)

The GPT-6.2-sol check (run `6ca46f47`) was blocked on one high and three medium findings. It listed no low
finding, so spec 006 still has no review-low bead.

| Source | Finding | Disposition |
| --- | --- | --- |
| S1 (high) | Release doesn't reject an extra or a duplicate shipping-looking occurrence | Fixed: spec.md FR-050 requires reading the product file back and reconciling its `PN@occurrence` identities exactly with the sealed record's shipping occurrences, refusing a missing, an extra and a twice-present identity. plan.md "Phase 4 owner trace"; security CHK002. `bhn-inqx`'s spec 36 item adds the extra-occurrence and duplicate-identity cases and an exact-match acceptance. |
| S2/T3 (medium) | No Phase 4 test that the refusal comes before provider dispatch | Fixed: spec.md FR-055 adds the dispatch half for the Build kernel (spec 29). Also research R20; spec.md Assumptions, "Phases" and "Build kernel"; plan.md Scale/Scope and "Phase 4 owner trace"; security CHK004. `bhn-inqx`'s spec 29 item gives the one-past-the-limit fixture with a spy provider, expecting `assembly.too_large` and zero provider calls. `bhn-sccr` names the split. |
| S4/T9 (medium) | Containment pipeline exits 1 on a clean copy, can mask a resolution error, and has no negative case | Fixed: quickstart.md section 6 and `bhn-956u` replace the `find \| grep -v` pipeline with a fail-closed `contained` check that prints the escaping-link count and exits 0 only at 0; a dangling link, a loop or an unreadable folder exits non-zero. A synthetic case (an escaping and a dangling link in a `mktemp -d` folder) must make it exit 1 before the real copy runs. Checked on a scratch folder: clean 0, escape 1, dangling 1. plan.md B6 gate; security CHK007. |
| N1 (medium) | FR-054's "engaged pose" and the composed placement could be two transforms | Fixed: they are one by definition. The engaged pose is where the envelope geometry is authored relative to the operated part (the prototype's access fixture: "the tool envelope in the screw's frame at the engaged pose"), and only the composed placement, at the installed pose, moves it into the assembly frame; `path` offsets and `approach` don't. spec.md FR-054 and Key Entities; research R19; data-model.md `tool_access[]`. `bhn-osfn` adds a case with a `path` start offset and an `approach` that must give the identical placement; `bhn-inqx`'s spec 31 item expects the bounding box to equal the composed placement applied to the geometry. |
| Checklist sample | Security CHK002 partial | Fixed with S1. |
| Graph | Spec 007's Phase 2 gate has no direct edge to its swap `bhn-cc12` | For spec 007 (below). |
| Owner calls | R18, R20 and FR-054's pose | R18 and R20 are owner questions (below). FR-054's pose needs no call, because N1 makes the two transforms one. |

Counts: 4 fixed (S1, S2/T3, S4/T9, N1), 1 routed to spec 007, 2 owner questions, 0 deferred, 0 rejected.

## Checklists

| Checklist | Before: pass / fail | After: pass / fail |
| --- | --- | --- |
| `checklists/api.md` | 5 / 3 | 8 / 0 |
| `checklists/assembly.md` | 7 / 5 | 12 / 0 |
| `checklists/security.md` | 3 / 5 | 8 / 0 |
| `checklists/requirements.md` | 16 / 0 | 16 / 0 |
| **Total** | **31 / 13** | **44 / 0** |

Each item now carries its pass reason and FR. The 13 items that failed: api CHK005, CHK007, CHK008; assembly
CHK003, CHK006, CHK008, CHK009, CHK010; security CHK002, CHK004, CHK006, CHK007, CHK008.

Fix pass 2 leaves the counts at 44 / 0. The check rated security CHK002 partial; its pass reason now cites
FR-050's exact reconciliation. Security CHK004 and CHK007 keep their pass and now cite the dispatch half and the
fail-closed containment check.

## Coverage

Phase 2 tasks are children of `bhn-mol-592`. "Phase 4" names the owner spec that `bhn-inqx` hands the item to.

| FR | Tasks |
| --- | --- |
| FR-001 | `bhn-pjjo`, `bhn-ygtv` |
| FR-002 | `bhn-ygtv` |
| FR-003 | `bhn-3c8x` |
| FR-004 | `bhn-pjjo` |
| FR-005, FR-006 | `bhn-iabc` |
| FR-007, FR-008 | `bhn-jv5p` |
| FR-009 | `bhn-0iz0` |
| FR-010 | `bhn-x88m`, `bhn-ygtv`; Phase 4 spec 31 |
| FR-011 | `bhn-pjjo`, `bhn-x88m` |
| FR-012 | `bhn-pjjo`, `bhn-x88m`; Phase 4 spec 31 |
| FR-013 | `bhn-pjjo`, `bhn-x88m`, `bhn-trjk` |
| FR-014 | `bhn-bwpw` |
| FR-015 | `bhn-1j9m`, `bhn-yauh` |
| FR-016, FR-017, FR-019 | `bhn-1j9m`, `bhn-02o2` |
| FR-018 | `bhn-02o2` |
| FR-020 | `bhn-l6sx`, `bhn-bg8s` |
| FR-021 | `bhn-yauh`, `bhn-l6sx` |
| FR-022 | `bhn-yauh` |
| FR-023 | `bhn-yauh`, `bhn-jv5p` |
| FR-024 | `bhn-1j9m`, `bhn-jv5p` |
| FR-025 | `bhn-1j9m`, `bhn-b120`, `bhn-6eef` |
| FR-026 | `bhn-l6sx`; Phase 4 spec 31 |
| FR-027 | `bhn-1j9m`, `bhn-bg8s`; Phase 4 spec 37 |
| FR-028 | `bhn-1j9m`, `bhn-ghx` |
| FR-029 | `bhn-l6sx` |
| FR-030 | `bhn-gh8m`; Phase 4 spec 31 |
| FR-031, FR-032 | `bhn-7w98` (recorded, not built) |
| FR-033 | `bhn-pjjo`, `bhn-1j9m`, `bhn-y8ap` |
| FR-034 | Phase 4 spec 29 |
| FR-035 to FR-042 | `bhn-ygtv`, `bhn-trjk` (resolver half); Phase 4 spec 29 |
| FR-043 | Phase 4 specs 29 and 39 |
| FR-044 to FR-047 | Phase 4 spec 29 |
| FR-048 | `bhn-3c8x` (BOM half); Phase 4 specs 31 and 36 |
| FR-049 | `bhn-g76c`; Phase 4 spec 31 (producer) |
| FR-050 | Phase 4 spec 36 |
| FR-051 | `bhn-ygtv`, `bhn-3c8x`; Phase 4 spec 39 |
| FR-052 | `bhn-ygtv` (resolver half); Phase 4 specs 29 and 39 |
| FR-053 | `bhn-1j9m`, `bhn-osfn`, `bhn-bg8s`; Phase 4 spec 31 |
| FR-054 | `bhn-1j9m`, `bhn-osfn`; Phase 4 spec 31 |
| FR-055 | `bhn-sccr` (record half); Phase 4 spec 29 (dispatch half) |
| FR-056 | Phase 4 specs 29, 36, 37 and 39 |
| FR-057 | the nine porting tasks of S5; `bhn-956u` (inventory) |

SC-001: `bhn-bwpw`, the porting tasks and `bhn-956u`. SC-006: `bhn-y8ap` and `bhn-956u`. SC-007: `bhn-pjjo` and
`bhn-1j9m`. SC-008: `bhn-956u`. SC-009: `bhn-ygtv` (resolver half). SC-002 to SC-005 and SC-009's file half: spec 29.
`bhn-inqx` and `bhn-956u` cover the handoff and the gate.

## Graph

The live step holds 25 tasks: 24 keyed nodes (T001 to T024) and the enrolled `bhn-ghx`. New tasks: `bhn-sccr`
(T021), `bhn-trjk` (T022), `bhn-jv5p` (T023) and `bhn-osfn` (T024). `bd dep cycles` finds no cycle.

`tasks.graph.json` was regenerated from `bd list --parent bhn-mol-592 --all --json` plus the external `bhn-0hfs`
edges: every node's title, description, acceptance, labels and metadata are the live values. The check: the 83
non-parent dependencies of the live tasks equal the file's edges other than `bhn-0hfs`'s three, and the gate has
24 `blocks` edges. Against the previous file, no edge was removed and 18 were added.

Fix pass 2 changed no edge and no task. It rewrote the description or acceptance of `bhn-inqx`, `bhn-956u`,
`bhn-sccr` and `bhn-osfn`. Their nodes T019, T020, T021 and T024 in `tasks.graph.json` were patched from the live
beads. The check ran against `bd list --parent bhn-mol-592 --all --json`. Every keyed node's title, description,
acceptance, labels, priority and metadata equal the live bead's. The file's 86 edges equal the live tasks' 83
non-parent dependencies plus `bhn-0hfs`'s three `blocks` edges, read from `bd show bhn-0hfs`. Every task is back
to open and unassigned. `bd dep cycles` finds no cycle.

## `needs-011`

None. Spec 006 owns no tool, so the finaliser signature, the wire-size bound and the audit job id don't reach it.
FR-056 reuses spec 011's logging and finding boundaries without restating them.

## For other specs

- **Spec 007.** Its Phase 2 review gate has no direct `blocks` edge to its swap `bhn-cc12`. Lead ruling 1 says a
  phase gate waits on that phase's swaps, so add `bhn-cc12` as a `blocks` dependency of 007's Phase 2 gate.
  (Analyze check, "Graph and deferrals".)
- **Spec 005 and spec 007**, carried from T1 above: `bhn-0hfs` asserts that `ResolvedOccurrence` identities equal
  `PN@occurrence`, and `bhn-cc12`'s swap criterion names `bhn-ygtv` as its producer.

## Owner questions

The analyze check asks the owner to confirm two technical rules, because a user sees their effect.

1. **R18, the stowed-kit exemption.** Whether a joint names a `kit` occurrence as an end decides whether it is
   stowed, and a stowed kit item skips the joint-bore and connection checks (FR-010). A user sees it as a kit
   tool with no bore finding. Recommendation: confirm. It needs no new field, and a kit item that a joint mounts
   takes every check.
2. **R20, the size budget.** The limits are 5,000 occurrences, 1,000 subassemblies, 2,000 steps, 10,000
   `retained_by` ids and a nesting depth of 32. Past any of them, the whole record is refused with one
   `assembly.too_large` finding and no partial result (FR-055). A user with a larger record can't validate it at
   all. Recommendation: confirm. The limits are more than ten times the largest fixture, and a partial result
   would let a reader act on an incomplete check.

The other decisions made here are technical and recorded in research R18 to R20: `envelope_part` beside
`envelope`, and the envelope placed by the operated occurrence's composed placement alone (FR-054, N1).

## Owner decisions

Recorded from the Plannotator Inbox reply `msg_01M8JM09P9ZTKBQ7B5S5PGW0FB`, 2026-11-28. The owner approved this spec for implementation.

- Approval: approved for implementation (no owner questions).
