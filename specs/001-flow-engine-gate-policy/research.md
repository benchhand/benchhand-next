<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# Research: Flow engine and gate policy

**Spec**: [spec.md](spec.md) | **Plan**: [plan.md](plan.md) | **Date**: 2026-11-28

The Technical Context has no open "needs clarification" item. Each entry below records a design choice the plan
relies on, in the form decision, rationale, alternatives.

## R1. Where the engine lives

- **Decision**: a module, `benchhand_core.flow`, in `benchhand-core`. The shipped flow, its four rule lists and
  their bundles are package data under `benchhand_core/flow/data/`. The wheel check in `test_core_wheel.py`
  loads the shipped flow from an installed wheel.
- **Rationale**: the package description already names the flow engine (`packages/benchhand-core/pyproject.toml:6`).
  The record service, the evidence assessment and spec 011's chain are in the same package, so the engine calls
  them in-process. Spec 002 puts a list's bundle next to its `.celpolicy` file (002, FR-013), and package data
  keeps them together in the wheel.
- **Alternatives**: a `benchhand-flow` package (rejected: it would depend on everything in core and nothing would
  depend on it alone); the flow in `benchhand-contracts` (rejected: that package holds generated shapes, and
  `flow.yaml` is an instance, not a shape).

## R2. What each flow slot sees: `Flow.Activation`

- **Decision**: one provisional contract, `contracts/flow/activation.tsp`, holds a sealed model for each slot kind
  (gate requirements, edge guards, the VOID scope, the stage checks) and each rule-list kind. The engine builds
  the instance for each evaluation in `activation.py`, from the record, the decision records, the evidence
  assessment and the policy. The variable names follow the prototype fixture where it has them: `version`,
  `full_check`, `light_review`, `prev_human_gate`, `policy`, `answer`, `provisional`, `decisions`, `gates`,
  `record`, `critique`, `stage` and `voided`. Spec 002's scope files point at these models.
- **Rationale**:
  - ADR-0020's structural scopes refuse a `oneOf` whose branches carry shapes. The record's facts are such
    unions (`contracts/record/common.tsp:458`), so the raw record can't be a scope.
  - Much of what a gate reads is derived and stored nowhere, such as `bom.reconciled`, `answer.approved` or
    `prev_human_gate.approved`.
  - A sealed model per slot means a typo or a read of a field the slot doesn't offer fails the check at load
    (FR-004).
  - Spec 002 says it types the variables and this spec decides what they are (002, Assumptions), which needs a
    contract node for each (M3).
- **Facts with no producer yet** (ledger 002-M3; critique C7): a late fact, one whose producer lands after
  Phase 2, is an optional field of its activation model, and the shipped requirement guards it with `has()`.
  An absent fact fails the requirement, so the gate doesn't pass, which matches RULE-05. A field left out of a
  sealed model instead would fail the type check and refuse the whole flow. Each fact the shipped flow needs
  before the freeze has one source:
  - `record.selection.decision`: the manufacturing-selection record's `decision`, on `main`;
  - `record.concept.handoff`, `light_review` and `critique`: `FactReader` in `facts.py`, one method each,
    giving the generated activation part or none. The Phase 2 default gives none. The end-to-end test feeds
    schema-valid synthetic parts through it, and a Phase 4 swap bead connects the producers.
- **Alternatives**:
  - scope the record contracts directly (rejected: the `oneOf` unions above);
  - untyped maps (rejected: ADR-0020 forbids `dyn`);
  - one model for every slot (rejected: a guard could then read `answer`, which only a human step has).

## R3. The key-gate rule in three places

- **Decision**:
  - the `record/policy` schema refuses `auto` on `gates.design_freeze` and `gates.release`, version 2.0.0;
  - the policy service reads `default: auto` as `ask` for those two gates and reports the source `key_gate`;
  - validation reports a gate decision with channel `auto` on either gate, whatever the policy says (FR-034), in
    `record/rules/decisions.py`.
- **Rationale**: constitution IV and FR-027. The schema stops a hand-written policy at read time. The service
  covers the default, which the schema allows by design. Validation catches a decision record written by hand,
  since gates guide and don't secure (ADR-0003). The existing validation rule skips any gate whose mode is `auto`
  (`record/rules/decisions.py:128`), so it changes.
- **Alternatives**: only the loader (rejected: see Complexity Tracking in the plan); a schema rule that refuses
  `default: auto` (rejected: FR-027 keeps `default: auto` valid and leaves both gates at `ask`).

## R4. `when` has no slot

- **Decision**: the loader checks every node that `flow/flow` types as `Common.Cel.CelExpression` or
  `CelExpressions`, found by `$ref` the way `docs/contract/versioning.md` says the interpreter finds them. There is
  no `when` field, so there is nothing to check under that name. M4 asks spec 002 and this spec to drop `when` at
  analyze.
- **Rationale**: FR-004, 002's FR-002, ADR-0020 and the design plan name `when`, but neither the contract nor the
  fixture has it. The edge guard is the edge's condition. Walking the contract's CEL nodes also covers any slot a
  later version adds.
- **Alternatives**: add a `when` field (rejected: no requirement says what it would gate).

## R5. Locations in the flow file

- **Decision**: the loader parses with the record service's strict loader, which refuses a duplicate key with its
  line (`record/formats.py:43`). It then composes the same text into PyYAML nodes and maps each JSON path to the
  start mark of its value. An issue carries the path, the line and column of the expression plus the CEL
  checker's offset inside it, the source line and a caret under the column. A block scalar (`>-`) is mapped line
  by line, so the caret lands on the folded text.
- **Rationale**: FR-003 and FR-004 need a location for every refusal, all in one pass. The strict loader already
  holds the duplicate-key rule, so the flow uses the same one.
- **Alternatives**: `ruamel.yaml` round-trip positions (rejected: a new dependency for what node marks give).

## R6. The CEL seam and the stub

- **Decision**: `cel.py` defines `FlowCel`, a protocol with two operations: `check(scope, expression)`, which
  returns the issues with their offsets and the output type, and `eval(program, activation)`, the name ADR-0020
  and 002's FR-022 use (ledger 002-M2). Spec 002's `CelHost` implements it as it is. Until that adapter lands, the default is `CelHostUnavailable`, which refuses every load
  with the finding `flow.load.cel_unavailable` and names spec 002's adapter. Tests use a stand-in on
  `cel-expr-python`, which checks syntax with every variable untyped, the way `tests/rule_lists.py` does on `main`.
- **Rationale**: FR-004 and FR-005 forbid running anything spec 002 didn't check or verify. A stub that skipped
  the check would ship an unchecked flow, and a refusing one can't (constitution V).
- **What the stand-in can't do**: type-check. The cases of US2 that need types, a requirement that gives a number
  and a field the scope lacks, run only once spec 002's adapter is in, and the tasks mark them so.
- **Swap point**: the `FlowCel` argument of `load_flow`. Spec 002's tasks pass the adapter, and the loader tests
  rerun.

## R7. The Phase 2 transition input

- **Decision**: the Phase 2 service is `transition(state, to=None, version=None, request=None)`. `request` is
  the generated `Flow.Flow.GateDecisionRequest` model on `main`. When the approvals spec's `TransitionRequest`
  lands, the service takes it whole, and `GateDecisionRequest` goes with spec 16's contract change.
- **Rationale**: ADR-0017 forbids a hand-written copy of a shape. `GateDecisionRequest` already holds the
  approval part (status, channel, who, quote, the provisional decision), and `to` and `version` are plain
  arguments. The service needs nothing that isn't generated.
- **Alternatives**: an in-process dataclass shaped like the transition request (rejected: a copy of a wire shape,
  however internal); waiting for spec 16 (rejected: Q1).

## R8. The decision writer seam

- **Decision**: `decisions.py` defines `DecisionWriter`, a protocol with one method that takes a generated
  `record/decision` model and writes it. The Phase 2 default writes through `record.store.save_decision`, which
  already refuses a duplicate decision (`record/store.py:377`). The decision id is the next free `DR-NNN`.
- **Until spec 16 adds the fields** (M1): a gate decision names its gate, stage and version. The transition it
  approves is the one edge through that gate. In the shipped flow each gate sits on at most one edge, and
  `test_shipped_flow.py` checks that; the loader adds no rule for it. The `release` gate sits on no edge and
  approves no transition: its approval is a step at stage `release` that leaves the stage there (FR-057).
- **Swap point**: the engine's `DecisionWriter` argument. Spec 16's writer replaces the default, and the
  transition tests rerun.

## R9. Staying inside the complexity limits

- **Decision**: each transition runs as a fixed list of step functions over one `TransitionState`: resolve the
  edge, check the order, check the step's requirements, write the decisions, move the stage, derive the next
  actions. Each returns `None` to continue, or a refusal. The gate kinds are a table from kind to its steps, not
  branches.
- **Rationale**: `C901` caps a function at 10 branches and `PLR0913` at five arguments. Spec 011 uses the same
  one-state pattern for its chain (011, research R6).

## R10. Gate state is derived, never stored

- **Decision**: a gate's state is computed on every call from the decision records:
  - its latest `provisional`, `approved` or `void` decision on the version in question;
  - minus any approval that a later VOID reopens: a VOID on gate G reopens G's stage and every later stage for
    which `void_scope` holds, which in the shipped flow are the stages built on the voided version.

  When the record's `flow.stage` is later than the voided stage, the VOID moves it back there. Analyze confirmed
  this reading of "reopen" in FR-017, which also fixes when the engine processes an automatic VOID: at the next
  transition call, before that call's step. Nothing is cached.
- **Rationale**: constitution VI and SC-009. FR-017 asks for one VOID for the gate, not one per reopened stage,
  so the reopening has to be derived.
- **Alternatives**: a VOID decision per reopened gate (rejected: FR-017 records one VOID); a gate-state table in
  `state.sqlite` (rejected: SC-009).

## R11. The test-only mode override

- **Decision**: `FlowEngine` takes an optional `mode_override`, a mapping from gate id to mode, that the caller
  passes. The server and the CLI never pass it. The policy contract has no such field, and a contract test checks
  that. The override obeys the key-gate rule too: `auto` on design freeze or release is refused.
- **Rationale**: FR-028.

## R12. Service-class scope without its table

- **Decision**: `obligations.py` reads service-class scope through one function. Until spec 007's table and
  `scope.in_scope()` land (007, FR-032 and FR-033; lead 001-Q4), that function says every obligation is in scope.
  Then it calls `scope.in_scope()`, where an unknown or absent class keeps every obligation in scope, and an
  out-of-scope obligation becomes an information finding that names the rule and the class (FR-020).
- **Rationale**: a stub that guessed a scope would rewrite results without a source. Keeping everything in scope
  can block a fit-only prototype wrongly (IR-048 stays open) but never passes an unproved one (RULE-05).
- **Swap point**: that one function.

## R13. Next actions

- **Decision**: `next_actions.py` returns a list of generated `EnvelopeNextAction` models, most useful first, and
  the engine returns them with its status and findings to the caller. Spec 008's builder puts them into the
  envelope (FR-037). The first entry after a refusal is the missing step's transition call, with the `to` and
  `version` the record gives (FR-039).
- **Rationale**: spec 008 owns the envelope and its order. The engine owns only what the gate state allows next
  (FR-038). Spec 008's guide reads the same function (008, FR-017), so the guide and a transition result agree.

## R14. The stage check

- **Decision**: `FlowStageCheck` implements spec 011's `StageCheck.check(context, stage_gate_class)`. It reads
  the current stage from the project's product record and evaluates `stage_checks[class]` against
  `StageCheckActivation`. It returns allowed, or refused with a reason and the next action toward the first stage
  where the class runs. It refuses with `flow.stage_check.unknown` when the record can't be read, the flow has no
  `stage_checks`, or the condition fails to evaluate. Class `none` never reaches it (011, FR-040), and it holds
  no rule for `none`.
- **The shipped conditions** (FR-046, FR-057): `seal` at `layout` and every later stage, `freeze` at
  `design_freeze`, and `release` at `release` with the release gate approved in `gates`. They are written against
  `stage.index` and the stage ids, so a reordering of the stage enum shows up as a check failure, not a silent
  change. A `release` ask refused for want of the approval names the release gate's transition first.

## R15. Policy-provider contributions as inputs

- **Decision**: `load_flow` takes the contributions as loaded inputs: each provider's name, its
  `PolicyContribution` model and the verified bundles of its rule lists, from spec 002's host (002, FR-039). The
  loader refuses a contribution by FR-006. The merge runs by FR-035 and FR-036. Phase 2 tests use synthetic
  contributions, because no policy provider has a phase (002, Assumptions).
- **Provenance**: a contribution is reported under the stamp's `providers`, with the provider's name and version
  and the sha256 of its contribution files (M10).

## R16. The design freeze

- **Decision**: when the design-freeze gate's human step passes, `freeze.py`:
  1. reads the sealed version and its manifest sha256 through spec 003's seal service (until then, the evidence
     reader);
  2. runs `record.evidence.assess` on it;
  3. refuses, naming the refusal, when the acceptance is refused, when spec 003's presence check finds cited bytes
     absent, or when its collision check finds the label collided (ledger 003-M1);
  4. verifies the manifest sha256 and the cited bytes again, and refuses with `flow.freeze.changed` when either
     changed since step 1 (FR-065);
  5. otherwise writes `flow.frozen {version, manifest_sha256, decision, evidence_sha256}` through the write
     boundary (FR-061).

  The digest is the acceptance digest in `record/evidence/digest.py`, which hashes the cited files' bytes.
  `freeze.py` also holds the frozen-marker reader, which spec 003's baselines read (003 bead `bhn-psgd`).
- **Rationale**: FR-047 to FR-049. The assessment and the digest exist on `main`, so the freeze adds no second
  way to judge evidence.

## R17. The write boundary (added at analyze)

- **Decision**: `boundary.py` writes a decision and its effect in that order, each file replaced whole (a temporary
  file, then a rename in the same folder). A call records the sha256 of each record file it read; before it writes,
  the boundary hashes them again and refuses with `flow.write.conflict` when one changed. After a failure between
  the two writes, the decision stands and the effect is absent. The decision relaxes nothing on its own, because
  the modes come from the policy file, the stage from the product record and the frozen state from `flow.frozen`.
  The next call for the same step finds the decision and writes only the effect (FR-061).
- **Rationale**: security review S1. One person may run `benchhand policy set` while an agent calls
  `flow.transition`. Spec 003 forbids lock and PID files as run guards (003, FR-049), and a lease in
  `state.sqlite` would not survive the deletion SC-009 allows, so the check compares content instead.
- **Alternatives**: a project lock file (rejected: 003 FR-049); writing the effect first (rejected: a stage move
  or a relaxation without its decision is what S1 forbids).

## R18. Bounds and disclosure (added at analyze)

- **Decision**: `limits.py` holds the FR-063 constants: 1 MiB and 64 levels per file, the same bounds spec 011
  sets on arguments (011, FR-069); 100 issues per load; 10,000 entries per activation list. A CEL cost budget
  stays with spec 002, which defers it, so the list bound is what caps a comprehension's work. Findings follow
  FR-064: project-relative or named-root paths, a one-line excerpt of the expression only, and no raw parser text
  in a log.
- **Rationale**: security reviews S3 and S4. The shipped flow is about 220 lines, far inside every bound.
