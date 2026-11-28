<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# API and contract checklist: CEL rules pipeline

- **Purpose**: Check contract ownership, compile boundaries and reporting requirements.
- **Created**: 2026-11-28
- **Feature**: [Specification](../spec.md)

These marks record the reviewer's assessment of the requirements, not implementation. Checked means pass; unchecked means fail.

## Contract and ownership

- [x] CHK001 Is there one generated contract source for each new shape? [Completeness, FR-006, FR-011, FR-043]
- [x] CHK002 Do the requirements assign compile behavior to 002, the CLI surface to 009 and middleware to 011? [Ownership, FR-022, FR-026, FR-041]
- [x] CHK003 Is each rule-list kind assigned an exact output type, with an independent type rule for explanations? [Clarity, FR-018, FR-019]
- [ ] CHK004 Does each origin have a bundle location consistent with the storage decision and read-tool access? [Consistency, FR-013, FR-020, FR-039 to FR-041; C1]
- [ ] CHK005 Does the spec define the activation validation target for every scope without duplicating record validation? [Completeness, FR-001, FR-027; C3]

## Reporting and failure

- [x] CHK006 Are expression checking and bundle evaluation separate, with an output type and locations returned by the check? [Clarity, FR-025, FR-026]
- [x] CHK007 Does a failed project compile stop the load without using an older bundle? [Recovery, FR-040]
- [ ] CHK008 Do the requirements say what to report when existing bundle metadata or its compiled expression cannot be decoded? [Gap, FR-024, FR-025, FR-039, FR-040; S1]
- [ ] CHK009 Does the load report specify how to hand off package files and providers for 011 provenance? [Gap, FR-024, FR-039, FR-040; C7]
- [ ] CHK010 Do the bundle identity and its acceptance scenarios agree on whether a source-only edit changes that identity? [Consistency, FR-012, FR-024; C9]

## Notes

The compile report reuses `RuleListCompile`; this checklist is separate from `requirements.md`.
