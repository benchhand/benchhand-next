<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek
SPDX-License-Identifier: MPL-2.0
-->
# Security requirements checklist

**Reviewed**: 2026-11-28 · [Spec](../spec.md) · [Plan](../plan.md)

`[x]` means the requirement passes review; `[ ]` means it fails. Neither measures implementation progress.

- [x] CHK009 Pass (FR-040, FR-041): Do the requirements put provider libraries, kernels and GPL tools outside the host process? They prohibit in-process loading and require an import check.
- [ ] CHK010 Fail (FR-042, FR-046, FR-053): Do the requirements say who may give a provider execution authority? The project may nominate a provider that warms automatically, but the spec never distinguishes project data from the user's authorization to run code (S1).
- [ ] CHK011 Fail (FR-014, FR-015): Do the requirements define artifact containment and ensure that consumers receive the bytes the host verified? The check does not cover links, special files or changes after validation (S2).
- [x] CHK012 Pass (FR-003, FR-010): Are incoming frame size, structure and concurrent requests bounded? The requirements name the protocol limits and cap pending requests at 16 per provider.
- [ ] CHK013 Fail (FR-004, FR-012, FR-035, FR-054): Do the requirements say which provider and build messages are safe to log, return to the client or print? They say where output goes, but not how to prevent secrets from reaching those destinations (S3).
- [ ] CHK014 Fail (FR-030, FR-038, FR-039, FR-053, FR-071): Do two providers share an environment only when their executable inputs match, and is the shared copy protected from command mutations? Dependency equality is enough even when pinned files differ (S4).
- [ ] CHK015 Fail (FR-036, FR-038, FR-071): Do download, build and lock-wait requirements bound resource use and duration? The hook deadline expressly excludes the build wait, with no separate bound stated (S6).
- [x] CHK016 Pass (FR-071): Does the spec name an independent check for the contents of each pinned upstream file and say what happens on failure? The manifest supplies the expected digest and the file must not be used on mismatch or download failure. This does not cover reuse of a shared copy.
