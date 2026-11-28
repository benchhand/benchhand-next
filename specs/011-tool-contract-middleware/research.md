<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# Research: Tool contract and middleware

**Spec**: [spec.md](spec.md) | **Plan**: [plan.md](plan.md) | **Date**: 2026-11-28

Each entry states the decision, why, and what else was weighed. Facts carry a pointer. An entry marked
"untested" has not been run here.

## R1. Where the chain lives

- **Decision**: package `benchhand-core`, module `benchhand_core.middleware`. The chain imports neither the MCP
  SDK nor Typer. The MCP server (spec 24) and the CLI (spec 009) call it through one entry point,
  `Chain.call(tool_name, arguments, context)`, which returns an envelope.
- **Rationale**: the design plan puts the middleware in core (`docs/design-plan.md:65`, `:81`). FR-055 needs
  the chain to run without the server in Phase 2. The CLI, `debug call` and the server must share one path
  (FR-022), and only core sits under all three.
- **Alternatives**: the `benchhand` package, beside the future server. That was rejected because Phase 2 has
  no server, and read-only commands would then import the server.

## R2. How a tool declares its descriptor in TypeSpec

- **Decision**:
  - `contracts/tool/descriptor.tsp` declares the `ToolDescriptor` model.
  - The spec that owns a tool writes the descriptor as a TypeSpec `const` typed by that model, in the same file
    as the tool's input and payload models.
  - Two extensions on the input model point at it: `@extension("x-tool", <const>)` and
    `@extension("x-tool-payload", <payload model>)`.
  - The normaliser lifts both out of the published schemas into a generated tool registry.
- **Rationale**: a spike against the pinned TypeSpec 1.18.0 (`contracts/package.json`), run in a scratch
  directory, showed:
  - the checker rejects a const that breaks the model: an unknown union member gave `unassignable`, and an extra
    property gave `unexpected-property`;
  - `getExtensions` returns the const's value as plain JSON, and `contracts/scripts/declarations.mjs` already
    reads extensions this way;
  - the JSON Schema emitter writes `x-tool` into the input model's schema as an object, and `x-tool-payload` as
    a `$ref` to the payload model.

  So a descriptor gets its type check from the compiler, and its contract references stay references. There
  is still one source, and no hand-written copy (ADR-0017, FR-003).
- **Alternatives**:
  - A YAML registry of descriptors beside the contracts. That is a second source of the same facts, so it was
    rejected under ADR-0017.
  - A custom TypeSpec decorator library. It works, but it adds a JavaScript library to maintain, and the
    `const` gives the same check.
  - Enumerating `const` declarations through the compiler API. The 1.18 declaration files (`program.d.ts`,
    `checker.d.ts`) expose no lookup of consts by namespace, so a tool would have no anchor.

## R3. What is generated from the descriptors

- **Decision**: `tools/gen/contracts_gen` gains a tools target that writes, under
  `packages/benchhand-contracts/src/benchhand_contracts/tools/`:
  - `registry.json`, validated against the published `tool/registry` contract;
  - for each tool, a bundled input schema and a bundled output schema, with every `$ref` inlined into local
    `$defs`, so that a host can read them without fetching anything.

  The output schema is the envelope with `payload` narrowed to the payload contract. The new directory joins
  the drift check and the ruff excludes, as the other generated directories do (`pyproject.toml:32`).
- **Rationale**: ADR-0017 lists MCP tool schemas as generated from the published JSON Schema. Hosts register
  `inputSchema` and `outputSchema` as given, and remote `$ref`s don't resolve in them (assumption).
- **Alternatives**: building the schemas at server start. That was rejected because the drift check couldn't see
  them, and a contract change would reach hosts unreviewed.

## R4. Validation without coercion

- **Decision**:
  - The validation step calls `benchhand_contracts.validation.violations(schema_id, arguments)` on the raw JSON
    object before anything else reads it.
  - Each `ContractViolation` becomes one finding with `pointer` and `schema_path`.
  - The tool body gets the validated arguments as the generated pydantic model, built with `strict=True`.
  - The outbound pass validates the whole envelope against the tool's bundled output schema.
- **Rationale**: `violations()` already returns every violation, each with its JSON Pointer and its schema path
  after following `$ref` (`packages/benchhand-contracts/src/benchhand_contracts/validation.py:59`). It treats
  NaN and Infinity as the only violation (`:64`). Objects are sealed (`contracts/main.tsp:14`), so an unknown
  argument is already a violation (spec, US2 scenario 3). Strict mode stops pydantic from coercing a value
  that the schema would have refused. The schema has already refused it, but strict mode keeps that true if
  the two ever disagree.
- **Alternatives**: letting the SDK or pydantic validate. That breaks FR-036. See R13 for the SDK's default.

## R5. The arguments digest

- **Decision**: the digest is the sha256 of the arguments serialised as RFC 8785 (JCS) canonical JSON. It uses the
  `rfc8785` package from PyPI, which is pure Python and Apache-2.0 licensed. That is a fact from memory,
  untested here, and the implementation task checks the licence and pins the package. A test checks the
  RFC 8785 test vectors.
- **Rationale**: the design plan already makes JCS normative for the CEL profile manifest
  (`docs/design-plan.md:165`, `:554`), and spec 002 needs the same function. One helper,
  `benchhand_core.middleware.digest`, serves both.
- **Alternatives**:
  - `json.dumps(sort_keys=True, separators=...)`. It differs from JCS for floats and for non-ASCII text, so two
    hosts could digest the same arguments differently.
  - Our own JCS. The number formatting is the hard part, and a maintained package exists.

## R6. The step interface and the fixed order

- **Decision**:
  - The step is a Python `Protocol` with three methods:
    - `inbound(call)` returns `None` to continue, or an envelope to refuse;
    - `outbound(call)` adds to the envelope through the call object;
    - `commit(call)` records the final result, as described below.
  - `call` is one `CallState` object. It holds the descriptor, the validated arguments, the `CallContext`, the
    `ToolReport` of input files and providers, and, after the tool, the envelope.
  - The chain holds the six steps as a fixed tuple. Only the three slots can be filled: the policy step's stage
    check, the cache and the telemetry. They are filled through one `ChainSlots` value, and nothing can reorder
    them (FR-030).
- **Rationale**: one state object keeps every step function within ruff's `PLR0913` default of 5 arguments, and
  keeps each step's body under `C901` 10 (`pyproject.toml:43`, `:48`). A tool never touches the chain, so a
  tool author writes no chain code (SC-008).
- **The commit phase**: in reverse order, validation checks the final envelope last (FR-037), after audit and
  telemetry have acted. If the audit wrote its entry during the outbound pass, it could record `ok` for a
  result that validation then turns into `error`. So the step interface has a third method, `commit(call)`.
  The chain calls it on audit and telemetry after the whole outbound pass:
  - the audit writes its line with the final status;
  - telemetry sees the final envelope.

  If the audit write fails, the chain adds the `chain.audit.not_written` warning, built from the generated
  `Finding` model, and validates the envelope once more. The order of FR-021 holds for `inbound` and
  `outbound`, and `commit` only records what that order produced. Spec review checks this reading.
- **Failure isolation**: the chain wraps each step call. An exception becomes a finding with code
  `chain.<step>.failed`, and the chain then applies the rule for that step: FR-031 for any step, FR-032 for
  validation and policy, FR-033 for the cache and FR-034 for audit, provenance and telemetry. No traceback
  reaches the envelope. The prototype case `reference/skills/cad-model/tests/test_cad_model.py:2859` ("refuses
  the part with a named finding and no traceback") is ported as the step-failure test.

## R7. Finding codes and finding order

- **Decision**: the chain's stable codes are:
  - `chain.validation.argument_invalid`;
  - `chain.validation.result_invalid`;
  - `chain.policy.stage_unknown`;
  - `chain.audit.not_written`;
  - `chain.provenance.not_stamped`;
  - `chain.<step>.failed`.

  Each matches the finding code pattern (`contracts/common/finding.tsp:18`). Steps add their findings through the
  ordering function of spec 008's envelope builder: errors first, the producer's order kept within a severity
  (spec 008, FR-008). Until that builder lands, the chain applies the same stable severity sort, and the swap
  removes it.
- **Rationale**: FR-028 and FR-029. A stable sort by severity keeps the first actionable finding first and drops
  nothing.

## R8. The policy slot and its stub

- **Decision**:
  - The slot takes a `StageCheck` with one method, `check(context, stage_gate_class)`. It returns either allowed,
    or refused with a reason and next actions in the shape of spec 001, FR-010.
  - Class `none` never calls it (FR-040).
  - Until spec 001's stage check lands, the default is `StageCheckUnavailable`. It refuses every `seal`, `freeze`
    and `release` call with status `refused`, the finding `chain.policy.stage_unknown` and the next action
    `flow.guide`.
  - Tests use a stand-in that follows spec 001, FR-043. The stand-in lives in the tests only.
- **Rationale**: FR-032 and constitution V: unknown never counts as pass. A stub that allowed everything would
  ship an open stage check, and this stub can't.
- **Swap point**: `ChainSlots.stage_check`. Spec 001's tasks replace the default with the engine's stage check,
  and the policy-step tests rerun against it.

## R9. The audit

- **Decision**:
  - The audit is JSON Lines, one file per UTC day, under `.benchhand/logs/audit/`, with one `AuditEntry` per call.
  - Each entry is written with one `write()` on a file opened with `O_APPEND`, then flushed.
  - At chain start, files older than the retention setting are removed. The default is 30 days, the same
    estimate as spec 004's journal (spec 004, A-4).
  - Nothing reads the audit except people and `tail` (FR-046).
- **Rationale**: ADR-0023 §6 keeps logs as files that stream. Spec 003, FR-044 puts the audit under
  `.benchhand/logs/`. Several servers can share a project, one per harness session, and one append per line
  keeps lines whole on a local file system (assumption; a sync folder or a network mount may not keep them
  whole).
- **No project** (lead, 2026-11-28): a call with no project writes to `logs/audit/` under the user state
  directory, `BENCHHAND_STATE_DIR` when set or else the platform's user state folder (spec FR-045).

## R10. The provenance stamp

- **Decision**:
  - A tool reports what it used through `CallState.report`: `input_file(path)` hashes the file's bytes with a
    streamed sha256, and `provider(name, version, code_digest)` records a provider.
  - The stamp lists the inputs sorted by path and the providers sorted by name. It holds no time and no call id.
  - In Phase 2 every input is hashed from its bytes. No fingerprint memo exists yet, and a seal, freeze or release
    must hash bytes anyway (FR-051, ADR-0023 §5).
- **Rationale**: FR-049 to FR-051. Two prototype cases are ported as behaviour:
  - a timing is never a key input (`reference/skills/cad-record/tests/test_store.py:87`), which becomes "time
    and call id never enter the stamp";
  - code digests name explicit files (`:90`), which becomes "the stamp names only the inputs the tool
    reported".
- **Phase 4**: spec 010's host reports the providers and their code digests (spec 010, FR-029 and FR-066). Until
  then the stamp's provider list is empty, because no Phase 2 tool calls a provider.

## R11. Jobs through the chain

- **Decision**:
  - A tool with execution mode `sync-or-job` or `job` starts its job from its own body. That body runs inside the
    chain, after the inbound steps have passed with the tool's own descriptor (FR-023).
  - When the job ends, the chain runs the outbound steps on the job's final envelope once, with that same
    descriptor, and the job service keeps the result.
  - `jobs.result` is its own call: it passes the chain with its own descriptor, and returns the kept envelope with
    the stamp of the work that made it.
  - A pending result gets its own audit entry and stamp (FR-048).
- **Rationale**: spec 010, FR-047 states the same: "The job's start MUST pass the spec 011 chain with the
  descriptor of the tool that runs it".
- **Direct `jobs.start`** (lead, 2026-11-28): `jobs.start` refuses seal, freeze and release kinds, so only the
  tool of that class starts such a job (spec FR-023). Spec 004 adds the refusal.

## R12. The catalogue check

- **Decision**: `tools/catalogue/capability_catalogue` reads the generated `registry.json` and fails on:
  - a built tool with no descriptor;
  - a descriptor with no catalogue entry;
  - a disagreement on access, stage-gate class, execution mode, phase or flag (FR-015).

  `capabilities.schema.json` takes its access, class and mode values by `$ref` to the published
  `tool/descriptor` schema, so the two vocabularies can't drift. An admin descriptor matches the catalogue `cli`
  entry of the same words: the name `policy.set` matches `policy set`.
- **Rationale**: FR-015 and FR-016. Bead `bhn-9rf` is the classification half and is enrolled at the tasks step.
- **Alternatives**: generating the catalogue from the descriptors. FR-015 rules that out: the catalogue also
  plans tools that aren't built.

## R13. The MCP SDK's own validation, a note for spec 24

- **Fact**: in `mcp` 1.30.0, the low-level server's `call_tool` decorator defaults to `validate_input=True`
  (`mcp/server/lowlevel/server.py:498` in the local uv cache). That returns an SDK error result, not an
  envelope. FastMCP's tool decorator builds pydantic argument models from the function signature, which can
  coerce (assumption, from the SDK's design).
- **Consequence**: spec 24 must register benchhand tools with the generated schemas and `validate_input=False`,
  and must not use FastMCP's decorated tools for them (FR-036). The design plan names SDK v2
  (`docs/design-plan.md:356`), so spec 24 rechecks this there. The chain doesn't depend on it.

## R14. The cache and telemetry slots

- **Decision**: both are pass-through steps that add nothing. The cache slot's interface already carries the
  stamp's `cached` flag and runs after policy (FR-053). The telemetry slot sees the finished envelope read-only
  (FR-054). No OpenTelemetry dependency lands now.
- **Rationale**: the step list must be fixed now so that the later steps fit without changing any tool (US7).

## R15. Flags

- **Decision**: this spec adds no flag. The registry takes the set of enabled flags from the edge, the CLI or the
  server, which evaluates them once per run. The registry drops tools whose flag is off (FR-013). The descriptor
  check fails on a flag name that isn't in `packages/benchhand/src/benchhand/flags.yaml`.
- **Rationale**: the constitution's flag rule lets only the edge evaluate a flag. Nothing here is reachable by a
  user until spec 24 registers tools.

## R16. The audit retention setting

- **Decision**: the contract `tool/audit` defines `AuditSettings` with `retention_days`. The chain takes the value
  from its configuration, and defaults to 30.
- **Home**: spec 009 owns `benchhand.toml` (lead, 2026-11-28) and composes `AuditSettings` into it. Until it
  does, the chain uses the default. The plan lists this as cross-spec mismatch M9.
