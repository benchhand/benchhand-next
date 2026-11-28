<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# Analyze: CEL rules pipeline

- **Date**: 2026-11-28
- **Inputs**: `checklists/`, `critique.md` (C1 to C11), `security-review.md` (S1 to S5), `task-review.md` (T1 to
  T11), the cross-spec ledger's 002 items, and spec 011 at `9fee8f37`.
- **Severity rule**: every high and medium finding is fixed in this pass. The low findings are in one bead,
  `bhn-4lww` ("002 low review findings").
- **Analyze step**: `bhn-mol-u57`, left open for the lead's review and the approval gate `bhn-mol-qo1`.

## Findings

| Source | Severity | Disposition |
| --- | --- | --- |
| C1 | High | Fixed in the spec (FR-013, FR-020, FR-039, FR-040, US3, Key Entities, Clarifications) and the plan (B6, M5, conformance item 3, Constitution VI). Also data-model "Rules bundle", quickstart 6, tasks `bhn-c9p`, `bhn-17h`, `bhn-9143` and `bhn-jyf5`, and the new swap `bhn-mol-s83.3` |
| C2 | High | Fixed: FR-036; task `bhn-be0` |
| C3 | Medium | Fixed: FR-027, Assumptions; task `bhn-fam2` (two-variable case) |
| C4 | Medium | Fixed: FR-031 (guard positions, own-path rule, shared case file); tasks `bhn-63b`, `bhn-rzqg` |
| C5 | Medium | Fixed in the graph: `bhn-c9p` has no prerequisite; `bhn-efb0` is off the B8 path; fixture conformance (`bhn-e0w`), shipped-flow cross-check (`bhn-w1cf`) and stand-in removal (`bhn-2mqq`) are separate tasks |
| C6 | Medium | Fixed: FR-044 (002-Q2: condition-and-message pairs, canonical units, dimension check and four outcomes); plan B10; research R17; task `bhn-fale` |
| C7 | Medium | Fixed: FR-050; plan conformance item 8; data-model `RuleLoadReport`; task `bhn-jyf5` |
| C8 | Low | Fixed through T5: `bhn-b52q` runs the built loader on a record copy with a project list |
| C9 | Low | Low bead `bhn-4lww` |
| C10 | Medium | Fixed: FR-051; data-model finding codes; task `bhn-fam2` |
| C11 | Medium | Fixed: FR-030; tasks `bhn-jyf5`, `bhn-2mqq` (both merge cases) |
| S1 | High | Fixed: FR-045, FR-024; data-model judge order; tasks `bhn-4e7v`, `bhn-c9p` |
| S2 | High | Fixed: FR-046; tasks `bhn-17h`, `bhn-4e7v`, `bhn-9143` |
| S3 | High | Fixed: FR-047; research R11; task `bhn-9143`; Phase 3 swap `bhn-mol-s83.4` |
| S4 | Medium | Fixed: FR-048, which defers evaluation cost bounds and states the exposure boundary; tasks `bhn-17h`, `bhn-4e7v`, `bhn-9143` |
| S5 | Medium | Fixed: FR-049; tasks `bhn-2f3`, `bhn-9143`, `bhn-jyf5` |
| T1 | High | Fixed: `bhn-4e7v` (`test_project_untrusted_bundle`, `test_project_cache_hit`, `test_wrong_list`, `test_malformed`) |
| T2 | High | Fixed: `bhn-17h`, `bhn-4e7v`, `bhn-9143` (confinement at both boundaries, same bytes, whole publish, protected files unchanged) |
| T3 | High | Fixed: `bhn-9143`, `bhn-jyf5`, `bhn-2f3` (tool origin, launch, bounds, secrets, escaped explanations); FR-048 settles evaluation exposure |
| T4 | High | Fixed on 002's side: `bhn-9143`, `bhn-jyf5`; `related` edges `bhn-9143` to 009's `bhn-iby0` and `bhn-tkym` with an `external_dependency` note. The 009 bead text is a lead item below |
| T5 | High | Fixed: `bhn-b52q` blocks on all five swaps and the project-list swap, and names its smoke command. Phase 3 gate `bhn-mol-s83.5` waits on the Phase 3 swap. No deferral: scoped approvals are Phase 2 (`docs/design-plan.md`, Steps) |
| T6 | Medium | Fixed: `bhn-be0` waits on `bhn-eosu`, `bhn-fdu` and `bhn-2f3`, not `bhn-6dy`; `bhn-e0w` split into `bhn-e0w` (case sets), `bhn-mol-s83.1` (cel-spec suite) and `bhn-mol-s83.2` (extension proofs) |
| T7 | Medium | Fixed: edges `bhn-rzqg` after `bhn-17h`, `bhn-63b` after `bhn-fam2`, `bhn-wht9` after `bhn-fdu` and `bhn-2f3` |
| T8 | Medium | Fixed on 002's side: `bhn-fale` related to `bhn-zgcd` with its note and a part-contract assertion; `bhn-2mqq` asserts both merge cases. The 005 and 001 bead texts are lead items below |
| T9 | Medium | Fixed: `bhn-efb0` names `related` only; `bhn-9143` notes that `bhn-jg26` is coordination; new swaps `bhn-mol-s83.3` (001 loader) and `bhn-mol-s83.4` (distribution wheel, Phase 3) |
| T10 | Medium | Fixed: enumerated cases in `bhn-qem`, `bhn-63b`, `bhn-4e7v`, `bhn-jyf5`, `bhn-6dy`, `bhn-e0w`, `bhn-2f3`, `bhn-17h`, `bhn-9143`; the FR and SC gaps it lists are covered there |
| T11 | Low | Low bead `bhn-4lww` |
| Ledger 002-M4, 002-M8, 007-M5 | Medium | Fixed: FR-027, Assumptions (records and dependencies) |
| Ledger 002-M9 | Medium | Fixed: FR-030 |
| Ledger 002-M10, 002-Q2 | Medium | Fixed: FR-044 |
| Ledger 002-Q1 | Lead decision | Applied: FR-013, FR-020, FR-039, FR-040 |

Counts: 30 fixed (25 review findings and 5 ledger items), 2 in the low bead, 0 deferred, 0 rejected.

### Decisions taken here

- **Project cache trust (S1).** The host keeps an HMAC-SHA256 of each project bundle it writes, under a per-user
  key outside every project, in benchhand's user state folder. A bundle without a MAC that verifies is
  `untrusted` and is compiled again. benchhand's and a provider's bundles are trusted through their installed
  distributions.
- **Same bytes (S2).** The host reads a project list once and passes the bytes on standard input. The tool
  writes the bundle to a temporary file and renames it into place.
- **Trusted tool (S3).** The tool comes from the installed `benchhand-celcheck` distribution, or from
  benchhand's own source checkout, found from the installed package. The loaded project, the working folder and
  `PATH` are never searched.
- **Bounds (S4).** A source may hold 256 KiB, and a bundle, manifest or descriptor set 4 MiB. JSON and
  expression depth stop at 64. A compile gets 10 s, with 1 MiB of output and 64 KiB of error stream kept.
 The activation bounds are spec 001's
  (`bhn-jg26`). Evaluation cost bounds are deferred until a spec accepts a rule or an activation from a
  less-trusted party.
- **Explanations (S5).** These are authored text that may show values on purpose. Each is bounded to 1 KiB,
  with its control characters escaped.
- **Design-parameter dimensions (C6).** A load-time check over the checked expression refuses a comparison,
  sum or difference of two parameters of different dimensions.

## Checklists

| Checklist | Before (pass / fail) | After (pass / fail) |
| --- | --- | --- |
| `requirements.md` | 16 / 0 | 16 / 0 |
| `api-contract.md` | 5 / 5 | 9 / 1 |
| `cel-semantics.md` | 6 / 4 | 10 / 0 |
| `security.md` | 4 / 6 | 10 / 0 |
| Total | 31 / 15 | 45 / 1 |

The one failing item, api-contract CHK010, is C9. It is deferred within Phase 2 to `bhn-4lww`.

## Coverage

| FR | Tasks |
| --- | --- |
| FR-001, FR-003, FR-004, FR-014 | `bhn-qem` |
| FR-002 | `bhn-eosu`, `bhn-efb0` |
| FR-005 | `bhn-qem`, `bhn-5hf` |
| FR-006, FR-007 | `bhn-5hf`, `bhn-8un` |
| FR-008 | `bhn-8un`, `bhn-mol-s83.2` |
| FR-009, FR-010 | `bhn-nsw`, `bhn-fdu`, `bhn-2f3`, `bhn-wht9` |
| FR-011 | `bhn-c9p` |
| FR-012 | `bhn-c9p`, `bhn-17h` |
| FR-013 | `bhn-c9p`, `bhn-17h`, `bhn-9143` |
| FR-015, FR-016 | `bhn-2tgs`, `bhn-fdu` |
| FR-017, FR-018, FR-019 | `bhn-z86` |
| FR-020 | `bhn-17h` |
| FR-021, FR-032, FR-033 | `bhn-6dy` |
| FR-022 | `bhn-2f3`, `bhn-9143` |
| FR-023, FR-038 | `bhn-2f3`, `bhn-fdu` |
| FR-024, FR-039 | `bhn-4e7v` |
| FR-025 | `bhn-4e7v`, `bhn-jyf5` |
| FR-026 | `bhn-2f3`, `bhn-uhkx` |
| FR-027, FR-028, FR-051 | `bhn-fam2` |
| FR-029, FR-050 | `bhn-jyf5` |
| FR-030 | `bhn-jyf5`, `bhn-2mqq` |
| FR-031 | `bhn-63b`, `bhn-rzqg` |
| FR-034 | `bhn-2mqq` |
| FR-035 | `bhn-e0w` |
| FR-036 | `bhn-be0`, `bhn-w1cf` |
| FR-037 | `bhn-mol-s83.1` |
| FR-040 | `bhn-9143`, `bhn-mol-s83.3` |
| FR-041 | `bhn-9143`, `bhn-17h` |
| FR-042 | `bhn-mol-s83.2` |
| FR-043 | `bhn-qem`, `bhn-c9p` |
| FR-044 | `bhn-fale` |
| FR-045 | `bhn-4e7v`, `bhn-c9p` |
| FR-046, FR-048 | `bhn-17h`, `bhn-4e7v`, `bhn-9143` |
| FR-047 | `bhn-9143`, `bhn-mol-s83.4` |
| FR-049 | `bhn-2f3`, `bhn-9143`, `bhn-jyf5` |

`bhn-kgd1` carries ledger 002-M12. The gates are `bhn-b52q` (Phase 2) and `bhn-mol-s83.5` (Phase 3).

## Task graph

- **New tasks**: `bhn-mol-s83.1`, `bhn-mol-s83.2`, `bhn-mol-s83.3`, `bhn-mol-s83.4` and `bhn-mol-s83.5`, and the
  low bead `bhn-4lww`.
- **Edges removed**: `bhn-be0` to `bhn-6dy`, and `bhn-e0w` to `bhn-jyf5`.
- **Cross-spec waits**: all are `related` edges with an `external_dependency` note. There is no cross-spec
  `blocks` edge.
- **Cycles**: `bd dep cycles` reports none.
- **Graph file**: `tasks.graph.json` is regenerated from the live beads: the 33 children of `bhn-mol-s83` and
  `bhn-4lww`, with every `blocks` and `related` edge. A script compared the file with
  `bd list --parent bhn-mol-s83 --all --json`. Titles, acceptance criteria, labels and the edge set are
  equal: 34 nodes and 109 edges. The same check found that no task is missing from either gate, no task keeps a
  `needs-analyze` label, and no `blocks` edge crosses specs.

## needs-011

1. The profile digest uses `benchhand_core.middleware.digest` (011 B1, its FR-049, `bhn-9rut`): plan B3 and swap
   `bhn-wht9`.
2. FR-050 names the load's inputs by 011's roots (the project folder, `package` and `provider`, its FR-065). The
   calling tool opens them through 011's step interface. The lead should reconcile whether 002's loader
   takes 011's opener, so that the stamp's digest is of the bytes the loader read.
3. FR-046's confined open follows 011 FR-065's procedure for 002's own reads. The lead should reconcile
   whether one opener serves both specs.
4. The finaliser signature, the wire-size bound and the audit job id don't apply, because 002 owns no tool.

## Cross-spec items for the lead

- 009 `bhn-iby0` and `bhn-tkym`: the per-origin bundle destinations (beside the list for benchhand and providers,
  `.benchhand/rules/` for a project), and the tool lookup of FR-047 in place of a generic repository build (T4,
  S3).
- 005 `bhn-e3i7`: add an acceptance assertion for the part record's condition-and-message rules field (T8).
- 001 `bhn-crd`: its merge test adds both FR-030 cases (T8). 001 `bhn-0yrk`: the loader names a project's
  `design/rules/` lists (swap `bhn-mol-s83.3`).
- ADR-0020's open items record 002-Q1 at merge (FR-013), with 002-M12.

## Owner questions

1. **What does a violated design-parameter rule do to the flow?** FR-044 currently gives an error finding with the
   rule's message, and the load goes on, so the author can correct the part. Stopping the load would block
   every flow tool until the part is fixed. Recommendation: keep the load going, and let the flow's gates read
   the finding.
