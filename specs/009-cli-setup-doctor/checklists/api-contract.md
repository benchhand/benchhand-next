<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# API and contract requirements checklist

**Spec:** [CLI, setup and doctor](../spec.md) | **Date:** 2026-11-28

Pass and fail refer to the written requirements, not test results. Checkboxes are left open for sign-off.

## Contract coverage

- [ ] CHK001 - Are the inputs, payloads and descriptor fields identified for every owned operation? [Completeness, FR-054, FR-056] **Pass.** The descriptor table in the plan fills in the spec's declarations.
- [ ] CHK002 - Are read-only command inclusion and argument derivation tied to one contract and access classification? [Consistency, FR-049 to FR-051] **Pass.** A command arrives with its read tool and takes its fields from that tool's contract.
- [ ] CHK003 - Is ownership of external settings and their generated shapes explicit? [Traceability, FR-061, FR-062] **Pass.** The CLI spec owns the file; the composed tables stay with their respective owners.
- [ ] CHK004 - Is ownership of validation, provenance and refusal envelopes explicit? [Dependencies, FR-058, FR-059] **Pass.** Spec 011 owns the chain; tool bodies report inputs and calls.

## Status, output and parity

- [ ] CHK005 - Does the exit table cover infrastructure errors without extending the envelope? [Conflict, FR-005, FR-006, FR-045] **Fail.** The spec still maps all errors to 1 and requires the result to carry the code. See [C3](../critique.md#c3--exit-mapping-contradicts-the-settled-contract).
- [ ] CHK006 - Is the one-envelope rule explicit for errors before a tool call? [Gap, FR-007, FR-008, FR-047] **Fail.** The spec doesn't distinguish pre-dispatch failures from usage errors and successful dispatch. See [C5](../critique.md#c5--pre-dispatch-json-and-parity-are-underspecified).
- [ ] CHK007 - Does debug parity define comparable fields and job outcomes? [Measurability, FR-046 to FR-048] **Fail.** Per-call metadata varies and a pending handle isn't the agreed result. See [C4](../critique.md#c4--debug-jobs-still-return-an-unusable-pending-handle) and C5.
- [ ] CHK008 - Are CLI-only operations expressly excluded from MCP and debug lookup? [Coverage, FR-046, FR-055] **Pass.** Both exclusions are named and spec 011 owns the lookup.
