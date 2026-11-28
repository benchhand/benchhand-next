---
document_type: security-review
review_type: plan
assessment_date: 2026-11-28
codebase_analyzed: benchhand-next
total_files_analyzed: 18
total_findings: 8
overall_risk: HIGH
critical_count: 0
high_count: 3
medium_count: 5
low_count: 0
informational_count: 0
owasp_categories: [A01, A03, A04, A06, A09]
cwe_ids: [CWE-22, CWE-59, CWE-117, CWE-180, CWE-200, CWE-345, CWE-400, CWE-532, CWE-862, CWE-770]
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

# Security review: Tool contract and middleware

**Verdict: High plan risk.** Resolve dispatch authorization, filesystem containment and sensitive metadata before the corresponding surfaces ship. The review records open design gaps; no runtime behavior was verified. Severity reflects potential impact at the planned boundaries; CVSS, ASVS and ATT&CK mappings are not assigned to unbuilt flows.

**Evidence:** [Specification](spec.md), [plan](plan.md), [research](research.md), [data model](data-model.md), [quickstart](quickstart.md), [task graph](tasks.graph.json), live task ledger, constitution, ADRs 0001/0003/0013/0017/0023, the current Finding contract, the envelope and provider protocol guides, and the 008, 009 and 010 spec branches. No Flash-Mem, project security memory or Architecture Guard integration was available. No memory capture was requested.

## Trust boundaries

| Boundary | Trust decision to document |
| --- | --- |
| MCP client → MCP edge → core chain | The edge owns the call context and dispatch surface. Treat the tool name and raw arguments as client input, even for a tool not advertised to that client. Hand malformed input to the chain only when the transport can safely address a call. |
| CLI → core chain | CLI invocation alone proves neither caller identity nor human presence. A dedicated local admin command and generic `debug call` must not carry the same authority. State what the OS or harness must enforce if an agent can spawn local commands. |
| Provider process → host → core | The host receives protocol data from another process. Validate and limit the data before it becomes a file operation or a provenance field. A reported version or code digest identifies what the provider claims; it does not attest to its integrity. |
| Build output → installed registry → dispatch | The registry and bundled schemas are trusted package artifacts. A project, provider or client must not choose registry contents, schema locations or callable bindings. |

## Findings

| ID | Severity | Evidence | Problem | Proposed fix |
| --- | --- | --- | --- | --- |
| S1 | High | [spec.md:318](spec.md#L318), [spec.md:471](spec.md#L471), [data-model.md:140](data-model.md#L140), [tasks.graph.json:76](tasks.graph.json#L76) | **Dispatch authorization (CWE-862).** T007 proves that admin tools are not listed on MCP. It does not require call-time denial when a request names an admin tool or a provider mount forwards a command. A forged or overly broad surface value must not grant access. FR-006 also equates CLI use with the user without saying what prevents a shell-capable agent from using it. | Require dispatch to reject admin access outside the dedicated local CLI route, using a context set by trusted edge code. Give T007 and specs 009, 010 and 24 denial criteria for direct MCP, generic debug and forwarded requests. State that same-identity shell callers are outside any human-only guarantee unless the owner provides an OS or harness control. Keep this separate from stage policy. |
| S2 | High | [spec.md:511](spec.md#L511), [data-model.md:87](data-model.md#L87), [research.md:179](research.md#L179), [tasks.graph.json:136](tasks.graph.json#L136) | **Filesystem containment (CWE-22, CWE-59).** The shared path scalar constrains text; it cannot constrain what a relative path resolves to. `input_file` opens and hashes bytes, and a tool may get its path from a caller or provider report. Without a containment rule, core could read or hash something outside the allowed roots under its own identity. | Require containment at file-open time for tool arguments and provenance reports, with explicit roots and a policy for links and non-regular files. Attribute externally approved inputs through a separate, explicit contract. Add refusal cases to T012 and the provider handoff, covering out-of-root and linked inputs without producing an external digest or path. |
| S3 | High | [spec.md:476](spec.md#L476), [spec.md:481](spec.md#L481), [spec.md:500](spec.md#L500), [spec.md:524](spec.md#L524), [tasks.graph.json:172](tasks.graph.json#L172) | **Sensitive data in logs or exported results (CWE-532, CWE-200).** FR-044 forbids secrets, yet audit copies a free-text refusal reason and a stamp with paths, provider metadata and a deterministic digest of all arguments, even for refused input. Arbitrary text can carry a secret, and a plain digest is not a confidentiality control for predictable values. Telemetry sees the finished envelope without a rule limiting which fields it exports. | Define separate allowed fields and sources for audit, returned provenance and telemetry. Use a bounded reason code or safe summary in audit, exclude uncontrolled provider text, and keep credentials out of tool arguments. Define a safe digest absence or projection policy for refused or sensitive input. Require T012/T015 and the later telemetry task to demonstrate that seeded secrets do not reach any of these outputs. |
| S4 | Medium | [spec.md:410](spec.md#L410), [spec.md:445](spec.md#L445), [research.md:71](research.md#L71), [plan.md:327](plan.md#L327) | **Ambiguous input before validation (CWE-180).** The plan disables SDK validation and validates a decoded JSON object. It does not say how the edge detects duplicate keys, enforces the allowed JSON number domain, or keeps the validated value identical to the value sent to the body. Schema validation cannot recover information already discarded by parsing or normalization. | Give the edge a strict JSON parsing contract and require one validated representation for policy and dispatch. Align the accepted domain with canonicalization, and define a named refusal when no canonical digest exists. Add Phase 3 edge fixtures, plus T006/T013 acceptance that later steps receive only validated arguments or sanitized refusal metadata. |
| S5 | Medium | [spec.md:476](spec.md#L476), [spec.md:483](spec.md#L483), [research.md:164](research.md#L164), [tasks.graph.json:172](tasks.graph.json#L172) | **Audit integrity overclaimed (CWE-345, CWE-117).** Appending a line does not make retained records immutable or prove that history is complete. The plan assumes local filesystem append behavior, but says nothing about permissions, concurrent writes, partial records or detecting edits. Text and control characters can also mislead downstream readers even when a JSON line parses. A flow decision record, not this history, is authoritative. | State that this is best-effort local history, not tamper evidence, unless the owner separately requires an integrity design. Require private file ownership and permissions, a trusted directory, structured serialization, and tests for concurrent appends, malformed records and visible append failure. Document retention and deletion as deliberate gaps. |
| S6 | Medium | [spec.md:445](spec.md#L445), [spec.md:452](spec.md#L452), [spec.md:541](spec.md#L541), [plan.md:273](plan.md#L273) | **Unbounded request and retained result work (CWE-400, CWE-770).** Spec 008 FR-037 to FR-040 bound each response and retain handles for the session, including reconnect. That leaves work before cutting, the number and size of saved results, and handle scope unspecified at the 011 boundary. Reporting every input violation increases this work. A read-only descriptor alone does not constrain who can read a saved result. | Have specs 24 and 008 set byte, depth, validation and concurrency budgets; cap saved bytes and handles per session and in total. Bind retrieval to the producing project and session and define a refusal when admission or storage capacity is exhausted. Preserve authorized reconnect and session expiry. Add conformance for those cases and for large accepted inputs whose findings still fit the output policy. |
| S7 | Medium | [research.md:55](research.md#L55), [data-model.md:65](data-model.md#L65), [tasks.graph.json:28](tasks.graph.json#L28), [tasks.graph.json:76](tasks.graph.json#L76) | **Registry and schema integrity (CWE-345).** TypeSpec and drift checks protect the source tree. T007 does not require packaged artifacts to be tied to the intended body, schema identity and version, or to be resolved only inside the installed package. A stale or mismatched build can therefore change validation and classification together. | Define trusted registry origin and fail startup on invalid, missing, inconsistent or out-of-package artifacts. Require packaged schema identity/version and body binding checks, local references only, and an installed-artifact smoke test. Keep compiler and generator dependencies pinned and generation drift a release check. |
| S8 | Medium | [spec.md:490](spec.md#L490), [research.md:164](research.md#L164), [tasks.graph.json:172](tasks.graph.json#L172) | **Audit disk growth (CWE-400, CWE-770).** Pruning by age only at chain start does not limit bytes on disk during a long-lived run or a busy day. Logs can exhaust the storage shared with the record, even though audit history itself is disposable. | Define a total byte budget, a rotation and pruning cadence, and the behavior when the budget or write fails. Add a long-lived acceptance case to T015 showing that the budget holds without changing a successful tool outcome. |

## Controls worth keeping

- Gates guide the workflow; they do not authenticate a client. An unknown stage refuses (FR-032, FR-039 to FR-041).
- The owner tool applies the same stage check to a stage-checked job before it starts. Generic `jobs.start` cannot start that kind of job (FR-023).
- A deleted audit must not affect decisions. Approvals and sealed outputs stay in the record (FR-045, FR-046).
- The bundled schemas come from TypeSpec and are covered by a drift check. Runtime package validation complements that check; it does not add another source (FR-003, FR-010; research R3).

At analyze, assign the high findings to the responsible spec owners and record any decision to leave human identity checks or tamper evidence outside the product guarantee. No remediation task or control was added by this review.
