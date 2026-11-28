<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek
SPDX-License-Identifier: MPL-2.0
-->
# Job lifecycle checklist: Jobs

**Purpose**: Review job state, retry, restart and staging requirements.
**Created**: 2026-11-28
**Feature**: [Jobs](../spec.md)

Reviewer-owned. Pass (`[x]`) means the requirement is clear and complete, not that it is implemented. Fail (`[ ]`) identifies a gap for analyze.

## Live state and recovery

- [x] CHK001 **Pass**: Is a caller disconnect distinguished from a server exit, with the required job lifetime defined for each? [FR-001, FR-029 to FR-031, Clarity]
- [x] CHK002 **Pass**: Are interruption, a reused process ID and unverifiable ownership distinguished? [FR-011, FR-013 to FR-018, Coverage]
- [x] CHK003 **Pass** (analyze 2026-11-28: SC-001 is qualified by availability and retention, SC-007 is split into unkeyed continuity, keyed refusal and a fresh start after rebuild; FR-025 unchanged (C6)): Do journal-unavailable requirements agree with the acceptance criteria about keyed starts and missing rows? [FR-003, FR-004, FR-007, FR-025, SC-001, SC-007, Consistency]
- [x] CHK004 **Pass** (analyze 2026-11-28: FR-007 and research R14 separate transient failures, which queue the write, from durable ones (C5)): Does the plan define when a failed final write may retry rather than permanently disabling the journal? [FR-007, FR-008, Consistency]
- [x] CHK005 **Pass** (analyze 2026-11-28: FR-024 and FR-050 as amended by the lead's re-check ruling: the worker spawns only after its commit is confirmed; a failed or ambiguous commit spawns nothing and answers `jobs.start_undetermined`, and a retry spawns a confirmed row once; a launch failure after the commit writes `jobs.launch_failed` (C2)): Are the outcomes of a failed launch and a failed journal commit distinguished, including what a second server may do? [FR-004, FR-023, FR-024, Coverage]
- [x] CHK006 **Pass** (analyze 2026-11-28: FR-028 keeps the request key in the old entry and moves only the claim; data-model.md row rules (C1); fix pass 2: FR-028 and the diagram fix the order, the old claim cleared before the new row takes it, and the old kept result stays retrievable): Does the plan preserve the prior job's status when its key moves to a fresh run? [FR-018, FR-023, FR-028, Consistency]

## Staging and checkpoints

- [x] CHK007 **Pass**: Do the staging requirements distinguish complete builds and live jobs from folders whose ownership is unknown? [FR-033 to FR-036, Coverage]
- [x] CHK008 **Pass** (analyze 2026-11-28: FR-033, FR-035, FR-037, FR-038 and SC-006 use spec 003's `.benchhand/staging/<jobId>/` and `build.json`, and limit removal to known-gone owners (C9, ledger 003-M5)): Do the spec and plan agree on the staging folder name, complete mark and which folders cleanup can remove? [FR-033 to FR-038, SC-006, Consistency]
- [x] CHK009 **Pass**: Do checkpoint requirements define reuse, invalidation, missing checkpoints and the resumed count? [FR-039 to FR-042, Coverage]
- [x] CHK010 **Pass**: Does the plan identify the Phase 2 checkpoint stand-in and the Phase 4 owner and swap point? [FR-039, Dependencies]

## Notes

The checklist covers requirements before implementation. The acceptance criteria should preserve the difference between a job that ended and a job whose state cannot be established.
