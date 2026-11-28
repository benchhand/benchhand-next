<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# Data model: Tool contract and middleware

**Spec**: [spec.md](spec.md) | **Plan**: [plan.md](plan.md) | **Date**: 2026-11-28

This file describes the entities in prose. Their shapes have one source, the TypeSpec files that
[plan.md, Contracts](plan.md#contracts-typespec-under-contracts) lists. Nothing here is a schema, and no shape
may be copied from here into code (ADR-0017). Field names below are the planned TypeSpec names.

## Wire entities, which have contracts

### Tool descriptor

Source: `contracts/tool/descriptor.tsp`, namespace `Tool.Descriptor`, model `ToolDescriptor`.

| Field | Meaning | Rule | FR |
| --- | --- | --- | --- |
| `name` | the tool's name | unique; the `ToolName` pattern, which a next action also uses | FR-004 |
| `title` | short human title | non-empty | FR-002 |
| `description` | what the tool does and its preconditions | non-empty; never says when to use it (a review rule, not a schema rule) | FR-005 |
| `access` | `read`, `write` or `admin` | `admin` is never registered as an MCP tool | FR-006, FR-007 |
| `stage_gate_class` | `none`, `seal`, `freeze` or `release` | a `read` tool is `none` | FR-008 |
| `execution_mode` | `sync`, `sync-or-job` or `job` | `job` always returns `pending` | FR-011 |
| `idempotency_key` | the input field that carries the key | optional; the field must exist in the input contract | FR-012 |
| `phase` | the design-plan phase that delivers the tool | an integer from 0 to 7 | FR-013 |
| `flag` | the feature flag that gates the tool | optional; must name a flag in `flags.yaml` | FR-013 |
| `annotations` | declared `read_only`, `destructive`, `idempotent` and `open_world` hints | must agree with `access` (below) | FR-014 |

Two more parts sit on the tool's input model, not in the const (research R2):

- **Input contract**: the input model itself, which carries `@extension("x-tool", …)`. It validates the whole
  arguments object (FR-009). A tool without arguments uses `Tool.Descriptor.NoArguments`, a closed empty
  object.
- **Payload contract**: `@extension("x-tool-payload", <model>)`, which narrows the envelope's `payload`
  (FR-010). A tool with no payload of its own names `Tool.Descriptor.NoPayload`.

**Checks, beyond what the schema can say.** The descriptor check runs in the generator and again when the registry
loads:

| Check | Fails when | FR |
| --- | --- | --- |
| Name | two descriptors share a name, or an admin name equals an MCP tool's | FR-004 |
| Read hints | a `read` tool isn't read-only, is destructive, or isn't idempotent | FR-014 |
| Write hints | a `write` tool is read-only | FR-014 |
| Read class | a `read` tool has a class other than `none` | FR-008 |
| Key field | `idempotency_key` names a field that the input contract lacks | FR-012 |
| Flag | `flag` isn't defined in `flags.yaml` | FR-013 |
| Payload | a tool names no payload contract | FR-010 |

The open-world hint can't be checked mechanically. Review checks it: it is true only when the tool reaches beyond
the project and the local machine.

### Tool registry

Source: `contracts/tool/registry.tsp`, namespace `Tool.Registry`, model `ToolRegistry`. It is generated, never
written by hand (research R3).

| Field | Meaning |
| --- | --- |
| `tools` | one `ToolRegistryEntry` per descriptor, sorted by name |
| `ToolRegistryEntry.descriptor` | the `ToolDescriptor` value |
| `ToolRegistryEntry.input` | the published `$id` of the input contract, with its `x-version` |
| `ToolRegistryEntry.payload` | the published `$id` of the payload contract, with its `x-version` |
| `ToolRegistryEntry.input_schema`, `output_schema` | the paths of the bundled schemas generated for the host |

The registry is how `just capabilities` sees the built tools (FR-015), and how spec 24 registers them (FR-001).

### Provenance stamp

Source: `contracts/tool/provenance.tsp`, namespace `Tool.Provenance`, model `ProvenanceStamp`. Spec 008 places
it in the envelope as an optional `provenance` part (FR-052). It is optional because a failed provenance step
gives a warning instead of a stamp (FR-048).

| Field | Meaning | Rule | FR |
| --- | --- | --- | --- |
| `tool` | the tool's name | `ToolName` | FR-049 |
| `benchhand_version` | the running benchhand version | non-empty | FR-049 |
| `contracts.input`, `contracts.payload` | each contract's `$id` and `x-version` | as in the registry | FR-049 |
| `arguments_sha256` | sha256 of the arguments in RFC 8785 canonical JSON | `Provider.Protocol.Sha256` | FR-049 |
| `inputs` | `{path, sha256}` for each input file the tool reported | sorted by path; `path` is project-relative | FR-049, FR-051 |
| `providers` | `{name, version, code_sha256?}` for each provider used | sorted by name; the digest only when the provider reports one | FR-049 |
| `cached` | whether the result came from the cache | always `false` until the fact cache lands | FR-049, FR-053 |

**Determinism**: no time and no call id. The same arguments, input bytes and provider code give the same stamp
(FR-050).

**Shared path rule**: `inputs[].path` uses the same project-relative path rule as `Finding.path`. The rule is
lifted into one named scalar in `contracts/common/finding.tsp`, which changes no accepted instance (a patch),
and both fields reference it. That file is spec 008's, so the change lands as one reviewed contract change with
spec 008.

### Audit entry

Source: `contracts/tool/audit.tsp`, namespace `Tool.Audit`, model `AuditEntry`. One entry is one JSON line in
`.benchhand/logs/audit/<YYYY-MM-DD>.jsonl`, or in `logs/audit/` under the user state directory for a call with no
project (research R9).

| Field | Meaning | Rule | FR |
| --- | --- | --- | --- |
| `time` | when the call ended | `Jobs.Job.Timestamp` | FR-043 |
| `call_id` | the call's id | non-empty | FR-043 |
| `tool` | the tool's name | `ToolName` | FR-043 |
| `access`, `stage_gate_class` | copied from the descriptor | the descriptor's unions | FR-043 |
| `arguments_sha256` | as in the stamp | `Provider.Protocol.Sha256` | FR-043 |
| `status` | the envelope status | `Envelope.Envelope.EnvelopeStatus` | FR-043 |
| `reason` | a refusal's reason | only on `refused` | FR-043 |
| `finding_codes` | each finding's code, in order | finding code pattern | FR-043 |
| `duration_ms` | wall time of the call | non-negative | FR-043 |
| `job_id` | the job of a pending result | `Jobs.Job.JobId`; only on `pending` | FR-043 |
| `provenance` | the stamp | absent only when the provenance step failed | FR-043, FR-048 |

**What an entry never holds**: argument values, file contents, secrets, or a home-directory path outside the
project (FR-044). The schema can't express "no argument values", so a test checks every field's source.

`AuditSettings` (same file): `retention_days`, an integer of at least 1, defaulting to 30. Spec 009 composes it
into `benchhand.toml` (FR-047, research R16).

### Changes to contracts other specs own

| Contract | Change | Owner | Needed for |
| --- | --- | --- | --- |
| `common/finding` | a way to name a tool argument without a project file, plus the schema path of the rule | spec 008 | FR-035, FR-038 |
| `common/finding` | the named project-relative path scalar (above) | spec 008 | FR-049 |
| `envelope/envelope` | optional `provenance: Tool.Provenance.ProvenanceStamp` | spec 008 | FR-048, FR-052 |
| `envelope/envelope` | `EnvelopeNextAction.tool` references `Tool.Descriptor.ToolName` | spec 008 | FR-004 |
| `provider/protocol` | the code digest in `InitializeResult` | spec 010 (FR-029) | FR-049, Phase 4 |

## In-process entities, which are not wire shapes

These are Python types in `benchhand_core.middleware`. They cross no process boundary and are not written to
disk, so ADR-0017 doesn't apply. Whatever of them reaches the wire goes through a contract above.

| Entity | Holds | Notes |
| --- | --- | --- |
| `CallContext` | project root or none, session id, call id, benchhand version, surface (`mcp`, `debug`, `cli`) | built at the edge; FR-024 |
| `CallState` | descriptor, raw and validated arguments, context, `ToolReport`, envelope, findings that steps added | the one argument of every step method; research R6 |
| `ToolReport` | reported input files with their digests, and reported providers | filled by the tool; read by provenance; FR-051 |
| `Step` | `inbound(call) -> Envelope or None`, `outbound(call) -> None`, `commit(call) -> None` | a Protocol; `commit` runs after the outbound pass; FR-021, FR-026, research R6 |
| `ChainSlots` | `stage_check`, `cache` and `telemetry` | the only configurable part; FR-030 |
| `StageCheck` | `check(context, stage_gate_class) -> StageDecision` | spec 001 supplies the real one; research R8 |
| `ToolRegistry` (runtime) | the descriptors from `registry.json`, each bound to its body | refuses a body without a descriptor, and an admin tool over MCP; FR-001, FR-007 |

## State of one call

```text
received ─ validation ─┬─ refused (error) ───────────────────────────┐
                       └─ policy ─┬─ refused (refused or error) ──────┤
                                  └─ audit ─ provenance ─ cache ─┬─ hit (Phase 4) ──┤
                                                                 └─ tool body ──────┤
                                                                                    ▼
             outbound, in reverse order: telemetry ─ cache ─ provenance ─ audit ─ policy ─ validation
                                                                                    ▼
                                     commit: the audit writes its line; telemetry sees the final envelope
                                                                                    ▼
                                                                       envelope returned
```

- A refusal on the way in skips the later inbound steps and the body. Audit, provenance and telemetry still act on
  the way out (FR-021).
- The inbound audit and provenance steps only start their records.
- On the way out, validation checks the envelope last, so no step can add an invalid part (FR-037).
- The commit phase runs after validation, so the audit entry carries the final status (research R6).
- A `pending` result returns through the same outbound pass. The job's final envelope passes the outbound steps
  again, once, when the job ends (research R11).
