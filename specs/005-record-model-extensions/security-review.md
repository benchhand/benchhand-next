<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

---
document_type: security-review
review_type: plan
assessment_date: 2026-11-28
codebase_analyzed: benchhand-next
total_files_analyzed: 5
total_findings: 6
overall_risk: HIGH
critical_count: 0
high_count: 2
medium_count: 4
low_count: 0
informational_count: 0
owasp_categories: [A01, A03, A06, A08]
cwe_ids: [CWE-20, CWE-22, CWE-59, CWE-209, CWE-362, CWE-367, CWE-400, CWE-494, CWE-770]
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

# Plan security review: Record model extensions

**Verdict: fix before implementation.** The plan leaves project file containment to inference and does not define how approval consumers treat an unverified manifest hash. All findings are open design gaps. This review covers the plan only.

**Plan artifacts reviewed**: [spec](spec.md), [plan](plan.md), [research](research.md), [data model](data-model.md), and [quickstart](quickstart.md). References include spec 011 at `95509e6b`, the constitution, the version-store and provider plans, and ADR-0003 and ADR-0023. Flash-Mem, its local index, and Architecture Guard were unavailable. The review used repository artifacts and did not write a memory entry.

## Trust boundaries

- An agent submits MCP profile arguments to a writer that can change a local authored record. The shared chain owns schema checks, audit and telemetry. The writer owns the integrity of its file operations.
- Treat the record and imported files as data. Read sealed versions through spec 003. Gates do not authenticate callers (ADR-0003).
- Provider manifests and upstream files cross into a separate provider environment in Phase 4. Phase 2 checks their shape only and does not fetch, install or execute them.

## Open design findings

### S1. Unverified manifest hashes have no enforced approval effect

**High** (sealed approval integrity; CWE-20; OWASP A08). `spec.md:293-294, 439-447`, `data-model.md:103-110`, `plan.md:256`, `research.md:194-202`.

The spec says an unavailable manifest cannot count as a pass, but the design emits a warning for every unavailable result. The reader contract does not distinguish a missing version from a version whose seal cannot be verified. An approval consumer could treat an explicitly cited but unverified hash as sufficient evidence. The hash checks what the approver reviewed. It cannot authenticate the approver.

**Fix:** Make the reader distinguish verified bytes, an absent manifest, and failed seal verification. A decision without a hash remains valid. Define how freeze and release exclude a present but unverified hash from verified approval evidence. Give a corrupt seal a distinct integrity finding. Require the B6 swap and a real-reader acceptance before claiming approval verification. Keep the byte hash with spec 003 and gate policy with specs 001 and 16.

### S3. Project file access has no explicit containment rule

**High** (read or write outside the record; CWE-22, CWE-59, CWE-367; OWASP A01). `spec.md:359-363, 396-401`, `research.md:152-160, 230-239`, `data-model.md:202-204`.

A valid decision ID or relative artifact name does not establish the location of the actual file. The transaction saves and restores earlier bytes, and the fidelity check opens artifact bytes. Both need to keep those operations inside the project even if a path component is a symlink. Spec 011 FR-065 contains provenance reads after the tool reports its inputs. It does not protect earlier reads or writes by the body.

**Fix:** Require the store and artifact reader to enforce the right record or artifact root before opening, replacing or restoring a target. Reject escaping links, write-path symlinks and non-regular input files. Enforce containment during use. Return a located finding without touching the outside file. Give B4 and B9 negative acceptance cases with synthetic paths.

### S2. Profile rollback does not cover interruption or races

**Medium** (authored record integrity; CWE-362, CWE-367; OWASP A06). `spec.md:357-360`, `data-model.md:202-204`, `research.md:233-241`.

In-memory rollback covers a handled write error only. Readers can see the product and decisions from different states. Process interruption can strand a partial update, and simultaneous saves can race on one decision ID or restore stale bytes. A single-user project can still have overlapping calls or an editor open.

**Fix:** Define FR-006's visibility and recovery promise. Assign B9 acceptance for overlapping calls, an interrupted write, and restart. Serialize writer changes and ID allocation through the store. Use a recoverable commit or detect and refuse to consume partial state. Keep recovery out of disposable caches.

### S4. The FreeCAD install handoff does not define what may run

**Medium** (later provider supply chain; CWE-22, CWE-59, CWE-494; OWASP A03). `spec.md:451-457`, `research.md:206-219`, `data-model.md:117-125`.

The plan pins a revision and hashes the lock, but does not state what the Phase 4 installer may use or execute. A lexical relative path alone does not keep the actual lock inside the package. A lock digest matches bytes against the manifest. It says nothing about whether to trust the manifest, whether a package is pinned, or whether an install follows other references.

**Fix:** State the handoff to the FreeCAD runtime (item 28) and spec 010. Use trusted provider manifests, resolve a regular lock file under the provider root, and verify its bytes before installation. Verify the checked-out addon commit and all package hashes before use. Define the allowed lock grammar and refuse unpinned or external includes. Run the installer in the provider environment without a shell or inherited credentials it does not need. Assign negative cases to Phase 4 and keep B7 contract-only.

### S5. Reference and answer disclosure is not bounded

**Medium** (secret or private data in returned text; CWE-209; OWASP A06). `spec.md:350-369, 387-389, 413-414, 451-452, 498-499`, `plan.md:334-336`.

The record accepts third-party URLs and provenance text, and checks name their offending values and references. Spec 011 FR-066 covers audit, stamp and telemetry. The tool's findings and the decision text its body writes fall outside that rule. No rule here states what to do with credentials in submitted URLs or what a refusal may disclose.

**Fix:** Ban credentials in profile inputs and URL fields. Use field names, codes and safe reference labels in findings and refusal text. Omit rejected values, raw URLs and host paths. Require later display consumers to render authored free text as data. Add seeded-secret acceptance at the B11 boundary and reuse 011's logging controls.

### S6. Local record parsing and reference work have no budget

**Medium** (local service availability; CWE-400, CWE-770; OWASP A06). `plan.md:80-95`, `spec.md:479-480, 498-499`, `research.md:225-236, 264-269`.

Spec 011's argument budget does not cover local YAML, Markdown, annotation maps or references loaded by Phase 2 checks or Phase 3 tools. The plan counts fixed fields but provides no bound on the reader's work for oversized or deeply nested input, YAML aliases, or a very large number of references and findings. A synchronous check can monopolize the host before 008 bounds the result.

**Fix:** Cite existing record and store limits where they apply and fill missing limits in the shared reader with spec 007. Bound work before materializing references or collecting findings. Use a named refusal if the check cannot finish. Test oversized or too-deep synthetic input at the reader and keep result cutting with 008.

## Controls to keep

- TypeSpec owns wire shapes, and malformed data gets a named finding (FR-043, FR-047).
- FR-027 preserves legacy decisions without a hash. FR-029 raises an error for a mismatch and leaves the original approval intact.
- B7 validates pin shapes only. The core does not run `model.py`, load a CAD kernel, or install addons.
- The record distinguishes authored edits from derived annotations and does not need a cache to reconstruct them (FR-041).

## Follow-up

Disposition the six findings at analyze, with task acceptance on the applicable file and provider boundaries. Review the resulting tasks after the tasks step. This review did not start a separate remediation process.
