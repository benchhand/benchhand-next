<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# CLI, setup and doctor requirements checklist

**Spec:** [CLI, setup and doctor](../spec.md) | **Date:** 2026-11-28 | **Re-marked:** 2026-11-28, at analyze

Pass and fail refer to the written requirements, not test results. Checkboxes are left open for sign-off. Each
item gives its first mark, then the analyze re-mark.

## Doctor outcomes

- [ ] CHK001 - Are check states, reasons and required fixes defined? [Completeness, FR-020, FR-021] **Pass.** The spec distinguishes skips from unknown checks and lists which states require fixes. **Analyze: pass**, FR-020, FR-021.
- [ ] CHK002 - Does the report define required warnings and optional unknowns without treating unassessed checks as passed? [Conflict, FR-020, FR-022, FR-028 to FR-030] **Fail.** The fold and individual states don't consistently encode the settled FreeCAD decision or the constitution's result rule. See [C2](../critique.md#c2--the-doctor-fold-and-freecad-status-disagree). **Analyze: pass**, FR-022 (required checks only; all skipped is `unknown`), FR-028 (FreeCAD optional, lead 009-Q4), FR-020. **Analyze check: partial, now pass**, FR-028 lists exclusive cases in order, and FR-022 alone folds them.
- [ ] CHK003 - Does the spec distinguish plain doctor from the command that starts a warm-up? [Coverage, FR-023, FR-024] **Pass.** Plain doctor and warm-up have separate requirements; warm-up reuse is explicit. **Analyze: pass**, FR-023, FR-024, FR-066.

## Setup and recovery

- [ ] CHK004 - Do requirements say what a user may accept or decline separately? [Clarity, FR-032, FR-033] **Pass.** Agreement to setup need not imply agreement to the FreeCAD download. **Analyze: pass**, FR-032, FR-033.
- [ ] CHK005 - Do requirements cover retry after a declined, failed or mismatched FreeCAD download without abandoning the remaining work? [Recovery, FR-034 to FR-036] **Pass.** The failure isolates dependent steps and names an actionable retry. **Analyze: pass**, FR-034 to FR-036, FR-068.
- [ ] CHK006 - Is “change nothing” without consent reconciled with chain auditing? [Conflict, FR-032, FR-055, FR-059] **Fail.** The quickstart forbids every write, while both calls are audited. See [C6](../critique.md#c6--setup-no-change-and-audit-requirements-conflict). **Analyze: pass**, FR-032 (no setup change; the audit entry is allowed), FR-070 (one entry per chained call), FR-033 (the CLI retry).
- [ ] CHK007 - Is the project write allowed by setup constrained to a named field and delegated to storage? [Coverage, FR-002, FR-039] **Pass.** An existing main line stays unchanged; project storage owns recording a missing one. **Analyze: pass**, FR-002, FR-039.
- [ ] CHK008 - Are phase-dependent prerequisites separated from the initial deliverables? [Dependencies, FR-037, FR-044, FR-062] **Fail.** The build table lists later settings models and the celcheck wheel as prerequisites of earlier blocks. See [C1](../critique.md#c1--the-build-graph-turns-later-swaps-into-prerequisites). **Analyze: pass**, plan Build order (each table its own task, `related` leaves only, the wheel with Distribution), FR-044, FR-062. **Analyze check: partial, now pass**, the wheel is built and smoke-tested in Phase 3 (bhn-mol-rk7c.6, FR-044) and only published in Phase 7; Phase 3 tasks no longer wait on Phase 4 tests (bhn-ikuf, bhn-je3; swaps bhn-mol-rk7c.7 and .8).
- [ ] CHK009 - Is the provider name collision rule explicit about the namespace and who reports the refusal? [Clarity, FR-052, FR-053] **Fail.** The spec assigns the rule to spec 010 and refers to an entry name; the plan checks the provider name in spec 009. See [C8](../critique.md#c8--task-ownership-is-missing-or-ambiguous). **Analyze: pass**, FR-053 (the provider's name, owned by this spec, shown by doctor; entry names stay spec 010's).
