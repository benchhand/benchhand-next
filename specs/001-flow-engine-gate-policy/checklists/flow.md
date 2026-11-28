<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# Flow requirements checklist: Flow engine and gate policy

**Purpose**: Review transitions, gate policy precedence, evidence, and shipped-flow coverage.
**Created**: 2026-11-28
**Feature**: [spec.md](../spec.md)

A checked item passes requirements review. An unchecked item fails it. Neither state describes implementation progress.

Re-marked at analyze, 2026-11-28: every item passes and cites the FR that covers it.

## Transitions and gate policy

- [x] CHK001 Pass: Are approval requirements distinct for a plain edge, a provisional step and a human step? [Clarity, FR-009, FR-011, FR-012, FR-014]
- [x] CHK002 Pass: Are the provisional version binding, current fast checks and prerequisites for opening the human step explicit? [Coverage, FR-014, FR-015, FR-016]
- [x] CHK003 Pass: Are the VOID triggers and the boundary between reopened stages and preserved earlier stages defined? [Coverage, FR-017]
- [x] CHK004 Pass: Is the success criterion for `default: auto` consistent with the per-gate restriction and required fallback? SC-005 refuses only a per-gate `auto` on a key gate and accepts a cited `default: auto`. [Consistency, FR-025, FR-027, SC-005; C4]
- [x] CHK005 Pass: Is stage regression after VOID explicit, including how the next action points to the reopened step? [Recovery, FR-017, FR-038; C6]

## Evidence and shipped data

- [x] CHK006 Pass: Are assessed evidence, scoped exceptions, unknown outcomes and concept overlays distinguished? [Clarity, FR-019 to FR-023]
- [x] CHK007 Pass: Are provider order, no-match fall-through and additive rigor requirements explicit? [Clarity, FR-006, FR-031, FR-035, FR-036]
- [x] CHK008 Pass: Do the flow requirements name only real CEL slots and define how facts without Phase 2 producers are represented? FR-004 drops `when` and names the stage-check slot; FR-060 makes a late fact optional, guarded with `has()`. [Dependencies, FR-001, FR-004, FR-007, FR-060; 001-M4, 002-M3]
- [x] CHK009 Pass: Do the requirements name stage outputs and say at which stage profile findings apply? [Completeness, FR-001, FR-020, FR-058, FR-059; 001-Q5, 007-M3, 005-M10]
