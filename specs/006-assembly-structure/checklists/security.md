<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# Security requirements checklist: Assembly structure and steps

**Purpose**: Review requirements at the record, CAD provider, viewer and release boundaries.
**Created**: 2026-11-28
**Scope**: [Specification](../spec.md) and [plan](../plan.md)

`[x]` means the reviewer passed the requirement's wording. `[ ]` means it failed. Neither marks implementation progress.

## Integrity and trust

- [x] CHK001 — Does the spec explicitly forbid releasing the scene and limit the product export to shipping roles? [Completeness, FR-035, FR-048]
- [ ] CHK002 — Does the release refusal cover unexpected or missing contents and bind acceptance to the exact sealed bytes being published? [Gap, FR-034, FR-035, FR-049, FR-050; S1]
- [x] CHK003 — Does the spec require a finding for unknown or cyclic subassembly links? [Exception coverage, FR-011]
- [ ] CHK004 — Are resource limits and a refusal defined for otherwise valid but oversized assembly graphs? [Gap, FR-011, FR-018, FR-023, FR-052; S2]
- [x] CHK005 — Are instructions excluded from engineering checks? [Trust boundary, FR-027]
- [ ] CHK006 — Do downstream requirements keep authored text inert across documents, views and findings, and exclude sensitive text from shared logs? [Gap, FR-027, FR-040, FR-043; S3]

## Paths and dependencies

- [ ] CHK007 — Is the containment boundary for legacy record paths explicit, including symlinks and no writes to sealed originals? [Gap, FR-031 to FR-033; S4]
- [ ] CHK008 — Do the port requirements pin every post-pin oracle to immutable source and limit imports to reviewed case data? [Traceability, FR-009, FR-014, FR-023, FR-025, FR-049; S5]

## Notes

The reviewer owns these markers. Analyze addresses findings; implementation does not change the markers.
