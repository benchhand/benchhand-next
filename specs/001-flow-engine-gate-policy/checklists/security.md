<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# Security requirements checklist: Flow engine and gate policy

**Purpose**: Review requirements for safe writes, evidence integrity, and the handling of project- and provider-supplied data.
**Created**: 2026-11-28
**Feature**: [spec.md](../spec.md)

A checked item passes requirements review. An unchecked item fails it. Neither state describes implementation progress.

Re-marked at analyze, 2026-11-28: every item passes and cites the FR that covers it.

## Trust boundaries and data handling

- [x] CHK001 Pass: Does the spec distinguish workflow guidance from a security control and restrict policy writes to the CLI admin operation? [Boundaries, FR-018, FR-030, FR-050]
- [x] CHK002 Pass: Does the spec forbid unattended approval of design freeze and release and require a finding for an `auto` decision on either? [Coverage, FR-027, FR-034, FR-049]
- [x] CHK003 Pass: Are file reads and writes confined to the project or approved package root even in the presence of symlinks? [Gap, FR-007, FR-030, FR-047, FR-062; S2]
- [x] CHK004 Pass: Does the diagnostic contract specify which source, path and approval details must not reach results and logs? [Gap, FR-004, FR-041, FR-042, FR-055, FR-064; S4]
- [x] CHK005 Pass: Are there bounds for parsing, rule evaluation and diagnostics, with a defined outcome when a bound is exceeded? FR-063 bounds the files, the issues per load and the activation lists; a CEL cost budget is deferred with spec 002. [Gap, FR-004, FR-005, FR-045, FR-063; S3]

## Integrity and recovery

- [x] CHK006 Pass: Does the spec require verified rule bundles, byte hashing instead of fingerprint memo use, and refusal when evidence assessment refuses? [Coverage, FR-005, FR-047]
- [x] CHK007 Pass: Are missing bytes and a colliding version label explicit freeze refusals at the storage boundary? [Dependencies, FR-047, FR-065; 003-M1]
- [x] CHK008 Pass: Are failure and recovery outcomes defined for writes that span decisions, policy, stage or the frozen marker? [Recovery, FR-018, FR-030, FR-047, FR-061, SC-012; S1]
- [x] CHK009 Pass: Do the stage and release requirements identify where the mandatory human decision is checked? [Consistency, FR-027, FR-046, FR-057; C1]
