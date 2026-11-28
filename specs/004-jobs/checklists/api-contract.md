<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek
SPDX-License-Identifier: MPL-2.0
-->
# API and contract checklist: Jobs

**Purpose**: Review the written tool and journal contracts.
**Created**: 2026-11-28
**Feature**: [Jobs](../spec.md)

Reviewer-owned. Pass (`[x]`) means the requirement is clear and complete, not that it is implemented. Fail (`[ ]`) identifies a gap for analyze.

## Contracts and ownership

- [x] CHK001 **Pass**: Does the job contract require a version bump and migration note for the shape changes? [FR-043, Completeness]
- [x] CHK002 **Pass** (analyze 2026-11-28: FR-046 assigns the descriptors to this spec, the model, chain and finalisation to spec 011, and registration to spec 24; plan Contracts agrees (C8); fix pass 2: A-1 now says this spec declares the four descriptors and spec 011 builds the model): Do the spec and plan agree on who owns the four tool descriptors and who owns the descriptor model? [FR-046, Consistency]
- [x] CHK003 **Pass**: Do the tool definitions name input and payload contracts, access, stage class, execution mode, phase, flag and annotations? [FR-046 to FR-049, Completeness]
- [x] CHK004 **Pass**: Are the optional key field, accepted form and response to invalid keys specified? [FR-019, FR-026, Clarity]
- [x] CHK005 **Pass**: Do the digest requirements name the shared algorithm and exclude the key from the inputs to that algorithm? [FR-020, Consistency]

## Outcomes

- [x] CHK006 **Pass**: Do the requirements distinguish unknown IDs and cancellation of jobs owned by another live server from successful cancellation? [FR-017, FR-047, Coverage]
- [x] CHK007 **Pass** (analyze 2026-11-28: FR-049 and data-model.md `StartOutcome`: `Replayed` carries the status; `pending` for queued or running, `ok` with a `jobs.result` next action for succeeded (C4); fix pass 2: the keyed-start diagram in data-model.md shows the same split): Do the replay requirements define an envelope outcome for both a running job and an already-succeeded job? [FR-021, FR-044, FR-046, Gap]
- [x] CHK008 **Pass** (analyze 2026-11-28: FR-049 serves a failed job's kept result; FR-051 gives `jobs.result_changed` for an invalid file and FR-032 `jobs.result_missing` for a gone one (C4, S1)): Do the result requirements distinguish a failed job's finalised envelope from a missing or invalid result file? [FR-032, FR-049, Consistency]
- [x] CHK009 **Pass** (analyze 2026-11-28: FR-032: a fresh key for a repeatable kind, otherwise the start's recovery action (C3)): Does the result recovery requirement specify a re-run action that remains useful when the successful job still holds its key? [FR-021, FR-032, Coverage]
- [x] CHK010 **Pass** (analyze 2026-11-28: FR-049 separates the `jobs.result` call's own chain pass from the kept result; SC-011 and FR-059 compare RFC 8785 sha256 (spec 011 A4, plan M12)): Do the requirements distinguish the retrieval call's middleware from the unchanged inner result and give one observable equality criterion? [FR-049, SC-011, Consistency]

## Notes

The checklist covers author-facing requirements before implementation. Analyze owns amendments; this review does not amend the source requirements.
