<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek
SPDX-License-Identifier: MPL-2.0
-->

# Analyze check: 008-result-envelope-guidance

Reviewer: GPT-6.2-sol, read-only (run `4f8c7249`). The analyze fix pass applies the high and medium findings; lows go to the spec's review-low bead.

**Blocked:** 008 at `ffc7c824` is not ready for owner approval. The graph matches the live ledger, but the wire contract, replay isolation and Phase 2 handoff need reconciliation.

| ID | Severity | Where | Problem | Fix |
|---|---|---|---|---|
| C1 / T1 / 011-A6 | High | 008 `spec.md:310–322`; 011 `spec.md:750–779` at `9fee8f37` | When kept fields fit but the first finding does not, FR-041 emits zero findings—even for `error`, which requires one. The fallback also lists the stamp unconditionally and leaves FR-002/006/038/042 obligations unreconciled: `warm`, pending job follow-up, omitted payload size and drawing artifact. | Specify one valid fallback per status, including which ordinary guarantees it overrides. Extend the final-wire tests to cover these fields and an `error` whose first finding cannot fit. |
| C1 / T1 | High | 008 `data-model.md:240`; 011 FR-063 | 008 skips the cut below 20,000 bytes, but 011 reserves space below that ceiling for later findings. A result between the two thresholds can exceed the wire cap. | Use the effective budget for admission or specify a final-size fallback. Test the boundary with all later additions. |
| C2 / T2 | High | 008 `spec.md:310–321,333,369`; `data-model.md:124–138` | The prefix rule is fixed. Exact joining is not: the rule counts synthetic findings, an unshowable item cannot be recovered through MCP, and `RetrievedPart` has no fields for the saved guidance or long refusal reason that FR-037 says retrieval returns. | Define exact versus lossy retrieval, how to distinguish synthetic findings, and where saved metadata can be recovered. Align SC-012 and the join fixtures. |
| S1 / T3 | High | 008 FR-040; `bhn-bsas`, `bhn-z864`, `bhn-q0xm` | `bhn-bsas` requires an unknown-equivalent refusal with no replay data; `bhn-z864` requires naming the original tool even for a wrong-project row. `bhn-q0xm` names both context fields but only tests a project change. | Make wrong-project rows indistinguishable from unknown handles; add a same-project, different-session chain fixture. |
| S4 / T4 / 011-A7 | High | 008 FR-048, R12; 011 FR-063/069; `bhn-ozek` | 008 supplies project/session scope and byte/count limits, but eviction and failed saves contradict 011’s usable-handle and no-dropped-finding guarantees. An opaque failed-save handle also needs some state to produce a distinct refusal; that state has no bound. | Agree the failure/eviction contract with 011, bound any refusal state, and make 011’s seam test assert the agreed outcomes. |
| S2 / T5 | High | 008 FR-040, `research.md:231`, `bhn-z864` | Pruning only on writes does not enforce fixed retention: an idle project can still replay an older row. | Enforce eligibility age at lookup and test expiry without another write. |
| C6 | Medium | 008 FR-036, `data-model.md:240–250`, `bhn-f1ap`; 011 FR-063 | The data model refreshes guidance only on the cut branch. The live test requires refresh even on CLI, where 011 never calls the cut. Later-step findings are still an open handoff. | Name the rendering seam for uncut results and settle ordering and guidance for later findings in 011. |
| 001-Q7 | Medium | `bhn-c1dt` → `bhn-p7y1`; 001 `analyze.md:343–347` | The related edge now names the right producer, but Phase 2 still requires a contract delivered in Phase 3. | Get the owner’s split-or-move decision; retarget the producer edge or move `bhn-c1dt` and `bhn-m4f1` and update both phase gates. |

**Checklist sample (all eight previously failed):** CHK020, CHK021 and CHK029 pass: eligible replay is read-only and 011 requires reads to be ungated and idempotent; diagnostic text cannot supply steps or actions; units are resolved through engine state. CHK009, CHK010, CHK015, CHK016 and CHK019 are partial for the fallback, joining, wrong-project, retention and handle-limit findings above.

**Graph and handoffs:** 39 declared tasks plus five referenced beads match all 44 live tasks and all 192 `blocks`/`related` edges. Phase 2/3/4 and final gates wait on 25/13/3/43 tasks respectively, including their swaps. `bd dep cycles` is clean. 011 FR-058 matches the descriptor, including no idempotency key; FR-069’s project/session inputs are mirrored. 005’s `Common.Quantity.quantity` spelling, `bhn-0jw2` → `bhn-6g32` link and migration-note criterion are present. 005-Q7’s recommendation appears in FR-004 and `bhn-4vc`; it is not a recorded owner answer in the materials checked.

**Deferrals:** `analyze.md:121–137` gives reasons for the five `needs-011` items but not phases or accountable tasks for all of them. Put each unresolved item on a named 011 phase task instead of counting it as fixed. T14 has `bhn-rfso.1`; its Phase 2 label does not cover the Phase 3 and 7 criteria it collects.

**Owner calls:** Resolve 001-Q7 and confirm 005-Q7 (`ok/pass` for a valid warnings-only profile check, warnings retained). Surface the newly visible recovery policy: eviction or unsaved results can defeat a handle; some items require CLI recovery; expired replay is read-only and limited to 14 days / 1,000 rows. Also confirm whether guidance names findings added after the cut. Do not reopen the settled MCP-only bound (008-Q3).

No files or beads changed. No implementation tests run. Recheck the affected clauses and gates before owner approval.
