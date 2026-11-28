<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# API and contract checklist: Record validation and evidence

**Purpose**: Check the requirements for published contracts and tool behavior.
**Created**: 2026-11-28
**Feature**: [Record validation and evidence](../spec.md)

Checked means the written requirement passes. Unchecked means it fails this review.

## Contracts and tool boundaries

- [x] CHK001 Do the requirements place the tool inputs and payloads in TypeSpec and reuse the shared finding and envelope? [Completeness, FR-025, FR-028; plan Tools and data-model Phase 3 tool contracts]
- [x] CHK002 Do the requirements distinguish record rules from the middleware's tool validation, policy, audit, provenance, cache and telemetry? [Consistency, FR-028]
- [x] CHK003 Do all three tools declare read access and no stage-gate class beyond `none`? [Consistency, FR-028; plan Tools]
- [ ] CHK004 Are all descriptor fields specified, including a title and description for each tool? [Completeness, FR-028; C2]
- [ ] CHK005 Is `evidence.assess`'s switch to a job specified, with the same version and result semantics as a synchronous call? [Measurability, FR-028; C2]
- [ ] CHK006 Does the contract version in the requirements match the version that accepts the narrowed `waived` rows? [Consistency, FR-005, FR-031; settled ledger 007-Q3, pending analyze]

## Results and recovery

- [x] CHK007 Is the finding's stable code, severity, path and field pointer specified? [Completeness, FR-025]
- [ ] CHK008 Is producer order distinguished from the envelope builder's order, and is a known source line required? [Consistency, FR-025, FR-026; settled ledger 007-M1 and 007-Q5, pending analyze]
- [ ] CHK009 Does each evidence tool specify which findings suppress its normal payload and what it returns if no unique sealed version can be selected? [Scenario coverage, FR-028, FR-037; C2]
- [ ] CHK010 Does the plan name all classes of inputs the tool must report to the chain, including the flow and files in the digest inventory? [Completeness, FR-014, FR-028, FR-034; S1]
