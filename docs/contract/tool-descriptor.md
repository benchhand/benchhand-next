# Declare a tool

Status: `tool/descriptor` and `tool/registry` are provisional, version `0.1.0`. The contracts, the generator's lift, `registry.json` and the descriptor checks are built. The chain's steps (validation, policy, audit, provenance, cache and telemetry) are not built yet. A declared tool is checked and listed in the registry, and the chain runs its body without those steps. Decisions: [ADR-0003](../adr/0003-gates-guide.md), [ADR-0017](../adr/0017-contracts.md), [ADR-0018](../adr/0018-baseline-and-no-forms.md). Sources: [`contracts/tool/descriptor.tsp`](../../contracts/tool/descriptor.tsp) and [`contracts/tool/registry.tsp`](../../contracts/tool/registry.tsp). Reference: [the generated descriptor reference](generated/tool/descriptor.md) and [the generated registry reference](generated/tool/registry.md).

A spec that owns a tool declares it as a descriptor. The chain that every tool call passes does the tool's validation, stage check, audit, provenance, caching and telemetry from the descriptor, so the spec specifies none of them (spec 011, FR-057). The author writes three things: the descriptor, the contracts for the arguments and the payload, and the body.

## What the author writes

1. A TypeSpec `const` typed by `Tool.Descriptor.ToolDescriptor`, in the contract file of the tool's input and payload models. The compiler checks it. An unknown union member fails as `unassignable`, and an extra property fails as `unexpected-property`.
2. The input model, which validates the whole arguments object. It carries two extensions:
   - `@extension("x-tool", <the const>)` attaches the descriptor.
   - `@extension("x-tool-payload", <payload model>)` names the payload contract, which narrows the envelope's `payload`.
3. The payload model, in the same file or another contract.
4. The body, a Python function that reads the validated arguments and returns the [result envelope](envelope.md).

The input model must be a contract's root or one of its definitions.

## The descriptor

| Field | Meaning |
|---|---|
| `name` | Lowercase words of letters, digits and underscores, joined by dots, such as `policy.get`. A next action names a tool by it. |
| `title`, `description` | A short title, and what the tool does with its preconditions. The description never says when to use the tool. That is the guide's job. |
| `access` | `read` changes nothing. `write` changes the record, the sealed output, the releases or the flow state. `admin` is a command only the user runs, from the command line, and is never an MCP tool. |
| `stage_gate_class` | `none`, `seal`, `freeze` or `release`. Only the last three are checked against the stage. A read tool, and a tool that builds or checks, is `none`. |
| `execution_mode` | `sync`, `sync-or-job` or `job`. See [the 30 s rule](#sync-or-job-and-the-30-s-rule). |
| `idempotency_key` | Optional. The input field that carries the key. |
| `phase` | The design-plan phase that delivers the tool, 0 to 7. |
| `flag` | Optional. A feature flag key from `packages/benchhand/src/benchhand/flags.yaml`. The server doesn't register the tool while the flag is off. |
| `annotations` | The MCP hints `read_only`, `destructive`, `idempotent` and `open_world`. They guide the host and are not a security control. |

## Worked example

This file declares `part.summary`, a read tool with one argument and its own payload. The tool, its fields and its payload are illustrative.

```typespec
import "@typespec/json-schema";
import "../tool/descriptor.tsp";

using TypeSpec.JsonSchema;

@jsonSchema
@baseUri("https://benchhand.github.io/benchhand/contracts/part/summary/")
namespace Part.Summary;

const partSummary: Tool.Descriptor.ToolDescriptor = #{
  name: "part.summary",
  title: "Summarise a part",
  description: "Returns the part's name and status. Needs the part to exist in the record.",
  access: "read",
  stage_gate_class: "none",
  execution_mode: "sync",
  phase: 3,
  annotations: #{
    read_only: true,
    destructive: false,
    idempotent: true,
    open_world: false,
  },
};

/** The arguments of part.summary */
@summary("part.summary arguments")
@id("https://benchhand.github.io/benchhand/contracts/part/summary.schema.json")
@extension("x-version", "0.1.0")
@extension("x-tool", partSummary)
@extension("x-tool-payload", PartSummaryPayload)
model PartSummaryArguments {
  /** The part number */
  @pattern("^[A-Za-z0-9][A-Za-z0-9_-]*$")
  part_number: string;
}

/** What part.summary returns in the envelope's payload */
model PartSummaryPayload {
  name: string;
  status: string;
}
```

Import the file from `contracts/main.tsp`, as every contract is.

### A tool without arguments or a payload

`NoArguments` and `NoPayload` are closed empty objects: they accept only `{}`. A tool without a payload of its own names `Tool.Descriptor.NoPayload` in `x-tool-payload`. A tool without arguments declares its own input model with `is Tool.Descriptor.NoArguments`, because the extensions sit on that model, and the shared `NoArguments` can't carry the descriptor of every tool:

```typespec
@extension("x-tool", partList)
@extension("x-tool-payload", Tool.Descriptor.NoPayload)
model PartListArguments is Tool.Descriptor.NoArguments;
```

### A write tool

A write tool is not read-only. The idempotency key names a field of the input model:

```typespec
const partRename: Tool.Descriptor.ToolDescriptor = #{
  name: "part.rename",
  title: "Rename a part",
  description: "Changes the part's name in the record. Needs the part to exist.",
  access: "write",
  stage_gate_class: "none",
  execution_mode: "sync",
  idempotency_key: "idempotency_key",
  phase: 3,
  annotations: #{
    read_only: false,
    destructive: true,
    idempotent: false,
    open_world: false,
  },
};
```

## Regenerate and find the entry

`just contracts` runs the generator. It compiles the contracts, lifts `x-tool` and `x-tool-payload` off each input model so that no published schema carries them, checks every descriptor, and writes `packages/benchhand-contracts/src/benchhand_contracts/tools/registry.json`. `just contracts-drift` fails when the committed file differs from a fresh run.

The registry holds one entry per tool, sorted by name. The entry for `part.summary` reads:

```json
{
  "descriptor": {
    "name": "part.summary",
    "title": "Summarise a part",
    "description": "Returns the part's name and status. Needs the part to exist in the record.",
    "access": "read",
    "stage_gate_class": "none",
    "execution_mode": "sync",
    "phase": 3,
    "annotations": {
      "read_only": true,
      "destructive": false,
      "idempotent": true,
      "open_world": false
    }
  },
  "input": {
    "id": "https://benchhand.github.io/benchhand/contracts/part/summary.schema.json",
    "version": "0.1.0"
  },
  "payload": {
    "id": "https://benchhand.github.io/benchhand/contracts/part/summary.schema.json#/$defs/PartSummaryPayload",
    "version": "0.1.0"
  },
  "input_schema": "part.summary.input.schema.json",
  "output_schema": "part.summary.output.schema.json"
}
```

`input` and `payload` name a contract, or a definition in one, by its `$id` and `x-version`. `input_schema` and `output_schema` name the bundled schemas that the host receives, relative to the registry's folder. The generator doesn't write those two files yet.

The generator's tests run the same steps on a scratch contract with two tools: [`tests/test_contracts_gen_tools.py`](../../tests/test_contracts_gen_tools.py).

## What fails generation

The generator refuses to write the registry when a descriptor fails one of these checks. Each finding names the tool and the file that declares it.

| Failure | Caught by |
|---|---|
| A value outside the model: a name outside the pattern, an unknown union member or an extra property | The TypeSpec compiler, as `unassignable` or `unexpected-property` |
| A descriptor that doesn't validate against the `tool/descriptor` schema of the same run | The generator |
| `x-tool` or `x-tool-payload` on anything but a contract's root or one of its definitions, a payload without a descriptor, or a payload that isn't a model | The generator's lift |
| `tool.name_duplicate`: two descriptors share a name | The descriptor checks |
| `tool.admin_name_is_mcp`: an admin command has the name of an MCP tool | The descriptor checks |
| `tool.read_not_read_only`, `tool.read_destructive`, `tool.read_not_idempotent`: a read tool's hints disagree with its access | The descriptor checks |
| `tool.read_class_not_none`: a read tool has a stage-gate class other than `none` | The descriptor checks |
| `tool.write_read_only`: a write tool is read-only | The descriptor checks |
| `tool.key_field_missing`: the idempotency key isn't a property of the input model | The descriptor checks |
| `tool.flag_unknown`: the flag isn't a key in `flags.yaml` | The descriptor checks |
| `tool.payload_missing`: the tool names no payload contract | The descriptor checks |
| A registry that doesn't validate against `tool/registry` | The generator |

The checks live in [`benchhand_core.middleware.descriptors`](../../packages/benchhand-core/src/benchhand_core/middleware/descriptors.py). The generator runs them on the model it generated in the same run, so a change to the descriptor contract takes effect at once.

## The body

A body is a function from the call to an envelope. It reads `call.arguments`, the arguments after validation, never the raw value. It reads a reported input file only through `call.report.open_input(path)` (FR-065):

```python
import yaml
from benchhand_contracts.models.envelope.envelope_schema import EnvelopeStatus
from benchhand_core.middleware import CallState, Envelope


def part_summary(call: CallState) -> Envelope:
    part_number = call.arguments["part_number"]
    with call.report.open_input(f"hw/parts/{part_number}/part.yaml") as handle:
        part = yaml.safe_load(handle)
    payload = {"name": part["name"], "status": part["status"]}
    return Envelope(status=EnvelopeStatus.ok, payload=payload, findings=[], next_actions=[])
```

`open_input` resolves the path inside an allowed root, opens it one part at a time without following links, and returns a read-only handle. The stamp's digest is of the bytes read through that handle. A path outside every root, a link, or a file that isn't regular gives the finding `chain.provenance.input_outside_roots` and raises `InputOutsideRoots`. The body mustn't open the same path another way.

`BoundTool(descriptor, body)` binds the body to the descriptor, and `Chain` runs it:

```python
from benchhand_core.middleware import BoundTool, Chain
from benchhand_core.middleware.descriptors import ToolDescriptor

tool = BoundTool(ToolDescriptor.model_validate(entry["descriptor"]), part_summary)
result = Chain({"part.summary": tool}).call("part.summary", {"part_number": "P-100"}, context)
```

Here `entry` is the tool's entry in `registry.json`, and `context` is a `CallContext` that the server's edge code builds. The chain copies the arguments, the descriptor and the envelope at each boundary, so the body can't change an object the caller keeps. The containment tests cover `open_input`: [`test_containment.py`](../../packages/benchhand-core/tests/middleware/test_containment.py). The chain tests cover binding and running a body: [`test_chain.py`](../../packages/benchhand-core/tests/middleware/test_chain.py).

## Sync-or-job and the 30 s rule

- `sync`: the result comes back in the call and is never `pending`. The work stays under 30 s.
- `sync-or-job`: the result comes back in the call, or as `pending` with a job handle.
- `job`: the result is always `pending` with a job handle.

The threshold is 30 s of wall time, measured from the start of the tool's body to the end of its work (FR-011). It is ADR-0018's figure, and it leaves a margin under the 60 s host timeouts. A `sync-or-job` body estimates its work before it starts it. Over 30 s, the body returns `pending`. Otherwise the result comes back in the call. The chain doesn't time a call and doesn't turn a slow one into a job.

## What the author never writes

The chain does each of these for every tool, from the descriptor alone (FR-057). A tool's spec doesn't specify them:

- argument validation
- the policy and stage check
- the audit entry
- provenance, the stamp of the contract versions and input digests
- caching
- telemetry

## Two limits

- **The audit is best-effort local history.** It isn't tamper-evident. Anyone who can write the user's folder can change it (FR-068).
- **The admin refusal guides the agent and proves no human presence.** The chain refuses an `admin` descriptor on the MCP and debug surfaces, and the refusal names the command to run. A process that runs as the user can run the command line itself (FR-064, ADR-0003).
