<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek
SPDX-License-Identifier: MPL-2.0
-->
# Provider lifecycle requirements checklist

**Reviewed**: 2026-11-28 · [Spec](../spec.md) · [Plan](../plan.md)

`[x]` means the requirement passes review; `[ ]` means it fails. Neither measures implementation progress.

- [x] CHK017 Pass (FR-019, FR-020, FR-023, FR-049): Can a reader determine when the hook timer starts, when cancellation ends, and what happens to other requests on the connection? Analyze: the timer starts after environment readiness and before the slot wait; expiry before dispatch fails unsent; a reply in the grace ends the request; a kill fails the other requests `provider-exited` (C2).
- [x] CHK018 Pass (FR-022 to FR-025): Are clean shutdown, unexpected exit and server death distinguished, with a testable process-group boundary? The requirements specify the sequence and timers, the pending-call failure, and whose groups may be signalled. SC-003 scopes its check to processes in the group.
- [x] CHK019 Pass (FR-026 to FR-028): Do the requirements distinguish resident and non-resident lifetimes and specify what follows a second provider crash? They define idle shutdown, one restart and unavailability after the second crash.
- [x] CHK020 Pass (FR-034): Is a rebuild required to reproduce the same results under every supported manifest? Analyze: a locked provider rebuilds from the same inputs to the same results; an unlocked rebuild may resolve differently and reports its new key; built-in `uv` providers must ship a lock, checked in CI (C6).
- [x] CHK021 Pass (FR-047, FR-048, FR-050): Do the requirements name the owner of job state and define how a provider request keeps running and reporting progress after the client disconnects? They use spec 004's job lifecycle, with the provider's progress and timers.
- [x] CHK022 Pass (FR-036, FR-045): Are inspection state and warm-up reuse defined so that doctor can report them consistently? Analyze: the warm-up state takes spec 009's four values with progress, availability and failures are reported apart, and a warm-up start reports reuse (C5, ledger 009-M6).
- [x] CHK023 Pass (FR-043): Does precedence pick a reproducible winner when duplicates come from the same discovery source? Analyze: a tie inside the winning class refuses every tied provider, and the finding names every source (C7).
- [x] CHK024 Pass (FR-057 to FR-061): Do the conformance requirements distinguish the two sides and set observable results for an incomplete run? They specify the host and provider cases, schema-derived examples, and status 2 for incomplete evidence.
