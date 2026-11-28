<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

---
document_type: security-review
review_type: plan
assessment_date: 2026-11-28
codebase_analyzed: benchhand-next
total_files_analyzed: 14
total_findings: 5
overall_risk: HIGH
critical_count: 0
high_count: 1
medium_count: 3
low_count: 1
informational_count: 0
owasp_categories: [A01, A03, A05, A06, A08, A09]
cwe_ids: [CWE-22, CWE-59, CWE-116, CWE-345, CWE-400, CWE-532, CWE-829]
asvs_requirements: []
mitre_techniques: []
field_summaries:
  document_type: "Always 'security-review'. Allows indexers to skip non-review documents."
  review_type: "Which command generated this document: audit, branch, staged, plan, tasks, followup, or export."
  assessment_date: "ISO 8601 date the review was performed (YYYY-MM-DD)."
  overall_risk: "Highest severity tier with active findings (CRITICAL, HIGH, MEDIUM, LOW, INFORMATIONAL), or NONE when no active findings exist."
  critical_count: "Number of Critical findings (CVSS 9.0-10.0)."
  high_count: "Number of High findings (CVSS 7.0-8.9)."
  medium_count: "Number of Medium findings (CVSS 4.0-6.9)."
  low_count: "Number of Low findings (CVSS 0.1-3.9)."
  informational_count: "Number of Informational findings."
  owasp_categories: "OWASP Top 10 2025 categories (A01-A10) that have at least one finding."
  cwe_ids: "CWE identifiers referenced in this document."
  asvs_requirements: "ASVS v4.0 requirements mapped to findings."
  mitre_techniques: "MITRE ATT&CK techniques applicable to findings."
  field_summaries: "Schema documentation for security review metadata."
  finding_id: "Unique finding identifier (SEC-NNN) for cross-referencing and task linkage."
  location: "Artifact or code path and line number supporting the finding (path/to/artifact:line)."
  owasp_category: "OWASP Top 10 2025 category for this finding (AXX:2025-Name)."
  cwe: "Common Weakness Enumeration identifier with short name (CWE-NNN: Name)."
  cvss_score: "CVSS v3.1 base score (0.0-10.0). 9.0+=Critical, 7.0-8.9=High, 4.0-6.9=Medium, 0.1-3.9=Low."
  security_task: "Security task ID for backlog tracking and remediation follow-up (TASK-SEC-NNN). Supports legacy spec_kit_task as alias."
---

<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# Security plan review: Assembly structure and steps

**Verdict: Update the plan before implementation.** Bind release acceptance to the exact sealed artifact and its allowed contents. The Phase 2 library does not itself release a file or start a provider. These are open design findings, not verified vulnerabilities. No earlier acceptance of these gaps was identified in the review context.

## Artifacts and boundaries

Reviewed the [specification](spec.md), [plan](plan.md), [research](research.md), [data model](data-model.md), [quickstart](quickstart.md), constitution, `AGENTS.md`, design plan, ADR-0021, spec 003's specification, spec 011's specification and plan, and the assembly and common TypeSpec contracts. The cross-spec ledger and 011 conformance checklist supplied decision context. Flash-Mem and Architecture Guard were unavailable. No memory was written.

Phase 2 receives authored record data and sealed legacy data and derives roles, order findings and evidence. Phase 4 renders author-controlled text and accepts outputs from an out-of-process CAD provider. Release publishes a subset of the sealed output. Spec 011 owns tool-call validation and telemetry. Spec 003 owns the storage, seal and manifest boundary. This review assigns assembly-specific controls to their consumers rather than proposing another middleware chain.

## Findings

| ID | Severity | Type | Evidence | CWE | Problem and impact | Proposed fix |
| --- | --- | --- | --- | --- | --- | --- |
| S1 | High | Missing integrity control | [spec.md:437](spec.md#L437), [spec.md:496](spec.md#L496), [spec.md:499](spec.md#L499), [spec.md:502](spec.md#L502), [research.md:174](research.md#L174) | CWE-345 | `cad.product_exports` fingerprints design inputs. That does not certify the bytes being released. FR-050 names only a missing file and context or tooling occurrences, while the scene also contains findings, envelopes and construction. The plan does not say how release rejects scene-only content or omitted shipping items in an otherwise present file. The consequence is publishing private working geometry or an incomplete deliverable. | In the Phase 4 producer and release handoff, verify the exact release input via spec 003's sealed manifest and byte hash. Reconcile read-back contents with the allowlist of expected shipping occurrences from the same sealed record. Refuse an absent, substituted or incomplete product and any scene-only content, whether hidden or visible. Do not release the scene as a separate attachment. |
| S2 | Medium | Missing resource control | [spec.md:338](spec.md#L338), [spec.md:364](spec.md#L364), [plan.md:77](plan.md#L77), [research.md:203](research.md#L203) | CWE-400 | The plan rejects cycles and estimates work on a small fixture. It sets no limits on valid nesting depth, step and occurrence counts, or total retention references. Materializing full paths for every deeply nested group can make total work and output grow faster than the record. Truncating a tool result later does not bound this work. | Define a resource budget and named refusal before graph expansion and provider work. Use iterative traversal or an explicit depth limit. Add coverage for a deep acyclic tree and a large but valid reference set, including whether partial output may be used after refusal. |
| S3 | Medium | Trust-boundary gap | [spec.md:401](spec.md#L401), [spec.md:453](spec.md#L453), [spec.md:473](spec.md#L473), [plan.md:283](plan.md#L283) | CWE-116, CWE-532 | The requirements say checks do not read instructions. They do not say how the guide, assembly sheets, viewer, CAD labels and findings treat authored text or source references. These can contain text that a renderer interprets or sensitive values that diagnostics should not repeat. | Give the Phase 4 consumers output-specific encoding and a plain-text requirement for instructions, labels and finding text. Treat source references as data, not instructions. Do not copy raw instructions, credential-bearing source references or host paths into shared logs or public manifests. Reuse spec 011's logging and finding boundaries. |
| S4 | Medium | Path-boundary gap | [data-model.md:123](data-model.md#L123), [research.md:217](research.md#L217), [quickstart.md:121](quickstart.md#L121), [contracts/record/common.tsp:115](../../contracts/record/common.tsp#L115) | CWE-22, CWE-59 | R12 says the sealed upgrade works in memory, but neither it nor the review-copy procedure states how the reader handles a legacy path that resolves outside its selected root. A fixed record name or a relative-path pattern does not establish symlink containment. | With C1, give the sealed reader and phase-review fixture preparation an explicit rooted read boundary. Reuse storage path controls, reject symlink or other out-of-root resolution, and verify sealed originals remain unchanged. Keep 006's upgrade a transformation of supplied text. Do not revive live apply or have 006 dereference authored source paths. |
| S5 | Low | Supply-chain traceability gap | [plan.md:66](plan.md#L66), [research.md:58](research.md#L58), [research.md:232](research.md#L232) | CWE-829 | The pinned oracle is local, but the plan refers to PR diffs for post-pin cases without identifying the immutable source revision for every imported case. This makes the fixture's origin harder to verify. The plan does not propose running remote scripts, which keeps the risk low. | Record the exact reviewed merge revisions for #333, #334 and #337. Port only reviewed cases with license and privacy checks. Run regression tests on local fixtures without fetching or executing prototype code. Leave provider subprocess and installation controls with the provider runtime. |

## Controls already specified

FR-011 refuses cyclic and unknown nesting. FR-027 keeps instructions out of engineering checks. FR-035 and FR-048 distinguish what ships from the check scene and explicitly prohibit releasing the scene. R12 specifies an in-memory upgrade for sealed records. Blocks B1 to B6 introduce no provider process or new third-party runtime dependency. These controls reduce exposure but do not resolve S1 to S5.

## Follow-up

Address S1 in the release and export handoffs at analyze. Give each remaining finding a plan or task owner, then perform the task-level security pass against the actual graph. No durable memory capture is proposed without approval.

Proposed index row: `| specs/006-assembly-structure/security-review.md | plan | 2026-11-28 | HIGH | C:0 H:1 M:3 L:1 | A01,A03,A05,A06,A08,A09 |`
