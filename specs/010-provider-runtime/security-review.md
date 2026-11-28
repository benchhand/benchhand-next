---
document_type: security-review
review_type: plan
assessment_date: 2026-11-28
codebase_analyzed: benchhand-next
total_files_analyzed: 5
total_findings: 7
overall_risk: HIGH
critical_count: 0
high_count: 4
medium_count: 3
low_count: 0
informational_count: 0
owasp_categories: [A01, A03, A06, A08, A09]
cwe_ids: [CWE-59, CWE-209, CWE-345, CWE-367, CWE-400, CWE-526, CWE-532, CWE-829]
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
# Provider runtime security review

**Verdict: High risk until the plan defines who may cause execution and how the host protects artifacts, diagnostics and shared environments.** The findings describe gaps in the proposed requirements. The review does not assume the provider protocol is a sandbox or require it to add a content-hash trust step.

**Artifacts reviewed:** [Spec](spec.md), [plan](plan.md), [research](research.md), [data model](data-model.md) and [quickstart](quickstart.md). References: the [constitution](../../.specify/memory/constitution.md), [ADR-0003](../../docs/adr/0003-gates-guide.md), [ADR-0013](../../docs/adr/0013-provider-protocol.md), [ADR-0023](../../docs/adr/0023-storage-layout.md), the provider contract, the cross-spec ledger and spec 011. No prior feature security report or memory was available. Architecture Guard was not available; this is a manual plan review.

## Findings

| ID | Severity | Location | Problem | Fix |
| --- | --- | --- | --- | --- |
| S1 | High | `spec.md:275,288-293,306,409`; `research.md:120,127-132` | **Execution authority is undefined (CWE-829; A01).** A project can name a manifest, and startup can warm environments before a user calls a tool. The plan never says who authorizes the resulting installs, downloads or process starts. A same-user process can read and write project files; `outDir`, process groups and CLI access labels do not prevent that. | Separate inert discovery from the user's authority to install, warm or run code. Require authorization from outside the project before project-selected providers can execute, and keep inspection usable without it. Say that the no-write rule is a contract for trusted provider code, not a guarantee against arbitrary providers. Do not add a protocol trust step or treat flow gates as authorization. |
| S2 | High | `spec.md:243-245`; `data-model.md:163-166`; `quickstart.md:75` | **The verified bytes can change before use (CWE-59, CWE-367; A08).** A size and digest check at a reported path leaves link handling and the handoff unspecified. A later reopen can read different bytes than the check, and a non-regular file can block the check. This matters when a subsequent owner seals or releases the artifact. | In B6, require a regular file opened beneath the host-owned request directory without following links. Verify while copying to host-controlled storage, and hand off those bytes, not the original path. Reject containment, file-type or digest failures. Add link and changed-file cases; document the same verified-byte handoff for the future placement owner. |
| S3 | High | `spec.md:231,242,274,307`; `research.md:120,172`; `quickstart.md:159` | **Diagnostic forwarding can expose secrets (CWE-209, CWE-532; A09).** Raw stderr tails, log notifications and build output can reach logs, progress, envelopes or the terminal. Client log opt-in and the byte cap do not make those messages safe. | Require structured, bounded diagnostic messages at each sink and define what may be disclosed. Keep raw provider and build output out of client and persistent surfaces by default, or filter it before either sink. Use synthetic secret markers to check stderr, protocol logs, build progress, findings and CLI output. |
| S4 | High | `spec.md:269,277-278,283,306`; `research.md:93-97,114` | **Environment reuse can select the wrong bytes (CWE-345; A08).** The key covers the interpreter, platform and resolved dependencies, but not the pinned files stored under that key. Two manifests with the same dependency set can require different files. Prebuilt reuse checks a marker, and `admin` can administer an environment without a rule for shared copies. | Key reuse on the complete build inputs, including the expected names and digests of pinned files, or store those files in separately keyed immutable storage. Specify what proves a ready or prebuilt copy matches and keep provider-admin changes out of shared copies. Add two providers with equal dependencies but different pinned bytes, and verify isolation on reuse. |
| S5 | Medium | `research.md:92-97,172`; `spec.md:230,269,283` | **Builder subprocesses inherit broader authority than providers (CWE-526, CWE-829; A03).** R17 passes the server's environment to the builder. R9 gives no rule for interpreter or tool lookup, dependency source selection, integrity of the locked distributions, or when package build code may run. Exact version pins do not authenticate distribution bytes. | Add a builder policy for trusted executables and dependency sources, validation of lock contents and wheel hashes for built-ins, and authorization for source builds. Give subprocesses their own allowlist; scope any required proxy credentials to the downloader rather than inheriting the server environment. Apply containment checks to manifest lock paths and the later policy contribution path before reading them. |
| S6 | Medium | `spec.md:232,252-257,275-278,283`; `research.md:24,96,114,120` | **Frame limits do not bound the rest of the work (CWE-400; A06).** Builds, lock waits, downloads and warm-up fan-out have no stated limits. The hook timer excludes the build wait, and a write or slow progress consumer can block the thread that needs to enforce a timeout. | Give B6 and B8 bounded, cancel-aware queues and waits, including build execution, lock waits, download time and size, and concurrent warm-ups. Keep process termination independent of protocol writes and callbacks. Add bounded-failure cases for an unread pipe and an unfinished warm-up, including cleanup of partial files. |
| S7 | Medium | `spec.md:265,352`; `research.md:139-142`; `plan.md:295` | **The digest has no stated level of assurance (CWE-345; A08).** A provider supplies an optional `codeDigest`, and the plan says the fact cache keys on it. The host does not independently verify it. Missing or self-reported digests cannot by themselves prove that code is unchanged or that evidence is authentic. | Treat the field as reported provenance, not attestation. Set a conservative fact-cache rule for absent or untrusted digests. Require seal and release consumers to verify the artifact bytes and manifest digests they actually use. Do not add a provider launch hash gate. |

## Controls already specified

The protocol bounds frame size and shape and caps in-flight calls. Process groups and supervisor ownership constrain ordinary process failures. The manifest supplies expected digests for pinned downloads, and a mismatch stops the build. The CLI mount uses spec 011's descriptors and does not register the admin descriptor on MCP. Preserve those controls while fixing the gaps above.

Carry the fixes into analyze and then the owning blocks. Recheck their acceptance criteria once the task graph exists. No runtime probes were run and no findings were recorded outside the review artifacts.
