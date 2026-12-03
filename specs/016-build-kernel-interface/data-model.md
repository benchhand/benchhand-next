<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# Data model: Build kernel interface

The fields of each contract that [plan.md](plan.md) lists. The TypeSpec under `contracts/` is the only source. Every model is closed unless a field says otherwise.

## `provider/protocol`: the kernel hooks

### `KernelBuildParams` (extends `HookParamsBase`)

| Field | Type | Rule |
| --- | --- | --- |
| `input.parts` | `KernelBuildPart[]`, 1 or more | Unique by `pn`. The result follows this order (FR-002). |
| `input.trees` | `ExportTree[]` | One per exported model, an assembly or a single part (FR-021). |
| `input.workers` | integer, 1 to 64 | The host's `kernel.build_workers`, already capped by the CPUs and the parts. |
| `input.font` | `{path: AbsPath, sha256}`, optional | The pinned font. Required when a part has text (FR-027). |

### `KernelBuildPart`

| Field | Type | Rule |
| --- | --- | --- |
| `pn` | part number pattern | As on `main`. |
| `name` | string, optional | Written as the STEP product name, encoded as data (FR-022, FR-029). |
| `model` | `AbsPath` | The part's `model.py`. |
| `modelFrame` | `assembly_zero` or `part_local`, optional | From `Records.Part.model_frame`. |
| `kernel` | `cadquery` or `build123d` | From the inline header (FR-008). A different value fails the part. |
| `outputs` | `{step, glb, manufactureStep?}`, each `AbsPath` under `outDir` | Replaces `step` and `manufactureStep` on `main`. |
| `manufacture` | `{state, tolerance}`, optional | From `Records.Part.manufacture` (FR-026). |
| `expectedSolids` | integer, 1 or more | From the record, for the read-back (FR-025). |

### `ExportTree`

| Field | Type | Rule |
| --- | --- | --- |
| `model` | `assembly` id or part number | |
| `product` and `scene` | `TreeNode` | From spec 006's resolver (research R14). |

`TreeNode` has `key` (a subassembly id or a reserved group name), `label`, `hidden` and `children`. A child is another `TreeNode` or a leaf `{occurrence, pn, placement}`. `placement` is a 4×4 row-major matrix of 16 numbers in millimetres. The role, context group and purchased class come from `Records.Assembly` and `Records.Part` by reference (spec 006 plan, M6).

### `KernelBuildResult` (extends `HookResultBase`)

| Field | Type | Rule |
| --- | --- | --- |
| `output.kernel` | `{name, version}` | FR-005. The pins come from the host's environment key, not from the provider (research R4). |
| `output.parts` | `KernelBuildPartResult[]` | One per requested part, in request order (FR-002). |

### `KernelBuildPartResult`

| Field | Type | Rule |
| --- | --- | --- |
| `pn`, `status`, `seconds` | as on `main` | `status` is `pass` or `fail`. |
| `error` | `{code, message, file?, line?}`, optional | Required when `status` is `fail`. `file` is relative to the project root (FR-003). |
| `warnings` | string[] | Kernel warnings, for diagnosis only (FR-046). |
| `record` | relative path | The part's `PartBuildRecord` under `outDir`. Absent on a failure. |

### `KernelExportParams` and `KernelExportResult`

- **Params**:
  - `input.version`: a sealed version label, or `staged` with its job id;
  - `input.parts`: part numbers, or all;
  - `input.formats`: `stl`, `3mf` or both;
  - per part, its colour and material from the record.
- **Result**: `output.files`, a list of `{pn, format, path, sha256, bytes}`, with each also listed as an artifact. Also `output.checks`, a list of `{pn, format, closed, outward, crack?: string}` (FR-033).

### `KernelInspectParams` and `KernelInspectResult`

- **Params**: `input.operation`, one of `measure`, `section`, `mass_props`, `interference`, `inspect`, `step_query` or `diff`, with that operation's arguments. Every operation takes a version; `step_query` takes one `AbsPath` to a STEP file instead. Containment is spec 011's check (FR-065 of spec 011).
- **Result**: `output.values`, keyed by the operation, or `output.diff`, a `Model.Diff.VersionDiffResult`. Findings carry the measured value and its unit, never a verdict over the record (FR-034). A malformed query gives one finding with the code `kernel.query_invalid` (FR-035).

## `model/*`: the tools

| Tool | Access | Execution | Input | Payload |
| --- | --- | --- | --- | --- |
| `model.build` | write | sync-or-job | `{parts?: pn[], kernel?: cadquery or build123d}` | `{job_id, built: pn[], reused: pn[], failed: pn[]}` |
| `model.export` | write | sync-or-job | `{version, parts?, formats}` | the export result's `files` and `checks` |
| `model.measure` | read | sync | `{version, from, to}`, each a part, face or point reference | `{distance_mm, method: exact}` |
| `model.section` | read | sync-or-job | `{version, plane, parts?}` | `{area_mm2, perimeter_mm, svg?}`, the SVG as an artifact |
| `model.mass_props` | read | sync | `{version, parts?}` | per part `{volume_mm3, mass_g?, centre_mm}`. `mass_g` is absent when the record has no material. |
| `model.interference` | read | sync-or-job | `{version, pairs?}` | per pair `{a, b, overlap_mm3}` |
| `model.inspect` | read | sync-or-job | `{version, parts?}` or `{step}` | per part `{valid, solids, strict_boolean, faces, bounds_mm}`, with `strict_boolean` as a report (FR-036) |
| `model.diff` | read | sync-or-job | `{a, b}`, two version labels | `VersionDiffResult` |
| `sdk.describe` | read | sync | `{}` (`NoArguments`) | `SdkDescription` |

Each tool's `stage_gate_class` is `none` (FR-015). `model.check` isn't here: it moved to list item 31 (clarify Q1).

### `VersionDiffResult` (`contracts/model/diff.tsp`)

| Field | Type | Rule |
| --- | --- | --- |
| `a`, `b` | version labels | |
| `parts` | `DiffRow[]` | One per part in either version, ordered by part number. |
| `budget_s` | number | The budget in force. |
| `complete` | boolean | false when any row is `approximate` or `unknown`. |

`DiffRow` has `pn`, `state` (`unchanged`, `changed`, `added`, `removed`, `error`), `method` (`hash`, `exact`, `approximate` or `unknown`), and for `changed` the fields `shared_mm3`, `a_only_mm3` and `b_only_mm3`. For `approximate` it also has `pitch_mm`, and for `error` a `message`. The result has no `verdict` (FR-041; IR-201).

### `SdkDescription` (`contracts/sdk/describe.tsp`)

`sdk_version`, and `functions`: a list of `{module, name, signature, summary, kernels}`, where `kernels` names the kernels that support the function (`build123d` only for the thread helper, FR-048).

## `record/part-build`: `PartBuildRecord`

Written by the provider under `outDir`, then copied by `model.build` into the staged build as `parts/<PN>.build.json` (research R3).

| Field | Type | Rule |
| --- | --- | --- |
| `pn` | part number | |
| `kernel` | `{name, version}` | |
| `part_key` | sha256 | From `benchhand_core.kernel.keys` (research R4). The host fills it in. |
| `outputs` | `{path, sha256, step_data_sha256?}[]` | `step_data_sha256` for STEP only (research R5). Paths are relative to `build/`. |
| `metrics` | `{volume_mm3, solids, faces, bounds_mm}` | |
| `readback` | `{valid, solids_match, agreement}` | `agreement` is `agree`, `disagree` or `unknown` (FR-024). |
| `glb` | `{faces, edges_node}` | The face count and the edge layer's node index, for the viewer (CAD D-21). |
| `report` | object, optional | The SDK report hook's values (FR-013). Open, with a byte bound. |
| `warnings` | string[] | |

## `kernel/settings`: `KernelSettings`

| Field | Default | Minimum | Ceiling | Project may raise |
| --- | --- | --- | --- | --- |
| `build_workers` | 4 | 1 | 64 | no |
| `diff_time_budget_s` | 30 | 1 | 480 | no |

## State transitions

A part in one build goes through this order:

1. `requested`.
2. `reused`, when its key matches a stored record whose outputs all still hash right (FR-020). Otherwise `dispatched`.
3. A dispatched part ends as `pass` or `fail`.

A build fails when any part fails, and it then writes no `build.json` (spec 003 FR-022). It writes `build.json` last only when every part has passed or was reused.
