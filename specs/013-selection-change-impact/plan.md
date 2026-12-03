<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# Implementation Plan: Selection, change impact and re-checks

**Branch**: `specs/013-selection-change-impact` | **Date**: 2026-12-03 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/013-selection-change-impact/spec.md`, item 22 of the owner's list
(phase-2). The owner signed off the clarified spec on 2026-12-03, including dropping `recheck.diff`.

## Summary

The plan builds three read services and two write paths over the record, in this order:

1. **The selection digest and the currency fact.** A pure function gives the digest of the selection inputs,
   and a second one says whether the recorded assessment read them. Spec 001's `SelectionFacts.current` reads
   the second one. This is the piece other specs block on, so it lands first and alone.
2. **The selection assessment**, with the one occurrence resolver that selection and impact share. It ports the
   prototype's 37 selection cases and closes IR-065 to IR-067, IR-070 and IR-080.
3. **The refresh**, which re-runs the assessment at each stage advance and records it with its digest. It
   replaces spec 001's stub hook (bead `bhn-58gb`) and closes IR-077 and IR-083.
4. **Change impact**: the comparison of two record states over spec 007's domain fingerprints, with stale
   evidence, carry-forward candidates and the selection comparison. It also covers guideline staleness.
5. **What a change reopens**: the proposed recheck threshold that spec 001 applies, the change set that list
   item 16 reads, and the engineering change's affected parts after freeze.
6. **The recheck stamp and verify**, bound to the gate decision.
7. **The tool descriptors and their payload contracts**, declared in Phase 2 and bound by the MCP server
   (list item 24) in Phase 3.

Most of the machinery exists on `main`. Spec 007 ported the domain fingerprints, stale obligations, evidence
staleness, guideline digests, the snapshot reader and both geometry readers (`record/evidence/`). Spec 006 ported
the assembly inventory with its occurrence lookup (`record/rules/assembly.py`). Change impact is mostly a
composition over those, and the new code is the selection assessment, the refresh, the impact result and the
recheck stamp. Four questions are left for the owner (see [Decisions for the owner](#decisions-for-the-owner)).
B1 waits on D4 only, and B2 to B4 depend on none of them.

## Technical Context

**Language/Version**: Python 3.12 and later (`packages/benchhand-core/pyproject.toml`), TypeSpec 1.18.0 for the
contracts (`contracts/package.json`).

**Primary Dependencies**: `benchhand-contracts` (generated pydantic v2 models and the runtime validator), PyYAML,
and `rfc8785` through `middleware.digest`, all already in core. No new dependency. git is read through the
`git -C` subprocess pattern of `record/evidence/path_judge.py` (research R11).

**Storage**: the refresh writes `assessment` and `status` in `manufacturing/selection.yaml` through
`record.store` (FR-004). The recheck stamp is one tracked JSON file whose place is decision D2. Nothing goes in
`state.sqlite`, and no cache is added: every result is recomputed from the record (constitution VI).

**Testing**: pytest, with the kinds in `docs/testing.md`:

- service tests in `packages/benchhand-core/tests/record/selection/`, `tests/record/impact/` and
  `tests/recheck/`, each driving the real service over synthetic records on disk;
- the recheck tests run real `git` in a temporary repository, as the prototype's did;
- one flow test, spec 001's `test_end_to_end.py`, with the refresh in place of the stub (SC-001, SC-002);
- contract tests in `tests/` for the new payload contracts' examples.

The prototype cases are ported as behaviour, and research R16 lists them. A case whose behaviour a test on `main`
already guards is cited, not ported again. The prototype's fixtures `reference/skills/cad-record/tests/fixtures/`
(`acceptance.py`, the selection scenarios) and `reference/skills/cad-recheck/tests/fixtures/verify-project/` are
rebuilt as synthetic fixtures under the test folders. `reference/` stays read-only.

**Target Platform**: wherever the core runs. The services are pure Python. The recheck needs `git` on the path,
and reports `recheck.git_unavailable` when it isn't (FR-037).

**Project Type**: library modules in the uv workspace, with new TypeSpec contracts and generated outputs.

**Performance Goals** (estimates, measured by the closing test and reported in the phase doc):

- the selection digest and the currency fact under 50 ms on the lamp-arm fixture, because the flow reads the
  fact on every activation;
- one refresh under 500 ms. Spec 001's transition estimate is 100 ms, so the phase doc reports both;
- one impact comparison against a sealed version under 2 s for 50 parts. That keeps every tool `sync`
  (ADR-0018's 30 s line), and FR-040's job path is not needed in Phase 2.

**Constraints**:

- ruff at zero: `C901` at most 10, `PLR0912` 12, `PLR0915` 50, `PLR0913` 5. The prototype's `selection.py` and
  `impact.py` are long; their logic is split by rule, not ported as is (constitution VIII).
- `just typecheck` with no errors, and `just check` before merge.
- No hand-written shape: every payload is TypeSpec under `contracts/` (ADR-0017).
- Every limit goes through spec 009's registry (ADR-0024).

**Scale/Scope**: a record of up to a few hundred parts and requirements. Five capabilities' worth of behaviour:
about 177 ported cases, 44 FRs and 8 register entries.

## Constitution Check (before design)

*GATE: must pass before Phase 0 research. Rechecked after Phase 1 design, below.*

| Principle | Result | Evidence |
| --- | --- | --- |
| I. MCP is the workflow | Pass | Four tools as spec 011 descriptors, bound by list item 24 in Phase 3 (FR-039). Descriptions say what each tool does, never when (011 FR-005). No step needs more than tool calls with text results. |
| II. Contracts have one source | Pass | The assessment report, the impact result, the stamp, the tool inputs and the settings table are new TypeSpec. Changes to 001's and 009's contracts are requested from their owners (Contracts, below). |
| III. Every integration is a provider | Pass | No provider and no kernel. Geometry is the digest of each part's `model.py`, as on `main` (`record/evidence/reader.py:302`). |
| IV. Flow is data, gates guide | Pass, with D1 open | Impact proposes a stage and leaves `flow.stage` and `recheck_from` to spec 001's engine (FR-026, FR-043). The currency fact is a guarded optional fact (FR-044). Whether the domain-to-stage table is flow data or a CEL rule list is D1. |
| V. Results are honest | Pass | A stale selection is never restamped (FR-003). Missing digests read "not compared" (FR-022). Evidence without metadata is `unrecorded` (FR-020). Malformed input gives one named finding (FR-037). |
| VI. Record is the truth | Pass | Selection and impact are read-only (FR-006, FR-030). The refresh writes only `assessment` and `status`. Nothing is cached. |
| VII. STEP AP242 | Not applicable | No geometry export. |
| VIII. Rewrite to the prototype's behaviour | Pass | No prototype code is ported. The oracle cases are ported as tests (R16). |
| IX. Tests test real behaviour | Pass | Every test drives a service over a record on disk, and the recheck tests run real git. All data is synthetic. |
| X. Public by default | Pass | Findings name subjects by id and project-relative path (spec 008). SPDX headers on new files. |
| Constraints | Pass | No new dependency, ruff limits, pyright, and no flag: the services have no edge until Phase 3 (research R15). |

## Project Structure

### Documentation (this feature)

```text
specs/013-selection-change-impact/
├── spec.md
├── plan.md          # this file
├── research.md      # Phase 0
├── data-model.md    # Phase 1
├── quickstart.md    # Phase 1
└── checklists/requirements.md
```

`contracts/` at the repository root is the only source of shapes (ADR-0017), so this folder has no `contracts/`.

### Source code (repository root)

```text
contracts/
├── record/selection-assessment.tsp   # new: the selection.assess payload (B2)
├── record/change-impact.tsp          # new: the flow.impact payload and ImpactSettings (B4)
├── record/recheck-stamp.tsp          # new: the stamp document (B6; place per D2)
├── selection/assess.tsp              # new: selection.assess descriptor and input (B7)
├── flow/impact.tsp                   # new, owned here: flow.impact descriptor and input (B7)
└── recheck/{stamp,verify}.tsp        # new: recheck.stamp and recheck.verify (B7)

packages/benchhand-core/src/benchhand_core/
├── record/selection/
│   ├── digest.py       # B1: DIGEST_SCOPE, input_digest(), is_current()
│   ├── assess.py       # B2: the assessment over the typed record
│   ├── rules/          # B2: one module per rule group (constraints, identity, optics, coverage, bounds)
│   ├── occurrences.py  # B2: the shared occurrence resolver over 006's Inventory (FR-025)
│   └── refresh.py      # B3: SelectionRefresh, confirm()
├── record/impact/
│   ├── compare.py      # B4: compare(before, after) over 007's fingerprints
│   ├── sides.py        # B4: the two record states: a sealed version, or a record folder
│   └── reopen.py       # B5: recheck threshold, change set, affected parts
└── recheck/
    ├── git.py          # B6: index and HEAD reads
    ├── stamp.py        # B6
    └── verify.py       # B6

packages/benchhand-core/tests/
├── record/selection/   # B1 to B3
├── record/impact/      # B4, B5
└── recheck/            # B6
```

**Structure decision**: selection and impact are pure functions over the record, beside `record/evidence/`,
whose fingerprints they reuse. The recheck has its own module, as the design plan's reference map puts it
(`docs/design-plan.md:505`). The catalogue's container for `change-impact` is `flowEngine`, because the flow calls
it, but its code doesn't depend on the engine (research R1).

## Contracts (TypeSpec under `contracts/`)

Each new contract starts provisional at `0.1.0`, as spec 011's do, and goes to `1.0.0` when list item 24 binds the
tools in Phase 3. The fields are in [data-model.md](data-model.md).

**New** (this spec):

| File | Root | Block |
| --- | --- | --- |
| `contracts/record/selection-assessment.tsp` | `SelectionAssessment`: decisions, candidates, evaluations, missing facts, recommendation, findings, `input_sha256`, `recorded` | B2 |
| `contracts/record/change-impact.tsp` | `ChangeImpact`: changed domains per subject, additions, stale obligations and evidence, carry-forward candidates, selection comparison, proposed recheck threshold, affected parts; and `ImpactSettings` | B4, B5 |
| `contracts/record/recheck-stamp.tsp` | `RecheckStamp`: stage, gate, decision, version, the record and expected digests, the assessment digest | B6 |
| `contracts/selection/assess.tsp` | the `selection.assess` descriptor and `SelectionAssessArguments` | B7 |
| `contracts/flow/impact.tsp` | the `flow.impact` descriptor and `FlowImpactArguments`. The file sits in 001's folder, and this spec owns it | B7 |
| `contracts/recheck/stamp.tsp`, `recheck/verify.tsp` | the two descriptors and their arguments; verify's payload is `RecheckVerdict` | B7 |

**Changed, in contracts other specs own** (requested here, made in the owner's contract task):

| File | Change | Owner | Version |
| --- | --- | --- | --- |
| `contracts/flow/activation.tsp` | optional `current: boolean` on `SelectionFacts`, read through `FactReader.selection_current()` | spec 001 | minor, 0.5.1 to 0.6.0 |
| `packages/benchhand-core/src/benchhand_core/flow/data/flow.yaml` and `hybrid.yaml` | `layout_freeze` requires `has(record.selection.current) && record.selection.current` (flow data, not a contract) | spec 001 | flow data |
| `contracts/config/benchhand.tsp` | the optional `impact` table, `ImpactSettings` | spec 009 | minor, additive |
| `contracts/record/decision.tsp` | the transition a gate decision approves, which the stamp binds to (RULE-35, AP-2) | list item 16 | as its plan says |
| `contracts/flow/rules.tsp`, `flow/flow.tsp` | a `recheck_stage` rule-list kind and its slot, only if D1 is (a) | specs 002 and 001 | minor |

`record/manufacturing-selection` doesn't change: `assessment.input_sha256` already holds the digest.

**Catalogue edits**, made in B7: `selection.assess` names its new input and payload in place of
`record/manufacturing-selection.schema.json`, and `flow.impact`, `recheck.stamp` and `recheck.verify` name theirs.

## Build order and phases

At the tasks step each block is a label (`b1` to `b7`) on the task beads under the implement step, and `blocks`
edges between those tasks carry the order. A block that waits on another spec links to that spec's epic as
`related` and names the wait in the task, with a stub swap bead where a stub stands in.

| Block | Phase | Waits on | Stub until then, and its swap point |
| --- | --- | --- | --- |
| **B1. Selection digest and currency fact** (first deliverable) | 2 | nothing; D4 for the canonical form | none. Spec 001's contract task for `SelectionFacts.current` blocks on this block's task (task-edge candidate from clarify Q5). |
| **B2. Selection assessment and the occurrence resolver** | 2 | B1; spec 008's finding (on `main`) | none |
| **B3. The refresh and the confirmation** | 2 | B2; spec 001's write boundary for the in-transition write; D3 for `confirm()` | Standalone, the refresh writes through `record.store`. **Swap**: bead `bhn-58gb` replaces 001's stub hook with this service. `confirm()` lands when D3 is answered. |
| **B4. Change impact** | 2 | B1; spec 003's sealed-version reader | The two sides read the legacy version folder through `read_snapshot` (`record/evidence/reader.py:268`). **Swap**: spec 003's snapshot reader, once it lands. |
| **B5. What a change reopens** | 2 | B4; D1 | The domain-to-stage table is a module constant ported from the prototype. **Swap**: to the form D1 chooses. List item 16's affected-items rule reads the change set; it needs no stub here. |
| **B6. Recheck stamp and verify** | 2 | B4; D2; list item 16's transition field | Until the transition field lands, the stamp binds to the gate decision's id, gate and stage, which already identify the transition. **Swap**: add the transition when AP-2 lands. |
| **B7. Tool descriptors and payload contracts** | 2, bound in 3 | B2, B4, B6; spec 011's descriptor contract (on `main`) | The MCP server (list item 24) registers them in Phase 3. |

What each block holds:

- **B1**:
  - `DIGEST_SCOPE`, the list of record inputs a selection reads, and `input_digest()` over it (FR-001;
    research R2);
  - `is_current()`, which gives true, false or absent (FR-044), and the finding `selection.assessment_stale`
    (FR-005);
  - ported: the digest cases of `test_impact.py` class `Selection`, and
    `test_selection.py::a_recorded_assessment_goes_stale_when_its_inputs_change`.
- **B2**:
  - the typed-record reader (FR-014) and the shared occurrence resolver over 006's `Inventory.resolve` and
    `endpoint` (FR-025);
  - the rules of FR-007 to FR-017, one module per group;
  - the deterministic report (FR-018);
  - the payload contract `record/selection-assessment`;
  - ported: the other 36 cases of `test_selection.py`, and the acceptance tests of IR-065, IR-066, IR-067, IR-070
    and IR-080.
- **B3**:
  - `SelectionRefresh.plan(record)` gives the new `assessment` and `status`, or nothing. `apply` writes it
    through `record.store`;
  - a confirmed choice whose inputs changed gives `reopened` and no write (FR-002 to FR-004);
  - `confirm(decision)`, the write that records a confirmation, per D3;
  - ported: `test_impact.py` `a_changed_selection_input_reopens_the_confirmed_choice`,
    `a_colour_change_keeps_a_confirmed_selection_current` and `confirming_the_choice_is_no_selection_input`.
- **B4**:
  - `compare(before, after)` over `fingerprints.subject_fingerprints`, `changed_domains`, `stale_obligations`
    and `evidence_staleness`;
  - the carry-forward candidates, the selection comparison and the two sides;
  - the payload contract `record/change-impact` with `ImpactSettings`, and its limits registered (FR-019 to
    FR-024, FR-029 to FR-031, FR-041);
  - ported: the 61 cases of `test_impact.py`, less those B3 and B5 own. Also the 28 guideline cases, less those
    `tests/record/evidence/` already guards (research R10).
- **B5**: the proposed recheck threshold (FR-026, FR-043), the change set with additions (FR-027), and the
  affected parts after freeze (FR-028). Ported: `a_reopened_stage_never_raises_the_recheck_threshold`, and new
  tests for the change set and the affected parts, which the prototype lacks.
- **B6**: `git.py` reads a file from the index or from HEAD. `stamp()` and `verify(mode)` follow FR-032 to
  FR-038. Verify's stale finding carries the changed-inputs list. The 61 cases of `test_recheck.py` are ported
  with the `verify-project` fixture rebuilt. The IR-087 acceptance test is ported too.
- **B7**: the four descriptors as `const`s, with their arguments and payloads. It also makes the catalogue edits,
  and adds a contract test that each example validates.
- **Closing**: spec 001's end-to-end test runs with the refresh (SC-001, SC-002); the record-copy run of the
  phase gate measures the performance estimates above.

**Later phases, done by other specs over this one**:

- **Phase 3, list item 24** registers the four tools from `registry.json`; the contracts go to `1.0.0`.
- **Phase 3, the typed record operations spec (epic `bhn-32ac`)** owns the design-decision tool, which may call
  `confirm()` (D3).
- **Phase 4, release packaging** reads the carry-forward candidates and an approved disposition (IR-053).

## Cross-spec interfaces

| With | Interface | Direction |
| --- | --- | --- |
| Spec 001 | `FactReader.selection_current()` gives `SelectionFacts.current`; `layout_freeze` requires it | 013 produces, 001 owns the field and the requirement |
| Spec 001 | `SelectionRefresh.plan()` gives a write that 001's write boundary puts in the decision's commit | 001 calls 013 |
| Spec 001 | `ChangeImpact.proposed_recheck_from`, which the engine applies at the next transition, lowering only, with a decision record | 001 reads 013 |
| List item 16 | the change set, with each changed subject's domains and the additions | 16 reads 013 |
| List item 16 | the transition on a gate decision, which the stamp binds to | 013 reads 16 |
| Spec 003 | the sealed-version reader, and `--since-version` | 013 reads 003 |
| Spec 006 | `Inventory.resolve` and `endpoint` | 013 reads 006 |
| Spec 007 | the domain fingerprints, the snapshot reader and the evidence assessment the stamp binds | 013 reads 007 |
| Spec 008 | the finding and the envelope | 013 uses 008 |
| Spec 009 | the limit registry and the `impact` table | 013 registers |
| Spec 011 | the descriptor contract and the chain | 013 declares |

## Constitution Check (after design)

No result changes. Two points were checked again:

- **IV.** Until D1 is answered, B5 ports the table as a module constant, which isn't flow data. The constant is
  a stub with a swap bead. B5 reaches the phase gate only after that swap.
- **VI.** The refresh writes the record at a stage advance. Its write holds only the `assessment` and `status`
  it computed from the record. It never creates `selection.yaml`. Inside a transition, the write lands in the
  decision's commit with the decision.

## Decisions for the owner

None of the sources decides these four. Each is hard to reverse.

Each decision below gives its options and a recommendation. Its research entry holds the reasoning.

1. **D1. The table that maps a changed domain to the stage whose checks rerun** (research R7). The prototype
   keeps it in code. The options:
   - (a) a new cel-policy rule-list kind `recheck_stage`, compiled by spec 002's pipeline and declared in
     `flow.yaml` by spec 001;
   - (b) a plain data field in `flow.yaml`, where each stage lists the domains that reopen it;
   - (c) a constant in this spec's module.

   **Recommended**: option (b). ADR-0014 makes the flow's conditions CEL. This table holds no condition. Option (a)
   adds a rule-list kind to ADR-0020's restricted profile with no condition to evaluate. Option (c) puts part of
   the stage graph outside `flow.yaml` (constitution IV).
2. **D2. Where the recheck stamp lives** (research R11). Verify reads it from the index or HEAD, so it must be
   tracked. The options:
   - (a) `design/recheck.json`, a record document with its own contract;
   - (b) a file under `.benchhand/sealed/`, which ADR-0023 tracks by default and keeps immutable;
   - (c) a git note on the commit.

   **Recommended**: option (a). A tool writes the stamp. The user reviews it in the commit like the rest of
   `design/`. The sealed folder holds immutable bundles, but a stamp is replaced at every commit. A git note
   isn't pushed by default.
3. **D3. How a reopened selection is confirmed again** (research R3). ADR-0019 §3 confirms a changed item at the
   next human gate. Clarify Q5 makes `layout_freeze` require `current`. A stale selection would then block the
   gate that confirms it. The options:
   - (a) the user confirms the selection in a design decision before the gate. The design-decision tool of the
     typed record operations spec (epic `bhn-32ac`) calls this spec's `confirm()`. The gate packet still lists
     the change;
   - (b) the `layout_freeze` requirement accepts an answer that re-approves `variant:chosen`. The gate's decision
     writer calls `confirm()` afterwards.

   **Recommended**: option (a). The requirement stays one plain fact. The gate passes on a current selection
   and refuses otherwise. Option (b) puts list item 16's answer shape inside a spec 001 requirement.
4. **D4. The canonical form of the selection digest** (research R2). A later change makes every recorded digest
   stale at once. Every confirmed selection then needs confirming again. The options:
   - (a) the prototype's form: JSON with sorted keys and no whitespace, as spec 007's domain fingerprints hash
     (`record/evidence/fingerprints.py:134`);
   - (b) RFC 8785, which spec 001's basis items use (`flow/basis.py`).

   **Recommended**: option (a). The impact comparison sets the selection digest beside the evidence fingerprints'
   selection domain. The prototype's tests also expect a record to keep its recorded digest. If the owner wants
   one form, a follow-up can move both families to RFC 8785 together.

B1 waits on D4 for its canonical form. B2 to B4 don't depend on any of the four.

## Extension hooks

`.specify/extensions.yml` registers one `after_plan` hook, `speckit.agent-context.update`, which is optional and
was not run.

## Complexity Tracking

None. No principle is violated. The module constant of B5 is a stub with a swap, listed under D1.
