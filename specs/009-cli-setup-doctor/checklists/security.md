<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# Security requirements checklist

**Spec:** [CLI, setup and doctor](../spec.md) | **Date:** 2026-11-28

Pass and fail refer to the written requirements, not test results. Checkboxes are left open for sign-off.

## Trust and consent

- [ ] CHK001 - Do the requirements reserve setup and gate-policy changes to the CLI without granting debug extra rights? [Coverage, FR-041, FR-046, FR-055] **Pass.** Admin remains CLI-only and policy refusals pass through.
- [ ] CHK002 - Does the project-over-user rule define which settings are allowed to authorize provider execution? [Gap, FR-052, FR-061, FR-062] **Fail.** Settings precedence is defined, but execution authority is not. See [S1](../security-review.md#s1--project-settings-have-no-explicit-execution-authority-boundary).
- [ ] CHK003 - Is setup consent scoped to the steps and sources the user saw? [Gap, FR-032 to FR-034] **Fail.** The operation takes booleans without binding them to the displayed plan. See [S2](../security-review.md#s2--setup-consent-is-not-bound-to-the-reviewed-plan).
- [ ] CHK004 - Are the approved FreeCAD versions, verification source and behavior on a digest mismatch defined? [Coverage, FR-033 to FR-035] **Pass.** The shipped list supplies the platform, supported version and SHA-256; a mismatch leaves nothing usable.

## Inputs and effects

- [ ] CHK005 - Are required diagnostic details compatible with keeping secrets out of output? [Conflict, FR-007 to FR-009, FR-063] **Fail.** The offending-value requirement has no confidentiality exception. See [S3](../security-review.md#s3--diagnostics-can-disclose-raw-input).
- [ ] CHK006 - Are supported download extraction and installation confined to a safe destination? [Gap, FR-034] **Fail.** A digest check doesn't define path containment or safe publication. See [S4](../security-review.md#s4--verified-downloads-still-need-contained-installation).
- [ ] CHK007 - Are compiler inputs, outputs and executable lookup confined to their authorized roots? [Gap, FR-002, FR-043, FR-044] **Fail.** The rules don't say how indirect paths or a caller-controlled checkout affect those roots. See [S5](../security-review.md#s5--compiler-path-and-executable-trust-are-underspecified).
- [ ] CHK008 - Are diagnostic subprocess and resource limits stated? [Gap, FR-019, FR-023, FR-025] **Fail.** No network and no installs are specified, but the permitted subprocesses and their limits aren't. See [S6](../security-review.md#s6--plain-doctor-has-no-safe-probe-budget).
