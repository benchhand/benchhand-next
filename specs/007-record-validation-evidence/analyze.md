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

The analyze pass fixes every high and medium finding. The five low findings (four from the reviews, one from the
analyze check) are in one bead, `bhn-otl0.1`, and none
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

### Analyze check, pass 2

The GPT-6.2-sol check ([analyze-check.md](analyze-check.md)) read `a0a4430e` and found the pass blocked. Pass 2 fixes
every high and medium finding. The 007-specific rulings come from the lead: job inputs resolve before the start (S1),
and `git` is fixed per session from the host `PATH` (S5).

| Check ID | Severity | Disposition |
| --- | --- | --- |
| S2 / T1 | High | Fixed: FR-039 defines an unstable read on the one open file (`fstat` before and after, and the byte count), so the parse never reopens the path. Data-model's `evidence.read_changed` row now describes the single read. `bhn-cv54` asserts one `open`, and no credit and no digest for each of the four integrity refusals. |
| S1 | Medium | Fixed (lead ruling): FR-044 and FR-045. Before a job starts, the body resolves and reports every file the job will open, reading only the ledger and packet manifests. A packet that doesn't resolve refuses with `evidence.inputs_unresolved`, and no job starts. A file outside the reported set is `evidence.input_unreported`. Data-model and plan conformance row 8 updated. `bhn-w38s` tests the completed job's stamp against the files the job opened. |
| S3 / T7 | Medium | Fixed: FR-040 defines safe comparison text. Each criteria text is masked (paths become `<path>`, URL credentials are dropped, credential-shaped words become `<redacted>`), then cut at 120 characters and escaped. `bhn-i1k9` seeds a secret and a home path inside the quoted span of both texts and checks returned, saved and logged output. Owner question 2. |
| S5 | Medium | Fixed (lead ruling): FR-042 fixes `git` for the session as the path `shutil.which` finds on the host `PATH` at server start. A later `PATH` change, any other candidate, and that path inside the project are refused. Data-model's git row and State updated. `bhn-d1xj` tests a post-start decoy on `PATH` and a candidate outside that source. |
| C1 | Medium | Fixed: FR-014 names the input, `stage_outputs`, and data-model names the functions `stage_outputs(flow)` and `shipped_stage_outputs()`. The quickstart's smoke script passes `shipped_stage_outputs()`; the fallback is tested only in the RV-6 test. `bhn-ebea` and `bhn-bnir` updated. |
| C2 / T6 | Medium | Fixed: `bhn-f9nh` now waits on all of B3 (`bhn-a3bm`, `bhn-i1k9`, `bhn-zbq2`, `bhn-9a1`) and B10 (`bhn-o3te`, `bhn-mol-opew.2`), matching plan B12. `bhn-w38s` reaches them through `bhn-f9nh`. FR-044 gives the digest refusal its next action. `bhn-f9nh` asserts each next action and the 64-level depth limit. `bhn-w38s` asserts one commit for the job and no step or commit on a second `finalise`. |
| T4 / T8 | Medium | Fixed: data-model gives the matrix pointer rule; `bhn-2lv` asserts the pointer per finding. `bhn-mol-opew.2` asserts no credit as well as no digest. |
| Deferrals / T2 | Medium | Fixed: `bhn-bnir`, `bhn-924f` and `bhn-1q4` now wait on `bhn-otl0.1` through `blocks` (the three `related` edges were replaced). Both gates' criteria require it closed. |
| 007-Q3 | Low | Added to `bhn-otl0.1`, with `related` links to `bhn-nbj7` and `bhn-ydu`. |
| Estimates and citations | note | Fixed: FR-041 marks its values as estimates and gives the 5,000 part folders as this spec's own estimate, separate from 006 FR-055's occurrence cap. 006's stale FR-048 citations are under [For other specs](#for-other-specs). |
| Owner calls | note | Listed under [Owner questions](#owner-questions). |
| Re-check of `1c2c5d1e`: S1 byte binding | Medium | Fixed (lead ruling): FR-044 and FR-045. The tool reports paths before the start. The job reads each input once through 011's step-interface opener and stamps the sha256 of the bytes it read, and the credit uses those bytes. 011 needs no change. `bhn-w38s` tests a file changed in place between the start and the read. |
| Re-check of `1c2c5d1e`: S5 | Medium | Fixed (lead ruling): FR-042 ignores a later `PATH` change and refuses any other executable candidate, and it assumes that the `PATH` at server start is trusted. `bhn-d1xj` matches. Owner question 1. |

## Checklists

| Checklist | Before | After |
| --- | --- | --- |
| `api-contract.md` | 4 pass, 6 fail | 10 pass |
| `record-evidence.md` | 7 pass, 4 fail | 10 pass, 1 fail (CHK008, deferred to `bhn-otl0.1`, Phase 2) |
| `security.md` | 4 pass, 5 fail | 9 pass |
| Total | 15 pass, 15 fail | 29 pass, 1 fail with a stated deferral |

Pass 2 re-marked the four items the check sampled as partial or failing: API CHK009 (digest next action) and CHK010
(job inputs), and security CHK004 (one read) and CHK006 (criteria exposure). Each now cites its pass 2 fix. The counts
are unchanged.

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
| FR-045 | `bhn-f9nh`; the job path `bhn-w38s` |

The Phase 2 gate `bhn-bnir` waits on the 27 Phase 2 tasks, the two swaps included, and on the low-findings bead
`bhn-otl0.1` (pass 2). The final gate `bhn-924f` waits on all 31 other tasks and on `bhn-otl0.1`. Each gate names its
smoke command against a `mktemp -d` copy of the lamp-arm record and of a real
project record.

## Task graph

New tasks: `bhn-mol-opew.1` (T031, the `record/assembly` contract) and `bhn-mol-opew.2` (T032, the assessment
bounds). Low findings: `bhn-otl0.1`, under the spec epic, with `related` links to the tasks it touches (13 after
pass 2, which turned three of them into `blocks` edges onto it).
`bd dep cycles` found no cycle after each batch.

Every cross-spec link is `related`, with an `external_dependency` note. None of the lead-approved `blocks`
exceptions applies to this spec.

**The graph-file check.** `tasks.graph.json` was regenerated from `bd list --parent bhn-mol-opew --all --json`. It
has 20 nodes, one per task this spec created (keys T001 to T032), with live titles, descriptions, acceptance, labels
and metadata, and 128 edges. A script checked that the file's edges equal the live tasks' 128 non-parent
dependencies, that each node's text equals its bead's, and that `bhn-924f` has 31 `blocks` edges. Against the
previous file, 5 edges were removed (the T1, T8 and T11 edges) and 51 were added. The added edges are the gate edges,
the splits, the new `related` links, and the enrollment links that the previous file omitted.

**Pass 2.** Nine `blocks` edges were added and none removed: six from `bhn-f9nh` (C2) and three onto `bhn-otl0.1`
(deferrals). `tasks.graph.json` was patched from a fresh `bd list --parent bhn-mol-opew --all --json`. Its 20 nodes
take their bead's live text, and a script checked that its 137 edges equal the live tasks' 137 non-parent
dependencies. It also checked that `bhn-924f` has 32 `blocks` edges (the 31 other tasks and `bhn-otl0.1`) and that
`bhn-bnir` covers every Phase 2 child. `bd dep cycles`: no cycles.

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
- `bhn-w38s`, FR-044 and FR-045 (pass 2, S1): the body reports every input of the job before the start, so the
  per-start finaliser's tool report holds them, and the provenance step stamps them when the job finalises (011
  FR-051, FR-062). If 011 moves when the stamp hashes its inputs, the lead reconciles.

## For other specs

- **006**: its Dependencies line and plan M1 (at `ca40408c`) still cite its FR-048 for the completeness role filter.
  Its role resolution is FR-002, and FR-048 is now the scene file. The change: cite FR-002. 006's files were not
  edited.

## Notes for the lead

- Spec 005's FR-082 says it shares spec 007's safe diagnostic text and quotes no free text. FR-040 here allows one
  quote, FR-004's criteria pair, which US1 already promised, now masked before it is cut (pass 2). The two agree for
  005's rules.
- The limits in FR-041 and the `pending` threshold in FR-044 are estimates set well above the lamp-arm record. FR-041
  now says so, and the Phase 2 gate records validate's measured time.

## Owner questions

The check asks for owner calls before approval on three things a user sees. Each has a recommendation; none is
decided here.

1. **Work bounds and their refusals (FR-041, FR-042).** A matrix over 4 MiB or 10,000 rows, a record YAML document
   over 4 MiB, 64 levels or 1,000 aliases, over 5,000 part folders, or an assessment over 10,000 files or 1 GiB gives
   one `record.too_large` or `evidence.too_large` and no pass. A `git` that is missing, isn't the session's fixed
   executable, hangs past 10 s or writes over 1 MiB gives `evidence.git_unavailable`, and the citation stays
   unmanaged. A later change to `PATH` is ignored, and the `git` fixed at start keeps answering. This assumes that the
   `PATH` at server start is trusted, as the user's shell is. **Recommendation: accept** the values as estimates, and
   the startup `PATH` trust assumption. The Phase 2 gate measures against real records, and
   a limit is a named constant if one must move.
2. **Criteria text in findings (FR-004, FR-040).** The drift finding quotes both criteria texts, with paths shown as
   `<path>`, URL credentials dropped and credential-shaped words shown as `<redacted>`, cut at 120 characters.
   **Recommendation: accept**, since it keeps US1's promise to name both texts. The alternative is to quote nothing
   and name only the requirement id and the row.
3. **The `pending` threshold and the refusal actions (FR-044).** Over 200 packets or 256 MiB, `evidence.assess` runs
   as a job. Each refusal has the next action in data-model's table. On the job path, a cited packet that doesn't
   resolve before the start refuses the call with `evidence.inputs_unresolved`, with no job, where the sync path
   reports it as a finding. **Recommendation: accept.** The refusal follows the lead's S1 ruling: the chain can
   only stamp the inputs that a job reports before it starts.

## Owner decisions

Recorded from the Plannotator Inbox reply `msg_01M8JM09P9ZTKBQ7B5S5PGW0FB`, 2026-11-28. The owner approved this spec for implementation.

- Q1 work bounds and refusals: Owner: accept for now; make the values tuneable and re-verify them later. Applied through the shared tunable-limits registry (spec 009) and the re-verification bead; the owner confirmed the registry design in `msg_01M8KDKC7846J17BX5HXGJJ69C` (ADR-0024), and research R16 lists each limit with its registry name, default and ceiling. Owner: add a future task to revalidate these.
- Q2 masked 120-character criteria excerpts: kept.
- Q3 the `pending` threshold and `evidence.inputs_unresolved`: Owner: accept for now; make the values tuneable and re-verify them later. Applied through the shared tunable-limits registry (spec 009) and the re-verification bead; the owner confirmed the registry design in `msg_01M8KDKC7846J17BX5HXGJJ69C` (ADR-0024), and research R16 lists each limit with its registry name, default and ceiling.
- Approval: approved for implementation.
