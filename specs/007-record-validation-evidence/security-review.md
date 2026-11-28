---
# SPDX-FileCopyrightText: 2026 Sjors Robroek
# SPDX-License-Identifier: MPL-2.0
document_type: security-review
review_type: plan
assessment_date: 2026-11-28
codebase_analyzed: benchhand-next, spec 007
total_files_analyzed: 5
total_findings: 5
overall_risk: HIGH
critical_count: 0
high_count: 1
medium_count: 4
low_count: 0
informational_count: 0
owasp_categories: [A01, A06, A08]
cwe_ids: [CWE-22, CWE-59, CWE-209, CWE-400, CWE-426, CWE-532, CWE-367, CWE-770]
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

# Security review: Record validation and evidence

## Executive summary

The plan draws the right distinction between staged scratch and sealed evidence. It does not yet say how a reader ensures that the bytes it verifies are the bytes it judges and digests. That matters because the result can authorize a freeze. The other gaps are incomplete input reporting, unsafe diagnostic text, project-driven resource use, and the inherited Git subprocess boundary. The findings describe design gaps.

## Artifacts and trust boundaries

Reviewed [spec](spec.md), [plan](plan.md), [research](research.md), [data model](data-model.md) and [quickstart](quickstart.md). Cross-checked the [constitution](../../.specify/memory/constitution.md), [storage ADR](../../docs/adr/0023-storage-layout.md), cross-spec ledger, specs 003 and 011, and the current record/evidence reader and contracts. The trusted edge selects a project. Its documents, links, Git metadata and claimed evidence are inputs to check, not proof of acceptance. Spec 003 owns sealed storage; spec 011 owns the call chain and its logging. No new external dependency, provider, credential store or authentication surface is proposed. Flash-Mem, a local security memory index and Architecture Guard were unavailable; the review used repository artifacts.

## Findings

| ID | Severity | Location | Problem | Fix |
| --- | --- | --- | --- | --- |
| S2 | High | [spec.md:247](spec.md#evidence-paths), [spec.md:299-301](spec.md#sealed-and-staged-check-results), [research.md:151-158](research.md#r8-evidence-cells-and-the-path-rules-fr-010-to-fr-013); `record/evidence/reader.py:165-191` | The plan says which path is allowed and which manifest to cite, but not that hashing, parsing and crediting must use the same verified bytes. The current reader checks a seal and later reopens the result for parsing. A change between reads can leave a verdict bound to different bytes. The proposed shared location check also does not define regular-file and link handling for validation, which runs without the chain in Phase 2. CWE-22, CWE-59, CWE-367. | In B4/B10 specify the project-relative path and file-type checks before use; preserve spec 003's no-symlink sealed-reader rule. Through the shared reader, credit a check only after its manifest hash, payload hashes, sealed version and build binding agree. Parse the verified bytes and form the acceptance inventory from those same bytes, without a fingerprint memo. Refuse and name mismatches or a read that changes. Add acceptance cases for an unstable read, a mismatched version, a link and a nonregular file. |
| S1 | Medium | [plan.md:304](plan.md#spec-011-conformance), [data-model.md:105-110](data-model.md#phase-3-tool-contracts-new) | The conformance row names record files, packet manifests and the ledger. It does not cover the loaded flow, shipped scope table if used, packet payloads or artifacts the reader opens while verifying a digest. An incomplete input report can yield indistinguishable stamps for calls whose governing inputs differ. | Add a B12 acceptance case for each tool that reconciles the spec 011 FR-051 input report with what the reader opened. Use its project paths and `package` root, as applicable. Let the chain stamp those reports; do not add an audit or provenance writer here. |
| S3 | Medium | [spec.md:232](spec.md#the-verification-matrix), [spec.md:244](spec.md#evidence-paths), [spec.md:281-282](spec.md#every-new-rule); `record/evidence/path_judge.py:66-75` | Criteria-drift findings require both texts and evidence findings name the supplied path. Subprocess failures can carry raw stderr. Spec 011 excludes free text from audit and telemetry, but that does not protect the client-facing findings or other diagnostics. Record text, host paths and subprocess output can contain private data. CWE-209, CWE-532. | In FR-004, FR-010 and FR-025, require stable codes, safe project-relative locations and subject IDs, with a bounded, escaped comparison that does not expose secrets or host paths. Keep raw exception and subprocess output out of returned findings and logs. Add a synthetic secret and host-path case at the returned and saved-result boundary, separate from 011's audit test. |
| S4 | Medium | [plan.md:38-40](plan.md#technical-context), [plan.md:69-70](plan.md#technical-context), [spec.md:282-283](spec.md#every-new-rule) | The lamp-arm latency estimate does not bound the records that users open. CSV and YAML parsing, directory walks, file hashing and Git output can consume resources before the chain limits the result. A synchronous validation or assessment call can monopolize the server without sending a malformed input. CWE-400, CWE-770. | Give B3/B4/B10 measurable per-file and per-call work bounds or cite the owning reader's limits. Define a named finding and a non-pass outcome on exhaustion, with no partial digest. Include an oversized matrix and a wide evidence tree in acceptance. Keep MCP request and result limits in specs 011 and 008. |
| S5 | Medium | [plan.md:38-40](plan.md#technical-context), [research.md:153-164](research.md#r8-evidence-cells-and-the-path-rules-fr-010-to-fr-013); `record/evidence/path_judge.py:40-42` | Assessment inherits a `git` call resolved through `PATH` and the parent environment. The plan does not specify the trusted executable or how to prevent inherited repository overrides from redirecting a tracking judgment away from the selected project. Fixed arguments and no shell help but do not establish which repository answered. CWE-426. | Add a task with the shared storage path owner to specify executable resolution, the environment and worktree checks for the read-only Git observation. Bound output and execution time. On failure or a mismatched worktree, report a named finding and preserve the existing refusal for unmanaged citations. |

## Controls to preserve

- FR-013 leaves the Git check outside `record.validate`; the shared path rule still applies. The plan adds no shell or provider command surface.
- FR-034 and FR-035 require a sealed path and manifest digest and keep staged results out of accepted evidence. S2 strengthens the reader without changing that decision or the prototype digest encoding.
- FR-037 delegates label collisions to spec 003. The evidence tool must not guess which seal to read when labels collide, as noted in C2.
- FR-028 leaves audit, telemetry, input validation and stage checks with spec 011. Gate rules guide the workflow; they are not authorization controls.

Carry S2 into analyze before planning B4 and B10. No task-level review or memory capture was performed.
