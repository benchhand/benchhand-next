<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# Security review: Jobs (plan level)

**Verdict: Address the high findings before implementation.** These are design gaps, not verified vulnerabilities. Reviewed the five plan artifacts against the constitution, ADR-0023, specs 003, 010 and 011, and the settled ledger. Project security memory and Architecture Guard were unavailable. No task graph, implementation or exploit was evaluated. No durable memory was written.

### Trust boundaries

- The agent supplies kind, arguments, key and job ID. Registration is host code; caller input is not host configuration. Gates guide workflow and are not authorization.
- Commands and providers return progress, logs, output and errors. Treat that data as untrusted until handled by the originating tool's finalisation path.
- Working-tree files, SQLite rows and saved results can be absent, malformed or replaced. Persisted paths and process identities grant no authority to read, delete or signal. A compromised host or a user who can rewrite all trusted state is outside this assurance.

| ID | Severity | Location | Problem | Fix | CWE |
|---|---|---|---|---|---|
| S1 | High | `data-model.md:49`, `research.md:106`, `spec.md:242` | The journal stores an absolute result path, a worker can receive a caller-supplied output path, and retrieval assumes an existing file is the unchanged final result. Atomic rename only protects publication. | Separate worker output from the host's final result. Use host-owned locations keyed by job ID, confine reads to regular files in the allowed root without following links, and record the expected content digest. Return a named non-result for changed or corrupt content without serving it or re-running the originating chain. | CWE-22, CWE-59, CWE-73, CWE-345 |
| S2 | High | `research.md:96`, `spec.md:216` | The no-symlink rule does not define how to reject a redirected staging root or a candidate replaced after the ownership and completion checks. | Anchor cleanup at a trusted project-root handle, reject links at the boundary, and recheck candidate identity and completion under a rule shared with 003. Test against synthetic protected data. Treat the completion mark as readiness, not approval of bytes; 003 still verifies the manifest and artifacts before sealing. | CWE-59, CWE-367 |
| S3 | High | `spec.md:171`, `spec.md:183`, `spec.md:196`, `data-model.md:51` | Exact stored and echoed arguments, diagnostics and worker logs have no secret policy. Validation and Git ignores do not protect these surfaces. | Keep replayable arguments safe to persist and resolve secret references in the host at execution. Keep secret values out of arguments, keys and command lines. Define filtering before logs, progress, diagnostics and outputs are written or shown. Restrict local file permissions and test with a synthetic canary. | CWE-532 |
| S4 | Medium | `research.md:130`, `data-model.md:90` | A registered factory receives a generic object and controls the executable, arguments, working folder and environment. The plan does not require a contract or executable provenance. | Allow trusted host registrations only. Require generated per-kind argument contracts enforced via shared validation before spawn, approved executables or providers, argument-vector execution without a shell, an explicit working-root policy and an environment allowlist. | CWE-88 |
| S5 | Medium | `research.md:39`, `research.md:147`, `spec.md:177` | Retention by age at startup limits neither long sessions nor file sizes. Spawning while holding the database writer can delay unrelated operations. | Bound concurrency, argument and output sizes, retained rows and files, and time holding or waiting on the writer. Define named outcomes and safe cleanup. Keep result presentation with 008; apply storage and read limits earlier. | CWE-400 |
| S6 | Medium | `spec.md:199`, `data-model.md:150` | The journal-unavailable next action drops the key just when the service cannot tell whether earlier work ran. | Keep the key in the recovery advice. Direct callers to restore availability or inspect prior work; make a knowingly non-deduplicated start a separate choice. | — |

### Confirmed safeguards

FR-014–FR-016 forbid signalling persisted PIDs. FR-048 keeps seal, freeze and release on their own tool paths through 011. FR-035 keeps completed and unjudgeable staging, and FR-036 protects sealed versions. Cleanup is not a substitute for 003's verification before sealing.

**Security metadata:** `document_type: security-review`; `review_type: plan`; `assessment_date: 2026-11-28`; `codebase_analyzed: benchhand-next`; `total_files_analyzed: 5`; `total_findings: 6`; `overall_risk: HIGH`; severity counts C:0 H:3 M:3 L:0 I:0. No CVSS, ASVS or ATT&CK assessment was made. Both review files need the same SPDX attribution as the spec when persisted.
