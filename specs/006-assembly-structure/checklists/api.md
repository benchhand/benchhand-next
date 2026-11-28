<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# API and contract requirements checklist: Assembly structure and steps

**Purpose**: Review the record and tool boundaries before analyze.
**Created**: 2026-11-28
**Scope**: [Specification](../spec.md) and [plan](../plan.md)

`[x]` means the requirement's wording passes. `[ ]` means it fails. Neither marks implementation progress. The
reviewer's first marks are in git history. The analyze step re-marked every item on 2026-11-28 (process rule,
cross-spec ledger), each with the FR that now covers it.

## Contracts and compatibility

- [x] CHK001 - Are the new occurrence roles, sourcing values and their defaults named? [Clarity, FR-001 to FR-004] **Pass:** FR-001 names the four roles, FR-002 their defaults, FR-004 `make_buy: existing` and FR-037 the purchased-part class.
- [x] CHK002 - Does the spec distinguish a schema-optional field from a validation rule for the authored record? [Compatibility, FR-017 to FR-019] **Pass:** FR-019 keeps `retained_by` out of the schema's required fields and makes validate require it, and FR-033 keeps sealed snapshots readable.
- [x] CHK003 - Are the allowed step kinds and the joining subset specified? [Completeness, FR-015] **Pass:** FR-015.
- [x] CHK004 - Does the plan name one TypeSpec source for each changed contract and reuse the shared quantity, source and finding shapes? [Traceability, FR-004, FR-025, FR-028, FR-033] **Pass:** FR-033 and the plan's contracts table name `part.tsp` and `assembly.tsp`. FR-004, FR-025 and FR-053 reuse `Records.Common`'s quantity and source, and the findings use `common/finding`.
- [x] CHK005 - Do the migration requirements agree with the project's read-only `hw/` boundary and deprecated apply command? [Conflict, FR-031 to FR-033; C1] **Pass:** FR-031 and FR-032 now record the rows and splices for a future apply and build nothing (owner decision 003-Q4). FR-033 and SC-006 are read-only, and User Story 7 is rewritten.

## Ownership and handoffs

- [x] CHK006 - Is the library's validation boundary distinct from the downstream tools' descriptor and middleware obligations? [Dependency, FR-003, FR-011, FR-018, FR-033] **Pass:** the rules are record rules inside `validate()`. Spec 011 owns the descriptor and middleware (Assumptions; plan, "Spec 011 conformance"), and FR-056 reuses its logging and finding boundaries.
- [x] CHK007 - Does each Phase 4 export and consumer acceptance claim name a downstream task owner without blocking Phase 2 completion? [Dependency, FR-010, FR-012, FR-034 to FR-048, FR-050, FR-052; C2, C4] **Pass:** Assumptions, "Phases", and the plan's "Phase 4 owner trace" name the owner spec and epic of each FR. Task `bhn-inqx` hands each one a fixture and an expected result, with no `blocks` edge.
- [x] CHK008 - Are the requirements for document freshness traceable to a consumer as well as the check-fingerprint exclusion? [Traceability, FR-027; C6] **Pass:** FR-027 names spec 37 as the consumer that marks the guide and the assembly sheets for rebuilding.

## Notes

The reviewer owns the first marks. The analyze re-mark follows the process rule; implementation doesn't change
the markers.
