<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# Implementation Plan: Decisions and approvals

**Branch**: `specs/012-decisions-approvals` | **Date**: 2026-12-03 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/012-decisions-approvals/spec.md`, the owner's list item 16, which takes
up `docs/specs/approvals.md` (AP-1 to AP-9). The owner answered Q1 to Q5 on 2026-12-03 and signed off the clarified
spec at `e357c9d6` (Inbox `msg_01M8XKTVPYAFHZN3WFDVRAW7PM`).

## Summary

The engine writes every decision through one writer and records what each human approval covers. A change then
reopens only the changed items, and the next human gate confirms them. The plan builds it in this order:

1. **The contract feature (B1).** The transition request in `flow/flow` and one `record/decision` bump that carries
   every field this spec adds. Spec 001 blocks on this feature only (lead 001-Q1), and swaps its stub writer and its
   old request for it (001 tasks T012 and T015, stub bead `bhn-6en6`). It lands first and alone.
2. **The decision writer (B2, B3).** Numbering, the index, the request rules and the interval citation, then the
   update call: retitle, status change, rename and link rewrite. It renders through spec 001's `DecisionWriter`
   seam and writes inside spec 001's write boundary. How the update fits that boundary is owner decision D1.
3. **Undeclared transitions and the provisional step (B4, B5).** These run on spec 001's loader (FE-1) and
   interpreter (FE-4).
4. **Approval scopes and item states (B6, B7).** The per-item fingerprint, `ApprovedItemState`, `reapproval_scope`
   and the evidence-digest binding. The fingerprints of concept, envelope and joint wait on spec 007's new subjects.
5. **The unconfirmed-items service (B8).** It is the seam that spec 001's commitment staleness reads (Q4), so it
   lands as its own feature before the gate listing.
6. **Confirmation and migrated decisions (B9, B10).** The gate listing with diffs, re-approval, the freeze
   refusal, and the migrated gate approvals.
7. **The flow test (B11).** REQ-16 end to end, and the record-copy run.

It is all Phase 2 library work. `flow.transition` is spec 001's Phase 3 tool (B11 there), and the design-decision
tool is the typed record operations spec's (epic `bhn-32ac`, bead `bhn-qnui`).

Five choices are the owner's before the tasks step; see [Decisions for the owner](#decisions-for-the-owner). The plan
step stays open until the owner answers them.

## Technical Context

**Language/Version**: Python 3.12 and later (`packages/benchhand-core/pyproject.toml`), and TypeSpec for the
contracts (`contracts/package.json`).

**Primary Dependencies**: `benchhand-contracts`, with its generated pydantic v2 models and its validator. The record
store (`record/store.py`), the evidence service (`record/evidence/`), and spec 001's flow loader, interpreter, write
boundary and `DecisionWriter` seam (`flow/boundary.py`, `flow/decisions.py`). It needs no new third-party
dependency.

**Storage**: the record only: `hw/decisions/DR-###-<slug>.md` and `hw/decisions/index.md`, written through spec
001's write boundary under its flock. Item states, the unconfirmed-items list and the gate listing are derived on
read and never stored (constitution VI).

**Testing**: pytest, with the kinds in `docs/testing.md`:

- unit tests in `packages/benchhand-core/tests/record/` (writer, rules) and `tests/flow/` (item states, provisional
  step, confirmation);
- contract tests in `tests/` for both contracts, with one valid and one invalid example per new field;
- the REQ-16 flow test through the services (B11), which spec 001's FR-051 flow test extends;
- the record-copy run against a copy of a real record, outside the suite, reported in the phase document.

The prototype oracles are ported as named cases; see [Oracle cases](#oracle-cases). All test data is synthetic.

**Target Platform**: wherever the core runs. The work is pure Python.

**Project Type**: a library in the uv workspace, with generated contract outputs.

**Performance Goals**: computing the item states of a record with 200 approved items in under 1 s, excluding the
evidence service's own fingerprinting. This is an estimate, measured in B7. A write is bounded by spec 001's
boundary.

**Constraints**:

- ruff at zero, including `C901` at most 10 and `PLR0913` at 5;
- `just typecheck` clean;
- the work limits of ADR-0024: the writer reads decisions through the record store's bounded reads, and a link
  rewrite reads only the record documents the store reads, under the same limits;
- no file layout or shape outside `contracts/` (ADR-0017).

**Scale/Scope**: a project holds tens to a few hundred decisions (estimate). The numbering stops at DR-999 (FR-006).

## Constitution Check (before design)

*GATE: must pass before Phase 0 research. Rechecked after design, below.*

| Principle | Result | Evidence |
| --- | --- | --- |
| I. MCP is the workflow | Pass | No tool of its own (FR-043). `flow.transition` is spec 001's, and the design-decision tool is `bhn-qnui`'s. Every refusal carries `next_actions` (FR-044). |
| II. Contracts have one source | Pass | Every shape change is TypeSpec under `contracts/`, regenerated; there is no `specs/012-…/contracts/` folder. See [Contract deltas](#contract-deltas). |
| III. Every integration is a provider | Not applicable | No provider or kernel is touched. |
| IV. Flow is data, rules are CEL, gates guide | Pass | `reapproval_scope` is CEL in `flow.yaml`, compiled by spec 002's pipeline (FR-030). The engine guides and doesn't sign (FR-045). |
| V. Results are honest | Pass | A stale fast check refuses (FR-021). An item that can't be fingerprinted is changed, never approved (A-4). A refused write changes nothing (FR-007). |
| VI. Record is the truth | Pass | Decisions live in the record. Item states and the unconfirmed list are derived on read (B7, B8). The index is derived and overwritten (FR-008). |
| VII. STEP AP242 | Not applicable | No geometry. |
| VIII. Rewrite to the prototype's behaviour | Pass | The writer's oracle is `test_decision_records.py`, ported as named cases. `reference/` stays read-only. |
| IX. Tests test real behaviour | Pass | The writer tests read the files back from disk, and the REQ-16 flow test runs the real services. |
| X. Public by default | Pass | Synthetic fixtures only. New files carry SPDX headers. |
| Constraints | Pass | uv workspace, ruff limits, pyright, `just check` before merge. |

No principle fails. Two items need the owner, not a justification: D1 (the write boundary) and D5 (finding migrated
gate approvals).

## Project Structure

### Documentation (this feature)

```text
specs/012-decisions-approvals/
├── spec.md
├── plan.md          # this file
├── research.md      # R1 to R9
├── data-model.md    # entities, contract deltas, item state
├── quickstart.md    # validation walkthrough
└── checklists/requirements.md
```

No `contracts/` folder: `contracts/` at the repository root is the only source of shapes (ADR-0017).

### Source code (repository root)

The plan names the homes; the tasks step fixes the files.

- `contracts/flow/flow.tsp` and `contracts/record/decision.tsp`: the deltas below.
- `packages/benchhand-core/src/benchhand_core/record/`: the decision writer and its update call, beside the record
  store, with the index renderer. The validate rules extend `record/rules/decisions.py`.
- `packages/benchhand-core/src/benchhand_core/flow/`: the provisional step, the item states, the unconfirmed-items
  service and the gate listing, beside spec 001's interpreter. The writer implements spec 001's `DecisionWriter`
  protocol (`flow/decisions.py`).
- Tests beside each, plus the contract tests in `tests/`.

## Contract deltas

Every delta is TypeSpec, regenerated with `just contracts`, and recorded by `just contracts-check`.

| File | Change | FR | Bump | Owner |
| --- | --- | --- | --- | --- |
| `contracts/flow/flow.tsp` | the transition request `{to?, version?, decision?, approval?}` replaces the old fields of `GateDecisionRequest`; its name is D2 | FR-001, FR-002, FR-004 | breaking in shape; provisional `0.x`, so the next minor, `0.4.0` (estimate) | this spec (AP-9) |
| `contracts/envelope/envelope.tsp` | the example names `flow.transition` | FR-003 | none (an example) | this spec |
| `contracts/record/decision.tsp` `gate_decision` | optional `transition {from, to}` | FR-015 | minor | this spec (AP-2) |
| same | optional `scope`, a `$ref` to `flow/flow`'s `ApprovalScope`, for a human-gate approval | FR-024 | minor | this spec (AP-5) |
| same | optional `evidence_sha256` | FR-032 | minor | this spec (AP-6) |
| same | optional `confirms`, the shape of `design_decision.confirms` | FR-046 | minor | this spec (AP-8) |
| same | an `approval` allowed on `void`; the user-named VOID fills it | FR-047 | minor (a widening; the check may report `unproven-change`, as for 1.1.0, `docs/contract/versioning.md:344`) | this spec |
| same | the citations spec 001 asks for (D3) | spec 001 FR-016, FR-032 | minor | this spec, if D3 is (a) |
| same, `design_decision` | optional chosen options and carry-forward disposition; names picked in B1 | FR-018 | minor | this spec (AP-3) |
| same | a policy-change decision (D4) | spec 001 FR-030 | minor | this spec, if D4 is (a) or (b) |
| same | optional `approval.manifest_sha256` beside the scope | spec 005 FR-027 | minor | spec 005 (not this spec) |
| `contracts/flow/flow.tsp` `ApprovalScope`, `ApprovedItemState`, `reapproval_scope` | read only; they leave `x-status: provisional` only when the owner decides, after B7 merges | FR-028 to FR-030 | none here | this spec reads them |

**Sequencing `record/decision`.** Three specs change it: spec 001 (1.1.0 on `main`: `commits`, `accepts`,
`confirms` on design decisions), spec 005 (`manifest_sha256`, planned as 1.0.0 to 1.1.0, so it now takes a later
minor) and this spec. The rules:

- This spec lands all of its `record/decision` fields in **one minor bump** in B1. That gives spec 001's swap tasks
  one version to wait on, and one place to rebase.
- Whichever change merges second takes the next minor and rebases its generated files. The contract check enforces
  this, so no version is promised ahead of the merge.
- Spec 005's `manifest_sha256` sits under `approval`, and this spec's scope is a sibling field, so the two changes
  touch different `$defs` entries and don't conflict in substance.

## Build order and phases

| Block | Phase | Needs | Lands | FRs | Beads |
| --- | --- | --- | --- | --- | --- |
| **B1. Contract feature** | 2 | D2, D3, D4 answered | the request, one `record/decision` minor bump, the envelope example, the contract tests | FR-001 to FR-004, FR-015, FR-018, FR-024 (field only), FR-032 (field only), FR-046, FR-047 | `bhn-e8i` (AP-9), with the field parts of `bhn-ej4`, `bhn-ntv`, `bhn-0mn`, `bhn-cy7`, `bhn-4ic` |
| **B2. Writer: new decisions** | 2 | B1; D1; spec 001's boundary (on `main`) | numbering, the index, request rules, approval, VOID with approval, interval citation, read-back; implements `DecisionWriter`, which ends stub `bhn-6en6` | FR-005 to FR-012, FR-044, FR-047 (writer part) | `bhn-pu2` (AP-1) |
| **B3. Writer: update** | 2 | B2; D1 | retitle with rename and link rewrite, status change, supersede, rewrite keeping its number | FR-013, FR-014 | `bhn-uoi`, then `bhn-pl62` |
| **B4. Undeclared transitions** | 2 | B2; spec 001 FE-1 | the writer's refusal and validate's finding | FR-016, FR-017 | `bhn-ej4` (AP-2) |
| **B5. Provisional step** | 2 | B2; spec 001 FE-4 | the fast-check gate, the idempotent decision | FR-020 to FR-023 | `bhn-xuc` (AP-4) |
| **B6. Approval scope** | 2 | B2; spec 007's new subjects for three kinds | the item set, the per-item sha256 | FR-024, FR-025, FR-027 (boundary only), FR-048 (consumer) | `bhn-0mn` (AP-5) |
| **B7. Item states** | 2 | B6; spec 001 FE-1, FE-4; spec 002 for `reapproval_scope` | `ApprovedItemState`, additions, the evidence-digest binding | FR-028 to FR-033 | `bhn-cy7` (AP-6) |
| **B8. Unconfirmed-items service** | 2 | B7 | the one list of changed items and unconfirmed migrated decisions | FR-037, FR-049 | part of `bhn-3jc` (AP-7) |
| **B9. Confirmation at the next gate** | 2 | B8; spec 001 FE-4, FE-12 | the gate listing with diffs, re-approval citing the original, the freeze refusal | FR-034 to FR-036, FR-038 | rest of `bhn-3jc` (AP-7) |
| **B10. Migrated gate approvals** | 2 | B9; D5 | finding them after reload, the gate card, `confirms`, the freeze refusal | FR-039 to FR-042 | `bhn-4ic` (AP-8) |
| **B11. Flow test and record copy** | 2 | B2 to B10 | REQ-16 end to end; the record-copy run in the phase document | FR-038, FR-045, SC-001 to SC-010 | none (a task under the implement step) |

FR-026 is `evidence-assessment`'s. FR-048's subjects are spec 007's. FR-050 is `bhn-qnui`'s.

**What lands first for other specs to block on:**

- **B1** is the feature spec 001's T012 and T015 swap to, and spec 005's B9 swap waits on B2 (005 M11).
- **B8** is the service spec 001's commitment staleness reads (Q4, FR-049). Spec 001's commitment-staleness task
  links to B8's task. It doesn't block on this spec's implement step.
- This spec consumes spec 007's new-subjects task in B6 (Q3, FR-048), by a task edge from B6's per-item fingerprint
  task to spec 007's task.

The edges follow the 011 rule (lead, 2026-11-28): task to task, `related` plus an `external_dependency` note where a
`blocks` edge would deadlock against the epic edges.

**Bead splits at the tasks step.** No bead is reparented now. At the tasks step each moves under the implement step
with `bd update <id> --parent <implement-id> --spec-id 012-decisions-approvals`.

| Bead | Split |
| --- | --- |
| `bhn-e8i` AP-9 | none (S) |
| `bhn-pu2` AP-1 | three tasks: numbering and index; request rules, approval and VOID; interval citation |
| `bhn-uoi` | none; under B3 |
| `bhn-pl62` | none; under B3, after `bhn-uoi` |
| `bhn-ej4` AP-2 | the field goes into B1; the refusal and the finding stay one task |
| `bhn-ntv` AP-3 | the field goes into B1; the reader and writer handling stay one task |
| `bhn-xuc` AP-4 | none (S) |
| `bhn-0mn` AP-5 | two: the contract reference (into B1) and the per-item fingerprint (B6) |
| `bhn-cy7` AP-6 | two: item states with `reapproval_scope` and additions; the evidence-digest binding |
| `bhn-3jc` AP-7 | two: the unconfirmed-items service (B8); the gate listing, re-approval and freeze refusal (B9) |
| `bhn-4ic` AP-8 | two: finding former gate approvals after reload; confirmation and the freeze refusal |

## Oracle cases

Each case is ported to the version 3 shape. `reference/` is not edited.

| Oracle | Block | Ported as |
| --- | --- | --- |
| `reference/skills/cad-record/tests/test_decision_records.py:83` `test_the_first_record_is_numbered_one_and_named_after_its_title` | B2 | the same name |
| `:112` `test_numbers_continue_after_the_highest_existing_record` | B2 | the same name |
| `:117` `test_an_explicit_number_that_is_taken_is_refused_and_the_record_stays` | B2 | the same name |
| `:124` `test_writing_creates_a_missing_directory` | B2 | the same name |
| `:133` `test_invalid_input_is_refused_before_anything_is_written` | B2 | the same name, asserting byte-identical `hw/decisions/` |
| `:154` `test_superseded_by_is_written_as_a_front_matter_list` | B3 | the same name |
| `:161` `test_superseded_by_must_name_an_existing_other_record` | B3 | the same name |
| `:190` `test_writing_a_gate_with_an_unknown_stage_is_refused_and_leaves_the_directory` | B4 | `test_a_gate_decision_for_an_undeclared_transition_is_refused_and_leaves_the_directory` |
| `:203` `test_a_written_record_reads_back_equal_to_its_input` | B2 | the same name |
| `:216` `test_the_index_is_not_read_as_a_record` | B2 | the same name |
| `:343` `test_a_number_above_999_is_refused` | B2 | the same name |
| `:377` `test_the_file_number_names_the_record_not_the_title` | B3 | the same name, after a retitle |
| `:411` `test_writing_regenerates_an_index_listing_every_record_by_number` | B2 | the same name |
| `:421` `test_a_hand_edit_of_the_index_is_overwritten_by_the_next_write` | B2 | the same name |
| `reference/skills/cad-record/tests/test_validate.py:463` `test_a_decision_the_reader_refuses_never_approves_and_names_why` | B4 | the same name, beside the undeclared-transition finding |
| `test_validate.py:541` `test_a_provisional_decision_never_opens_an_engineering_change` | B5 | the same name |
| `reference/skills/cad-record/tests/test_flow_profile_gate.py:182` `test_a_cited_decision_that_does_not_approve_blocks_with_the_approvals_reason` | B4 | a regression case on validate's existing rule |

The register tests come from `docs/specs/approvals.md`:

- IR-081 in B4;
- IR-084 in B1 and AP-3's task;
- IR-214 in B3;
- IR-240 in B3;
- IR-060 in B7.

The parsing cases of `test_decision_records.py:227` to `:371` stay with the record store's reader on `main`.

## Cross-spec interfaces

| With | This spec gives | This spec takes | Mismatch |
| --- | --- | --- | --- |
| spec 001 | B1's request and fields; B2's `DecisionWriter`; B8's service; the freeze checks of FR-036 and FR-042 | the loader (FE-1), interpreter (FE-4), freeze (FE-12), write boundary, gate modes | D1 to D4 |
| spec 002 | `reapproval_scope`'s slot, which spec 002's FR-002 already lists | the compiled expression and its scope | none |
| spec 003 | none | version snapshots, for the diff of FR-034 (A-5) | none |
| spec 005 | the scope that `manifest_sha256` sits beside; the writer its profile recorder swaps to | none | `record/decision` versioning, settled by the sequencing rule above |
| spec 007 | a consumer of fingerprints and the digest | the new subjects (FR-048); the canonical digest | none |
| spec 008 | none | the envelope, findings and `next_actions` | none |
| spec 011 | the request contract that `flow.transition`'s descriptor names | the descriptor and chain | none |
| list item "Typed record operations" (`bhn-32ac`) | the writer and its update, which `record.write_decision` (`bhn-qnui`) wraps | none | none |

## Decisions for the owner

These choices are hard to reverse, and no source makes them. Each has a recommendation. The plan step stays open until
the owner answers. B1 waits on D2 to D4, B2 and B3 on D1, and B10 on D5.

### D1. The write boundary and the writer's other files

Spec 001's write boundary on `main` (`flow/boundary.py`) gives each decision its id: the parent commit's number plus
one, or, before the first commit, one more than the highest id a decision file holds. It refuses an id a file holds.
A commit's other files ("effects") must be `product`, `policy` or `trials` (`_check_effects`). The `DecisionWriter`
seam renders one new file (`render(decision) -> (path, text)`). This spec needs more than that:

- the index, regenerated on every write (FR-008);
- an update of an existing decision file (FR-013, FR-014);
- a retitle, which renames a file and rewrites links in other record documents (FR-013).

Options:

- **(a)** Extend spec 001's boundary. A commit can also carry the decisions folder's index, an update of an existing
  decision (under its own id), a rename, and link rewrites in record documents the call read. Each stays under the
  same flock, hash check and recovery. The seam grows a second method for an update. Numbering stays the
  boundary's. Spec 001 changes its boundary, as a cross-spec request.
- **(b)** This spec owns a second transaction for updates, under the same flock, with its own recovery. New
  decisions still go through spec 001's boundary.
- **(c)** Drop the stored index and derive it on read. Updates use (a) or (b) for the rest.

Recommended: **(a)**. One transaction and one recovery path keep a crash from leaving a renamed file with stale
links. Option (b) would duplicate the hardest code in spec 001. The boundary's numbering already matches FR-006 when
the boundary is the only writer. FR-006's "after the highest file name" covers a hand-added file, which the boundary's
"before the first commit" rule reads once; spec 001 should confirm that a hand-added file after the first commit
can't take a number the parent rule would reuse.

### D2. The request's name: `TransitionRequest` or `GateDecisionRequest`

Spec 001's plan and tasks call the request `TransitionRequest` (001 plan, contract table; T015 and T021). This spec,
`docs/specs/approvals.md` REQ-20 and `docs/contract/flow.md:62` say `GateDecisionRequest` "becomes" the request. The
request also moves plain edges, so it isn't only a gate decision.

- **(a)** Publish `TransitionRequest` and remove `GateDecisionRequest`. The contract is provisional, so the removal
  takes the next minor version. `docs/contract/flow.md` and spec 012's FR-001 wording follow.
- **(b)** Keep the name `GateDecisionRequest` with the new fields.
- **(c)** Publish `TransitionRequest` and keep `GateDecisionRequest` as a bare `$ref` alias until Phase 3.

Recommended: **(a)**. The name matches the tool and its plain-edge steps, and spec 001's tasks already use it.
Nothing outside tests reads the old name, and the contract is provisional.

### D3. The citations spec 001 asks a gate decision for

Spec 001 needs a gate decision to cite the relaxation decision and the full-check packet under a key-gates policy
(001 FR-032), and the decision that accepts unproved intervals (001 FR-016; this spec FR-011). `gate_decision` has
no field for either decision, and `evidence` lists result files only.

- **(a)** Two typed, optional, engine-filled fields: `relaxation` (a decision id) and `accepts_intervals` (a decision
  id). The full-check packet goes into the existing `evidence` list. Validate checks that each cited decision exists,
  approves, and is on the same version where that applies.
- **(b)** One generic optional `cites: decisions` list, with the packet in `evidence`.
- **(c)** Spec 001 defines the fields in its own contract task.

Recommended: **(a)**. A typed field lets validate check what each citation means. A generic list can't tell a
relaxation from an interval acceptance. Option (c) splits `gate_decision` between two owners. The FRs this needs are
appended to the spec after the answer.

### D4. A decision for a policy change

Spec 001 FR-030 has every policy change write a decision through this spec's writer. `record/decision` has no
policy-change decision. Spec 001's hybrid migration on `main` already writes a `design_decision` for its own act
(`flow/migration.py:612`).

- **(a)** A new discriminator, `kind: policy`, holding the policy's digest before and after and the approval.
- **(b)** A `design_decision` with a new optional `policy` scope (the policy file's digest before and after), in the
  pattern of `commits` and `accepts` in 1.1.0.
- **(c)** A plain `design_decision` with no scope; the policy file names the decision.

Recommended: **(b)**. It follows the scope pattern the contract already uses. It adds no third `kind` that validate,
migrate and the flow anchors all key on. Unlike (c), it lets validate tie the decision to the change it approved.

### D5. Finding migrated gate approvals after a reload

Migrate removes a prototype decision's `gate: {from, to}` key and keeps it `kind: design`, with only an info finding,
which isn't stored (`record/migrate/decisions.py:79`). After a reload, nothing in the record marks the decision as a
former gate approval. AP-8's acceptance requires the gate card to list "only the former". Spec 001's hybrid
migration (`flow/migration.py`) reads `kind: gate` decisions, so it doesn't help here.

- **(a)** Migrate keeps the trace: it writes the removed key as a new optional `design_decision` field, for example
  `migrated_gate {from, to}`. That is a minor bump and a small change to the deprecated migrate. B10 reads the field.
- **(b)** A read-time rule from what migration leaves, such as the decision's MADR fields or its body. This needs no
  contract change, but it is a heuristic.
- **(c)** Every accepted design decision in a migrated record needs confirmation at the next gate. This over-asks,
  and it fails AP-8's "only the former" test, which the owner would then amend.

Recommended: **(a)**. It is the only option that finds exactly the former approvals, and it keeps the record the
truth. Migrate is deprecated, but it still runs. Records migrated before the change get the conservative rule of
(c) only if the owner wants one; no real project is known to need it.

## Constitution Check (after design)

Unchanged from the check before design. D1 keeps one write transaction (VI). D3 and D5 keep meaning in typed contract
fields (II, V). No block adds a stored derived state.

## Extension hooks

`.specify/extensions.yml` registers one `after_plan` hook, `speckit.agent-context.update`, which is optional and not
run here. It has no `before_plan` hook.

## Complexity Tracking

None.
