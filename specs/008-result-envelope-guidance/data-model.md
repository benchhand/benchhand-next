<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# Data model: Result envelope and guidance

**Spec**: [spec.md](spec.md) | **Plan**: [plan.md](plan.md) | **Date**: 2026-11-28

This file describes the entities in prose. Their shapes have one source, the TypeSpec files that
[plan.md, Contracts](plan.md#contracts-typespec-under-contracts) lists. Nothing here is a schema, and no shape
may be copied from here into code (ADR-0017). The field names are the planned TypeSpec names.

## Wire entities, which have contracts

### Finding

Source: `contracts/common/finding.tsp`, namespace `Common.Finding`, model `Finding`. On `main` at `bb817137` it is at `1.0.0`.

| Field | Meaning | Rule | FR | Block |
| --- | --- | --- | --- | --- |
| `code` | stable rule name | unchanged | | |
| `severity` | `error`, `warning` or `info` | unchanged; sets the order | FR-008 | |
| `path` | the project file the finding is about | now optional; type `ProjectPath` | FR-043, FR-044 | B1 |
| `argument` | the tool argument the finding is about | optional; `FindingArgument` | FR-043 | B1 |
| `pointer` | JSON Pointer into the document at `path` | unchanged pattern; needs `path` | FR-043 | B1 |
| `line` | 1-based line in the file at `path` | optional integer of at least 1; needs `path` | FR-007, FR-011, FR-035 | B1 |
| `message` | text for people, naming subject, value and limit for a measurement | unchanged | FR-010 to FR-012 | |
| `action` | what fixes it | unchanged | | |
| `subject` | a part number or a document id | unchanged | FR-010, FR-011, FR-036 | |
| `measured` | the measured value | optional; spec 005's `Common.Quantity.Quantity` | FR-012 | B8 |
| `limit` | the limit the value was judged against | optional; the same quantity type | FR-012 | B8 |

**Rules beyond the fields**:

- Exactly one of `path` and `argument` is present, through a `oneOf` of two `required` branches. A finding with
  both or with neither fails (spec Edge Cases).
- `pointer` and `line` each need `path`, through `dependentRequired`.
- `measured` and `limit` don't replace the message. A finding that carries them still names both in its
  `message` (FR-012). The schema can't check that, so the builder's convention test does.

**`FindingArgument`** (B1):

| Field | Meaning | Rule |
| --- | --- | --- |
| `pointer` | JSON Pointer (RFC 6901) of the argument in the call's arguments | the pointer pattern; `""` is the whole arguments object |
| `schema_path` | where the failing rule is: the `$id` of the schema that holds it, `#`, and a JSON Pointer | non-empty; the form of `ContractViolation.schema_path` |

**`ProjectPath`** (B1): a scalar that holds the current rules of `Finding.path`: non-empty, `/` separators, no
leading `/` or `\`, and no `..` segment. `Finding.path` and spec 011's `ProvenanceStamp.inputs[].path` reference
it.

### Result envelope

Source: `contracts/envelope/envelope.tsp`, namespace `Envelope.Envelope`, model `Envelope`. On `main` at `bb817137` it is at `0.1.0`,
provisional.

| Field | Meaning | Rule | FR | Block |
| --- | --- | --- | --- | --- |
| `status` | `ok`, `refused`, `pending` or `error` | unchanged conditionals | FR-034 | |
| `verdict` | a check's outcome | adds `not_assessed`; still only on `ok` | FR-004 | B2 |
| `warm` | whether the work ran on a warm path | required boolean | FR-002, FR-003 | B2 |
| `warm_reason` | why the work was not warm, or "no provider ran" | non-empty; required when `warm` is false | FR-002, FR-003 | B2 |
| `reason` | why a call was refused | unchanged | | |
| `payload` | the tool's own result | unchanged; each tool's payload contract narrows it | | |
| `findings` | ordered errors, then warnings, then info | the builder sorts them; the schema doesn't check the order | FR-008 | |
| `next_actions` | calls that make sense next, most useful first | `EnvelopeNextAction.tool` references `Tool.Descriptor.ToolName` | FR-046 | B3 |
| `artifacts` | files by absolute path | unchanged | FR-042 | |
| `guidance` | text for the agent | unchanged; the builder's rules below | FR-013, FR-036, FR-041 | |
| `job` | the job handle of a pending result | unchanged | FR-006 | |
| `provenance` | spec 011's stamp | optional; `Tool.Provenance.ProvenanceStamp` | FR-045 | B3 |
| `truncated` | present only on a cut result | optional; `EnvelopeTruncation` | FR-037 to FR-039 | B6 |

**`EnvelopeTruncation`** (B6):

| Field | Meaning | Rule |
| --- | --- | --- |
| `left_out.findings.error`, `.warning`, `.info` | how many findings of each severity the part shown leaves out | integers of at least 0 |
| `left_out.payload_bytes` | the size of the payload left out, in the bound's measure | integer of at least 0 |
| `handle` | the handle of the next part | `RetrieveHandle` |

**`RetrieveHandle`** (B6): a scalar with the pattern `<session token>-<result number>-<part number>`. The session
token is lowercase hexadecimal, and the numbers are decimal. The agent treats it as opaque.

**The guidance rules**, which the builder applies and a test checks:

- Guidance names the first finding with its subject and location: `path:line`, `path`, or the argument's
  pointer (FR-036).
- When a next action has `needs_user` true, the guidance gives the chat steps of FR-013.
- A truncated result's guidance says how many findings it shows and how many errors it leaves out (FR-041).

### Payload marks for the cut

A payload contract marks each list that the cut may shorten with `@extension("x-bounded", true)` on the array
property. A contract test refuses a mark on a property that isn't an array, and a mark on an array with
`minItems`. Unmarked payload fields are never shortened (research R11).

### Retrieve request and retrieved part

Source: `contracts/envelope/retrieve.tsp`, namespace `Envelope.Retrieve`, new at `0.1.0`, provisional (B6).

`RetrieveRequest`, the input model of `result.retrieve`:

| Field | Meaning | Rule |
| --- | --- | --- |
| `handle` | the handle from a truncated result | `Envelope.Envelope.RetrieveHandle`; closed object |

`RetrievedPart`, the payload model of `result.retrieve`:

| Field | Meaning | Rule |
| --- | --- | --- |
| `tool` | the tool whose result this is a part of | `Tool.Descriptor.ToolName` |
| `whole_status` | the whole result's status | `Envelope.Envelope.EnvelopeStatus` |
| `whole_verdict` | the whole result's verdict, when it has one | the envelope's verdict values |
| `part` | the part number; the part shown is 1 | integer of at least 2 |
| `payload` | the next slice of the original payload | optional; valid against the original tool's payload contract (tested, SC-013) |

### Guide request and guide payload (pending question Q1)

Source: `contracts/flow/guide.tsp`, namespace `Flow.Guide`, new at `0.1.0`, provisional (B5).

`GuideRequest`, the input model of `flow.guide`:

| Field | Meaning | Rule | FR |
| --- | --- | --- | --- |
| `role` | an agent profile, such as `cad-part-designer` | optional, non-empty; the service refuses a role that the flow doesn't name | FR-015 |
| `unit` | one item of the record, such as a part number or a concept variant | optional, non-empty; the service refuses a unit that the record doesn't hold | FR-016 |

The request is a closed object. It holds no pattern for `role`, because the flow's role names are data in
`flow.yaml`. A copy of the `FlowGuides` key pattern would be a second source.

`GuidePayload`:

| Field | Meaning | Rule | FR |
| --- | --- | --- | --- |
| `stage` | the current stage | `Records.Common.stage`; absent with no open project | FR-014, FR-020 |
| `goal` | the stage's goal | non-empty; the first paragraph of the lead fragment | FR-014 |
| `role` | the role asked for, or `lead` | non-empty | FR-015 |
| `fragment` | the fragment rendered, which shows when the lead's fragment stood in | `Flow.Flow.FlowGuideFragment` | FR-015 |
| `unit` | the unit asked for | optional | FR-016 |
| `steps` | the fragment's Markdown | non-empty | FR-014 |
| `tools` | the tools relevant now, each with its note | list of `GuideTool` | FR-014, FR-018, FR-032 |
| `open_gates` | the open gates and what each needs | spec 001's gate entry model, by reference | FR-014, FR-017 |

`GuideTool`: `tool`, a `Tool.Descriptor.ToolName`, and `note`, the non-empty note from `guides/tools.md`.

The payload holds no next action. The guide's next action is the first entry of the envelope's `next_actions`
(research R15).

### The two tool descriptors

Each is a TypeSpec `const` typed by `Tool.Descriptor.ToolDescriptor`. It sits in the file of its tool's input model,
which points at it with `@extension("x-tool", …)` and at its payload model with `@extension("x-tool-payload", …)`
(spec 011 research R2).

| Field | `flow.guide` (const `flowGuideTool`) | `result.retrieve` (const `resultRetrieveTool`) |
| --- | --- | --- |
| File | `contracts/flow/guide.tsp` | `contracts/envelope/retrieve.tsp` |
| `name` | `flow.guide` | `result.retrieve` |
| `title` | Guide for the current stage | Fetch the rest of a cut result |
| `description` | Returns the current stage and its goal, the steps for a role, the tools relevant now, the open gates with what each needs, and the next action. A role must be an agent profile that the flow names, and a unit an item of the record. Without an open project, returns the steps to open or start one. | Returns the next part of a result that was cut short, in the result's order, for the handle that the result carried. The handle is valid until the server session ends. |
| `access` | `read` | `read` |
| `stage_gate_class` | `none` | `none` |
| Input contract | `Flow.Guide.GuideRequest` | `Envelope.Retrieve.RetrieveRequest` |
| Payload contract | `Flow.Guide.GuidePayload` | `Envelope.Retrieve.RetrievedPart` |
| `execution_mode` | `sync` | `sync` |
| `idempotency_key` | none | none |
| `phase` | 3 | 3 |
| `flag` | none | none |
| `annotations` | read-only, not destructive, idempotent, closed world | read-only, not destructive, idempotent, closed world |
| Values from | spec 001 FR-052, with the description changed (mismatch M1) | spec 011 FR-058, with the title, description and annotations added here |

## Finding and refusal codes this spec adds

| Code | Severity | When | FR |
| --- | --- | --- | --- |
| `record.unreadable` (existing) | error | a YAML or CSV file that doesn't parse, now with `line` | FR-035 |
| `envelope.items_left_out` | warning | a result left out items it was asked to cover; the finding names them and why | FR-005 |
| `envelope.bound_exceeded` | error | the parts the cut keeps whole pass the bound on their own | FR-037 |
| `envelope.handle_expired` | error, on a `refused` result | a handle from an ended session | FR-040 |
| `envelope.handle_unknown` | error, on a `refused` result | a handle that names no saved result | FR-040 |
| `guide.role_unknown` | error, on a `refused` result | a role that the flow doesn't name | FR-015 |
| `guide.unit_unknown` | error, on a `refused` result | a unit that the record doesn't hold | FR-016 |

Each refusal also carries its `reason` and the next action that its FR names.

## In-process entities, which are not wire shapes

These are Python types in `benchhand_core.envelope` and `benchhand_core.guide`. They cross no process boundary,
so ADR-0017 doesn't apply to them. What reaches the wire goes through a contract above.

| Entity | Holds | Notes |
| --- | --- | --- |
| `ProviderUse` | a provider's name and whether it started cold for this call | the builder's input for `warm`; filled from spec 010's host report |
| `EnvelopeBuilder` / `build()` | status, findings, payload, artifacts, next actions, job, provider uses | makes every tool's envelope; applies the order, verdict, warm and guidance rules; doesn't cut |
| `bound(envelope, context)` | the whole envelope and spec 011's call context | the one cut, called by spec 011's chain on the outbound pass, on the `mcp` surface only (Q2, Q3) |
| `ResultStore` | the session's saved whole results, by result number | in memory for the server session; research R12 |
| `result_handles` row | session token, result number, tool, arguments | in `.benchhand/state.sqlite` when a project is open; disposable; only for the re-run call of FR-040 |
| `GuideService` | the flow, the guide content, spec 001's engine, the record service | builds the guide payload and its next actions |
| Guide fragment | a Markdown file under `guides/`, or the section under one of its headings | resolved from `FlowGuides`; the anchor is the heading's slug |
| Tool notes | `guides/tools.md`, one heading per tool name | the note of FR-032 |
| Bootstrap text | `instructions.md` and `SKILL.md` in `benchhand_core.guide` | one message, checked by one test |

## The life of one result

```text
tool body ─ build(): order findings, verdict, warm, guidance ─ whole envelope
   │
   ▼
spec 011's outbound pass: provenance, cache, audit add their parts
   │
   ▼
bound(): surface is mcp and size > RESULT_BOUND_BYTES?
   ├─ no ─────────────────────────────────────────────────────────────┐
   └─ yes ─ save the whole in ResultStore (and a result_handles row)  │
            ─ keep status, verdict, warm, reason, guidance,           │
              next actions, job, artifacts, provenance                │
            ─ keep the longest prefix of findings, then of each       │
              x-bounded payload list                                  │
            ─ add truncated: left_out and handle                      │
            ─ add the result.retrieve call to next_actions            │
            ─────────────────────────────────────────────────────────┤
                                                                      ▼
                                  spec 011's validation checks the envelope that leaves
```

A `result.retrieve` call reads the saved whole and returns the next part by the same rules. It writes nothing.
