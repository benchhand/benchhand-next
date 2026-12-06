<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# Feature Specification: Selection, change impact and re-checks

**Feature Branch**: `specs/013-selection-change-impact`

**Created**: 2026-12-03

**Status**: Draft

**Input**: User description: "Platform spec 22 of the owner's list (phase-2), Selection, change impact and
re-checks. It covers the `selection-assessment`, `change-impact` and `design-recheck` capabilities and their
tools `selection.assess`, `flow.impact`, `recheck.stamp` and `recheck.verify`."

A design record changes all the time. Three questions follow each change, and this spec answers them:

- **Is the material, process and architecture choice still sound?** The selection assessment compares each
  part's candidates against the use case and the requirements, and says which may be the final choice. Its
  digest says whether a recorded assessment read the current inputs.
- **What does the change affect?** Change impact compares two states of the record over its dependency domains.
  It says which subjects changed in which domain, which obligations and evidence went stale, which evidence is
  only a carry-forward candidate, whether the selection inputs changed, and which earlier checks must run again.
- **Was the staged design rechecked before it was committed?** A recheck stamp binds the evidence of a staged
  record to the gate transition it was checked at, and verify refuses a commit whose stamp is missing or stale.

In the prototype the agent wrote the selection digest by hand, and a new project needed a placeholder digest
before its first valid run (IR-077, IR-083). Selection matched results on too little identity and counted a
rejected alternative's evidence (IR-065, IR-070). Recheck stamps compared dates (IR-087).

Actors:

- **The user** chooses the material and process, and approves gates.
- **The agent** calls the assessment, impact and recheck services, and follows their findings.
- **The flow engine** (spec 001) calls the selection digest refresh at each stage advance.

## Clarifications

### Session 2026-12-03

- Q: What does the selection digest refresh do at a stage advance? → A: It re-runs the assessment on the
  current record and records the result with the digest it read. A confirmed choice whose inputs changed is
  reported reopened and is never restamped. (FR-002, FR-003)
- Q: Does this spec deliver `design-recheck` (stamp and verify) in Phase 2? → A: Yes. The services land in
  Phase 2 and the tools bind in Phase 3, and this spec resolves the open question `no-phase` for recheck.
  Installing a git hook stays out of scope. (US6, FR-032 to FR-038)
- Q: Who writes the lowered `recheck_from` that impact proposes? → A: Spec 001's flow engine applies the
  proposal at the next transition, lowering only, with a decision record. Impact only proposes. (FR-026,
  FR-043)
- Q: Where is the line between this spec and the approvals spec (list item 16) for the approved items a change
  affects? → A: This spec gives the change set: the changed subjects and domains, and the additions. The
  approvals spec owns the CEL affected-items rule, the item fingerprints and `changed_since_approval`. (FR-027)
- Q: Should the flow read a selection-currency fact before `layout_freeze`? → A: Yes. An optional `current`
  fact on `SelectionFacts`, guarded with `has()` per spec 001 FR-060, which `layout_freeze` requires. Spec 001
  owns the contract change, and this spec produces the fact. (FR-044)

## User Scenarios & Testing *(mandatory)*

### User Story 1 - The flow refreshes the selection digest itself (Priority: P1)

The flow engine advances a stage and calls this spec's refresh service. The service assesses the selection on
the current record and records the assessment with the digest of the inputs it read. A new project needs no
placeholder digest, and nobody edits the selection record by hand.

**Why this priority**: Spec 001 runs on a stub hook until this lands (bead `bhn-58gb`, lead 001-Q6). IR-077 and
IR-083 close only with it.

**Independent Test**: Take an empty synthetic project from `intent` to `layout` through the flow services, with
no placeholder selection record or digest. After each advance, the recorded digest equals the digest of the
current selection inputs.

**Acceptance Scenarios**:

1. **Given** a new project with no assessment recorded, **When** the flow advances, **Then** the refresh records
   an assessment whose digest matches the current inputs, and no placeholder is written or read.
2. **Given** a recorded assessment, **When** only a part's colour changes and the flow advances, **Then** the
   recorded digest is unchanged, because colour is not a selection input.
3. **Given** a confirmed choice whose inputs changed, **When** the flow advances, **Then** the refresh does not
   record the confirmation as current. The choice is reported reopened, and the next human gate confirms it.
4. **Given** a record that fails its schema, **When** the refresh runs, **Then** it gives a named finding, writes
   nothing, and the advance gets the finding.
5. **Given** a recorded assessment whose digest differs from the current one, **When** the flow reaches
   `layout_freeze`, **Then** the selection-currency fact is false and the gate does not pass.

---

### User Story 2 - The agent gets an honest selection report (Priority: P1)

The agent asks for the selection assessment. For each decision it gets the candidates, each requirement's result
per candidate (pass, fail, unknown or not applicable), the missing use-case facts that could change the choice,
and the recommendation. A candidate is final only when every mandatory requirement passes on evidence that fits
the candidate's full identity.

**Why this priority**: The concept gate reads the selection, and six register entries are false passes or
crashes in it.

**Independent Test**: Port the prototype's selection cases (`reference/skills/cad-record/tests/test_selection.py`,
37 cases) and the register acceptance tests of IR-065, IR-066, IR-067, IR-070 and IR-080, and run them against the
service on synthetic records.

**Acceptance Scenarios**:

1. **Given** an unassessed use case, **When** the selection is assessed, **Then** the recommendation is
   conditional, and each missing fact that could change the choice or safety names its question.
2. **Given** two shops with the same operation and alloy, **When** one shop's approval is offered for the other,
   **Then** it is refused (IR-065).
3. **Given** a requirement covered only by a rejected alternative, **When** coverage is assessed, **Then** the
   requirement is open (IR-070).
4. **Given** a proposed candidate with no part record yet, **When** it is assessed, **Then** it is judged on its
   own declared evidence and not reported missing (IR-066).
5. **Given** a printed translucent diffuser and a printed see-through window, **When** they are assessed, **Then**
   the diffuser stays a candidate and the window does not (IR-067).
6. **Given** a list-valued primary role, **When** the selection is assessed, **Then** it gives a schema finding
   and no crash (IR-080).
7. **Given** any input, **When** the selection is assessed, **Then** the record on disk is byte-identical
   afterwards.

---

### User Story 3 - The agent gets what a change affects (Priority: P1)

The agent changes the record and asks what the change affects, against a sealed version or against an earlier
state. It gets the changed domains of each subject, the stale obligations and evidence with the domains that
made them stale, the evidence that is only a carry-forward candidate, and whether the selection inputs changed.
Nothing is written to the record.

**Why this priority**: Scoped reapproval (ADR-0019), the recheck threshold and Phase 4 release (IR-053) read
this result.

**Independent Test**: Port the prototype's impact cases (`reference/skills/cad-record/tests/test_impact.py`,
61 cases): sealed grade, route and orientation variants of a synthetic record make exactly the dependent
obligations and evidence stale.

**Acceptance Scenarios**:

1. **Given** a grade change, **When** impact is computed, **Then** the engineering, fit, support and test
   obligations of that part are stale and its geometry read-back is not.
2. **Given** a colour change, **When** impact is computed, **Then** only a check family that declares
   `appearance` goes stale.
3. **Given** evidence whose inputs did not change, **When** impact is computed, **Then** it is listed as a
   carry-forward candidate, with a note that it is a candidate only. Evidence with no dependency metadata is
   stale as `unrecorded`.
4. **Given** no change, **When** impact is computed, **Then** the result is "no impact".
5. **Given** a materials change since a built version, **When** impact is computed against that version,
   **Then** it reports the material domain, the stale creep obligation and a changed selection. It writes
   nothing to the record.

---

### User Story 4 - A change reopens the right checks and approvals, not the stage (Priority: P2)

After a change, the impact result says from which stage the checks must run again, and gives the change set
that the approvals spec reads to find the approved items it touched. The stage stays where it is. After design
freeze, it names the affected parts and their dependents for the engineering change.

**Why this priority**: ADR-0019 depends on it, but the approvals spec owns the approval state, so this story
delivers the inputs and the proposed recheck threshold, which spec 001's flow engine applies.

**Independent Test**: A change to one of two approved interfaces gives a change set that names only that
interface. An orientation change at `analysis` proposes a recheck from `detail`, and never proposes a later
recheck threshold than the recorded one.

**Acceptance Scenarios**:

1. **Given** a record at `analysis` with `recheck_from: layout`, **When** an orientation changes, **Then** the
   proposed recheck threshold stays `layout` and `flow.stage` is not proposed to move.
2. **Given** a use-case purpose change, **When** impact is computed, **Then** the proposed recheck threshold is
   `intent`, and `flow.stage` is not proposed to move.
3. **Given** a frozen design, **When** a part changes, **Then** impact names that part and every part that
   depends on it as the engineering change's affected parts.
4. **Given** a new part, **When** impact is computed, **Then** it is an addition and no earlier stage's
   approval is reported reopened.

---

### User Story 5 - A changed guideline set stales only the parts it applies to (Priority: P2)

A project or shipped guideline set changes. Only the parts whose capability profile and material the set applies
to get a changed `source` fingerprint, and no other domain changes.

**Why this priority**: A guideline edit is frequent, and staling every part hides the parts that matter.

**Independent Test**: Port `test_guideline_staleness.py` (15 cases) and `test_guideline_material_staleness.py`
(13 cases) as impact cases.

**Acceptance Scenarios**:

1. **Given** a set scoped to material A, **When** it is edited, **Then** a part of A goes stale and a part of B
   stays fresh.
2. **Given** a part with no material, or a material missing from the record, **When** any set of its profile
   changes, **Then** it goes stale.
3. **Given** a set that cannot apply, **When** it is edited, **Then** no fingerprint changes.

---

### User Story 6 - A commit of design changes carries a current recheck stamp (Priority: P3)

Before the user commits design changes past the recheck threshold, the agent stamps the staged record. The stamp
binds the evidence packet of that record to the gate transition the stage was approved by. Verify refuses a
missing, stale or malformed stamp with one named finding, and a stale stamp's finding lists what changed since
the stamp.

**Why this priority**: It guards the commit history, not the flow. It ships in Phase 2 (clarified
2026-12-03), with its tools bound in Phase 3.

**Independent Test**: Port `reference/skills/cad-recheck/tests/test_recheck.py` (61 cases) and its
`verify-project` fixture, with the IR-087 acceptance test.

**Acceptance Scenarios**:

1. **Given** the approving gate decision and the stage advance are staged at 23:59, and a stamp is made then,
   **When** the stamp is verified at 00:01 against the unchanged staged tree, **Then** it passes, because it binds
   to the transition and not to a date (RULE-35, IR-087, FR-047).
2. **Given** a malformed stamp or gate input, **When** verify runs, **Then** it gives one named finding and exit 1.
3. **Given** an edit of a staged record input after the stamp, **When** verify runs, **Then** the stamp is stale.
4. **Given** a packet with a due unknown check or a partial changed-only check, **When** a stamp is requested,
   **Then** it is refused.
5. **Given** a stamp below `recheck_from`, or two stages behind `flow.stage`, **When** verify runs, **Then** it is
   refused.

### Edge Cases

- The record fails its schema or has an unsupported record version: each service gives a named finding, writes
  nothing, and never crashes (RULE-08).
- An occurrence reference names a part by occurrence: selection and impact resolve it to its part through one
  resolver and keep its requirement and fingerprint (IR-068).
- A part loses its last explicit occurrence, or an occurrence moves without a new operation: the purchase-mounting
  evidence of that part goes stale, and an unrelated part keeps its fingerprint.
- The evidence ledger changes: it is never a dependency of any fingerprint.
- Neither side of an impact comparison carries a selection digest: the selection is reported not compared, never
  unchanged.
- A project guideline file is refused: the loaded record carries it as a problem, and the set list stays
  as loaded.
- A recheck folder below the repository root: stamp and verify find the project's record folder and refuse a
  raised threshold there.

## Requirements *(mandatory)*

### Functional Requirements

**Selection digest and refresh (US1)**

- **FR-001**: The selection digest MUST be the SHA-256 of the canonical form of the record inputs the selection
  reads. A part's colour and the confirmation of the choice MUST NOT be selection inputs, and a material profile
  MUST be one. (Source: `test_impact.py` class `Selection`; contract `record/manufacturing-selection`,
  `assessment.input_sha256`.)
- **FR-002**: A refresh service MUST re-run the selection assessment on the current record. It MUST record the
  result with the digest of the inputs it read, so that no placeholder digest or record is ever needed. It MUST
  NOT write the current digest without re-running the assessment. (Source: IR-077, IR-083; spec 001 FR-051;
  owner, 2026-12-03, Q1.)
- **FR-003**: The refresh MUST NOT record a confirmed choice as current when its inputs changed since the
  confirmation, and MUST NOT restamp it. It MUST report the choice reopened, for the next human gate to confirm.
  (Source: `test_impact.py` `a_changed_selection_input_reopens_the_confirmed_choice`; ADR-0019 §2 and §3;
  constitution V; owner, 2026-12-03, Q1.)
- **FR-004**: The refresh MUST be callable by the flow engine at each stage advance through a service
  interface that spec 001's end-to-end test calls in place of its stub (bead `bhn-58gb`). It MUST write through
  the record store and nothing else. (Source: lead 001-Q6; spec 001 FR-051.)
- **FR-005**: A recorded assessment whose digest differs from the current one MUST give
  `selection.assessment_stale`, severity major. (Source: `test_selection.py`
  `a_recorded_assessment_goes_stale_when_its_inputs_change`.)

**Selection assessment (US2)**

- **FR-006**: The selection assessment MUST be read-only: the record MUST be byte-identical after it. (Source:
  `test_selection.py` `the_report_is_read_only`; constitution VI.)
- **FR-007**: For each decision, the assessment MUST give every candidate's result per hard constraint and
  requirement as pass, fail, unknown or not applicable, with the reason for each unknown. Candidates for
  different parts MUST be separate decisions. (Source: `test_selection.py`; constitution V.)
- **FR-008**: An unassessed or incomplete use case MUST allow only a conditional recommendation, and each
  missing fact that could change the choice or safety MUST name its question. (Source: `test_selection.py`
  `an_unassessed_use_case_allows_only_a_conditional_report`.)
- **FR-009**: A candidate MUST be a final primary only when no mandatory requirement fails or is unknown. A score
  MUST NOT compensate a mandatory failure, and a conditional candidate MUST NOT be a final primary. A recorded
  final choice of an eliminated candidate MUST block. (Source: `test_selection.py`; RULE-34.)
- **FR-010**: A result or approval MUST match a candidate on its full identity: provider, operation,
  capability, thickness, dimension state and test conditions. An unknown stock coating MUST stay unknown.
  (Source: IR-065.)
- **FR-011**: A proposed candidate with no part record MUST be judged on its own declared evidence. (Source:
  IR-066.)
- **FR-012**: Only a see-through optical requirement MUST rule out an additive route; a translucent one MUST
  NOT. (Source: IR-067; contract `record/part`, transmission.)
- **FR-013**: Coverage MUST count only the chosen alternative's evidence. (Source: IR-070.)
- **FR-014**: The assessment MUST read the typed, validated record, and a value of the wrong shape MUST be a
  schema finding. (Source: IR-080; constitution V.)
- **FR-015**: Typical values and family guidance MUST NOT pass a production requirement. A value measured at
  another temperature MUST NOT pass at the operating temperature. An authored pass MUST NOT override a computed
  failure, a computed unknown or a stricter criterion. (Source: `test_selection.py`; IR-069.)
- **FR-016**: Bounds MUST follow the criterion: the limit itself fails a strict bound and meets a non-strict one,
  and an interval that straddles a strict limit is unknown. A ratio MUST pass as a number or as a percent.
  (Source: `test_selection.py`; IR-074.)
- **FR-017**: When no candidate is feasible, the assessment MUST name the route families not yet considered.
  (Source: `test_selection.py` `no_feasible_candidate_names_the_route_families_not_yet_considered`.)
- **FR-018**: The report MUST be deterministic for the same record. (Source: `test_selection.py`
  `the_report_is_deterministic_and_renders_every_column`.)

**Change impact (US3, US4, US5)**

- **FR-019**: Change impact MUST compare two states of the record, the current one against a sealed version or an
  earlier state, over the dependency domains of the evidence fingerprints. It MUST reuse the domain fingerprints
  of spec 007's evidence assessment and MUST NOT define a second set. (Source: ADR-0019 §1; spec 007;
  constitution II.)
- **FR-020**: The result MUST list these:
  - per subject, the domains that changed;
  - each stale obligation and each stale evidence entry, with the domains that made it stale;
  - evidence with no dependency metadata, as stale with reason `unrecorded`.

  (Source: `test_impact.py` classes `Variants` and `EvidenceAndFlow`.)
- **FR-021**: Evidence whose inputs did not change MUST be listed as a carry-forward candidate, marked as a
  candidate only. Impact MUST NOT accept a carry-forward itself. (Source: `test_impact.py`
  `changed_evidence_is_stale_and_unchanged_evidence_is_only_a_carry_forward_candidate`; IR-053.)
- **FR-022**: The result MUST say whether the selection inputs changed, by the digest of FR-001, and MUST report
  "not compared" when either side has no digest. (Source: `test_impact.py`
  `without_digests_the_selection_is_not_compared`.)
- **FR-023**: An opt-in domain (`appearance`, `occurrences`) MUST stale only the check families that declare it.
  An entry that declares a domain MUST record it, and a declared domain the subject lacks counts only when the
  entry recorded it. (Source: `test_impact.py` class `OptInDomain`.)
- **FR-024**: Obligations derived from the record MUST be recomputed, never reported stale. The evidence ledger
  MUST NOT be a dependency. (Source: `test_impact.py` `record_derived_obligations_are_recomputed_never_stale`,
  `the_evidence_ledger_is_never_a_dependency`.)
- **FR-025**: An occurrence reference MUST resolve to its part in one resolver that selection and impact both
  read, through spec 006's assembly inventory, so no requirement or fingerprint is dropped. (Source: IR-068;
  `docs/specs/record-validation.md`, deferred to selection-assessment.)
- **FR-026**: Impact MUST propose the earliest stage whose checks must run again as a recheck threshold. The
  proposal MUST NOT be later than the recorded `recheck_from`. Impact MUST NOT write `recheck_from` and MUST
  NOT propose a change to `flow.stage`; spec 001's flow engine applies the proposal (FR-043). (Source: ADR-0019
  §2; `test_impact.py` `a_reopened_stage_never_raises_the_recheck_threshold`; owner, 2026-12-03, Q3.)
- **FR-027**: Impact MUST give the change set that the approvals spec's affected-items rule reads: the changed
  subjects and domains, and each new subject as an addition. It MUST NOT evaluate the affected-items rule,
  compute approved-item fingerprints or compute `changed_since_approval`; the approvals spec (list item 16)
  owns all three. (Source: ADR-0019 §1, §2, §4; design plan, design changes after an approval; owner,
  2026-12-03, Q4.)
- **FR-028**: After design freeze, impact MUST name the changed parts and every part that depends on them as the
  engineering change's affected parts. (Source: ADR-0019 §5; contract `record/product`, `flow.change`.)
- **FR-029**: A guideline set's edit MUST change the `source` fingerprint of only the parts whose capability
  profile and material the set applies to. A part with no material, a missing material or an unknown component
  material MUST take every set of its profile. A set without a material scope MUST apply to every part on its
  profile. (Source: `test_guideline_staleness.py`; `test_guideline_material_staleness.py`.)
- **FR-030**: Impact MUST be read-only and MUST write nothing to the record. (Source: `test_impact.py`
  `a_material_change_since_a_built_version_is_reported_and_nothing_is_written`; constitution VI.)
- **FR-031**: A broken assembly inventory MUST give a named problem, never an empty result, and MUST NOT
  fingerprint like a valid one. (Source: `test_impact.py` class `PurchaseMountingStaleness`; constitution V.)

**Recheck stamp (US6)**

- **FR-032**: A recheck stamp MUST bind the evidence packet of the staged record to the gate transition that
  approved its stage, as the decision record states it, and MUST NOT bind to a date. (Source: RULE-35; IR-087.)
- **FR-033**: A stamp MUST be refused when its packet has a due unknown check, a partial changed-only check, a
  blocking result, or belongs to another record or stage. (Source: `test_recheck.py`.)
- **FR-034**: Verify MUST refuse a missing stamp at or after the recheck threshold, a stale stamp, a stamp below
  `recheck_from`, a stamp two stages behind `flow.stage`, and a stray untracked file in the record folder.
  (Source: `test_recheck.py`.)
- **FR-035**: Verify MUST read the decision and the profile from the same tree it judges: the index for a staged
  check, and HEAD for a committed check. A decision only in the working tree MUST NOT count. Verify MUST compare
  the stamp's record digest with the digest of that same tree (FR-045). (Source: `test_recheck.py`; lead,
  2026-12-03, D2.)
- **FR-036**: The recheck threshold MAY move earlier and MUST NOT move later. (Source: `test_recheck.py`
  `the_recheck_threshold_may_move_earlier_but_never_later`.)
- **FR-037**: Malformed stamp, decision or gate input MUST give one named finding with exit 1 on every path.
  (Source: IR-087; RULE-08.)
- **FR-038**: When verify finds a stale stamp, its finding MUST list the record inputs that changed since the
  stamp. The catalogue drops a separate `recheck.diff` tool, because the prototype's `stamp.py`
  has no diff mode. (Source: capability `design-recheck`; catalogue, `recheck.diff` dropped.)

**Tools and shared rules**

- **FR-039**: `selection.assess`, `flow.impact` and `recheck.verify` MUST be read tools, and `recheck.stamp` a
  write tool, each with stage-gate class `none`, described as spec 011 tool descriptors and bound in Phase 3.
  This spec MUST NOT specify their validation, policy check, audit, provenance, caching or telemetry. (Source:
  spec 011 FR-001, FR-006, FR-008; owner, 2026-11-28; owner, 2026-12-03, Q2.)
- **FR-040**: A service whose work exceeds the synchronous budget MUST return a job through spec 004. (Source:
  ADR-0018; spec 004.)
- **FR-041**: Every bound this spec needs, such as the size of an impact result or a changed-inputs list, MUST be a named limit
  in the registry of ADR-0024, never a hard-coded value. (Source: ADR-0024 §2.)
- **FR-042**: Every finding MUST carry spec 008's finding shape, and every result MUST be spec 008's envelope.
  (Source: spec 008; constitution V.)

**Clarified 2026-12-03**

- **FR-043**: The proposed recheck threshold of FR-026 MUST be in the form spec 001's flow engine reads at the
  next transition. The engine applies it only when it lowers `recheck_from`, and writes a decision record when
  it does. This spec MUST NOT provide a writer of `recheck_from`. (Source: owner, 2026-12-03, Q3; spec 001, the
  flow engine as the only writer of the flow state; IR-083.)
- **FR-044**: This spec MUST produce the selection-currency fact: `current` is true when the recorded
  assessment's digest equals the digest of the current selection inputs, and absent when no assessment is
  recorded. The fact fills the optional `current` field of `SelectionFacts` that spec 001 adds, and
  `layout_freeze` requires it under a `has()` guard, so a missing fact fails the gate and never passes it.
  (Source: owner, 2026-12-03, Q5; spec 001 FR-060; constitution V.)

**Clarified 2026-12-03, plan rulings**

- **FR-045**: The recheck stamp MUST be tool state outside the record, at `.benchhand/recheck.json`. It MUST NOT
  be written under `design/`. It MUST be written only while holding the project lock (spec 003 FR-069). A new stamp MUST
  replace the current one atomically at that same path: the new bytes go to a temporary file in `.benchhand/`
  under a fresh name, which is then renamed over `recheck.json` in one step. A reader MUST see either the old
  stamp whole or the new one whole. (Source: lead, 2026-12-03, D2; spec 003 FR-003; spec 001 FR-061; review
  round 1.)
- **FR-046**: A reopened selection MUST be confirmed again by a design decision the user makes in chat before
  the gate. The design-decision tool records it by calling this spec's confirmation (FR-049). Once it is
  recorded, the currency fact is true and `layout_freeze` is not blocked by the selection. (Source: owner,
  2026-12-03, D3; ADR-0019 §3.)

**Review round 1, 2026-12-03**

- **FR-047**: A stamp MUST be refused with `recheck.decision_not_staged` until the gate decision that approves
  the stage, and the stage advance it approves, are both in the index. The stamp MUST bind that staged decision
  (FR-032). (Source: RULE-35; IR-087; review round 1.)
- **FR-048**: A stamp MUST hold a manifest that maps each record file of the tree it stamped, by
  project-relative path, to the SHA-256 of its bytes. Its record digest MUST be the digest of that manifest.
  When the digest differs, verify MUST list each added, edited and deleted path (FR-038), cut as FR-052 says.
  The manifest's entry
  count MUST be bounded by a limit-registry entry, an estimate (ADR-0024). (Source:
  FR-038; lead, review round 1.)
- **FR-049**: The confirmation MUST take the digest of the selection assessment report the user reviewed.
  Holding the project lock (spec 003 FR-069), it MUST re-run the assessment on the current record. It MUST refuse, writing
  nothing, with `selection.confirm_stale` when the new report's digest differs from the reviewed one, and with
  `selection.confirm_ineligible` when the chosen candidate is ineligible in the new report. Otherwise it MUST
  give the write of that assessment with its input digest, `status: confirmed` and the decision, published as
  FR-051 says. (Source: FR-002; FR-018; owner, 2026-12-03, D3; lead, review round 1.)

**Review round 2, 2026-12-03**

- **FR-050**: `report_sha256` MUST be the digest, through spec 007's `fingerprints.digest`, of the report payload
  with the `report_sha256` field left out. It is attached after hashing, so `selection.assess` and the
  confirmation compute it the same way. (Source: FR-018; FR-049; review round 2.)
- **FR-051**: The confirmation MUST validate the reviewed digest and the candidate under the project lock (spec 003 FR-069)
  before either write is published. The design decision and the selection write MUST be written together as
  one record transaction through spec 001's write boundary (its FR-061), or not at all. A refusal MUST leave neither the decision nor the
  selection write behind. (Source: spec 001 FR-061; owner, 2026-12-03, D3; review round 2.)
- **FR-052**: When verify's changed paths exceed `impact.max_changed_inputs`, it MUST keep the first paths in
  sorted order by project-relative path, and MUST report the count of the paths it left out. (Source: FR-038;
  FR-048; review round 2.)

### Key Entities

- **Selection assessment**: the read-only report of a record's decisions, candidates, per-requirement results,
  missing use-case facts and recommendation.
- **Selection digest**: the SHA-256 of the selection inputs; the recorded one says which inputs an assessment read.
- **Recorded assessment**: `assessment` in the manufacturing-selection record, with its digest, method, date and
  decision (spec 005 owns the shape).
- **Change set**: per subject, the dependency domains that changed between two record states, with the additions.
- **Impact result**: the change set, stale obligations and evidence with their domains, carry-forward candidates,
  the selection comparison, the proposed recheck threshold and, after freeze, the affected parts.
- **Selection-currency fact**: the `current` field of the flow's `SelectionFacts`. It says whether the recorded
  assessment read the current inputs, and `layout_freeze` requires it (spec 001 owns the field).
- **Recheck stamp**: the evidence packet of a staged record, bound to the gate transition, with the record and
  expected-obligation digests. It is tool state at `.benchhand/recheck.json`, outside the record.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: Spec 001's end-to-end test runs with this spec's refresh in place of its stub, and
  `git grep 'STUB(bhn-58gb)'` returns nothing.
- **SC-002**: An empty synthetic project goes from `intent` to `layout` with 0 placeholder records or digests
  (IR-077).
- **SC-003**: Every ported case passes: 37 selection, 61 impact, 28 guideline staleness and 61 recheck cases, or
  each one not ported is listed with its reason.
- **SC-004**: The acceptance test of each register entry this spec closes (IR-065, IR-066, IR-067, IR-068,
  IR-070, IR-077, IR-080, IR-087) passes.
- **SC-005**: In 100% of the read-only cases, the record tree's digest is unchanged after `selection.assess` or
  `flow.impact`.
- **SC-006**: 0 crashes on the malformed-input cases: each gives one named finding.

## Assumptions

- **Owner's list.** This is item 22, phase-2. The services land in Phase 2, and the tools bind in Phase 3 with
  spec 011's chain, as in spec 001.
- **Recheck phase.** The recheck services land in Phase 2 and their tools bind in Phase 3 (owner,
  2026-12-03). This resolves the open question `no-phase` for `design-recheck` only; the middleware chain, the
  provider host, `policy-default` and the work module keep it open.
- **Record folder.** The spec says "the record". ADR-0023 renames `hw/` to `design/`; the code follows bead
  `bhn-aef`.
- **Carry-forward acceptance.** Accepting a carry-forward is a decision, which the approvals spec records (bead
  `bhn-ntv`). Release use of it is Phase 4 (IR-053).
- **Hazards.** ADR-0022's hazards contract lands after Phase 4, so no hazards domain is fingerprinted here.

Other specs own these, and this spec depends on them:

- **Spec 011**: tool descriptors and the middleware chain.
- **Spec 001**: the flow engine, which calls the refresh at each advance, `flow.yaml` and the activation facts.
  Two answers of 2026-12-03 put work in spec 001:
  - the flow engine applies the lowered `recheck_from` that impact proposes (FR-043);
  - spec 001 owns the contract change that adds an optional `current` fact to `SelectionFacts`, and
    `layout_freeze` requires it (FR-044). The work splits in three at the tasks step. This spec's B1, the digest
    and the currency service, lands on its own. Spec 001's contract task generates the `current` field. Spec
    001's activation wiring, which fills the field from B1 and adds the requirement, waits on both.
- **The approvals spec, list item 16**: decision records, the approval scope, `changed_since_approval`, the item
  fingerprints and the affected-items rule that reads FR-027's change set. Its own clarify answers on this
  boundary (its Q4) were also A, so the two specs agree on the line.
- **Spec 002**: the CEL pipeline that compiles that rule.
- **Spec 003**: version snapshots, the `--since-version` baseline and the storage paths.
- **Spec 004**: jobs.
- **Spec 005**: the record shapes, including the manufacturing-selection record.
- **Spec 006**: the assembly inventory that FR-025 resolves through.
- **Spec 007**: the evidence assessment, its domain fingerprints and the evidence packet.
- **Spec 008**: the envelope and the finding.

Out of scope:

- Writing `changed_since_approval`, re-approval and the gate packet's changed section (approvals spec; spec 001).
- Feature-reference resolution against a built model (IR-041, Phase 4) and per-check-scope result storage
  (IR-121, Phase 4).
- Installing a git hook that calls verify.

## Current state

On `main` at `36ead471`:

- **Contracts.** `record/manufacturing-selection` is generated
  (`packages/benchhand-contracts/src/benchhand_contracts/models/record/manufacturing_selection_schema.py`),
  with `assessment.input_sha256`. `record/product` has `flow.recheck_from` and `flow.change` with
  `affected_parts`. `record/manufacturing-evidence` has per-domain dependency fingerprints. The flow
  activation's `SelectionFacts` has only `decision` presence (`contracts/flow/activation.tsp`).
- **Evidence.** Spec 007's evidence assessment has the domain fingerprints, the opt-in domains, stale
  obligations and evidence staleness (`record/evidence/fingerprints.py`), guideline digests by profile and
  material (`record/evidence/guidelines.py`), and the use-case assessment (`record/evidence/use_case.py`).
  Main's tests cover a changed guideline set making evidence stale; the per-material narrowing cases of
  US5 are not ported.
- **Not built.** No selection assessment, digest refresh, impact comparison, occurrence resolver or recheck
  service exists in `benchhand-core`. The tool registry
  (`packages/benchhand-contracts/src/benchhand_contracts/tools/registry.json`) holds three tools, none of this
  spec's, and the catalogue check compares it with the catalogue. There, `selection.assess`, `flow.impact`,
  `recheck.stamp` and `recheck.verify` are `proposed` and `recheck.diff` is `dropped`.
- **Flow.** Spec 001's end-to-end test (bead `bhn-lnu`) is not on `main` yet. Its bead says it calls a stub
  selection-digest hook marked for bead `bhn-58gb`, which this spec's refresh replaces.
