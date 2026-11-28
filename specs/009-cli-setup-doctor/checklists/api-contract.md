<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# API and contract requirements checklist

**Spec:** [CLI, setup and doctor](../spec.md) | **Date:** 2026-11-28 | **Re-marked:** 2026-11-28, at analyze

Pass and fail refer to the written requirements, not test results. Checkboxes are left open for sign-off. Each
item gives its first mark, then the analyze re-mark.

## Contract coverage

- [ ] CHK001 - Are the inputs, payloads and descriptor fields identified for every owned operation? [Completeness, FR-054, FR-056] **Pass.** The descriptor table in the plan fills in the spec's declarations. **Analyze: pass**, FR-054, FR-056; `env.setup` gains `plan_sha256` (FR-067) and the compile payload reuses spec 002's `RuleListCompile` (FR-043).
- [ ] CHK002 - Are read-only command inclusion and argument derivation tied to one contract and access classification? [Consistency, FR-049 to FR-051] **Pass.** A command arrives with its read tool and takes its fields from that tool's contract. **Analyze: pass**, FR-049 to FR-051.
- [ ] CHK003 - Is ownership of external settings and their generated shapes explicit? [Traceability, FR-061, FR-062] **Pass.** The CLI spec owns the file; the composed tables stay with their respective owners. **Analyze: pass**, FR-061, FR-062.
- [ ] CHK004 - Is ownership of validation, provenance and refusal envelopes explicit? [Dependencies, FR-058, FR-059] **Pass.** Spec 011 owns the chain; tool bodies report inputs and calls. **Analyze: pass**, FR-058 (now per operation, with the edge's named roots), FR-059.

## Status, output and parity

- [ ] CHK005 - Does the exit table cover infrastructure errors without extending the envelope? [Conflict, FR-005, FR-006, FR-045] **Fail.** The spec still maps all errors to 1 and requires the result to carry the code. See [C3](../critique.md#c3--exit-mapping-contradicts-the-settled-contract). **Analyze: pass**, FR-006 (the `infra.` row, no exit code field) and FR-045.
- [ ] CHK006 - Is the one-envelope rule explicit for errors before a tool call? [Gap, FR-007, FR-008, FR-047] **Fail.** The spec doesn't distinguish pre-dispatch failures from usage errors and successful dispatch. See [C5](../critique.md#c5--pre-dispatch-json-and-parity-are-underspecified). **Analyze: pass**, FR-064 (the output table), FR-007 (a location without a file or line), FR-047. **Analyze check: partial, now pass**, FR-064 holds for both modes and FR-008 and research R5 defer to it.
- [ ] CHK007 - Does debug parity define comparable fields and job outcomes? [Measurability, FR-046 to FR-048] **Fail.** Per-call metadata varies and a pending handle isn't the agreed result. See [C4](../critique.md#c4--debug-jobs-still-return-an-unusable-pending-handle) and C5. **Analyze: pass**, SC-007 (shared descriptors, per-call metadata left out) and FR-048 (the job's final result).
- [ ] CHK008 - Is each CLI-only operation limited to the `cli` surface's lookup, for both MCP and debug? [Coverage, FR-046, FR-055] **Pass.** Both exclusions are named and spec 011 owns the lookup. **Analyze: pass**, FR-046, FR-047, FR-055; spec 011 FR-064 offers no admin tool on those two surfaces.
