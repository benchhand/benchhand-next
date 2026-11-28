<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# API and contract requirements checklist: Flow engine and gate policy

**Purpose**: Review the tool catalogue, contract ownership, and observable results against spec 011.
**Created**: 2026-11-28
**Feature**: [spec.md](../spec.md)

A checked item passes requirements review. An unchecked item fails it. Neither state describes implementation progress.

Re-marked at analyze, 2026-11-28: every item passes and cites the FR that covers it.

## Completeness and ownership

- [x] CHK001 Pass: Are descriptor access, stage-gate class, execution mode, phase, flag, idempotency key and annotations specified? [Completeness, FR-052]
- [x] CHK002 Pass: Do descriptor names and ownership match the catalogue and its owning specs? FR-052 declares `flow.transition`, `policy.get` and `policy.set`, and spec 008 owns `flow.guide`. [Consistency, FR-050, FR-052, FR-053, FR-056; 001-Q2, 001-Q3]
- [x] CHK003 Pass: Does the spec name one TypeSpec source for each input and payload and keep the common envelope in spec 008? [Traceability, FR-037, FR-053]
- [x] CHK004 Pass: Does the spec keep the transition in class `none` and assign the stage-check policy hook to spec 011? [Clarity, FR-043, FR-046, FR-052]
- [x] CHK005 Pass: Does the spec require reporting all consulted files and place policy contributions in the provider portion of the stamp? FR-054 names each record file, the policy file, the packaged flow definition and rules bundles, and the contributions, and requires the stamp from spec 011's provenance step; `bhn-3ki5` and `bhn-gxp0` test it. [Coverage, FR-047, FR-054; 001-M10; analyze check T10]

## Results and diagnostics

- [x] CHK006 Pass: Does the spec define the status, reason, first next action and unchanged stage for an out-of-order refusal? [Exception flow, FR-010, FR-039]
- [x] CHK007 Pass: Do the diagnostic requirements distinguish parse failure from independent issues in a parseable file? [Measurability, FR-003, FR-004, FR-042, SC-003; C5]
- [x] CHK008 Pass: Are middleware and finding-order ownership explicit? Does the spec define audit as write-only for the engine? [Boundaries, FR-041, FR-042, FR-055]
- [x] CHK009 Pass: Is the phase and owner of each tool's binding distinguished from the downstream work that registers or calls it? FR-052 puts the bindings in this spec's Phase 3, with spec 009's commands and spec 24's registration downstream. [Dependencies, FR-050, FR-052, FR-053; C3]
