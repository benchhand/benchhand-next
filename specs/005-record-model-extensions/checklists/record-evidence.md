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

- [x] CHK001 — Pass. Do the requirements name who supplied each profile answer and what happens when an answer is neither supplied nor accepted? (FR-002 to FR-005)
- [ ] CHK002 — Fail. Do the fidelity requirements and data model agree that the envelope and its dimension source are both needed? (FR-011 to FR-017; [C2](../critique.md#c2--a-dimension-source-alone-can-clear-f3))
- [x] CHK003 — Pass. Does the spec separate geometry fidelity from the stage's `F0` to `F3` vocabulary and forbid storing a computed basis? (FR-016, FR-017)
- [x] CHK004 — Pass. Are the supplier label and the prohibition on using supplier typical values as allowables explicit? (FR-020, FR-021)
- [ ] CHK005 — Fail. Do the requirements define what qualifies as measured calibration and how a winner is selected when two candidates have the same scope and basis? (FR-018 to FR-022; [C3](../critique.md#c3--supplier-calibration-rules-disagree-on-admissible-evidence))

## Record and phase boundaries

- [x] CHK006 — Pass. Are an absent annotation set and a dangling annotation reference treated separately, with a named subject for the dangling reference? (FR-040, FR-042)
- [ ] CHK007 — Fail. Is there a stable way to identify each kind of annotation edit after regeneration, including when its original target no longer exists? (FR-034 to FR-041; [C7](../critique.md#c7--annotation-edits-have-no-stable-merge-identity))
- [x] CHK008 — Pass. Are single-value parameter defaults and bounds, integer checks, and the boundary with CEL rules specified? (FR-063 to FR-067)
- [ ] CHK009 — Fail. Does the plan assign the no-test-print-offer requirement to the specification that owns the guide text as well as the block that owns the questions? (FR-001, FR-010; [C5](../critique.md#c5--the-profile-block-needs-smaller-deliverables-and-a-guide-owner))
- [ ] CHK010 — Fail. Do the part-record additions name the required FDM settings and appearance fields separately from the project-wide profile and script parameters? (FR-004, FR-038, FR-062; [C8](../critique.md#c8--the-settled-fdm-record-fields-have-no-requirement-or-block))
