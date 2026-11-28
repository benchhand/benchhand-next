<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# API and contract requirements checklist: Assembly structure and steps

**Purpose**: Review the record and tool boundaries before analyze.
**Created**: 2026-11-28
**Scope**: [Specification](../spec.md) and [plan](../plan.md)

`[x]` means the reviewer passed the requirement's wording. `[ ]` means it failed. Neither marks implementation progress.

## Contracts and compatibility

- [x] CHK001 — Are the new occurrence roles, sourcing values and their defaults named? [Clarity, FR-001 to FR-004]
- [x] CHK002 — Does the spec distinguish a schema-optional field from a validation rule for the authored record? [Compatibility, FR-017 to FR-019]
- [x] CHK003 — Are the allowed step kinds and the joining subset specified? [Completeness, FR-015]
- [x] CHK004 — Does the plan name one TypeSpec source for each changed contract and reuse the shared quantity, source and finding shapes? [Traceability, FR-004, FR-025, FR-028, FR-033]
- [ ] CHK005 — Do the migration requirements agree with the project's read-only `hw/` boundary and deprecated apply command? [Conflict, FR-031 to FR-033; C1]

## Ownership and handoffs

- [x] CHK006 — Is the library's validation boundary distinct from the downstream tools' descriptor and middleware obligations? [Dependency, FR-003, FR-011, FR-018, FR-033]
- [ ] CHK007 — Does each Phase 4 export and consumer acceptance claim name a downstream task owner without blocking Phase 2 completion? [Dependency, FR-010, FR-012, FR-034 to FR-048, FR-050, FR-052; C2, C4]
- [ ] CHK008 — Are the requirements for document freshness traceable to a consumer as well as the check-fingerprint exclusion? [Traceability, FR-027; C6]

## Notes

The reviewer owns these markers. Analyze addresses findings; implementation does not change the markers.
