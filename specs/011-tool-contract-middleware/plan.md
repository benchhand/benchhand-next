<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# Implementation Plan: Tool contract and middleware

**Branch**: `specs/011-tool-contract-middleware` | **Date**: 2026-11-28 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/011-tool-contract-middleware/spec.md`, owner's list item 47, first in
dependency order. Clarify signed off by the owner on 2026-11-28.

## Summary

Every tool declares one descriptor, and every call runs through one fixed chain of six steps. The plan builds it
in this order:

1. The descriptor contract, the generated tool registry and the catalogue check. This is the contract other specs
   block on, so it lands first and alone.
2. The chain and its step interface in `benchhand_core.middleware`, with every step a pass-through.
3. The validation, audit and provenance steps.
4. The policy slot. It calls spec 001's stage check, and until that lands a stub that refuses every seal, freeze
   and release.
5. The cache and telemetry slots, as pass-throughs.

All of it is Phase 2 and runs without the MCP server (FR-055). In Phase 3, spec 24's server hosts it. The
descriptor is a TypeSpec `const` typed by the descriptor model and attached to the tool's input model. The
compiler checks it, and the generator lifts it into a registry (research R2, from a spike against the pinned
TypeSpec 1.18.0).

## Technical Context

**Language/Version**: Python 3.12 and later (`packages/benchhand-core/pyproject.toml:7`; ruff `target-version =
"py312"`). TypeSpec 1.18.0 for the contracts (`contracts/package.json`).

**Primary Dependencies**:

- `benchhand-contracts`: the published schemas, the generated pydantic v2 models and the runtime validator
  `validation.violations()`, on `jsonschema`, `referencing` and `regress`.
- pydantic v2 and PyYAML, both already in core.
- New: `rfc8785` for canonical JSON (research R5). Its licence is checked when the dependency is added.
- The MCP Python SDK isn't a dependency of the chain. Spec 24 builds the server on SDK v2
  (`docs/design-plan.md:356`), and must turn off the SDK's own input validation (research R13).

**Storage**: the audit is JSON Lines files under `.benchhand/logs/audit/`, or under `logs/audit/` in the user state
directory for a call with no project (spec FR-045). There is no table in `state.sqlite`,
because spec 003, FR-043 forbids an audit table. Nothing else is stored.

**Testing**: pytest, with the kinds in `docs/testing.md`:

- unit tests in `packages/benchhand-core/tests/middleware/`;
- one API test that drives the real chain, `packages/benchhand-core/tests/api/test_chain_conformance.py`;
- contract and generator tests in `tests/`.

Four prototype cases are ported as behaviour:

- `reference/skills/cad-record/tests/test_store.py:87`, a timing is never a key input;
- `test_store.py:90`, digests name explicit files;
- `test_store.py:77`, a canonical digest of the inputs;
- `reference/skills/cad-model/tests/test_cad_model.py:2859`, a named finding and no traceback.

The prototype has no MCP server and no audit, so nothing else applies. The conformance fixtures, one valid and
one invalid example per input model, come from `tools/gen/contracts_gen/examples.py`.

**Target Platform**: wherever the core runs: macOS and Linux natively, and Windows through the container (spec 010,
FR-069). The chain is pure Python.

**Project Type**: a library module in the uv workspace, with generated contract outputs and a dev-tool check.

**Performance Goals**: chain overhead under 5 ms per call for an arguments object under 10 KB, input hashing
excluded. This is an estimate, measured in the API test and reported in the phase doc. Input hashing is linear in
the bytes the tool reports.

**Constraints**:

- Ruff is enforced at zero (`pyproject.toml:43`): `C901` at most 10, and `PLR0912` (12), `PLR0915` (50) and
  `PLR0913` (5) at ruff's defaults. That is why every step method takes one `CallState` (research R6).
- `just typecheck` must report no errors.
- Phase 2 has no server and no `debug call`.
- No step may need more from the client than tool calls with text results (FR-025).

**Scale/Scope**: the catalogue has 107 tools, 101 of them live. Phase 2 registers no real tool, because the tools
arrive with their specs in Phase 3 and later. A session writes hundreds to a few thousand audit lines (estimate).

## Constitution Check (before design)

*GATE: must pass before Phase 0 research. Rechecked after Phase 1 design, below.*

| Principle | Result | Evidence |
| --- | --- | --- |
| I. MCP is the workflow | Pass | The chain sits under the server, `debug call` and the read-only commands (FR-022). An admin descriptor is never an MCP tool (FR-007). No step depends on client capabilities (FR-025). Descriptions don't say when to use a tool (FR-005). |
| II. Contracts have one source | Pass | The descriptor, the registry, the stamp and the audit entry are TypeSpec under `contracts/tool/`. The registry and the tool schemas are generated. The catalogue schema takes its values by `$ref` (research R12). |
| III. Every integration is a provider | Pass | The chain imports no provider and no kernel. Provider reports come through spec 010's host (FR-066). The policy step holds no policy: spec 001's engine decides, over its policy providers. |
| IV. Flow is data, gates guide | Pass | The chain holds no stage rule (FR-039). Only `seal`, `freeze` and `release` are checked. There is no token or identity check (FR-041, ADR-0003). |
| V. Results are honest | Pass | A stage check that can't answer refuses (FR-032). The stub refuses too (research R8). Every violation is a finding (FR-035). No finding is dropped, and the order is kept (FR-028, FR-029). Exit 2 stays reserved (FR-031). |
| VI. Record is the truth | Pass | The audit is disposable logs, and nothing reads it (FR-045, FR-046). A seal, freeze or release hashes bytes (FR-051). |
| VII. STEP AP242 | Not applicable | No geometry or exchange format is involved. |
| VIII. Rewrite to the prototype's behaviour | Pass | No prototype code is ported. Four oracle cases are ported as tests, and `reference/` stays read-only. |
| IX. Tests test real behaviour | Pass | One API test drives the real chain. No test checks generated code or a mock against itself. All test data is synthetic. |
| X. Public by default | Pass | Audit entries carry no argument values and no home paths (FR-044). New files carry SPDX headers. |
| Constraints | Pass | Python in the uv workspace, ruff limits (research R6), pyright, no flag needed (research R15), and `just check` before merge. |

No principle fails. The one item that needs justifying is the existing hand-written
`tools/catalogue/capability_catalogue/capabilities.schema.json`; see Complexity Tracking.

## Project Structure

### Documentation (this feature)

```text
specs/011-tool-contract-middleware/
├── spec.md
├── plan.md          # this file
├── research.md      # Phase 0
├── data-model.md    # Phase 1
├── quickstart.md    # Phase 1
└── checklists/
```

There is no `contracts/` folder under the spec. Shapes have one source, `contracts/` at the repository root
(ADR-0017), and the section [Contracts](#contracts-typespec-under-contracts) lists what this plan adds there.

### Source code (repository root)

```text
contracts/
├── main.tsp                         # imports the four new files
└── tool/
    ├── descriptor.tsp               # Tool.Descriptor: ToolDescriptor, its unions, ToolName, NoArguments, NoPayload
    ├── registry.tsp                 # Tool.Registry: ToolRegistry, ToolRegistryEntry (generated instances only)
    ├── provenance.tsp               # Tool.Provenance: ProvenanceStamp
    └── audit.tsp                    # Tool.Audit: AuditEntry, AuditSettings

tools/gen/contracts_gen/
├── normalise.py                     # lifts x-tool and x-tool-payload out of the published schemas
├── tools.py                         # new target: registry.json and the bundled tool schemas
└── sources.py                       # the new output directory joins OUTPUT_DIRS and the drift check

packages/benchhand-contracts/src/benchhand_contracts/tools/   # generated, never edited
├── registry.json
└── <tool>.input.schema.json, <tool>.output.schema.json

packages/benchhand-core/src/benchhand_core/middleware/
├── __init__.py                      # Chain, ChainSlots, CallContext, the public names
├── chain.py                         # the fixed six-step order, inbound, outbound and commit, failure isolation
├── step.py                          # Step protocol, CallState, ToolReport
├── registry.py                      # loads registry.json, binds bodies, filters admin and flags
├── descriptors.py                   # the descriptor checks of data-model.md
├── digest.py                        # RFC 8785 and sha256 (research R5), shared with spec 002
├── findings.py                      # the chain's stable finding codes (research R7)
├── validation.py
├── policy.py                        # StageCheck protocol, StageCheckUnavailable stub
├── audit.py
├── provenance.py
├── cache.py                         # pass-through
└── telemetry.py                     # pass-through

packages/benchhand-core/tests/
├── middleware/test_descriptors.py, test_digest.py, test_validation_step.py, test_policy_step.py,
│   test_audit_step.py, test_provenance_step.py, test_chain_failures.py
└── api/test_chain_conformance.py

tests/
├── test_tool_contracts.py           # the new contracts' examples, registry against contracts
└── test_contracts_gen_tools.py      # the tools target, including a const that must not compile

tools/catalogue/capability_catalogue/checks.py, capabilities.schema.json
docs/architecture/capabilities.yaml, capabilities.md (regenerated)
docs/contract/tool-descriptor.md     # how a tool author declares a tool (SC-008)
docs/contract/versioning.md          # the provisional entries for the four new contracts
```

**Structure decision**: the chain is a module of `benchhand-core` (research R1). Its generated inputs live in
`benchhand-contracts`, and its catalogue check in the existing catalogue tool. No new package.

## Contracts (TypeSpec under `contracts/`)

Each new contract starts provisional at `0.1.0`, like the envelope (`docs/contract/versioning.md:108`). It moves to
`1.0.0` when spec 24 registers the first tools in Phase 3. The fields are in
[data-model.md](data-model.md); this section lists the models and their files.

**New** (this spec):

1. `contracts/tool/descriptor.tsp`, namespace `Tool.Descriptor`, root `ToolDescriptor`. It holds:
   - the fields `name`, `title`, `description`, `access`, `stage_gate_class`, `execution_mode`, an optional
     `idempotency_key`, `phase`, an optional `flag`, and `annotations` with `read_only`, `destructive`,
     `idempotent` and `open_world`;
   - the unions `Access`, `StageGateClass` and `ExecutionMode`;
   - the scalar `ToolName`, with the next-action pattern;
   - `NoArguments` and `NoPayload`, closed empty objects.

   The file also documents the two input-model extensions, `x-tool` and `x-tool-payload`. Its examples give one
   read, one write and one admin descriptor. **This is the first deliverable.**
2. `contracts/tool/registry.tsp`, namespace `Tool.Registry`, root `ToolRegistry`: `tools`, a list of
   `ToolRegistryEntry`. Each entry has `descriptor`, `input` and `payload`, each an `$id` with its `x-version`, and
   `input_schema` and `output_schema`. Only the generator writes its instances.
3. `contracts/tool/provenance.tsp`, namespace `Tool.Provenance`, root `ProvenanceStamp`:
   - `tool`, `benchhand_version` and `contracts`, which holds the input and payload `$id` and version;
   - `arguments_sha256`, using `Provider.Protocol.Sha256`;
   - `inputs`, a list of `{path, sha256}`;
   - `providers`, a list of `{name, version, code_sha256?}`;
   - `cached`.
4. `contracts/tool/audit.tsp`, namespace `Tool.Audit`. Root `AuditEntry`:
   - `time`, using `Jobs.Job.Timestamp`;
   - `call_id`, `tool`, `access`, `stage_gate_class` and `arguments_sha256`;
   - `status`, using `Envelope.Envelope.EnvelopeStatus`;
   - `reason`, `finding_codes` and `duration_ms`;
   - `job_id`, using `Jobs.Job.JobId`;
   - `provenance`.

   A second model, `AuditSettings`, holds `retention_days`.

**Changed, in contracts other specs own** (requested here, made in the owning spec's contract task):

| File | Change | Owner | Version |
| --- | --- | --- | --- |
| `contracts/common/finding.tsp` | a way to name a tool argument without a project file, and the rule's schema path | spec 008 | minor |
| `contracts/common/finding.tsp` | `Finding.path`'s rule lifted into a named project-relative path scalar, which the stamp reuses | spec 008 | patch |
| `contracts/envelope/envelope.tsp` | optional `provenance: Tool.Provenance.ProvenanceStamp` | spec 008 | minor, provisional |
| `contracts/envelope/envelope.tsp` | `EnvelopeNextAction.tool` references `Tool.Descriptor.ToolName` | spec 008 | patch |
| `contracts/provider/protocol.tsp` | the code digest in `InitializeResult` | spec 010, FR-029 | minor, Phase 4 |

Until the `ToolName` change lands, a contract test holds the two patterns equal.

**Generated** (never written): `registry.json`, the bundled input and output schema of each tool, the pydantic
models of the four contracts, their TypeScript types and their reference docs.

## Build order and phases

The order is the one the owner asked for. At the tasks step each block is a label (`b1` to `b5`) on the task beads under
the implement step, and `blocks` edges between those tasks carry the block order. A block that needs another spec's
contract links to that spec's epic as `related` and names the wait in the task, with a stub swap bead where a stub
stands in (beads ledger rule).

| Block | Phase | Waits on | Stub until then, and its swap point |
| --- | --- | --- | --- |
| **B1. Descriptor contract and catalogue check** (first deliverable) | 2 | nothing | Consumers keep their descriptor values as the tables in their specs (spec 001, FR-052; spec 003, FR-050). **Swap**: each owning spec writes its table as a `const` once B1 merges. |
| **B2. The chain and its step interface** | 2 | B1 | Spec 24 can integrate `Chain.call` against the pass-through steps. |
| **B3. Validation, audit and provenance** | 2 | B2; spec 008 (M1, M2); spec 003's logs zone; spec 009's `benchhand.toml` (M9) | The finding order uses a stable severity sort; **swap** to spec 008's builder (research R7). The audit writes to `.benchhand/logs/audit/`; **swap** to spec 003's logs-zone path once its storage service lands. Argument findings have no stub, because a finding without a file isn't valid today: this part blocks on M1. |
| **B4. Policy slot** | 2 | B2; spec 001's stage check (FR-043); spec 004's refusal of seal, freeze and release kinds in `jobs.start` (M4) | `StageCheckUnavailable` refuses every `seal`, `freeze` and `release` call. **Swap**: `ChainSlots.stage_check` takes the engine's check, and the policy tests rerun. |
| **B5. Cache and telemetry slots** | 2 | B2 | They stay pass-throughs. The fact cache fills the cache slot in Phase 4, and spec 24 fills the telemetry slot. |

What each block holds:

- **B1**:
  - the `tool/descriptor` and `tool/registry` contracts;
  - the normaliser's lift of `x-tool` and `x-tool-payload`, and the tools generator target;
  - the checks in `descriptors.py`;
  - the `capabilities.schema.json` vocabularies by `$ref`, and the catalogue check against `registry.json`;
  - the catalogue edits of FR-016 to FR-019 and FR-059, with bead `bhn-9rf` enrolled;
  - `docs/contract/tool-descriptor.md`.
- **B2**:
  - `step.py`, `chain.py`, `registry.py` and `findings.py`;
  - six pass-through steps in the fixed order, with inbound, outbound and commit;
  - failure isolation (FR-031);
  - the conformance API test with a recording step (FR-056).
- **B3**:
  - `validation.py` (FR-035 to FR-037);
  - `digest.py`;
  - `provenance.py` and the `tool/provenance` contract (FR-048 to FR-052);
  - `audit.py` and the `tool/audit` contract (FR-043 to FR-047).
- **B4**: `policy.py`, with the `StageCheck` protocol, the `StageCheckUnavailable` default, the refusal in spec
  001's FR-010 shape, and the job start through the same slot (FR-023).
- **B5**: `cache.py` and `telemetry.py` as pass-throughs, and the US7 envelope-equality test.

**Later phases, done by other specs over this one**:

- **Phase 3, spec 24** hosts the chain, registers tools from `registry.json`, and evaluates flags once. It turns
  off the SDK's input validation (R13) and defines the OpenTelemetry boundary of the telemetry slot.
- **Phase 3, spec 009** routes `debug call`, the read-only subcommands and `benchhand policy set` through
  `Chain.call`.
- **Phase 3, spec 008** adds bounded results and `result.retrieve` (FR-058). The validation step then checks the cut
  envelope (FR-037).
- **Phase 3**: each owning spec declares its tools' descriptors. The four `tool/*` contracts go to `1.0.0`.
- **Phase 4, spec 010** reports providers with their code digests to the provenance step, and declares the
  provider-CLI mount's two descriptors.
- **Phase 4**: the fact cache fills the cache slot.

Spec 004 is needed from B4 on, because a job start passes the policy slot, and for the job finalisation of research
R11. Until the job tools exist in Phase 3, the conformance test covers job starts with a synthetic `sync-or-job`
tool.

## Cross-spec interfaces and mismatches

The current text of each spec was read on 2026-11-28 from its branch tip:

- 001 at `33048e74`;
- 003 at `c9ebeaf1`;
- 004 at `72f96c27`;
- 008 at `2723ad27`;
- 009 at `b1c12eb2`;
- 010 at `260609ab`.

**Consistent**:

- Spec 001:
  - FR-043 to FR-046 give the stage check;
  - FR-030 and FR-050 keep the policy change CLI-only;
  - FR-052 holds the flow tools' descriptor values and matches this spec's vocabularies;
  - FR-054 and FR-055 leave the chain's work to this spec.
- Spec 003: FR-044 puts the audit under `.benchhand/logs/`; FR-050 to FR-053 hold the `version.seal` and
  `version.parts` descriptors.
- Spec 004: FR-019 names the `idempotency_key` field; FR-046 and A-14 defer to this spec.
- Spec 008:
  - FR-039 and FR-040 leave the retrieve call's descriptor to this spec;
  - FR-008 gives the finding order;
  - its Phase 2 builder and Phase 3 bounded results match this plan.
- Spec 009: FR-007, FR-023, FR-046 and FR-047 route through the chain and keep `debug call` off admin descriptors.
- Spec 010: FR-029, FR-047, FR-053, FR-066, FR-068 and FR-070 match this spec.

**Mismatches**:

| # | Spec | What doesn't fit | Effect | Proposed fix |
| --- | --- | --- | --- | --- |
| M1 | 008 | `Finding.path` is required and names a project file (`contracts/common/finding.tsp:27`), and `Finding` has no field for a schema path. Spec 008's FRs add only `line` (FR-007) and quantities (FR-012). This spec's FR-038 assigns that change to spec 008, but spec 008 lists no requirement for it. | B3's argument findings can't validate. FR-035 needs the pointer and the schema path. | Spec 008 adds an FR and a contract task: a finding about a tool argument, with no file, carrying the schema path. **Decided** (lead, 2026-11-28): spec 008 takes it on, and B3 blocks on it. |
| M2 | 008 | Spec 008's envelope entity and FRs have no provenance part. This spec's FR-052 says spec 008 places the stamp. | FR-048 can't be met. | Spec 008 adds optional `provenance` to the envelope, referencing `Tool.Provenance.ProvenanceStamp`. |
| M3 | 008 | No spec 008 FR says that a cut payload stays valid against the tool's payload contract. This spec's FR-037 assumes it, and cites spec 008, FR-039, the retrieve handle, where the cut is FR-037 and FR-041. | A truncated result could fail outbound validation and turn into `error`. | Spec 008 adds that rule to FR-037. This spec fixes the citation at analyze. |
| M4 | 004 | `jobs.start` takes a job `kind` and arguments (spec 004, FR-019), and this spec gives it class `none` (FR-017). FR-023 needs a job start to pass with the descriptor of the tool whose work it runs, and spec 004 maps no kind to a tool. | A release started through `jobs.start` with a release kind would skip the stage check. | **Decided** (lead, 2026-11-28): `jobs.start` refuses seal, freeze and release kinds, and only the tool of that class starts such a job (spec FR-023). Spec 004 adds the refusal. |
| M5 | 004 | Spec 004's inputs digest (FR-020) names no algorithm. This spec's arguments digest is the sha256 of RFC 8785 JSON (FR-049). | The audit's digest and the journal's digest of the same call could differ. | Spec 004 reuses `benchhand_core.middleware.digest`. This doesn't block. |
| M6 | 004 | Spec 004 doesn't say that `jobs.result` returns the envelope the chain finalised when the job ended (FR-023, research R11). Where a finished result is kept is ADR-0023's open item. | The stamp and the first audit entry of a job's result could be missing. | Spec 004 keeps the finalised envelope, and `jobs.result` returns it. |
| M7 | 003 | This spec's FR-059 takes `version.seal`'s catalogue phase from FR-017, which gives none. Spec 003, FR-050 puts the MCP tool in phase 3 and the service in Phase 2. | The catalogue entry's phase is ambiguous. | **Fixed**: FR-017 and FR-059 give `version.seal` phase 3, and the spec's assumption names the Phase 2 service and the phase 3 tool. |
| M8 | 009 and 008 | FR-043 and FR-045 put one audit entry per call in the project's `.benchhand/logs/`. These calls can run without a project: `doctor` (spec 009, FR-023), `setup`, and `flow.guide` with no project (spec 008, FR-020). | There is no place for their entries. | **Decided** (lead, 2026-11-28): such a call writes to `logs/audit/` under the user state directory, `BENCHHAND_STATE_DIR` or the platform default (spec FR-045). |
| M9 | 009 | Spec 009 owns `benchhand.toml` (lead, 2026-11-28), and lists no audit setting. FR-047's retention setting lives there. | Until spec 009 adds it, the setting can't be read from a file. | `AuditSettings` is defined in `tool/audit`, and spec 009 composes it into `benchhand.toml`. The chain defaults to 30 days until then. Spec 009 is a dependency of B3's retention part (spec FR-047). |
| M10 | 001 | This spec's US4 and FR-039 cite spec 001, FR-046, the shipped stage rules, for the stage check the policy step calls. That check is spec 001, FR-043. | **Fixed**: US4 and FR-039 cite spec 001, FR-043. |
| M11 | catalogue and 009 | The catalogue's CLI entries carry both `access` and `role`. `rules compile` is `write` with role `admin`, and `debug call` is `write` with role `dev`. This spec reclassifies only `policy set`, `setup` and `<provider> <cmd>` (FR-007, FR-019). | The other CLI entries keep the old vocabulary. | Spec 009 classifies its CLI entries when it writes their descriptors. B1 changes only the entries this spec names. |
| M12 | 24, not written | This plan relies on spec 24 for four things: registration from `registry.json`; SDK input validation turned off (mcp 1.30.0 defaults `validate_input=True`, research R13); no FastMCP decorated tools; and flags evaluated once and passed to the registry. | If spec 24 misses one, FR-036 or FR-013 breaks at the server. | **Requirement on spec 24**, which already lists it: register every tool from `registry.json` with the SDK's input validation off and without FastMCP decorated tools, and pass the flags evaluated once at start to the registry. |

Spec 009, FR-018 keeps `record migrate` outside the chain until spec 46 declares its descriptor. It isn't a
declared tool, so FR-022 holds. Spec 46 must route it through the chain.

## Constitution Check (after design)

| Principle | Result | What the design added |
| --- | --- | --- |
| I | Pass | `Chain.call` is the one entry point. The registry refuses an admin descriptor for MCP. |
| II | Pass | Four new contracts. The descriptor values are `const`s that the compiler checks, and the registry and the tool schemas are generated (research R2, R3). Changes to other specs' contracts go through those specs. |
| III | Pass | The provider list comes from spec 010's host report. The chain imports neither the SDK nor a provider. |
| IV | Pass | The `StageCheck` protocol carries no rule. The stub refuses and never allows. |
| V | Pass | The commit phase writes the final status to the audit (research R6). A step failure becomes a named finding. Unknown means refuse. |
| VI | Pass | The audit is JSON Lines under `.benchhand/logs/audit/`, pruned by age, and read by nothing. The stamp holds no time. |
| VII | Not applicable | |
| VIII | Pass | The oracle cases are ported as tests. No prototype code is ported. |
| IX | Pass | One API conformance test drives the real chain. The stand-in stage check is test-only, and no test checks a mock against itself. |
| X | Pass | The audit fields are digests and codes only. There is a test for that, and SPDX headers are on every new file. |
| Constraints | Pass | Every step method takes one argument (`PLR0913`). There is no flag (research R15). |

## Decisions on the plan's questions

The lead decided all four on 2026-11-28:

1. **Q1, the argument finding (M1)**: yes. Spec 008 adds a finding about a tool argument, with no project file
   and with the rule's schema path. B3 blocks on it.
2. **Q2, job kinds (M4)**: (b). `jobs.start` refuses seal, freeze and release kinds. Only the tool of that class,
   such as `version.seal` or `release.package`, starts such a job from its own body. Spec 004 adds the refusal.
3. **Q3, the audit without a project (M8)**: the entry goes to `logs/audit/` under the user state directory,
   `BENCHHAND_STATE_DIR` or the platform's user state folder.
4. **Q4, the commit phase**: accepted. `commit` writes the audit line and emits telemetry after validation's
   outbound check (research R6).

## Extension hooks

`.specify/extensions.yml` registers one `after_plan` hook, `speckit.agent-context.update`, which is optional. It
was not run. To run it: `/speckit.agent-context.update`.

## Complexity Tracking

| Item | Why needed | Simpler alternative rejected because |
| --- | --- | --- |
| `tools/catalogue/capability_catalogue/capabilities.schema.json` stays a hand-written JSON Schema | It is the existing schema of a planning document, not a message or a record shape, so constitution II doesn't cover it. This plan replaces its access, class and mode values with `$ref`s to the published descriptor schema, so it copies none of the descriptor's vocabulary. | Moving the catalogue's schema into `contracts/` would publish a planning document as a product contract. |
| A third step method, `commit` | It keeps the audit's status equal to the final envelope's (research R6). | Writing the audit during the outbound pass records the status from before validation's outbound check, which can be wrong. |
