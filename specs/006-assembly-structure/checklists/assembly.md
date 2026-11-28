<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# Assembly requirements checklist: Assembly structure and steps

**Purpose**: Review the assembly, evidence and export rules before analyze.
**Created**: 2026-11-28
**Scope**: [Specification](../spec.md), [plan](../plan.md) and [data model](../data-model.md)

`[x]` means the requirement's wording passes. `[ ]` means it fails. Neither marks implementation progress. The
reviewer's first marks are in git history. The analyze step re-marked every item on 2026-11-28 (process rule,
cross-spec ledger), each with the FR that now covers it.

## Assembly model and order

- [x] CHK001 - Does the spec distinguish equipment that is already present from installed product and loose kit items? [Clarity, FR-003, FR-007, FR-008, FR-035, FR-039] **Pass:** FR-003, FR-007 and FR-008 for existing equipment, FR-035 and FR-039 for product and kit, and FR-010 for a stowed kit item.
- [x] CHK002 - Are valid retainers distinguished from unknown, earlier and cross-build references? [Exception coverage, FR-017, FR-018] **Pass:** FR-017 and FR-018.
- [x] CHK003 - Is a placement's evidence reason defined for omitted and open retainers as well as named ones? [Completeness, FR-017, FR-019, FR-020; C5] **Pass:** FR-020 now gives three reasons (known ids, an open fact with its authored reason, an exempt placement) and counts coverage only for ids that FR-018 accepts.
- [x] CHK004 - Are the bench start, unit installation and joint endpoint rules distinguishable? [Clarity, FR-021 to FR-024] **Pass:** FR-021 to FR-024, with FR-024 now naming `assembly.sub_build_joint_end`.
- [x] CHK005 - Is cure evidence distinguished from an unknown hold time or a hold with no tool? [Clarity, FR-025, FR-026] **Pass:** FR-025 and FR-026.
- [x] CHK006 - Does the spec say where `[Final assembly]` belongs when its marked subassembly has a parent or children? [Conflict, FR-011 to FR-013, FR-036, FR-039; C3] **Pass:** FR-013 labels the marked node where the record nests it and keeps its children and placements. FR-036 keys subassembly nodes by id.

## Export and review

- [x] CHK007 - Are sourcing group order, empty-group rules and group-node labels defined? [Completeness, FR-036 to FR-039] **Pass:** FR-036 to FR-039.
- [x] CHK008 - Are the viewer categories mutually exclusive in the spec and consistent with the settled grouping? [Conflict, FR-041, FR-042, FR-051; C8] **Pass:** FR-051 now lists the settled 006-Q2 table, and scene-only groups are categories of scene items.
- [x] CHK009 - Do the roles, placement and context-group rules name downstream coverage for applying and enforcing those distinctions? [Traceability, FR-010, FR-012, FR-042; C4] **Pass:** FR-010 and FR-042 name the Phase 4 checks' halves and spec 31. FR-042 adds `assembly.customer_group`, and the plan's "Phase 4 owner trace" assigns the pose and static checks.
- [x] CHK010 - Do the visibility criteria apply only to groups in the relevant file, with a clear first review phase? [Measurability, FR-035, FR-041, FR-045, FR-046; C7] **Pass:** FR-045 separates visible, hidden and absent items per file. FR-046 starts the hand checks at the first phase review that produces files, and SC-004 measures per file.
- [x] CHK011 - Are sections and failure markers distinct from deliverable geometry? [Clarity, FR-043, FR-044, FR-048] **Pass:** FR-043, FR-044 and FR-048.
- [x] CHK012 - Does the spec define identity for part definitions and occurrences across repeated builds? [Measurability, FR-040, FR-052] **Pass:** FR-040 and FR-052.

## Notes

The reviewer owns the first marks. The analyze re-mark follows the process rule; implementation doesn't change
the markers.
