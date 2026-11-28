<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# Record and evidence checklist

**Purpose**: Check requirements for matrix interpretation, record completeness and evidence scope.
**Created**: 2026-11-28
**Feature**: [Record validation and evidence](../spec.md)

Checked means the written requirement passes. Unchecked means it fails this review.

## Verification matrix

- [x] CHK001 Can a reader tell which header variants are accepted and which extra columns are allowed? [Clarity, FR-001, FR-002, FR-005]
- [ ] CHK002 Does a malformed header leave unambiguous rules for what a row can count toward and which checks may still run? [Edge-case coverage, FR-003, FR-006, FR-026, FR-027; C3]
- [x] CHK003 Does the plan say how to compare criteria when either has surrounding whitespace and when the requirement has no criteria? [Clarity, FR-004; research R5]
- [x] CHK004 Do the requirements distinguish the justification for `not_applicable` from the two fields required on `waived`? [Clarity, FR-005, FR-008, FR-031]
- [x] CHK005 Is a filled cell checked regardless of row result and a blank cell reported on `pass`? [Coverage, FR-010 to FR-012]

## Completeness and design rules

- [ ] CHK006 Does the plan say how validation obtains stage outputs without going through a flow load that itself needs validation, including before the swap? [Dependencies, FR-014, FR-015; C1]
- [ ] CHK007 Are completeness findings defined when assembly, BOM or a shared role resolver is unavailable or invalid? [Edge-case coverage, FR-016 to FR-018, FR-026; C1]
- [ ] CHK008 Do the key entities agree with the rules on whether an undeclared revolute starts the torque walk? [Consistency, FR-019; C4]
- [x] CHK009 Do the requirements specify the joining operation, clearance margin precedence and visibility checks? [Clarity, FR-020, FR-022 to FR-024]

## Evidence scope

- [x] CHK010 Do the requirements state the fallback for an unknown service class and which obligation families always remain in scope? [Edge-case coverage, FR-032, FR-033]
- [x] CHK011 Do the requirements keep release policy out of this spec while making its inputs available to the release consumer? [Scope, FR-009, FR-032, FR-033]
