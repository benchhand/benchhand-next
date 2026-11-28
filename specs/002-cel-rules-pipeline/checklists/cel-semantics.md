<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# CEL semantics checklist: CEL rules pipeline

- **Purpose**: Check typing, presence, decision coverage and cross-engine acceptance criteria.
- **Created**: 2026-11-28
- **Feature**: [Specification](../spec.md)

These marks record the reviewer's assessment of the requirements, not implementation. Checked means pass; unchecked means fail.

## Typing and presence

- [x] CHK001 Do the requirements forbid undeclared and omitted fields, non-structural scopes and `dyn` anywhere the rule can read? [Clarity, FR-001, FR-003 to FR-005]
- [x] CHK002 Are canonical bytes and cross-engine digest agreement defined by an observable test vector? [Measurability, FR-009, FR-010]
- [x] CHK003 Do both use sites have an explicit refusal outcome for a failed presence lint? [Failure coverage, FR-031]
- [ ] CHK004 Is it clear what counts as a guard for a nested path or a read on a path where the `has()` check can be false? [Clarity, FR-031; C4]
- [ ] CHK005 Do part-parameter requirements specify the rule form, load point, canonical units and outcome when a condition fails or cannot decide? [Completeness, FR-044; C6]

## Outcomes and conformance

- [x] CHK006 Does the rule result explicitly distinguish evaluation failure from pass and pair the finding with the matching choice's explanation? [Clarity, FR-028, FR-029]
- [ ] CHK007 Does dispatch distinguish a contributed list's no-match from UNKNOWN on the final merged result? [Consistency, FR-030; C11]
- [x] CHK008 Are stale shipped sources and drift in either direction from the CEL simple-test baseline independently observable? [Measurability, FR-021, FR-037]
- [x] CHK009 Does the extension gate define who must be told and what it reports when support differs? [Completeness, FR-008, FR-042]
- [ ] CHK010 Must every shipped expression be accepted by both checkers for its slot, even when both would reject it? [Acceptance criteria, FR-026, FR-036; C2]

## Notes

The criteria apply to the specified first profile and to the four defined rule-list kinds.
