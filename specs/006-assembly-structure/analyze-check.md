<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek
SPDX-License-Identifier: MPL-2.0
-->

# Analyze check: 006-assembly-structure

Reviewer: GPT-6.2-sol, read-only (run `6ca46f47`). The analyze fix pass applies the high and medium findings; lows go to the spec's review-low bead.

**Blocked for owner approval.** Release reconciliation, provider preflight, and the smoke gate are incomplete. FR-054 also leaves the envelope placement ambiguous.

| ID | Severity | Where | Problem | Fix |
|---|---|---|---|---|
| S1 | High | FR-050, `bhn-inqx` | Release checks sealed bytes, missing shipping occurrences and scene-only content, but does not explicitly reject extra or duplicate shipping-looking occurrences. A matching seal does not establish correct contents. | Require exact read-back reconciliation against the sealed record’s shipping occurrences. Add an extra/duplicate rejection case to spec 36’s handoff. |
| S2/T3 | Medium | FR-055, `bhn-sccr`, `bhn-inqx` | Phase 2 tests refusal before expansion and no partial result. The Phase 4 handoff does not require refusal before provider dispatch. | Give the Build kernel owner an oversized fixture that verifies no provider call. |
| S4/T9 | Medium | `bhn-956u`, quickstart §6 | The containment pipeline returns 1 on a clean copy, despite requiring every smoke command to exit 0. Its final `grep` can also mask a resolution error. The real-record copy does not guarantee a negative case. | Make containment exit 0 only after successful checks, fail closed, and add a named synthetic containment case. |
| N1 | Medium | FR-054, R19, `bhn-osfn` | Prose says “engaged pose,” but the rule and test use the occurrence’s composed placement. No case distinguishes them. | State whether the transforms are identical by definition; otherwise specify and test which one determines the reported bounding box. |

**Checklist sample (8):** API CHK005/007/008 pass (migration, Phase 4 ownership, document freshness); assembly CHK006/009/010 pass (nested final node, composed placements by role, per-file visibility); security CHK004 passes for the stated budget/refusal; security CHK002 is partial (S1 above).

**Graph and deferrals:** The 24 keyed nodes plus enrolled `bhn-ghx` match all 25 live tasks. All 86 edges match, including the three approved external edges. `bhn-956u` blocks on all 24 other children; 006 owns no swap. `bd dep cycles` found none. Both deferred T1 criteria are live. Phase 4 acceptance has named owners without Phase 2 waits; future apply is recorded for spec 46 because apply is deprecated, and rooted storage reads stay with 003. Outside 006, spec 007’s Phase 2 gate has no direct edge to its swap `bhn-cc12`; route that to 007.

**Owner calls:** Confirm R18’s rule that joint-end membership decides the visible kit exemption, and R20’s numeric limits and whole-record refusal. If FR-054’s two transforms can differ, confirm which pose users should see in access diagnostics.

No files or beads changed. Resolve the findings and record the owner calls before approval.
