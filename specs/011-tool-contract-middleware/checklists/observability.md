<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# Observability checklist: Tool contract and middleware

**Purpose**: Review audit, provenance and telemetry requirements, including their limits.

**Created**: 2026-11-28

**Re-marked**: 2026-11-28, after the verify fix pass (process rule in the cross-spec ledger).

**Feature**: [Specification](../spec.md) and [plan](../plan.md)

`[x]` means the item passes and cites the FR that covers it. An unchecked item fails, with its reason and the phase
that defers it. Neither mark says whether the feature works.

## Audit

- [x] CHK001 - Are the audit fields, storage zones and role in decision-making specified? [Completeness: FR-043, FR-045, FR-046] **Pass (FR-043, FR-045, FR-046):** The spec names the fields, gives locations for calls with and without a project, names the platform's default state folder, and forbids the workflow from using the audit as a decision input.
- [x] CHK002 - Does the plan say which status the audit records and what the caller sees if a write succeeds but the audit append fails? [Coverage: FR-034, FR-037, FR-043] **Pass (FR-034, FR-043, FR-061):** Commit records the status after output validation. An append failure adds a warning without replacing the tool's successful status or payload.
- [x] CHK003 - Do the requirements define whether gaps or edits in the audit history are detectable? [Clarity: FR-043, FR-045] **Pass (FR-068):** The owner's answer is stated: the audit is best-effort local history and isn't tamper-evident. Gaps and edits aren't reliably detectable. A torn line shows as one unreadable line, but a removed or edited line leaves no trace. Private modes, model-written lines, whole lines under concurrent appends, and a finding on a failed append are required.
- [x] CHK004 - Is the bound on audit storage measurable for a long-running process? [Measurability: FR-047] **Pass (FR-047, FR-071; SC-011):** A 64 MiB budget, rotation at 8 MiB or the UTC day, and pruning at start and at each rotation. SC-011 measures it in a long run.

## Provenance and telemetry

- [x] CHK005 - Do the provenance requirements identify stamp fields and distinguish them from per-call metadata? [Clarity: FR-048 to FR-052] **Pass (FR-048 to FR-052):** The spec names the tool, contract and input identities, provider metadata and cache marker, and puts time and call ID only in the audit.
- [x] CHK006 - Are the determinism requirements consistent across cache hits and misses? [Consistency: FR-049, FR-050, FR-053; SC-005] **Pass (FR-050; SC-005):** A hit and a miss of the same call give stamps that differ only in `cached`.
- [x] CHK007 - Are the Phase 2 telemetry behavior and later owner explicit? [Dependency: FR-030, FR-054, FR-055] **Pass (FR-030, FR-054, FR-055, FR-066):** Phase 2 is a pass-through with a field allowlist. The MCP server spec owns export, and telemetry cannot alter the envelope.
- [x] CHK008 - Are the audit and provenance requirements defined for input that cannot be represented in canonical JSON? [Exception coverage: FR-034, FR-043, FR-048, FR-049] **Pass (FR-043, FR-049, FR-067):** Input outside the JSON domain gives `chain.validation.argument_not_json`. A call that dispatch or validation refused has no arguments digest, and its audit entry and stamp leave the field out.

## Notes

The [security review](../security-review.md) covers audit trust, journal growth and sensitive fields.
