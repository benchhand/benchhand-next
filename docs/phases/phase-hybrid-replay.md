# Phase hybrid: replay of the test-project record

Status: for the owner's review. Bead `bhn-db47`. Written 2026-11-30 against `main` at `595439d8`. Inputs: the council memo of 2026-11-30 (`.git/agent-scratch/phases-council/MEMO.md`), the owner's decisions on `bhn-db47`, the pinned legacy flow `tests/fixtures/flow/prototype-412b5d9/flow.yaml`, and a throwaway copy of the test project's `hw/` (the gem-harness-anchor record), as read on 2026-11-30. The source was only read. This page gives counts, version labels, decision ids and check kinds, not the record's content. No engine code or contract changed.

## Verdict

- **v36 can't freeze or issue under either model.** Legacy refuses it at the stage check (the stage is `detail`), with the `detail` gate only provisional, the `analysis` gate open, and a failing full check. The hybrid refuses it because v36 failed (assembly access) and only a new candidate can qualify. It also has 2 failed results, 6 unverified results that no decision accepts, and 2 expected runs missing (`process`, `stop-reaction`).
- **v11 to v36 all project to Develop and verify.** v1 to v4 (`layout`) project to Choose a design, and v5 to v10 (`parts`) to Develop and verify. No version is eligible for freeze or issue under either model.
- **All six regressions behave as decided**, each on a synthetic candidate built from v36 on the copy (see [Regression cases](#regression-cases)).
- **The invariant closes a hole that legacy leaves open.** With the stage at `design_freeze` and every staged gate approved, legacy allows a freeze of a version that has no `process` run, because its full check judges only the runs present. The hybrid refuses it.

## How the replay works

`tools/replay/phase_replay` is a Python simulation, run as `PYTHONPATH=tools/replay uv run python -m phase_replay --detail v36`. It copies the record to a fresh temporary folder without the geometry, rasters and raw sweep results, which it never reads, and replays the copy one version at a time, in order.

- **Observe.** It reads each version's runs: every `bundle.*` manifest under `checks/`, `motion/` and `drawings/`, with the results and findings of each check. A failure goes into an append-only ledger, so a version that ever failed stays failed. Each open finding is routed to its activity by code prefix. After 3 attempts in a row, counted on the versions where the same run kind ran, it goes to chat for the owner.
- **Assess.** Per version, it derives:
  - the stage, from the version's own `record/product.yaml`;
  - the phase, from the stage and the commitments, never stored;
  - freeze and issue under the legacy rules;
  - freeze and issue under the hybrid invariant;
  - each commitment's state;
  - the results accepted as not verified;
  - the routed findings.
- **Legacy rules.** These are the prototype's, at `412b5d9`. Freeze runs only at `design_freeze` and needs every staged gate approved, a passing full check over the runs present, and the made parts' outputs. Issue runs only at `release`, with a frozen marker and the release gate approved. A gate's state comes from the decision records, by the version in their title.
- **Hybrid invariant.** Freeze needs all of these, on the exact sealed version:
  - the version never failed;
  - every expected run kind is present;
  - every run is bound to this version's manifest and complete;
  - every result is a pass, or an unknown that an `accepted_not_verified` disposition on this version accepts;
  - every made part's outputs are present.

  Issue needs the same, plus a current freeze commitment on the version, and trial evidence whenever the release claims it.
- **The draft profile.** `tools/replay/phase_replay/hybrid-profile.yaml` holds the phases, the commitments, the expected run kinds and the routes. Loading it refuses a phase map that leaves a legacy stage without exactly one phase.
- **The draft record.** The hybrid's new records are commitments, dispositions, trials and the release purpose. They live in the copy's `hybrid.yaml`. The real record has none, so the replay migrates only what the legacy record supports. The `layout_freeze` approval (DR-024, v4) becomes an approach commitment, marked unconfirmed. The two decisions that accept unproved sweep intervals (DR-023 on v4, DR-036 on v10) become accepted-not-verified items. Nothing becomes a brief commitment: DR-001 is the INTENT route, not the brief (memo, "Rejected from A").

## The replay table

The counts in brackets are the number of refusal reasons. The full reasons for v4, v10 and v36 follow the table.

| Version | Stage | Phase | Legacy freeze | Legacy issue | Hybrid freeze | Hybrid issue | Stale | Accepted, not verified | Findings by route |
|---|---|---|---|---|---|---|---|---|---|
| v1 | layout | Choose a design | refused (6) | refused (3) | refused (4) | refused (5) | none | 0 | none |
| v2 | layout | Choose a design | refused (7) | refused (3) | refused (6) | refused (7) | none | 0 | detail/cad-part-designer ×1, parts/cad-dfm-reviewer ×49, parts/cad-sourcing-researcher ×65 |
| v3 | layout | Choose a design | refused (7) | refused (3) | refused (6) | refused (7) | none | 0 | layout/lead ×1, parts/cad-dfm-reviewer ×44, parts/cad-sourcing-researcher ×51 |
| v4 | layout | Choose a design | refused (6) | refused (3) | refused (4) | refused (5) | none | 1 | chat (owner), after 3 attempts ×89, parts/cad-sourcing-researcher ×6 |
| v5 | parts | Develop and verify | refused (6) | refused (3) | refused (6) | refused (7) | approach: approved on v4 (migrated from DR-024, unconfirmed) · 1 result changed since | 0 | chat (owner), after 3 attempts ×6, chat (owner), after 4 attempts ×68, parts/cad-dfm-reviewer ×19 |
| v6 | parts | Develop and verify | refused (6) | refused (3) | refused (4) | refused (5) | approach: approved on v4 (migrated from DR-024, unconfirmed) · 1 result changed since | 0 | chat (owner), after 5 attempts ×35, parts/cad-dfm-reviewer ×19 |
| v7 | parts | Develop and verify | refused (6) | refused (3) | refused (4) | refused (5) | approach: approved on v4 (migrated from DR-024, unconfirmed) · 1 result changed since | 0 | chat (owner), after 3 attempts ×10, chat (owner), after 6 attempts ×33 |
| v8 | parts | Develop and verify | refused (6) | refused (3) | refused (4) | refused (5) | approach: approved on v4 (migrated from DR-024, unconfirmed) · 1 result changed since | 0 | chat (owner), after 4 attempts ×10, chat (owner), after 7 attempts ×33 |
| v9 | parts | Develop and verify | refused (6) | refused (3) | refused (4) | refused (5) | approach: approved on v4 (migrated from DR-024, unconfirmed) · 1 result changed since | 0 | chat (owner), after 5 attempts ×10, chat (owner), after 8 attempts ×33 |
| v10 | parts | Develop and verify | refused (5) | refused (3) | refused (4) | refused (5) | approach: approved on v4 (migrated from DR-024, unconfirmed) · 1 result changed since | 1 | chat (owner), after 6 attempts ×10, chat (owner), after 9 attempts ×33 |
| v11 | detail | Develop and verify | refused (4) | refused (3) | refused (7) | refused (8) | approach: approved on v4 (migrated from DR-024, unconfirmed) · 1 result changed since | 0 | none |
| v12 | detail | Develop and verify | refused (5) | refused (3) | refused (6) | refused (7) | approach: approved on v4 (migrated from DR-024, unconfirmed) · 1 result changed since | 0 | chat (owner), after 10 attempts ×11, chat (owner), after 7 attempts ×6, detail/cad-part-designer ×16, parts/cad-dfm-reviewer ×85 |
| v13 | detail | Develop and verify | refused (5) | refused (3) | refused (7) | refused (8) | approach: approved on v4 (migrated from DR-024, unconfirmed) · 1 result changed since | 0 | detail/cad-part-designer ×11 |
| v14 | detail | Develop and verify | refused (4) | refused (3) | refused (7) | refused (8) | approach: approved on v4 (migrated from DR-024, unconfirmed) · 1 result changed since | 0 | none |
| v15 | detail | Develop and verify | refused (5) | refused (3) | refused (7) | refused (8) | approach: approved on v4 (migrated from DR-024, unconfirmed) · 1 result changed since | 0 | chat (owner), after 11 attempts ×11, chat (owner), after 3 attempts ×10, chat (owner), after 8 attempts ×6, detail/cad-part-designer ×1, parts/cad-dfm-reviewer ×91 |
| v16 | detail | Develop and verify | refused (5) | refused (3) | refused (5) | refused (6) | approach: approved on v4 (migrated from DR-024, unconfirmed) · 1 result changed since | 0 | chat (owner), after 12 attempts ×8, chat (owner), after 3 attempts ×63, chat (owner), after 9 attempts ×6, parts/cad-dfm-reviewer ×25, parts/cad-sourcing-researcher ×8 |
| v17 | detail | Develop and verify | refused (5) | refused (3) | refused (7) | refused (8) | approach: approved on v4 (migrated from DR-024, unconfirmed) · 1 result changed since | 0 | layout/lead ×1 |
| v18 | detail | Develop and verify | refused (4) | refused (3) | refused (7) | refused (8) | approach: approved on v4 (migrated from DR-024, unconfirmed) · 1 result changed since | 0 | none |
| v19 | detail | Develop and verify | refused (5) | refused (3) | refused (5) | refused (6) | approach: approved on v4 (migrated from DR-024, unconfirmed) · 1 result changed since | 0 | chat (owner), after 10 attempts ×4, chat (owner), after 13 attempts ×8, chat (owner), after 3 attempts ×2, chat (owner), after 4 attempts ×44, parts/cad-dfm-reviewer ×61, parts/cad-sourcing-researcher ×12 |
| v20 | detail | Develop and verify | refused (5) | refused (3) | refused (7) | refused (8) | approach: approved on v4 (migrated from DR-024, unconfirmed) · 1 result changed since | 0 | chat (owner), after 4 attempts ×7, detail/cad-part-designer ×20 |
| v21 | detail | Develop and verify | refused (4) | refused (3) | refused (5) | refused (6) | approach: approved on v4 (migrated from DR-024, unconfirmed) · 1 result changed since | 0 | chat (owner), after 5 attempts ×7, detail/cad-part-designer ×8 |
| v22 | detail | Develop and verify | refused (5) | refused (3) | refused (9) | refused (10) | approach: approved on v4 (migrated from DR-024, unconfirmed) · 1 result changed since | 0 | chat (owner), after 3 attempts ×6, chat (owner), after 6 attempts ×7, detail/cad-part-designer ×1 |
| v23 | detail | Develop and verify | refused (5) | refused (3) | refused (7) | refused (8) | approach: approved on v4 (migrated from DR-024, unconfirmed) · 1 result changed since | 0 | layout/lead ×1 |
| v24 | detail | Develop and verify | refused (5) | refused (3) | refused (6) | refused (7) | approach: approved on v4 (migrated from DR-024, unconfirmed) · 1 result changed since | 0 | chat (owner), after 3 attempts ×1, chat (owner), after 4 attempts ×4, chat (owner), after 7 attempts ×7, detail/cad-part-designer ×7 |
| v25 | detail | Develop and verify | refused (5) | refused (3) | refused (7) | refused (8) | approach: approved on v4 (migrated from DR-024, unconfirmed) · 1 result changed since | 0 | chat (owner), after 4 attempts ×1, chat (owner), after 5 attempts ×4, chat (owner), after 8 attempts ×7, detail/cad-part-designer ×7 |
| v26 | detail | Develop and verify | refused (4) | refused (3) | refused (5) | refused (6) | approach: approved on v4 (migrated from DR-024, unconfirmed) · 1 result changed since | 0 | chat (owner), after 6 attempts ×3, chat (owner), after 9 attempts ×7, detail/cad-part-designer ×8 |
| v27 | detail | Develop and verify | refused (4) | refused (3) | refused (5) | refused (6) | approach: approved on v4 (migrated from DR-024, unconfirmed) · 1 result changed since | 0 | chat (owner), after 10 attempts ×2, chat (owner), after 3 attempts ×4, chat (owner), after 7 attempts ×2 |
| v28 | detail | Develop and verify | refused (4) | refused (3) | refused (6) | refused (7) | approach: approved on v4 (migrated from DR-024, unconfirmed) · 1 result changed since | 0 | none |
| v29 | detail | Develop and verify | refused (4) | refused (3) | refused (5) | refused (6) | approach: approved on v4 (migrated from DR-024, unconfirmed) · 1 result changed since | 0 | chat (owner), after 11 attempts ×2, chat (owner), after 4 attempts ×4, chat (owner), after 8 attempts ×2 |
| v30 | detail | Develop and verify | refused (5) | refused (3) | refused (6) | refused (7) | approach: approved on v4 (migrated from DR-024, unconfirmed) · 1 result changed since | 0 | chat (owner), after 12 attempts ×2, chat (owner), after 5 attempts ×4, chat (owner), after 9 attempts ×2, detail/cad-part-designer ×2, layout/lead ×1 |
| v31 | detail | Develop and verify | refused (4) | refused (3) | refused (5) | refused (6) | approach: approved on v4 (migrated from DR-024, unconfirmed) · 1 result changed since | 0 | chat (owner), after 10 attempts ×2, chat (owner), after 13 attempts ×2, chat (owner), after 6 attempts ×4 |
| v32 | detail | Develop and verify | refused (4) | refused (3) | refused (6) | refused (7) | approach: approved on v4 (migrated from DR-024, unconfirmed) · 1 result changed since | 0 | none |
| v33 | detail | Develop and verify | refused (4) | refused (3) | refused (5) | refused (6) | approach: approved on v4 (migrated from DR-024, unconfirmed) · 1 result changed since | 0 | chat (owner), after 11 attempts ×2, chat (owner), after 14 attempts ×2, chat (owner), after 7 attempts ×4 |
| v34 | detail | Develop and verify | refused (5) | refused (3) | refused (7) | refused (8) | approach: approved on v4 (migrated from DR-024, unconfirmed) · 1 result changed since | 0 | chat (owner), after 12 attempts ×2, chat (owner), after 15 attempts ×2, chat (owner), after 8 attempts ×4 |
| v35 | detail | Develop and verify | refused (4) | refused (3) | refused (6) | refused (7) | approach: approved on v4 (migrated from DR-024, unconfirmed) · 1 result changed since | 0 | none |
| v36 | detail | Develop and verify | refused (4) | refused (3) | refused (5) | refused (6) | approach: approved on v4 (migrated from DR-024, unconfirmed) · 1 result changed since | 0 | chat (owner), after 13 attempts ×2, chat (owner), after 16 attempts ×2, chat (owner), after 9 attempts ×4 |

### Refusal reasons for v4, v10 and v36

#### v4

- **Legacy freeze:** refused (6)
  - stage check: freeze runs only at design_freeze; the stage is layout
  - gate parts is open
  - gate detail is open
  - gate analysis is open
  - full check on the runs present: unknown
  - 11 outputs missing, first drawings/v4/GHA-0001/manifest.json
- **Legacy issue:** refused (3)
  - stage check: release runs only at release; the stage is layout
  - no frozen marker
  - gate release is not approved
- **Hybrid freeze:** refused (4)
  - expected run missing: drawings
  - expected run missing: assembly-access
  - 95 unverified results not accepted
  - 11 outputs missing, first drawings/v4/GHA-0001/manifest.json
- **Hybrid issue:** refused (5)
  - expected run missing: drawings
  - expected run missing: assembly-access
  - 95 unverified results not accepted
  - 11 outputs missing, first drawings/v4/GHA-0001/manifest.json
  - no freeze commitment on v4
- **Commitments:** approach: approved on v4 (migrated from DR-024, unconfirmed)
- **Accepted, not verified:** sweep on v4: accepted, not verified (DR-023); names no requirement
- **Findings:** counted in the table

#### v10

- **Legacy freeze:** refused (5)
  - stage check: freeze runs only at design_freeze; the stage is parts
  - gate detail is open
  - gate analysis is open
  - full check on the runs present: unknown
  - 13 outputs missing, first drawings/v10/GHA-0001/manifest.json
- **Legacy issue:** refused (3)
  - stage check: release runs only at release; the stage is parts
  - no frozen marker
  - gate release is not approved
- **Hybrid freeze:** refused (4)
  - expected run missing: drawings
  - expected run missing: assembly-access
  - 39 unverified results not accepted
  - 13 outputs missing, first drawings/v10/GHA-0001/manifest.json
- **Hybrid issue:** refused (5)
  - expected run missing: drawings
  - expected run missing: assembly-access
  - 39 unverified results not accepted
  - 13 outputs missing, first drawings/v10/GHA-0001/manifest.json
  - no freeze commitment on v10
- **Commitments:** approach: approved on v4 (migrated from DR-024, unconfirmed) · 1 result changed since
- **Accepted, not verified:** sweep on v10: accepted, not verified (DR-036); names no requirement
- **Findings:** counted in the table

#### v36

- **Legacy freeze:** refused (4)
  - stage check: freeze runs only at design_freeze; the stage is detail
  - gate detail is provisional
  - gate analysis is open
  - full check on the runs present: fail
- **Legacy issue:** refused (3)
  - stage check: release runs only at release; the stage is detail
  - no frozen marker
  - gate release is not approved
- **Hybrid freeze:** refused (5)
  - failed on v36 (assembly-access); only a new candidate can qualify
  - expected run missing: process
  - expected run missing: stop-reaction
  - 2 failed results
  - 6 unverified results not accepted
- **Hybrid issue:** refused (6)
  - failed on v36 (assembly-access); only a new candidate can qualify
  - expected run missing: process
  - expected run missing: stop-reaction
  - 2 failed results
  - 6 unverified results not accepted
  - no freeze commitment on v36
- **Commitments:** approach: approved on v4 (migrated from DR-024, unconfirmed) · 1 result changed since
- **Accepted, not verified:** none
- **Findings:** counted in the table

## Regression cases

Each case is a test in `tests/test_phase_replay.py`. It runs on its own copy and builds a synthetic candidate `v37` from v36. Every run is rebound to the new version's manifest, every result is turned into a pass, and the `process` run (from v19) and the `stop-reaction` run (from v10) that v36 lacks are added. Then the case breaks the one thing it's about. `test_a_clean_candidate_may_freeze` checks that the unbroken candidate passes, so no case passes for a reason it doesn't name.

| Case | Edit on the copy | Result |
|---|---|---|
| Missing expected run | the candidate has no `process` run; the stage is `design_freeze`, with `detail` and `analysis` approved | hybrid refuses with exactly "expected run missing: process"; **legacy allows the freeze** |
| Failed, rerun, then waived | the candidate keeps the two failed access results and is observed; then every run is rerun to a pass, the two fails are waived, and it's observed again | refused with exactly "failed on v37 (assembly-access); only a new candidate can qualify"; a new clean candidate `v38` qualifies |
| Changed output | the candidate is frozen at `design_freeze`; then one made part's `.3mf` is regenerated with different bytes | the freeze shows "approved on v37 (DR-904) · 1 result changed since"; the phase falls back from Issue a revision to Develop and verify; issue is refused |
| Trial claimed at release | the candidate is frozen; the release names revision A and claims trial evidence; no trial exists | issue refused with exactly "the release claims trial evidence; no trial of revision A on v37 names a specimen"; a passing trial on revision A, specimen S1, lets it issue |
| Unverified result accepted | the candidate keeps one unknown access result; an `accepted_not_verified` disposition on v36 is tried first, then one on v37 | the v36 disposition doesn't carry over ("1 unverified results not accepted"); the v37 one lets it freeze and lists "REQ-004 …: accepted, not verified (DR-907)" |
| Fail accepted | the candidate keeps one failed access result; a disposition accepts it as not verified | refused with "a failed result can't be accepted: … (DR-908)" and "1 failed results" |

## Findings that surprised me

1. **v36 is not just failing, it's also incomplete** (estimate: rests on the run mapping in the profile). v36 has no `process` run, and no DETAIL version since v19 has one. It also has no `stop-reaction` run, and none ran after v10. Across v1 to v36, freeze finds missing expected runs this often: `process` 23 times, `drawings` 27, `stop-reaction` 27, `assembly-access` 20, `motion` 9 and `cad` 4. The mapping from the prototype's full-check list to bundle kinds is mine (`hybrid-profile.yaml`, `freeze_expects`). If the owner reads `form_check.due` differently, the `process` count changes.
2. **Legacy would freeze an incomplete version.** It judges the full check by the runs present, so a missing run never blocks (regression case 1). This is the strongest evidence for "every expected run is present" in the invariant.
3. **Escalation to chat fires on almost every finding.** At v36 all 8 open findings have run past 3 attempts. The 2 part-path fails have recurred for 16 straight attempts, and the 6 unknowns for 9 to 13. Over the PARTS cycles v5 to v10, most of the process and sourcing unknowns also escalate. With K=3 the owner would get a chat escalation at almost every DETAIL build, so K, or what counts as an attempt, needs the owner's view. One option is to count only versions that changed the finding's subject.
4. **A whole-file basis makes the approach stale on every change.** `interfaces.yaml` changed in 23 of 36 versions, 19 of them after v4, so the migrated approach commitment is stale from v5 on. Showing "changed since" is right, but a re-confirmation for every interface edit would be the old gate fatigue again. The basis needs to name individual interfaces (`IF-…`) and their mating dimensions, not the file.
5. **The decisions that accept unproved intervals name no requirement.** DR-023 and DR-036 accept a version's sweep intervals as a whole. The hybrid's accepted-not-verified disposition is "scoped to one requirement", so these two migrate as items that name no requirement and need re-scoping when confirmed.
6. **The legacy gate state comes from decision titles.** DR-048, DR-053 and DR-055 record provisional DETAIL decisions without a `gate:` block, and every gate decision carries its version only in its title. The replay parses titles. The engine's decision records (ADR-0019) carry both as fields, so this only affects migration.
7. **18 of the 26 DETAIL builds have a failing run, and 3 (v11, v14, v18) have no runs at all.** A separate Verify phase under B's rule R2 would flip phase on most DETAIL builds, as the memo estimated (26).

## Trials

4 of the 9 requirements use the method T (test). The record has no field that says when a trial is due, so the replay requires a trial only when a requirement says so (`verification.trial: freeze` or `issue`, a proposed field) or the release claims trial evidence. If method T were read as "before freeze", v36 would also miss 4 trials, and so would every candidate until Make and test exists, because Make and test runs after Issue. That reading can't be right for the owner's ordering, so the amendment keeps the trigger explicit.

## What this doesn't show

- **Untested.** The real engine: the loader, CEL, the write boundary and gate transitions. The replay reimplements the rules in plain Python to compare the models. It isn't the engine.
- **Untested.** Any record but this one. The tests need the test project and skip without it (`$BENCHHAND_TEST_PROJECT` overrides the path), so CI won't run them.
- **Assumption.** The run-kind mapping, the route table and K=3 are draft data in `hybrid-profile.yaml`.
- **Assumption.** The phase map follows the analysis on `bhn-db47` (`4-phases-challenge.md`, §6): CONCEPT and LAYOUT are Choose a design, and DESIGN FREEZE stays Develop and verify until a current freeze exists.
