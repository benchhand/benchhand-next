<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# API and contract checklist: Tool contract and middleware

**Purpose**: Review descriptor, dispatch and envelope requirements before implementation.

**Created**: 2026-11-28

**Feature**: [Specification](../spec.md) and [plan](../plan.md)

`[x]` means the reviewer found the requirement satisfactory. An unchecked item failed this review. Neither mark says whether the feature works.

## Completeness and clarity

- [x] CHK001 - Do the requirements define descriptor ownership, required fields and where schema references come from? [Completeness: FR-001 to FR-004] **Pass:** The spec requires one TypeSpec declaration per tool. The plan describes how the input and payload references join it in the registry.
- [x] CHK002 - Are the registration rules and catalogue consistency checks objectively stated? [Measurability: FR-013 to FR-019, FR-059] **Pass:** Flags are evaluated once at start, contradictory hints fail the descriptor check, and the catalogue check names the fields and missing entries it rejects.
- [ ] CHK003 - Can an author determine when `sync-or-job` must return `pending`? [Clarity: FR-011] **Fail:** “About 30 s” does not say what interval is measured or when to decide.
- [x] CHK004 - Does the spec distinguish an unknown argument, a missing or mistyped argument, and an invalid output? [Coverage: FR-009, FR-035 to FR-038] **Pass:** It defines whole-object input validation, one finding per violation and removal of the invalid output payload. It assigns the no-file finding shape to spec 008.

## Consistency and scenario coverage

- [x] CHK005 - Do the spec and plan specify the same inbound order, outbound order and refusal behavior? [Consistency: FR-020, FR-021, FR-026, FR-030] **Pass:** Both specify a fixed inbound order, reverse outbound order and an inbound stop on refusal. The plan's commit step records the result afterward.
- [ ] CHK006 - Is it clear what middleware sees after input validation refuses a call? [Consistency: FR-021, FR-024, FR-035] **Fail:** Later steps may see only validated arguments, but the plan gives them a shared state with raw arguments and still calls outbound steps on a refusal.
- [ ] CHK007 - Is one consistent outcome specified for each step failure? [Consistency: FR-031 to FR-034; SC-007] **Fail:** The generic error-and-finding requirement conflicts with the cache fallback and the unchanged telemetry envelope. The success criterion still requires every failure to name its step in the envelope.
- [ ] CHK008 - Are the final job result and its lookup assigned distinct envelope, validation and provenance rules? [Coverage: FR-023, FR-037, FR-048] **Fail:** The plan calls for `jobs.result` to pass through its own chain and return the kept envelope with the original tool's stamp. It does not define which schema applies to which envelope or when finalization records are written.
- [ ] CHK009 - Does the Phase 2 acceptance distinguish core conformance from Phase 3 surface conformance? [Measurability: FR-022, FR-055, FR-056; SC-001] **Fail:** No real tool or server is planned for Phase 2, but the success criterion requires a server-start refusal and neither phase has a stated test for bypassing the chain.

## Notes

These marks apply only to the draft requirements. The [critique](../critique.md) records the proposed changes.
