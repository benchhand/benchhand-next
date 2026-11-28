<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# Feature Specification: Record validation and evidence

**Feature Branch**: `specs/007-record-validation-evidence`

**Created**: 2026-11-28

**Status**: Clarified 2026-11-28; aligned with the other plans 2026-11-28

**Input**: The owner's spec list, item 23, "Record validation and evidence". It takes up `docs/specs/record-validation.md` (blocks RV-1 to RV-10) for the capabilities `record-validate` and `evidence-assessment`.

## Current state

What `packages/benchhand-core` has on `main` at the baseline of this spec.

**Validate** (`record-validate`, Phase 1, partial). `validate(root)` is a library function and returns findings without changing a file (`record/validate.py:47`). Validate has no CLI command and no tool; the `record.validate` tool is proposed for Phase 3 and waits on the open question `validate-surface`. The tool descriptor belongs to spec 011. It reports:

- what reading the record met: presence, readability, record version, contract violations, part folder and decision file names;
- no part records, from the layout stage on (`record/validate.py:28`);
- decision citations and gate approvals (`record/rules/decisions.py:132`);
- placement of occurrences and joint references, joint limits and couplings (`record/rules/assembly.py`);
- references in `interfaces.yaml` and clearance pair uniqueness (`record/rules/interfaces.py:89`);
- BOM rows against part records, BOM levels, and the BOM quantity against the number of occurrences (`record/rules/bom.py:311`);
- one verification row per requirement, no row for an unknown requirement, no requirement id given twice (`record/rules/verification.py:32`);
- drawing datums and tolerance policies.

What it does not do yet:

- **Verification CSV.** The reader accepts the columns only in the contract's order, with no allowance for a byte-order mark, and a mismatch is one generic finding (`record/formats.py:138`). Nothing compares a row's criteria with its requirement. The row result is `planned`, `pass`, `fail`, `waived` or `not_assessed` (`record/verification-row` 1.0.0), with no `not_applicable`.
- **Evidence column.** Nothing checks the form of a row's evidence cell or that the file exists.
- **Missing documents.** Only the part records are stage-aware. A missing product, requirements, interfaces, assembly, BOM or verification document is a finding at every stage.
- **Completeness.** A part folder that no occurrence uses gives no finding. A placed part with no BOM row is caught only when its occurrences are explicit, as a BOM quantity of zero (`packages/benchhand-core/tests/record/test_record_validate.py:358`).
- **Design rules.** The prototype's `design_rules.py` is not ported. The contracts already carry the fields: `torque` and `torque_path` on a joint (`contracts/record/assembly.tsp:129-139`), `axial_retainer` on a fit (`contracts/record/drawing.tsp:657`), `margin_mm` on an interface (`contracts/record/interfaces.tsp:72`) and `visibility` on a requirement (`contracts/record/requirements.tsp:100`). The contract alone checks their shape. No rule checks that a drive train declares its torque path, that a fit has its retainer, that a margin is well formed or that a visibility binding resolves. The torque path type has no `weld`, `braze` or `solder`.

**Evidence assessment** (`evidence-assessment`, Phase 1, partial). `assess(record, built, today)` reads a built version (`record/evidence/assess.py:387`), its sealed packets, waivers and the accepted ledger. It gives the status of every expected obligation, per-level facets, staleness from input fingerprints, and the acceptance digest a freeze binds (`record/evidence/`; contract `record/evidence-assessment` 1.0.0). It is read-only and nothing writes evidence yet. Its verification check (`assess.py:353`) gives an `evidence.csv_unsupported` error for a row that states `pass`, `waived` or `not_assessed` where the accepted evidence shows something else. The path rules for ledger-cited files (inside the project, tracked or record-managed, never scratch) are in `record/evidence/paths.py` and `path_judge.py`. They apply to the ledger, not to the verification row's evidence cell. The stage and selection gates, release policy, stamped packets and version acceptance are left out. The owner decided on 2026-11-28 that a freeze requires `evidence_sha256` and is refused when the assessment refuses (`docs/contract/flow.md:74`); that gate belongs to the flow engine spec.

**Migration** (`record-migrate`). The migrate library is built, and `benchhand record migrate` is behind the `record-migration` flag, which is off by default: the first release offers no migration (owner, 2026-11-27). This spec does not specify migration. Its one tie to migration is the guard in FR-029: a rule added here must keep the migrated reference records valid (`packages/benchhand-core/tests/record/test_migrate_service.py:52`). The migrate library is not behind the flag, so that guard runs in the ordinary test suite.

**Naming.** The record folder is `hw/` on `main`. ADR-0023 renames it to `design/`, and bead `bhn-aef` does the rename. This spec says "the record" and doesn't depend on the folder name.

## Clarifications

### Session 2026-11-28

The owner answered the five clarify questions, each as recommended.

- Q: Which evidence cells does validate check, what is placeholder text, and how far do the evidence path rules reach? → A: Validate checks every filled-in evidence cell, whatever the row's result. Placeholder text is a finding. A path stays inside the project, with no scratch, temp or home folder. A `pass` row with no evidence is a finding. Git tracking stays with the evidence assessment. (FR-010 to FR-013)
- Q: Where does a `not_applicable` row keep its reason or decision, and who reports an unknown decision id? → A: Two optional columns, `reason` and `decision`. Both validate and the assessment report a decision id that names no decision. (FR-005, FR-008)
- Q: Which stage produces each record document? → A: Read it from the flow data, each stage's outputs in `flow.yaml`, owned by spec 001. Validate keeps no second table. (FR-014)
- Q: What is the joining operation of a `weld`, `braze` or `solder` torque path? → A: An operation on either joined part's route whose kind matches the joint type. (FR-020)
- Q: Does a `waived` row also need a reason and a decision? → A: Yes, both. This changes the existing `waived` contract, so it is its own owner decision: a minor contract change with a migration note. (FR-031)

Owner rule, 2026-11-28: spec 011 (`011-tool-contract-middleware`) owns the tool descriptor and the middleware chain (validation, policy, audit, provenance, cache and telemetry). This spec specifies no input validation, audit or stage check on a tool call. FR-028 and the dependencies carry the boundary. Which spec writes each tool's descriptor is settled in the plan-alignment session below.

### Session 2026-11-28 (plan alignment)

The plan step applied this spec's items from the cross-spec ledger. Each line names the ledger item.

- [001-Q4] This spec owns the IR-049 service-class table and its scope judgement. (FR-032, FR-033, SC-009)
- [001-Q5] Validate reads the documents each stage produces from spec 001's `FlowStage.outputs`. (FR-014)
- [005-M1] Spec 011 owns the descriptor contract. This spec declares its own tools' descriptors in Phase 3, as spec 005 does for its tools. (FR-028)
- [003-M7] How the ledger cites a carried check, whether a gate reads staged results, whether a changed checker makes a carried check stale, and the label collision in validation. The second and third wait on the owner (plan questions Q1 and Q2), and the FRs state the recommended answers until then. (FR-034 to FR-037)
- [004] The acceptance digest keeps the prototype's canonical JSON and doesn't move to spec 011's RFC 8785 digest. (Assumptions)
- [006-M1] The BOM-row check counts only occurrences whose role resolves to `product` or `kit`, through spec 006's role resolver. Context and tooling occurrences have no BOM row. (FR-017)

## User Scenarios & Testing *(mandatory)*

### User Story 1 - The verification matrix is read as written and kept in step with its requirements (Priority: P1)

A user or agent edits `verification.csv` by hand. They reorder columns, the file comes from a spreadsheet tool that adds a byte-order mark, or they change a requirement's criteria and forget the matrix. Validate reads every row, names a missing or extra column, and reports a row whose criteria differ from those of its requirement.

**Why this priority**: The verification matrix is the record of what was shown. A reader that drops every row on a byte-order mark, or passes a stale row, makes every later evidence check unreliable (RULE-05).

**Independent Test**: Run validate on a synthetic record whose `verification.csv` has shuffled columns and a byte-order mark, then on one with a missing column, then on one whose requirement text changed. No other story is needed.

**Acceptance Scenarios**:

1. **Given** a matrix with shuffled columns and a byte-order mark, **When** validate runs, **Then** every row is read and there is no finding.
2. **Given** a matrix with one required column missing, **When** validate runs, **Then** one finding names that column.
3. **Given** a requirement whose criteria changed and a row that still holds the old text, **When** validate runs, **Then** one finding names both texts. After the row is re-based on the new text, validate gives no finding.

---

### User Story 2 - An inapplicable requirement can be closed with a stated reason (Priority: P1)

A requirement does not apply to this product, such as a sealing requirement on an open frame. The user records the verification row as `not_applicable` with a reason, or cites a decision. The row covers the requirement, and the evidence assessment accepts it. A row with no reason, or one that cites a decision the record doesn't have, is a finding.

**Why this priority**: Without it an inapplicable requirement can only be left open or faked as `pass`. RULE-05 says not applicable is explicit and carries a reason.

**Independent Test**: Validate and assess a synthetic record with one justified `not_applicable` row, one without a reason, and one citing a missing decision.

**Acceptance Scenarios**:

1. **Given** a `not_applicable` row with a reason, **When** validate runs, **Then** the requirement counts as covered and there is no finding.
2. **Given** the same row, **When** the evidence assessment runs its verification check, **Then** it raises no `evidence.csv_unsupported` finding for it.
3. **Given** a `not_applicable` row with neither a reason nor a decision id, **When** the record is read, **Then** the row fails its contract with a finding.
4. **Given** a `not_applicable` row that cites a decision id that names no decision in the record, **When** the check runs, **Then** one finding names the id.

---

### User Story 3 - A verification row's evidence names a current file (Priority: P1)

A row states `pass` and names an artifact. Validate checks the form of the path and that the file exists, so a `pass` row can't rest on `report.pdf:`, on placeholder text, or on a file that has since been removed. This used to surface only at release.

**Why this priority**: It moves a late, expensive failure to the point where the user edits the row (IR-063).

**Independent Test**: Validate a synthetic record with three `pass` rows: one with a trailing colon, one with placeholder text, one naming a missing file. Each gives its own finding. A row naming an existing file is clean.

**Acceptance Scenarios**:

1. **Given** a `pass` row whose evidence ends in a colon, **When** validate runs, **Then** one finding names the row and the path.
2. **Given** a `pass` row naming a file that doesn't exist, **When** validate runs, **Then** one finding says the file is missing.
3. **Given** a `pass` row with an empty evidence cell, **When** validate runs, **Then** one finding says the row names no evidence.

---

### User Story 4 - Validate and the build agree on whether the record is complete (Priority: P2)

A record can pass validate and then fail every build: a part folder that no occurrence uses, or a placed part number with no BOM row. Validate reports both as named findings in the build's words. A document is reported missing only from the stage that produces it, so a record at an early stage gets no findings for documents that stage doesn't produce.

**Why this priority**: A record problem reaching the build as a crash is the failure that RULE-08 forbids. The fix is cheap, because the check is one predicate.

**Independent Test**: Validate a synthetic record with an unused part folder, then one with a placed part number missing from the BOM, then the record with both fixed. Separately, validate an INTENT-stage record with no layout document and a LAYOUT-stage record with none.

**Acceptance Scenarios**:

1. **Given** a part folder that no occurrence uses, **When** validate runs, **Then** one finding names the folder.
2. **Given** a placed part number with no BOM row, **When** validate runs, **Then** one finding names the part number. It is not reported twice when the BOM quantity rule also sees it.
3. **Given** the record with both problems fixed, **When** validate runs, **Then** there are no findings.
4. **Given** an INTENT-stage record without the document a later stage produces, **When** validate runs, **Then** there is no finding for it. At the producing stage there is one.

---

### User Story 5 - Drive trains and axial retention are checked (Priority: P2)

A mechanical record with a motor, a shaft and parts fixed to it says which joints carry drive torque and what holds each part axially. Validate reports:

- a revolute with no torque declaration;
- a fixed joint in a drive train that declares none;
- a transmitting joint with no named torque path;
- a locating fit with no axial retainer.

Validate accepts a welded, brazed or soldered torque path when its joining operation is on the route.

**Why this priority**: These are the prototype's design rules that most often catch a real error. They are ported behaviour (ADR-0015), not new design.

**Independent Test**: Port the cases of `reference/skills/cad-record/tests/test_design_rules.py:87-202` against a synthetic record with a small drive train.

**Acceptance Scenarios**:

1. **Given** a record at the parts stage with an undeclared revolute, **When** validate runs, **Then** the revolute and each undeclared fixed joint on its child are reported in the same run.
2. **Given** the same record at an earlier stage, **When** validate runs, **Then** none of these findings appear.
3. **Given** a welded torque path with its joining operation, **When** validate runs, **Then** there is no finding. Without the joining operation there is one.
4. **Given** a locating fit with no axial retainer, **When** validate runs at the parts stage, **Then** one finding names the interface and the fit.

---

### User Story 6 - Clearance margins and visibility bindings are checked (Priority: P2)

An interface can set its own clearance margin over the product default, and a requirement can bind a visibility check to named window and target parts. Validate resolves the margin and reports a malformed one, and it reports a binding whose parts don't resolve or overlap.

**Why this priority**: A malformed margin silently defaulting, or a binding that points at nothing, makes a later check pass on the wrong input (RULE-05).

**Independent Test**: Port the cases of `test_design_rules.py:271-296` and `:329-362` against a synthetic record.

**Acceptance Scenarios**:

1. **Given** no margin on an interface, **When** the margin is resolved, **Then** the product margin applies, and if the product states none, 0.1 mm applies.
2. **Given** an interface margin and a product margin, **When** the margin is resolved, **Then** the interface margin wins.
3. **Given** a malformed margin, **When** validate runs, **Then** one named finding results. The rule neither defaults silently nor crashes.
4. **Given** a visibility binding with an unknown target, an ambiguous part number or a part that is both window and target, **When** validate runs at any stage, **Then** one error finding names the binding.

---

### User Story 7 - Clearance margins can be read from a sealed version (Priority: P3)

When a check compares the working record to an earlier sealed version, the margin rule reads the version's own record. This waits on version snapshots.

**Why this priority**: It is small and depends on work in another spec. It can ship later without changing the rest.

**Independent Test**: Port the case at `test_design_rules.py:297` against a synthetic sealed version.

**Acceptance Scenarios**:

1. **Given** a sealed version whose record states a different margin from the working record, **When** the margin rule reads that version, **Then** it applies the sealed version's margin.

---

### User Story 8 - New rules never break a record that migration produced (Priority: P2)

A maintainer adds a validate rule. The migrated reference records (the lamp arm and the empty template) must still migrate and validate with no findings, or a migrated project would fail a rule its prototype passed.

**Why this priority**: This protects the first-release promise that a record from the prototype stays valid as rules grow.

**Independent Test**: Run the migrate reference test after each rule lands.

**Acceptance Scenarios**:

1. **Given** each new rule in this spec, **When** the migrate reference test runs, **Then** both reference records still migrate and validate with no findings.

### Edge Cases

- A verification CSV with a header only and no rows.
- A byte-order mark on a file that also has a missing column: one finding for the column, none for the mark.
- Two columns with the same name in the header.
- A requirement with empty criteria, or a row whose criteria equal the requirement's exactly, or extend them.
- A `not_applicable` row for a requirement that has a second row (duplicate-row rule still applies).
- A `not_applicable` row that cites both a reason and a decision id.
- An evidence path that is absolute, uses `..`, or points into scratch or a temp directory.
- A placed part number that has a BOM row and an unused part folder with the same number elsewhere.
- A subassembly's occurrences, which count as use of their parts.
- A joint whose parent or child doesn't resolve: the torque rules don't report a second finding for the same cause.
- A drive train that contains a loop of fixed joints.
- A part referenced by a retainer through an occurrence reference (`@name`) and through a bare part number.
- A malformed margin: a string, a negative number, NaN.
- A document that fails to read: rules that need it stay silent instead of adding a second finding.

## Requirements *(mandatory)*

### Functional Requirements

**The verification matrix**

- **FR-001**: Validate MUST read `verification.csv` rows by header name, in any column order. Source: IR-056, `docs/specs/record-validation.md` REQ-1.
- **FR-002**: Validate MUST accept a UTF-8 byte-order mark at the start of the file. Source: IR-056.
- **FR-003**: A missing or an extra column MUST give one finding that names the column. No row is dropped and nothing crashes. Source: IR-056, RULE-05, RULE-08.
- **FR-004**: A row whose criteria don't start with its requirement's current criteria MUST give one finding that names both texts. A row re-based on the current text MUST be clean. Source: IR-226, REQ-9, prototype bead `benchhand-q6w2`.

**Not applicable**

- **FR-005**: The verification-row result MUST gain `not_applicable`, which carries a reason or a decision id in two new optional columns, `reason` and `decision` (owner, 2026-11-28). A `not_applicable` row with neither MUST fail its contract. The two optional columns are not "extra" under FR-003. The change is additive, so it raises the contract's minor version, and the generated artefacts are regenerated. Source: IR-055, RULE-05, ADR-0017, `docs/contract/versioning.md`.
- **FR-006**: A justified `not_applicable` row MUST count as the row of its requirement in validate's coverage check. Source: IR-055, REQ-2.
- **FR-007**: The evidence assessment's verification check MUST accept a justified `not_applicable` row as stated, and MUST keep raising `evidence.csv_unsupported` for an unsupported `pass`, `waived` or `not_assessed`. Source: IR-055, RULE-05.
- **FR-008**: A `not_applicable` row or a `waived` row that cites a decision id naming no decision in the record MUST give one finding naming the id. Both validate and the evidence assessment's verification check report it, through one shared rule (owner, 2026-11-28). Source: REQ-2, RULE-05.
- **FR-009**: Release readiness consuming `not_applicable` is out of scope. The result and its reason or decision MUST be in the contract so `release-packaging` can read them in Phase 4. Source: `docs/specs/record-validation.md` Non-goals.

**Evidence paths**

- **FR-010**: Validate MUST check the form of every filled-in evidence cell, whatever the row's result. A trailing colon and placeholder text each give a finding that names the row and the path. Placeholder text is a cell that is only a template marker, such as `TBD`, `TODO`, `N/A`, `none`, `-` or text in angle brackets (owner, 2026-11-28). Source: IR-063, REQ-3.
- **FR-011**: Validate MUST give a finding when the named file doesn't exist. Source: IR-063.
- **FR-012**: A row that states `pass` with an empty evidence cell MUST give one finding. Source: IR-063 ("a row needs a current artifact to be pass").
- **FR-013**: Validate MUST apply the evidence service's rules for where a cited file may lie: inside the project and never in scratch, a temp directory or the home directory. Validate and the assessment share that one definition. Whether git tracks the file stays a judgement of the assessment alone, since validate doesn't call git (owner, 2026-11-28). Source: RV-3 scope ("with the evidence service's path rules"), `record/evidence/paths.py`.

**Completeness**

- **FR-014**: Validate MUST report a missing record document only from the stage that produces it, and MUST NOT report it before that stage. Validate reads the stage that produces a document from the stage outputs in `flow.yaml`, `FlowStage.outputs`, which spec 001 owns, and keeps no second table (owner, 2026-11-28; lead, 2026-11-28, 001-Q5). Source: IR-077 (the validate half), REQ-6, ADR-0014.
- **FR-015**: The existing rule for part records (reported from the layout stage on) MUST keep its behaviour. Source: `record/validate.py:28`.
- **FR-016**: Validate MUST report each part folder that no occurrence uses as one finding, worded as the build words it. Source: IR-218, REQ-8, prototype bead `benchhand-3lhy`.
- **FR-017**: Validate MUST report each placed part number with no BOM row as one finding, whether its occurrences are explicit or not. A part number counts as placed only through an occurrence whose role resolves to `product` or `kit`, by spec 006's role resolver; a context or tooling occurrence needs no BOM row (spec 006 plan, M1, through the cross-spec ledger). When the BOM quantity rule also sees the part number, validate reports it once. Source: IR-218, spec 006 FR-048.
- **FR-018**: The completeness rule of FR-016 and FR-017 MUST be one definition that the build can call, so that validate and the build give the same verdict. The build's use of it belongs to `model-build`. Source: bead `bhn-b8i`, RULE-08.

**Design rules**

- **FR-019**: Validate MUST port the prototype's torque-path rules. From the parts stage:

  - every revolute declares its torque;
  - a fixed joint in a drive train declares its torque;
  - a fixed joint that transmits names its `torque_path`;
  - a hardware torque path names parts that resolve;
  - a decision cited by a torque path exists.

  A joint declared `none` is not the start of a drive train. One run reports every undeclared joint. Source: REQ-4, `reference/skills/cad-record/tests/test_design_rules.py:127-198`, `docs/architecture/reference-map.yaml:756-761`.
- **FR-020**: The torque-path type MUST gain `weld`, `braze` and `solder`, each needing a joining operation on the route, and the contract change is an additive minor bump. The joining operation is an operation on the route of either joined part whose kind matches the joint type: `weld`, `braze` or `solder` (owner, 2026-11-28). Source: IR-094, REQ-5.
- **FR-021**: Validate MUST port the axial-retainer rules. From the parts stage:

  - a locating fit has an `axial_retainer`, and a running fit needs none;
  - a clearance fit is not held by its own press-fit retainer;
  - a hardware retainer names parts that resolve;
  - a decision it cites exists. Source: REQ-4, `test_design_rules.py:87-125`, `:189-196`.
- **FR-022**: Validate MUST port the clearance-margin rule. An interface's margin overrides the product's, and a product with none gets 0.1 mm. A malformed margin MUST give a named finding. Validate neither applies a default to it nor raises an exception. Source: REQ-4, RULE-08, `test_design_rules.py:271-296`, `:369`.
- **FR-023**: Validate MUST port the visibility-binding rule. A binding's window and target parts resolve and don't overlap, and its minimum visible fraction defaults to 0.5. An unresolved, ambiguous or overlapping part is an error at every stage. Source: REQ-4, `test_design_rules.py:329-362`.
- **FR-024**: The clearance-margin rule MUST read its margins from a sealed version's record as well as from the working record, once version snapshots exist. Source: RV-10, `test_design_rules.py:297`, ADR-0023. It waits on the `version-snapshots` capability.

**Every new rule**

- **FR-025**: Each new finding MUST use the `common/finding` contract. It carries a stable code, a severity, the document path, a pointer to the field and a subject where one applies. The first finding of a result is the first actionable one. Source: constitution principle V, ADR-0017.
- **FR-026**: A malformed or missing input MUST give a named finding and never an exception. A rule whose input did not read MUST stay silent and not add a second finding for the same cause. Source: RULE-08.
- **FR-027**: Nothing a rule skips MAY vanish silently. A row, document or reference that a rule can't judge MUST get a finding or MUST be named as skipped. Source: RULE-05, RULE-34.
- **FR-028**: Validate MUST stay a read-only library call. This spec adds no validate command. In Phase 3 it declares the descriptors of its tools, `record.validate`, `evidence.assess` and `evidence.digest`, each as a spec 011 descriptor with its input and payload contracts (lead, 2026-11-28, 005-M1). Spec 011 owns the descriptor contract and the chain: input validation, policy, audit, provenance, cache and telemetry. The tool names wait on the open question `validate-surface`. This spec holds the cross-document record rules and the library functions the descriptors wrap. Source: owner rule 2026-11-28, `docs/specs/record-validation.md` Non-goals, open question `validate-surface`, spec 011 FR-002.
- **FR-029**: Each rule added here MUST keep the migrated reference records valid: they still migrate and validate with no findings. A contract change that renames or restructures a prototype field needs a migrate row and fixture in the same change; the two additive changes here need none. Source: REQ-7, `docs/design-plan.md:548`, `docs/design-plan.md:610`.
- **FR-030**: The tests for each rule MUST use synthetic records or the public lamp-arm fixture, never test-project geometry, and MUST port the cases of the prototype's oracle tests instead of editing them. Source: RULE-22, `AGENTS.md`.

**Waived rows**

- **FR-031**: A `waived` verification row MUST carry a reason and a decision id, in the same `reason` and `decision` columns as FR-005. A `waived` row missing either MUST fail its contract. This narrows the existing `waived` result, so it is recorded as its own owner decision (2026-11-28): a minor contract change to `record/verification-row`, with a migration note in `docs/contract/versioning.md`. The migrated reference records hold no `waived` row, so the migrate guard of FR-029 is unaffected. Source: RULE-05, `docs/contract/versioning.md`.

**Service-class scope**

- **FR-032**: The service classes and the disposition of each obligation family per class MUST be one contract-defined table. For each class it gives the obligation families that a release of that class must resolve, with the evidence levels at which they count. It also gives the levels the release may claim, whether it permits an unvalidated trial (a waived physical obligation), and whether it accepts a waiver at all. The `requirement.` and `policy.` families are always in scope. An unknown or absent class puts every obligation in scope. The table's classes MUST be exactly the record's service classes other than `unknown`. The values port the prototype's `SERVICE_POLICY` at the reference commit. Source: IR-049, lead decision 2026-11-28 (001-Q4), ADR-0015, ADR-0017.
- **FR-033**: The evidence assessment MUST give one scope judgement over that table: for an obligation and a class, whether the obligation is in scope. Every consumer MUST take its class list and dispositions from the table and keep no list of its own. The consumers are the flow engine's gates (spec 001, FR-020) and, later, the producers, the flow plan and the rules display. What a gate does with an out-of-scope obligation is spec 001's. Source: IR-049, IR-048, spec 001 FR-020.

**Sealed and staged check results**

- **FR-034**: The ledger MUST cite a check that a seal carried by its sealed path under `.benchhand/sealed/` and the sha256 of its bundle manifest, the way it cites any sealed bundle. It MUST NOT cite the check's staged identity. The seal's result gives the sealed path to cite (spec 003, FR-057). Source: spec 003 FR-012 and FR-057, ADR-0023.
- **FR-035**: The evidence assessment, and so every gate that reads it, MUST NOT credit a staged check result. A ledger entry or packet that cites a path in the staging area stays `evidence.scratch_path` until a seal carries the check. This is the recommended answer to plan question Q1 and holds until the owner answers. Source: spec 003 FR-012, constitution V, RULE-05.
- **FR-036**: A carried check MUST NOT become stale only because its checker code changed. Staleness comes from the record's input fingerprints, as in the prototype. The check's provenance stamp names the checker code, so a re-check after a checker change stays visible. This is the recommended answer to plan question Q2 and holds until the owner answers. Source: spec 003 Assumptions ("Carry forward, not rerun"), `record/evidence/fingerprints.py`, ADR-0015.
- **FR-037**: Validate MUST report spec 003's `version.label_collision` finding, which names both seals, from spec 003's collision check, and MUST hold no collision rule of its own. Source: spec 003 FR-024 and SC-009.

### Key Entities

- **Finding**: one reported problem, in the `common/finding` shape: code, severity, document path, pointer, subject and message.
- **Verification row**: one line of the verification matrix: requirement id, method, criteria, result, evidence, and a reason and a decision id where the result is `not_applicable` (either) or `waived` (both).
- **Evidence path**: the file a row cites as its evidence, with a form and an existence the record can check.
- **Torque path**: what carries drive torque across a joint: a type, the parts that implement it where hardware does, a decision, and for `weld`, `braze` or `solder` a joining operation.
- **Drive train**: the set of joints that carry torque, started by a revolute declared `transmitted`.
- **Axial retainer**: what holds a fitted part along its axis: a type, the parts for hardware types, and a decision.
- **Clearance margin**: the margin above a minimum clearance, from the product default or an interface override.
- **Visibility binding**: a requirement's view, window parts, target parts and minimum visible fraction.
- **Completeness rule**: the single predicate for "every part folder is used and every placed part has a BOM row".
- **Service-class table**: for each service class, the obligation families and levels in scope, the claimable levels, and whether a trial or a waiver is permitted.
- **Carried check**: a staged check result that a seal moved into the sealed version, cited by its sealed path and manifest sha256.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: Each of the seven register entries this spec closes (IR-049, IR-055, IR-056, IR-063, IR-094, IR-218, IR-226) has its named test, and that test passes.
- **SC-002**: All of the oracle cases listed for FR-019 to FR-023 are ported: 11 retention and torque cases (`:87-125` and `:127-202`), 3 clearance-margin cases, 2 visibility cases, and the two default cases at `:362` and `:369`. Each passes against a synthetic record.
- **SC-003**: Both migrate reference records migrate and validate with zero findings after each rule lands (the migrate reference test, two parameters, passes).
- **SC-004**: For every new rule, feeding a malformed input produces a named finding and zero exceptions.
- **SC-005**: `just contracts-check` records two minor bumps, one for `record/verification-row` (the `not_applicable` result, the `reason` and `decision` columns and the `waived` requirement) and one for `record/assembly`, one new contract for the service-class table, and no major bump. A migration note covers the `waived` change.
- **SC-006**: A record with a part folder that no occurrence uses, or a placed part with no BOM row, gives the same verdict from validate as from the shared completeness rule. The build's side is tested under `model-build`.
- **SC-007**: No new finding appears on the public lamp-arm record at any stage.
- **SC-008**: `just check` passes, with the ruff complexity limits unchanged.
- **SC-009**: A scope test over every obligation family, evidence level and service class gives the prototype's answer for each. A second test shows that each consumer in this spec takes its class list from the one table. Together they are IR-049's acceptance.

## Dependencies and boundaries

- **Flow engine and gate policy (spec 001).** The flow engine validates every record before activation (`docs/specs/flow-engine.md` REQ-4) and builds gate obligations from the evidence assessment (bead `bhn-5yn`, FE-5). This spec supplies the validate rules, the `not_applicable` result and the service-class table with its scope judgement (FR-032, FR-033). Validate reads `FlowStage.outputs` from spec 001's flow (FR-014). It doesn't specify the gate, the freeze digest or the stage tables.
- **Project storage (spec 003).** Sealed versions and the `hw/` to `design/` rename (`bhn-aef`) live there. FR-024 waits on the `version-snapshots` capability. Spec 003 supplies the sealed paths the reader accepts, the seal's list of carried checks and the label collision check (FR-034 to FR-037). Spec 003's B9 changes the evidence path modules first, and this spec's work rebases on it.
- **Record model extensions (spec 005) and assembly structure (spec 006).** Both may also change the record contracts. This spec's two changes are additive, to `record/verification-row` and to `record/assembly`. If another spec edits the same contract, the second change to land takes the next minor version.
- **The build (`model-build`).** It is a provider capability. This spec supplies the completeness rule it calls. Nothing here changes the build.
- **Release packaging (Phase 4).** It reads `not_applicable`. Not specified here.
- **Tool contract and middleware (spec 011).** It owns the descriptor contract and the middleware chain: validation, policy, audit, provenance, cache and telemetry. This spec declares the `record.validate`, `evidence.assess` and `evidence.digest` descriptors in Phase 3 against that contract (FR-028). A tool call's input validation, audit and stage check are spec 011's. This spec supplies the library functions those descriptors wrap and the findings they return.
- **Rules pipeline (spec 002) and jobs (spec 004).** Not touched.

## Assumptions

- Every new finding is an error unless the oracle test or the register says otherwise. An error blocks a gate and a warning is advice.
- The `assembly` change and the `not_applicable` change are additive minor bumps, as `docs/contract/versioning.md` defines them, and need no migrate row. The `waived` requirement (FR-031) is a minor bump the owner chose, with a migration note, and needs no migrate row because the reference records hold no `waived` row.
- A route operation's kind is compared with the joint type as written, so `weld` matches a route kind `weld`.
- Retention and torque rules start at the parts stage and the visibility rule applies at every stage, as the oracle tests state.
- "Stage" means the `Stage` enumeration of `record/common` (ground to bom and later).
- The prototype oracle tests under `reference/` define the behaviour of FR-019 to FR-023. Where the prototype is silent, the design plan and the register decide.
- The `hw/` folder name is used by the code until `bhn-aef`; nothing in this spec depends on it.
- The record-migration flag stays off and unchanged.
- Version snapshots arrive in another spec. FR-024 is built after them and doesn't block the rest.
- The acceptance digest keeps the prototype's canonical JSON (sorted keys, no whitespace, UTF-8, no NaN; `record/evidence/digest.py`), not spec 011's RFC 8785 digest. A prototype freeze's `evidence_sha256` must still verify (spec 003, FR-013), and the two forms differ on floats and on the sort order of some non-ASCII keys (plan alignment, 2026-11-28, ledger item [004]).
