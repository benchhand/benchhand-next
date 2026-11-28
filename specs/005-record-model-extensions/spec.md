<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek
SPDX-License-Identifier: MPL-2.0
-->

# Feature Specification: Record model extensions

**Feature Branch**: `specs/005-record-model-extensions`

**Created**: 2026-11-28

**Status**: Draft

**Owner's spec list**: item 20, "Record model extensions".

**Input**: User description: "Phase 2 record model extensions. They cover the capabilities `project-profile`,
`product-identity`, `annotation-set`, `purchased-part-fidelity`, `supplier-calibration`,
`freecad-environment-pins` and `decision-manifest-hash`, with their contracts. The owner added the units model on
2026-11-28, so this spec also owns the one quantity type."

The record describes a product, but several things the CAD-libraries study and the prototype's profile need have
no place in it yet. A bought part cannot say how well its geometry is known. A supplier's published figure cannot
count as calibration. The manual and datasheet have no title, maker, contact or licensor to print. An approval
cannot name the sealed manifest it saw. The provider manifest cannot pin a FreeCAD addon. The project-start answers
have a contract but no questions, no writer and no check. The annotation set has no contract at all. Values in the record state units in two ways, a `units` field and a name
suffix such as `_mm`, and no rule says which units are allowed or how they convert. A part's design parameters exist
only as defaults in its script, with no unit, no range and no statement of which ones a user may change.

This spec gives each of the nine a contract change, the record rules that read it, and the tests that prove it.
Every change is additive. None of them builds a provider, a release step or a document template.

Actors:

- **The user** answers the project-start questions, states where a bought part's dimensions came from, and approves
  gates.
- **The agent** records those answers and facts through the record store and follows the findings it gets back.
- **A reviewer or release checker** reads the record to see which parts are approximations, which figures are
  supplier data and which manifest an approval saw.
- **A provider author** pins a FreeCAD addon and its Python dependencies in the provider manifest.
- **A document or drawing consumer** (Phase 4 and 5 tools) reads the identity fields and the annotation set.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - The project-start answers are asked, recorded and checked (Priority: P1)

At the start of a project the agent asks the project-start questions. Each one has a default the user is shown. The
user answers some and accepts the defaults of the rest. One call records every answer under the decision that holds
them, and says who gave each. A check reports what a missing or unasked profile blocks, and which answers conflict
with the record. A project that plans no printing is never asked a printing question.

**Why this priority**: Every later stage reads the profile. The prototype's open defects in this area (IR-165,
IR-166, IR-171, IR-174) each make the flow ask for the wrong thing or lose the answers.

**Independent Test**: In a temporary project, record a profile for a machining-only product with only the answers
that apply. The record validates, the cited decision approves it, and the check passes. Record again for a printing
product: every printing question is required. Remove one answer: the check blocks and names it.

**Acceptance Scenarios**:

1. **Given** a product that plans no FDM process, **When** the profile is recorded with the non-FDM answers only,
   **Then** it is written and the check passes, and no FDM question was asked or required.
2. **Given** a product that plans FDM, **When** one FDM question is neither answered nor accepted, **Then** the
   recording is refused, the product and decisions are unchanged, and the finding names that question.
3. **Given** a recorded profile, **When** a second recording replaces it under a new decision, **Then** the
   profile holds the new answers and the new decision, and exactly one copy of each key.
4. **Given** FEA is off and a requirement states a strength need, **When** the check runs, **Then** it reports the
   conflict with both locations.
5. **Given** a product file that writes its flow settings as an inline mapping, **When** the profile is recorded,
   **Then** the record is read and updated and no key is duplicated.

---

### User Story 2 - A bought part clears the F3 level as an envelope or as bought (Priority: P1)

A bought part often has no supplier model yet. The user states where its dimensions came from: a datasheet, a
measurement or the customer. The detail gate then passes the part as `F3-envelope` with a warning, and never blocks.
When the record holds a supplier STEP, or a generated STEP that the maker verified, the part passes as
`F3-as-bought`. A reviewer can list every part that is envelope only.

**Why this priority**: In the prototype every bought part passes as an envelope with no sign of it (IR-031). The
owner decided the levels on 2026-11-27 (RULE-40) and Phase 2 owns their record side.

**Independent Test**: Take a record with three bought parts: one with an envelope and a dimension source, one with
a supplier STEP, one with an envelope and no source. Read their fidelity basis. The first is `F3-envelope` with one
warning, the second is `F3-as-bought` with none, and the third does not pass silently.

**Acceptance Scenarios**:

1. **Given** a bought part with an envelope and a dimension source of kind datasheet, **When** the fidelity basis is
   read, **Then** it is `F3-envelope`. The gate shows one warning that names the part and its source, and nothing blocks.
2. **Given** a bought part with a supplier STEP named by its sha256, **When** the basis is read, **Then** it is
   `F3-as-bought`.
3. **Given** a bought part with an envelope and no dimension source, **When** the basis is read, **Then** it does not
   clear F3 and a finding names the missing source. It is not a pass.
4. **Given** a supplier STEP whose bytes are not in the repository, **When** the record is validated, **Then** the
   record is valid, because the sha256 is recorded and the bytes are not required.
5. **Given** a record with envelope-only parts, **When** a release step asks which parts are approximations,
   **Then** the record answers with each part and its dimension source.

---

### User Story 3 - A supplier's published figure counts as calibration (Priority: P2)

A supplier publishes a figure the checks need, such as a minimum wall or a bend allowance per thickness. The user
records it as a calibration whose source kind is supplier. A check that was UNKNOWN for want of a calibration now
reports pass or fail, and the result says the figure is supplier data.

**Why this priority**: Without it a check stays UNKNOWN until the user prints or machines test pieces. The owner
decided that supplier data counts (D-25, RULE-45), and sheet metal needs it (D-46).

**Independent Test**: Give a process check a characteristic with no calibration: it reports UNKNOWN. Add a supplier
calibration for it, with the published document and date: the check reports pass or fail, and the finding or result
names the figure as supplier data.

**Acceptance Scenarios**:

1. **Given** a supplier calibration with a url or a frozen document, a revision and a date, **When** the record is
   validated, **Then** it is valid without a sample count.
2. **Given** a characteristic with a supplier calibration and no other calibration, **When** the check runs,
   **Then** the result is pass or fail, never UNKNOWN, and it states that the figure is supplier data.
3. **Given** a supplier figure whose basis is `supplier_typical`, **When** a material allowable is asked for,
   **Then** the figure is refused as an allowable, as it is now.

---

### User Story 4 - The product has a title, a maker, a contact and a licensor (Priority: P2)

The manual, the datasheet and the build guide print who made the product and who licenses it. The user records a
title, a manufacturer or author, a contact and a licensor once, in the product record. A document that finds a
field absent prints UNKNOWN for it, and never a placeholder.

**Why this priority**: The prototype's build guide names product fields the schema lacks (IR-233), and its reuse-terms
text tells the user to set a licensor that nowhere exists (bead `bhn-d94`). The owner decided to add the fields
(D-36).

**Independent Test**: Validate a product record with the four identity fields, and one without them. Both are valid.
Read the identity of the second: every field is reported absent, none is invented.

**Acceptance Scenarios**:

1. **Given** a product with all four identity fields, **When** it is validated, **Then** it is valid and each field
   reads back unchanged.
2. **Given** a product recorded before this change, **When** it is validated, **Then** it is valid and needs no
   migration.
3. **Given** a field that is blank or spans several lines, **When** the product is validated, **Then** it is refused
   with the field's location.

---

### User Story 5 - An approval names the sealed manifest it saw (Priority: P2)

A gate decision can carry the sha256 of the sealed manifest that the approver looked at, beside its approval scope.
Anyone can later check that the approval refers to the manifest now sealed, and not to a later one.

**Why this priority**: It makes an approval self-verifying (D-31). The freeze already records a manifest hash, and
other approvals have no way to.

**Independent Test**: Record an approved gate decision with a manifest hash and a sealed manifest of the same hash:
no finding. Change one hex digit of the hash: a finding names the decision, the hash and the sealed one.

**Acceptance Scenarios**:

1. **Given** an approved gate decision with no manifest hash, **When** it is validated, **Then** it is valid, as before.
2. **Given** a decision whose manifest hash equals the sealed manifest's hash for its version, **When** it is
   validated, **Then** there is no finding.
3. **Given** a decision whose manifest hash differs from the sealed manifest's, **When** it is validated, **Then**
   a finding blocks the approval and names both hashes.
4. **Given** a decision that names a manifest hash and has no version, **When** it is validated, **Then** it is
   refused, since there is no sealed manifest to compare.

---

### User Story 6 - A provider manifest pins FreeCAD addons and their Python lock (Priority: P3)

A FreeCAD provider lists the addons it needs, each as a url and a full commit id. It also names a lock of the
pure-Python dependencies those addons need, by a path in the provider package and its sha256. The provider host
(Phase 4) can then install the same addons every time.

**Why this priority**: Phase 4's sheet-metal and part-generator work needs it (D-45, D-8), but nothing in Phase 2
consumes it. It is a small, isolated contract change.

**Independent Test**: Validate a FreeCAD provider manifest with two addons and a lock: valid. Replace one commit with
a branch name: refused. Validate a manifest with no addons: valid, as before.

**Acceptance Scenarios**:

1. **Given** a manifest whose FreeCAD environment lists addons with full commit ids and a lock with its sha256,
   **When** it is validated, **Then** it is valid.
2. **Given** an addon whose commit is a branch, a tag or an abbreviated id, **When** it is validated, **Then** it is
   refused with the addon's location.
3. **Given** a manifest written before this change, **When** it is validated, **Then** it is valid.

---

### User Story 7 - One annotation set per part and assembly (Priority: P3)

The drawings, renders, viewer and FreeCAD export all show the same groups, callouts, materials, finishes, notes and
assembly order. They read them from one annotation set that the tools derive from the record and the user can edit.
This story gives the set its contract and its record rules, so every reference in it is checked against the record.

**Why this priority**: Phase 4 and 5 consumers need it, and it needs spec 006's structure. The owner decided on
2026-11-28 that Phase 2 publishes the contract and the record rules, and Phase 4 builds the derivation and its
consumers.

**Independent Test**: Write an annotation set for a small fixture assembly. It validates. Delete one part from the
record: every group, callout and step that named it is reported as a dangling reference.

**Acceptance Scenarios**:

1. **Given** an annotation set that names a part, a feature and an assembly step that exist, **When** the record is
   validated, **Then** it is valid.
2. **Given** a callout that names a part number the record lacks, **When** the record is validated, **Then** a
   finding names the callout and the missing part.
3. **Given** a part and its annotation set that list two different materials, **When** the record is validated,
   **Then** a finding reports the disagreement, because the material comes from the record.
4. **Given** a record with no annotation set, **When** it is validated, **Then** it is valid.

---

### User Story 8 - A value states its unit, and a wrong unit is a named finding (Priority: P2)

Every dimension, load, tolerance and limit in the record is a value with a unit from one fixed list. A check that
compares a measured value with a limit converts both to the canonical unit of their dimension first. A unit that is
not on the list, or that has the wrong dimension for its field, gives a finding that names the field. The result is
never a guess or a crash. Findings carry their measured and limit values in the same type.

**Why this priority**: Spec 008 adds structured measured and limit values to findings and depends on this type. The
record already has a quantity type and a unit list, but no dimension for each unit, no conversion and no check.

**Independent Test**: Validate a part whose thickness is `{value: 2, units: "N"}`: a finding names the field, the unit
and the expected dimension. Compare `{value: 1, units: "m"}` with `{value: 999, units: "mm"}`: the comparison is made
in mm and the first is larger. Compare a length with a force: UNKNOWN with a finding.

**Acceptance Scenarios**:

1. **Given** a quantity in a listed unit of the expected dimension, **When** the record is validated, **Then** it is
   valid and its stored value and unit are unchanged.
2. **Given** a quantity whose unit is not on the list, **When** the record is validated, **Then** a finding names the
   field and the unit. Nothing is converted.
3. **Given** a quantity whose unit has another dimension than its field expects, **When** the record is validated,
   **Then** a finding names the field, the unit and the expected dimension.
4. **Given** `{value: 20, units: "deg_C"}`, **When** it is converted, **Then** the result is 293.15 K.
5. **Given** a measured value in mm and a limit in um, **When** a check compares them, **Then** it compares them in mm.
6. **Given** a measured value and a limit of different dimensions, **When** a check compares them, **Then** the result
   is UNKNOWN with a finding, never pass or fail.

---

### User Story 9 - A part states the range and editability of each design parameter (Priority: P2)

A release bundle ships each part's build123d script with a parameters file, so a user can change the part. The record
states, for each parameter, its unit, its default, its range, whether it is an integer, what it means and whether the
user may change it. A default outside its range is a named finding.

**Why this priority**: The owner decided it on 2026-11-28 (decision bead `bhn-hdy4`). Release packaging (spec 36) and
the standalone script (spec 29) read these specs, and today the parameters exist only as `PARAMS` defaults in
`model.py`, with no ranges.

**Independent Test**: Validate a part with three parameter specs: valid. Move one default just outside its range:
one finding names the part and the parameter. Give a default in `m` and a range in `mm`: they are compared in mm.

**Acceptance Scenarios**:

1. **Given** a part whose parameter specs each have a default inside their range, **When** the record is validated,
   **Then** it is valid and the specs read back unchanged.
2. **Given** a default outside its min and max, **When** the record is validated, **Then** an error finding names the
   part, the parameter, the default and the range.
3. **Given** an integer parameter whose default is 2.5, **When** the record is validated, **Then** an error finding
   names the parameter.
4. **Given** a default and a range of different dimensions, **When** the record is validated, **Then** the unit
   finding of FR-053 is given, and the range check reports UNKNOWN, never pass.
5. **Given** a part with no parameter specs, **When** the record is validated, **Then** it is valid, as before.

---

### Edge Cases

- A profile answer is `on` or `off` as a bare YAML word where the contract wants a string. The writer quotes every
  string it writes, and the check names a field it cannot read as the answer it should hold.
- A recording names a decision id that already exists or is malformed: it is refused and writes nothing.
- A recording fails after the product is written: the product and the decision file are restored. No half-written
  profile remains.
- A profile is recorded but the cited decision is missing or not approving: the check blocks and gives the
  approvals reason.
- A default marked "accepted" that differs from the current default: the check reports it.
- A safety-critical service class or a regulated rigor level with FEA, stack-up or critique set off: every such
  answer is a conflict.
- A bought part with both a supplier STEP and an envelope: it is `F3-as-bought`. The envelope stays as data.
- A supplier STEP recorded by sha256 whose bytes later appear and differ: the record names the mismatch, as for any
  frozen artifact.
- A supplier calibration and a measured calibration cover one characteristic and one scope: the measured one wins
  (FR-022).
- A decision's manifest hash is present but no sealed manifest of that version exists yet: the hash cannot be
  checked. It is reported as unverified and is not a pass (Assumption A-7).
- An annotation set names an occurrence or step that spec 006 later renames: the reference resolves by the record's
  identifiers, so a rename shows as a dangling reference, not a silent mismatch.
- An addon url that is not https, or a commit that is not a full 40-hex commit id: refused.
- A quantity in `deg_C` or `K` is an absolute temperature. A temperature difference has no unit on the list, so it
  cannot be stated as a quantity until the list gains one.
- A quantity whose value is not finite, or whose interval is reversed: refused with a finding, as now.
- A value in inches, or in any unit off the list: a finding that names the unit. It is never read as mm.
- A field whose name ends in `_mm` holds a bare number in mm. It carries no `units` key, so it cannot state another
  unit.

## Clarifications

### Session 2026-11-28

The owner answered the five clarify questions with the recommendation of each. The last three entries are the owner's
later addition of the units model and its two answers.

- Q: Which phase publishes the annotation set? → A: Phase 2 publishes the contract and the record rules. Phase 4
  builds the derivation and its consumers. (FR-034, FR-041.)
- Q: What are the product identity fields? → A: One optional `identity` group with `title`, `maker` (the manufacturer
  or author, in one field), `contact` and `licensor`. Missing means unknown. (FR-023, FR-024.)
- Q: How is the F3 level held? → A: The record stores only the facts: the dimension source, and the supplier STEP with
  its sha256. The level is derived from them. (FR-016, FR-017.)
- Q: What shape is the FreeCAD Python lock? → A: An optional `lock` with a path inside the provider package and its
  sha256. The file is a requirements file with per-package hashes. An addon commit is a full 40-hex id. (FR-031,
  FR-032.)
- Q: Which calibration wins? → A: Measured wins over supplier, and supplier wins over the shipped guideline. Supplier
  data is labelled in every result. (FR-020, FR-022.)
- Q: Who owns the units model? → A: This spec (owner, 2026-11-28). It owns one quantity type: a value or interval
  and a unit from a fixed list, with one canonical unit per dimension. The record and the findings use it, and spec 008
  adds structured measured and limit values to findings on top of it. (FR-049 to FR-061.)
- Q: Do the unit-suffixed fields (`offset_mm`, `angle_deg` and the rest) migrate? → A: No. They stay fixed-unit
  numbers. Any new or changed field uses the quantity type. (FR-058.)
- Q: Where does the quantity type live? → A: In a new shared `common/quantity` contract. `record/common` keeps an
  alias to it. (FR-049, FR-057, FR-061.)

### Session 2026-11-28 (b)

- Q: Does the record describe a part's design parameters? → A: Yes (owner, 2026-11-28, decision bead `bhn-hdy4`).
  Each parameter has one spec: its unit (the quantity type), a min and a max, whether it is an integer, a description,
  and whether it is `editable` by the user or `derived`. A release bundle ships each part's build123d script with a
  parameters file, so users can change parts themselves. CEL rules across parameters belong to spec 002, a standalone
  `model.py` to spec 29, and the bundle's `model/` folder to spec 36. (FR-062 to FR-068.)

## Requirements *(mandatory)*

### Functional Requirements

**Project profile (User Story 1)**

- **FR-001**: The system MUST provide the project-start questions in the prototype's order and wording, less the
  approval question, which now belongs to the gate policy, each with the default it will record. (Source:
  `reference/skills/cad-flow/tests/test_flow_profile.py`; `docs/contract/policy.md:21`; ADR-0003.)
- **FR-002**: Recording the profile MUST write each answer into `flow.profile` of the product record with the
  decision that holds it, and MUST set `asked` for every question to `user` or `asked-accepted-default`.
  (Source: `contracts/record/product.tsp:231`; ADR-0003.)
- **FR-003**: Recording MUST be refused, and MUST change nothing, when a question is neither answered nor accepted,
  or is both. The finding MUST name every such question. (Source: the oracle `Record` cases.)
- **FR-004**: One function MUST decide which questions apply to a product, and both recording and the check MUST use
  it. The printing questions apply only to a product that plans FDM, and the print-in-place clearances only while
  print-in-place is offered. A skipped option MUST be named before any missing answer. (Source: IR-165.)
- **FR-005**: Recording MUST write an accepted design decision that lists every answer with who gave it. It MUST
  refuse an existing or malformed decision id. A second recording MUST replace the profile under its new decision.
  (Source: the oracle `Record` cases; `docs/contract/record-migration.md:47`.)
- **FR-006**: Recording MUST be atomic: a failure in writing the product, the decision or its index MUST leave the
  product and the decisions as they were. (Source: the oracle `Record` cases.)
- **FR-007**: The profile MUST be written through the typed record store. A product file with flow-style mappings MUST
  be read, comments and key order MUST be kept, and two updates of one quoted key MUST leave one key. Strings MUST be
  written quoted. (Source: IR-174; `packages/benchhand-core/src/benchhand_core/record/store.py:5`.)
- **FR-008**: The check MUST report each of these as a finding with the location of the offending value:
  - a missing profile;
  - a profile that cites no decision, or a decision that does not approve, with the approvals reason;
  - a question without an `asked` entry;
  - a default marked accepted that differs from the default.

  The check holds no stage table. From which stage a finding blocks (the prototype's "from specify on" and "a build
  checks at layout at the earliest") comes from the flow's rules in spec 001. (Source: the oracle `Check` and `Gate`
  cases; spec 011 conformance item 7.)
- **FR-009**: The check MUST report each conflict between the profile and the record:
  - FEA off against a strength requirement or an authored FEA case;
  - stack-up off against a critical interface;
  - FEA on against light or no critique;
  - support-free printing against a part that plans supports;
  - a print-in-place joint against declining print-in-place, an unchecked overhang or a required play tighter than
    the clearance;
  - any off or light answer under a safety-critical service class or regulated rigor.

  (Source: the oracle `Conflicts` cases; RULE-05.)
- **FR-010**: No question or guide text MUST offer calibration or a test print as a way to pass a gate. (Source:
  IR-171; RULE-03.)

**Bought-part fidelity (User Story 2)**

- **FR-011**: The part contract MUST let a bought part state the source of its dimensions as one of datasheet,
  measurement or customer, with a reference to the document, measurement or statement. (Source: CAD-libraries D-5;
  RULE-40.)
- **FR-012**: A bought part with an envelope and a recorded dimension source MUST read as `F3-envelope`. The record
  MUST report it as one finding of severity warning, naming the part and its source, and no finding of severity
  error. (Source: RULE-40; IR-031.)
- **FR-013**: A bought part with an envelope and no dimension source MUST NOT clear F3 and MUST give a finding that
  names the missing source. It MUST NOT count as a pass. (Source: RULE-05; constitution V.)
- **FR-014**: A bought part whose record holds a supplier STEP, or a generated STEP that the maker verified, MUST read
  as `F3-as-bought`. The STEP is a frozen artifact with its sha256 and, for a generated one, its provenance.
  (Source: RULE-40; RULE-36.)
- **FR-015**: The record MUST be able to name a supplier STEP by its sha256 and its url without its bytes being in the
  repository, and a record that does so MUST validate. A run fails only for a STEP that was frozen as required
  evidence and is missing or changed. (Source: CAD-libraries D-6; RULE-41.)
- **FR-016**: The record MUST store only the facts of a bought part's fidelity: its dimension source and its supplier
  or verified generated STEP with the sha256. It MUST NOT store a fidelity level, so no stored level can drift from
  its evidence. Each bought part's basis (`F3-envelope` or `F3-as-bought`) and dimension source MUST be readable from
  those facts, so the BOM and the release notes can list every envelope-only part. The BOM column and the release
  listing are Phase 4. (Source: RULE-40; IR-031; owner decision, 2026-11-28, clarification Q3.)
- **FR-017**: The stage fidelity domain `F0` to `F3` of the flow's fidelity rule list MUST stay as it is. The
  bought-part basis MUST qualify an F3 reading, and MUST NOT widen what a rule list may output. (Source:
  `tests/rule_lists.py:29`; spec 001 FR-022, on its branch; owner decision, 2026-11-28, clarification Q3.)

**Supplier calibration (User Story 3)**

- **FR-018**: A calibration whose source kind is supplier MUST validate with no sample count and no measurement
  uncertainty. It MUST still name the published document by url or frozen artifact, with its revision and date.
  (Source: CAD-libraries D-25; RULE-45; `contracts/record/manufacturing-capabilities.tsp:1477`.)
- **FR-019**: A supplier calibration MUST be able to turn a check from UNKNOWN into pass or fail for the
  characteristic and scope it covers. (Source: RULE-45.)
- **FR-020**: A result, finding or packet that relies on a supplier calibration MUST label the figure as supplier data
  in every case. (Source: RULE-45; owner decision, 2026-11-28, clarification Q5.)
- **FR-021**: A supplier figure MUST NOT become a material allowable. The rule that a `supplier_typical` fact is never
  an allowable MUST still hold. (Source: `contracts/record/common.tsp:296`.)
- **FR-022**: Where a measured calibration and a supplier calibration cover the same characteristic and scope, the
  measured one MUST win. A supplier calibration MUST win over the shipped guideline. (Source: owner decision,
  2026-11-28, clarification Q5.)

**Product identity (User Story 4)**

- **FR-023**: The product contract MUST gain one optional `identity` group with four optional fields: `title`,
  `maker` (the manufacturer or author, in one field), `contact` and `licensor`. (Source: CAD-libraries D-36; owner
  decision, 2026-11-28, clarification Q2.)
- **FR-024**: An absent identity field, or an absent `identity` group, MUST mean unknown. Readers MUST report it as
  unknown and MUST NOT write a placeholder value. (Source: IR-233; RULE-05; owner decision, 2026-11-28.)
- **FR-025**: Each identity field MUST be one non-blank line of text. (Source: the contract's existing `text` rule.)
- **FR-026**: The identity fields MUST be separate from the product `id` and from `license`. `license` states the
  terms. The licensor states who grants them. (Source: `contracts/record/product.tsp:17`.)

**Approval manifest hash (User Story 5)**

- **FR-027**: A gate decision's approval MUST be able to carry an optional `manifest_sha256` beside its approval scope.
  A decision without one MUST stay valid. (Source: CAD-libraries D-31; ADR-0019.)
- **FR-028**: `manifest_sha256` MUST be the sha256 of the sealed version manifest the approver saw, in the form of the
  record's other sha256 values. It MUST need the decision's `version`. (Source: D-31;
  `contracts/record/product.tsp:326`.)
- **FR-029**: When the sealed manifest of the decision's version is available, a hash that differs from it MUST give a
  finding of severity error that names both hashes. (Source: D-31; constitution V; Assumption A-7.)
- **FR-030**: When no sealed manifest is available, the hash MUST be reported as unverified, never as matching.
  (Source: RULE-05; Assumption A-7.)

**FreeCAD environment pins (User Story 6)**

- **FR-031**: The `freecad` environment of the provider manifest MUST accept an optional `addons` list, each entry a
  url and a commit. The commit MUST be a full 40-hex git commit id, never a branch, a tag or an abbreviated id, and the
  url MUST be https. (Source: CAD-libraries D-45, D-8; `docs/design-plan.md:690`; owner decision, 2026-11-28,
  clarification Q4.)
- **FR-032**: The `freecad` environment MUST accept an optional `lock`: a path inside the provider package and the
  sha256 of the file at that path. A `lock` MUST carry both. The file MUST be a requirements file with per-package
  hashes, and the sha256 MUST cover exactly its bytes. (Source: D-45; owner decision, 2026-11-28, clarification Q4.)
- **FR-033**: A manifest with no `addons` and no `lock` MUST stay valid. (Source: `docs/contract/versioning.md`,
  additive changes.)

**Annotation set (User Story 7)**

- **FR-034**: A new record contract MUST describe one annotation set per part and per assembly, holding groups,
  callout targets, a material for each body, surface finish, notes, weld callouts and the numbered assembly order.
  Phase 2 publishes the contract and its record rules. Phase 4 builds the derivation and its consumers. (Source:
  `docs/design-plan.md:386-396`; catalogue `annotation-set`; owner decision, 2026-11-28, clarification Q1.)
- **FR-035**: Groups MUST cover the assembly tree and a sourcing group for every part: make, buy or existing. Fasteners
  and purchased hardware MUST go in buy, and reference and construction geometry in their own group. (Source:
  `docs/design-plan.md:388`.)
- **FR-036**: A callout target MUST be a part or a recognised feature (hole, thread, slot, fit, sealing face), with a
  label made of the part number, name, material and finish. (Source: `docs/design-plan.md:389`.)
- **FR-037**: A material in the set MUST be the record's material for that body. A disagreement MUST be a finding.
  (Source: `docs/design-plan.md:390`; constitution VI.)
- **FR-038**: Surface finish MUST be recordable per part and per face, as a roughness value or a named process.
  Notes MUST be recordable per set and per group, and a weld callout per welded joint. (Source:
  `docs/design-plan.md:391-392`.)
- **FR-039**: The assembly order MUST be numbered steps, each naming the parts it adds and the fasteners with their
  torque. (Source: `docs/design-plan.md:393`.)
- **FR-040**: Every part, occurrence, feature, interface and step that the set names MUST resolve in the record. A
  dangling reference MUST be a finding that names the entry and what it points at. (Source: constitution V.)
- **FR-041**: The set MUST separate what the user edited from what the tools derived, so that deriving it again keeps
  the user's edits. The edits are authored record, and the derived content is disposable. (Source:
  `docs/design-plan.md:386`; constitution VI; owner decision, 2026-11-28, clarification Q1.)
- **FR-042**: A record with no annotation set MUST stay valid. (Source: additive change.)

**Across all changes**

- **FR-043**: Each contract change MUST be made in the TypeSpec source, with the generated schemas, models, types and
  docs regenerated and the tests added in one change. Nobody MUST hand-write a copy of a shape. (Source: ADR-0017;
  constitution II.)
- **FR-044**: Each changed contract MUST raise its minor version, and the breaking-change check MUST report nothing.
  (Source: `docs/contract/versioning.md`.)
- **FR-045**: Each new or changed shape MUST carry examples that validate, and its conformance fixtures MUST be
  generated. (Source: `docs/contract/versioning.md`.)
- **FR-046**: Every record that validates now MUST validate unchanged after these changes, with no migration step and
  no change to the record version. (Source: `docs/contract/record-migration.md`.)
- **FR-047**: Every new check MUST report through the shared finding contract, with the location of the offending
  value, and a malformed input MUST give a named finding, never a crash. (Source: RULE-08;
  `contracts/common/finding.tsp`.)
- **FR-048**: Tests MUST port the oracle cases for the profile and MUST use synthetic data. (Source:
  constitution IX and X; RULE-22.)

**Units model (User Story 8)**

The owner decided on 2026-11-28 that this spec owns the units model. Spec 008 adds structured measured and limit
values to findings and depends on the type defined here.

- **FR-049**: The record MUST have one quantity type: a single value, or a closed interval, and a unit from one fixed
  list. It MUST be the type of every dimension, load, tolerance and limit that carries a unit, in the record and in
  findings. The contracts MUST NOT hold a second quantity type. The type exists now as `quantity` of
  `contracts/record/common.tsp:178`, with its key `units`, and moves to `common/quantity` (FR-061). (Source: owner
  decision, 2026-11-28; Current state.)
- **FR-050**: The unit list MUST be closed and each unit MUST have exactly one dimension. Each dimension MUST have one
  canonical unit, as in the table below. The 40 units of `contracts/record/common.tsp:124` stay. (Source: owner
  decision, 2026-11-28.)
- **FR-051**: Every unit MUST have an exact conversion to its canonical unit, as the table gives it: a positive factor
  for every unit except `deg_C`, which also has an offset. Adding a unit MUST need a dimension, a factor and a minor
  version bump of the contract. Removing or renaming one MUST be a major bump. (Source: `docs/contract/versioning.md`.)
- **FR-052**: A quantity MUST state its unit in its own `units` key. No default unit exists, and no unit is read from
  the field's name or from a neighbouring field. A bare number where a quantity is required MUST be refused. (Source:
  RULE-05; `reference/skills/cad-record/tests/test_schema_manufacturing.py:126`.)
- **FR-053**: Each field that takes a quantity MUST declare the dimension it expects, in its contract. Validation MUST
  give a finding of code `record.unit_dimension_mismatch` when the unit's dimension differs. The finding names the
  field, the unit and the expected dimension. (Source: owner decision, 2026-11-28; RULE-08.)
- **FR-054**: A unit that is not on the list MUST give a finding of code `record.unit_unknown` that names the field and
  the unit. The value MUST NOT be converted, guessed or read as mm, and the check MUST NOT crash. (Source: owner
  decision, 2026-11-28; RULE-08; the `inch` case of `test_schema_manufacturing.py:129`.)
- **FR-055**: The record service MUST offer one conversion of a quantity to the canonical unit of its dimension. The
  conversion MUST convert both ends of an interval and MUST keep their order. It MUST NOT rewrite a stored value:
  the record keeps the unit the author stated. (Source: owner decision, 2026-11-28; constitution VI.)
- **FR-056**: A comparison of two quantities MUST convert both to the canonical unit first. A comparison across
  dimensions MUST give UNKNOWN with a finding, never pass or fail. (Source: RULE-05; RULE-34.)
- **FR-057**: Findings MUST use the same quantity type for their measured and limit values. The record's finding
  already does for `measured`. The shared `common/quantity` contract makes the type referable from `common/` without
  a copy, so spec 008 can add structured measured and limit values to the shared finding contract. This spec adds no
  field to that contract. (Source: owner decision, 2026-11-28; `contracts/common/finding.tsp:14`.)
- **FR-058**: An existing field that carries its unit in its name (`_mm`, `_deg`, `_n`, `_pct`, `_rad`, `_mm3`) MUST
  stay a fixed-unit number and MUST NOT migrate. Its suffix names its unit, and validation MUST NOT read its value as
  any other unit. Any new or changed field in a contract this spec changes MUST use the quantity type, not a unit
  suffix. (Source: owner decision, 2026-11-28; FR-046.)
- **FR-059**: The unit table MUST have one source. A test MUST fail when the contract's unit list and the table differ,
  and when a listed unit lacks a dimension or a factor. (Source: owner decision, 2026-11-28; the oracle's
  `test_units_enum_and_module_units_are_one_list`.)
- **FR-060**: The units rules MUST NOT reject a quantity that validates now, unless its unit has the wrong dimension
  for its field. Such a quantity MUST give the finding of FR-053. (Source: FR-046; RULE-08.)
- **FR-061**: The quantity and its unit list MUST be defined once, in a new shared `common/quantity` contract. The
  `quantity` and `units` definitions of `record/common` MUST stay as aliases that refer to it, so every record that
  validates now still validates and every reference to them still resolves. `common/` contracts MUST NOT depend on
  `record/`. The moved definitions MUST keep their shape, and the new contract and the changed `record/common` MUST
  follow `docs/contract/versioning.md`. (Source: owner decision, 2026-11-28; FR-044, FR-046.)

The table of dimensions. The factor multiplies a value in the listed unit to give the canonical unit.

| Dimension | Canonical unit | Other listed units (factor) |
|---|---|---|
| length | `mm` | `um` (0.001), `m` (1000) |
| area | `mm2` | none |
| volume | `mm3` | none |
| plane angle | `deg` | `rad` (180/pi) |
| force | `N` | `kN` (1000) |
| torque | `N_m` | `N_mm` (0.001) |
| pressure and stress | `MPa` | `GPa` (1000), `bar` (0.1) |
| mass | `g` | `kg` (1000) |
| density | `kg_m3` | `g_cm3` (1000) |
| temperature | `K` | `deg_C` (offset 273.15, factor 1) |
| time | `s` | `min` (60), `h` (3600), `d` (86400) |
| frequency and rotation rate | `Hz` | `rpm` (1/60) |
| speed | `mm_s` | `m_s` (1000) |
| energy | `J` | none |
| energy per length | `J_m` | none |
| energy per area | `kJ_m2` | none |
| power | `W` | `kW` (1000) |
| thermal conductivity | `W_m_K` | none |
| thermal expansion | `per_K` | `um_m_K` (0.000001) |
| ratio | `dimensionless` | `percent` (0.01) |
| cycle count | `cycles` | none |
| count | `count` | none |

**Design-parameter specs (User Story 9)**

The owner decided on 2026-11-28 (decision bead `bhn-hdy4`) that the record describes each part's design parameters,
so a release can ship the part's build123d script with a parameters file that a user may change.

- **FR-062**: The part contract MUST gain an optional `parameters` map that holds one design-parameter spec per
  parameter, keyed by the name the part's script gives it. (Source: owner decision, 2026-11-28, `bhn-hdy4`.)
- **FR-063**: A parameter spec MUST hold a description, a default, a min and a max, whether the parameter is an
  integer, and whether it is `editable` (the user may change it) or `derived` (the script computes it from other
  parameters). The default, min and max MUST each be a single-value quantity (FR-049), and their units MUST share one
  dimension. A spec MUST NOT use a unit-suffixed field (FR-058). (Source: `bhn-hdy4`; FR-049; FR-058.)
- **FR-064**: Validation MUST give a finding of severity error that names the part, the parameter, the default and the
  range when the default lies outside min to max. It MUST give one when min is above max, and one when an integer
  parameter's default, min or max is not a whole number in its stated unit. The comparison MUST be made in the
  canonical unit (FR-055, FR-056). (Source: `bhn-hdy4`; RULE-08.)
- **FR-065**: When a spec's default, min and max do not share one dimension, validation MUST give the finding of
  FR-053, and the range check of FR-064 MUST report UNKNOWN, never pass. (Source: FR-056; RULE-05.)
- **FR-066**: A part with no `parameters`, and a parameter of the script that has no spec, MUST stay valid. The change
  is a minor bump with no migration. Whether a release needs a spec for every parameter is spec 36's. (Source:
  FR-044; FR-046; `bhn-hdy4`.)
- **FR-067**: Validation MUST check each parameter spec by itself. A rule across parameters, such as a hole that must
  stay clear of a boss, belongs to spec 002's CEL rules. (Source: `bhn-hdy4`.)
- **FR-068**: The record service MUST return a part's parameter specs as one list of name and spec, so the parameters
  file of the release (spec 36) and the standalone script (spec 29) read them from the record and copy no shape.
  (Source: `bhn-hdy4`; ADR-0017.)

### Key Entities

- **Project profile**: the answers to the project-start questions, each with its provenance, and the decision that holds
  them.
- **Project-start question**: one question with its default, the field it fills, and the rule for when it applies.
- **Dimension source**: where a bought part's dimensions came from, as datasheet, measurement or customer, with a
  reference.
- **Fidelity basis**: `F3-envelope` or `F3-as-bought`, the qualifier of a bought part's F3 reading.
- **Supplier calibration**: a calibration whose source kind is supplier: a figure, its scope and the published document
  it comes from.
- **Product identity**: the title, manufacturer or author, contact and licensor of the product.
- **Approval manifest reference**: the sha256 of the sealed manifest a decision's approver saw.
- **Addon pin**: a FreeCAD addon's url and commit.
- **Python lock**: a hashed list of the pure-Python dependencies of the pinned addons.
- **Annotation set**: groups, callout targets, materials, finishes, notes, weld callouts and the assembly order of one
  part or assembly.
- **Quantity**: a value or a closed interval with a `units` key that names one unit of the fixed list.
- **Dimension**: the kind of thing a unit measures, such as length or force. Each unit has exactly one.
- **Canonical unit**: the one unit of a dimension that comparisons and conversions use.
- **Unit-suffixed scalar**: an existing field such as `x_mm` whose name states its unit and whose value is a bare
  number.
- **Design-parameter spec**: one parameter of a part's script: its description, its default, min and max as
  quantities of one dimension, whether it is an integer, and whether it is editable or derived.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: Every case of the two profile oracle files (`test_flow_profile.py` and `test_flow_profile_gate.py`) has a
  ported test or a recorded reason it does not apply, and all ported tests pass.
- **SC-002**: A machining-only product records its profile with 0 printing questions asked or required, and a printing
  product with 1 unanswered printing question is refused with that question named.
- **SC-003**: Of three bought parts (envelope with a source, supplier STEP, envelope with no source), the first reads as
  `F3-envelope` with exactly 1 warning, the second as `F3-as-bought` with 0 warnings, and the third as not cleared
  with 1 finding.
- **SC-004**: A check that reports UNKNOWN with no calibration reports pass or fail with a supplier calibration, and
  its result names supplier data in 100% of such cases.
- **SC-005**: A product with identity fields and one without both validate, and a reader returns 4 values for the
  first and 4 unknowns for the second.
- **SC-006**: A decision whose manifest hash differs from the sealed one in a single hex digit gives 1 blocking finding.
  A matching hash gives 0.
- **SC-007**: A FreeCAD manifest with 2 addons and a lock validates. The same manifest with 1 commit replaced by a branch
  name is refused with that addon located.
- **SC-008**: In a fixture assembly, removing 1 part makes the check report one dangling-reference finding for every
  annotation entry that named it, and for none other.
- **SC-009**: 100% of the records, examples and fixtures that validate before the change validate after it, with 0
  migrations.
- **SC-010**: The breaking-change check reports 0 breaking rules across the changed contracts, and each changed contract
  shows one minor version bump.
- **SC-011**: All 40 listed units have a dimension and a conversion in the table, and the contract's unit list and the
  table differ in 0 units. Converting a value to the canonical unit and back gives the value within a relative error of
  1e-12 for every unit.
- **SC-012**: A field given a unit of the wrong dimension, and a field given an unlisted unit, each give 1 finding with
  its own code and its location, and 0 crashes. A comparison across dimensions gives UNKNOWN in 100% of cases.
- **SC-013**: 0 fields of the contracts this spec changes carry a new unit suffix, and 0 existing unit-suffixed fields
  change shape.
- **SC-014**: `common/quantity` defines the quantity and the unit list, `record/common` holds only aliases to them, and
  0 definitions of either exist elsewhere. The records, examples and fixtures that validate before the move validate
  after it.
- **SC-015**: A part with 3 parameter specs validates. A default 1 unit outside its range, a reversed range and a
  non-integer default of an integer parameter each give 1 error finding that names the parameter. A default in `m`
  against a range in `mm` is compared in mm.

## Assumptions

- **A-1**: Each change is additive and optional. Records, manifests and decisions written before it stay valid, so
  no record version change and no migration is needed.
- **A-2** to **A-6** and **A-8** were assumptions until the owner's clarification of 2026-11-28. They are now
  requirements: FR-016, FR-017, FR-022, FR-023, FR-024, FR-031, FR-032, FR-034 and FR-041. The annotation set is split
  into the user's edits (authored record) and derived content (disposable, constitution VI).
- **A-7**: A mismatched manifest hash blocks the approval. A hash with no sealed manifest to compare is reported as
  unverified. Sealing and verifying a version (version snapshots) are not built here, so the comparison runs only
  where a sealed manifest is available.
- **A-9**: Question 4 of the prototype (printer, nozzle, filament, bed) fills no profile field in the oracle. Its
  answer belongs to the machine profile (IR-176), a separate capability. The profile neither records it nor blocks on
  it.
- **A-10**: The check reads the profile and the record through the record store. The tools `project.questions`,
  `project.record_profile` and `project.check_profile` are Phase 3. Spec 011 owns their descriptors and the
  middleware chain, and they wrap the functions this spec builds. This spec describes no descriptor and no
  middleware.
- **A-11**: The canonical unit of each dimension that the owner did not name is a proposal.
  - Mass is `g`, density `kg_m3`, rotation rate `Hz`, speed `mm_s` and thermal expansion `per_K`.
  - `cycles` and `count` are two separate dimensions.
  - The owner named `mm`, `N`, `N_m`, `MPa`, `deg`, `s` and `K`.
  - The owner may change the rest when approving the table, before the plan step.
- **A-12**: The key of the quantity stays `units`, as in the published contract, so no record changes. The unit tokens
  stay as published (`N_m` for N·m, `deg` for the degree sign).
- **A-13**: The units model has no catalogue capability yet. The tasks step records it against this spec, and the
  catalogue gains an entry then.
- **A-14**: The parameter spec holds the default, because the range check of FR-064 needs it in the record. The
  script's `PARAMS` defaults and the record's defaults are compared by the build kernel (spec 29), which reads
  `model.py`. The core never imports or runs a part script. A parameter spec describes one number. A list-valued
  `PARAMS` entry, such as a point, has no spec in this change.

## Out of scope

- **Assembly occurrences, roles and structure** belong to spec 006: the occurrence, its `role`, `make_buy: existing`,
  the place step kind, test coupons and the assembly steps themselves. The annotation set refers to them by
  identifier and does not define them.
- **Shared-part references** are Phase 4 (`docs/design/shared-parts.md`, on branch `register/shared-parts`).
- **The part-source provider kind**, the supplier STEP import, the standards-parts data and the SDK thread helper are
  Phase 4 (RULE-36, RULE-41, RULE-42). This spec gives the record side only.
- **The detail-gate check that reads the fidelity basis**, the BOM column and the release listing of envelope-only
  parts are Phase 4 (IR-031, IR-233).
- **Product documents, build guide and manifest writers** that read the identity fields are Phase 4 (IR-233,
  beads `bhn-d94`, `bhn-0wy`, `bhn-dd1`, `bhn-c3q`).
- **The FreeCAD provider, its addon installation and the geometry comparison test** are Phase 4 (D-8). This spec gives
  the manifest contract only.
- **Gate approval scope, the decision writer and `changed_since_approval`** belong to the approvals work (AP-1 to AP-9).
  The manifest hash waits on `AP-5`.
- **Gate policy and the key-gates profile** (IR-061) belong to spec 001.
- **Structured measured and limit values on the shared finding contract** belong to spec 008. This spec gives it the
  type and adds no field to `common/finding`.
- **Showing units** in documents, drawings and the UI, a locale, and inch or other non-listed units are out. An unlisted
  unit is refused (FR-054).
- **Dimensional analysis inside CEL expressions** belongs to spec 002.
- **Temperature differences** have no unit on the list and are not added here.
- **The default machine and the machine profile** (IR-176) belong to the machine-profile capability.
- **The sheet-metal unfold trial** that consumes supplier K-factors is Phase 4 (D-46).
- **The existing-equipment dimension range and basis** belongs to the existing-equipment capability. The dimension
  source here applies to bought parts only.
- **Rules across design parameters** belong to spec 002, **a standalone `model.py`** to spec 29 (the build kernel
  interface), and **the bundle's `model/` folder**, its parameters file and its rebuild to spec 36 (`bhn-hdy4`).

## Current state

What `main` has at `bb817137`:

- **Profile contract.** `flow.profile` and its `asked` provenance are published (`contracts/record/product.tsp:231`),
  and so is `storage.results_in_git`. Migration removes the prototype's `human_approval`
  (`packages/benchhand-core/src/benchhand_core/record/migrate/product.py:5`).
- **Profile rule.** Validation already refuses a flow profile that cites a decision which is not approving
  (`packages/benchhand-core/src/benchhand_core/record/rules/decisions.py:25`).
- **No profile code.** No questions, writer or check exist. The reference map plans their home
  (`docs/architecture/reference-map.yaml:384`). The oracle is under `reference/skills/cad-flow/tests/` and
  `reference/skills/cad-record/tests/`.
- **Part contract.** Version 1.2.0. `make_buy` is `make` or `buy` (`contracts/record/part.tsp:140`), and a purchase has
  an identity or a designation (`contracts/record/part.tsp:367`). It has no fidelity basis and no dimension source.
- **Source contract.** `source.kind` already lists `supplier` (`contracts/record/common.tsp:248`), and a sha256 needs an
  artifact path, so a STEP named only by hash and url is not expressible.
- **Calibration contract.** A calibration needs a sample count of at least 1
  (`contracts/record/manufacturing-capabilities.tsp:1477`), which a supplier's published figure cannot give.
- **Product contract.** Version 1.0.0 with `id` and an SPDX `license`, and no title, maker, contact or licensor
  (`contracts/record/product.tsp:17`). A freeze already records `manifest_sha256`
  (`contracts/record/product.tsp:326`).
- **Decision contract.** Version 1.0.0. A gate decision has `approval` with a channel, `by` and `quote`, and no approval
  scope yet (`contracts/record/decision.tsp:59`). The scope is block AP-5.
- **Provider manifest.** Version 1.0.0. The `freecad` environment is `{kind: freecad}` and nothing else
  (`contracts/provider/manifest.tsp:59`).
- **Annotations.** No contract exists (`docs/architecture/capabilities.yaml:1247`).
- **Fidelity.** Stage fidelity `F0` to `F3` is a rule-list output (`tests/rule_lists.py:29`).
- **Versioning.** `docs/contract/versioning.md` states the additive rule and the breaking-change check.
- **Units.** `record/common` has one `quantity` (a value, or a closed interval, and `units`) and a closed `units` list
  of 40 names (`contracts/record/common.tsp:124`, `:178`). It is used by calibrations, guidelines, requirements,
  selection and the record finding's `measured` (for example `contracts/record/manufacturing-capabilities.tsp:1459`).
  The list's comment says the prototype's `manufacturing_intent.UNITS` gave each unit its dimension and conversion.
  That table is not in `reference/`, and the core has only a temperature reading
  (`packages/benchhand-core/src/benchhand_core/record/evidence/joints.py:84`). So no dimension table, conversion or
  dimension check exists.
- **Unit suffixes.** At least 34 distinct field names carry a unit in their name and hold a bare number, such as
  `offset_mm`,
  `angle_deg`, `margin_mm`, `force_n`, `fast_band_pct` and `angular_deflection_rad`. The last is in radians, which is
  not the canonical angle unit.
- **Shared finding.** `common/finding` has no measured or limit value (`contracts/common/finding.tsp:14`).
- **Design parameters.** A part's parameters exist only as the `PARAMS` defaults of its `model.py`, with no unit, range
  or editability (for example `reference/examples/lamp-arm/hw/parts/LMP-0003/model.py:35`). The part contract has no
  parameter field.

## Existing work and boundaries

Open `bhn` beads and register entries that touch this spec, with the requirements they cover:

| Item | Covers | Fits as one task |
|---|---|---|
| IR-165 (applicability of start questions) | FR-004 | Yes, with FR-004 tests. |
| IR-171 (no test-print offer) | FR-010 | Yes, a guide-text test. |
| IR-174 (profile writer and flow-style input) | FR-007 | Yes, store tests. |
| IR-166 (profile read by stage guidance) | none here | No. The flow engine reads the profile (spec 001). |
| IR-061, bead `bhn-ice` (key-gates) | none here | No. Spec 001. |
| IR-176 (no default machine) | none here | No. Machine profile. |
| IR-031 (F3 as bought) | FR-011 to FR-017 | The record side only. The check and the release listing are Phase 4. |
| RULE-40 | FR-011 to FR-017 | See IR-031. |
| RULE-41 | FR-015 | Yes, as part of the supplier STEP naming. |
| Bead `bhn-1fn` (warn about supplier STEP terms) | FR-015 | Yes. A docs task that states RULE-41 and RULE-42. |
| RULE-45 | FR-018 to FR-022 | Yes. |
| Bead `bhn-d94`, IR-233 (fields the schema lacks) | FR-023, FR-024 | The contract fields are here. The build-guide fix is Phase 4. |
| Bead `bhn-0wy` (okh.toml unknown keys) | FR-024 | No. Phase 4 release writer. |
| Bead `bhn-0mn` (AP-5 approval scope) | FR-027 dependency | No. Approvals work. |
| IR-157 (exploded view from the annotation set) | FR-034 consumer | No. Phase 4. |
| Units model (owner, 2026-11-28) | FR-049 to FR-061 | No bead exists. Splits into several tasks: the unit table, the conversion, the dimension check, and the contract declaration of expected dimensions. |
| Decision bead `bhn-hdy4` (parametric output) | FR-062 to FR-068 | No. A decision bead. The record part is one task here; specs 002, 29 and 36 take the rest. |

No open bead exists for the fidelity levels, the supplier calibration source, the FreeCAD pins, the manifest hash, the
annotation set, the units model or the design-parameter specs. The tasks step creates them.

## Open questions and dependencies

No clarify question is open. The owner answered the last two, on the unit-suffixed fields and on the home of the
quantity type, on 2026-11-28 (see Clarifications).

Dependencies:
- The catalogue question `annotation-set-phase` is answered (see Clarifications): Phase 2 publishes the contract.
  The catalogue and `docs/architecture/layers.md:155` still list it as open, and the owner's decision closes it.
- Spec 011 (`011-tool-contract-middleware`) owns the tool descriptors and the middleware chain (validation, policy,
  audit, provenance, cache, telemetry). The Phase 3 tools that wrap this spec's functions are its descriptors. This
  spec depends on it only for that wrapping.
- Spec 006 supplies the occurrence, role and assembly step identifiers that the annotation set refers to.
- The approvals work supplies the approval scope (AP-5) that the manifest hash sits beside.
- Version snapshots supply the sealed manifest that the manifest hash is checked against.
- Spec 002 generates the rule scopes from these contracts, so a changed contract reaches the rule lists with no
  extra step.
- Spec 007 hosts the record validation these checks join.
- Spec 008 adds structured measured and limit values to findings and depends on the quantity type of FR-049.

## Conformance with spec 011

Checked against the 12 items of `011-conformance-checklist.md`. This spec owns no tool, so items 1 to 5 and 8 to 12
have nothing to meet. The three tools named in A-10 are spec 011's descriptors.

- Item 6 (no validation, stage check, audit, provenance, cache or telemetry requirement of its own): the spec has none.
  Its record checks are record-rule findings, not middleware.
- Item 7 (no stage, gate or mode logic of its own): FR-008 held a per-stage blocking table. It now reports findings and
  leaves the stage to spec 001. FR-012 and FR-029 gave a gate or approval effect. They now state a finding severity.
- Item 11: no requirement uses an audit entry as an input.
