<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek
SPDX-License-Identifier: MPL-2.0
-->

# Analyze check: 001-flow-engine-gate-policy

Reviewer: GPT-6.2-sol, read-only (run `0c6472a7`). The analyze fix pass applies the high and medium findings; lows go to the spec's review-low bead.

**Blocked for owner approval.** The task graph checks out. The write and recovery contract, release/VOID behavior, and CEL deferral still need fixes.

| ID | Severity | Where | Problem | Fix |
|---|---|---|---|---|
| S1 / T4 | High | `research.md:140–148,221–233`; `bhn-sbmn`, `bhn-v4jn` | A hash recheck followed by two separate renames does not guarantee one winner. Gate reconstruction also reads the latest decision even if its effect never committed. 003 FR-049’s lock-file ban covers builds, seals and migrations, not all flow writes. | Agree on the commit boundary with 003/016. Define how fresh readers distinguish pending from effective decisions; test concurrent commits and fresh gate reads after each injected failure. |
| S2 / T9 | High | `spec.md:389`; `bhn-sbmn` | FR-062 prohibits writes through symlinked parents, but acceptance tests a symlinked parent only for reads. | Add a write-through-parent refusal test that checks neither location changed. |
| C1 | High | `spec.md:328,379`; `research.md:124–135`; `bhn-9fbb`, `bhn-ixp` | The terminal approval exists, but neither acceptance criterion proves the stage check’s returned action targets that step rather than ordinary edge resolution. | Specify the terminal call’s arguments and replay them in the unapproved-release test with valid approval. |
| C6 | Medium | `spec.md:287,294,327`; `bhn-bq8` | Pending VOID can move the stage before an out-of-order request is refused, contradicting FR-010. The spec also leaves what stage checks and guidance see before the next transition undefined. | Define when VOID takes effect for readers and which action a refused call returns; test a pending VOID followed by an invalid request. |
| C5 | Medium | `spec.md:278,390,422` | FR-004 and SC-003 promise every independent diagnostic; FR-063 caps the output at 100 plus a summary. | State the cap in the aggregation contract and success criterion. |
| S3 | Medium | `analyze.md:48`; 002 `spec.md:577–579` | The aggregate CEL budget deferral has no phase or owning task. 002 explicitly excludes it; a per-list cap is not an aggregate work limit. | Assign a phase and owner, or record an explicit owner-approved exception. |
| S4 / T9 | Medium | `spec.md:391`; `bhn-zmw6`, `bhn-8y9r` | CEL findings can quote the raw expression line. The redaction test puts sensitive data only in a non-expression field and an approval quote; the 008 redactor covers read errors. | Define and test redaction for sensitive literals in CEL findings as well. |
| S5 | Medium | `spec.md:392`; `bhn-u6w` | The final recheck and marker write are separate; evidence can change after the recheck but before publication. | Tie publication to the verified snapshot and test the final commit boundary. |
| T10 / 001-M10 | Medium | `spec.md:373`; 011 FR-051; `bhn-3ki5`, `bhn-gxp0` | Provenance acceptance omits packaged flow/rule inputs when read. Policy tests assert only the policy file and do not assert use of the shared builder. | Assert every file actually read and the shared builder for both policy bindings. |
| Cross-spec phase | Medium | `plan.md:386`; `bhn-p7y1`, `bhn-c1dt` | 008’s Phase 2 `GuidePayload` requires `GateState`, which 001 assigns to Phase 3. This dependency is not a hard graph edge, so the cycle check cannot expose the phase mismatch. | Agree with 008 to deliver `GateState` earlier or move the dependent guide payload verification. |

**Checklist sample (8 previously failed):** Pass: API CHK002 (FR-052), CHK007 (FR-004 distinguishes structural failure), CHK009 (FR-052); Flow CHK004 (SC-005), CHK009 (FR-058/059). Partial: API CHK005 (provenance omissions), Security CHK005 (no aggregate budget or owned deferral), CHK008 (no reliable commit/recovery boundary).

**Graph and deferrals:** 43 live tasks match the file’s coverage; all 225 edges match. Phase gates wait on all 35/4/1 other tasks in their respective phases; the final gate waits on all 42 others. `bd dep cycles` found none. The late-fact deferral has a reason, Phase 4 swap `bhn-e3aj`, and gate `bhn-atn9`; the CEL deferral does not.

**Owner calls:** Retain terminal release approval and profile blocking from `specify`. Also surface the proposed VOID timing, refusal of transitions from hand-edited stages, Phase 3 shipping before the real late-fact producers, and the user-visible limits, excerpts, and write-failure retry behavior (`analyze.md:113–136,235–244`).

No files or beads changed. No implementation tests ran. Resolve the blockers and return for independent review.
