<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# Feature Specification: Flow engine and gate policy

**Feature Branch**: `specs/001-flow-engine-gate-policy`

**Created**: 2026-11-28

**Status**: Draft

**Input**: User description: "Platform spec 14 of the owner's list, Flow engine and gate policy. It covers the
`flow-engine`, `gate-policy` and `middleware-chain` capabilities and their tools, and replaces the draft
`docs/specs/flow-engine.md` with its blocks FE-1 to FE-14."

Gates steer the standard design process. They are not a security control (ADR-0003). The engine makes the
process data, refuses an out-of-order step with its reason and the step that comes first, and becomes the
normal writer of the stage. In the prototype the agent wrote the stage and the gate decisions by hand, and
validation caught mistakes only afterwards.

This spec owns the flow's rules: the flow definition, the transitions, the gate modes, the stage check's
decisions and the next actions that follow from the gate state. Spec 011 owns the tool descriptor and the
middleware chain, whose policy step calls the stage check. Spec 008 owns the result envelope and the finding
order. The approvals spec, item 16 of the owner's list, owns decision records, approvals and their scopes.

Actors:

- **The user** approves gates and chooses how each gate asks.
- **The agent** moves the flow through one transition call and follows the refusals and next actions it gets back.
- **The flow author**, a benchhand maintainer, writes the flow definition and its rule lists.
- **A policy-provider author** adds rule lists and gate requirements as data, without code.

## Clarifications

### Session 2026-11-28

- Q: Does this spec own the middleware chain, or only its policy step? → A: Neither. Spec 011 owns the tool descriptor and the whole chain: validation, policy, audit, provenance, cache and telemetry. This spec owns the policy rules that 011's policy step calls: the gate modes, the stage check's decisions and `policy.get`. The flow tools are described as 011 descriptors.
- Q: Which tools does the stage check cover? → A: Only the version seal, the design freeze and release packaging. Every other tool, a tool that writes a sealed check, drawing or render bundle included, runs at any stage.
- Q: How does the agent read and change the gate modes over MCP? → A: It reads them with `policy.get`. They change only through `benchhand policy set`, which the user runs from the command line. No MCP tool changes them.
- Q: Do the approvals blocks AP-1 to AP-9 stay in their own spec? → A: Yes. The approvals spec, item 16 of the owner's list, owns them and depends only on 011's descriptor. This spec specifies no approval, decision record or approval scope, and names item 16 as the boundary.
- Q: Does this spec build the result envelope and order its findings? → A: No. Spec 008 owns the envelope builder and the finding order. This spec keeps only the next actions it derives from the gate state.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - An out-of-order step is refused with the step that comes first (Priority: P1)

The agent asks the flow to move. A plain edge moves at once. A step that skips a gate, or a human gate
without the user's approval, is refused. The refusal says why and names the call that comes first, so the
agent does not have to reread the guide.

**Why this priority**: This is the engine's reason to exist (ADR-0003). Without it the process stays prose,
and the agent can skip steps or approve without asking.

**Independent Test**: On a synthetic record at a known stage, call the transition with a plain edge, a
skipped gate, a human gate without an approval, a human gate with an empty answer and a human gate with a
valid approval. Check the new stage and the decision records after each call.

**Acceptance Scenarios**:

1. **Given** a record at a stage whose next edge has no gate, **When** the agent asks for that edge, **Then** the stage moves and no approval is needed.
2. **Given** a record at `layout`, **When** the agent asks to move past an open gate, **Then** the call is refused with a reason and a next action that names the missing step first, and the stage does not move.
3. **Given** a single human gate under the default mode, **When** the agent asks to pass it without an approval, **Then** the call is refused and the next action is that gate's transition with `needs_user` true.
4. **Given** a human gate, **When** the answer is empty, blank or declined, **Then** the gate stays open and no approval is recorded.
5. **Given** a human gate, **When** the approval names who decided and quotes their words through a human channel, **Then** the gate passes, and the engine records the decision through the approvals spec's decision writer, naming the transition it approves.

---

### User Story 2 - A broken flow definition fails at load with every issue located (Priority: P1)

The flow author edits the flow definition. When it loads, every problem is reported in one pass, each with
its path in the file, its line, its column and a caret, before any flow runs.

**Why this priority**: A typo in a guard otherwise fails in the middle of a flow, possibly after the user
has approved earlier gates. Every other story depends on a flow that loads.

**Independent Test**: Load the prototype fixture flow, which must load clean. Then load copies seeded with
each refusal case, and one copy with a guard typo and a non-boolean requirement together.

**Acceptance Scenarios**:

1. **Given** a flow with a duplicate key, two gates with one id, an edge naming an undeclared gate, or a literal `"none"` in the flow's own fidelity list, **When** it loads, **Then** each case is refused with its location.
2. **Given** a flow with a typo in one guard and a requirement that gives a number, **When** it loads, **Then** both issues are reported together, each with its path, line, column and caret.
3. **Given** the shipped flow, **When** it loads, **Then** it reports no issue, and every edge of the prototype flow at the reference commit is in it.

---

### User Story 3 - A built version passes a staged gate in three steps, and a VOID reopens what it touched (Priority: P2)

A staged gate (L1 to L4) approves a built version in three steps: provisional after the fast checks, the
full check on the same version, then the user. A change the user names at the human gate, or a failing full
check, voids the provisional approval and reopens that stage and the later stages built on it.

**Why this priority**: The staged gates carry most of the design work. Without them, building on an
unchecked version or approving a version whose full check failed goes unnoticed.

**Independent Test**: On a synthetic record, take one staged gate through provisional, full check and human
approval. Then repeat with a failing full check, and with a VOID the user names, and check which stages
reopen.

**Acceptance Scenarios**:

1. **Given** a version whose fast checks all passed and are current, **When** the agent asks for the provisional step with that version, **Then** the engine records the provisional decision itself and the edge advances.
2. **Given** a fast check that failed or is stale for that version, **When** the agent asks for the provisional step, **Then** the call is refused.
3. **Given** a provisional gate, **When** a full check on another version is offered, **Then** it does not count for the gate.
4. **Given** a failing full check on the provisional version, **When** it is recorded, **Then** the engine records one VOID for that gate. The voided stage and the stages the VOID scope selects reopen, and earlier stages keep their state.

---

### User Story 4 - A gate judges each obligation on its assessed evidence (Priority: P2)

A gate judges each obligation from the evidence assessment: approved waivers settle what they cover, an
out-of-scope obligation shows as an information row, and unknown never passes.

**Why this priority**: False fails block a valid prototype (IR-048), and false passes ship an unproved
design (RULE-05). Both make gates noise.

**Independent Test**: Run gate evaluations on synthetic assessments: a fail settled by an approved waiver,
the same fail without it, an out-of-scope fail on a fit-only design, an unknown obligation, and a packet of
passes and not-assessed checks.

**Acceptance Scenarios**:

1. **Given** a process-check fail settled by an approved waiver bound to its bundle, **When** the gate is evaluated, **Then** the fail does not block, and the same fail without the waiver does.
2. **Given** a `fit_assembly` design with unknown strength, **When** it reaches analysis and design freeze, **Then** the out-of-scope obligation shows as an information row that names the rule and the class, and blocks no gate. A production design with the same gap still blocks.
3. **Given** an unknown obligation, **When** the gate is evaluated, **Then** the gate does not pass.
4. **Given** a packet of passes and not-assessed checks, **When** it is aggregated, **Then** the result is not_assessed.

---

### User Story 5 - The user chooses how each gate asks, and key gates always ask (Priority: P2)

The user sets a mode per gate (`ask`, `chat` or `auto`) and the rigor. Every relaxation cites the decision
that records it. Under a key-gates profile, the middle gates close on a passing full check without the user,
and the design-freeze and release gates always need the user.

**Why this priority**: Without modes, every gate asks and a long project stalls (IR-061). Without the
key-gate rule, a project could freeze or release without anyone approving it.

**Independent Test**: Load policies with no file, with `chat` and `auto` on a middle gate, with a relaxation
without its decision, with `auto` on design freeze, and with `default: auto`. Then run the gates under each.

**Acceptance Scenarios**:

1. **Given** no policy file, **When** any gate is reached, **Then** it asks, and the rigor is `standard`.
2. **Given** a mode other than `ask` without the decision that records it, **When** the policy loads, **Then** it is refused.
3. **Given** a policy that sets the design-freeze or release gate to `auto`, **When** it loads, **Then** it is refused.
4. **Given** `default: auto`, **When** the gates run, **Then** design freeze and release still ask and every other gate closes under `auto`.
5. **Given** a key-gates policy, **When** the detail gate's full check passes, **Then** the gate closes without the user, and its decision cites the relaxation decision and the full-check packet.
6. **Given** a change made with `benchhand policy set`, **When** it is saved, **Then** a decision record holds it.
7. **Given** any policy, **When** the agent reads it with `policy.get`, **Then** it gets every gate's effective mode and the rigor, and no MCP tool can change them.

---

### User Story 6 - Every flow result names the next step (Priority: P2)

From the gate state, the engine derives the calls that make sense next: the missing step after a refusal, the
human gate a passing full check leaves open, the provisional step after passing fast checks. Spec 008 builds
the envelope that carries them.

**Why this priority**: The agent follows the next actions instead of rereading the guide (ADR-0011). A wrong
or missing next action sends it to the wrong step.

**Independent Test**: Put a synthetic record in each gate state and ask the engine for its next actions:
after a refused transition, after a passing full check, and after passing fast checks.

**Acceptance Scenarios**:

1. **Given** a transition refused past a missing step, **When** the next actions are derived, **Then** the first one is that step's transition call.
2. **Given** a human gate refused without an approval, **When** the next actions are derived, **Then** they name that gate's transition with `needs_user` true.
3. **Given** a passing full check that leaves a human gate open, **When** the next actions are derived, **Then** they list that gate's transition with `needs_user` true.
4. **Given** passing fast checks on a staged gate, **When** the next actions are derived, **Then** they list the provisional step with its version and `needs_user` false.

---

### User Story 7 - Only a seal, a freeze or a release is checked against the stage (Priority: P2)

The user can explore: build and check at any stage. Spec 011's policy step asks the engine's stage check
about the version seal, the design freeze and release packaging only. A design freeze records the evidence
digest of its assessment, and is refused when the assessment refuses.

**Why this priority**: Stage checks on every tool would stop exploration. No stage check on freeze and
release would let a version be frozen out of order or without its evidence.

**Independent Test**: Ask the stage check about each of the three classes at every stage. Freeze a version
with a passing assessment and with a refusing one.

**Acceptance Scenarios**:

1. **Given** any stage, **When** the stage check is asked about a tool of class `none`, **Then** it has no rule for it, so building and checking run at any stage.
2. **Given** a stage before design freeze, **When** the stage check is asked about a freeze or a release, **Then** it refuses with a reason and a next action.
3. **Given** the design-freeze approval and an assessment that passes, **When** the freeze is recorded, **Then** the frozen marker names the sealed version and carries the evidence digest.
4. **Given** an assessment that refuses, **When** the freeze is asked for, **Then** it is refused, names the refusal, and records no frozen marker.

---

### User Story 8 - Policy providers add rules without code (Priority: P3)

A policy-provider author contributes rule lists and gate requirements. They combine with the flow's own in a
fixed order, and no contribution can waive the flow's rigor requirements.

**Why this priority**: Providers are part of the first release (D6), but a project runs without one.

**Independent Test**: Run the merge on the prototype rule lists with synthetic contributions for each kind and
each reserved no-match value.

**Acceptance Scenarios**:

1. **Given** two contributions and the flow's list of one kind, **When** they are evaluated, **Then** they run in ascending provider name, then the flow's list, and the first value that is not the kind's no-match value is the result.
2. **Given** a contributed rigor list, **When** rigor is evaluated, **Then** the result is the union of every list's messages, and the flow's messages remain.
3. **Given** a contributed requirement for a gate the flow does not declare, **When** the flow loads, **Then** it is refused.

---

### User Story 9 - A project reaches a frozen version with no hand edit (Priority: P3)

A synthetic project moves from the first stage to a frozen version, through a provisional and VOID cycle,
using only the engine's services. Nobody edits the record by hand.

**Why this priority**: It proves the pieces fit. Each piece is tested on its own first.

**Independent Test**: The end-to-end flow test on a synthetic record, from `ground` to `layout` and on to a
frozen version, through the services only.

**Acceptance Scenarios**:

1. **Given** a synthetic record, **When** the flow advances a stage, **Then** its decision record is written and the selection digest refreshed through the services, with no hand edit.
2. **Given** a version that went through a provisional step and a VOID, **When** it is frozen, **Then** only the user's approval freezes it.

---

### Edge Cases

- A transition names a target the flow does not declare: refused with a reason and the next valid call.
- A provisional step is asked for twice for the same gate and version: the second call changes nothing (idempotent).
- An approval that the transition request's contract refuses, such as one through `form` or with a blank name or quote, never reaches the engine. Spec 011's validation step refuses it, and the approvals spec defines the contract.
- A merged fidelity is outside `F0` to `F3`, or a dispatch handler id names no handler: UNKNOWN with a finding that names the value.
- A computed `"none"` from the flow's own fidelity list: UNKNOWN with a finding.
- The policy names a gate the flow does not declare: refused at load.
- The record was edited by hand to advance a stage: not prevented; validation reports it as a finding.
- A gate decision with channel `auto` sits on the design-freeze or release gate: validation reports it, whatever the policy says.
- The state database and caches are deleted mid-flow: the stage, the decisions and the policy survive, because they live in the record.
- The stage check can't evaluate its condition for a seal, a freeze or a release: it refuses, never allows.
- Evidence stamped as a concept overlay is offered to a gate: it never counts as record geometry.

## Requirements *(mandatory)*

### Functional Requirements

**The flow definition and its loading**

- **FR-001**: The flow definition MUST hold:
  - every stage of the record's stage list, with a guide fragment per role;
  - the gates, with their kind and requirements;
  - the edges, with their gate and guard;
  - the VOID scope and the rule lists.

  It MUST validate against the flow contract. (Source: ADR-0014; constitution IV; `docs/contract/flow.md`, "Stages, gates and edges".)
- **FR-002**: The shipped flow MUST reproduce the prototype's graph at the reference commit: every stage, the four single human gates (`intent`, `variant`, `design_freeze`, `release`), the staged gates at L1 to L4 (`layout_freeze`, `parts`, `detail`, `analysis`), every edge and the VOID scope. Its human requirements MUST read the gate's mode. (Source: ADR-0012; constitution VIII; the prototype fixture at `412b5d9`.)
- **FR-003**: Loading MUST refuse:
  - a duplicate YAML key;
  - two gates with one id;
  - an edge that names an undeclared gate;
  - a standalone expression that does not compile or type-check;
  - an output of the flow's own fidelity list that is the literal `"none"`.

  (Source: `docs/contract/flow.md`, "Stages, gates and edges" and "Reserved values".)
- **FR-004**: Loading MUST check every standalone expression (gate requirements, edge guards, `when`, the VOID scope and the approval-scope selector) once, against its scope, and MUST report every issue in one pass with the expression's path in the file, its line, its column and a caret. Requirements, guards and `when` MUST give a boolean. (Source: ADR-0020, "Standalone expressions"; design plan §5.)
- **FR-005**: The engine MUST evaluate rule lists only from the rules bundle that the CEL pipeline verified, and MUST NOT run a list the pipeline refused. (Source: ADR-0020, "Compilation and the rules bundle".)
- **FR-006**: Loading MUST refuse a contributed rule list whose last choice is not its kind's no-match value, and a contributed requirement for a gate the flow does not declare or a step that gate does not have. (Source: ADR-0020, "Open items", decided 2026-11-27; `docs/contract/policy.md`, "Provider contributions".)

**Records and transitions**

- **FR-007**: Every record MUST be validated against its schema before it enters an evaluation, and a malformed record MUST give findings, never a crash. Spec 008 defines how a result carries them. (Source: design plan §5; ADR-0020, "Presence semantics"; RULE-08.)
- **FR-008**: One transition call, with an optional target, version, decision and approval, MUST be the only way the flow moves. It replaces the dropped `flow.advance`, `flow.record_decision` and `flow.record_provisional`. (Source: owner, 2026-11-27, `docs/contract/flow.md`, "Decided 2026-11-27: one transition tool".)
- **FR-009**: Which steps need an approval MUST come from the gate's kind in the flow and its mode in the policy. A plain edge MUST need no approval. (Source: owner, 2026-11-27.)
- **FR-010**: An out-of-order transition MUST be refused with status `refused`, a reason and at least one next action that names the missing step or approval. The stage MUST NOT move. (Source: ADR-0003; `docs/contract/envelope.md`; design plan, Verification.)
- **FR-011**: A human gate MUST be refused without an approval, unless its mode is `auto`, when the engine records the decision with channel `auto`. What an approval holds, its channels, who decided and the quote, is the transition request of the approvals spec (item 16, AP-9). (Source: owner, 2026-11-27; `docs/contract/flow.md`, "Gate decisions".)
- **FR-012**: An empty, blank or declined answer MUST leave the gate open and record no approval. (Source: design plan §11; `docs/contract/flow.md`, "Gate decisions".)
- **FR-013**: A single human gate MUST advance on the user's approval. (Source: `docs/contract/flow.md`, "Stages, gates and edges".)
- **FR-014**: The provisional step of a staged gate MUST name its version and MUST be refused unless every fast check for that version passed and is current, its fingerprints matching. The engine MUST record the provisional decision itself with channel `auto`, through the approvals spec's decision writer. The step MUST be idempotent per gate and version, MUST never take an approval, and the edge MUST advance there. (Source: owner, 2026-11-27.)
- **FR-015**: The full check of a staged gate MUST run on the provisional version, and a full check on another version MUST NOT count for the gate. The human step MUST open only after the full check passes. (Source: `docs/contract/flow.md`, "Stages, gates and edges".)
- **FR-016**: A staged gate's human step MUST require that the full sweep left no unproved between-sample intervals, or that a decision on the same version accepts them. What the human decision cites is the approvals spec's. (Source: owner, 2026-11-27, `docs/contract/flow.md`, "Gate decisions" and "The prototype fixture".)
- **FR-017**: A VOID MUST reopen the voided stage and every later stage the VOID scope selects, and MUST leave earlier stages as they are. A VOID the user names MUST come as a transition with decision `void` and an approval. After a failing full check or a MAJOR light-review finding, the engine MUST record one VOID itself. What a VOID decision cites is the approvals spec's. (Source: `docs/contract/flow.md`; ADR-0019, decision 5; design plan, Verification.)
- **FR-018**: The engine MUST be the normal writer of the stage and the gate decisions, and MUST write decisions through the approvals spec's decision writer (item 16, AP-1). A stage advance MUST be approved only by its gate's decision record, which names the transition it approves. A direct edit of the record MUST NOT be prevented; validation reports it. (Source: RULE-35; ADR-0003; design plan §5.)

**Gate obligations**

- **FR-019**: A gate MUST judge each obligation from the evidence assessment, which applies approved and scoped dispositions, and never from the raw packet outcomes. (Source: IR-001.)
- **FR-020**: The gates MUST apply the service-class scope at every stage, from the one contract-defined table of classes and rule dispositions, and MUST keep no class list of their own. An out-of-scope obligation MUST show as an information finding that names the rule and the class, its result MUST NOT be rewritten, and a known fail out of scope MUST block no gate. (Source: IR-048; IR-049; RULE-27.)
- **FR-021**: Unknown MUST never count as pass, and a gate MUST NOT drop an obligation without a finding. An aggregate of passes and not-assessed checks MUST report not_assessed. Results MUST order fail, unknown, not_assessed, pass. (Source: RULE-05; RULE-34; constitution V.)
- **FR-022**: A merged fidelity outside `F0` to `F3`, a dispatch handler id that no handler has, or a computed `"none"` from the flow's own fidelity list MUST give UNKNOWN with a finding that names the value, never a pass. (Source: `docs/contract/flow.md`, "Rule lists"; RULE-05.)
- **FR-023**: Evidence stamped as a concept overlay MUST never count as record geometry toward a gate obligation. (Source: RULE-47.)
- **FR-024**: Removed at clarification. Refusing freeze and release while an approved item is changed since its approval, or a migrated decision is unconfirmed, is the approvals spec's (item 16, AP-7). (Source: owner, 2026-11-28.)

**Gate policy**

- **FR-025**: The project's policy MUST set each gate's mode, `ask`, `chat` or `auto`, a default for gates without their own entry, and the rigor, `standard` or `regulated`. Without a policy file, every gate MUST ask and the rigor MUST be `standard`. (Source: ADR-0003; `docs/contract/policy.md`.)
- **FR-026**: Every mode other than `ask`, the default included, MUST cite the decision that records the relaxation, and a policy without that citation MUST be refused at load. (Source: ADR-0003; design plan D3; the policy contract.)
- **FR-027**: The design-freeze and release gates MUST always need the user's explicit approval. A policy that sets either gate to `auto` MUST be refused at load, and `default: auto` MUST leave both at `ask`. Any other gate MAY be `auto` when the policy cites the decision that set it. (Source: owner, 2026-11-28; constitution IV.)
- **FR-028**: A test MUST set a gate mode through a test-only override that the engine's caller passes in. The policy file MUST have no such field. (Source: owner, 2026-11-28.)
- **FR-029**: A gate's requirements MUST be able to read the gate's mode. (Source: design plan §5; `docs/contract/policy.md`.)
- **FR-030**: Every policy change MUST write a decision record, through one policy service and the approvals spec's decision writer. `benchhand policy set` MUST be that service's only caller outside tests, and no MCP tool MAY change the policy. (Source: design plan D3 and Verification; ADR-0003; owner, 2026-11-28.)
- **FR-031**: Under `regulated`, the rigor lists' requirements MUST apply as well as each gate's own. Rigor MUST be the union of every list's messages, each once, in the order first given, and MUST hold only when that union is empty. No list MAY waive a message. (Source: owner, 2026-11-27; `docs/contract/policy.md`.)
- **FR-032**: Under a key-gates policy, a middle gate whose mode is `auto` MUST close without the user when its full check passes, and its decision MUST cite the relaxation decision and the full-check packet. The key gates, `intent`, `variant`, `design_freeze` and `release`, MUST still need the user, and in that profile the variant gate means CONCEPT. (Source: IR-061; RULE-14; owner, 2026-11-28.)
- **FR-033**: A migrated project MUST ask at every gate until someone adds a policy, and the migration report MUST tell a project that used the prototype's key-gates profile how to set its policy. (Source: `docs/contract/policy.md`; `docs/contract/record-migration.md`.)
- **FR-034**: Validation MUST report a gate decision with channel `auto` on the design-freeze or release gate as a finding, whatever the policy says. (Source: owner, 2026-11-28; ADR-0003.)

**Policy-provider contributions**

- **FR-035**: For each rule-list kind, the engine MUST evaluate the contributed lists in ascending provider name, then the flow's list, whose result is final. For `checks_by_iteration`, `dispatch` and `fidelity`, a list that gives the kind's no-match value (`[]`, `"unknown"`, `"none"`) MUST pass to the next list, and the first other value MUST be the result. (Source: owner, 2026-11-27; ADR-0020, "Open items".)
- **FR-036**: A gate's contributed requirements MUST hold as well as the flow's, checked after the flow's in the same provider order. (Source: `docs/contract/policy.md`, "Provider contributions".)

**Next actions from the gate state**

- **FR-037**: Every flow result MUST be the result envelope of spec 008, built by spec 008's builder. This spec defines no envelope part. (Source: owner, 2026-11-28; ADR-0017.)
- **FR-038**: The engine MUST derive next actions from the gate state, for its own results and for any result that changes what the gate state allows next, such as a check. Each is a call that makes sense next, most useful first, with the arguments the record fills, a reason, and `needs_user` when the call needs the user. The next-action shape is spec 008's. (Source: ADR-0011; design plan §9.)
- **FR-039**: A refused transition MUST name the missing step or approval as a transition call. The call MUST carry the target and the version that the record gives, and `needs_user` true when the step needs an approval. (Source: `docs/contract/flow.md`, "Gate decisions"; owner, 2026-11-27.)
- **FR-040**: A result that leaves a human gate open, such as a passing full check, MUST list that gate's transition call with `needs_user` true. A result with passing fast checks on a staged gate MUST list the provisional step with its version and `needs_user` false. (Source: owner, 2026-11-28.)
- **FR-041**: Spec 008 owns the finding order and the guidance that names the first actionable finding. The engine's findings MUST carry the subject and the `path:line` that the order reads. (Source: owner, 2026-11-28; constitution V.)
- **FR-042**: Spec 008 owns how a YAML error becomes a finding with its file, its line and the offending value (IR-085). The engine MUST report its parse errors through it. (Source: owner, 2026-11-28; RULE-08.)

**The stage check**

- **FR-043**: The engine MUST give the stage check's decision that spec 011's policy step asks for a tool of class `seal`, `freeze` or `release`: allowed, or refused with a reason and a next action in the shape of FR-010. It MUST hold no stage rule for a tool of class `none`, so building, checking, analysis, drawing, rendering and record operations run at any stage. (Source: owner, 2026-11-28; constitution IV.)
- **FR-044**: Only the version seal, the design freeze and release packaging MUST be stage-checked. A tool that writes a sealed check, drawing, render, capture or docset bundle is building or checking, of class `none`. (Source: owner, 2026-11-28.)
- **FR-045**: The stages at which each of `seal`, `freeze` and `release` may run MUST be data in the flow definition, a condition that loading checks like every standalone expression (FR-004). A condition that can't be evaluated MUST refuse, never allow. (Source: constitution IV; ADR-0014; RULE-05.)
- **FR-046**: The shipped flow MUST allow `freeze` only at `design_freeze`, `release` only at `release`, and `seal` at `layout` and every later stage. Recording the freeze through the design-freeze gate is a transition, ordered by the gate graph (FR-047). (Source: owner, 2026-11-28; the prototype fixture at `412b5d9`.)

**The design freeze**

- **FR-047**: The design-freeze approval MUST record the frozen marker on a sealed version with the evidence digest of its assessment. A freeze MUST require the evidence digest, and MUST be refused when the evidence assessment refuses, naming the refusal and recording no frozen marker. The digest MUST hash the cited files' bytes, never a fingerprint memo. (Source: owner, 2026-11-28; constitution V; ADR-0023 §5, IR-191.)
- **FR-048**: Before the design-freeze approval, the frozen marker MUST be unset, and no built version MAY stand in for a freeze. (Source: IR-086.)
- **FR-049**: Only the user's approval MAY freeze a version, including a version that went through a provisional step and a VOID. (Source: constitution IV; prototype `test_validate.py:454`.)

**The flow tools, as spec 011 descriptors**

- **FR-050**: The agent MUST read the gate modes and the rigor with `policy.get`. They MUST change only through `benchhand policy set`, an admin operation that the user runs from the command line. No MCP tool MAY change them, and the catalogue's `policy.set` MCP entry MUST be dropped. `benchhand policy get` MUST run the `policy.get` descriptor. (Source: owner, 2026-11-28; spec 011, FR-007 and FR-018.)
- **FR-051**: A flow test MUST advance a stage, write its decision record and refresh the selection digest through the services, with no hand edit of the record. (Source: IR-083.)
- **FR-052**: Each flow tool MUST declare one spec 011 descriptor with these values:

  | Field | `flow.transition` | `flow.guide` | `policy.get` | `benchhand policy set` |
  |---|---|---|---|---|
  | Title | Move the flow | Guide for the current stage | Read the gate policy | Change the gate policy |
  | Description | Moves the flow along one edge or gate step and records the decision the step needs. Needs a valid record. A human step needs the user's approval unless the gate's mode is `auto`. A provisional step needs a version whose fast checks passed and are current. | Returns the current stage and its goal, the steps for a role, the tools relevant now, the open gates with what each needs, and the next action. Needs a valid record. | Returns each gate's effective mode, the decision each relaxation cites, and the rigor. Without a policy file, every gate reads `ask` and the rigor `standard`. | Sets one gate's mode, the default or the rigor, and records the decision that holds the change. Refuses `auto` on `design_freeze` and `release`. |
  | Access | `write` | `read` | `read` | `admin` |
  | Stage-gate class | `none` | `none` | `none` | `none` |
  | Input contract | the transition request in `flow/flow`, which the approvals spec defines (AP-9) | a guide request with an optional role and unit | an empty object | a policy-change request |
  | Payload contract | a transition payload: the stage after the call, the gate state and the decisions written | a guide payload | the effective policy | the effective policy and the decision written |
  | Execution mode | `sync` | `sync` | `sync` | `sync` |
  | Idempotency key | none | none | none | none |
  | Phase | 3 | 3 | 3 | 3 |
  | Flag | none | none | none | none |
  | Annotations | not read-only, not destructive, not idempotent, closed world | read-only, not destructive, idempotent, closed world | read-only, not destructive, idempotent, closed world | not read-only, not destructive, not idempotent, closed world |

  `benchhand policy set` is never registered as an MCP tool. (Source: owner, 2026-11-28; spec 011, FR-002, FR-006 to FR-008 and FR-017.)
- **FR-053**: Each flow tool's input and payload contracts MUST have one source in TypeSpec under `contracts/`. This spec adds the guide request, the guide payload, the transition payload, the effective policy and the policy-change request. The transition request is the approvals spec's. (Source: ADR-0017; constitution II; spec 011, FR-003.)
- **FR-054**: Each flow tool MUST report to spec 011's chain every record file and policy-provider contribution file it read. The flow tools call no provider. A flow tool MUST refuse by returning an envelope, never by raising an error. (Source: spec 011, FR-026 and FR-051.)
- **FR-055**: The flow tools MUST specify no argument validation, audit, provenance, caching or telemetry of their own, which spec 011 owns. No engine decision MAY read the audit. (Source: spec 011, FR-046 and FR-057.)
- **FR-056**: The flow tools' catalogue entries MUST use spec 011's vocabularies: `flow.transition` and `policy.get` have class `none`, and `requests-transition` and `records-policy-change` are retired for them. (Source: spec 011, FR-016 and FR-017.)

### Key Entities

- **Flow definition**: the stage and gate graph as data. It holds the stages, the gates, the edges, the VOID scope and references to one rule list of each kind.
- **Stage**: a step of the process, from `ground` to `release`. The record holds the current stage.
- **Gate**: a checkpoint between stages, with a kind (`single-human` or `provisional+full+human`) that sets its steps, and requirements for each step.
- **Edge**: a transition between two stages, optionally through a gate, with a guard that must hold.
- **VOID scope**: the rule that selects which later stages a VOID reopens.
- **Rule list**: an ordered first-match list of one kind (`checks_by_iteration`, `dispatch`, `fidelity`, `rigor`), whose kind fixes its output type and, except for rigor, its no-match value.
- **Policy**: the project's per-gate modes, its default mode, its rigor, and the decisions that record each relaxation.
- **Policy contribution**: a provider's rule lists by kind and its requirements by gate and step.
- **Transition request** (approvals spec): the one call that moves the flow, with an optional target, version, decision and approval.
- **Approval** (approvals spec): who decided, through which channel, and their quoted words. Channel `auto` quotes nobody.
- **Gate decision** (approvals spec): the record of a gate state (provisional, approved or void) on a version, which names the transition it approves.
- **Obligation outcome**: the evidence assessment's judgement of one obligation, after dispositions and service-class scope.
- **Stage-check rule**: the flow definition's condition for the stages at which a tool of class `seal`, `freeze` or `release` may run.
- **Tool descriptor** (spec 011): what a tool declares to the chain: its access, its stage-gate class, its contracts, its execution mode, its phase, its flag and its annotations.
- **Result envelope** (spec 008): the one shape every tool returns.
- **Next action**: a tool call that makes sense next, with the arguments the record fills, a reason and whether it needs the user.
- **Frozen marker**: the record's statement that a sealed version is frozen, with its manifest digest, its decision and its evidence digest.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: Across the flow tests, 100% of out-of-order transitions are refused with a reason and at least one next action, and none of them moves the stage.
- **SC-002**: The shipped flow loads with 0 issues, and 100% of the prototype flow's edges at the reference commit are present in it.
- **SC-003**: A flow file seeded with several independent errors reports every one of them in a single load, each with its location.
- **SC-004**: Across the gate tests, 0 gates pass on an unknown obligation, and 100% of aggregates of passes and not-assessed checks report not_assessed.
- **SC-005**: 0 policies that set the design-freeze or release gate to `auto`, per gate or through the default, load.
- **SC-006**: A synthetic project goes from `ground` to a frozen version with 0 hand edits of the record.
- **SC-007**: In every flow test that leaves a step open, the first next action is that step's call, with `needs_user` true exactly when the step needs the user.
- **SC-008**: Across all 13 stages, the stage check allows `seal`, `freeze` and `release` only at the stages the flow allows, refuses 100% of the other asks, and holds 0 rules for class `none`.
- **SC-009**: After the state database and every cache are deleted, the stage, every gate decision and the policy read back unchanged.
- **SC-010**: Every flow tool's descriptor passes spec 011's descriptor check, and 0 MCP tools change the gate policy.
- **SC-011**: The acceptance test of each register entry this spec closes (IR-001, IR-048, IR-061, IR-083) passes.

## Assumptions

- **The record folder.** The spec says "the record" and "the policy". ADR-0023 renames the authored folder from `hw/` to `design/`. Until bead `bhn-aef` lands, the code writes `hw/`.
- **Phases.** Phase 2 builds the services: loader, interpreter, policy, merge, next actions and the stage check. Phase 3 exposes the flow tools and the `benchhand policy` commands.
- **The seal stages.** FR-046 lets a version be sealed from `layout` on, the first stage whose gate approves a built version. The version-snapshots spec may narrow it.
- **No flag.** The flow tools ship with the Phase 3 server and carry no flag of their own.
- **`flow.transition` annotations.** A transition appends decisions and moves the stage, and removes no history, so it is marked not destructive.
- **Other `flow.*` tools.** `flow.gate_packet` and `flow.impact` belong to the `gate-packet` and `change-impact` capabilities, and their specs describe them.
- **Gate channels.** The interaction layer picks how a gate asks: `ask` uses the richest channel the host offers, and `chat` the conversation (ADR-0008). The engine accepts any human channel the transition request allows.
- **Transitions are synchronous.** A transition returns within the host's synchronous budget and never returns a job.

Other specs own these, and this spec depends on them:

- **Spec 011, tool contract and middleware**: the tool descriptor, the chain and its validation, policy, audit, provenance, cache and telemetry steps. Its policy step calls this spec's stage check (FR-043 to FR-046).
- **Spec 008, result envelope**: the envelope builder, the finding order, the next-action shape and a finding's line (bead `bhn-9l9`, FR-037, FR-041 and FR-042).
- **The approvals spec, item 16 of the owner's list**: decision records, the transition request, provisional recording, approval scopes, changed since approval and confirmation of migrated decisions (AP-1 to AP-9).
- **The CEL pipeline** (scopes, descriptor sets, the pinned compiler, the rules bundle and the host adapter): the `cel-pipeline` spec, blocks CP-9 and CP-11 in particular.
- **The evidence assessment** and its one service-class table (IR-049).
- **Version snapshots** (sealing, verifying, comparing with a freeze; IR-086), and the tool of class `seal`.
- **The selection digest** (`selection-assessment`), which FR-051 refreshes.
- **The guide service**: the stage guides that `flow.guide` returns (IR-166, IR-175).
- **Check orchestration** (running the checks a gate reads; Phase 4).

Out of scope:

- The envelope, the bounded envelope (open question `bounded-results`) and SARIF export.
- Signing decisions or preventing direct edits of the record (ADR-0003).
- The catalogue's stage classification of the other writing tools (spec 011, bead `bhn-9rf`).
- IR-081 (an undeclared backward gate), IR-173 (use-case questions) and IR-172 (the concept handoff), which their owning specs keep.

## Current state

On `main` at `bb817137`:

- **Contracts.** `flow/flow` and `flow/rules` (0.1.0, provisional), `common/cel`, `record/policy` (1.1.0), `policy/contribution` (0.1.0, provisional), `envelope/envelope` (0.1.0, provisional) and `record/decision`, with gate decisions and approval channels. Their Python models and TypeScript types are generated. The policy contract still accepts `auto` on every gate, and the flow contract still has the gate-decision request in place of the transition request.
- **Fixture.** The prototype's flow at `412b5d9`, with its four rule lists.
- **Contract tests.** The flow, policy and envelope contract tests. The policy tests run the merge on a test stand-in that evaluates the lists with every variable untyped, not on a compiled bundle.
- **Record service.** Read, write, validate, migrate and the evidence assessment, which applies dispositions and refuses with its reasons. Validation checks that an approved gate records its approval unless the policy sets that gate to `auto`, with no exception for design freeze or release. Migration removes the prototype's approval profile, writes no policy file, and reports that every gate now asks, with an action to add a policy. FR-033 is met on `main`.
- **Catalogue.** `flow.transition` is planned. `policy.get` and `policy.set` are proposed. `flow.advance`, `flow.record_decision` and `flow.record_provisional` are dropped. 38 writing tools have no stage classification yet.
- **Not built.** The shipped flow definition, the loader, the interpreter, the policy service, the merge in the engine, the CEL host adapter and rules bundle, next actions, the stage check, the flow tools' descriptors and contracts, and the `benchhand policy` commands.

## Traceability to the earlier blocks

Each FR against the block of `docs/specs/flow-engine.md` it came from. "New" marks an FR with no earlier block.

| FR | Earlier block | Earlier requirement |
|---|---|---|
| FR-001 | FE-2 | REQ-1 |
| FR-002 | FE-2 | REQ-1 |
| FR-003 | FE-1 | REQ-2 |
| FR-004 | FE-1 | REQ-3 |
| FR-005 | FE-1 (after CP-9) | new |
| FR-006 | FE-8 | REQ-15, REQ-16 |
| FR-007 | FE-4, FE-3 | REQ-4, REQ-21 |
| FR-008 | FE-4 | REQ-26 |
| FR-009 | FE-4 | REQ-26 |
| FR-010 | FE-4 | REQ-5 |
| FR-011 | FE-4 | REQ-26 |
| FR-012 | FE-4 | REQ-7 |
| FR-013 | FE-4 | REQ-6 |
| FR-014 | FE-4 | REQ-6 |
| FR-015 | FE-4 | REQ-6 |
| FR-016 | FE-4 | new, from `docs/contract/flow.md` |
| FR-017 | FE-6 | REQ-8 |
| FR-018 | FE-4 | REQ-9 |
| FR-019 | FE-5 | REQ-10 |
| FR-020 | FE-5 | REQ-11 |
| FR-021 | FE-5 | REQ-11 |
| FR-022 | FE-8 | REQ-17 |
| FR-023 | FE-5 | new, RULE-47 |
| FR-024 | none (AP-7 of the approvals spec) | removed: the approvals spec owns it |
| FR-025 | FE-7 | REQ-12 |
| FR-026 | FE-7 | REQ-12 |
| FR-027 | FE-9 | REQ-27 |
| FR-028 | FE-9 | REQ-27 |
| FR-029 | FE-7 | REQ-12 |
| FR-030 | FE-7 | REQ-13 |
| FR-031 | FE-7, FE-8 | REQ-14, REQ-15 |
| FR-032 | FE-9 | REQ-18 |
| FR-033 | FE-9 | REQ-18 |
| FR-034 | FE-9 | new, owner 2026-11-28 |
| FR-035 | FE-8 | REQ-15 |
| FR-036 | FE-8 | REQ-16 |
| FR-037 | FE-3 | REQ-19, now a reference to spec 008 |
| FR-038 | FE-10 | REQ-20 |
| FR-039 | FE-10 | REQ-20 |
| FR-040 | FE-10 | REQ-20 |
| FR-041 | FE-3 | REQ-22, now a reference to spec 008 |
| FR-042 | FE-3 | REQ-21, now a reference to spec 008 |
| FR-043 | FE-11 | REQ-23 |
| FR-044 | FE-11 | REQ-23, owner 2026-11-28 |
| FR-045 | FE-11 | new: the stage rules as flow data |
| FR-046 | FE-11 | new: the shipped stage rules |
| FR-047 | FE-12 | REQ-24 |
| FR-048 | FE-12 | REQ-24, IR-086 |
| FR-049 | FE-14 | REQ-6, REQ-8, REQ-24 |
| FR-050 | none (Phase 3 tools) | new, owner 2026-11-28 |
| FR-051 | FE-13 | REQ-25 |
| FR-052 | none (Phase 3 tools) | new, spec 011 descriptors |
| FR-053 | none (Phase 3 tools) | new, spec 011 descriptors |
| FR-054 | none (Phase 3 tools) | new, spec 011 descriptors |
| FR-055 | none (Phase 3 tools) | new, spec 011 descriptors |
| FR-056 | none (Phase 3 tools) | new, spec 011 descriptors |
