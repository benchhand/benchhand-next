---
document_type: security-review
review_type: plan
assessment_date: 2026-11-28
codebase_analyzed: benchhand-next
total_files_analyzed: 5
total_findings: 5
overall_risk: HIGH
critical_count: 0
high_count: 3
medium_count: 2
low_count: 0
informational_count: 0
owasp_categories: [A01, A03, A08]
cwe_ids: [CWE-22, CWE-59, CWE-367, CWE-345, CWE-426, CWE-400, CWE-770, CWE-532]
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
  finding_id: "Unique finding identifier (SEC-NNN) for cross-referencing and task linkage."
  location: "Artifact or code path and line number supporting the finding (path/to/artifact:line)."
  owasp_category: "OWASP Top 10 2025 category for this finding (AXX:2025-Name)."
  cwe: "Common Weakness Enumeration identifier with short name (CWE-NNN: Name)."
  cvss_score: "CVSS v3.1 base score (0.0-10.0). 9.0+=Critical, 7.0+=High, 4.0+=Medium, 0.1+=Low."
  security_task: "Security task ID for backlog tracking and remediation follow-up (TASK-SEC-NNN). Supports legacy spec_kit_task as alias."
---

<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# Plan security review: CEL rules pipeline

## Summary and scope

Resolve the trust boundaries for bundle bytes, file access and the compiler before implementation. This review covers open design findings. It compares `spec.md`, `plan.md`, `research.md`, `data-model.md` and `quickstart.md` with the CEL design decision, project principles and spec 011. Flash-Mem, the security memory index and Architecture Guard were unavailable.

A checkout and its derived files are data. They do not select executable code or grant access outside the project. Installed benchhand and configured provider packages have their own distribution trust. The host evaluates rules; `celcheck` compiles them out of process. Flow gates guide the workflow and do not authorize callers. The pipeline does not seal or release files, but its results can inform those operations.

## Findings

| ID | Severity | Category and CWE | Artifact | Problem | Fix |
| --- | --- | --- | --- | --- | --- |
| S1 | High | Unsafe assumption; CWE-345 | `spec.md:418-429`, `data-model.md:62-79`, `research.md:208-220` | A bundle's own digests and checker label establish self-consistency, not that the checker produced the payload from the selected source. The unchecked payload can inform a seal or release decision. | Require independent trust by origin before deserialization. Trust shipped package artifacts through their distribution; accept a project cache hit only with evidence that the trusted compiler produced it for that source and profile, or recompile. Bind the expected list, scope, kind and output type. Give malformed contracts and payloads stable findings. Test a self-consistent untrusted bundle. |
| S2 | High | Missing control; CWE-22, CWE-59, CWE-367 | `spec.md:509-521`, `research.md:185-191`, `research.md:289-291` | No requirement confines source, manifest, descriptor and output opens to allowed roots, handles links or non-regular files, or ties the published bundle to the source bytes compiled. The provenance guard runs after these operations. | Define roots by origin. Enforce containment when opening and publishing, including links and directory changes. Verify and compile the same bytes. Publish complete output atomically in the authorized destination. Test that derived writes cannot reach authored, sealed, released or provider files. |
| S3 | High | Missing control; CWE-426 | `research.md:192-205`, `plan.md:271-274` | The wheel lookup falls back to a repository build without identifying a trusted checkout. The version probe already executes the candidate, so it cannot establish trust. A read call can cause this launch. | Use an absolute path from the pinned installed distribution. Restrict fallback to an explicitly selected trusted development build, not the loaded project, its working directory or `PATH`. Establish trust before probing. Use direct argv, a trusted working directory and a minimal environment. Add B6 lookup and installed-wheel tests. |
| S4 | Medium | Missing control; CWE-400, CWE-770 | `spec.md:576-581`, `plan.md:90-96`, `research.md:182-205`; `docs/adr/0020-cel-rule-pipeline.md:212` | The performance estimates are not limits. Parsing, compilation, diagnostic capture and in-process evaluation can block a load. The evaluation-limit deferral does not say whose inputs may use this path. | Bound persisted input size and depth, compiler wall time and captured output. Stop a timed-out child and refuse without a partial result. Record the decision to defer evaluation cost bounds and settle the exposure boundary before accepting less-trusted inputs. |
| S5 | Medium | Missing control; CWE-532 | `spec.md:431-441`, `spec.md:552-553`, `research.md:184-188`; spec 011 `spec.md:692-701` | Findings carry diagnostics and explanations without a rule for source fragments, evaluated values or compiler stderr. The audit allowlist does not sanitize findings or other logs. | Keep codes and safe locations. Do not relay raw stderr, activation values or arbitrary source text; bound and escape authored explanations, exclude secrets and document intentional user-visible interpolation. Test with seeded synthetic secrets in source and compiler output. |

## Confirmed protections

- The compile profile forbids imports and rejects excluded constructs before the policy compiler (`spec.md:379-385`).
- Both engines verify the descriptor bytes and refuse unsupported extensions and options (`spec.md:371-378`, `spec.md:413-416`).
- A load cannot repair provider packages or fall back to an older bundle after a failed project compile. Evaluation failure is UNKNOWN (`spec.md:418-429`, `spec.md:437-438`, `spec.md:509-521`). These protections do not establish payload authenticity.

Track remediation at analyze and check the resulting tasks. No separate memory entry was written.

`| specs/002-cel-rules-pipeline/security-review.md | plan | 2026-11-28 | HIGH | C:0 H:3 M:2 L:0 | A01,A03,A08 |`
