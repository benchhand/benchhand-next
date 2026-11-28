<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek
SPDX-License-Identifier: MPL-2.0
-->

# Analyze check: 002-cel-rules-pipeline

Reviewer: GPT-6.2-sol, read-only (run `f2c12e90`). The analyze fix pass applies the high and medium findings; lows go to the spec's review-low bead.

**Blocked before owner approval:** reconcile the cache and provenance contracts, finish the cross-spec handoffs, and correct Phase 2 gate coverage. No files or beads were changed.

| ID | Severity | Where | Problem | Fix |
|---|---|---|---|---|
| C1 / S1 | High | `spec.md` FR-024/040/045; `data-model.md:68–87` | FR-040 allows only the bundle write, but the design also writes a MAC sidecar and user-state key. The model still locates the source in the bundle’s folder. FR-024 calls project identity failures `untrusted`; the model says `wrong_list`. A payload decode failure cannot be diagnosed before attempting to decode it. | Specify allowed writes, origin-relative source identity, distinct failure reasons, and what is verified before decoding. |
| S2 / T2 | High | `bhn-17h`, `bhn-4e7v`, `bhn-9143` | Same-byte, open-confinement and interrupted-write tests exist. They do not explicitly exercise a destination directory swap at publish or verify released output stays byte-identical. | Add both acceptance cases. |
| S3 / T3 | High | FR-047; `research.md` R11; `bhn-9143` | Installed-wheel selection before probing is covered. Checkout discovery does not require an explicit development selection as the review requested. | Define explicit opt-in and test that fallback is unavailable without it. |
| T4 / T8 | High / Medium | `bhn-iby0`, `bhn-tkym`, `bhn-e3i7`, `bhn-crd`, `bhn-0yrk` | The 002 links and assertions exist, but the live 009 tasks still expect sibling bundles or a generic repo build; 005 lacks the rule-field assertion and normalization handoff; 001 lacks the merge cases and project-list discovery. 009 FR-043 does not require a CLI command for project lists. | Update producer acceptance and distinguish host project compilation from CLI provider/CI compilation. Record 002-Q1 in ADR-0020 as FR-013 requires. |
| C7 | Medium | FR-050; `analyze.md` “needs-011” | Report fields and refusal coverage exist. Which opener supplies the exact bytes the caller stamps remains unresolved. | Settle the opener contract and require provenance over the bytes actually read, including on refusal. |
| S4 / T3 | Medium / High | FR-048; `bhn-4e7v`, `bhn-9143` | No explicit descriptor-size case; the task truncates streams without specifying whether excess stdout refuses publication. The cost deferral has a reason and trigger, but no assigned phase or bead. | Define output-overflow behavior, test it, and assign the cost prerequisite to the first phase that accepts less-trusted input. |
| S5 | Medium | FR-044/049; `bhn-jyf5` | `test_finding_secrets` explicitly allows a seeded secret in an explanation, contrary to S5. FR-044 also returns authored parameter messages without saying whether FR-049 applies. | Define one policy for authored findings that keeps secrets out; test both paths. |
| T5 / C8 | High / Low | `bhn-b52q` | Acceptance now requires the integrated smoke run, but the description still calls the helper, names a different phase doc, and only lists open stubs. The gate also misses `bhn-4lww`, labelled Phase 2. | Align description and acceptance; put the low bead under the gate or record an explicit exception. |
| T10 | Medium | `bhn-e0w`, `bhn-4e7v` | Most named cases landed. SC-001 is not explicitly tested in **every** shipped scope; SC-003/009 still lack a complete descriptor/missing-bundle recovery-message matrix. | Make the scope and refusal assertions explicit. |

**Graph and deferrals:** 33 implement children plus the unparented low bead match all 34 JSON nodes. The live graph has 113 edges vs. 109 in JSON: four `related` edges from `bhn-4lww` are missing. Sampled B9 and lint edges match; Phase 2 reaches all six swaps and all 30 other implement children in its phase, but not the low bead. Phase 3 reaches its wheel swap (`bhn-mol-s83.4`), which has a named phase, reason and verifier. `bd dep cycles` found none. C9/T11 have a Phase 2 bead but no gate obligation; IR-043 names check orchestration but no phase. The remaining high/medium fixes were present in the cited requirements or tasks.

**Checklist sample — eight unchecked → checked:** API 005/FR-027 **pass**; 008/FR-045 **partial** (decode order); 009/FR-050 **pass** for report fields, not exact-byte provenance. CEL 004/FR-031, 007/FR-030 and 010/FR-036 **pass**. Security 006/FR-047 **partial** (development opt-in); 008/FR-048 **partial** (output overflow and cost-deferral ownership).

**Send to the owner:**
- **HMAC:** HMAC-SHA256 is a reasonable internal mechanism for a per-user cache; it is not proof against another process with the same user access. Confirm the visible policy: copied caches or lost keys trigger a recompile, and read-triggered loads may create user state. Define behavior when that state cannot be written.
- **Tool lookup:** Keep installed-wheel lookup and never search the project or `PATH`. Confirm the supported development setup: requiring an explicitly selected build changes whether a source install can compile or refuses with `infra.celcheck.missing`.
- **Limits:** Confirm the 256 KiB source, 4 MiB artifacts, depth 64, 10 s compile, and 1 MiB stdout / 64 KiB stderr caps. They determine which projects load and how failures are reported; the thresholds were not validated against workloads in this review.
- **Evaluation cost:** Confirm that even local, trusted inputs can stall a load without a runtime budget. The activation list cap is not an evaluation-cost bound. Require a cost limit before any less-trusted input is admitted.
- Keep the existing FR-044 question: should a false design-parameter rule report an error and continue loading, or stop the flow?

**Next:** resolve the blockers and recheck the live graph before advancing `bhn-mol-qo1`.
