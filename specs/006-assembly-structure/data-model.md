<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# Data model: Assembly structure and steps

**Spec**: [spec.md](spec.md) | **Plan**: [plan.md](plan.md) | **Research**: [research.md](research.md)

The record shapes live in TypeSpec under `contracts/record/` (ADR-0017). This file gives their fields in prose,
and [plan.md, Contracts](plan.md#contracts-typespec-under-contracts) gives the files and the bumps. Nothing here
is a second source of a shape.

## Record entities, which have contracts

### Part (`Records.Part`, `contracts/record/part.tsp`), changed in B1

- **`make_buy`** gains `existing` (FR-004). A part with `make_buy: existing`:
  - MUST carry `existing.dimensions`, in #333's form (research R3). It is a known range for each dimension the
    customer's equipment presents. Each range has a `basis` (`measured`, `standard`, `user-declared` or
    `assumed`) and at least one source (`Records.Common.source`). A range is a `Records.Common.quantity` with
    `lower` and `upper`. A one-bound interval is already refused by that shape;
  - MUST NOT carry `supplier`, `procurement`, `manufacture` or `intent`;
  - keeps `PN`, `rev`, `title` and the other required fields, as #333's schema has them for an existing part.
- **`existing`** (new, optional) is allowed only with `make_buy: existing`.
- **`purchased_class`** (new, optional) is one of `fasteners`, `inserts`, `bearings_and_shafts`, `retaining`,
  `springs`, `electrical` or `other` (FR-037). It's allowed only with `make_buy: buy`. If it's absent, the
  resolver reads `other`.

### Assembly occurrence (`Records.Assembly`, `occurrences[]`), changed in B1

- **`role`** (new, optional): `product`, `context`, `tooling` or `kit` (FR-001).
- **`context_group`** (new, optional): `mounting`, `existing`, `neighbours` or `reference` (FR-042). Validate
  refuses it on an occurrence whose role doesn't resolve to `context`.

### Subassembly (`Records.Assembly`, `subassemblies[]`), changed in B1

- **`role`** and **`context_group`** (new, optional), as on an occurrence (FR-001, FR-042).
- **`parent`** (new, optional): the id of the subassembly it nests in (FR-011). An unknown id or a cycle is
  refused by validate with `assembly.subassembly_parent_unknown` or `assembly.subassembly_cycle`.
- **`placement`** (new, optional): a `placement`, applied to every member before the member's own placement
  (FR-012). With nesting, the parents' placements compose from the outermost one in.
- **`final_assembly`** (new, optional, `true` only): this subassembly's occurrences form `[Final assembly]`
  (FR-013). A second one gives `assembly.final_assembly_repeated`.
- Unchanged: `id`, `title`, and `parts` or `occurrences`. Each occurrence stays in exactly one subassembly,
  and a subassembly's own members don't include its children's.

### Assembly step (`Records.Assembly`, `assembly_operation`), changed in B4

- **`kind`** gains `place`, `bench` and `hold`, for 13 kinds (FR-015). The joining kinds stay `press_fit`,
  `heat_set`, `retaining_ring`, `insert`, `fasten` and `join`.
- **`part`** accepts a sub-build id beside `part_ref`, on `place` and the joining kinds only (FR-024). A
  sub-build id matches `^[a-z][a-z0-9_-]*$`.
- **`sub_build`** (new, optional): the unit's key, `^[a-z][a-z0-9_-]*$` (FR-023). It's required on `bench`.
- **`retained_by`** (new, optional, `place` only): either a list of at least one unique step id, or
  `Records.Common.fact_open` (`unknown` with a reason, or `not_applicable` with a reason and an optional
  decision) (FR-017). The schema never requires it (FR-019).
- **`instructions`** (new, optional, every kind): a list of at least one non-blank string (FR-027).
- **`hold` fields** (new), in #334's form:
  - `duration`, a time as `Records.Common.quantity_fact`;
  - `fixture` and `orientation`;
  - an optional `cure` with `time` and `temperature`, each a `quantity_fact`.

  A cure figure counts only as a known fact with a datasheet source (FR-025). `fixture` and `orientation` are
  also allowed on `bench`.
- **Per-kind rules** (schema conditionals):

  | Kind | Requires | Allows besides `id`, `kind`, `part` | Forbids |
  |---|---|---|---|
  | `place` | `into`, `direction`, `acceptance` | `interface`, `path`, `retained_by`, `sub_build`, `tools`, `tool_access`, `predecessors`, `instructions` | `edge_distance`, `engagement`, `torque`, `retention`, `closes`, the hold fields |
  | `bench` | `sub_build` | `fixture`, `orientation`, `instructions` | everything else |
  | `hold` | `duration`, `fixture`, `orientation` | `cure`, `sub_build`, `tools`, `tool_access`, `predecessors`, `instructions` | `into`, `direction`, `path`, `edge_distance`, `retained_by` |
  | the pin's 10 | as today | as today, plus `sub_build` and `instructions` | `retained_by`, the hold fields |

- **Frame**: `direction` and `path` are in the receiving part's model frame (FR-028). The contract's
  description already says so for `path`. B4 adds it to `direction`.

## Rules that the validator states (not schema)

Codes are free strings under the `common/finding` pattern, so none needs a contract bump.

| Code | Severity | When | FR |
|---|---|---|---|
| `assembly.role_conflict` | error | an `existing` part's occurrence resolves to `product` or `kit` | FR-003 |
| `assembly.context_group_without_context` | error | a `context_group` on an occurrence that doesn't resolve to `context` | FR-042 |
| `assembly.category_ambiguous` | error | an occurrence maps to no filter category or to two | FR-051 |
| `assembly.subassembly_parent_unknown`, `assembly.subassembly_cycle` | error | nesting | FR-011 |
| `assembly.final_assembly_repeated` | error | a second subassembly marked `final_assembly` | FR-013 |
| `existing.base`, `existing.sub_build_member` | error | an existing occurrence as a build's base, or as a member of a sub-build | FR-007 |
| `existing.installed` | error | an existing occurrence as the `part` of a joining kind, `close` or `bench` | FR-008 |
| `existing.interface_missing` | error | #333's guard, resolving `@occurrence` through the inventory | FR-009 |
| `assembly.place_unretained` | error | a `place` of a `product` part or of a unit, with no `retained_by` | FR-019 |
| `assembly.retained_by_unknown` | error | a `retained_by` id names no step | FR-018 |
| `assembly.retained_by_not_joining` | error | it names a non-joining step, a step of another build, or an earlier step, or a sub-build step retained after its unit's install | FR-018 |
| `assembly.place_interface_end` | error | a `place` cites an interface whose ends don't include the placed part | FR-016 |
| `assembly.bench_misplaced` | error | two `bench` steps for one sub-build, a `bench` that isn't first, a `bench` whose part the build installs, or whose part isn't `product` | FR-021 |
| `assembly.bench_subassembly_unknown` | error | a `bench`'s `sub_build` names no record subassembly | FR-021 |
| `assembly.sub_build_unfinished`, `_shared`, `_unknown`, `_not_installed`, `assembly.installed_twice`, `assembly.closed_before_install`, `assembly.never_installed` | as #334 | #334's order rules, per build | FR-023, FR-008 |
| `assembly.sub_build_nested` | error | a unit installed into another open sub-build | FR-023 |
| `assembly.sub_build_part_kind` | error | a sub-build id as the `part` of a kind other than `place` or a joining kind | FR-024 |
| `assembly.cure_unsourced`, `assembly.hold_short` | as #334 | #334's hold rules | FR-025 |
| `assembly.direction_frame` | warning | research R14 | FR-028 |

`existing.base`, `existing.sub_build_member`, `assembly.context_group_without_context`,
`assembly.category_ambiguous`, `assembly.place_interface_end`, `assembly.sub_build_nested` and
`assembly.sub_build_part_kind` are new names for rules the spec states without a code. The implementer keeps a
prototype code wherever #333 or #334 has one for the same rule.

## Evidence rows (the obligation contract is unchanged)

| Obligation | Subject | Level, stage | Outcome decided by the record | FR |
|---|---|---|---|---|
| `existing.purchase`, `.route`, `.process`, `.form`, `.manufacture` | `PN` of an existing part | `process_planned`, `parts` | `not_applicable`, the role as reason | FR-005 |
| `assembly.order`, `assembly.access` | each step | as today | none, apart from the next two rows | FR-029 |
| `assembly.access` | a `bench` step | as today | `not_applicable`, "a bench step moves nothing" | FR-021 |
| `assembly.access` | a `hold` step with no `tools` | as today | `not_applicable` | FR-026 |
| `assembly.joint` | each joining step | as today | the joint result (`evidence/joints.py`), whose coverage names the parts its `place` steps hold | FR-020, FR-029 |
| `assembly.joint` | each `place` step | `process_planned`, `detail` | `not_applicable`, naming `retained_by` | FR-020 |
| `cad.product_exports` | `product` | `cad_valid`, `release` | none: a Phase 4 producer decides it | FR-049 |

Fingerprint changes are in [research R8](research.md#r8-fingerprints).

## Migrate rows (`record/migrate/rules.py`), B6

| Id | Document | Changes | Refuses |
|---|---|---|---|
| `assembly-bench-sub-build` | `hw/assembly.yaml` | adds `sub_build` to each `bench` step and to every step of its unit, by the kinds design's membership rule; sets a unit install's `part` to the sub-build id | `migrate.sub_build_nested`, `migrate.sub_build_id_taken` |
| `assembly-place-retained-by` | `hw/assembly.yaml` | `retained_by: <id>` becomes `[<id>]` | nothing |
| `assembly-install-place` | `hw/assembly.yaml` | `kind: install` becomes `kind: place` | nothing; validate reports an unretained unit |

The `fit-limits-mm` row is out of scope (spec, Out of scope).

## In-process entities, which are not wire shapes

- **`ResolvedOccurrence`** (`record/rules/roles.py`): an occurrence's id, PN, resolved role, context group or
  none, sourcing group (`made`, `purchased` or `existing`), purchased-part class or none, filter category,
  product-tree path or none, scene-tree path, and identity (`PN@occurrence`, or the PN for an implicit
  occurrence). It's a frozen dataclass that validate, the evidence generator and the BOM rule all read. Its
  values are the contract's unions, never a second spelling of them.
- **`Build`** (`record/rules/assembly_steps.py`): the main build or one sub-build. It holds its key, its base
  occurrence, its steps in record order, the occurrences installed so far, the closed set and whether its unit
  is installed. It's the per-build state of #334's order module.
- **`OrderReport`**: the producer findings and obligation outcomes of `check_order` (research R6).
- **`SubBuildPlan`** (`record/migrate/sub_builds.py`): the keys and `part` values the
  `assembly-bench-sub-build` row writes, or its refusal.

## State over a step list

A build opens when its `bench` step is read, or at the first step for the main build. It stays open while its
steps are read in record order. It closes when a `place` or joining step installs its sub-build id into an
occurrence outside it. A step's `retained_by` ids are checked against the steps of the same build that come later
and before the unit closes. At the end of the list, #334's end-of-list findings apply to each build
(`assembly.sub_build_not_installed`, `assembly.sub_build_unfinished` and `assembly.never_installed`), with the
meanings that #334's tests fix. The base of a build is never `never_installed`.
