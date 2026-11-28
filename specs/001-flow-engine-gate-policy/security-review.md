---
document_type: security-review
review_type: plan
assessment_date: 2026-11-28
codebase_analyzed: benchhand-next
total_files_analyzed: 5
total_findings: 5
overall_risk: HIGH
critical_count: 0
high_count: 2
medium_count: 3
low_count: 0
informational_count: 0
owasp_categories: [A01, A06, A08]
cwe_ids: [CWE-22, CWE-59, CWE-209, CWE-362, CWE-367, CWE-400, CWE-532]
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
  cvss_score: "CVSS v3.1 base score (0.0-10.0). 9.0+=Critical, 7.0-8.9=High, 4.0-6.9=Medium, 0.1-3.9=Low."
  security_task: "Security task ID for backlog tracking and remediation follow-up (TASK-SEC-NNN). Supports legacy spec_kit_task as alias."
---

<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# Security plan review: Flow engine and gate policy

## Executive summary

Resolve the project file boundary and the consistency of approval writes before implementing B4, B5 or B9. This review identifies design gaps in the plan. It does not verify vulnerabilities in built code. Severity reflects the plausible effect on project data and workflow availability, without a CVSS score for unbuilt behaviour.

## Scope and trust boundaries

Reviewed [spec.md](spec.md), [plan.md](plan.md), [research.md](research.md), [data-model.md](data-model.md), and [quickstart.md](quickstart.md), with the constitution and specs 002, 003, 007, 008 and 011 as boundary references. Flash-Mem, repository security memory, and Architecture Guard were unavailable. No task graph was reviewed.

- MCP requests reach the engine through 011. Policy changes are CLI admin calls. Gates guide cooperation and do not authenticate callers or prevent direct edits ([ADR-0003](../../docs/adr/0003-gates-guide.md)); this review preserves that scope.
- Project records, policy, and sealed evidence enter through the record and storage services. Provider rules enter as data with verified CEL bundles (`plan.md:43-55`, `research.md:185-193`).
- The 001 plan adds no subprocess, credential transport or provider installation. The compiler pin and bundle verification belong to 002, and provider discovery and process isolation belong to 010. Keep contributions as data in 001.

## Open findings

| ID | Severity | Category | Evidence and problem | Proposed fix |
| --- | --- | --- | --- | --- |
| S1 | High | Integrity of writes; CWE-362 | `spec.md:287,305,334`, `research.md:113-130,195-205`. A transition can write a decision, the stage and a frozen marker. A policy change writes the policy and a decision. The plan orders writes without defining what remains after failure or overlap, even when one person uses the CLI and MCP at the same time. A partial write can leave a decision or policy that no longer matches the record. | Use a single project write boundary agreed with 003 and 016. Define how conflicts refuse and how failure recovers without an effective unrecorded relaxation or a marker without its approval. Add a failure-between-writes case and an overlapping-call case in B4, B5 and B9 as applicable. |
| S2 | High | File boundary; CWE-22, CWE-59 | `plan.md:288-295`, `research.md:185-205`. The flow reads record paths, provider assets and sealed citations, then writes project files. The plan names readers and writers but leaves their containment rules implicit. Spec 011 FR-065 protects provenance hashing. It runs too late to protect an earlier read by the tool or a service write. | Require reads through the owning project's or provider package's confined file API. Refuse escapes and nonregular file targets. For project writes, require safe parent resolution and prevent replacement through a symlink. Add storage-boundary cases for an escaped read and a symlinked write target. |
| S3 | Medium | Resource use; CWE-400 | `spec.md:271,329`, `plan.md:94-97`, `research.md:77-95`. The loader parses YAML twice and aggregates diagnostics. CEL runs over record collections. Timing estimates for normal inputs place no limit on input size, YAML nesting depth or rule cost. | Set limits for input size and depth, diagnostics, and aggregate CEL work. Cite 002 for limits the adapter enforces. Define a named refusal on exhaustion before state changes, and verify that a legitimate shipped flow fits the limits. |
| S4 | Medium | Diagnostic disclosure; CWE-209, CWE-532 | `spec.md:271,322-324`, `research.md:79-84`, `data-model.md:177`. A location diagnostic keeps a source line and caret. The plan says little about who receives the source line, offending value or host path. Spec 011 FR-066 constrains audit, provenance and telemetry, but it does not redact the caller's finding text or ordinary exception logs. | Specify a safe location and excerpt rule with 008. Use project-relative or named-root paths and keep excerpts bounded and redacted. Keep raw parser exceptions and source lines out of logs. Cover a synthetic sensitive value in both the finding and log acceptance. |
| S5 | Medium | Evidence consistency; CWE-367 | `spec.md:334`, `research.md:195-205`. Hashing actual bytes avoids a stale fingerprint memo. The plan does not require assessment and digest to refer to the same verified version and cited content through the marker write. A change after assessment can disconnect the recorded digest from what was assessed. | Bind assessment, manifest identity and evidence digest to the same verified snapshot using 003's reader and 007's assessment. Refuse if the verified identity or content changes before commit. Include a case where cited bytes change between assessment and marker publication. |

## Confirmed controls in the plan

- FR-027 and FR-034 forbid `auto` for design freeze and release and require a finding for an `auto` decision on either. The release approval route remains a separate correctness finding ([C1](critique.md#product-lens)).
- FR-005 requires verified rule bundles, and FR-045 refuses an unevaluable stage condition. The plan's unavailable CEL adapter also refuses rather than evaluating unchecked expressions (`research.md:89-98`).
- FR-047 requires hashing cited bytes and leaves no frozen marker when assessment refuses. The settled storage ledger additionally requires refusing missing bytes or a label collision. S5 covers consistency when reads succeed but content changes.
- FR-050 keeps policy writes off MCP; spec 011 owns the admin routing. Audit remains best effort and is never a decision input (FR-055; spec 011 FR-046).

## Follow-up

Carry these gaps into analyze and verify their task coverage after tasks are written. Security remediation and implementation were outside this review.

Suggested memory-index entry, not stored:

| Report | Type | Date | Risk | Counts | OWASP |
| --- | --- | --- | --- | --- | --- |
| `specs/001-flow-engine-gate-policy/security-review.md` | plan | 2026-11-28 | HIGH | C:0 H:2 M:3 L:0 | A01, A06, A08 |
