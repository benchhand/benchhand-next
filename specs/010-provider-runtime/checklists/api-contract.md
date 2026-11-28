<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek
SPDX-License-Identifier: MPL-2.0
-->
# API and contract requirements checklist

**Reviewed**: 2026-11-28 · [Spec](../spec.md) · [Plan](../plan.md)

`[x]` means the requirement passes review; `[ ]` means it fails. Neither measures implementation progress.

- [x] CHK001 Pass (FR-001, FR-009): Do the requirements say which schema applies to a manifest and to each direction of a message, and what the receiver reports on failure? Both require a named failure with the schema path; message values must not be coerced.
- [x] CHK002 Pass (FR-005 to FR-008): Do negotiation requirements name the order, when a hook becomes callable, and what happens if the version, required feature or declaration does not match? Each outcome is specified.
- [x] CHK003 Pass (FR-051, FR-052, FR-068, FR-070): Does the mount define its access classes, stage-gate class and route to the middleware separately from the provider's wire protocol? It requires `read` and `admin`, class `none`, and a call through spec 011's chain.
- [ ] CHK004 Fail (FR-053): Does the mount requirement name the caller's input separately from host-owned paths? It names `cli/run` params, contrary to the settled `{provider, command, args}` boundary.
- [ ] CHK005 Fail (FR-054, FR-065): Can the CLI derive one exit code from the envelope using spec 009's rule? The stated finding codes and the independent exit list do not match the settled `infra.` convention, and UNKNOWN from an environment failure can imply both 1 and 2 (C3).
- [ ] CHK006 Fail (FR-065, FR-066): Do the reporting requirements cover every file the mount reads and every provider it calls, including failures? They cover provider identity but leave installed manifests and out-of-project settings unaccounted for (C4).
- [x] CHK007 Pass (FR-019, FR-044): Do the requirements name who sets hook deadlines and require one source for the settings contract? They distinguish project overrides, manifest values and protocol defaults, and require generation from `contracts/`.
- [x] CHK008 Pass (FR-016, FR-027, FR-035, FR-069): Is the outcome for an absent, unavailable or unsupported provider distinguishable from passing? The cases require UNKNOWN, with a reason or diagnostic.
