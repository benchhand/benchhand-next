<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek
SPDX-License-Identifier: MPL-2.0
-->
# Security checklist: Jobs

**Purpose**: Review the security requirements at the caller, worker and storage boundaries.  
**Created**: 2026-11-28  
**Feature**: [Jobs](../spec.md)

Reviewer-owned. Pass (`[x]`) means the requirement is clear and complete, not that it is implemented. Fail (`[ ]`) identifies a gap for analyze.

## Authority and inputs

- [x] CHK001 **Pass** — Do the requirements assign seal, freeze and release admission to their own tool and prohibit starting those kinds through `jobs.start`? [FR-048, Completeness]
- [x] CHK002 **Pass** — Do the requirements say which process identity can be signalled and which identity can only be inspected? [FR-014 to FR-016, Clarity]
- [ ] CHK003 **Fail** — Do the registered-kind requirements say who can register a kind and how its arguments are constrained before launch? [FR-045, FR-046, FR-048, Gap]
- [ ] CHK004 **Fail** — Do the persistence and replay requirements identify which argument values and diagnostics must not be written or echoed? [FR-003, FR-006, FR-012, FR-022, Gap]

## Files and resource use

- [ ] CHK005 **Fail** — Do the retrieval requirements define which file is authoritative and what happens when its contents are invalid or have changed? [FR-032, FR-049, Gap]
- [ ] CHK006 **Fail** — Do the cleanup requirements define how scope is preserved if the staging root or a candidate changes during cleanup? [FR-033 to FR-038, Gap]
- [ ] CHK007 **Fail** — Are safety limits and over-limit outcomes specified for job admission, retained metadata, logs and result files? [FR-009, FR-029, FR-032, Gap]
- [ ] CHK008 **Fail** — Does the journal-unavailable requirement give a next action that preserves the retry guarantee of a keyed call? [FR-021, FR-023, FR-025, Coverage]

## Notes

This checklist assesses the written job requirements. Shared middleware and project storage remain with specs 011 and 003.
