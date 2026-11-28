<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek
SPDX-License-Identifier: MPL-2.0
-->
# Provider lifecycle requirements checklist

**Reviewed**: 2026-11-28 · [Spec](../spec.md) · [Plan](../plan.md)

`[x]` means the requirement passes review; `[ ]` means it fails. Neither measures implementation progress.

- [ ] CHK017 Fail (FR-019 to FR-021, FR-049): Can a reader determine when the hook timer starts, when cancellation ends, and what happens to other requests on the connection? Queue wait and reply handling have conflicting rules (C2).
- [x] CHK018 Pass (FR-022 to FR-025): Are clean shutdown, unexpected exit and server death distinguished, with a testable process-group boundary? The requirements specify the sequence and timers, the pending-call failure, and whose groups may be signalled. SC-003 scopes its check to processes in the group.
- [x] CHK019 Pass (FR-026 to FR-028): Do the requirements distinguish resident and non-resident lifetimes and specify what follows a second provider crash? They define idle shutdown, one restart and unavailability after the second crash.
- [ ] CHK020 Fail (FR-034): Is a rebuild required to reproduce the same results under every supported manifest? The rule is unconditional; the settled lock is optional for third-party providers (C6).
- [x] CHK021 Pass (FR-047, FR-048, FR-050): Do the requirements name the owner of job state and define how a provider request keeps running and reporting progress after the client disconnects? They use spec 004's job lifecycle, with the provider's progress and timers.
- [ ] CHK022 Fail (FR-036, FR-045): Are inspection state and warm-up reuse defined so that doctor can report them consistently? The plan's environment states differ from the agreed spec 009 interface (C5).
- [ ] CHK023 Fail (FR-043): Does precedence pick a reproducible winner when duplicates come from the same discovery source? The stated order resolves only collisions across source classes (C7).
- [x] CHK024 Pass (FR-057 to FR-061): Do the conformance requirements distinguish the two sides and set observable results for an incomplete run? They specify the host and provider cases, schema-derived examples, and status 2 for incomplete evidence.
