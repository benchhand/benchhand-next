<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek
SPDX-License-Identifier: MPL-2.0
-->

# Analyze check: 010-provider-runtime

Reviewer: GPT-6.2-sol, read-only (run `33d26756`). The analyze fix pass applies the high and medium findings; lows go to the spec's review-low bead.

**Blockers: not ready for owner approval.** The task graph and phase gates check out, but several fixes marked complete are partial, and `analyze.md` leaves user-visible decisions unasked.

| ID | Severity | Where | Problem | Fix |
|---|---|---|---|---|
| C4 | High | FR-066; `data-model.md:105`; `bhn-itzf`; 011 FR-051/065 | The reporting test covers settings and manifests, not a lock read by a cold mount. It proves digest equality but not that the body uses the chain’s verified input handle. | Specify how cold-build inputs are reported and test the handle handoff, including refusal before negotiation. |
| S1/T4 | High | FR-045/074; `bhn-j2yg`, `bhn-gicu`; 009 FR-061 | 010 promises inspectable authorization and an UNKNOWN finding, but 009 passes only authorized locations. The real-loader swap checks no start, not the promised diagnostic or no install/build. | Define a diagnostic handoff that does not grant execution authority, and test it through the real loader. |
| S4/T5 | High | FR-030/039/076; research R9; `bhn-utti` | The “complete” reuse key does not require wheel hashes or source identity. Equal package versions and pinned-file digests can still represent different approved wheels. | Make reuse depend on the distribution identity the builder verifies; test same versions with different locked wheel hashes. |
| T3 | High | `bhn-gicu`, `bhn-07u5` | Leaf edges and mount ownership are right, but task prose still cites the epic and says the leaves do not exist. `bhn-gicu` still instructs adding a hard edge, contrary to the approved `related` links. | Align both task descriptions with their live edges and metadata. |
| S5 / 005 | Medium | FR-072/076; `bhn-5by1`; 005 M19 | Regular-file, lock-digest, package-hash, include and no-shell tests are present. The link test only covers an escaping link, while M19 and FR-076 refuse any link. The deferred policy read lacks the no-start and containment negatives. | Add the in-root link case; carry the policy cases to the first policy provider. |
| S6 | Medium | FR-075; research R9; `bhn-oqqf`, `bhn-mol-psm3.2` | The unread-pipe, hung-build and lock tests exist. Neither the in-flight cap nor the warm-up pool size bounds the waiting queues. | Specify and test bounded, cancel-aware admission under saturation. |
| S7/T9 | Medium | FR-029; `analyze.md:116`; `bhn-ufw`; 011 FR-051 | The absent-digest rule is written on the producer side only. No owning acceptance covers a missing or untrusted digest; the seal/release FR is cited without linking consumer tests. | Record those cases with the Phase 4 consumers, without adding launch attestation to 010. |
| T11 | Medium | `bhn-07u5` | The over-budget test forbids spawning, not sending a hook to an already-running provider. | Assert no host lease or dispatch on refusal with a resident provider. |
| C3 / 009 mount | Medium | FR-053/065; `quickstart.md:133,159` | The guide still rejects a nested `doctor` entry and gives `provider.spawn_failed`. The new rules reserve the top-level provider name and use `infra.provider.spawn_failed`. | Correct both examples and test duplicate nested entries without rejecting unrelated entries. |

**Checklist sample (8 former failures):** CHK004, 005, 013 and 022 pass on the cited FRs. CHK006, 010, 014 and 015 are partial for C4, S1/T4, S4/T5 and S6 respectively.

**Graph and handoffs:** 010 has 38 declared nodes plus two pre-existing beads referenced by ID; all 40 live children and 151 edges reconcile. Each 010 and 009 gate covers its own phase; 010’s final gate waits on all 39 other children, and 009’s `bhn-nzsx` waits on both `.7` and `.8`. `bd dep cycles` found none. The 004 handoff is met in FR-047 and `bhn-sr4h` (manifest name on `JobWork`, registered-kind approval, 0/1 and chain finalisation). The 009 swap acceptance is present against 010’s real discovery/host; the mount split is correct subject to the findings above.

**Deferrals:** FR-072 has the planned trigger and reason (first policy provider; not needed in Phase 2 per 001-M13), but no phase or scheduled owner yet. S7/T9 still needs acceptance recorded by the Phase 4 consumers. Artifact placement remains the existing catalogue owner decision, not a new 010 deferral.

**Owner decisions to record before approval:**
- **Names and visibility:** refuse all tied providers in the winning source class; refuse duplicate nested entries but keep the rest; decide how doctor reports project-only providers that the loader does not pass to discovery (FR-043/045/053/074).
- **Command behavior:** refuse admin on shared/prebuilt environments rather than use a private copy; refuse on changed manifest/settings rather than reload; approve which load refusals surface as `infra.provider.*` under 009’s already-settled exit table (FR-039/065/066).
- **Builds and diagnostics:** confirm source builds are opt-in and how users opt in, unlocked rebuilds may drift, what filtered diagnostics users receive, and the initial build/download/lock limits and warm-up concurrency (FR-034/073/075/076; R9).

No files, tests, or beads were changed. Correct the blockers and record the owner decisions before repeating the approval check.
