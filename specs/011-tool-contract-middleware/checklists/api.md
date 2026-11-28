<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# API and contract checklist: Tool contract and middleware

**Purpose**: Review descriptor, dispatch and envelope requirements before implementation.

**Created**: 2026-11-28

**Re-marked**: 2026-11-28, after the verify fix pass (process rule in the cross-spec ledger).

**Feature**: [Specification](../spec.md) and [plan](../plan.md)

`[x]` means the item passes and cites the FR that covers it. An unchecked item fails, with its reason and the phase
that defers it. Neither mark says whether the feature works.

## Completeness and clarity

- [x] CHK001 - Do the requirements define descriptor ownership, required fields and where schema references come from? [Completeness: FR-001 to FR-004] **Pass (FR-001 to FR-004):** The spec requires one TypeSpec declaration per tool. The plan describes how the input and payload references join it in the registry.
- [x] CHK002 - Are the registration rules and catalogue consistency checks objectively stated? [Measurability: FR-013 to FR-019, FR-059] **Pass (FR-013 to FR-019, FR-059):** Flags are evaluated once at start, contradictory hints fail the descriptor check, and the catalogue check names the fields and missing entries it rejects.
- [x] CHK003 - Can an author determine when `sync-or-job` must return `pending`? [Clarity: FR-011] **Pass (FR-011):** The threshold is 30 s of wall time from the body's start. The tool decides before it starts the work, from its own estimate. The envelope doc's two numbers are corrected to cite FR-011 (task `bhn-h5xq`).
- [x] CHK004 - Does the spec distinguish an unknown argument, a missing or mistyped argument, and an invalid output? [Coverage: FR-009, FR-035 to FR-038] **Pass (FR-009, FR-035 to FR-038, FR-067):** It defines whole-object input validation, one finding per violation, the JSON domain finding and removal of the invalid output payload. It assigns the no-file finding shape to spec 008.

## Consistency and scenario coverage

- [x] CHK005 - Do the spec and plan specify the same inbound order, outbound order and refusal behavior? [Consistency: FR-020, FR-021, FR-026, FR-030] **Pass (FR-020, FR-021, FR-026, FR-030):** Both specify a fixed inbound order, reverse outbound order and an inbound stop on refusal. The plan's commit step records the result afterward.
- [x] CHK006 - Is it clear what middleware sees after input validation refuses a call? [Consistency: FR-021, FR-024, FR-035] **Pass (FR-021, FR-024):** The raw arguments reach the validation step alone, and the state the other steps get holds none. After a refusal, the later steps see only the refusal's codes and pointers. The data model removes the raw field from `CallState`.
- [x] CHK007 - Is one consistent outcome specified for each step failure? [Consistency: FR-031 to FR-034; SC-007] **Pass (FR-021, FR-031 to FR-034, FR-061; SC-007):** FR-061 gives one outcome per step and pass, and lists the kinds of call each row is reached on. FR-033 now splits the cache failure the same way: inbound runs the body as a miss, and outbound keeps the outcome and stores nothing. SC-007 tests each row on its reachable kinds only.
- [x] CHK008 - Are the final job result and its lookup assigned distinct envelope, validation and provenance rules? [Coverage: FR-023, FR-037, FR-048] **Pass (FR-023, FR-043, FR-062):** FR-062 adopts spec 004's `finalise(finished) -> bytes`, built per start with the starting call's context, digest and tool report. It defines start, completion, lookup and restart, and FR-043 puts the job id on the completion entry. Spec 004 owns persistence and repeated lookups (plan, A5).
- [x] CHK009 - Does the Phase 2 acceptance distinguish core conformance from Phase 3 surface conformance? [Measurability: FR-022, FR-055, FR-056; SC-001] **Pass (FR-056, FR-060; SC-001):** Phase 2 has a wiring test, a final-chain acceptance test and a record-copy run. Spec 24 owns the server conformance and the server-start refusal in Phase 3. FR-060 adds the import rule against bypassing the chain.

## Notes

The [critique](../critique.md) and the [verification](../analyze-verify.md) record the findings behind these marks.
