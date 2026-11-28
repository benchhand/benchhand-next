<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# Analyze: Record validation and evidence

**Date**: 2026-11-28
**Step**: `bhn-mol-zws9`, molecule `bhn-mol-l8eq`, implement step `bhn-mol-opew`
**Inputs**: [spec](spec.md), [plan](plan.md), [data model](data-model.md), [research](research.md), the
[checklists](checklists/), the [critique](critique.md), the [security review](security-review.md), the
[task review](task-review.md), the cross-spec ledger's 007 section, and spec 011 at `9fee8f37`. Specs 005 and 006 were
read at their analyze commits, `601d310d` and `ca40408c`.

The analyze pass fixes every high and medium finding. The four low findings are in one bead, `bhn-otl0.1`, and none
is fixed here (owner severity rule, 2026-11-28).

## Findings

| Source | Severity | Disposition |
| --- | --- | --- |
| C1 | Medium | Fixed: FR-014 (a named stage-output input, built from the loaded flow definition by one shared function), FR-043 (partial records). Tasks `bhn-ko8`, `bhn-b8i`, `bhn-ebea`. Both gates wait on `bhn-ebea`, so the fallback is never accepted as shipped. |
| C2 | Medium | Fixed: FR-044 and the plan's Tools table (titles, descriptions, version selection, each refusal with its next action, the `pending` preflight). The plan's B12 row waits on the library blocks, 011's chain and finaliser and 004's job kinds. Tasks `bhn-dvza`, `bhn-f9nh`, `bhn-w38s`. |
| C3 | Medium | Fixed: FR-003 separates reading a row from accepting it. Data-model adds `record.csv_row_width` and `record.check_skipped`. Task `bhn-2lv`. |
| C4 | Low | Deferred to `bhn-otl0.1` (Phase 2, before `bhn-1q4`). The task already has the oracle behaviour. |
| C5 | Low | Deferred to `bhn-otl0.1` (Phase 2). |
| Critique coverage notes | none given | Fixed: B9 cites 003 FR-015, not FR-016 (plan). FR-036 asks for no checker-code stamp in Phase 2. |
| S1 | Medium | Fixed: FR-045, plan conformance row 8. Named test: `tests/api/test_validation_tools.py` in `bhn-f9nh` compares each tool's report with the files it opened. |
| S2 | High | Fixed: FR-039, FR-034. Named test: `tests/record/evidence/test_verified_read.py` in `bhn-cv54` (hash mismatches, changed read, version mismatch, link, non-regular file). Validate side in `bhn-ms7` (`verification.evidence_not_regular`). |
| S3 | Medium | Fixed: FR-040, FR-004. Named test: `tests/record/test_safe_diagnostics.py` in `bhn-i1k9` (returned, saved and logged output). |
| S4 | Medium | Fixed: FR-041 and the plan's Performance Goals. Named tests: `tests/record/test_work_bounds.py` in `bhn-zbq2`, and `tests/record/evidence/test_assessment_bounds.py` in the new `bhn-mol-opew.2`. |
| S5 | Medium | Fixed: FR-042. Named test: `tests/record/evidence/test_git_observation.py` in `bhn-d1xj`. |
| T1 | High | Fixed: the edge is reversed, so `bhn-o3te` now waits on `bhn-cv54`. `bhn-cv54` names both hash-mismatch cases, and `bhn-o3te` credits only through the verified read. |
| T2 | High | Fixed: `bhn-bnir` waits on `bhn-cc12` and `bhn-ebea`. `bhn-924f` waits on all 31 other tasks. `bhn-f9nh` waits on `bhn-ebea`. The SC-007 all-stage check is in `bhn-bnir`. |
| T3 | Medium | Fixed: `bhn-dgp4`'s example is self-contained. `bhn-vmhn` checks each class's `levels`, `claims`, `trial` and `waivers` against the capture. |
| T4 | Medium | Fixed: `bhn-2lv` (header and width faults, named skips, no coverage or credit, `Common.Finding` fields); `bhn-ydu` (unknown decision on a `waived` row, through both callers). |
| T5 | Medium | Fixed: `bhn-b8i` (missing and unreadable assembly, resolver refusal, unreadable BOM, the build's wording against the shared function); `bhn-cc12` compares with the shared function and leaves the build's test to `model-build`. |
| T6 | Medium | Fixed: `bhn-dvza` (annotations, phase, flag, key, contracts); `bhn-f9nh` (011 FR-069 refusal, audit and stamp on refusals); `bhn-w38s` (preflight threshold, own descriptor, single finalisation). `bhn-f9nh` gains `related` links to `bhn-prte`, `bhn-r4e5`, `bhn-mjd7` and `bhn-ivuq`. |
| T7 | Medium | Fixed: `bhn-i1k9` seeds the secret past the bound and checks logs; `bhn-d1xj` names the resolution rule and tests executable selection and output overrun. |
| T8 | Medium | Fixed: split. `bhn-zbq2` keeps the record and matrix bounds; the new `bhn-mol-opew.2` holds enumeration and hashing. Each limit has a value and a test. |
| T9 | Medium | Fixed: split. The new `bhn-mol-opew.1` is the `record/assembly` contract and ships alone; `bhn-2ip` is the rule and waits on it and on `bhn-1q4`. |
| T10 | Medium | Fixed: the `bhn-2cf` → `bhn-eua` edge is removed. `bhn-cc12` names `bhn-ygtv` as `related` (kept from the lead's edit) and loses the hard-edge instruction. `bhn-vmhn`'s note says that 001's links are consumers. `bhn-i1k9` names `bhn-4upx` as a wait with no local fallback. |
| T11 | Medium | Fixed: `bhn-ko8` → `bhn-b8i` and `bhn-o3te` → `bhn-ydu` are removed. The graph file is regenerated from the live beads (below). |
| T12 | Low | Deferred to `bhn-otl0.1` (Phase 2). The criteria rewritten here for T1 to T8 already name their test files. |
| T13 | Low | Settled text applied as ledger items (rows below). The rest, unchanged ruff limits and a per-change migrate run, is deferred to `bhn-otl0.1`. |
| Ledger 007-M1 | Settled | Fixed: FR-025, plan M1 and conformance row 6. |
| Ledger 007-M2, 007-Q3 | Settled | Fixed: FR-005, FR-031, SC-005, Assumptions, Dependencies, plan, data model, research R6, quickstart. |
| Ledger 008-M4, 007-Q5 | Settled | Fixed: FR-038, plan M4. Task `bhn-a3bm`. |
| Lead 007-Q1, 007-Q2 | Settled | Fixed: FR-035, FR-036, plan Questions. |
| Lead 007-Q4 | Settled | Fixed: FR-028, plan Tools, data model, research R15. |
| Spec 006 at `ca40408c` | Citation | Fixed: FR-017 cites 006 FR-002 (the role resolution order). 006's FR-048 is now the scene file. |
| Checklist items | see below | Each failed item is fixed through the C or S finding it cites, apart from record-evidence CHK008, which follows C4. |

## Checklists

| Checklist | Before | After |
| --- | --- | --- |
| `api-contract.md` | 4 pass, 6 fail | 10 pass |
| `record-evidence.md` | 7 pass, 4 fail | 10 pass, 1 fail (CHK008, deferred to `bhn-otl0.1`, Phase 2) |
| `security.md` | 4 pass, 5 fail | 9 pass |
| Total | 15 pass, 15 fail | 29 pass, 1 fail with a stated deferral |

## Coverage

| FR | Tasks |
| --- | --- |
| FR-001 to FR-003 | `bhn-2lv`; bounds `bhn-zbq2` |
| FR-004 | `bhn-9a1`, `bhn-i1k9` |
| FR-005, FR-031 | `bhn-nbj7` |
| FR-006 to FR-008 | `bhn-ydu` |
| FR-009 | `bhn-nbj7` (the contract). Release packaging, Phase 4, consumes it. |
| FR-010 to FR-012 | `bhn-ms7` |
| FR-013 | `bhn-ms7`, `bhn-d1xj` |
| FR-014 | `bhn-ko8`, `bhn-ebea` |
| FR-015 | `bhn-ko8` |
| FR-016 to FR-018 | `bhn-b8i`; FR-017's role filter `bhn-cc12` |
| FR-019 | `bhn-1q4` |
| FR-020 | `bhn-mol-opew.1`, `bhn-2ip` |
| FR-021 | `bhn-her` |
| FR-022, FR-023 | `bhn-d8i`, `bhn-k8p` |
| FR-024 | `bhn-2cf` |
| FR-025 | `bhn-a3bm`, `bhn-2lv` |
| FR-026 | each rule task's malformed-input criterion; `bhn-9a1`, `bhn-b8i` |
| FR-027 | `bhn-2lv`, `bhn-b8i` (`record.check_skipped`) |
| FR-028 | `bhn-dvza`, `bhn-f9nh`, `bhn-w38s` |
| FR-029 | the migrate criterion of each code task |
| FR-030 | `bhn-bbjt` and each rule task's synthetic fixtures |
| FR-032, FR-033 | `bhn-dgp4`, `bhn-bbjt`, `bhn-vmhn` |
| FR-034 to FR-036 | `bhn-o3te` |
| FR-037 | `bhn-5syv` |
| FR-038 | `bhn-a3bm` |
| FR-039 | `bhn-cv54`, `bhn-o3te`, `bhn-ms7` |
| FR-040 | `bhn-i1k9`, `bhn-ms7` |
| FR-041 | `bhn-zbq2`, `bhn-mol-opew.2` |
| FR-042 | `bhn-d1xj` |
| FR-043 | `bhn-b8i`, `bhn-ko8` |
| FR-044 | `bhn-dvza`, `bhn-f9nh`, `bhn-w38s` |
| FR-045 | `bhn-f9nh` |

The Phase 2 gate `bhn-bnir` waits on the 27 Phase 2 tasks, the two swaps included. The final gate `bhn-924f` waits on
all 31 other tasks. Each gate names its smoke command against a `mktemp -d` copy of the lamp-arm record and of a real
project record.

## Task graph

New tasks: `bhn-mol-opew.1` (T031, the `record/assembly` contract) and `bhn-mol-opew.2` (T032, the assessment
bounds). Low findings: `bhn-otl0.1`, under the spec epic, with `related` links to the 14 tasks it touches.
`bd dep cycles` found no cycle after each batch.

Every cross-spec link is `related`, with an `external_dependency` note. None of the lead-approved `blocks`
exceptions applies to this spec.

**The graph-file check.** `tasks.graph.json` was regenerated from `bd list --parent bhn-mol-opew --all --json`. It
has 20 nodes, one per task this spec created (keys T001 to T032), with live titles, descriptions, acceptance, labels
and metadata, and 128 edges. A script checked that the file's edges equal the live tasks' 128 non-parent
dependencies, that each node's text equals its bead's, and that `bhn-924f` has 31 `blocks` edges. Against the
previous file, 5 edges were removed (the T1, T8 and T11 edges) and 51 were added. The added edges are the gate edges,
the splits, the new `related` links, and the enrollment links that the previous file omitted.

## `needs-011`

Written against spec 011 at `9fee8f37`. The lead reconciles any later change:

- `bhn-w38s`, FR-044: the chain builds one finaliser for each job start, and the body passes it in spec 004's
  `JobStart`. A second `finalise` returns the first call's bytes (011 FR-062). The job passes the chain with its tool's
  own descriptor (011 FR-023).
- `bhn-f9nh`: arguments over 1 MiB or deeper than 64 levels are refused with `chain.validation.arguments_too_large`
  before the body runs (011 FR-069).
- `bhn-f9nh`, FR-045: inputs are reported through the step interface, and the scope table is reported under the
  `package` root (011 FR-051, FR-065).
- The audit job id: no criterion here reads it. `bhn-f9nh` asserts only that each refusal carries the chain's audit
  entry and stamp.

## Notes for the lead

- Spec 006's Dependencies line (at `ca40408c`) still cites its FR-048 for the completeness role filter. Its role
  resolution is FR-002. 006's files were not edited.
- Spec 005's FR-082 says it shares spec 007's safe diagnostic text and quotes no free text. FR-040 here allows one
  bounded quote, FR-004's criteria pair, which US1 already promised. The two agree for 005's rules.
- The limits in FR-041 and the `pending` threshold in FR-044 are estimates set well above the lamp-arm record. They
  are technical calls, recorded in the plan's Performance Goals.

## Owner questions

None. The lead decisions 007-Q1 to 007-Q5 settled every plan question. No finding changes what a user sees beyond
the behaviour the spec already states, and none touches the constitution.
