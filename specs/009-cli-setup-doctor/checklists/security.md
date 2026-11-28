<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# Security requirements checklist

**Spec:** [CLI, setup and doctor](../spec.md) | **Date:** 2026-11-28 | **Re-marked:** 2026-11-28, at analyze

Pass and fail refer to the written requirements, not test results. Checkboxes are left open for sign-off. Each
item gives its first mark, then the analyze re-mark.

## Trust and consent

- [ ] CHK001 - Do the requirements reserve setup and gate-policy changes to the CLI without granting debug extra rights? [Coverage, FR-041, FR-046, FR-055] **Pass.** Admin remains CLI-only and policy refusals pass through. **Analyze: pass**, FR-041, FR-046, FR-047, FR-055.
- [ ] CHK002 - Does the project-over-user rule define which settings are allowed to authorize provider execution? [Gap, FR-052, FR-061, FR-062] **Fail.** Settings precedence is defined, but execution authority is not. See [S1](../security-review.md#s1--project-settings-have-no-explicit-execution-authority-boundary). **Analyze: pass**, FR-061 (a project selects, the user authorizes, and an authorized location resolves under its root).
- [ ] CHK003 - Is setup consent scoped to the steps and sources the user saw? [Gap, FR-032 to FR-034] **Fail.** The operation takes booleans without binding them to the displayed plan. See [S2](../security-review.md#s2--setup-consent-is-not-bound-to-the-reviewed-plan). **Analyze: pass**, FR-067 (the reviewed plan's digest, on the prompt and `--yes` paths). **Analyze check: partial, now pass**, FR-067 binds the root by path and file-system identity and shows every effect-defining field before approval.
- [ ] CHK004 - Are the approved FreeCAD versions, verification source and behavior on a digest mismatch defined? [Coverage, FR-033 to FR-035] **Pass.** The shipped list supplies the platform, supported version and SHA-256; a mismatch leaves nothing usable. **Analyze: pass**, FR-033 to FR-035.

## Inputs and effects

- [ ] CHK005 - Are required diagnostic details compatible with keeping secrets out of output? [Conflict, FR-007 to FR-009, FR-063] **Fail.** The offending-value requirement has no confidentiality exception. See [S3](../security-review.md#s3--diagnostics-can-disclose-raw-input). **Analyze: pass**, FR-065, FR-007 and FR-063 (the key or pointer, never the value).
- [ ] CHK006 - Are supported download extraction and installation confined to a safe destination? [Gap, FR-034] **Fail.** A digest check doesn't define path containment or safe publication. See [S4](../security-review.md#s4--verified-downloads-still-need-contained-installation). **Analyze: pass**, FR-068. The tests run in Phase 4, with spec 28's download. **Analyze check: partial, now pass**, FR-068 resolves the destination again at publication and keeps an install through an interrupted run; bhn-unr7 names the tests.
- [ ] CHK007 - Are compiler inputs, outputs and executable lookup confined to their authorized roots? [Gap, FR-002, FR-043, FR-044] **Fail.** The rules don't say how indirect paths or a caller-controlled checkout affect those roots. See [S5](../security-review.md#s5--compiler-path-and-executable-trust-are-underspecified). **Analyze: pass**, FR-069 (root confinement and limits), FR-044 (trusted lookup).
- [ ] CHK008 - Are diagnostic subprocess and resource limits stated? [Gap, FR-019, FR-023, FR-025] **Fail.** No network and no installs are specified, but the permitted subprocesses and their limits aren't. See [S6](../security-review.md#s6--plain-doctor-has-no-safe-probe-budget). **Analyze: pass**, FR-066 (passive or one named probe, 5 s and 64 KiB), FR-023, SC-003 (child processes observed).
