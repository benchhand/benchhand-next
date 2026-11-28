<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# Feature Specification: CEL rules pipeline

**Feature Branch**: `specs/002-cel-rules-pipeline`

**Created**: 2026-11-28

**Status**: Draft

**Input**: User description: "Platform spec 15 of the owner's list, Rules pipeline. It covers the
`cel-rule-pipeline` and `rule-lists` capabilities and the bundle side of `policy-provider`, and replaces the
earlier `docs/specs/cel-pipeline.md` with its blocks CP-1 to CP-13."

benchhand moves every decision of the prototype's tables into CEL (ADR-0014). The prototype kept them in Python:
reading a table or adding a row needed a code change, and a wrong condition first showed when it ran. This spec
makes a wrong field name or operand type fail before a rule can run, never mid-flow, and never as a wrong pass.
The rules are typed from the published contracts. benchhand's rule lists are compiled ahead of load into a
bundle, and the host trusts a bundle only after it has verified it (ADR-0020).

Actors:

- **The maintainer** writes benchhand's rule lists and the flow's expressions, and needs CI to refuse any of
  them that doesn't type-check against the contracts.
- **A policy-provider author** ships rule lists that the host must verify before it runs them.
- **The agent** gets a refusal at load that names the file and the command to run, never a wrong pass.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - A rule is typed from the contracts, so a typo fails before it runs (Priority: P1)

The maintainer declares which variables a rule sees, each pointing at a node of a published schema. benchhand
generates a typed environment for that scope from the schemas. A rule that names a wrong field or uses a wrong
operand type then fails the check, and so does a rule that reads a field the scope leaves out or an undeclared
variable. A scope that can't be typed exactly is refused when it is generated, not typed loosely.

**Why this priority**: every other story checks and evaluates against this environment. Without it a typo
passes the check and shows only when the rule runs.

**Independent Test**: Generate the environment for a synthetic scope and run the four reject cases against it.
Then generate a scope over each non-structural shape and expect one refusal that names the path and the reason.

**Acceptance Scenarios**:

1. **Given** a scope over a sealed record node, **When** an expression reads a field that doesn't exist, compares
   a string with an integer, reads a field the scope omits or names an undeclared variable, **Then** the check
   refuses each one with its location.
2. **Given** a scope that reaches a `oneOf` whose branches carry shapes, **When** the environment is generated,
   **Then** generation fails and names the schema path and the reason.
3. **Given** a generated environment, **When** someone edits a generated file by hand, **Then** the drift check
   fails.
4. **Given** one manifest, **When** the host and the compile tool compute its digest, **Then** both give the
   committed test vector's canonical bytes and digest exactly.

---

### User Story 2 - A rule list compiles into a bundle, and a stale bundle fails CI (Priority: P1)

The maintainer writes a rule list in the restricted cel-policy profile. Compilation fails for
anything outside the profile and any list whose result type isn't its kind's. It writes the compiled list into
the rules bundle, bound to the profile and to the list's source. When the maintainer edits a list and forgets to
recompile, CI fails.

**Why this priority**: rule lists are compiled before load, so the bundle is the only form the host can run.

**Independent Test**: Compile a synthetic list of each kind, plus one refusal fixture for each excluded
feature. Validate the bundle against its contract. Then edit one list without recompiling and expect CI's
stale-entry step to fail.

**Acceptance Scenarios**:

1. **Given** a list that uses `variables`, `aggregate`, a nested `rule` or `imports`, **When** it is compiled,
   **Then** compilation fails before the policy compiler runs.
2. **Given** a `dispatch` list whose outputs are all lists, **When** it is compiled, **Then** compilation fails
   because the result type isn't the kind's `string`.
3. **Given** a list in which only some choices have an `explanation`, or one whose explanation isn't a
   `string`, **When** it is compiled, **Then** compilation fails.
4. **Given** two compiled lists, **When** one list's source or the profile digest changes, **Then** the bundle's
   identity changes.

---

### User Story 3 - The host runs only a bundle it has verified, and a refusal names the fix (Priority: P1)

When the flow loads, the host checks the descriptor set, the profile, the checker and every entry of the bundle
against what it loaded. A missing, stale or tampered entry stops the load. The refusal names the file and
`benchhand rules compile`, so the agent or the user knows the next step.

**Why this priority**: an unverified bundle could run rules that differ from their source or the contracts.

**Independent Test**: Load a valid bundle, then each tampered variant, and expect every variant to be refused
with the file and the command.

**Acceptance Scenarios**:

1. **Given** a bundle compiled against another profile's digest, **When** the host loads it, **Then** the load
   stops with a refusal that names the bundle file and `benchhand rules compile`.
2. **Given** a bundle whose entry payload was substituted, or whose checker isn't of record in the manifest,
   **When** the host loads it, **Then** the load is refused.
3. **Given** a rule-list source edited after compilation, or a list with no entry, **When** the host loads the
   bundle, **Then** the load is refused and names that list.
4. **Given** a descriptor set whose bytes differ from the manifest's SHA-256, **When** the host starts, **Then**
   it refuses before it builds any environment.

---

### User Story 4 - A rule that can't decide never passes (Priority: P2)

A rule can fail to evaluate, for example on arithmetic with an absent nullable value. The host records that
rule's result as UNKNOWN coverage with a finding, never as a pass. A dispatch list that finds no handler gives
`"unknown"`, which is also UNKNOWN. When the matching choice has an explanation, the finding carries the
explanation's text.

**Why this priority**: an unknown result must never count as a pass (RULE-05). It depends on stories 1 to 3.

**Independent Test**: Evaluate a synthetic list whose matching condition divides by zero and expect UNKNOWN
coverage with a finding. Evaluate a dispatch list with no handler for the input and expect `"unknown"` and the
explanation's text.

**Acceptance Scenarios**:

1. **Given** a rule whose evaluation fails, **When** the host evaluates it, **Then** the result is a finding
   with UNKNOWN coverage.
2. **Given** a matching choice with an explanation, **When** the host evaluates the list, **Then** the
   finding's text is the result of the explanation, evaluated on the same input as the output.
3. **Given** a record that its schema refuses, such as an explicit `null` on a field that forbids it, **When**
   it would enter a rule, **Then** validation stops it with a named finding first.

---

### User Story 5 - benchhand's rule lists reproduce the prototype's tables (Priority: P2)

benchhand ships one rule list of each kind: checks by iteration, process-check dispatch, fidelity per stage and
rigor. They carry the prototype's tables at the reference commit and run through the compiled bundle.

**Why this priority**: the flow engine and the checks read these lists. Their behaviour is the prototype's
(constitution VIII).

**Independent Test**: Run the ported prototype oracle cases through the shipped bundle on the typed environment.

**Acceptance Scenarios**:

1. **Given** a commit iteration at the `parts` stage, **When** the checks-by-iteration list is evaluated,
   **Then** it gives the form check and the changed-only check, in that order.
2. **Given** a process, operation and material with no handler, **When** the dispatch list is evaluated,
   **Then** it gives `"unknown"`.
3. **Given** any stage the fidelity list doesn't name, **When** it is evaluated, **Then** it gives its explicit
   default, `"F0"`.

---

### User Story 6 - A read that can't tell a value from its absence is flagged (Priority: P2)

Some field kinds read a zero or `null` when the field is missing. The presence lint flags a bare read of an
optional or nullable field outside a `has()` guard. It also flags a `has()` on a required scalar, which can't
tell zero from missing.

**Why this priority**: without the lint, a missing value can read as a zero and decide a rule wrongly without
any error.

**Independent Test**: Run the lint on synthetic expressions over a scope with nullable, optional and required
fields.

**Acceptance Scenarios**:

1. **Given** a bare read of a nullable or an optional field, **When** the lint runs, **Then** it flags the read
   with its location.
2. **Given** the same read inside a `has()` guard, **When** the lint runs, **Then** it doesn't flag it.
3. **Given** a `has()` on a required scalar, **When** the lint runs, **Then** it flags it.

---

### User Story 7 - CI proves that both engines agree (Priority: P3)

Two engines take part: the compile tool checks the rule lists, and the host checks the standalone expressions
and evaluates everything. CI runs the supported-profile cases of each engine's role. It also checks every
shipped standalone expression with both checkers, and runs the CEL specification's simple tests against a
committed failure baseline. CI fails on any disagreement or regression.

**Why this priority**: it guards stories 1 to 4 against an engine upgrade or a profile change. It needs the
shipped flow from the flow engine spec.

**Independent Test**: Run the gate on a fixture expression that one checker accepts and the other refuses, and
expect a failure. Run it on the shipped flow and lists, and expect a pass.

**Acceptance Scenarios**:

1. **Given** a fixture expression whose output type differs between the two checkers, **When** CI runs,
   **Then** it fails.
2. **Given** a new failure or a new pass outside the baseline, **When** the specification tests run, **Then**
   CI fails.
3. **Given** an unknown extension version in a manifest, **When** either engine loads it, **Then** it is
   refused.

---

### User Story 8 - A policy provider's rule lists load from its package (Priority: P3)

A policy provider ships rule lists as data. They are compiled with the same tool at the same version into a
bundle next to the sources it covers. The host finds a project's bundle and a provider's bundle where the
bundle contract says, and verifies each as it verifies the flow's own.

**Why this priority**: no policy provider exists yet (`policy-provider` has no phase). The bundle place and
the checks keep that route open.

**Independent Test**: Place a synthetic provider package and a project with their bundles in the places the
contract names, and load both.

**Acceptance Scenarios**:

1. **Given** a provider bundle in the place the contract names, **When** the flow loads, **Then** the host
   verifies it and hands its lists to the flow engine.
2. **Given** a provider bundle compiled before a benchhand upgrade changed its scope, **When** the flow loads,
   **Then** the host refuses it and names `benchhand rules compile`.

---

### Edge Cases

- A contract change alters a scope. Its profile digest changes, so every bundle in that profile is stale: CI
  recompiles benchhand's own, and the host refuses a project's or a provider's until it is recompiled.
- A manifest holds a float, a non-ASCII string or an integer beyond 2^53 in either sign: generation fails.
- The canonical bytes end at the closing brace, although some encoders append a newline.
- A list has an explanation on its final choice only: compilation fails, because that explanation
  would explain every output.
- A condition that is always false without being the literal `false` compiles. That is a known limit of the
  policy compiler.
- A comparison with an enum value that doesn't exist, such as `decision.status == "aproved"`, passes the check
  and is always false. The checker doesn't check enum values, and no enum lint is decided.
- A required scalar at its zero value can't be told from missing. `has()` on it is flagged (story 6).
- A record field holds an explicit `null`. For a nullable scalar or a message it means absent. Where the schema
  forbids `null`, validation refuses the record before activation.
- A cel-go version that isn't a checker of record compiled the bundle: the host refuses it.
- A cel-spec test that newly passes fails the run as well, so the baseline stays current.

## Requirements *(mandatory)*

### Functional Requirements

A source given as a quoted section name alone, such as "Structural scopes", is that section of ADR-0020.

**Scopes and the typed environment**

- **FR-001**: Each rule scope MUST name the variables a rule sees, each pointing at one node of a published
  contract schema. A scope MAY omit fields, and a rule that reads an omitted field MUST fail the check.
  (Source: "Structural scopes"; ADR-0017.)
- **FR-002**: Scopes MUST exist for every standalone-expression slot of the flow (gate requirements, edge guards,
  `when`, the VOID scope and the approval-scope selector) and for each of the four rule-list kinds. (Source:
  "Standalone expressions"; design plan, Phase 2.)
- **FR-003**: The generator MUST refuse a scope that reaches a node with more than one shape, and report the
  path and the reason. It refuses a `oneOf` or `anyOf` whose branches carry shapes, an `allOf` that merges
  shapes, an untyped node, an unsealed object with properties, a map of lists, a nullable message, and a field
  named with a CEL reserved word. No reachable path MAY be typed `dyn`, and there is no exception list.
  (Source: "Structural scopes".)
- **FR-004**: The generator MUST ignore validation-only keywords (`pattern`, bounds, `if`/`then`/`else`, `not`
  and a `oneOf` of `required` clauses), and MUST type a two-branch union of a scalar and `null` as a nullable
  scalar. (Source: "Structural scopes".)
- **FR-005**: The generator MUST type each schema node by the mapping table of ADR-0020. A nullable scalar
  reads `null` when absent, and an `enum` of strings is typed `string` with its values unchecked. (Source:
  "Structural scopes".)
- **FR-006**: For each scope, the contracts generator MUST produce the descriptor set, the environment profile
  manifest and the cel-go env YAML, under the drift check. Nobody writes them by hand. (Source: "The
  environment profile manifest"; constitution II; design plan, Phase 2.)
- **FR-007**: A manifest MUST hold the descriptor set's name and the SHA-256 of its exact bytes, each variable
  with its CEL type, each enabled extension with its pinned version, the checker options set explicitly, the
  checkers of record, the container and the manifest version. `cross_type_numeric_comparisons` and
  `homogeneous_aggregate_literals` MUST both be `false`. (Source: "The environment profile manifest".)
- **FR-008**: A profile MUST enable an extension only at a version that both engines implement, so no profile
  enables `bindings`. The first profile's extension list is an open item (see Assumptions). (Source: ADR-0020,
  "The environment profile manifest" and "Open items".)
- **FR-009**: The profile digest MUST be the SHA-256 of the manifest's canonical JSON under RFC 8785, never of
  protobuf bytes or the env YAML. The generator MUST refuse a manifest with a float, a non-ASCII string or an
  integer `n` with |n| > 2^53. (Source: "The JCS digest".)
- **FR-010**: A committed test vector MUST hold a manifest, its canonical bytes and its digest. It covers key
  order, escaping, both integer bounds and the absence of a trailing newline. The compile tool and the host MUST
  each reproduce it byte for byte in CI. (Source: "The JCS digest"; design plan, Phase 2.)

**Contracts**

- **FR-011**: The environment profile manifest and the rules bundle MUST each be a contract with its one source
  in `contracts/`, provisional at `0.1.0`. Their models, types and reference pages MUST be generated from that
  source. (Source: ADR-0017; constitution II; "Compilation and the rules bundle".)
- **FR-012**: A bundle's identity MUST be the profile digest, the checker (the cel-go version and the tool's
  version) and the SHA-256 of the exact payload bytes of each entry's expressions. The explanation's payload
  counts when the entry has one. Each entry MUST also carry the rule list's path, its output type and the
  SHA-256 of its exact source bytes. (Source: "Compilation and the rules bundle".)
- **FR-013**: The bundle contract MUST name the path and file name of a project's bundle and of a policy
  provider package's bundle, each next to the sources it covers. The choice MUST be recorded in ADR-0020's open
  items as decided. (Source: "Open items": Phase 2 picks; capability question
  `user-bundle-location`.)
- **FR-014**: The way a scope is declared MUST be chosen and recorded in ADR-0020's open items as decided.
  (Source: "Open items": Phase 2 picks; capability question `user-bundle-location`.)

**The compile tool**

- **FR-015**: One compile tool MUST be pinned to one cel-go version and its matching policy module. Before it
  builds an environment, it MUST verify the descriptor-set bytes against the manifest and refuse a mismatch. It
  MUST build its environment from the manifest with explicit options and append no extension. (Source: ADR-0020,
  "Compilation and the rules bundle".)
- **FR-016**: The compile tool MUST refuse an extension version outside its own inventory and a manifest option
  it can't set. (Source: "The environment profile manifest".)
- **FR-017**: The compile tool MUST compile only the restricted profile: a `name` and a `rule` with one
  first-match `match` block, in which every choice has an `output`, every choice but the final one has a
  `condition`, and the final one has none. It MUST refuse `variables`, `aggregate`, a nested `rule`, `imports`
  and every other excluded field before the policy compiler runs. (Source: "The restricted
  cel-policy profile"; `docs/contract/flow.md`, "Rule lists".)
- **FR-018**: The compile tool MUST refuse a list whose compiled result type differs from its kind's slot type:
  `list(string)` for `checks_by_iteration` and `rigor`, and `string` for `dispatch` and `fidelity`. (Source:
  "The restricted cel-policy profile"; `docs/contract/flow.md`, "Rule lists".)
- **FR-019**: The compile tool MUST refuse a list in which only some choices have an `explanation`. For a list
  whose choices all have one, it MUST compile the explanations as a second checked expression and refuse it
  when its result type isn't `string`. (Source: ADR-0020, amended 2026-11-27 by the owner.)
- **FR-020**: The compile tool MUST write the compiled lists into a bundle of the bundle contract, with the
  identity and the entry fields of FR-012. (Source: "Compilation and the rules bundle".)
- **FR-021**: CI MUST compile benchhand's own rule lists into the shipped bundle, and MUST fail when a shipped
  entry is stale. (Source: "Compilation and the rules bundle"; design plan, Phase 2.)

**The host adapter**

- **FR-022**: The host MUST check standalone expressions and evaluate every rule with `cel-expr-python`, behind
  one adapter with the operations `load`, `check`, `program`, `eval` and `identity`. No other CEL engine MAY run
  in benchhand, and the compile tool MUST NOT run on the host's load path. (Source: "Engine roles";
  design plan, "CEL pipeline".)
- **FR-023**: Before it builds an environment, the adapter MUST hash the descriptor-set bytes it loaded and
  refuse them when they differ from the manifest's SHA-256. It MUST refuse an extension version outside its own
  inventory and an option it can't set. (Source: "The environment profile manifest".)
- **FR-024**: At load, the host MUST run these checks in order:
  1. it refuses a descriptor set that doesn't match the manifest;
  2. it builds its environment and computes the profile digest;
  3. it refuses a bundle with another profile digest;
  4. it refuses a bundle whose checker isn't of record in the manifest;
  5. it refuses an entry whose payload SHA-256 differs;
  6. it refuses a rule list with no entry, or with an entry whose source SHA-256 differs.

  A refusal MUST stop the load and name the file and `benchhand rules compile`. (Source: "Compilation
  and the rules bundle"; RULE-08.)
- **FR-025**: After those checks, the host MUST evaluate each compiled expression without checking it again.
  (Source: "Compilation and the rules bundle".)
- **FR-026**: The adapter MUST check a standalone expression against its scope's manifest. It MUST return every
  issue with its line and column, and the expression's checked output type, so that the flow loader can report
  all issues in one pass and check each slot's type. Standalone expressions MUST NOT enter the rules bundle.
  (Source: "Standalone expressions". The loader's reporting is spec 001's FR-004.)
- **FR-027**: The host MUST validate each record against its JSON Schema before the record enters a rule, and a
  record that fails MUST give a named finding without reaching the rule. It MUST then read the record as the
  scope's typed message, with unknown fields ignored. (Source: "Presence semantics"; RULE-08.)
- **FR-028**: A rule whose evaluation fails MUST give a finding with UNKNOWN coverage, never a pass. (Source:
  "Engine roles"; RULE-05; constitution V.)
- **FR-029**: When the matching choice of a list has an explanation, the host MUST evaluate the explanation's
  compiled expression on the same input as the output's. The finding's text MUST be its result. (Source:
  ADR-0020, amended 2026-11-27.)
- **FR-030**: The host MUST record a dispatch result of `"unknown"` as UNKNOWN coverage, never as a pass.
  (Source: "The restricted cel-policy profile"; design plan, "Rule lists"; RULE-05.)

**The presence lint**

- **FR-031**: The loader's presence lint MUST flag a bare read of an optional or a nullable field outside a
  `has()` guard, and a `has()` on a required scalar. It MUST run on standalone expressions and on rule-list
  sources, and report each finding with its location. How a flag acts on the load is an open item (see
  Assumptions). (Source: "Presence semantics" and "Open items".)

**benchhand's rule lists**

- **FR-032**: benchhand MUST ship one rule list of each kind: `checks_by_iteration`, `dispatch`, `fidelity` and
  `rigor`. Each has the output type and the last choice of the flow contract's table. Every list but dispatch
  MUST end with an explicit default of its output type, and dispatch MUST end with `"unknown"`. (Source: design
  plan, "Rule lists"; `docs/contract/flow.md`, "Rule lists".)
- **FR-033**: The shipped lists MUST carry the prototype's tables as the fixture of the reference commit writes
  them. The ported oracle cases MUST give the prototype's values through the compiled bundle. (Source:
  constitution VIII; ADR-0012; `reference/skills/cad-record/tests/test_fail_fast.py:93`,
  `reference/skills/cad-record/tests/test_fail_fast.py:103`,
  `reference/skills/cad-design/tests/test_process_checks.py:862`.)
- **FR-034**: The test stand-in that evaluates rule lists with every variable untyped MUST be replaced by the
  typed environment and the compiled bundle. (Source: "The supported-profile gate".)

**Conformance in CI**

- **FR-035**: For every profile, the compile tool MUST pass in CI:
  - the accept, reject, profile and presence cases;
  - the reject cases for a wrong field, a wrong operand type, an omitted field and an undeclared variable;
  - a refusal fixture for each excluded cel-policy feature and for a wrong slot type;
  - the explanation cases;
  - the four tampered-bundle cases: another profile's digest, an edited source, a substituted payload and a
    checker not of record.

  The host MUST pass the same typed cases, with the presence cases run through the activation path. It MUST
  also refuse the tampered bundles, and evaluate every compiled expression the tool shipped to its expected
  value, explanations included. (Source: "The supported-profile gate".)
- **FR-036**: Both checkers of record MUST check every standalone expression that benchhand ships. CI MUST fail
  when they disagree on whether it checks or on its output type. (Source: "The supported-profile
  gate". The shipped expressions come from spec 001's flow definition.)
- **FR-037**: The CEL specification's simple tests MUST run on both engines against a committed failure
  baseline. The suite starts as the research's subset of 1,640 tests. A missing engine, a new failure or a new
  pass MUST fail the run. (Source: "The supported-profile gate".)
- **FR-038**: Each adapter MUST have a test that it refuses an unknown extension version at load, and a
  refusal fixture for descriptor-set bytes that differ from the manifest, refused before any environment is
  built. (Source: "The supported-profile gate".)

**Project and provider bundles**

- **FR-039**: The host MUST load a project's bundle and a policy provider's bundle from the places that FR-013
  names, and verify each with the checks of FR-024 before it hands their lists to the flow engine. (Source:
  "Compilation and the rules bundle"; `docs/contract/policy.md`, "Provider contributions"; design
  plan, "Policy providers".)

### Key Entities

- **Rule scope**: the variables one kind of rule or one expression slot sees. Each variable points at one node
  of a published schema, and some fields may be left out.
- **Descriptor set**: the typed messages generated for a scope, identified by the SHA-256 of its bytes.
- **Environment profile manifest**: one per scope. It holds the descriptor set's hash, the variables, the
  extensions, the checker options and the checkers of record, and it is a contract.
- **Profile digest**: the SHA-256 of the manifest's canonical JSON. A bundle is bound to it.
- **Test vector**: a manifest, its canonical bytes and its digest, which both engines reproduce.
- **Rule list**: an ordered first-match list of one kind. The kind fixes its output type, and the list may
  carry an explanation on every choice.
- **Rules bundle**: the compiled lists of one source set, identified by the profile digest, the checker and the
  payload hashes. It is a contract.
- **Bundle entry**: one compiled list. It holds the output expression, an explanation expression when the list
  has explanations, the list's path, its output type and its source hash.
- **Checker of record**: an engine and version whose bundles or checks the host accepts: the compile tool for
  rule lists, and the host's engine for standalone expressions.
- **Standalone expression**: a CEL expression in the flow definition or a contribution, checked at load and
  never bundled.
- **Failure baseline**: the committed list of CEL specification tests that each engine is known to fail.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: All four reject cases (a wrong field, a wrong operand type, a read of an omitted field and an
  undeclared variable) are refused by both checkers in every shipped scope, and none of them is ever evaluated.
- **SC-002**: Each of the seven non-structural shapes gives exactly one refusal that names its path and reason,
  and no path in a shipped scope is typed `dyn`.
- **SC-003**: Every refusal case of story 3 is refused at load: the four tampered bundles, a list with no entry,
  an edited source and a mismatched descriptor set. Each refusal names the file and `benchhand rules compile`.
- **SC-004**: The ported prototype oracle cases give the prototype's values through the shipped bundle.
- **SC-005**: Across the conformance suite, no rule whose evaluation fails, and no dispatch result of
  `"unknown"`, is recorded as a pass.
- **SC-006**: Both engines reproduce the test vector byte for byte. Both checkers agree, on whether it checks
  and on its output type, for every standalone expression that benchhand ships.
- **SC-007**: Editing any shipped rule list without recompiling fails CI.
- **SC-008**: The CEL specification run shows no change against the committed baseline on either engine.
- **SC-009**: A maintainer can act on each refusal from its message alone: it names the file, the location
  where one applies, and the command to run.

## Assumptions

- **Phase.** This spec is Phase 2 work (design plan, Steps). `benchhand rules compile` and the
  `benchhand-celcheck` platform wheel are Phase 3, and publishing the wheel is Phase 7 (ADR-0020,
  "Consequences"). This spec names the command in refusals but doesn't build it.
- **Open items to settle at clarify.** ADR-0020 leaves these to Phase 2 or to the first rule lists. Each is a
  requirement still to decide:
  - the first profile's extensions (FR-008). The earlier spec's REQ-17 proposed `strings` only, and the owner
    hasn't approved it;
  - how a scope is declared (FR-014);
  - where a project's and a provider's bundle live (FR-013);
  - how a presence-lint flag acts on the load (FR-031).
- **Records.** Each record that enters a rule has already been validated against its JSON Schema by the record
  service, which Phase 1 built. The adapter calls that validation and doesn't re-implement it.
- **The flow's variables.** The variables that each flow slot sees, such as the version, the full check, the
  previous human gate, the policy and the answer, follow the flow definition of spec 001 and the prototype
  fixture. This spec types them, and spec 001 decides what they are.
- **No feature flag.** Nothing on `main` loads a flow yet, so the pipeline has no user surface until spec
  001's loader calls it.
- **Out of scope.** The following stay outside this spec:
  - the enum lint and a fallback evaluator, neither decided (ADR-0020, "Open items");
  - cost budgets, collection bounds and a runtime limit, which the plan defers (design plan, "Kubernetes
    controls");
  - the merge of contributed lists, the out-of-domain handling of a fidelity or dispatch result, and the
    refusal of a literal `"none"` in the flow's fidelity list. Spec 001 owns them;
  - the run of the checks a gate reads. Check orchestration owns it, and IR-043 is deferred there;
  - the default policy provider itself, which has no phase.
- **Dependencies on other specs.**
  - Spec 001 (flow engine and gate policy): its loader reports standalone-expression issues through this
    spec's adapter (FR-026), and its flow definition supplies the expressions that FR-036 checks. It evaluates
    the lists only from a bundle this spec verified.
  - The spec that owns scoped re-approval (ADR-0019) defines the approval-scope selector, which FR-002 gives a
    scope.
  - Spec 007 (record validation and evidence) owns the record validation that FR-027 calls.

## Current state

On `main` at `bb817137`:

- **Contracts.** `common/cel` (0.1.0, provisional) is the one CEL expression type, and it checks only for a
  non-empty string. `flow/rules` (provisional) describes the restricted profile, the four kinds and their output
  types. `policy/contribution` (0.1.0, provisional) holds the merge rules. The profile manifest and rules bundle
  contracts don't exist.
- **Fixture.** The prototype's flow at `412b5d9` with its four rule lists. They use only core CEL: `has`, `all`,
  `exists`, `filter`, `size`, `startsWith` and `endsWith`. None of them needs an extension.
- **Test stand-in.** A test helper evaluates the lists' first-match semantics on `cel-expr-python` with every
  variable untyped, and the rule-list and policy contract tests use it. It evaluates an explanation directly,
  not as a second compiled expression.
- **Engines.** `cel-expr-python` 0.1.4 is a dev dependency only. The repository has no Go toolchain.
- **Generator.** The contracts generator writes schemas, models, types and reference pages. It has no scope
  check and writes no descriptor set, manifest or env YAML.
- **Not built.** Scopes, the generator targets, the two contracts, the canonical digest and its vector, the
  compile tool, the bundle, the host adapter, the presence lint, benchhand's own rule lists, the CI steps and the
  conformance gate.

## Traceability to the earlier blocks

Each FR against the block and requirement of `docs/specs/cel-pipeline.md` it came from.

| FR | Earlier block | Earlier requirement |
|---|---|---|
| FR-001, FR-002 | CP-1 | REQ-1 |
| FR-003, FR-004 | CP-1 | REQ-2 |
| FR-005 | CP-1, CP-3 | REQ-3 |
| FR-006 | CP-3, CP-5 | REQ-4 |
| FR-007 | CP-5 | REQ-4 |
| FR-008 | CP-5 | REQ-13, REQ-17 |
| FR-009 | CP-4 | REQ-5 |
| FR-010 | CP-4, CP-6 | REQ-6 |
| FR-011, FR-012, FR-013 | CP-2 | REQ-7 |
| FR-014 | CP-1 | REQ-1 |
| FR-015, FR-016 | CP-6 | REQ-8, REQ-13 |
| FR-017, FR-018, FR-019 | CP-7 | REQ-9 |
| FR-020 | CP-8 | REQ-7 |
| FR-021 | CP-11 | REQ-10 |
| FR-022 | CP-9 | REQ-11 |
| FR-023 | CP-9 | REQ-13 |
| FR-024, FR-025 | CP-9 | REQ-12 |
| FR-026 | CP-9 | new: ADR-0020, "Standalone expressions" |
| FR-027 | CP-9 | new: ADR-0020, "Presence semantics" |
| FR-028 | CP-9 | REQ-11 |
| FR-029 | CP-9 | REQ-19 |
| FR-030 | CP-11 | REQ-16 |
| FR-031 | CP-10 | REQ-14 |
| FR-032, FR-033 | CP-11 | REQ-15 |
| FR-034 | CP-9 | REQ-11 |
| FR-035, FR-038 | CP-13 | REQ-18 |
| FR-036 | CP-12 | REQ-18 |
| FR-037 | CP-13 | REQ-18 |
| FR-039 | CP-9 | REQ-7, REQ-12 |
