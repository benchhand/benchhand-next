<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# Observability checklist: Tool contract and middleware

**Purpose**: Review audit, provenance and telemetry requirements, including their limits.

**Created**: 2026-11-28

**Feature**: [Specification](../spec.md) and [plan](../plan.md)

`[x]` means the reviewer found the requirement satisfactory. An unchecked item failed this review. Neither mark says whether the feature works.

## Audit

- [x] CHK001 - Are the audit fields, storage zones and role in decision-making specified? [Completeness: FR-043, FR-045, FR-046] **Pass:** The spec names the fields, gives locations for calls with and without a project, and forbids the workflow from using the audit as a decision input.
- [x] CHK002 - Does the plan say which status the audit records and what the caller sees if a write succeeds but the audit append fails? [Coverage: FR-034, FR-037, FR-043] **Pass:** Commit records the status after output validation. An append failure adds a warning without replacing the tool's successful status or payload.
- [ ] CHK003 - Do the requirements define whether gaps or edits in the audit history are detectable? [Clarity: FR-043, FR-045] **Fail:** The spec promises one line per call and allows deletion, but the plan specifies neither a tamper-evidence mechanism nor an explicit best-effort guarantee for retained entries.
- [ ] CHK004 - Is the bound on audit storage measurable for a long-running process? [Measurability: FR-047] **Fail:** The plan defines age pruning at startup but no size bound or pruning cadence after startup.

## Provenance and telemetry

- [x] CHK005 - Do the provenance requirements identify stamp fields and distinguish them from per-call metadata? [Clarity: FR-048 to FR-052] **Pass:** The spec names the tool, contract and input identities, provider metadata and cache marker, and puts time and call ID only in the audit.
- [ ] CHK006 - Are the determinism requirements consistent across cache hits and misses? [Consistency: FR-049, FR-050, FR-053; SC-005] **Fail:** Otherwise identical calls must produce equal stamps, but a cache hit must change the stamp's `cached` field.
- [x] CHK007 - Are the Phase 2 telemetry behavior and later owner explicit? [Dependency: FR-030, FR-054, FR-055] **Pass:** Phase 2 is a pass-through. The MCP server spec owns export, and telemetry cannot alter the envelope.
- [ ] CHK008 - Are the audit and provenance requirements defined for input that cannot be represented in canonical JSON? [Exception coverage: FR-034, FR-043, FR-048, FR-049] **Fail:** The spec requires an arguments digest on refused calls but does not define how the audit records a call with no canonical digest.

## Notes

The [security review](../security-review.md) covers audit trust, journal growth and sensitive fields.
