# Phase hybrid: replay of the test-project record

Status: for the owner's review. Bead `bhn-db47`. Written 2026-11-30 against `main` at `595439d8`, and revised the same day after the review of PR #27. Inputs: the council memo of 2026-11-30 (`.git/agent-scratch/phases-council/MEMO.md`), the owner's decisions on `bhn-db47`, the lead's rulings on the review, the pinned legacy flow `tests/fixtures/flow/prototype-412b5d9/flow.yaml` with its check list, and a throwaway copy of the test project's `hw/` (the gem-harness-anchor record), as read on 2026-11-30. The source was only read. This page gives counts, version labels, decision ids and check names, not the record's content. No engine code or contract changed.

## Verdict

- **v36 can't freeze or issue under either model.** Legacy refuses it at the stage check (the stage is `detail`), with the `detail` gate only provisional and the `analysis` gate open. The hybrid refuses it for the same stage order, and also on evidence. v36 failed its access check, which makes it ineligible for good. It has 2 failed and 6 unverified results, and 8 of the checks the pinned list expects are missing.
- **v11 to v36 all project to Develop and verify.** v1 to v4 (`layout`) project to Choose a design, and v5 to v10 (`parts`) to Develop and verify. No version is eligible for freeze or issue under either model.
- **The invariant cases run in CI.** They use a small checked-in synthetic record, `tests/fixtures/replay/hw`, and cover every regression and each review finding (see [Regression cases](#regression-cases)). The real-record assertions run only when `BENCHHAND_TEST_PROJECT` is set.
- **The legacy comparison is evidence eligibility only.** The replay applies the legacy stage check and gate state, and aggregates the runs present. It doesn't replay the legacy guards or the legacy `evidence.check`, so it shows nothing about whether legacy would freeze a version. The first draft's claim that legacy would freeze a version missing a run is withdrawn.

## How the replay works

`tools/replay/phase_replay` is a Python simulation, run as `PYTHONPATH=tools/replay uv run python -m phase_replay --detail v36`. It clones the whole record into a fresh temporary folder. On macOS it uses APFS copy-on-write, so a write to the copy can't reach the source. It then replays the copy one version at a time, in order. The record is the only state: a fresh replay of the same copy gives the same answers.

- **Seals.** Each version's manifest lists the sha256 of its files. Each bundle's manifest lists the sha256 of its own files and the version manifest it is bound to. A bundle is a check, motion or drawing result. The replay verifies every seal it reads. A drawing's sheets and package are part of its seal.
- **Results.** A check bundle without its result reads `missing`. An outcome or status the replay doesn't know, `not_assessed` and `warn` included, reads `unknown`. Neither ever counts as a pass.
- **Expected checks.** The replay evaluates the pinned `checks-by-iteration.celpolicy` with CEL for the version's own facts: its stage and whether it has a moving joint.
  - The own-stage full check is the `full` iteration at the version's stage.
  - A freeze adds the `design_freeze` iteration, with every family stale. Only evidence on the exact version counts, so no earlier sweep, drawing or analysis is current.
  - An issue adds the `release` iteration, except `release.seal`, which is the issue itself.

  The profile says how the record shows each check. A full sweep is a sweep whose options are neither smoke nor changed-only, and whose producer didn't name it smoke. A check the profile doesn't map is a check bundle named by its id.
- **Applicability.** An outcome counts once its obligation is due: the stage its producer declared is at or before the version's stage. A status-only bundle counts when an expected check selects it. A smoke sweep or a render that no check expects is a diagnostic.
- **Failure.** A version failed when one of its own bundles, a replaced one included, has an applicable fail. The record keeps a check's result beside any rerun, so the result is the record of the failure, and no separate write records it.
- **Hybrid freeze.** Freeze needs all of these:
  - the project at `design_freeze` with every staged gate approved (FR-046);
  - the brief and approach commitments current and confirmed;
  - every migrated decision confirmed (ADR-0019, amendment 2026-11-28);
  - the invariant on the exact sealed version: never failed, every expected check present, every bundle bound, sealed and complete, every applicable result a pass or an effective acceptance, and every made part's outputs sealed.

  Issue needs the project at `release`, a current freeze on the version, the invariant with the issue's checks, and trial evidence whenever the release claims it (FR-057). A trial due before issue must be of the revision being issued, whether or not the release claims trial evidence.
- **Commitments.** The four commitments sit on the gates `brief`, `layout_freeze`, `design_freeze` and `release`, and each is an explicit owner act. A commitment counts only under an accepted owner decision whose `commits` scope names its kind, its version and the sha256 of its basis, and whose approval is the project owner's, in chat, with a quote. The owner is named in the hybrid record. So an unrelated accepted decision, an `auto` decision and another person's approval authorize nothing. The provisional `layout_freeze` decision stays automatic: it isn't a commitment. Profile loading refuses a profile that drops one, moves one or delegates its gate. The replay refuses a record whose `policy.yaml` sets a commitment gate to `auto`. At `variant`, which is agent-owned, the agent recommends a variant with its reason in chat. The brief binds each requirement and its verification plan as named items. The approach binds the chosen variant as `variant:chosen`, read from the version's concept selection (its chosen candidate and decision), each candidate's preference scores, and each interface. No candidate's scores change in the test project's record, so the scores add no stale items there. Both are judged on every version since the commitment, so a change on any of them invalidates it, and restoring the bytes later doesn't undo that. A freeze or issue binds the sealed bytes of its version and its evidence. A change the replay observes is written to the hybrid record as an invalidation, so restoring the bytes doesn't undo it either. Only a new commitment, an explicit re-confirmation, makes the kind current again.
- **Acceptances.** An `accepted_not_verified` disposition names one bundle and one obligation in it. It counts only when its decision is an accepted decision in the record whose `accepts` scope names the same requirement, obligation, version and bundle, and the identity of the current result, and only while that row reads unknown. The identity is the sha256 of the result bundle's manifest. It clears that row alone: the same obligation in another bundle stays unverified. A disposition that names a pass or a fail is refused, and the view never shows either as accepted.
- **Findings and attempts.** A finding goes to its activity by code prefix, and to chat for the owner after K attempts in a row. An attempt counts only when the inputs the finding depends on changed since the last one. For an assembly operation, those are the operation's own parameters, the parts it places and receives, and its run's dependencies other than the whole-version manifest. A rerun on unchanged inputs isn't an attempt. K is 3, and a project can set it in its hybrid record (ADR-0024).
- **Migration.** Without a recorded approach, the `layout_freeze` approval DR-024 on v4 becomes an unconfirmed approach. DR-023 (v4) and DR-036 (v10) accept a version's unproved sweep intervals and name no requirement. They import as unscoped acceptances that need confirmation. They count for no result, and they block freeze and issue until confirmed. Nothing becomes a brief commitment: DR-001 is the INTENT route.

## The replay table

A count in brackets is the number of refusal reasons. "Hybrid evidence" is the invariant on the version's own-stage full check. "Failed" names the checks that make the version ineligible for good. The full reasons for v4, v10 and v36 follow the table.

| Version | Stage | Phase | Legacy freeze | Legacy issue | Hybrid evidence | Hybrid freeze | Hybrid issue | Failed | Not current | Accepted, not verified | Needs confirmation | Findings to owner / agent |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| v1 | layout | Choose a design | refused (5) | refused (3) | refused (1) | refused (8) | refused (5) | no | none | 0 | 0 | 0 / 0 |
| v2 | layout | Choose a design | refused (6) | refused (3) | refused (2) | refused (9) | refused (6) | no | none | 0 | 0 | 0 / 115 |
| v3 | layout | Choose a design | refused (6) | refused (3) | refused (3) | refused (10) | refused (7) | motion | none | 0 | 0 | 0 / 96 |
| v4 | layout | Choose a design | refused (5) | refused (3) | refused (1) | refused (8) | refused (6) | no | approach: approved on v4 (migrated from DR-024, unconfirmed) | 0 | 1 | 89 / 6 |
| v5 | parts | Develop and verify | refused (5) | refused (3) | refused (2) | refused (9) | refused (7) | no | approach: approved on v4 (migrated from DR-024, unconfirmed) · 5 items changed since | 0 | 1 | 74 / 19 |
| v6 | parts | Develop and verify | refused (5) | refused (3) | refused (1) | refused (8) | refused (6) | no | approach: approved on v4 (migrated from DR-024, unconfirmed) · 6 items changed since | 0 | 1 | 35 / 19 |
| v7 | parts | Develop and verify | refused (5) | refused (3) | refused (1) | refused (8) | refused (6) | no | approach: approved on v4 (migrated from DR-024, unconfirmed) · 8 items changed since | 0 | 1 | 43 / 0 |
| v8 | parts | Develop and verify | refused (5) | refused (3) | refused (1) | refused (8) | refused (6) | no | approach: approved on v4 (migrated from DR-024, unconfirmed) · 8 items changed since | 0 | 1 | 43 / 0 |
| v9 | parts | Develop and verify | refused (5) | refused (3) | refused (1) | refused (8) | refused (6) | no | approach: approved on v4 (migrated from DR-024, unconfirmed) · 8 items changed since | 0 | 1 | 43 / 0 |
| v10 | parts | Develop and verify | refused (4) | refused (3) | refused (1) | refused (8) | refused (7) | no | approach: approved on v4 (migrated from DR-024, unconfirmed) · 8 items changed since | 0 | 2 | 43 / 0 |
| v11 | detail | Develop and verify | refused (3) | refused (3) | refused (1) | refused (8) | refused (7) | no | approach: approved on v4 (migrated from DR-024, unconfirmed) · 8 items changed since | 0 | 2 | 0 / 0 |
| v12 | detail | Develop and verify | refused (4) | refused (3) | refused (4) | refused (11) | refused (10) | assembly-access | approach: approved on v4 (migrated from DR-024, unconfirmed) · 10 items changed since | 0 | 2 | 17 / 101 |
| v13 | detail | Develop and verify | refused (4) | refused (3) | refused (4) | refused (11) | refused (10) | assembly-access | approach: approved on v4 (migrated from DR-024, unconfirmed) · 10 items changed since | 0 | 2 | 0 / 11 |
| v14 | detail | Develop and verify | refused (3) | refused (3) | refused (1) | refused (8) | refused (7) | no | approach: approved on v4 (migrated from DR-024, unconfirmed) · 10 items changed since | 0 | 2 | 0 / 0 |
| v15 | detail | Develop and verify | refused (4) | refused (3) | refused (4) | refused (11) | refused (10) | assembly-access | approach: approved on v4 (migrated from DR-024, unconfirmed) · 11 items changed since | 0 | 2 | 28 / 91 |
| v16 | detail | Develop and verify | refused (4) | refused (3) | refused (2) | refused (9) | refused (8) | no | approach: approved on v4 (migrated from DR-024, unconfirmed) · 11 items changed since | 0 | 2 | 77 / 33 |
| v17 | detail | Develop and verify | refused (4) | refused (3) | refused (1) | refused (8) | refused (7) | no | approach: approved on v4 (migrated from DR-024, unconfirmed) · 11 items changed since | 0 | 2 | 0 / 1 |
| v18 | detail | Develop and verify | refused (3) | refused (3) | refused (1) | refused (8) | refused (7) | no | approach: approved on v4 (migrated from DR-024, unconfirmed) · 11 items changed since | 0 | 2 | 0 / 0 |
| v19 | detail | Develop and verify | refused (4) | refused (3) | refused (2) | refused (9) | refused (8) | no | approach: approved on v4 (migrated from DR-024, unconfirmed) · 11 items changed since | 0 | 2 | 58 / 73 |
| v20 | detail | Develop and verify | refused (4) | refused (3) | refused (4) | refused (11) | refused (10) | assembly-access | approach: approved on v4 (migrated from DR-024, unconfirmed) · 11 items changed since | 0 | 2 | 7 / 20 |
| v21 | detail | Develop and verify | refused (4) | refused (3) | refused (4) | refused (11) | refused (10) | assembly-access | approach: approved on v4 (migrated from DR-024, unconfirmed) · 11 items changed since | 0 | 2 | 7 / 8 |
| v22 | detail | Develop and verify | refused (4) | refused (3) | refused (4) | refused (11) | refused (10) | assembly-access | approach: approved on v4 (migrated from DR-024, unconfirmed) · 11 items changed since | 0 | 2 | 7 / 7 |
| v23 | detail | Develop and verify | refused (4) | refused (3) | refused (3) | refused (10) | refused (9) | motion | approach: approved on v4 (migrated from DR-024, unconfirmed) · 11 items changed since | 0 | 2 | 0 / 1 |
| v24 | detail | Develop and verify | refused (4) | refused (3) | refused (4) | refused (11) | refused (10) | assembly-access | approach: approved on v4 (migrated from DR-024, unconfirmed) · 11 items changed since | 0 | 2 | 8 / 11 |
| v25 | detail | Develop and verify | refused (4) | refused (3) | refused (4) | refused (11) | refused (10) | assembly-access | approach: approved on v4 (migrated from DR-024, unconfirmed) · 11 items changed since | 0 | 2 | 8 / 11 |
| v26 | detail | Develop and verify | refused (4) | refused (3) | refused (4) | refused (11) | refused (10) | assembly-access | approach: approved on v4 (migrated from DR-024, unconfirmed) · 11 items changed since | 0 | 2 | 7 / 11 |
| v27 | detail | Develop and verify | refused (4) | refused (3) | refused (4) | refused (11) | refused (10) | assembly-access | approach: approved on v4 (migrated from DR-024, unconfirmed) · 11 items changed since | 0 | 2 | 4 / 4 |
| v28 | detail | Develop and verify | refused (3) | refused (3) | refused (1) | refused (8) | refused (7) | no | approach: approved on v4 (migrated from DR-024, unconfirmed) · 11 items changed since | 0 | 2 | 0 / 0 |
| v29 | detail | Develop and verify | refused (4) | refused (3) | refused (4) | refused (11) | refused (10) | assembly-access | approach: approved on v4 (migrated from DR-024, unconfirmed) · 11 items changed since | 0 | 2 | 8 / 0 |
| v30 | detail | Develop and verify | refused (4) | refused (3) | refused (4) | refused (11) | refused (10) | assembly-access, motion | approach: approved on v4 (migrated from DR-024, unconfirmed) · 11 items changed since | 0 | 2 | 8 / 3 |
| v31 | detail | Develop and verify | refused (4) | refused (3) | refused (4) | refused (11) | refused (10) | assembly-access | approach: approved on v4 (migrated from DR-024, unconfirmed) · 11 items changed since | 0 | 2 | 8 / 0 |
| v32 | detail | Develop and verify | refused (3) | refused (3) | refused (1) | refused (8) | refused (7) | no | approach: approved on v4 (migrated from DR-024, unconfirmed) · 11 items changed since | 0 | 2 | 0 / 0 |
| v33 | detail | Develop and verify | refused (4) | refused (3) | refused (4) | refused (11) | refused (10) | assembly-access | approach: approved on v4 (migrated from DR-024, unconfirmed) · 11 items changed since | 0 | 2 | 8 / 0 |
| v34 | detail | Develop and verify | refused (4) | refused (3) | refused (4) | refused (11) | refused (10) | assembly-access | approach: approved on v4 (migrated from DR-024, unconfirmed) · 11 items changed since | 0 | 2 | 8 / 0 |
| v35 | detail | Develop and verify | refused (3) | refused (3) | refused (1) | refused (8) | refused (7) | no | approach: approved on v4 (migrated from DR-024, unconfirmed) · 11 items changed since | 0 | 2 | 0 / 0 |
| v36 | detail | Develop and verify | refused (4) | refused (3) | refused (4) | refused (11) | refused (10) | assembly-access | approach: approved on v4 (migrated from DR-024, unconfirmed) · 11 items changed since | 0 | 2 | 8 / 0 |

### Refusal reasons for v4, v10 and v36

#### v4

- **Legacy freeze (stage, gates, runs present):** refused (5)
  - stage check: freeze runs only at design_freeze; the stage is layout
  - gate parts is open
  - gate detail is open
  - gate analysis is open
  - runs present: unknown
- **Legacy issue:** refused (3)
  - stage check: release runs only at release; the stage is layout
  - no frozen marker
  - gate release is not approved
- **Hybrid evidence (own-stage full check):** refused (1)
  - expected checks missing: validate, static.all_pairs, bom.reconcile, fits.stackup, evidence.check, recheck.stamp
- **Hybrid freeze:** refused (8)
  - stage check: freeze runs only at design_freeze; the stage is layout
  - gate parts is open
  - gate detail is open
  - gate analysis is open
  - no brief commitment
  - not current: approach: approved on v4 (migrated from DR-024, unconfirmed)
  - sweep on v4: unscoped acceptance (DR-023), needs confirmation
  - expected checks missing: validate, static.all_pairs, bom.reconcile, fits.stackup, evidence.check, recheck.stamp, drawings.all
- **Hybrid issue:** refused (6)
  - stage check: release runs only at release; the stage is layout
  - no freeze commitment on v4
  - no brief commitment
  - not current: approach: approved on v4 (migrated from DR-024, unconfirmed)
  - sweep on v4: unscoped acceptance (DR-023), needs confirmation
  - expected checks missing: validate, static.all_pairs, bom.reconcile, fits.stackup, evidence.check, recheck.stamp, drawings.all, build_guide
- **Commitments:** approach: approved on v4 (migrated from DR-024, unconfirmed)
- **Accepted, not verified:** none
- **Findings by route:** chat (owner), after 3 attempts ×89, parts/cad-sourcing-researcher ×6

#### v10

- **Legacy freeze (stage, gates, runs present):** refused (4)
  - stage check: freeze runs only at design_freeze; the stage is parts
  - gate detail is open
  - gate analysis is open
  - runs present: unknown
- **Legacy issue:** refused (3)
  - stage check: release runs only at release; the stage is parts
  - no frozen marker
  - gate release is not approved
- **Hybrid evidence (own-stage full check):** refused (1)
  - expected checks missing: validate, static.all_pairs, bom.reconcile, fits.stackup, sourcing.selection, evidence.check, recheck.stamp
- **Hybrid freeze:** refused (8)
  - stage check: freeze runs only at design_freeze; the stage is parts
  - gate detail is open
  - gate analysis is open
  - no brief commitment
  - not current: approach: approved on v4 (migrated from DR-024, unconfirmed) · 8 items changed since
  - sweep on v4: unscoped acceptance (DR-023), needs confirmation
  - sweep on v10: unscoped acceptance (DR-036), needs confirmation
  - expected checks missing: validate, static.all_pairs, bom.reconcile, fits.stackup, sourcing.selection, evidence.check, recheck.stamp, drawings.all
- **Hybrid issue:** refused (7)
  - stage check: release runs only at release; the stage is parts
  - no freeze commitment on v10
  - no brief commitment
  - not current: approach: approved on v4 (migrated from DR-024, unconfirmed) · 8 items changed since
  - sweep on v4: unscoped acceptance (DR-023), needs confirmation
  - sweep on v10: unscoped acceptance (DR-036), needs confirmation
  - expected checks missing: validate, static.all_pairs, bom.reconcile, fits.stackup, sourcing.selection, evidence.check, recheck.stamp, drawings.all, build_guide
- **Commitments:** approach: approved on v4 (migrated from DR-024, unconfirmed) · 8 items changed since
- **Accepted, not verified:** none
- **Findings by route:** chat (owner), after 6 attempts ×10, chat (owner), after 9 attempts ×33

#### v36

- **Legacy freeze (stage, gates, runs present):** refused (4)
  - stage check: freeze runs only at design_freeze; the stage is detail
  - gate detail is provisional
  - gate analysis is open
  - runs present: fail
- **Legacy issue:** refused (3)
  - stage check: release runs only at release; the stage is detail
  - no frozen marker
  - gate release is not approved
- **Hybrid evidence (own-stage full check):** refused (4)
  - failed on v36 (assembly-access); only a new candidate can qualify
  - expected checks missing: validate, static.all_pairs, form_check.due, motion.default_render, bom.reconcile, fits.stackup, evidence.check, recheck.stamp
  - 2 failed results
  - 6 unverified results not accepted
- **Hybrid freeze:** refused (11)
  - stage check: freeze runs only at design_freeze; the stage is detail
  - gate detail is provisional
  - gate analysis is open
  - no brief commitment
  - not current: approach: approved on v4 (migrated from DR-024, unconfirmed) · 11 items changed since
  - sweep on v4: unscoped acceptance (DR-023), needs confirmation
  - sweep on v10: unscoped acceptance (DR-036), needs confirmation
  - failed on v36 (assembly-access); only a new candidate can qualify
  - expected checks missing: validate, static.all_pairs, form_check.due, motion.default_render, bom.reconcile, fits.stackup, evidence.check, recheck.stamp, fea.stale_cases
  - 2 failed results
  - 6 unverified results not accepted
- **Hybrid issue:** refused (10)
  - stage check: release runs only at release; the stage is detail
  - no freeze commitment on v36
  - no brief commitment
  - not current: approach: approved on v4 (migrated from DR-024, unconfirmed) · 11 items changed since
  - sweep on v4: unscoped acceptance (DR-023), needs confirmation
  - sweep on v10: unscoped acceptance (DR-036), needs confirmation
  - failed on v36 (assembly-access); only a new candidate can qualify
  - expected checks missing: validate, static.all_pairs, form_check.due, motion.default_render, bom.reconcile, fits.stackup, evidence.check, recheck.stamp, fea.stale_cases, build_guide
  - 2 failed results
  - 6 unverified results not accepted
- **Commitments:** approach: approved on v4 (migrated from DR-024, unconfirmed) · 11 items changed since
- **Accepted, not verified:** none
- **Findings by route:** chat (owner), after 10 attempts ×2, chat (owner), after 6 attempts ×4, chat (owner), after 9 attempts ×2

## Regression cases

Each case is a test in `tests/test_phase_replay.py` on a copy of the synthetic record. Its v2 passes every check that a freeze and an issue expect. `test_a_clean_candidate_at_design_freeze_freezes_then_issues` checks the unbroken path end to end, so no case passes for a reason it doesn't name. Every edit reseals the way a producer would, except the changed-drawing case, where the unsealed change is the point.

| Case | Edit on the copy | Result |
|---|---|---|
| Transition order | the project is at `detail` | freeze and issue refused at the stage check; the commit is refused |
| Missing result | the access check's `result.json` is removed, and the bundle resealed | "result missing" and 1 unverified result |
| Wrong binding | the process check is bound to v1's manifest | "bound to another version", alone |
| Changed drawing | a drawing sheet changes without a reseal | "seal broken: sheet-1.pdf changed", alone |
| `not_assessed`, unknown status | an outcome reads `not_assessed`; a sweep's status reads `warn` | 1 unverified result each |
| Smoke for full sweep | the full sweep's options become smoke or changed-only, or its case is named smoke | "expected checks missing: sweep.full", alone |
| Failed, rerun, waived | the access check fails; a rerun passes and replaces it; the fail is waived | refused as failed in a fresh replay and in one under a changed profile; a new candidate v3 qualifies |
| Fail outside the version's scope | the failing obligation is due at `release` | not failed; the paired case, due at `detail`, is |
| Changed output | after the freeze, one of `part.3mf`, `part.stl`, `manufacturing.json`, a drawing sheet or the sweep result changes | the freeze reads "1 item changed since", and issue is refused; it stays stale once the bytes are restored, until the freeze is committed again |
| Interface restored | the approach is on v1; v3 changes IF-002, and v4 restores it | stale on v3 and v4, with only `interface:IF-002` changed, until the approach is committed on v4 |
| New interface | v3 adds IF-003 | the approach stays current |
| Alternative's score | v3 changes the score of the candidate that wasn't chosen | the approach is stale with only `scores:slide` changed |
| Chosen variant | v3 changes only the selection's chosen candidate | the approach is stale with only `variant:chosen` changed |
| Unrelated decision | the freeze cites the brief's accepted decision, or a decision scoped to a freeze on v1; the hybrid record lists a freeze under the brief's decision | the commit is refused, naming the scope; the listed freeze reads unconfirmed |
| Not the owner's approval | the freeze decision matches in every field but one: channel `auto`, approved by the cad-flow lead, or a wrong basis | the commit is refused, naming the channel, the approver or the scope |
| Commitment delegated | the profile drops one of `brief`, `layout_freeze`, `design_freeze` or `release` from `asks_user`, drops the brief commitment, or moves the approach to `variant` | the profile is refused, naming the gate or the commitments |
| Commitment set to `auto` | the record's `policy.yaml` sets one of the four commitment gates to `auto` | the replay refuses the policy, naming the gate; under `default: auto` all four stay at `ask` |
| Migrated approval | only the brief is committed; DR-002 is a `layout_freeze` approval | freeze refused, naming the unconfirmed approach, until the approach is committed |
| Scoped acceptance | an unknown result, accepted by DR-020 on its requirement, obligation, version, bundle and result | freeze allowed; listed as accepted, not verified |
| Two rows, one obligation | the access and process checks both report the same obligation as unknown, and DR-020 accepts the access row | 1 unverified result remains; 1 row listed as accepted |
| Pass accepted | DR-020 accepts a row that reads pass | refused: "only an unknown result can be accepted"; nothing listed |
| Acceptance out of scope | the same acceptance, varied in one field: another version, another requirement, another result, another bundle, or no decision file | refused each time; nothing listed as accepted |
| Fail accepted | a failed result with the same acceptance | refused, naming the refused acceptance; nothing listed |
| Trial claimed at release | no trial; a trial of revision B; no specimen; a failed trial | issue refused; a passing trial of revision A on specimen S1 lets it issue |
| Trial due by the sealed requirements | the sealed requirements make a trial due before freeze; the trial has no specimen, or no revision | freeze refused; a trial naming both lets it freeze |
| Trial due before issue | the sealed requirements make a trial due before issue; the release issues revision A and claims no trial evidence; the trial is of revision B | issue refused; a trial of revision A lets it issue |
| Rerun on unchanged inputs | the same unknown finding on v2, v3 and v4; only v4 changes the part | 1, 1, then 2 attempts; with the project's K of 2 it goes to chat on v4 |

## Findings

1. **v36 misses 8 checks, not the 2 the first draft claimed.** The first draft required `stop-reaction`. The pinned list selects analysis cases only at `analysis` (`fea.all_cases`), or for a freeze (`fea.stale_cases`), so it isn't due at v36's own stage. That claim is withdrawn. At its stage, v36 misses `form_check.due` (the process check), `motion.default_render` and 6 checks that the prototype runs as commands and never seals in the record:
   - `validate`;
   - `static.all_pairs`;
   - `bom.reconcile`;
   - `fits.stackup`;
   - `evidence.check`;
   - `recheck.stamp`.

   The 6 are missing on all 36 versions. So the hybrid engine needs every check the list selects to publish a sealed result, which the contract delta adds.
2. **18 versions failed for good.** v12, v13, v15, v20 to v22, v24 to v27, v29 to v31, v33, v34 and v36 failed their access check. v3, v23 and v30 failed a full sweep. Each is ineligible whatever later reruns or waivers say.
3. **Two sweeps named smoke run with full-sweep options.** On v16 and v17, a bundle named `sweep-smoke` has options that say neither smoke nor changed-only. The replay doesn't count a bundle its producer named smoke as a full sweep. So v17's failing sweep is a diagnostic, not a failure of v17.
4. **The approach goes stale on the items that changed.** With named items, the migrated approach on v4 is stale from v5 on, because IF-010 to IF-014 changed by v5. At v7 the selection's decision changes from DR-019 to DR-026, which changes `variant:chosen`. By v36, 10 interfaces and the chosen variant had changed. It is also unconfirmed, as a migration, and that alone blocks freeze.
5. **Escalation still reaches the owner on every v36 finding.** With an attempt counted only when the finding's inputs changed, the v36 findings stand at 6 to 10 attempts, against 9 to 16 when every build counted. All 8 still go to chat with K=3, because the parts these operations place kept changing. Across all 36 versions, 646 of 1,287 finding observations go to chat.
6. **The two migrated acceptances block freeze on every version from v4 or v10.** DR-023 and DR-036 name no requirement. Under ADR-0019's veto they need confirmation before any freeze, and the replay doesn't invent their scope.
7. **The legacy gate state comes from decision titles.** DR-048, DR-053 and DR-055 record provisional DETAIL decisions without a `gate:` block, and every gate decision carries its version only in its title. The replay parses titles. The engine's decision records (ADR-0019) carry both as fields, so this only affects migration.

## Trials

4 of the 9 requirements use the method T (test). The record has no field that says when a trial is due, so the replay requires a trial only when a version's sealed requirements say so (`verification.trial: freeze` or `issue`, a proposed field) or the release claims trial evidence. A trial counts only when it passed, is on the version, and names a revision and a specimen. For a release, the revision must be the release's.

## What this doesn't show

- **Limit.** The replay models evidence eligibility over a well-formed record. It doesn't validate a tampered one. A bundle whose aggregate status contradicts its rows, a `result.json` outside its bundle's seal, a profile selector that redefines what a check's bundle is, and an analysis bundle standing in for an FEA case it doesn't cover all pass through it. Those cases are the engine's evidence reader's, and the amendment's "Engine regressions carried from the replay review" assigns each to a bead.
- **Untested.** The real engine: the loader, the typed CEL scopes, the write boundary and the gate transitions. The replay reimplements the rules in plain Python, and evaluates the pinned check list with untyped CEL, as `tests/rule_lists.py` does.
- **Untested.** The legacy guards and the legacy `evidence.check`. The legacy columns compare evidence eligibility only.
- **Untested.** Independent coverage of a check's obligations. The replay trusts the obligations a result declares, and checks only that each has an outcome. Deriving them from the record, for example one access obligation per assembly operation, is left to the engine.
- **Assumption.** The profile's check identities, the route table, the input fingerprint of a finding, and K=3.
- **Assumption.** A moving joint is any joint that isn't fixed. The pinned list's `has_independent_joint` may mean something narrower.
- **Assumption.** The phase map follows the analysis on `bhn-db47` (`4-phases-challenge.md`, §6).
