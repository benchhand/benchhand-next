<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# Assembly requirements checklist: Assembly structure and steps

**Purpose**: Review the assembly, evidence and export rules before analyze.
**Created**: 2026-11-28
**Scope**: [Specification](../spec.md), [plan](../plan.md) and [data model](../data-model.md)

`[x]` means the reviewer passed the requirement's wording. `[ ]` means it failed. Neither marks implementation progress.

## Assembly model and order

- [x] CHK001 — Does the spec distinguish equipment that is already present from installed product and loose kit items? [Clarity, FR-003, FR-007, FR-008, FR-035, FR-039]
- [x] CHK002 — Are valid retainers distinguished from unknown, earlier and cross-build references? [Exception coverage, FR-017, FR-018]
- [ ] CHK003 — Is a placement's evidence reason defined for omitted and open retainers as well as named ones? [Completeness, FR-017, FR-019, FR-020; C5]
- [x] CHK004 — Are the bench start, unit installation and joint endpoint rules distinguishable? [Clarity, FR-021 to FR-024]
- [x] CHK005 — Is cure evidence distinguished from an unknown hold time or a hold with no tool? [Clarity, FR-025, FR-026]
- [ ] CHK006 — Does the spec say where `[Final assembly]` belongs when its marked subassembly has a parent or children? [Conflict, FR-011 to FR-013, FR-036, FR-039; C3]

## Export and review

- [x] CHK007 — Are sourcing group order, empty-group rules and group-node labels defined? [Completeness, FR-036 to FR-039]
- [ ] CHK008 — Are the viewer categories mutually exclusive in the spec and consistent with the settled grouping? [Conflict, FR-041, FR-042, FR-051; C8]
- [ ] CHK009 — Do the roles, placement and context-group rules name downstream coverage for applying and enforcing those distinctions? [Traceability, FR-010, FR-012, FR-042; C4]
- [ ] CHK010 — Do the visibility criteria apply only to groups in the relevant file, with a clear first review phase? [Measurability, FR-035, FR-041, FR-045, FR-046; C7]
- [x] CHK011 — Are sections and failure markers distinct from deliverable geometry? [Clarity, FR-043, FR-044, FR-048]
- [x] CHK012 — Does the spec define identity for part definitions and occurrences across repeated builds? [Measurability, FR-040, FR-052]

## Notes

The reviewer owns these markers. Analyze addresses findings; implementation does not change the markers.
