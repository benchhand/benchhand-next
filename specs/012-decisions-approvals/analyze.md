<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek
SPDX-License-Identifier: MPL-2.0
-->
# Analyze: Decisions and approvals

The analyze pass ran on 2026-12-10. It disposes of the plan critique (C), the plan and tasks security review (S), the
three requirement checklists (CHK), and the four `needs-analyze` items the tasks step left (T). The run has
`human_approvals=no`. The lead decided each open point and recorded it on the analyze bead
`bhn-px53.speckit.analyze`, and [Decisions taken here](#decisions-taken-here) lists them.

The low bead is `bhn-px53.1` ("012 lows"). It holds C8, the only P3, which was fixed anyway. Every P2 was fixed, so
none is deferred.

## Findings

| Source | Severity | Disposition |
| --- | --- | --- |
| C1 | P1 | Fixed: spec.md FR-056, FR-061 and FR-036 superseded, new FR-064. Every human gate lists every unconfirmed entry, and a person's approval confirms all of them. The freeze decision confirms everything it listed: changed items, removals, migrated decisions and evidence blockers. So a freeze that is the next human gate can pass. Tests: `bhn-3jc`, `bhn-gtik9`, `bhn-h9tl1` |
| C2 | P1 | Fixed: FR-002 superseded, new FR-062; data-model `TransitionRequest`. `to` may be omitted only when one declared edge leaves the current stage, and otherwise `decision.target_ambiguous`. The request takes channel `chat` or `app`, and `auto` is the engine's. Tests: `bhn-e8i` (contract), `bhn-pah5n` |
| C3 | P1 | Fixed: FR-017 superseded, new FR-063; data-model `transition`. A 2.0.0-shape on-edge gate decision without `transition` loads and gives the warning `decision.transition_missing`. It authorises no transition, and new writes stay strict. Test: `bhn-ej4` |
| C4 | P2 | Fixed: new FR-067; plan contract deltas and B1 row list the selector's activation model; data-model, research R6. `bhn-8pg19` no longer waits on its consumer. `bhn-cy7` type-checks the example once `bhn-efb0` lands, and its notes carry the `external_dependency` |
| C5 | P2 | Fixed: FR-035 and FR-059 superseded, new FR-066; research R5. The baseline is the latest effective person-approved decision that lists the item, and `ApprovedItem.reapproves` cites it per item. Tests: `bhn-cy7` (second change), `bhn-3jc` (mixed-source card) |
| C6 | P2 | Fixed: FR-031 superseded (additions over the nine kinds); research R4; US3 scenario 1; data-model state diagram. Tests: `bhn-0mn` (fixture excludes the other six kinds), `bhn-cy7` (a new requirement is an addition) |
| C7 | P2 | Fixed: spec.md Current state and plan sequencing name the 2.0.0 and 0.4.0 baselines, and FR-018 names `chosen_options` and `carry_forward {version, evidence}`. Tests: `bhn-3go9c`, `bhn-e8i` |
| C8 | P3 | Fixed with CHK018 (data): US1 scenarios renumbered 1 to 9. Recorded in low bead `bhn-px53.1` |
| SEC-001 | P1 | Fixed: FR-001 superseded, new FR-065. The listing carries `listing_sha256`, and the approving request carries it back. The engine rebuilds the listing inside the write boundary's lock span, and a missing or stale digest gives `approval.view_stale` with the rebuilt listing. Tests: `bhn-3jc` (edit after the listing), `bhn-gtik9` (a newly removed item), `bhn-h9tl1` (a newly listed migrated decision), `bhn-e8i` (field) |
| SEC-002 | P1 | Fixed: FR-033 superseded, new FR-067 and FR-068. The item's own fingerprint governs its state, the selector only adds, and an evaluation error marks the item changed. A digest-only change is an evidence blocker naming the decision, with no item marked. Tests: `bhn-cy7`, `bhn-s500q`, `bhn-570ki` |
| SEC-003 | P1 | Fixed: FR-059 superseded, new FR-069; plan Constitution V. A new status, `unreadable`, has no fingerprint. A fresh approval with such an item is refused with `approval.scope_incomplete` and recovers once the file reads. Tests: `bhn-0mn`, `bhn-cy7`, `bhn-e8i` |
| SEC-004 | P1 | Fixed: FR-021 and FR-023, new FR-070. The required set is `version.provisional_checks`; not derived refuses, empty needs no check, and a missing result refuses. A retry is rechecked, and one after a VOID is refused. Test: `bhn-xuc` |
| SEC-005 | P1 | Fixed: new FR-066. Only an effective decision with a person's approval confirms, and a `removes` entry counts only when it is later than the item's baseline. Tests: `bhn-570ki`, `bhn-h9tl1` |
| SEC-006 | P2 | Fixed: new FR-071. Test: `bhn-pl62` (interrupted publish, an edit of a linked note, a refused retitle), on the existing transaction and recovery |
| SEC-007 | P2 | Fixed: FR-053 superseded; plan D5; data-model. A write that adds, changes or removes the trace is refused, and one that keeps it, such as a retitle, succeeds. Tests: `bhn-tac25`, `bhn-pl62` |
| CHK002, CHK003 (API) | Fail | Fixed by FR-062 and FR-002 (C2) |
| CHK004 (API) | Fail | Fixed by FR-018 and FR-053 (C7, SEC-007) |
| CHK005 (API) | Fail | Fixed by FR-067 (C4) |
| CHK006 (API) | Fail | Fixed: new FR-072 names every new code; FR-044 points to it. Codes pinned in `bhn-pah5n`, `bhn-mmr4h`, `bhn-ej4`, `bhn-xuc`, `bhn-0mn`, `bhn-tac25` and the B7 to B10 tasks |
| CHK008 (API) | Fail | Fixed: data-model gate-decision table lists `removes` |
| CHK001 (approvals) | Fail | Fixed by research R4, US3 scenario 1 and the Q3 superseded note (C6) |
| CHK003 (approvals) | Fail | Fixed by FR-069 (SEC-003) |
| CHK006, CHK008 (approvals) | Fail | Fixed by FR-067 and FR-068 (SEC-002) |
| CHK007 (approvals) | Fail | Fixed by FR-031 (C6) |
| CHK010 (approvals) | Fail | Fixed: data-model state diagram, freeze line, unconfirmed items and gate listing; Key Entities |
| CHK012 (approvals) | Fail | Fixed by FR-035 and FR-066 (C5) |
| CHK013, CHK014 (approvals) | Fail | Fixed by FR-056, FR-061 and FR-064 (C1) |
| CHK018 (approvals) | Fail | Fixed by FR-070 (SEC-004) |
| CHK005 (data) | Fail | Fixed: the code-block edge case now agrees with A-6 and research R7 (left alone) |
| CHK006 (data) | Fail | Fixed by FR-053 (SEC-007) |
| CHK008 (data) | Fail | Fixed by FR-071 (SEC-006) |
| CHK014 (data) | Fail | Fixed: research R2 states the file-name rule under the store's `next_decision_id` |
| CHK018 (data) | Fail | Fixed: US1 scenarios renumbered (C8) |
| T1, `bhn-8pg19` selector model (ruling 002-M11) | needs-analyze | Fixed: plan contract deltas and B1 row, FR-067 (C4) |
| T2, `bhn-3jc` `approvals.all` clause | needs-analyze | Decided: not restored. The engine confirms the listed entries (FR-064), so the gate activation gets no `approvals` or `answer.confirms`. `bhn-3jc`'s acceptance supersedes the restore, and `bhn-efb0` has a note |
| T3, the B8/B10 split | needs-analyze | Accepted: plan B8 and B10 rows. B8 (`bhn-570ki`) finds migrated decisions by their trace and lists them (FR-042, list part), and B10 (`bhn-4ic`, `bhn-h9tl1`) builds the gate card and the refusal on it |
| T4, "five kinds" and the stale state diagram | needs-analyze | Fixed: research R4, clarification Q3 superseded note, data-model diagram and unconfirmed list (C6, CHK010) |

Counts: 7 critique findings fixed (C1 to C7), 1 P3 fixed and recorded in the low bead (C8), 7 security findings fixed
(SEC-001 to SEC-007), 21 failed checklist items fixed and re-marked pass, and 4 `needs-analyze` items disposed of (3
fixed, 1 decided). None are deferred or rejected.

## New FRs

FR-062 (request target and channel), FR-063 (legacy gate decisions without a transition), FR-064 (every human gate
lists and confirms), FR-065 (the listing digest), FR-066 (effective decisions, the baseline and `reapproves`), FR-067
(the selector's activation model and its rule), FR-068 (the evidence blocker), FR-069 (`unreadable` items), FR-070
(the provisional step's required set), FR-071 (retitle across documents) and FR-072 (finding codes).

Superseded in place, with their old wording under History: FR-001, FR-002, FR-017, FR-018, FR-023, FR-031, FR-033,
FR-035, FR-036, FR-053, FR-056, FR-059 and FR-061. FR-021, FR-028 and FR-044 gained pointers to the new FRs.

## Task beads changed

Acceptance extended, each with an "Analyze 2026-12-10" paragraph that names its FRs: `bhn-e8i`, `bhn-3go9c`,
`bhn-8pg19`, `bhn-tac25`, `bhn-pah5n`, `bhn-mmr4h`, `bhn-pl62`, `bhn-ej4`, `bhn-xuc`, `bhn-0mn`, `bhn-cy7` (with
an `external_dependency` note on `bhn-efb0`), `bhn-s500q`, `bhn-570ki`, `bhn-3jc`, `bhn-gtik9` and `bhn-h9tl1`. No
task or edge was added: every fix has an owning task.

## Decisions taken here

The analyze bead's note records each one.

- **C1.** An ordinary human gate confirms every entry it listed and never refuses for an unconfirmed one. A freeze
  confirms what it listed, then checks what remains. A separate confirmation step before the freeze was not chosen.
- **C2.** An omitted `to` is valid only with one candidate edge. The request refuses `auto`.
- **C3.** A gate decision in the 2.0.0 shape without a transition gives a warning, not an error, and authorises no
  transition.
- **SEC-001.** The request gains `listing_sha256`. The decision doesn't store it.
- **SEC-002.** The selector can only add changed items. An evaluation error marks the item changed. Only the latest
  person-approved decision's digest is checked, so earlier approvals don't pile up blockers.
- **SEC-003.** `unreadable` is its own status. Before `bhn-og48l`, concept, envelope and joint items are
  `unreadable`, so a record holding one can't get a gate approval until spec 007's subjects land. `bhn-6m8f0`, the
  real-record run, already waits on `bhn-og48l`.
- **SEC-004.** An empty required set needs no check. A retry after a VOID on the same version is refused, not
  re-provisioned.
- **SEC-005.** A superseded design decision confirms nothing. The superseding decision has to repeat its
  confirmations.
- **C7.** `carry_forward` is `{version, evidence}`, the evidence ids a decision carries onto a version. Spec 013's
  candidates are the input, and release packaging reads it in Phase 4.
- **T2.** The `approvals.all(... answer.confirms(i))` example clause stays out.

## Checklists

| | Before | After |
| --- | --- | --- |
| Pass | 32 | 53 |
| Fail | 21 | 0 |

`api.md` went from 9 pass and 6 fail to 15 pass, `approvals.md` from 10 and 10 to 20, and `data.md` from 13 and 5 to
18. `requirements.md` stays all pass.

## For other specs

- **Spec 002, `bhn-efb0`**: the selector scope reads `item` and `change` from `bhn-8pg19`'s model (FR-067). The
  `approvals.all(... answer.confirms(i))` example clause won't be restored. A note on the bead records this.
- **Spec 001, `bhn-bdbzh`** (fills `UnconfirmedDecisions` from `bhn-570ki`): the service now also lists evidence
  blockers and `unreadable` items (FR-068, FR-069). Whether the activation's `unconfirmed_decisions` carries an
  evidence blocker's decision id is spec 001's call. The freeze check of FR-036 refuses on it either way.
- **Spec 001, FE-4 (`bhn-fcc`)**: `flow.transition` resolves its target by FR-062. On an approving request, the
  interpreter's write boundary calls this spec's listing rebuild inside its lock span (FR-065).
- **Spec 007**: until it files the concept, envelope and joint subjects task that `bhn-og48l` waits on, records
  holding those kinds can't get a human-gate approval (FR-069). The lead still has to file that task, as the tasks
  step reported.
