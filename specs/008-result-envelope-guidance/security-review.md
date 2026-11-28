---
document_type: security-review
review_type: plan
assessment_date: 2026-11-28
codebase_analyzed: benchhand-next
total_files_analyzed: 5
total_findings: 6
overall_risk: HIGH
critical_count: 0
high_count: 3
medium_count: 3
low_count: 0
informational_count: 0
owasp_categories: []
cwe_ids: [CWE-20, CWE-22, CWE-59, CWE-200, CWE-312, CWE-400, CWE-862]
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
  cvss_score: "CVSS v3.1 base score (0.0-10.0). 9.0+=Critical, 7.0+=High, 4.0-6.9=Medium, 0.1-3.9=Low."
  security_task: "Security task ID for backlog tracking and remediation follow-up (TASK-SEC-NNN). Supports legacy spec_kit_task as alias."
---

<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# Security review: Result envelope and guidance

## Executive summary

Resolve handle access, secret handling and retention limits before B6. These are plan gaps, not verified vulnerabilities in shipped code. A local, single-user project still needs to distinguish its own results from those of another project in the same process.

## Artifacts and trust boundaries

Reviewed the [spec](spec.md), [plan](plan.md), [research](research.md), [data model](data-model.md) and [quickstart](quickstart.md) against the constitution, ADRs 0011, 0017, 0018 and 0023, the finding and flow contracts, spec 011 and the cross-spec ledger. Flash-Mem, feature security memory and Architecture Guard were unavailable. This review used repository context and wrote no memory.

The MCP edge accepts role, unit and handle values. The guide combines maintained Markdown, engine state and authored project data. Providers and record parsing can supply diagnostic text and artifact paths. B6 retains whole envelopes in memory and replay arguments in the project database. Those stores can hold data that was not shown in the bounded result.

## Findings

All findings are open. Severity describes the impact if the plan omits the control.

| ID | Severity | Evidence | Problem | Fix |
| --- | --- | --- | --- | --- |
| S1 | High | [spec.md:287-288](spec.md#bounded-results), [data-model.md:83-84](data-model.md#result-envelope), [research.md:200-212](research.md#r12-the-retrieve-handle-and-the-result-store-question-q5) | **CWE-862.** A process token and result and part numbers identify saved data. They do not authorize a read. Same-process reconnects and stale lookups can return results or arguments, but no check binds either lookup to the original project and authorized caller. | Bind FR-039/040 lookups to the owning project and caller scope at the MCP edge. Keep authorized reconnects working. Use opaque, independent handles and the same refusal for unknown and out-of-scope handles. Test both live and expired lookups across a project switch. |
| S2 | High | [spec.md:280-281,288](spec.md#functional-requirements), [research.md:124-130,203-209](research.md), [data-model.md:199](data-model.md) | **CWE-200, CWE-312.** Parser errors quote offending input and replay rows save original arguments. Both can contain sensitive values. Ignoring the database in git does not keep a stored value out of a refusal, log or later result. | Redact sensitive diagnostics before storage, logging or output. Define which replay fields may be stored and returned. Require private permissions and finite retention. If redaction makes the call unusable, offer manual recovery. Test that sensitive inputs are absent from the output and saved row. |
| S4 | High | [plan.md:47-50](plan.md#technical-context), [research.md:199-205](research.md#r12-the-retrieve-handle-and-the-result-store-question-q5), [spec.md:285-289](spec.md#bounded-results) | **CWE-400.** The wire cap does not cap retained memory or disk. Repeated large results can grow both until ordinary calls fail. | Give B6 per-result and per-session storage limits, finite replay retention and a defined refusal at capacity. State any lifetime exception in FR-040. Test capacity, failure cleanup and which previously issued handles remain usable. |
| S3 | Medium | [research.md:20-22,252-257](research.md), [data-model.md:196-201](data-model.md), [`contracts/flow/flow.tsp:73-75`](../../contracts/flow/flow.tsp#L73) | **CWE-22, CWE-59.** The guide resolves a flow-supplied path and returns the file or section as text. The plan names `guides/` but does not require containment for a path or symlink that resolves elsewhere. | Require B5 to enforce containment under the trusted guide root at open time. Resolve the file and heading separately. Return a coded refusal for invalid paths. Test containment for fragments and tool notes, including symlinks. |
| S5 | Medium | [spec.md:287-288](spec.md#bounded-results), [research.md:203-209,230-232](research.md) | **CWE-20.** A replay suggestion treats a tool and arguments from disposable state as actionable. That row is not proof the same call is valid in the current context. The original call may write or require new approval. | Retrieval must never dispatch the replay. Check the current project, registered descriptor, surface and argument contract before suggesting a call. Require manual recovery when fresh user input or approval is needed. Test invalid metadata and stale write or admin suggestions. |
| S6 | Medium | [spec.md:239,252,280-281](spec.md#functional-requirements), [research.md:124-130,252-265](research.md) | The agent is told to follow the guide's next action. Free-form record values, provider text and parser excerpts can be mistaken for maintained instructions or gate decisions. | Label and bound untrusted strings as diagnostic data in B2/B5. Source steps from approved fragments and next actions from the engine or registry. Preserve the separate user approval. Test that instruction-like diagnostic text adds no action. |

## Confirmed boundaries

- Both tools are `read`, `none` and `sync`. The plan adds neither subprocess execution nor a third-party dependency ([plan.md:42-45,241-248](plan.md#tool-descriptors)). Spec 010 owns provider execution. Artifact and diagnostic paths remain references, not authority to open files outside their intended roots.
- Neither the replay table nor a retrieved page is a source of seal or release evidence. The design keeps saved results out of the authored record and reuses spec 011's chain ([plan.md:335-342](plan.md#spec-011-conformance); ADR-0023).
- Check the B2, B5 and B6 security criteria once the tasks exist. This review does not amend the plan or create tasks.
