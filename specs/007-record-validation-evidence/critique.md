<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# Critique: Record validation and evidence

**Date:** 2026-11-28  
**Feature:** [Specification](spec.md) · [Plan](plan.md)  
**Verdict:** Proceed with updates. This is a plan-level review. No task beads exist under the implement step yet.

## Executive summary

The strongest parts of the plan move errors to record editing instead of letting them surface at build or release. Keeping the library work in Phase 2 and the tools in Phase 3 is appropriate. Before the plan can drive tasks, define how partial records are judged and how the Phase 3 tools select a version and return a result. Those gaps affect whether a user can advance the flow and whether an assessment tells them what to fix.

## Findings

| ID | Lens | Severity | Location | Problem | Fix |
| --- | --- | --- | --- | --- | --- |
| C1 | Both | Medium | [spec.md:251](spec.md#completeness), [plan.md:230-231](plan.md#build-order-and-phases), [research.md:168-176](research.md#r9-stage-documents-from-the-flow-fr-014) | B5 can land while B6 still reports missing documents at every stage. FR-016 and FR-017 do not say what a missing or unreadable assembly, BOM or placement inventory means. Treating a missing inventory as empty can mark every part unused; treating a missing BOM as empty can report every placed part missing. The B6 swap also tells validate to read the loader's flow without defining what passes the stage outputs into standalone validation. | Name the loaded stage-output input to validate and have both the flow consumer and `record.validate` supply it without asking an engine evaluation to validate itself. Define which completeness predicates run on partial records and which skip because their prerequisite already has a finding. Keep the fallback out of acceptance for the shipped flow until the existing B6 swap lands. Test a `specify` record without layout output and a `layout` record with missing versus unreadable output. |
| C2 | Both | Medium | [plan.md:203-215](plan.md#tools-phase-3), [plan.md:237](plan.md#build-order-and-phases), [data-model.md:99-111](data-model.md#phase-3-tool-contracts-new) | B12 leaves titles and per-tool descriptions to implementation. It waits only on 007 B1 to B3, the 011 descriptor contract and server registration, although its own acceptance needs the chain and the finished library and job seams. The evidence tools default to the latest seal but do not define what to return when no seal exists, a label collides, or assessment cannot form a digest. `sync-or-job` also lacks a preflight criterion or a rule for when the default version is resolved. | Give each descriptor its title and description. In B12 separate descriptor and offline chain acceptance from server registration; depend on the relevant library blocks, the 011 chain/finaliser and the 004 job interface. Specify the envelope outcome and next action for each failed version selection or digest. Document the estimate that chooses `pending` before work starts and select one version for either execution path. Test both paths and the refusal cases. |
| C3 | Product | Medium | [spec.md:231](spec.md#the-verification-matrix), [research.md:86-94](research.md#r4-reading-the-verification-matrix-by-header-name-fr-001-to-fr-003) | FR-003 promises not to drop rows and research R4 suppresses repeated missing-column violations. Neither says which fields remain trustworthy when a header is duplicated or a row has a different field count, or whether a partial row can count toward coverage or a verified result. | In FR-003 and B3, distinguish preserving row diagnostics from accepting a row as contract-valid. Specify what happens to duplicate names and short or long rows, which checks can still use unambiguous fields, and which dependent judgments must stop. Add acceptance cases for each header or row-width fault. |
| C4 | Engineering | Low | [spec.md:258-266](spec.md#design-rules), [spec.md:310](spec.md#key-entities), [data-model.md:186](data-model.md#design-rules-fr-019-to-fr-023) | The drive-train entity says it starts at a revolute declared `transmitted`; the data model and user story also start the walk at an undeclared revolute. The oracle at `test_design_rules.py:127` reports downstream undeclared joints in the same run. | Make the entity and FR-019 agree with the oracle: `none` excludes a revolute; `transmitted` and undeclared both seed the walk, with an undeclared finding on the seed. Put the graph walk and the retention rules in separate tasks within B7. |
| C5 | Engineering | Low | [plan.md:271-272](plan.md#build-order-and-phases), [spec.md:325](spec.md#measurable-outcomes) | SC-004 promises a named diagnostic for malformed input to every new rule, but the plan asks for one malformed case per block. One case in B3, B7 or B8 can leave the other rule families untested. | Assign B3, B7 and B8 explicit acceptance cases for each failure class they own. Identify common failures that the record reader reports once so those cases exercise the reader rather than demand duplicate findings from each rule. |

## Coverage and cross-spec checks

### Requirement homes

| Block | Requirements |
| --- | --- |
| B1 | FR-032 and FR-033 |
| B2 | FR-005 and FR-031 |
| B3 | FR-001 to FR-004 and FR-006 to FR-008 |
| B4 | FR-010 to FR-013 |
| B5 | FR-016 to FR-018 |
| B6 | FR-014 and FR-015 |
| B7 to B9 | FR-019 to FR-024 |
| B10 | FR-034 to FR-036 |
| B11 | FR-037 |
| B12 | FR-028 |

FR-009 is a Phase 4 consumer boundary. FR-025 to FR-027 and FR-029 to FR-030 apply across the relevant blocks. Every implementation FR has a block. Task assignment remains unverified.

### Dependencies and alignment

- **Dependencies:** B1 has no reverse dependency on spec 001's gate block. Keep the proposed B5 and B6 swaps tied to their producing features rather than whole specs. B4 and B10 follow spec 003 B9. B9 should cite spec 003 FR-015/B7 for the snapshot reader, not FR-016, which governs labels. The library dependencies do not show a cycle.
- **Phase boundary:** FR-036's Phase 2 criterion is that checker changes alone do not stale a check. Do not require a checker-code stamp in that phase; the provider host's code digest is Phase 4. Keep the B10 test independent of it.
- **[Constitution](../../.specify/memory/constitution.md) and spec 011:** No new record writer, provider execution, copy of a wire shape, or middleware responsibility is proposed. The tool classes and envelope boundary match 011. The plan's tests use synthetic or public fixtures. C2 and the security review identify gaps in descriptor acceptance and the reporting of inputs.
- **Settled ledger items:** Apply `2.0.0` with the migration note and the three catalogue names at analyze. Keep producer order and include known YAML lines. Confirm the rejection of staged results and the Phase 2 checker staleness rule. The stage-output and scope-consumer links remain with their owning specs.

## Cross-lens conclusion

C1 and C3 concern the same user experience: a partial record should not pass on missing facts, and a single bad input should not trigger a cascade of misleading diagnostics. Define that distinction in the requirements, then make the task acceptance cases prove it. Leave the spec and plan edits to analyze.
