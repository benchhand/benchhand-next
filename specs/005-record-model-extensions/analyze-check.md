<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek
SPDX-License-Identifier: MPL-2.0
-->

# Analyze check: 005-record-model-extensions

Reviewer: GPT-6.2-sol, read-only (run `9e43d54f`). The analyze fix pass applies the high and medium findings; lows go to the spec's review-low bead.

**Not ready for owner approval.** I checked all 26 high/medium findings against `601d310d` and the live beads. The graph matches, but several fixes are incomplete or contradictory. No files or beads were changed.

| ID | Severity | Where | Problem | Fix |
|---|---|---|---|---|
| C1/T5 | High | FR-046/060/061/086; `bhn-gi0j` | The Python/Ajv fixture is assigned, but FR-061 still promises unchanged validity without limiting that promise to the alias move. The future Ajv keyword has a trigger and reason, not a receiving owner. | Limit FR-061 to B1; assign the deferred keyword to the spec that first validates records in the UI. |
| C2/T11 | High | FR-012/014/015/085; `bhn-uoc5` | A corrupt STEP with envelope evidence must produce both “no error” and an error; FR-014 still grants F3 from mere presence. FR-015 limits failure to frozen required evidence, but FR-085 errors on any named artifact. | Make the decision table normative and test gate outcomes for required and optional missing or changed artifacts. |
| T2/T12 | High | `bhn-okxu`, `bhn-bohp`; 009 FR-011/046/047 | Both gates wait on the right tasks, but Phase 2 passes strings to `validate(Path)` and Phase 3 uses `--root`/`--arguments` instead of 009’s project flag and positional JSON. | Correct the smoke commands and give the chain fallback an executable invocation. |
| C6/T3 | High | FR-077; `plan.md:225`; `bhn-6bia` | The split exists, but `project.check_profile` has no explicit input shape or chain assertion for its status and ordered findings. | Declare its input and test the actual checker payload through the chain. |
| S1/T7 | High | FR-079; `plan.md:423`; `bhn-xwfx` | The real-reader cases exist; freeze, gate packet and release still have no linked consumer acceptance that proves absent or failed verification cannot count. | Record those cases with specs 16 and 36, including the legacy no-hash case. |
| S2/S3/T6 | High | FR-080/081; `bhn-t442`, `bhn-uoc5` | The reader test starts with a journal already open; it does not cover a write starting during a multi-file read. Artifact tests cover a static symlink, not non-regular input or containment during use. | Require a consistent read or refusal across the entire read; add the missing reader and artifact tests. |
| C8/T8 | Medium | FR-075; `data-model.md:282`; `bhn-1hl5` | FR-075 requires each contact region to be named, but the shape and test name only the surface. One trade-off can clear multiple contacts on that face. | Settle the intended scope, then align the key and test two regions on one face. |
| S4/T10 | Medium | `spec.md:933`, `plan.md:424`; `bhn-ynwu`, `bhn-5by1` | Phase 4 and the reason are clear, but the claimed ledger handoff is absent. The sampled 010 task covers generic builder controls, not the full FreeCAD pin acceptance; spec 28 is still an unassigned placeholder. | Put the missing install-time negative cases on the receiving ledger or beads, with one owner per check. |
| S5/S6/T10 | Medium | FR-082/083; `bhn-vpfa`, `bhn-a6pc` | No explicit credential refusal for submitted profile answers; the seeded test starts with an already-refused input. No explicit bound or test for findings accumulated within the parse and reference limits. | Specify and test the credential refusal and finding-work limit, or document and test a sufficient derived bound. |
| T9 | Medium | FR-001/002/087; `bhn-lmoa` | FR-001 preserves the old wording and FR-002 writes every answer under `flow.profile`; FR-087 changes both for storage. The legacy warning test covers only one of the two booleans. | State the storage exception in FR-001/002 and test each legacy field. |
| T4 | High | `plan.md:408`; `bhn-0jw2` | The approved 006 hard edges and actual 008 related edge exist, but M3 still calls for a hard dependency and the live 008 task still names `Common.Quantity.Quantity`. | Reconcile the prose and bead with the approved related edge and lowercase model name. |

**Checklist sample (8):** API CHK002 partial (C1); CHK003 partial (C6); CHK006 pass (FR-018/022); CHK008 pass (FR-056/SC-011). Record evidence CHK002 partial (C2); CHK010 partial (FR-075). Security CHK002 passes at FR-079, but consumer acceptance is missing; CHK004 partial (S2).

**Graph:** 37 open nodes match; `bhn-8kwl` is closed. All 152 edges match, including the sampled 006 blocker, 003 reader relation and B11 split. Phase 2 waits on all 33 Phase 2 tasks, including all three swaps; final waits on all 36 other tasks. `bd dep cycles` found none. The other reviewed fixes had evidence; the annotation derivation deferral has a Phase 4 rationale in FR-034.

**Owner calls:** Confirm D2’s change to previously accepted records and the Python/Ajv split; D3’s purchased-part gate outcomes and D4/D5’s new selection/comparison outcomes; and whether D7 should make notes add-only and B12 should require approval per face or per contact region. Surface the new refusals and warnings from D8–D10, not the storage internals.
