<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek
SPDX-License-Identifier: MPL-2.0
-->

# Analyze: Record model extensions

**Date**: 2026-11-28 | **Spec**: [spec.md](spec.md) | **Plan**: [plan.md](plan.md) | **Molecule**: `bhn-mol-st6`,
implement step `bhn-mol-t0l`, analyze step `bhn-mol-z3c`

This pass applies the plan review ([critique.md](critique.md), [security-review.md](security-review.md), the four
`checklists/`), the task review ([task-review.md](task-review.md)) and this spec's section of the cross-spec ledger
to the spec, the plan, the data model and the task graph. Every finding is fixed or deferred with its phase. None
is rejected. No checklist item fails. There are no owner questions.

## Decisions taken here

Each is a technical, ownership or wording call, recorded so the lead can review it.

| # | Decision | Why |
| --- | --- | --- |
| D1 | The FDM print settings and cosmetic faces (`bhn-mntz.1`, `bhn-mntz.2`) are a 005 block in Phase 2, **B12**: the record fields and two record rules. They are not a Phase 4 record change that ships with spec 7. | The owner put the fields in 005 and gave their full list, so no consumer is needed to fix the shape. Phase 2 is where the design plan puts record contract additions (`docs/design-plan.md:566`). It matches the owner's annotation-set precedent: Phase 2 publishes the contract and the record rules, and Phase 4 builds the consumers (clarification Q1). The fields extend models that already exist: the FDM `operation`, its `orientation` and `supports`, and `critical_surface`, whose `cosmetic` role the profile already names (`contracts/record/product.tsp:287`). Every change is additive, so a field spec 7 adds later is a minor bump. With spec 7, the record shape would belong to a stage spec, and specs 9 and 36 would have nothing to cite until it is written. |
| D2 | A wrong-dimension unit that validated before is the one stated exception to FR-046. It stays a minor bump, and each versioning entry names it. The Python validator is the authority. The generated Ajv validators treat `x-dimension` as an annotation. | Such a value was already wrong in meaning. No release tag exists yet (research R7). No UI validates record documents in Phase 2, so an Ajv keyword waits for one (FR-060, FR-086). |
| D3 | A bought part's envelope is the `model.py` in its part folder, seen as a file and never run. A STEP counts only with no artifact, or a matching one. | It is the record's existing evidence of envelope geometry, and the core may not run it (constitution III). FR-085 and the data model's decision table. |
| D4 | Measured calibration: `samples` and a source kind other than `supplier`, `estimate`, `calculation` and `guideline`. The later date wins in a tier. A tie of one date is UNKNOWN. | A re-calibration supersedes the earlier one. A same-day tie has no honest winner (FR-022). |
| D5 | Comparison outcomes are `less`, `equal`, `greater`, `overlap` and UNKNOWN. The tolerance is `1e-12 + 1e-12 * abs(value)`, and an overflow is a named UNKNOWN. | Critique C4. The absolute term makes the round trip defined at 0 and for small `deg_C` values (FR-056, SC-011). |
| D6 | The storage question asks spec 003's `storage.sealed_binaries`. `flow.profile.storage_results_in_git` leaves `required`, and neither boolean is written. Removing them waits for a 2.0.0 product contract. | Ledger 003-M4 under ruling 6 (no breaking change before the consumer moves) and ruling 5 (no migrate apply) (FR-087). |
| D7 | Annotation edits carry `id`, `op` (`add`, `replace`, `remove`) and a key per entry kind. | Critique C7 (FR-084). |
| D8 | `RecordTransaction` takes a writer lock and journals earlier bytes under `.benchhand/record-txn/`, recovered at the next open. | Security S2. In-memory rollback can't survive a killed process (FR-081; plan M17 and Complexity Tracking). |
| D9 | Work bounds: the shared reader's file limits (4 MiB, depth 64, 100 aliases, from spec 003 or 007, whichever lands first), 10 000 annotation references, 2 000 part files. | Security S6. The largest record file in `reference/examples` is 13 KB, so the bounds leave three orders of magnitude (FR-083). |
| D10 | New URL fields refuse userinfo (`Common.public_url`, `HttpsUrl`). An existing `Common.url` with userinfo gets a warning, and the published pattern stays. | Security S5 without narrowing a published scalar (FR-082). |
| D11 | The moved model keeps the name `Common.Quantity.quantity`. | It is the `$defs` name `record/common` already publishes, so the alias is a bare `$ref` of the same name (plan M15). Spec 008's `bhn-0jw2` has a note. |
| D12 | Spec 002 adds the field for its condition-and-message rules across parameters (lead decision 002-Q2) to `record/part`. This spec adds `parameters` only, and FR-068 gives canonical values. | The rule shape is the CEL pipeline's (plan M16). |

## Findings and their dispositions

Counts: 53 rows. 47 are fixed, 4 are fixed with a deferred part (C1, S4, security CHK006, T10), 1 is a lead-approved
exception (T4), 1 needs no 005 change (`bhn-b4an.1`), and none are rejected.

No review has a low finding, so there is no `review-low` bead. The critique has 2 high and 6 medium findings (C1 to
C8), the security review 2 high, 4 medium and 0 low (S1 to S6, `low_count: 0`), and the task review 7 high and 5
medium (T1 to T12). Each failed checklist item maps to one of those.

### Plan review: critique

| Source | Disposition |
| --- | --- |
| C1 | Fixed: spec FR-044, FR-046, FR-060, FR-086, SC-009, Edge Cases; plan Contracts. Tasks `bhn-gi0j` (prior-valid fixture and both verdicts), `bhn-o2v1` (versioning entries) and `bhn-qmve` (whole-change check). The Ajv keyword is deferred until a UI validates record documents itself (Phase 5 at the earliest). |
| C2 | Fixed: spec FR-012, FR-013, FR-085, SC-003; data-model decision table; research R8 note; quickstart 4. Task `bhn-uoc5`. |
| C3 | Fixed: spec FR-018, FR-022; data-model Supplier calibration; research R9 note. Tasks `bhn-ajhh` and `bhn-e8he`. |
| C4 | Fixed: spec FR-056, SC-011; data-model Conversion and comparison; research R6 note. Task `bhn-zgcd`. |
| C5 | Fixed: spec FR-010 ("MUST NOT"); B9 was already split into five tasks. The question-text test is in `bhn-zxpb`, and the shipped prose stays with spec 008's `bhn-635k` (related). |
| C6 | Fixed: spec A-10, FR-077, FR-078, Conformance with spec 011; plan B11, conformance row 8. Tasks `bhn-4vsj` (contract and payloads) and `bhn-6bia` (bindings and chain test). Spec 24 registers after both. |
| C7 | Fixed: spec FR-084; data-model Edit identity; research R13 note. Tasks `bhn-f4q6` and `bhn-i1n5`. |
| C8 | Fixed: spec User Story 10, FR-069 to FR-076, SC-016, Clarifications (c); plan B12; data-model FDM print settings and Cosmetic faces; quickstart 11. New tasks `bhn-4lt5` (contract) and `bhn-1hl5` (rules and reader). Decision D1. |

### Plan review: security

| Source | Disposition |
| --- | --- |
| S1 | Fixed: spec FR-030, FR-079; data-model Approval manifest hash; plan B6, M18. Tests are in `bhn-sqtk` (three reader states, `decision.manifest_integrity`, `approval_evidence`) and in `bhn-xwfx` (the real reader's absent and failed cases). Freeze, release and gate-packet use is a requirement on specs 16 and 36 (plan M18, ledger). |
| S2 | Fixed: spec FR-081, SC-017; data-model Record transaction; plan Complexity Tracking. New task `bhn-t442`: overlapping writers, id allocation, a killed process and recovery, an unrecoverable journal, and reader visibility. |
| S3 | Fixed: spec FR-080; data-model Record transaction. Tests are in `bhn-jgir` (write containment, a FIFO and a swapped folder), `bhn-t442` (restore containment) and `bhn-uoc5` (artifact reads). The helper is shared with spec 003's `bhn-kumu`, whichever lands first. |
| S4 | Fixed with a deferred part: spec Out of scope; plan M19; `bhn-5rqz` stays contract only. The install-time checks are deferred to Phase 4, specs 28 and 010, because nothing installs a pin before then. They are added to the ledger with named negative cases. |
| S5 | Fixed: spec FR-082; data-model Limits and safe text. Tests are in `bhn-2mse` and `bhn-5rqz` (userinfo refused), new `bhn-r92c` (a supplier URL with a seeded secret), `bhn-vpfa` (a refusal neither quoted nor persisted), `bhn-lmoa` (no free text in findings) and `bhn-6bia` (seeded secret at the tool boundary). |
| S6 | Fixed: spec FR-083; data-model Limits and safe text. Task `bhn-a6pc` has the named bounds, `record.work_limit`, and reference-count and part-count cases. It relates to `bhn-fn9s` (003) and `bhn-zbq2` (007). |

### Checklist items that failed

Each closes with the finding it cites. The re-marks are in `checklists/`.

| Source | Disposition |
| --- | --- |
| api-contract CHK002 | Fixed with C1. |
| api-contract CHK003 | Fixed with C6. |
| api-contract CHK006 | Fixed with C3. |
| api-contract CHK008 | Fixed with C4. |
| record-evidence CHK002 | Fixed with C2. |
| record-evidence CHK005 | Fixed with C3. |
| record-evidence CHK007 | Fixed with C7. |
| record-evidence CHK009 | Fixed with C5. |
| record-evidence CHK010 | Fixed with C8. |
| security CHK002 | Fixed with S1. |
| security CHK004 | Fixed with S2. |
| security CHK006 | Fixed with S3. Its S4 half is deferred to Phase 4, specs 28 and 010, and the spec now says so (Out of scope). |
| security CHK007 | Fixed with S5. |
| security CHK008 | Fixed with S6. |

### Task review

| Source | Disposition |
| --- | --- |
| T1 | Fixed: `bhn-8kwl` (breaking-check alias rule) is folded into `bhn-6g32` and closed, so the first deliverable has no prerequisite. The round trips moved to `bhn-zgcd`. |
| T2 | Fixed: `bhn-okxu` is the Phase 2 gate and waits on every Phase 2 task, the three swaps included. The new final gate `bhn-bohp` waits on every task. Both name their smoke commands against a `mktemp -d` copy of a real record. |
| T3 | Fixed: `bhn-4vsj` now holds the contract and payloads only. The new `bhn-6bia` holds the bindings and one chain test: success, refusal order, the argument budget before the body, inputs, audit, the outbound path and a seeded secret. Spec 24 is downstream. |
| T4 | `bhn-0hfs`'s three hard edges to spec 006: **lead-approved exception** (ruling 2). Fixed otherwise: `bhn-xwfx` relates to `bhn-4wby` and `bhn-iiwk` in place of the 003 epic. `bhn-0jw2` relates to `bhn-6g32`, with a note. The instructions to add hard links later are gone. `bhn-z9pz` makes transactional use of AP-1's writer a stated prerequisite with a test. |
| T5 | Fixed with C1: the fixture and both verdicts are in the tightening task `bhn-gi0j`, and `bhn-qmve` is the whole-change check against the pre-change base. |
| T6 | Fixed with S2 and S3: `bhn-jgir` is split into the typed save (`bhn-jgir`) and the transaction (`bhn-t442`). |
| T7 | Fixed with S1. |
| T8 | Fixed with C8 (decision D1). |
| T9 | Fixed: new contract task `bhn-7d42` (FR-087). `bhn-zxpb` relates to `bhn-1lo4` and `bhn-635k`, and `test_guide_text.py` is dropped. |
| T10 | Fixed with S4, S5 and S6. S4's install cases are deferred to Phase 4 (specs 28 and 010). |
| T11 | Fixed: the acceptance criteria name exact inputs and outcomes in `bhn-uoc5`, `bhn-ajhh`, `bhn-e8he`, `bhn-gi0j`, `bhn-zgcd`, `bhn-t069`, `bhn-f4q6` and `bhn-i1n5`. The derivation semantics stay in Phase 4. |
| T12 | Fixed: the SC-014 uniqueness scan is in `bhn-6g32`. `bhn-qmve` is the whole-change and generated-fixture check. `just capabilities` is named in `bhn-rdma`, `bhn-e3i7` and `bhn-4vsj`, and the timing command in `bhn-okxu`. `bhn-t65f` is split into contract and reader (`bhn-div5`). |

### Cross-spec ledger, this spec's section

| Source | Disposition |
| --- | --- |
| bhn-mntz.1, bhn-mntz.2 (owner) | Fixed: decision D1, block B12, `bhn-4lt5` and `bhn-1hl5`, related to `bhn-mntz.1`, `bhn-mntz.2`, spec 9 (`bhn-gxdg`) and spec 36 (`bhn-b4an`) as consumers. |
| 005-M1 | Fixed: spec A-10 and FR-077. Spec 007's half was done at `b3fd5e6a`. |
| 005-M6 | Fixed: the `bhn-1fn` row is dropped from the beads table, which says it stays with the Phase 4 import. |
| 005-M14 | Fixed: the FR-025 and SC-001 citations. |
| 001-M12 | Fixed: the IR-166 row names spec 008's guide. |
| 003-M4 | Fixed with T9 (decision D6). |
| 005-M3 | Fixed with T4: `bhn-0jw2` relates to `bhn-6g32`. |
| 010-M6 | Fixed: `EnvironmentLock` is named in the plan and data model, and it was already in `bhn-5rqz`. |
| 006-M3 | Fixed: `warning()` is in `bhn-uoc5`, added by whichever lands first, as before. |
| 006-M4 | Fixed: as before, in `bhn-o2v1` and `bhn-zgcd`. |
| 006-M5 | Fixed: the `blocks` edges from `bhn-0hfs` to `bhn-pjjo` (B1), `bhn-ygtv` (B2) and `bhn-1j9m` (B4) exist, and are now in `tasks.graph.json`. |
| 002-M10 (with 002-Q2) | Fixed: FR-068 gives canonical values, and `bhn-t069` tests them. Decision D12 gives the rule field to spec 002. |
| bhn-b4an.1 (Specs 29 and 36 section) | No 005 change needed: the bed size comes from the existing machine envelope in `record/manufacturing-capabilities` (`envelope`, `contracts/record/manufacturing-capabilities.tsp:183`). The machine profile stays out of scope (spec A-9). |

## Checklist counts

| Checklist | Before | After |
| --- | --- | --- |
| requirements.md | 16 pass, 0 fail | 16 pass, 0 fail |
| api-contract.md | 4 pass, 4 fail | 8 pass, 0 fail |
| record-evidence.md | 5 pass, 5 fail | 10 pass, 0 fail |
| security.md | 3 pass, 5 fail | 8 pass, 0 fail |
| **Total** | **28 pass, 14 fail** | **42 pass, 0 fail** |

security CHK006 passes with its S4 half stated as a Phase 4 handoff to specs 28 and 010.

## Coverage: every FR to a task

The tasks are named by their bead ids. `tasks.graph.json` holds the same tasks under the keys `T001` to `T038`, less `T003`
(`bhn-8kwl`, closed).

| FR | Tasks |
| --- | --- |
| FR-001 | `bhn-zxpb` |
| FR-002, FR-003 | `bhn-vpfa` |
| FR-004 | `bhn-zxpb`, `bhn-vpfa` (refusal order) |
| FR-005 | `bhn-vpfa`, `bhn-t442` (id allocation) |
| FR-006 | `bhn-t442`, `bhn-vpfa` |
| FR-007 | `bhn-jgir`, `bhn-vpfa` |
| FR-008, FR-009 | `bhn-lmoa` |
| FR-010 | `bhn-zxpb` (question text); shipped prose in spec 008's `bhn-635k` |
| FR-011 | `bhn-2mse` |
| FR-012, FR-013 | `bhn-uoc5` |
| FR-014, FR-015 | `bhn-2mse`, `bhn-uoc5` |
| FR-016, FR-017 | `bhn-uoc5` |
| FR-018 | `bhn-ajhh` |
| FR-019 to FR-022 | `bhn-e8he` |
| FR-023, FR-025, FR-026 | `bhn-t65f` |
| FR-024 | `bhn-div5` |
| FR-027, FR-028 | `bhn-x5la` |
| FR-029, FR-030 | `bhn-sqtk`, `bhn-xwfx` |
| FR-031 to FR-033 | `bhn-5rqz` |
| FR-034, FR-038 | `bhn-f4q6` |
| FR-035, FR-036, FR-039, FR-041, FR-042 | `bhn-f4q6`, `bhn-i1n5` |
| FR-037 | `bhn-i1n5` |
| FR-040 | `bhn-i1n5`, `bhn-0hfs` |
| FR-043 | every contract task, and `bhn-qmve` |
| FR-044 | `bhn-6g32`, `bhn-o2v1`, `bhn-qmve` |
| FR-045 | `bhn-qmve` |
| FR-046 | `bhn-qmve`, `bhn-okxu` |
| FR-047 | `bhn-gi0j`, and each rule task's located findings |
| FR-048 | `bhn-zxpb`, `bhn-vpfa`, `bhn-lmoa` |
| FR-049, FR-061 | `bhn-6g32` |
| FR-050, FR-059 | `bhn-6g32`, `bhn-vbm2` |
| FR-051 | `bhn-6g32`, `bhn-vbm2`, `bhn-zgcd` |
| FR-052, FR-054 | `bhn-gi0j` |
| FR-053 | `bhn-o2v1`, `bhn-gi0j` |
| FR-055, FR-056 | `bhn-zgcd` |
| FR-057 | `bhn-6g32`; spec 008's `bhn-0jw2` consumes it |
| FR-058 | `bhn-o2v1` |
| FR-060 | `bhn-gi0j`, `bhn-qmve` |
| FR-062, FR-063 | `bhn-e3i7` |
| FR-064, FR-065, FR-067, FR-068 | `bhn-t069` |
| FR-066 | `bhn-e3i7`, `bhn-t069` |
| FR-069 to FR-072, FR-074 | `bhn-4lt5` |
| FR-073 | `bhn-1hl5` |
| FR-075, FR-076 | `bhn-4lt5`, `bhn-1hl5` |
| FR-077 | `bhn-4vsj`, `bhn-6bia` |
| FR-078 | `bhn-6bia` |
| FR-079 | `bhn-sqtk`, `bhn-xwfx` |
| FR-080 | `bhn-jgir`, `bhn-t442`, `bhn-uoc5` |
| FR-081 | `bhn-t442` |
| FR-082 | `bhn-2mse`, `bhn-5rqz`, `bhn-r92c`, `bhn-vpfa`, `bhn-lmoa`, `bhn-6bia` |
| FR-083 | `bhn-a6pc` |
| FR-084 | `bhn-f4q6`, `bhn-i1n5` |
| FR-085 | `bhn-uoc5` |
| FR-086 | `bhn-gi0j` |
| FR-087 | `bhn-7d42`, `bhn-zxpb`, `bhn-vpfa`, `bhn-lmoa` |

Every SC has a task:

| SC | Tasks |
| --- | --- |
| SC-001, SC-002 | `bhn-zxpb`, `bhn-vpfa`, `bhn-lmoa` |
| SC-003 | `bhn-uoc5` |
| SC-004 | `bhn-e8he` |
| SC-005 | `bhn-t65f`, `bhn-div5` |
| SC-006 | `bhn-sqtk`, `bhn-xwfx` |
| SC-007 | `bhn-5rqz` |
| SC-008 | `bhn-i1n5` |
| SC-009 | `bhn-qmve`, `bhn-okxu` |
| SC-010 | `bhn-6g32`, `bhn-qmve` |
| SC-011 | `bhn-6g32`, `bhn-zgcd` |
| SC-012 | `bhn-gi0j` |
| SC-013 | `bhn-o2v1` |
| SC-014 | `bhn-6g32` |
| SC-015 | `bhn-t069` |
| SC-016 | `bhn-1hl5` |
| SC-017 | `bhn-t442` |

`bhn-rdma` holds spec A-13. The gates are `bhn-okxu` (Phase 2) and `bhn-bohp` (final).

## needs-011

These meet spec 011, which is in its second fix pass. They are written against 011's current FRs, and the lead
reconciles them.

- `bhn-6bia`: the argument budget refuses before the body (011 FR-069).
- `bhn-6bia`: one audit entry per call, best effort (011 FR-043, FR-068, and owner answer 011-S5). The tools are
  `sync`, so the audit job id doesn't apply.
- `bhn-6bia`: each result passes the outbound path once, with spec 008's cut on MCP only (011 FR-063; owner 008-Q3).
- FR-078 and `bhn-6bia`: input reporting through 011 FR-051.
- `bhn-4vsj`: the descriptor shape of 011's B1 (`bhn-py0d`, 011 FR-002).

The finaliser signature doesn't apply: no tool here runs a job.

## Owner questions

None. Every call above is technical, an ownership call or a wording call, and none changes what a user sees beyond
what the owner already decided. D1 places the owner's own FDM request, and its user-visible behaviour (a pose with
supports on a cosmetic face needs a recorded trade-off) is the owner's wording in `bhn-mntz.2`.

## Task graph

- **Live state**: 37 open tasks under `bhn-mol-t0l`, and one closed (`bhn-8kwl`, folded into `bhn-6g32`). There are 152
  dependency edges (122 `blocks`, 30 `related`), counting parent-child links separately.
- **Added**: `bhn-6bia`, `bhn-7d42`, `bhn-r92c`, `bhn-bohp`, `bhn-4lt5`, `bhn-div5`, `bhn-t442` and `bhn-1hl5`.
- **Repurposed**: `bhn-qmve` is now the whole-change check.
- **Split**: `bhn-t65f` into it and `bhn-div5`; `bhn-jgir` into it and `bhn-t442`; `bhn-4vsj` into it and `bhn-6bia`.
- **Cycle check**: `bd dep cycles` after each batch reported no cycles.
- **Graph file check**: `tasks.graph.json` was regenerated from `bd list --parent bhn-mol-t0l --all --json`, using
  open tasks only, with keys kept from the original file and new keys `T031` to `T038`.
  - Each `(from, to, type)` edge, mapped back to ids, was diffed against the live dependencies: 152 against 152, and
    equal.
  - A sorted hash of every node's title, description and acceptance was compared with the live beads: equal.
  - Each task's description, acceptance and notes were compared with the text pushed: no difference.
  - One related edge is held on spec 008's bead, not ours: `bhn-0jw2` to `bhn-6g32`. It is not in this spec's file.
  - The check was repeated at the end of this pass, after the last bead edits (`bhn-gi0j`, `bhn-okxu`), by matching
    each node to its bead by title: 37 nodes against 37 open beads; description, acceptance, notes, labels,
    metadata and priority equal; 152 edges against 152. `bhn-0hfs`'s acceptance had gained a sentence from spec
    006's task review (T1, the resolver identity test), and the file now carries it.
