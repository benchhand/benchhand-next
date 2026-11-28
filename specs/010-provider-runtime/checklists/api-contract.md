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
- [x] CHK004 Pass (FR-053): Does the mount requirement name the caller's input separately from host-owned paths? Analyze: FR-053 names `{provider, command, args}` as the input, and the host chooses `projectRoot` and the `outDir` (lead decision 010-Q1).
- [x] CHK005 Pass (FR-054, FR-065): Can the CLI derive one exit code from the envelope using spec 009's rule? Analyze: FR-054 uses spec 009's table; start and transport failures give `error` with an `infra.provider.*` finding first (exit 2), and the hook's coverage is kept apart from the mount's status (C3).
- [x] CHK006 Pass (FR-066): Do the reporting requirements cover every file the mount reads and every provider it calls, including failures? Analyze: FR-066 reports every settings and manifest file by project path or named root through spec 011's step interface, the registered manifest's name and version, and the files read before a failed negotiation (C4). Fix pass 2: the lock a cold build reads is reported too. Each file is opened through spec 011's step-interface opener, and the host uses that handle's bytes and refuses a changed file before negotiation.
- [x] CHK007 Pass (FR-019, FR-044): Do the requirements name who sets hook deadlines and require one source for the settings contract? They distinguish project overrides, manifest values and protocol defaults, and require generation from `contracts/`.
- [x] CHK008 Pass (FR-016, FR-027, FR-035, FR-069): Is the outcome for an absent, unavailable or unsupported provider distinguishable from passing? The cases require UNKNOWN, with a reason or diagnostic.
