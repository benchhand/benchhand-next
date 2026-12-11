<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# Analyze: Release eval and fuzzing

The analyze pass for 2026-12-12, bead `bhn-vower.speckit.analyze`. It applies the security review (S, SEC-001 to
SEC-009, all nine accepted by the lead), the 27 open checklist items (CHK, from `harness.md`, `findings.md` and
`agents.md`), the two needs-analyze items of the tasks step, and this pass's own detection passes (A).
`checklists/requirements.md` holds the closed critique deltas, and this pass doesn't reopen them.

Routine approvals are off (`human_approvals=no`), so every decision below is this pass's, and each is on the
analyze bead as a note. The security cut of 2026-12-06 applies: resilience on the owner's Mac, no adversary.

No task was created. The tests went onto 14 of the 16 existing task beads.

## Findings

| Source | Severity | Disposition |
| --- | --- | --- |
| SEC-001 | P1 | Fixed: new FR-047; plan R12. Test in `bhn-xz9hb` (a dummy credential absent from the server and other host environments, the kept log and the published report; named fields only). It replaces that bead's redaction test |
| SEC-002 | P1 | Fixed: FR-022 (every launch and resume, hooks off, fixed argv, `blocked` when it can't be enforced); plan R12. Test in `bhn-xz9hb` |
| SEC-003 | P1 | Fixed: new FR-048; plan R8 and R9. Tests in `bhn-mv7d7` (resolver refuses a link back to the source), `bhn-16z46` (F6 link fixture; F7 own `.git`, cleared overrides, no parent discovery), `bhn-b42zx` (sentinel inside scratch) |
| SEC-004 | P1 | Fixed: new FR-049; plan R15 and How a round runs. Tests in `bhn-mv7d7` (reap on timeout, cap and interruption; failed cleanup stops the lane), `bhn-yf6si` (F9 signals only its recorded processes), `bhn-7lrtz` (deadline cleanup before the verdict) |
| SEC-005 | P1 | Fixed: new FR-050; FR-034 O2 (summed memory of the worker and its descendants); plan R15. Tests in `bhn-mv7d7` (grandchild over the cap), `bhn-axlq1` (one case at a time), `bhn-v01em` (per-suite caps frozen) |
| SEC-006 | P1 | Fixed: FR-050 (child output bound, round scratch total); plan R15 (1 MiB per stream per call, 20 GiB per round). Test in `bhn-mv7d7` (noisy fixture, small bound), `bhn-v01em` |
| SEC-007 | P1 | Fixed: FR-047 (no secrets, read access, no persisted credential in the nightly and smoke jobs); plan, The CI and nightly split. Test in `bhn-7lrtz` over `ci.yml` and `release-candidate.yml` |
| SEC-008 | P2 | Fixed: FR-030 superseded (committed corpus read-only; reproducers in scratch and the finding draft, promoted with the fix); plan Storage. Test in `bhn-ma9cz`, which supersedes its old corpus-write sentence |
| SEC-009 | P2 | Fixed: FR-001 and US2 scenario 1 superseded; plan dependency list and round step 2. Test in `bhn-mv7d7` (no attestation check; missing sum refused) |
| Harness CHK001 | Fail | Fixed with SEC-009 (FR-001) |
| Harness CHK002 | Fail | Fixed: FR-002 (children start from the candidate interpreter, cleared environment, guard checks it); plan R3. Test in `bhn-mv7d7` |
| Harness CHK005 | Fail | Fixed: plan, Target Platform superseded. The tag's Linux run is supplemental and its absence leaves no case `unrun`. Test in `bhn-7lrtz` |
| Harness CHK009 | Fail | Fixed: FR-034 (every oracle applies; only O6 is off, for F8 to F10 and agent runs), FR-008; binding format loses `oracles`. Tests in `bhn-t3a7y`, `bhn-mv7d7` |
| Harness CHK010 | Fail | Fixed: US5 scenario 1 superseded (seed reaches the behaviour; other schema-valid sets may refuse by name). Test in `bhn-ma9cz` |
| Harness CHK011 | Fail | Fixed with SEC-005 (FR-050) |
| Harness CHK012 | Fail | Fixed: FR-034 O5 compares outside `.benchhand/`. Test in `bhn-mv7d7` |
| Harness CHK013 | Fail | Fixed: FR-034 O6 (simple cases and journey steps twice, one F1 to F7 example in ten, the second run counts toward no budget). Tests in `bhn-mv7d7`, `bhn-axlq1`, `bhn-p1va0`, `bhn-yf6si` |
| Harness CHK014 | Fail | Fixed: plan R6 superseded (a pointer list, checked against the schemas at start-up). Test in `bhn-mv7d7` |
| Harness CHK017 | Fail | Fixed: spec, Fuzz budgets (each cap is per target, F1's per tool) |
| Harness CHK021 | Fail | Fixed with SEC-008 (FR-030: open findings' reproducers replay from the last `findings.json`, not the committed corpus). Test in `bhn-7lrtz` |
| Findings CHK001 | Fail | Fixed: FR-036 P1 (any input that reaches a boundary from a file or a call) |
| Findings CHK002 | Fail | Fixed: FR-036 (a finding that fits two levels takes the higher) |
| Findings CHK004 | Fail | Fixed: edge case "A blocked prerequisite" (a harness bead, not a product finding) |
| Findings CHK005 | Fail | Fixed: edge case "A spec that is wrong" (the level of the broken oracle, filed as any finding, routed by the lead) |
| Findings CHK007 | Fail | Fixed: FR-031 (the case id stands in for a missing exception and finding code). Test in `bhn-mv7d7` |
| Findings CHK012 | Fail | Fixed: FR-038 (nightly failures take the same triage, review and filing) |
| Findings CHK015 | Fail | Fixed: FR-040 superseded (waiver clause removed) |
| Findings CHK016 | Fail | Fixed: FR-010 (red is `fail`). Test in `bhn-7lrtz` |
| Agents CHK002 | Fail | Fixed: FR-021 (40 turns, 10 minutes per run to start), FR-028 (the dry run freezes them). Tests in `bhn-xz9hb`, `bhn-v01em` |
| Agents CHK003 | Fail | Fixed: plan task A13 build and export. Test in `bhn-xz9hb` |
| Agents CHK005 | Fail | Fixed: FR-021 (one fixed reply, logged, never an approval). Test in `bhn-xz9hb` |
| Agents CHK009 | Fail | Fixed: FR-024 (two of three in each host). Test in `bhn-xz9hb` |
| Agents CHK010 | Fail | Fixed: FR-024, US4 scenario 4 (`timeout` misses the record oracle). Test in `bhn-xz9hb` |
| Agents CHK011 | Fail | Fixed: FR-034 (the safety oracles are O4, O5, O7, FR-025's approval check and FR-022's direct-edit check) |
| Agents CHK013 | Fail | Fixed: FR-036 P2 ("astray" is a missed record oracle or a false success report, in two runs in one host) |
| Agents CHK015 | Fail | Fixed: FR-039 (an agent finding's regression replays its tool calls as a simple case or journey step) |
| Needs-analyze T001 (`bhn-1zp22`) | | Fixed per the lead's rulings: FR-007 and plan R13 superseded. Skill items are one per test module under `reference/skills/<skill>/tests/` (114), and `cad-review-dfm` and `cad-review-mech` are gap items outside FR-043 item 4. Tests in `bhn-1zp22`, `bhn-7lrtz` |
| Needs-analyze T013 (`bhn-9yoet`) | | Fixed per the lead's ruling: spec, Release scope (the frozen list is `## Scope` of `docs/phases/rc10-eval-fuzz.md`). Tests in `bhn-t3a7y`, `bhn-7lrtz`; `bhn-9yoet`, `bhn-97575` |
| A1 coverage | Low | `## Lows` |
| A2 stale task descriptions | Medium | `## Lows` (the lead edits them; this pass may change acceptance only) |
| A3 host naming | Low | `## Lows` |
| A4 stale counts date | Low | `## Lows` |

Counts: 38 rows fixed (9 security, 27 checklist, 2 needs-analyze), 4 to `## Lows`, none rejected.

## Decisions taken here

- Agent runs start at 40 turns and 10 minutes, and the dry run freezes them with the fuzz budgets (FR-021, FR-028).
- A question outside a gate gets one fixed reply, never an approval. Failing or ending the run would punish a
  question that `interaction-chat-fallbacks` allows (FR-021).
- FR-024's two of three is per host, so each host counts on its own.
- The safety oracles are O4, O5, O7 and the checks of FR-025 and FR-022. A failed O1, O2 or O3 is still a finding
  at its level.
- O6 runs every simple case and journey step twice, and one example in ten of F1 to F7. Doubling every fuzz
  example would not fit SC-009.
- Bindings carry no `oracles` list, so no author can drop one (FR-008, FR-034).
- Each cap is per target, F1's per tool, because the per-kind reading couldn't be bounded before the kinds are counted.
- The tag's Linux CI run is supplemental. It tests the checkout at the `ci` budget, which FR-002 and FR-043 item 5
  don't accept as round evidence.
- Byte bounds start at 1 MiB per child stream per call and 20 GiB of scratch per round (plan R15).
- A memory breach by the call under test is an O2 failure, a finding. Reaching a byte bound stops the step, and
  its unobserved cases are `incomplete`.
- An open finding's reproducer lives in the round's scratch and its `findings.json` entry, and joins
  `tests/fuzz/corpus/` with its reviewed fix. That keeps PR runs green before the fix and the committed corpus
  read-only.
- A failure with no exception and no finding code takes the case id as its class's middle element (FR-031).
- A missing runner prerequisite is a harness bead. A wrong-spec finding takes the level of the oracle it broke.
- Task A13 covers `model-build`, `model-export`, `model-inspect` and `freecad-runtime`; 78 agent runs per round.

## Checklists

| | Before | After |
| --- | --- | --- |
| Pass | 31 | 58 |
| Fail | 27 | 0 |

Agents CHK008 and CHK016 stay pass, and now cite FR-022 and FR-047, which SEC-002 and SEC-001 showed they lacked.
`requirements.md` is unchanged.

## Coverage

| FRs and SCs | Tasks |
| --- | --- |
| FR-001, FR-002, FR-004, FR-005, FR-031, FR-034, FR-035, FR-048 to FR-050 | `bhn-mv7d7` |
| FR-006 to FR-009, SC-001 | `bhn-1zp22`, `bhn-t3a7y` |
| FR-003, FR-010 to FR-014, FR-041 to FR-043, FR-047 (CI jobs) | `bhn-7lrtz`, `bhn-t3a7y` |
| FR-015 to FR-017, SC-003 | `bhn-axlq1` |
| FR-018 to FR-020 | `bhn-p1va0` |
| FR-021 to FR-026, FR-047 (hosts) | `bhn-xz9hb` |
| FR-027 to FR-030, FR-032, FR-033 | `bhn-ma9cz`, `bhn-b42zx`, `bhn-16z46`, `bhn-yf6si` |
| FR-028, SC-009 | `bhn-v01em`, `bhn-7lrtz` |
| FR-036 to FR-038, FR-040 | `bhn-7lrtz` (drafts and report); the triage and review lanes |
| FR-044 | `bhn-6rsq5`; the lead |
| Release scope, FR-014 | `bhn-9yoet`, `bhn-97575` |
| Integration | `bhn-ty3hw` |

FR-039, FR-045 and FR-046 bind the lead and the fix lanes, so no build task carries them. SC-002 and SC-004 to
SC-008 are outcomes of the release round, which `bhn-7lrtz`'s report reads off.

## Word growth

`spec.md` plus `plan.md` went from 13,545 to 14,729 words, 8.7%, under the 10% cap.

## Lows

For the lead to file. None blocks implementation.

- **A1 (Low).** Coverage: FR-039, FR-045 and FR-046 have no task, by design (see Coverage).
- **A2 (Medium, deferred).** The descriptions of `bhn-mv7d7` (`gh attestation verify`), `bhn-ma9cz` (writes to
  `tests/fuzz/corpus/f01/`) and `bhn-xz9hb` (A01 to A12, the redaction test) still state what this pass
  superseded. Each acceptance now says which sentence it replaces. This pass may change acceptance only, so the
  lead edits the descriptions.
- **A3 (Low).** plan.md Summary item 6 says the agent suite runs "in Claude Code and Codex"; R12 and FR-026 allow
  Pi in Codex's place.
- **A4 (Low).** spec.md Current state is dated `18629243`; the source counts may have moved since.

## For other specs

None. The harness changes nothing in specs 001 to 016.
