<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# Plan critique: CLI, setup and doctor

**Verdict: Proceed with updates.** The launcher, diagnostics and generated read-only adapters address the prototype's fragmented command surface without adding a second workflow interface. The build order, result semantics and contract gaps below are not ready to turn into implementation tasks.

**Scope:** Plan-level review of the 63 FRs, phase and block map, constitution, spec 011 and the cross-spec ledger. Task-level coverage and edges await the tasks step. The critique prompt's prerequisite helper is absent; the shared Spec Kit check resolved the feature. Findings use the designated report path.

## Product and engineering findings

### C1: The build graph turns later swaps into prerequisites

**High, engineering.** [Plan:262](plan.md#build-order-and-phases), [plan:268](plan.md#build-order-and-phases), [design plan:571](../../docs/design-plan.md#steps-phased). B1 lists spec 011 B3's audit contract as a wait, while spec 011 B3 waits on the config loader. B1 also lists spec 010's Phase 3 settings as a Phase 2 wait. B7 lists the distribution wheel as a wait even though the same row gives a repository-build fallback. If converted to hard dependencies, these rows can block the config loader and Phase 3 CLI. Dropping the wheel edge does not remove the Phase 3 built-wheel smoke test.

**Fix:** Make the base loader and config contract a Phase 2 task with no downstream consumer dependency. Put each composed table in its own add/swap task, depending only on the sibling contract leaf; list the 011 audit contract and retention wiring separately. Keep the 010 provider table's agreed Phase 3 insertion. Separate B7's repo-backed acceptance from the distribution-owned Phase 3 wheel and smoke-test handoff. Use feature/leaf links per the existing ledger, not epic-wide hard edges.

### C2: The doctor fold and FreeCAD status disagree

**High, both lenses.** [Spec:383](spec.md#functional-requirements), [spec:401](spec.md#functional-requirements), [data model:73](data-model.md#doctor-input-and-report). FR-022 allows pass only when each required check passes or skips, yet doesn't say where a required warning lands. The data model's fallback gives pass even for an optional unknown, and the quickstart assumes the unbuilt FreeCAD check makes the report unknown. The plan still treats missing FreeCAD as an open question and prefers failure, contrary to the settled ledger. The constitution says an aggregate of passes and unassessed checks must report `not_assessed`; the current envelope spells its unassessed verdict `unknown`.

**Fix:** Apply ledger 009-Q4 across FR-028, the check table, user scenarios, quickstart and Phase 4 ported cases: no supported FreeCAD after a declined or failed download should warn without failing doctor and should name `benchhand setup` as the retry. Distinguish this from an unsupported result and an unbuilt probe. State which checks participate in the readiness verdict and how required warnings, optional unknowns and all-skipped sets behave. Do not count an unknown participating check as pass. Use the shared `unknown` verdict for an unassessed aggregate and test the fold explicitly.

### C3: Exit mapping contradicts the settled contract

**Medium, both lenses.** [Spec:289](spec.md#functional-requirements), [spec:452](spec.md#functional-requirements), [research:75](research.md#r4-exit-codes). FR-006 maps every `error` to 1 and asks the envelope to carry the code. FR-045 needs exit 2 for a missing or mismatched compiler. Provider start failures have the same ambiguity. The research has the `infra.` rule but does not settle how provider codes reach it.

**Fix:** Apply ledger 009-Q1/Q2 and 010-M4: no new envelope field; an `error` whose first finding is under `infra.` exits 2. Agree the mapping at spec 010's report boundary without copying a second code list into the renderer. Add cases for the two celcheck codes, provider infrastructure failures and a normal tool error.

### C4: Debug jobs still return an unusable pending handle

**Medium, both lenses.** [Spec:262](spec.md#edge-cases), [research:221](research.md#r10-debug-call), [plan:269](plan.md#build-order-and-phases). The edge case and research still return `pending` even though the job is owned by the exiting CLI process. The settled ledger requires the final result.

**Fix:** Apply ledger 009-Q3 in FR-046 through FR-048, R10 and B8. Have B8 wait on spec 004's terminal-result interface, keep any pending progress off stdout, and test a completed and an interrupted job. Define parity for a job as MCP's initial call followed by retrieval of the final result, rather than comparing the CLI's final envelope to `pending`.

### C5: Pre-dispatch JSON and parity are underspecified

**Medium, both lenses.** [Spec:298](spec.md#functional-requirements), [spec:600](spec.md#measurable-outcomes), [research:83](research.md#r4-exit-codes). FR-008 promises a JSON envelope, but a corrupt registry gets only a stderr finding and FR-047 doesn't say which stream carries unknown-tool output. FR-007 demands a file and line even for unreadable files and inline arguments. SC-007 asks every Phase 3 tool for identical envelopes, although debug cannot see admin tools and per-call provenance and timing can differ.

**Fix:** Give B2 and B8 an output table for usage, pre-dispatch infrastructure, parse errors, dispatch refusals and tool results. Define the diagnostic location when no file or line exists. Set parity over shared descriptors and normalized per-call metadata; compare outcomes, findings and payload rather than audit IDs, timestamps and elapsed times.

### C6: Setup no-change and audit requirements conflict

**Medium, both lenses.** [Spec:411](spec.md#functional-requirements), [research:168](research.md#r8-setup-and-consent), [quickstart:76](quickstart.md#5-setup-and-consent-b5). Two chained calls can both write audit entries when setup has no consent. The quickstart promises no write. The refusal points to the inaccessible `env.setup` descriptor and arguments, not the CLI command the user can run. SC-012 also promises an entry on every admin run, even though spec 011 defines a best-effort append per chain call, not per CLI invocation.

**Fix:** State that dry run, decline and refusal forbid setup effects but allow chain auditing. Give the noninteractive refusal a user-facing CLI retry. Test one append per chained call when the log is writable and spec 011's finding when it is not; don't require calls for CLI help or usage errors.

### C7: Provenance coverage stops at the tool body

**Medium, engineering.** [Spec:518](spec.md#functional-requirements), [research:116](research.md#r6-benchhandtoml), [data model:174](data-model.md#runtime-entities-which-have-no-contract). The edge loads config before calling the chain. Neither the edge-to-chain handoff nor the warm operation's files and provider calls are in the provenance list. Spec 011 has since defined named roots and safe input paths, but the plan still treats them as missing.

**Fix:** Give B1/B2 and B11 tasks to hand the actual config sources and provider reports to spec 011's chain. List what each registered operation reads, including profile and manifests where used, and test project and no-project calls. Update M2's status; do not add a second stamper.

### C8: Task ownership is missing or ambiguous

**Medium, engineering.** [Plan:264](plan.md#build-order-and-phases), [plan:284](plan.md#build-order-and-phases), [plan:296](plan.md#build-order-and-phases), [spec:491](spec.md#functional-requirements). B3 and B11 both own the warm contract. B4/B8 name the MCP owner, but B2's launcher and B9's adapters lack an explicit binding handoff and parity-test owner. B12 bundles the mount, collision behavior, provider checks, browser and FreeCAD setup across independent owners; a late FreeCAD delivery could block unrelated diagnostics. FR-053 calls the colliding word a subcommand and assigns it to spec 010. FR-037's Debian install step has no execution home after B5's plan-only stub.

**Fix:** Add an FR-to-block table before task generation. Put the warm descriptor in B11 only. Pin a spec 24 launcher/binding handoff and phase the B4/B8 parity tasks on that contract. Split B12 by external owner with one swap per check or setup source, including a named handoff for executing the Debian install step. Apply ledger 009-M4 and assign the provider-name collision and doctor finding to 009's mount work. Keep the existing flagd documentation bead in B10.

### C9: The configuration and compile requirements drift from their contracts

**Medium, engineering.** [Spec:549](spec.md#functional-requirements), [research:119](research.md#r6-benchhandtoml), [data model:149](data-model.md#rules-compile). Validating only the merged config can hide a malformed user setting when a valid project value overrides it. FR-063 applies to each file. The compile payload also still defines its own bundle row after spec 002 defined `Cel.Bundle.RuleListCompile`.

**Fix:** In B1, validate each present source as a partial config before merging and taking defaults; test a masked invalid value. Record ledger 004-M8 as applied (FR-062 already includes `JobSettings`). In B3/B7, apply ledger 002-M7: refer to the shared compile report with reason `requested`, and align FR-056 and US6 with one bundle per list.

## Review boundary

The four descriptors have the required fields, class `none`, and TypeSpec sources. The plan preserves CLI-only admin, delegates gate rules and does not reimplement the chain. The unresolved constitution V issue is C2. C1 and C8 determine whether independent phase work can land without creating blocked task chains; C3 to C7 concern results observable at the CLI boundary. Security risks are in the separate [security review](security-review.md).
