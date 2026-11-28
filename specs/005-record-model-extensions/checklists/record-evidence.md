<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek
SPDX-License-Identifier: MPL-2.0
-->

# Record and evidence checklist: Record model extensions

**Purpose**: Review what the record says about authorship, evidence and fidelity.
**Created**: 2026-11-28
**Feature**: [Spec 005](../spec.md)

The reviewer marks `[x]` for pass and `[ ]` for fail. A pass is about the requirement, not the implementation.

## Decision and evidence rules

- [x] CHK001: Pass; re-marked at analyze, still pass. Do the requirements name who supplied each profile answer and what happens when an answer is neither supplied nor accepted? (FR-002 to FR-005)
- [x] CHK002: Pass at analyze (was fail). Do the fidelity requirements and data model agree that the envelope and its dimension source are both needed? FR-012 and FR-013 need both, FR-085 names the envelope's evidence and when a STEP counts, and the data model's decision table follows them. Fix pass 2: the decision table is normative in the spec, after FR-017, with a pass column; FR-012, FR-014 and FR-015 follow it, so a changed named artifact gives an error and no pass. (FR-011 to FR-017, FR-085; SC-003; [C2](../critique.md#c2--a-dimension-source-alone-can-clear-f3))
- [x] CHK003: Pass; re-marked at analyze, still pass. Does the spec separate geometry fidelity from the stage's `F0` to `F3` vocabulary and forbid storing a computed basis? (FR-016, FR-017)
- [x] CHK004: Pass; re-marked at analyze, still pass. Are the supplier label and the prohibition on using supplier typical values as allowables explicit? (FR-020, FR-021)
- [x] CHK005: Pass at analyze (was fail). Do the requirements define what qualifies as measured calibration and how a winner is selected when two candidates have the same scope and basis? FR-022 defines measured, excludes `estimate` and `calculation`, and picks the later date, with UNKNOWN on a tie. (FR-018 to FR-022; [C3](../critique.md#c3--supplier-calibration-rules-disagree-on-admissible-evidence))

## Record and phase boundaries

- [x] CHK006: Pass; re-marked at analyze, still pass. Are an absent annotation set and a dangling annotation reference treated separately, with a named subject for the dangling reference? (FR-040, FR-042)
- [x] CHK007: Pass at analyze (was fail). Is there a stable way to identify each kind of annotation edit after regeneration, including when its original target no longer exists? FR-084 gives each edit an id, an operation and a key per entry kind, and an edit whose key or target is gone stays and gets one located finding. (FR-034 to FR-041, FR-084; [C7](../critique.md#c7--annotation-edits-have-no-stable-merge-identity))
- [x] CHK008: Pass; re-marked at analyze, still pass. Are single-value parameter defaults and bounds, integer checks, and the boundary with CEL rules specified? (FR-063 to FR-067)
- [x] CHK009: Pass at analyze (was fail). Does the plan assign the no-test-print-offer requirement to the specification that owns the guide text as well as the block that owns the questions? FR-010 now reads "MUST NOT", tests the question text here, and gives the shipped prose to spec 008 (`bhn-635k`). (FR-001, FR-010; [C5](../critique.md#c5--the-profile-block-needs-smaller-deliverables-and-a-guide-owner))
- [x] CHK010: Pass at analyze (was fail). Do the part-record additions name the required FDM settings and appearance fields separately from the project-wide profile and script parameters? FR-069 to FR-076 put them on the FDM operation and the critical surfaces, block B12, apart from the profile (FR-004) and the parameters (FR-062). Fix pass 2: FR-075's trade-off names one contact region, and the shape's `region` key and SC-016 follow it. (FR-069 to FR-076; [C8](../critique.md#c8--the-settled-fdm-record-fields-have-no-requirement-or-block))

## Notes

Analyze (2026-11-28) re-marked every item: 10 of 10 pass, up from 5 (analyze.md).
