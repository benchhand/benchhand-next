<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# API and contract checklist: Record validation and evidence

**Purpose**: Check the requirements for published contracts and tool behavior.
**Created**: 2026-11-28
**Feature**: [Record validation and evidence](../spec.md)

Checked means the written requirement passes. Unchecked means it fails this review. Re-marked at analyze, 2026-11-28: each item cites the FR that covers it, or gives its reason and the phase that defers it.

## Contracts and tool boundaries

- [x] CHK001 Do the requirements place the tool inputs and payloads in TypeSpec and reuse the shared finding and envelope? [Completeness, FR-025, FR-028; plan Tools and data-model Phase 3 tool contracts] **Pass:** FR-028 and FR-025; the plan's Tools table and data-model's Phase 3 tool contracts put the inputs and payloads in `contracts/validation/tools.tsp`, with `Common.Finding` and the envelope reused.
- [x] CHK002 Do the requirements distinguish record rules from the middleware's tool validation, policy, audit, provenance, cache and telemetry? [Consistency, FR-028] **Pass:** FR-028 leaves validation, policy, audit, provenance, cache and telemetry to spec 011, and FR-045 has the tools report inputs without writing audit or provenance.
- [x] CHK003 Do all three tools declare read access and no stage-gate class beyond `none`? [Consistency, FR-028; plan Tools] **Pass:** FR-028 and the plan's Tools table: all three are `read`, class `none`.
- [x] CHK004 Are all descriptor fields specified, including a title and description for each tool? [Completeness, FR-028; C2] **Pass:** FR-044 and the plan's Tools table give each tool's name, title, description, access, class, mode, key, phase, flag and annotations; FR-028 settles the names (007-Q4).
- [x] CHK005 Is `evidence.assess`'s switch to a job specified, with the same version and result semantics as a synchronous call? [Measurability, FR-028; C2] **Pass:** FR-044: the version resolves once before the path choice, the manifest-only preflight (200 packets or 256 MiB) chooses `pending`, and the job passes the chain with the tool's own descriptor and the chain's finaliser (011 FR-023, FR-062).
- [x] CHK006 Does the contract version in the requirements match the version that accepts the narrowed `waived` rows? [Consistency, FR-005, FR-031; settled ledger 007-Q3, pending analyze] **Pass:** FR-005, FR-031 and SC-005 say `record/verification-row` 2.0.0 with a migration note (lead 007-Q3).

## Results and recovery

- [x] CHK007 Is the finding's stable code, severity, path and field pointer specified? [Completeness, FR-025] **Pass:** FR-025.
- [x] CHK008 Is producer order distinguished from the envelope builder's order, and is a known source line required? [Consistency, FR-025, FR-026; settled ledger 007-M1 and 007-Q5, pending analyze] **Pass:** FR-025 keeps the producer's order and leaves the first actionable finding to 008 FR-008 (007-M1); FR-038 gives record YAML errors their `line` (007-Q5).
- [x] CHK009 Does each evidence tool specify which findings suppress its normal payload and what it returns if no unique sealed version can be selected? [Scenario coverage, FR-028, FR-037; C2] **Pass:** FR-044 lists each refusal, its status, finding and next action, with no digest. That includes the digest refusal's next action, fix the named findings, and the job path's `evidence.inputs_unresolved` (analyze check C2, S1). Data-model's refusal table repeats them, and a label collision is spec 003's finding (FR-037). `bhn-f9nh` asserts each next action.
- [x] CHK010 Does the plan name all classes of inputs the tool must report to the chain, including the flow and files in the digest inventory? [Completeness, FR-014, FR-028, FR-034; S1] **Pass:** FR-045 names the record documents, the loaded flow, the scope table under the `package` root, the ledger, packet manifests and payloads, and each file hashed into the digest inventory. On the job path every input is reported before the start (FR-044, FR-045; 011 FR-062; analyze check S1), and `bhn-w38s` tests the completed job's stamp against the files the job opened.
