<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# Plan critique: CEL rules pipeline

- **Date**: 2026-11-28
- **Verdict**: Proceed with updates at analyze, then review the task graph.

## Product lens

Typed rules and a recoverable project load come before parity and extension upgrades (`spec.md:69-162`, `spec.md:188-264`). Rule authors use the compile command to diagnose and recover failed loads. The main user-facing risks are a shipped flow that cannot load and findings that conflate no-match, an unmet condition and an evaluation failure (C2, C4, C6, C11).

## Engineering lens

All 44 FRs have a home in blocks B1 to B10. B7 ties phase-critical scopes to a future approval model, and B9 ties local conformance to integration swaps. The plan needs leaf task edges for those waits. The TypeSpec source, generated Go types and prototype oracle match principles II, VIII and IX. The plan justifies its Go tool and external conformance fixtures. Spec 011 conformance needs updates for read effects and traceable inputs (C1, C7). The later task review will assess those edges.

## Findings

| ID | Severity | Lens | Artifact | Problem | Fix |
| --- | --- | --- | --- | --- | --- |
| C1 | High | Both | `spec.md:360`, `spec.md:395`, `spec.md:509-519`, `plan.md:412-415` | The spec puts project bundles beside their source, while the plan treats Q1 as open. Read tools could write generated data into the record. | Apply settled 002-Q1: project sources in `design/rules/` and bundles in `.benchhand/rules/`; installed lists keep adjacent bundles. Update the compile interface, contract, quickstart and 001/009 integration tasks. Read loads must leave the record, sealed output and flow state unchanged. |
| C2 | High | Both | `spec.md:482-484`, `spec.md:549-550`, `plan.md:329-336` | Both checkers could agree on rejecting a shipped expression or accepting the wrong slot type, and CI could pass despite a load failure. | Require both checkers to accept each shipped expression with its slot's required type. Cover cases where both reject or accept a wrong type. |
| C3 | Medium | Engineering | `spec.md:434-436`, `spec.md:592`, `research.md:223-232` | FR-027 points to 007 and describes record validation. R13 assumes a single scope root schema but FR-001 permits variables pointing to separate schema nodes. | Apply 002-M4 and 002-M8: cite the Phase 1 record store for record validation; `eval` validates the activation. Define the validation source and the order of validation and projection. Add a multi-variable case with an omitted required field to B2/B3. |
| C4 | Medium | Both | `spec.md:445-452`, `research.md:171-174` | The shared case file does not define what a guard guarantees. A leaf check need not protect an absent ancestor, and Boolean paths need not check presence before a read. | Specify which guard paths establish presence. Require both lints to agree on short-circuit branches, negated guards, optional ancestors and optional navigation with fallback. |
| C5 | Medium | Engineering | `plan.md:269-278`, `plan.md:325-336` | Whole-feature waits could hold the B8 bundle handoff to 001 until the unwritten approvals spec ships its selector model. Local conformance could stall on shipped-flow and merge work. | Keep B1 independent. Make approval scope a B7 swap waiting on spec 16's first contract feature, off the main B8 path. Separate fixture conformance, shipped-flow acceptance and stand-in deletion; link the last two to 001 B3 and B6. |
| C6 | Medium | Both | `spec.md:319-323`, `plan.md:278`, `research.md:272-280` | The part-rule format and units are still open in the text. A false condition has no stated load outcome. | Apply settled 002-Q2: use condition-and-message pairs checked at load on canonical-unit values, with no fifth kind. Link B10 to 005's record and normalization deliverables. Define false and incompatible-dimension outcomes as well as UNKNOWN. |
| C7 | Medium | Engineering | `plan.md:424-427`, `data-model.md:92`; spec 011 `spec.md:559-580`, `spec.md:685-691` | The plan promises all input files then exempts benchhand package data. It does not say how to report the applied provider or pass inputs through after refusal. | Pass actual input and provider references to the calling edge even on refusal. Include installed files using 011's named roots; report applied contributions as providers. Do not stamp or audit in the adapter. |
| C8 | Low | Engineering | `plan.md:341-350`, `quickstart.md:118-124`, `docs/design-plan.md:533-538` | The plan ends at fixture and full-suite checks without the record-copy run or Phase 2 approval artifact. | Add a closing task to run the built integrated loader on a disposable record copy and record redacted evidence in `docs/phases/phase-2.md`. Wait for owner approval before Phase 3 merges. |
| C9 | Low | Engineering | `spec.md:118-119`, `spec.md:355-359`, `spec.md:418-426` | US2 says a source edit changes bundle identity, but the tuple omits the source hash. A nonsemantic edit need not change the compiled expressions. | Assert that any source-byte change makes the old bundle stale. Assert a changed profile digest separately. |
| C10 | Medium | Engineering | `spec.md:332-334`, `spec.md:434-438`, `research.md:148-151` | A schema-valid value can be unrepresentable in the generated protobuf activation, for example a JSON Schema integer outside `int64`. Conversion has no stated outcome. | Define the numeric boundary. Give unrepresentable values a named finding with location, not a crash or silent coercion. Add numeric boundary cases to B3. |
| C11 | Medium | Both | `spec.md:442-443`, `research.md:236-241`, `plan.md:401` | FR-030 calls every dispatch `"unknown"` UNKNOWN, but a provider no-match allows the next list to run. An evaluation failure must not be treated as no-match. | Apply settled 002-M9: preserve each list's finding. Spec 001 distinguishes no-match from an evaluation failure and reports coverage after the merge. Cover both paths in the merge swap. |

## Review boundary

Ledger items 001-M2, 001-M3, 001-M4, 005-M12 and 009-M9 appear in the current spec or plan. C6 covers the remaining parameter-rule detail. The critique prompt exists; its extension prerequisites script does not. The feature prerequisites and bead listing supplied the review scope.
