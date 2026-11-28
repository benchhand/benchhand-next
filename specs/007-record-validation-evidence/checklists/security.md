<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# Security checklist: Record validation and evidence

**Purpose**: Check what the requirements trust when reading records and accepting evidence.
**Created**: 2026-11-28
**Feature**: [Record validation and evidence](../spec.md)

Checked means the written requirement passes. Unchecked means it fails this review.

## Files and integrity

- [x] CHK001 Do the requirements exclude paths outside the project, scratch, temporary files and home-directory paths from evidence? [Boundary, FR-013]
- [ ] CHK002 Do the requirements specify regular files, symbolic links and how to apply the location rules before testing existence or reading bytes? [Edge-case coverage, FR-011, FR-013, FR-034; S2]
- [x] CHK003 Do the requirements reject staged checks as evidence and require a sealed path with a manifest hash? [Integrity, FR-034, FR-035]
- [ ] CHK004 Do the requirements tie credited findings to the same verified bytes and version used to form the acceptance digest? [Integrity, FR-034 to FR-036; S2]
- [x] CHK005 Does a version-label collision have a shared finding rather than a separately defined collision rule? [Consistency, FR-037]

## Exposure and limits

- [ ] CHK006 Do the requirements distinguish safe diagnostic text sent to the client from private record content, subprocess diagnostics and host paths? [Privacy, FR-004, FR-010, FR-025, FR-026; S3]
- [ ] CHK007 Does the plan define how to limit record parsing, evidence enumeration, hashing and subprocess work, independently of the MCP argument and result budgets? [Resource limits, FR-026, FR-027, FR-035; S4]
- [ ] CHK008 Does the plan constrain the Git process to the selected project and specify failure behavior when that cannot be guaranteed? [Trust boundary, FR-013, FR-026; S5]
- [x] CHK009 Do the requirements keep test-project data out of fixtures and preserve the public behavioral oracle? [Privacy, FR-030]
