<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# Security checklist: CEL rules pipeline

- **Purpose**: Check the requirements at the file, executable and data boundaries.
- **Created**: 2026-11-28
- **Feature**: [Specification](../spec.md)

These marks record the reviewer's assessment of the requirements, not implementation. Checked means pass; unchecked means fail.

## Files and trust

- [x] CHK001 Must both engines reject a descriptor mismatch before constructing an environment? [Ordering, FR-015, FR-023, FR-038]
- [x] CHK002 Must both engines reject unsupported extensions and options instead of silently changing the profile? [Failure coverage, FR-016, FR-023]
- [x] CHK003 Does the policy profile forbid imports and other excluded constructs before the policy compiler runs? [Coverage, FR-017]
- [ ] CHK004 Do the requirements distinguish a bundle's self-consistency from proof that a trusted compiler produced it from the selected list? [Trust boundary, FR-012, FR-024, FR-025; S1]
- [ ] CHK005 Are source, manifest, descriptor and output paths confined to authorized roots before the host or tool opens them? [Gap, FR-013, FR-015, FR-023, FR-039 to FR-041; S2]
- [ ] CHK006 Are the binary's trusted origin and launch constraints specified in addition to pinning and version checks? [Gap, FR-015, FR-022, FR-041; S3]

## Failure and data handling

- [x] CHK007 Is the compiler forbidden to repair a provider's bundle as part of a flow load? [Consistency, FR-024, FR-039]
- [ ] CHK008 Is failure behavior defined for oversized artifacts, a stalled subprocess and synchronous evaluation where cost controls are deferred? [Gap, FR-022, FR-024, FR-028, FR-040; S4]
- [ ] CHK009 Are there rules for keeping editor diagnostics actionable without publishing raw source, activation values or compiler stderr? [Gap, FR-026, FR-029, FR-040; S5]
- [ ] CHK010 Is the compiler required to publish complete bundle output without overwriting a source or sealed artifact, even during concurrent updates? [Integrity, FR-020, FR-040, FR-041; S2]

## Notes

Flow gates guide the workflow; they do not authorize a caller. The checklist concerns local file and process boundaries and the integrity of results.
