---
# SPDX-FileCopyrightText: 2026 Sjors Robroek
# SPDX-License-Identifier: MPL-2.0
document_type: security-review
review_type: plan
assessment_date: 2026-11-28
codebase_analyzed: benchhand-next
total_files_analyzed: 5
total_findings: 7
overall_risk: HIGH
critical_count: 0
high_count: 3
medium_count: 4
low_count: 0
informational_count: 0
owasp_categories: []
cwe_ids: [CWE-22, CWE-59, CWE-73, CWE-367, CWE-400, CWE-426, CWE-532, CWE-770, CWE-862]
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

# Plan security review: CLI, setup and doctor

**Verdict: Address the high findings before implementation.** Project configuration, setup consent and diagnostic output need explicit trust rules. These are design gaps, not verified vulnerabilities; severity describes their impact if left unaddressed.

## Scope and boundaries

Reviewed [spec](spec.md), [plan](plan.md), [research](research.md), [data model](data-model.md) and [quickstart](quickstart.md). Compared them with the constitution, spec 011's chain, spec 010's provider manifest boundary, the storage plan and the FreeCAD ADR. Flash-Mem, the local security memory index and Architecture Guard were unavailable. No code was executed to probe the design.

The CLI accepts arguments, stdin, project and user configuration, discovered manifests and machine state. The provider host calls external processes. Setup also fetches software and writes user state. MCP clients can read doctor results; setup and policy changes stay on the CLI. A CLI process running as the user does not prove human presence.

## Findings

### S1: Project settings have no explicit execution authority boundary

**High. CWE-862, CWE-73.** [Spec:532](spec.md#functional-requirements), [research:233](research.md#r12-provider-subcommands-phase-4), spec 010 `plan.md:209`. Project settings override the user's, and `ProviderSettings` includes manifest locations. The plan does not say whether opening a newly acquired project authorizes its provider manifests. If discovery accepts those settings as trusted, launching the server or warming up can run project-selected code with the user's rights.

**Fix:** In FR-061/B1 and the spec 010 discovery handoff, distinguish selection among trusted installed providers from registration of executable manifests. Require user-controlled authorization before a project can add an executable manifest. Resolve authorized paths under their configured roots before launching. This does not add a provider-protocol trust step. Test that a foreign project's provider remains unstarted without authorization.

### S2: Setup consent is not bound to the reviewed plan

**High. CWE-367.** [Spec:395](spec.md#functional-requirements), [research:166](research.md#r8-setup-and-consent), [data model:87](data-model.md#setup-input-and-result). The first call prints steps and sources; the second gets consent flags. A changed project root, branch, download target or package step could expand what setup does without another prompt. The effects include system package actions and the main-line field used by spec 003's seal rule.

**Fix:** In FR-032/FR-033 and B5, bind approval to the reviewed steps, destinations, branch and pinned download identity. Revalidate them before applying; refuse with a replan if they differ. Apply the same check to `--yes` for the current invocation. Keep path and branch checks in the owning services.

### S3: Diagnostics can disclose raw input

**High. CWE-532.** [Spec:305](spec.md#functional-requirements), [spec:549](spec.md#functional-requirements), [data model:65](data-model.md#doctor-input-and-report), [research:101](research.md#r5-output). Required offending values and free-text facts and fixes can disclose secrets in malformed config, debug arguments, compiler errors or host information. Spec 011 minimizes audit, stamps and telemetry; that does not make CLI stderr or doctor payloads safe to share.

**Fix:** Amend FR-007, FR-021 and FR-063 to preserve codes, safe locations and actionable fixes without copying secret-bearing values, source text, raw subprocess output or full host paths. Allowlist safe doctor facts and use project-relative or approved abbreviated locations. Add seeded-secret cases for text, JSON, stderr and MCP results alongside spec 011's audit cases.

### S4: Verified downloads still need contained installation

**Medium. CWE-22, CWE-59, CWE-367.** [Spec:402](spec.md#functional-requirements), [plan:399](plan.md#cross-spec-interfaces-and-mismatches). The pinned SHA-256 covers download integrity. It does not define how extraction handles path escapes or links, whether a destination can redirect writes, or when an interrupted install can become visible to another run.

**Fix:** Make B12's spec 28 handoff require private staging, confined extraction, rejection of unsafe links and atomic publication of verified contents. Clean up failed staging without replacing a working install. Test containment and interrupted publication in addition to the digest mismatch.

### S5: Compiler path and executable trust are underspecified

**Medium. CWE-22, CWE-59, CWE-426.** [Spec:443](spec.md#functional-requirements), [research:197](research.md#r9-rules-compile). The compile body walks a caller-selected root, emits sibling bundles and falls back to a repository-built binary. Spec 011's input provenance rule does not by itself confine recursive reads, compiler writes or binary lookup.

**Fix:** In B7 and the spec 002 handoff, keep traversed inputs and output parents under an authorized root, including during writes. Use the installed pinned binary or a trusted development build, not a binary selected by the provider tree or current directory. Add refusals for a link that leaves the root and for an untrusted fallback.

### S6: Plain doctor has no safe probe budget

**Medium. CWE-426, CWE-400.** [Spec:366](spec.md#functional-requirements), [research:154](research.md#r7-the-doctor-service), [research:249](research.md#r13-proving-that-plain-doctor-writes-nothing-and-uses-no-network). R7 allows version subprocesses, and FR-025 describes a failed import. Neither limits which executables or imports can run. R13 patches Python sockets and compares before/after snapshots; it cannot observe network calls by children or transient writes.

**Fix:** Specify which checks use passive inspection and which can run a known local probe. Bound probe time and output, leave provider imports out of core and report a named finding on timeout. Observe writes and network attempts across the child process tree for SC-003.

### S7: Setup and compilation have no documented work limits

**Medium. CWE-400, CWE-770.** [Spec:402](spec.md#functional-requirements), [research:197](research.md#r9-rules-compile). No transfer deadline or size budget is named. The compile root has no stated limit on traversal, input size or compiler work. Spec 011's argument budget limits the request, not the work behind a path.

**Fix:** Set time and byte limits at the spec 28 and spec 002 boundaries, including extracted size and number of lists. Reuse them in B12 and B7. Require an actionable finding and cleanup for the affected step while other approved setup steps continue.

## Controls already in the plan

- Admin operations stay on the CLI. Spec 011 owns dispatch, audit and provenance. Spec 001 refuses `auto` for freeze and release.
- Downloads use a platform-specific supported list and a pinned digest. The plan has no direct seal or release mutation; setup delegates the main-line write and managed files to spec 003.
- Read-only commands derive from registered read descriptors. The provider host contract constrains mount effects; [C8](critique.md#c8-task-ownership-is-missing-or-ambiguous) identifies the task handoff.

Record the fixes during analysis and verify task coverage after the tasks step. No security memory was stored.
