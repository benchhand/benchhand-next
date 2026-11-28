<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# Implementation Plan: Assembly structure and steps

**Branch**: `specs/006-assembly-structure` | **Date**: 2026-11-28 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/006-assembly-structure/spec.md`, item 21 on the owner's list. The owner
signed off clarify on 2026-11-28.

## Summary

The record gets occurrence roles, existing equipment, nested subassemblies and the 13 step kinds of ADR-0021. It
also gets the resolver that every reader uses to decide what ships and where each occurrence sits in the product
and scene trees. The plan builds it in this order:

1. The structure contract: `make_buy: existing`, the purchased-part class, `role`, the context group, nesting,
   subassembly placement and the final-assembly marker. Spec 005 blocks on it, so it lands first.
2. The resolver and the existing-equipment rules, with their evidence rows and fingerprints.
3. The pin's order checks, ported unchanged (FR-014). This block can run beside 1 and 2.
4. The step-kinds contract and its checks: `place`, `bench`, `hold`, `sub_build`, `retained_by` and
   `instructions`.
5. The assembly evidence: the `not_applicable` rows, the retaining-step staleness and `cad.product_exports`.
6. The three migrate rows and the two YAML splices.

Blocks 1 to 6 are Phase 2 and run without a kernel. The product and scene files of FR-034 to FR-048, FR-050 and
FR-052 are Phase 4 acceptance. The later Build kernel, BOM and release work write those files from block 2's
resolver (research R11).

## Technical Context

**Language/Version**: Python 3.12 and later (`packages/benchhand-core/pyproject.toml`; ruff `target-version =
"py312"`). TypeSpec 1.18.0 for the contracts (`contracts/package.json`).

**Primary Dependencies**:

- `benchhand-contracts`: the published schemas, the generated pydantic v2 models and the runtime validator.
- PyYAML, already used by the record store and `migrate/yaml_edit.py`.
- Spec 005's `record/units.py` (`to_canonical`, `compare`, spec 005 B2) for the hold times (research R9).
- No new third-party dependency.

**Storage**: none new. The record files under `hw/` (until bead `bhn-aef` renames it to `design/`), and the sealed
snapshots that the existing in-memory upgrade reads.

**Testing**: pytest, in the kinds of `docs/testing.md`:

- unit tests in `packages/benchhand-core/tests/record/`:
  - `test_assembly_roles.py`, `test_assembly_structure.py` and `test_existing_parts.py` (B2);
  - `test_assembly_order.py` (B3);
  - `test_assembly_steps.py` (B4);
  - `evidence/test_assembly_evidence.py` (B5);
  - `test_migrate_rules.py`, `test_migrate_yaml_edit.py` and `evidence/test_evidence_upgrade.py`, extended (B6);
- one `validate()` path per user story in `test_record_validate.py`, on a synthetic project written to a
  temporary folder. The validator has no tool in Phase 2, so this is the real path and no mock is needed;
- contract tests in `tests/test_part_contract.py` (extended) and `tests/test_assembly_contract.py` (new). They
  cover the per-kind conditionals and the `existing` rules.

Oracle cases:

- `reference/skills/cad-record/tests/test_assembly_operations.py`, which is in `reference/` at the pin:
  `NormalizeTests` (`:44`), `NeverInstalledTests` (`:278`), `NeverInstalledPacketTests` (`:365`) and
  `SchemaParity` (`:402`). These are ported unchanged in B3. `JointTests` (`:130`) is already covered by
  `evidence/joints.py` and isn't ported twice (research R6).
- #333, #334 and #337: these landed after the pin, so they aren't in `reference/`. Their cases are ported from
  the merge commits, read with `gh pr diff` as the survey did. Where the plan diverges they're rewritten, and
  research R13 lists each divergence.

All test data is synthetic. No test reads the test project.

**Target Platform**: wherever the core runs. The rules are pure Python and read files only.

**Project Type**: a library change in the uv workspace, with contract changes and generated outputs.

**Performance Goals**: none new. The order checks are linear in the steps times their `retained_by` ids. Validate
on the synthetic 100-step fixture is measured in the B4 test and reported in the phase doc. That figure is an
estimate until measured.

**Constraints**:

- Ruff is enforced at zero (`pyproject.toml:43`):
  - `C901` at most 10 (`pyproject.toml:48`);
  - `PLR0912` (12), `PLR0915` (50) and `PLR0913` (5), at ruff's defaults.

  #334's 493-line order module is split into one function per finding rule over a per-build state object, so
  that no function goes over the limits (data model, `Build`).
- `just typecheck` must report no errors.
- Phase 2 has no kernel, no provider call and no export file.
- No new flag. The migrate rows run under `record-migration` (research R16).

**Scale/Scope**: 52 FRs. Phase 2 covers FR-001 to FR-033, FR-049, FR-051 and the resolver half of FR-052. The test
project has 86 steps, 8 units and 6 customer parts. The synthetic fixtures stay under 100 steps.

## Constitution Check (before design)

*GATE: must pass before Phase 0 research. Rechecked after Phase 1 design, below.*

| Principle | Result | Evidence |
| --- | --- | --- |
| I. MCP is the workflow | Pass | This spec adds no tool and no CLI command. Its rules run inside `validate()` and the evidence assessment, which later tools wrap (spec 007). |
| II. Contracts have one source | Pass | `record/part` and `record/assembly` change in TypeSpec only. Models and schemas are regenerated. Three new unions (`role`, `context_group`, `purchased_class`) are defined once and read by every consumer. The tree message a kernel reads is left to the kernel spec's contract (research R11). |
| III. Every integration is a provider | Pass | No kernel or FreeCAD import. The Phase 4 files come from the kernel providers. |
| IV. Flow is data, gates guide | Pass | No stage rule. The new obligations carry their evidence stage as data, and spec 001's gates read them. |
| V. Results are honest | Pass | Every not-applicable row has its reason (FR-005, FR-020, FR-021, FR-026). A hold time that isn't positive stays `unknown` (FR-025). Malformed input gives named findings. Nothing is dropped: existing parts keep their obligations as `not_applicable` (research R7). |
| VI. Record is the truth | Pass | Membership, roles and retention are stated in the record, and nothing derives them (FR-013, FR-023). Sealed snapshots still read (FR-033). |
| VII. STEP AP242 | Pass | The resolver gives FR-034 to FR-047's product and scene trees, and the Phase 4 acceptance (B7) checks the AP242 files. The product file holds only what ships. The scene is never released (FR-048, FR-050). |
| VIII. Rewrite to the prototype's behaviour | Pass | The pin's order checks are ported unchanged before the kinds (FR-014). #333, #334 and #337 are ported as cases, with the plan's divergences named (research R13). `reference/` isn't touched. |
| IX. Tests test real behaviour | Pass | Each story has one `validate()` path on synthetic files. The FreeCAD import test is end-to-end (FR-046). There are no tests of generated code. |
| X. Public by default | Pass | Synthetic fixtures only. The test project is run at the phase review on a local copy that isn't committed. SPDX headers go on every new file. |
| Constraints | Pass | Python in the uv workspace, the ruff limits (see Technical Context), pyright, no flag, and `just check` before merge. |

No principle fails.

## Project Structure

### Documentation (this feature)

```text
specs/006-assembly-structure/
├── spec.md
├── plan.md          # this file
├── research.md      # Phase 0
├── data-model.md    # Phase 1
├── quickstart.md    # Phase 1
└── checklists/
```

There is no `contracts/` folder under the spec. Shapes have one source, `contracts/` at the repository root
(ADR-0017), and [Contracts](#contracts-typespec-under-contracts) lists what this plan changes there.

### Source code (repository root)

```text
contracts/record/
├── part.tsp                         # B1: make_buy existing, existing, purchased_class
└── assembly.tsp                     # B1: role, context_group, subassembly parent, placement, final_assembly
                                     # B4: place, bench, hold, sub_build, retained_by, instructions, a sub-build id as part

packages/benchhand-core/src/benchhand_core/record/
├── validate.py                      # B2, B3, B4: wires the new rules in
├── rules/
│   ├── roles.py                     # B2 (new): ResolvedOccurrence, role, groups, category, identity, tree paths
│   ├── assembly.py                  # B2: nesting, cycles, subassembly placement, final assembly
│   ├── assembly_steps.py            # B3 (new): the pin's check_order; B4: the kinds, R14, R15
│   ├── interfaces.py                # B2: existing.interface_missing
│   └── bom.py                       # B2: the quantity rule counts product and kit (research R10)
├── evidence/
│   ├── obligations.py               # B2: existing rows; B5: place joint rows, cad.product_exports
│   ├── record_decided.py            # B2 (new), B5: the record-decided not_applicable outcomes (research R7)
│   ├── assess.py, packets.py        # B2: record-decided ids join the record candidates and skip staleness
│   └── fingerprints.py              # B2: existing dimensions and sources; B5: instructions out, retaining steps, product exports
└── migrate/
    ├── rules.py                     # B6: three rows
    ├── sub_builds.py                # B6 (new): the membership rule of assembly-bench-sub-build
    └── yaml_edit.py                 # B6: two splices

packages/benchhand-core/tests/record/
├── test_assembly_roles.py, test_assembly_structure.py, test_existing_parts.py      # B2
├── test_assembly_order.py                                                          # B3
├── test_assembly_steps.py                                                          # B4
├── evidence/test_assembly_evidence.py                                              # B5
├── test_record_validate.py, test_migrate_rules.py, test_migrate_yaml_edit.py       # extended
├── migrate_fixtures/assembly-bench-sub-build/, assembly-place-retained-by/, assembly-install-place/
└── migrate_layout_fixtures/<two new splices>/

tests/
├── test_part_contract.py            # extended (B1)
└── test_assembly_contract.py        # new (B1, B4)

docs/contract/versioning.md          # B1, B4: the bump entries and the breaking-check arguments (research R2)
docs/contract/record-migration.md    # B6: the three rows
docs/architecture/reference-map.yaml # B3: assembly_operations.py's home becomes rules/assembly_steps.py
```

**Structure decision**: all code is in `benchhand_core.record`, beside the rules and evidence it extends (research
R1). There's no new package and no new tool.

## Contracts (TypeSpec under `contracts/`)

The fields are in [data-model.md](data-model.md). Each bump is the next minor when the change lands. Specs 005
and 007 change the same files, and the second change to land takes the next minor (research R2). The numbers
below assume this spec lands first.

**Changed**:

| File | Namespace | Change | Version | Migration note |
| --- | --- | --- | --- | --- |
| `contracts/record/part.tsp` | `Records.Part` | **B1.** `PartMakeBuy` gains `existing`. An optional `existing` holds `dimensions` in #333's form: ranges with a basis and sources. Optional `purchased_class`, a new union of seven values, is allowed for `buy` only. With `existing`, conditionals forbid `supplier`, `procurement`, `manufacture` and `intent` and require `existing`. | 1.2.0 to 1.3.0 | None. Every record that validates now still validates. The new conditionals gate on the new enum value. |
| `contracts/record/assembly.tsp` | `Records.Assembly` | **B1.** New unions `role` (`product`, `context`, `tooling`, `kit`) and `context_group` (`mounting`, `existing`, `neighbours`, `reference`). An occurrence gains optional `role` and `context_group`. A subassembly gains optional `role`, `context_group`, `parent`, `placement` and `final_assembly`. | 1.0.0 to 1.1.0 | None: optional properties only. |
| `contracts/record/assembly.tsp` | `Records.Assembly` | **B4.** `assembly_operation.kind` gains `place`, `bench` and `hold`. `part` accepts a sub-build id. New optional `sub_build`, `retained_by` (a list of step ids or `Records.Common.fact_open`) and `instructions`. New `hold` fields in #334's form: `duration`, `fixture`, `orientation` and `cure`. The per-kind conditionals of the data model are added. `direction`'s description states the receiving part's frame. | 1.1.0 to 1.2.0 | None in the schema. The three migrate rows of B6 convert the test project's and #334's forms, which never validated against 1.x. |

The breaking-check arguments for the new conditionals and the `part` branch go into
`docs/contract/versioning.md` (research R2).

**Reused, not changed**:

- `Records.Common.quantity`, `quantity_fact`, `source`, `fact_open` and `placement`. Spec 005 B1 makes
  `quantity` a reference to `Common.Quantity.quantity`, so these fields follow it with no change here.
- `Records.Common.outcome` (`not_applicable`), `obligation` and `obligation_id`: the new obligation ids match the
  existing pattern.
- `common/finding`: finding codes are free strings under its pattern.

**Not in this spec**:

- The release manifest and `mates_with` belong to Phase 4 release packaging (ADR-0021 §8).
- A kit section in `record/bom-row` (FR-039) belongs to the Phase 4 BOM work.
- The tree message to a kernel provider belongs to the Build kernel spec (research R11, M6).

**Generated** (never written by hand): the published schemas, the pydantic models, the TypeScript types, the
reference docs and the conformance fixtures of both changed contracts.

## Build order and phases

Each block is one feature bead at the tasks step. A block that needs another spec's contract blocks on that spec's
contract feature only, with a stub swap bead.

| Block | Phase | Waits on | Stub until then, and its swap point |
| --- | --- | --- | --- |
| **B1. Structure contract** (first deliverable) | 2 | nothing. Spec 005 B4 and B8 (`record/part`), spec 005 B2 and spec 007's FR-020 task (`record/assembly`) matter for version order only. | none. **Spec 005 B10 swaps to it** for `existing` and the purchased-part class. |
| **B2. Roles, structure and existing equipment** | 2 | B1 | none |
| **B3. The pin's order checks** | 2 | nothing: it reads the current contract | none |
| **B4. Step kinds** | 2 | B2, B3. Spec 005 B2 for `assembly.hold_short` only. Spec 005 B4's `warning()`, or this block adds it (M3). | `assembly.hold_short` has no stub: its task starts when spec 005 B2 lands, and the rest of B4 doesn't wait. **Spec 005 B10 swaps to B4** for the step kinds. |
| **B5. Assembly evidence** | 2 | B2, B4 | none |
| **B6. Migrate rows and YAML splices** | 2 | B4 | none |
| **B7. Export acceptance** | 4 | B2. The Build kernel spec, the BOM and release-packaging specs, and the viewer spec (none written yet) | none. The tests are written against the files those specs produce. |

What each block holds:

- **B1**:
  - the `record/part` and first `record/assembly` changes, with examples for an existing part, a nested
    subassembly with a role and placement, a final assembly, and a kit occurrence;
  - the contract tests in `tests/test_part_contract.py` and `tests/test_assembly_contract.py`;
  - the `versioning.md` entries.
- **B2** (FR-001 to FR-006, FR-009 to FR-013, FR-048's BOM half, FR-051, FR-052's resolver half):
  - `rules/roles.py`, with `ResolvedOccurrence`, role and group resolution (research R4), the filter categories
    (research R5, pending Q2), the tree paths (research R11) and the identities;
  - the inventory's nesting, cycle check, composed placement and final-assembly rule in `rules/assembly.py`;
  - `assembly.role_conflict`, `assembly.context_group_without_context` and `assembly.category_ambiguous`;
  - #333's `existing.interface_missing` in `rules/interfaces.py`;
  - the BOM quantity rule (research R10);
  - the existing-part rows in `evidence/record_decided.py` and `obligations.py`, with the existing-part
    fingerprint (research R7, R8);
  - #333's cases.
- **B3** (FR-014):
  - `rules/assembly_steps.py` `check_order`, ported unchanged, and validate surfacing its findings
    (research R6);
  - the four ported test classes;
  - the reference-map home change.
- **B4** (FR-007, FR-008, FR-015 to FR-028, FR-030):
  - the second `record/assembly` change and its contract tests;
  - the `place`, `retained_by`, `bench`, `sub_build` and `hold` rules;
  - existing equipment as a step's `part`, and a sub-build id as a step's `part`;
  - #334's order findings per build;
  - the direction-frame warning (research R14, bead `bhn-ghx`);
  - the interference declarations (research R15);
  - #334's cases, with `install` as `place`;
  - the `versioning.md` entry.
- **B5** (FR-020, FR-021, FR-026, FR-027, FR-029, FR-049):
  - the `place`, `bench` and tool-free `hold` rows in `record_decided.py`;
  - the retaining joints' coverage naming the parts they hold;
  - the fingerprint changes for instructions, retaining steps and product exports (research R8);
  - the `cad.product_exports` obligation;
  - the lamp-arm obligations fixture's one new row (research R17);
  - #337's evidence-side cases.
- **B6** (FR-031 to FR-033):
  - the three rows, `migrate/sub_builds.py` and their fixtures;
  - the two splices, with layout fixtures;
  - the sealed-snapshot reads in `test_evidence_upgrade.py`;
  - the `record-migration.md` rows.

  SC-006, a copy of the test project after the rows and the documented hand edits, runs at the phase review on a
  local copy. That copy is never committed.
- **B7** (FR-034 to FR-048, FR-050, FR-052's file half; SC-002 to SC-005, SC-009's file half):
  - the end-to-end tests that read `product.step`, `scene.step` and the GLB files back;
  - the automated FreeCAD hidden-flag import test (FR-046);
  - the Fusion and Onshape hand checks, recorded in the phase document.

**Later phases, done by other specs over this one**:

- **Phase 4, the Build kernel spec** writes the product and scene files and the GLB files from B2's resolver,
  with the group names, the hidden flags, the saved views and the stable ids (M6).
- **Phase 4, BOM and documentation:**
  - the kit section (FR-039);
  - the "Customer-furnished equipment (not supplied)" table;
  - phantom-line context parts;
  - the build guide's `instructions`, `bench` and `hold` steps.
- **Phase 4, release packaging:** ships `product.step` only, refuses a missing or contaminated one (FR-050), and
  carries `mates_with`.
- **Phase 4, the checks:**
  - interference reads B4's declarations;
  - access sweeps a sub-build as one body (IR-088) and measures a hold's cited tool;
  - clearance and sweeps run at both ends of an existing part's range;
  - a `cad.product_exports` producer decides FR-049's row.
- **The viewer spec (list item 39)** filters by B2's categories and isolates by its identities.

## Spec 011 conformance

Checked item by item against `011-conformance-checklist.md` (spec 011 at `418f1f26`). This spec owns no tool in
any phase, so it declares no descriptor.

| # | Item | Result |
| --- | --- | --- |
| 1 | Each tool is a descriptor with every field | Not applicable: no tool. |
| 2 | Building, checking and record tools are `none` | Not applicable: no tool. |
| 3 | Read tools change nothing; admin is CLI only | Not applicable: no tool or CLI command. |
| 4 | The result is the envelope; contracts in TypeSpec; shared shapes reused | Met for the shapes. Both contract changes are TypeSpec. The hold and existing-part figures reuse `Records.Common.quantity`, which refers to spec 005's `Common.Quantity`. Validator findings use the shared finding (`common/finding`, spec 008). No envelope is involved, because there's no tool. |
| 5 | Descriptions say what and the preconditions, not when | Not applicable: no tool. |
| 6 | No validation, stage check, audit, provenance, cache or telemetry of its own; no cutting of results | Met. The new rules are record rules inside `validate()`, which spec 011 allows as tool-specific rules. There's no input validation of a call, no audit, no stamp and no cache. Nothing bounds a result. |
| 7 | Stage rules come from spec 001 | Met. No stage, gate or mode logic. An obligation's `stage` is evidence data that spec 001's gates read (spec 001 plan: "Spec 006 adds obligation rows that the gates read"). |
| 8 | Tools report every input file and provider | Not applicable: no tool. The record files the rules read are the ones `validate()` already reads. |
| 9 | A job tool's work passes the chain | Not applicable: no job. |
| 10 | A refusal is an envelope | Met for the library: malformed input and every rule breach are findings, never raised errors (RULE-08). The first actionable finding stays first, because validate keeps rule order. |
| 11 | No audit entry as input | Met: nothing reads the audit. |
| 12 | Catalogue entries use the descriptor vocabularies | Not applicable: this spec adds no catalogue tool entry. |

## Cross-spec interfaces and mismatches

The current text of each spec was read on 2026-11-28 from its branch tip:

- 001 at `8d8879c2`;
- 002 at `5d2cfe0e`;
- 003 at `4b19d4c0`;
- 004 at `d1f45543`;
- 005 at `abc75413`;
- 007 at `83056673`;
- 008 at `b3ad71e7`;
- 009 at `99c500f2`;
- 010 at `260609ab`;
- 011 at `418f1f26`.

**Consistent**:

- Spec 001's plan: this spec adds obligation rows that the gates read, and changes nothing there.
- Spec 002: no interface. No rule here is CEL.
- Spec 003's plan: FR-019 and FR-033 keep the sealed snapshots readable through the in-memory upgrade.
- Spec 004: no job.
- Spec 005:
  - B1 owns the quantity type this spec reuses;
  - B2 owns the units behaviour (research R9);
  - B10 reads this spec's `make_buy`, purchased-part class and step ids by reference (its M8 and M9).
- Spec 007: it hosts `validate()`, and the second change to a shared record contract takes the next minor.
- Spec 008's plan: specs 002 and 006 name no interface with it. Validator findings already use its finding.
- Specs 009 and 010: no interface.
- Spec 011: this spec owns no tool. See the conformance table.

**Mismatches**:

| # | Spec | What doesn't fit | Effect | Proposed fix |
| --- | --- | --- | --- | --- |
| M1 | 007 | Spec 007's FR-017 reports every placed part number with no BOM row. Context and tooling occurrences have no BOM row (this spec's FR-048 and Assumptions; #337's `cad-bom`). | An existing part or a fitting tool would give a false completeness finding, and SC-006 couldn't hold. | Spec 007's FR-017 counts only occurrences that resolve to `product` or `kit`, through B2's resolver. B2 makes the same change to the BOM quantity rule (research R10). |
| M2 | 006 | This spec's Assumptions said spec 007 owns "the `not_applicable` result" that FR-005, FR-020 and FR-029 write into. Spec 007's `not_applicable` is a verification-row result (its FR-005). The obligation outcome is `record/common`'s `outcome`, on `main`. | A dependency on spec 007 that doesn't exist. | **Applied** in spec.md (Clarifications, plan alignment). |
| M3 | 005 | Spec 005 B4 adds `warning()` to `record/finding.py`. This spec's FR-028 needs it too. | Two edits of one helper. | Whichever block lands first adds it, and the other reuses it. No spec text changes. |
| M4 | 005 | The survey gives #334's `quantities.py` the home `record/rules/assembly.py`. Spec 005 B2's `record/units.py` does the same job. Spec 005's `x-dimension` sweep (B2) and this spec's new quantity fields can land in either order. | A second units table, or fields with no dimension declared. | This spec uses `units.compare` (research R9). At the pin move, `quantities.py` maps to `record/units.py`. Whichever of spec 005 B2 and this spec's B1 or B4 lands second declares `x-dimension` on the other's fields. |
| M5 | 005 | Spec 005 B10 waits on "spec 006's contract feature". That is three blocks here: B1 (`existing` and the class), B2 (the stable identity, which is a resolver rule and not a contract field) and B4 (the step kinds). | B10's swap could link to the wrong feature. | At spec 005's tasks step, B10's swap bead links to this spec's B1 and B4 contract tasks and to B2's resolver task. |
| M6 | Build kernel, BOM and release specs (Phase 4, not written) | FR-034 to FR-048, FR-050 and FR-052 are Phase 4 acceptance. No spec yet writes the files or defines the tree message to a kernel provider. | The trees could be rebuilt with different rules from B2's. | **Requirement on those specs:** write both trees from B2's resolver. The provider message refers to `Records.Assembly`'s `role` and `context_group` and `Records.Part`'s `purchased_class`. The BOM spec adds the kit section to `record/bom-row`. Release packaging adds `mates_with` and the FR-050 refusal. |
| M7 | the pin (no spec) | The pin can move to `5dcd2c92` only when all eight surveyed PRs are ported. #333, #334 and #337 are this spec's. #335 and #341 (`mount`) are in no spec, and `mount` is out of scope here. | The ported #333, #334 and #337 cases stay ahead of the pin with no end date. | Owner or lead decides (Q1). |
| M8 | ADR-0021 | ADR-0021 Consequences gives `record/assembly` 1.1.0 for `role` and 1.2.0 for the kinds. Specs 005 and 007 also bump that file. | The numbers depend on merge order. | No change to the ADR. Its numbers are predictions, and `versioning.md` records the actual ones (research R2). |
| M9 | 006 | This spec's Assumptions said spec 011 owns every tool descriptor. Under the lead's 005-Q1 decision, each owning spec declares its tools' descriptors. | Wording only, since this spec owns no tool. | **Applied** in spec.md (Clarifications, plan alignment). |

## Existing beads

| Bead | Covers | Fit |
| --- | --- | --- |
| `bhn-ghx`, direction in the receiver frame | FR-028 | One task in B4. |
| `bhn-cpd`, a product export separate from the check scene | FR-034, FR-035, FR-048 | It's the Phase 4 build's work. It stays for the Build kernel spec, and B7 cites it. |
| `bhn-z5p2`, a stowed placement for kit tools and spares | part of FR-001 and FR-019 | B2's `role: kit` lets a stowed tool be recorded without a `retained_by`. The joint-bore and connection skips are Phase 4 checks. It stays with them, and B2 cites it. |
| `bhn-974`, build guide steps without an assembly drawing | none here | It stays with the Phase 4 build guide. |

## Constitution Check (after design)

| Principle | Result | What the design added |
| --- | --- | --- |
| I | Pass | Still no tool. |
| II | Pass | Two changed contracts in TypeSpec, and three unions defined once. The resolver's tree paths use the contract's values. Phase 2 has no tree type that copies a later contract (research R11). |
| III | Pass | No provider is touched. The interference declarations are data for the Phase 4 check. |
| IV | Pass | No stage logic. The `cad.product_exports` row's `release` stage is evidence data. |
| V | Pass | Record-decided `not_applicable` rows carry reasons and never go stale (research R7). `hold_short` gives `unknown` when a time is missing or not positive. A malformed step is a finding. |
| VI | Pass | Membership is stated by `sub_build` and nothing derives it after migration. Instructions don't touch any fingerprint. Sealed snapshots read through the schema-only upgrade. |
| VII | Pass | The product and scene paths follow the owner's trees, and B7 checks the AP242 files in Phase 4. |
| VIII | Pass | The pin's order checks are ported unchanged first (B3). Divergences from #333, #334 and #337 are listed (research R13). |
| IX | Pass | One `validate()` path per story on synthetic files. The FreeCAD test is end-to-end. |
| X | Pass | No test-project data. The SC-006 run uses an uncommitted local copy. |
| Constraints | Pass | The order module is split per rule over `Build` to stay within the ruff limits. pyright. No flag. |

## Questions for the owner

1. **Q1, the pin move (M7).**
   - (a) A lead bead outside any spec moves the pin after #335 and #341 are ported. This spec supplies the map
     entries for `sourcing.py` (to `rules/roles.py`) and `quantities.py` (to spec 005's `record/units.py`).
   - (b) This spec adds a B8 that ports #341's `mount` contract half and moves the pin. #335 goes to spec 007.
   - (c) Move the pin in two steps: first to #337's merge commit, then to `5dcd2c92`. Each step moves the map
     entries its PRs need (survey, "Move the pin").

   **Recommendation: (a).** `mount` is out of this spec's scope (spec, Out of scope), and #335 has nothing to do
   with assemblies. The survey already plans the pin move as one change at the end of the batch.
2. **Q2, the filter categories (FR-051, research R5).**
   - (a) "Existing and external parts" covers the `[Existing]` and `[Reference]` context groups. `[Mounting]`
     and `[Neighbours]` are categories of their own. The other scene groups are categories of scene items only.
   - (b) Each of the four context groups is its own category, and "existing and external parts" is the viewer's
     label for `[Existing]` alone.
   - (c) One category for all context occurrences, with no per-group filter.

   **Recommendation: (a).** It keeps each occurrence in exactly one category. It also matches FR-042, which puts
   customer equipment in `[Existing]` or `[Reference]`.

## Extension hooks

`.specify/extensions.yml` registers four optional `after_plan` hooks: `speckit.agent-context.update`,
`speckit.critique.run`, `speckit.refine.status` and `speckit.security-review.plan`. None was run. The molecule has
its own critique and security-review steps.

## Complexity Tracking

| Item | Why needed | Simpler alternative rejected because |
| --- | --- | --- |
| Two `record/assembly` bumps (B1, then B4) | FR-014 puts the pin's order checks before the kinds. The two diffs are reviewed apart, as ADR-0021 lists them. | One bump would land the kinds before the pin port. |
| A new `rules/assembly_steps.py` beside the map's home `rules/assembly.py` | The order module is about 500 lines in the prototype, and `assembly.py` already has 267. | One file would be too big to review. The map entry moves with B3. |
