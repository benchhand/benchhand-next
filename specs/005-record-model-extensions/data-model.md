<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# Data model: Record model extensions

**Spec**: [spec.md](spec.md) | **Plan**: [plan.md](plan.md) | **Research**: [research.md](research.md) |
**Date**: 2026-11-28

This file describes the entities in prose. Their shapes have one source, the TypeSpec files that
[plan.md, Contracts](plan.md#contracts-typespec-under-contracts) lists. Nothing here is a schema, and no shape
may be copied from here into code (ADR-0017). Field names below are the planned TypeSpec names.

## Wire entities, which have contracts

### Quantity, unit and dimension

Source: `contracts/common/quantity.tsp`, namespace `Common.Quantity` (new, 1.0.0). `record/common` keeps
`quantity` and `units` as definitions that only refer here (research R2).

| Entity | Fields and meaning | Rule | FR |
| --- | --- | --- | --- |
| `quantity` | `value`, or `lower` and `upper`, and `units` | exactly one of the two forms; finite numbers; `lower <= upper` (the record service checks the last two) | FR-049, FR-052 |
| `units` | the closed list of 40 unit names, unchanged | an unlisted unit is `record.unit_unknown` | FR-050, FR-054 |
| `dimension` | the 22 dimension names of the spec's table | closed | FR-050 |
| `x-units` (on `units`) | per unit: `dimension`, `factor`, and `offset` for `deg_C` only; per dimension: its canonical unit | every listed unit has one entry, and every entry a listed unit; factor above 0 | FR-050, FR-051, FR-059 |

**Expected dimension.** A property that holds a quantity, a quantity fact or an interval of one declares
`x-dimension`. The value is one dimension, a list of them, or `any` where the contract can't fix it (research R4).
A listed unit outside it gives `record.unit_dimension_mismatch` (FR-053).

**Unit-suffixed scalars** (`offset_mm`, `angle_deg` and the rest) keep their shape and take no `x-dimension`
(FR-058).

### Product identity

Source: `contracts/record/product.tsp`, model `Product`, new optional property `identity`.

| Field | Meaning | Rule | FR |
| --- | --- | --- | --- |
| `identity` | the product's identity group | optional; absent means every field is unknown | FR-023, FR-024 |
| `identity.title` | the product's title | optional; `Common.line` | FR-023, FR-025 |
| `identity.maker` | the manufacturer or author | optional; `Common.line` | FR-023, FR-025 |
| `identity.contact` | how to reach the maker | optional; `Common.line` | FR-023, FR-025 |
| `identity.licensor` | who grants the `license` terms | optional; `Common.line`; separate from `license` and `id` | FR-023, FR-026 |

`Common.line` is new in `record/common`: one line of text with at least one non-blank character, the pattern of
`Records.Decision.title` (`contracts/record/decision.tsp:28`). The reader `identity.read(product)` returns each of
the four as known with its value, or unknown. It never returns a placeholder (FR-024).

### Bought-part geometry

Source: `contracts/record/part.tsp`, model `Part`, new optional property `bought_geometry`, allowed only when
`make_buy` is `buy`.

| Field | Meaning | Rule | FR |
| --- | --- | --- | --- |
| `dimension_source.kind` | `datasheet`, `measurement` or `customer` | required in `dimension_source` | FR-011 |
| `dimension_source.reference` | the document, measurement or statement | required; `Common.text` | FR-011 |
| `dimension_source.url`, `accessed` | where a datasheet is published, and when it was read | `url` needs `accessed`; a datasheet needs `url` or `artifact` | FR-011 |
| `dimension_source.artifact`, `sha256` | a frozen copy of the document | `artifact` needs `sha256` | FR-011 |
| `dimension_source.by`, `date` | who measured or stated it, and when | required for `measurement` and `customer` | FR-011 |
| `step.origin` | `supplier` or `generated` | required in `step` | FR-014 |
| `step.sha256` | the STEP file's sha256 | required | FR-014, FR-015 |
| `step.url`, `accessed` | where a supplier STEP was downloaded | `url` or `artifact` required | FR-015 |
| `step.artifact` | the committed file, when the terms allow it | optional; when present, the bytes must exist and match | FR-015 |
| `step.verified` | for a generated STEP: the maker's verification, as a `Common.source` | required when `origin` is `generated` | FR-014 |

**Derived, never stored** (FR-016): the fidelity basis of a bought part.

| Basis | When |
| --- | --- |
| `F3-as-bought` | `step` is present |
| `F3-envelope` | only `dimension_source` is present |
| not cleared | neither is present |

The basis qualifies an F3 reading. It isn't a new value of the stage fidelity domain `F0` to `F3` (FR-017).

### Supplier calibration

Source: `contracts/record/manufacturing-capabilities.tsp`, model `calibration`.

| Change | Rule | FR |
| --- | --- | --- |
| `result.samples` leaves `required` | it is required unless `source.kind` is `supplier` | FR-018 |
| a calibration with no `samples` | needs `source.revision`; `source.url` or `source.artifact` and `date` are already required | FR-018 |

**Precedence**, applied by `calibration.select` (research R9), for one characteristic and scope:

1. a measured calibration: any source kind other than `supplier`;
2. a supplier calibration;
3. the shipped guideline.

The winner's basis, `measured`, `supplier` or `guideline`, goes with the figure into every result built on it
(FR-020). A `supplier_typical` fact is still never an allowable (FR-021).

### Approval manifest hash

Source: `contracts/record/decision.tsp`, model `approval`, new optional property `manifest_sha256`
(`Common.sha256`).

| Rule | Finding | FR |
| --- | --- | --- |
| a gate decision whose approval carries `manifest_sha256` has `version` | `record.schema` | FR-028 |
| the hash differs from the sealed manifest of that version | `decision.manifest_mismatch`, error, both hashes | FR-029 |
| no sealed manifest is available | `decision.manifest_unverified`, warning | FR-030 |

A decision without `manifest_sha256` is unchanged (FR-027).

### FreeCAD environment pins

Source: `contracts/provider/manifest.tsp`, model `Manifest`, the `kind: "freecad"` branch of `environment`.

| Field | Meaning | Rule | FR |
| --- | --- | --- | --- |
| `addons` | addons the provider needs | optional; at least one; unique | FR-031, FR-033 |
| `addons[].url` | the addon's repository | `HttpsUrl` | FR-031 |
| `addons[].commit` | the pinned commit | `^[0-9a-f]{40}$` | FR-031 |
| `lock` | the pure-Python dependency lock | optional; `path` and `sha256` both required | FR-032, FR-033 |
| `lock.path` | the lock file inside the provider package | relative; no `..`; no leading `/` | FR-032 |
| `lock.sha256` | the sha256 of exactly the file's bytes | `Provider.Protocol.Sha256`; checked by the environment builder (Phase 4) | FR-032 |

`HttpsUrl` is a new scalar in `Provider.Manifest`, with the pattern of `Records.Common.url`.

### Design-parameter spec

Source: `contracts/record/part.tsp`, model `Part`, new optional property `parameters`: a map from the parameter's
name (`Common.semantic_id`) to a `parameter_spec`. Decision bead `bhn-hdy4`.

| Field | Meaning | Rule | FR |
| --- | --- | --- | --- |
| `description` | what the parameter sets | required; `Common.text` | FR-063 |
| `default` | the value the part is built with | required; a single-value quantity | FR-063, spec A-14 |
| `min`, `max` | the range a user may set | required; single-value quantities | FR-063 |
| `integer` | whether the value must be whole | optional; default `false` | FR-063 |
| `role` | `editable` (the user may change it) or `derived` (the script computes it) | required | FR-063 |

**Checks** (`record/rules/parameters.py`, in `validate()`):

| Check | Finding | FR |
| --- | --- | --- |
| `default`, `min` and `max` share no dimension | `record.unit_dimension_mismatch`; the range check is UNKNOWN | FR-065 |
| the default lies outside `min` to `max` in the canonical unit | `part.parameter_out_of_range`, error, with default and range | FR-064 |
| `min` is above `max` | `part.parameter_range_reversed`, error | FR-064 |
| `integer` is true and a value isn't whole in its stated unit | `part.parameter_not_integer`, error | FR-064 |

No check compares two parameters (FR-067). A part without `parameters` is valid (FR-066).

### Annotation set

Source: `contracts/record/annotations.tsp`, namespace `Records.Annotations` (new, provisional 0.1.0).

| Entity | Fields and meaning | FR |
| --- | --- | --- |
| `AnnotationEdits` | the authored document: `record_version` and `sets`, a map from a subject (a PN or an assembly id) to that subject's edits | FR-034, FR-041 |
| `AnnotationSet` | the derived set for one subject, each entry marked `origin: derived` or `edited` | FR-034, FR-041 |
| `group` | `id`, `kind` (`subassembly`, `sourcing`, `reference`, `construction`), `sourcing` (`make`, `buy` or `existing`, and the purchased-part class of spec 006 for `buy`), `members` (part and occurrence references) | FR-035 |
| `callout` | `target` (a part, or a part's feature of kind `hole`, `thread`, `slot`, `fit` or `sealing_face` by `Common.target`), `label` (part number, name, material and finish) | FR-036 |
| `material` | `body` (a part or a part's component) and `material`, copied from the record | FR-037 |
| `finish` | `target` (a part or a face), and a roughness as a quantity with `x-dimension: length`, or a named process | FR-038 |
| `note` | `scope` (the set or a group) and `text` | FR-038 |
| `weld` | `joint` (an interface or joint id) and its callout text | FR-038 |
| `assembly_step` | `number`, `step` (spec 006's step id), `adds` (occurrences), `fasteners` (occurrences, with the torque from the step) | FR-039 |

**References** resolve by the record's ids: `Common.pn`, `Common.occurrence_ref`, `Common.target`,
`Common.interface_id`, the assembly's joint ids and spec 006's step ids. An id that doesn't resolve gives
`annotations.dangling_reference`, which names the entry and the id (FR-040). A material or torque that differs from
the record gives `annotations.material_mismatch` or `annotations.torque_mismatch` (FR-037). A record without
`annotations.yaml` is valid (FR-042).

## Entities without a contract of their own

### Project-start question

A row of the table in `benchhand_core/record/profile/questions.py`: its number, the prototype's wording, the profile
field it fills, and its applicability rule. The question has no default of its own: the default comes from the
`default` of that field in the product schema (research R12). The approval question is left out (FR-001).
`applicable(product, parts)` is the one applicability function (FR-004):

- the FDM questions apply only when the product plans an FDM process;
- the print-in-place clearance questions apply only while print-in-place is offered.

Applicability isn't a wire shape. The three Phase 3 tools give it a payload contract in block B11.

### Project profile, as recorded

The existing `flow.profile` of `record/product` (`contracts/record/product.tsp:231`), unchanged. Recording it:

| Step | Rule | FR |
| --- | --- | --- |
| answers in | each applicable question answered or accepted, never both, never neither | FR-003 |
| decision | a new `DR-###` id, not existing, well formed; an accepted design decision listing each answer and who gave it | FR-005 |
| write | `product.yaml` edited as text (comments, order, flow style kept; strings quoted), validated, then written with the decision in one `RecordTransaction` | FR-006, FR-007 |
| refusal | a named finding, and no file changed | FR-003, FR-006 |

The check's findings are listed in research R12.

### Record transaction

A store-level unit of several file writes. Before the first write, it keeps each target's earlier bytes, or notes
that the file was absent. If any write fails, it restores every earlier byte and removes every file it created
(FR-006). It is a function of the store, not a wire shape.

### Calibration selection result

The winning calibration, its basis (`measured`, `supplier` or `guideline`), and the figure. A result that cites the
figure states the basis (FR-020). Phase 4 process checks consume it.

## State transitions

There is no stored state machine. The fidelity basis is derived each time it is read. A recorded profile is replaced
as a whole under a new decision (FR-005).
