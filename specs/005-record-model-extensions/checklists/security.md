<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek
SPDX-License-Identifier: MPL-2.0
-->

# Security checklist: Record model extensions

**Purpose**: Review safety and integrity requirements at file, tool and provider boundaries.  
**Created**: 2026-11-28  
**Feature**: [Spec 005](../spec.md)

The reviewer marks `[x]` for pass and `[ ]` for fail. A pass is about the requirement, not the implementation.

## Integrity and recovery

- [x] CHK001 — Pass. Does the contract require an explicit version for a hash, make the hash optional, and define the outcome when two hashes differ? (FR-027 to FR-029)
- [ ] CHK002 — Fail. Do the requirements distinguish an unavailable manifest from failed integrity verification and prevent present but unverified hashes from satisfying an approval? (FR-028 to FR-030; [S1](../security-review.md#s1--unverified-manifest-hashes-have-no-enforced-approval-effect))
- [x] CHK003 — Pass. Are duplicate decision IDs and a failed multi-file write specified as no-change cases? (FR-005, FR-006)
- [ ] CHK004 — Fail. Does the atomicity promise state what readers see during a write or after interruption, and how a competing write is treated? (FR-005 to FR-007; [S2](../security-review.md#s2--profile-rollback-does-not-cover-interruption-or-races))

## Trust boundaries and resource limits

- [x] CHK005 — Pass. Are the addon revision and manifest lock digest specified as immutable identifiers rather than moving names? (FR-031, FR-032)
- [ ] CHK006 — Fail. Do the requirements say how file containment holds for symlinks and when each pin is checked before use? (FR-007, FR-014, FR-015, FR-031, FR-032; [S3](../security-review.md#s3--project-file-access-has-no-explicit-containment-rule), [S4](../security-review.md#s4--the-freecad-install-handoff-does-not-define-what-may-run))
- [ ] CHK007 — Fail. Do the requirements say which submitted values and third-party references may appear in profile findings or other downstream outputs? (FR-002, FR-009, FR-011, FR-018, FR-031, FR-047; [S5](../security-review.md#s5--reference-and-answer-disclosure-is-not-bounded))
- [ ] CHK008 — Fail. Are local parsing and reference-check budgets stated for hostile or oversized records, not just malformed arguments? (FR-007, FR-040, FR-047; [S6](../security-review.md#s6--local-record-parsing-and-reference-work-have-no-budget))
