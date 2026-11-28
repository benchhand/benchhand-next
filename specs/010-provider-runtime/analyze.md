<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek
SPDX-License-Identifier: MPL-2.0
-->
# Analyze: Provider runtime

The analyze pass for 2026-11-28. It applies the plan-level critique (C), the security review (S), the checklists (CHK), the task-level review (T), the ledger's 010 section and the handoffs other specs left for 010. Spec 011 is settled at `9fee8f37`, so its FRs are written against here, and no item waits on it.

The low findings are in one bead, `bhn-rfgw` ("010 low review findings"): C8 and T15.

## Findings

| Source | Severity | Disposition |
| --- | --- | --- |
| C1 | High | Fixed: plan.md block table (B6 and B8 wait only through their swaps on spec 004's pipes mode and item 28's locator; the digest dependency moves to B8). Tasks: `bhn-oqqf`, `bhn-alp5`, `bhn-mh02` split B6, the early locator task is `bhn-1jr5` and `bhn-utti` holds the digest link |
| C2 | High | Fixed: spec.md FR-019, FR-020, FR-023, FR-049; data-model.md connection states; research R6. Tasks `bhn-348m`, `bhn-0vaa`, `bhn-sr4h` |
| C3 | High | Fixed: spec.md FR-054, FR-065 and US8 scenario 3; research R5 and R16 (`infra.provider.*` for start and transport failures, spec 009's exit table). Tasks `bhn-mh02`, `bhn-mol-psm3.3`, `bhn-07u5` |
| C4 | High | Fixed: spec.md FR-066; plan.md conformance item 8; data-model.md `ProviderFileRead`. Task `bhn-itzf`, with `bhn-mol-psm3.3` and `bhn-gxh5` |
| C5 | Medium | Fixed: spec.md FR-036, FR-045; data-model.md `EnvironmentState`, `WarmStart` and key states; research R12. Tasks `bhn-wav`, `bhn-zpcr` |
| C6 | Medium | Fixed: spec.md FR-034. Tasks `bhn-utti` (built-in lock check), `bhn-mol-psm3.2` (locked and unlocked rebuilds) |
| C7 | Medium | Fixed: spec.md FR-043, A-7; research R13. Task `bhn-j2yg` |
| C8 | Low | Low bead `bhn-rfgw` |
| S1 | High | Fixed: spec.md FR-042, FR-045, new FR-074; research R13. Tests in `bhn-j2yg` (unauthorized location never started or built, link and `..` refused at launch), `bhn-zpcr`, `bhn-wav`, `bhn-gicu` |
| S2 | High | Fixed: spec.md FR-014, FR-015. Test in `bhn-mh02` (link, linked parent, FIFO, rewrite after reply) |
| S3 | High | Fixed: new FR-073; FR-004, FR-012, FR-023, FR-035 cite it. Seeded-secret tests in `bhn-q48e`, `bhn-mol-psm3.2`, `bhn-wav`, `bhn-07u5` |
| S4 | High | Fixed: spec.md FR-030, FR-039; research R9. Tests in `bhn-utti` (key, marker, pinned recheck), `bhn-mol-psm3.3` (admin on a shared or prebuilt environment), `bhn-5lyd` |
| S5 | Medium | Fixed: new FR-076, A-4, research R17. Test in `bhn-5by1` |
| S6 | Medium | Fixed: new FR-075, FR-036 to FR-038, research R9 (estimated bounds). Tests in `bhn-mol-psm3.2`, `bhn-wav`, `bhn-0qeu`, `bhn-oqqf` |
| S7 | Medium | Fixed: spec.md FR-029. Prose in `bhn-0vaa`. The consumer rule is under [For other specs](#for-other-specs) |
| CHK004 to CHK006, CHK010, CHK011, CHK013 to CHK015, CHK017, CHK020, CHK022, CHK023 | Fail | Fixed, re-marked pass with their FRs (checklists) |
| T1 | High | Fixed: `bhn-4d2` no longer blocks on `bhn-ufw`; related edge and `external_dependency` note |
| T2 | High | Fixed: the reference comparison moved from `bhn-33tz` to `bhn-80h7`; `bhn-oqqf` uses its own fixture, so `bhn-cgdm` no longer feeds it |
| T3 | High | Fixed: links moved from spec 009's epic to its leaf tasks (`bhn-ikuf`, `bhn-un52`, `bhn-5z9q`, `bhn-je3`, `bhn-dj6m`, `bhn-grp9`, `bhn-6u5n`, `bhn-mol-rk7c.1`, `bhn-vuf2`); `bhn-gxh5` waits on `bhn-gicu`; `bhn-gicu` and `bhn-k9ib` keep related links only. One task owns the CLI wiring: `bhn-07u5` |
| T4 | High | Fixed: `bhn-j2yg` uses `importlib.metadata` and tests a dotted entry point; `bhn-wav` waits on `bhn-j2yg`; the no-install, no-build and no-start cases are in `bhn-j2yg`, `bhn-zpcr` and `bhn-gicu` |
| T5 | High | Fixed: `bhn-utti`, `bhn-mol-psm3.3`, `bhn-5lyd`, which now waits on `bhn-0qeu` |
| T6 | Medium | Fixed: `bhn-mol-psm3.2` (held lock, hung build, cleanup, `stopped`), `bhn-wav` (all four states and reuse) |
| T7 | Medium | Fixed: `bhn-q48e` (persisted log, failure, cancel), `bhn-mol-psm3.2` (build output and progress), `bhn-wav` |
| T8 | Medium | Fixed: `bhn-mol-psm3.2` (rebuilds), `bhn-utti` (built-in lock check) |
| T9 | Medium | Fixed: FR-029 states the rule; `bhn-4d2` notes the consumers; seal and release hash bytes by spec 011 FR-051. The fact cache line is under For other specs |
| T10 | High | Fixed: `bhn-sr4h` `-k chain` test through `Chain.call` and `CallState.job_finaliser()` |
| T11 | Medium | Fixed: `bhn-falo` names `test_descriptors.py` (`bhn-y680`) and the annotations; `bhn-07u5` tests the budget, one audit and stamp, and the sync outbound path |
| T12 | Medium | Fixed: `bhn-80h7` (built-in inventory), `bhn-cgdm` (every invalid example), `bhn-gxh5` (every subcommand) |
| T13 | Medium | Fixed: named cases in `bhn-oqqf`, `bhn-alp5` (FR-006, FR-008, FR-018, FR-063), `bhn-mol-psm3.1` (FR-013, shutdown timers), `bhn-4sfp` (end of input), `bhn-mh02` (exact size, SC-008), `bhn-07u5` (protocol-error exit), `bhn-j2yg` (FR-046) |
| T14 | Medium | Fixed: `bhn-oqqf` no longer waits on `bhn-4sfp`, and `bhn-alp5` does; splits `bhn-alp5` / `bhn-mol-psm3.1`, `bhn-utti` / `bhn-mol-psm3.2`, `bhn-07u5` / `bhn-mol-psm3.3`; mounting checks left `bhn-j2yg` |
| T15 | Low | Low bead `bhn-rfgw` |
| Plan fixes S1 to S7 | | Fixed: FR-065, FR-063, FR-053, A-10, FR-067, A-11, Key entities |
| Ledger 009-M5 | | Fixed: FR-044 and A-10 name `Provider.Settings.ProviderSettings`; `bhn-rd74` relates to `bhn-ikuf` |
| Ledger 009-M6 | | Fixed: FR-036 (C5) |
| 005 handoff on `bhn-5by1` (plan M19) | | Fixed: FR-076 and the `bhn-5by1` tests |
| 004 handoff, provider id on `JobWork` | | Fixed: FR-047 and `bhn-sr4h` |
| 009 mount rule (`bhn-vuf2`) | | Fixed: FR-053, A-7 and the edge case. Spec 009 owns the core-command provider-name rule; this spec owns the mount and the entry-name rule, which is uniqueness within a manifest |
| 009 swaps `bhn-mol-rk7c.7` and `.8` | | Fixed: `bhn-j2yg` and `bhn-mh02` carry the tests those swaps run through, and name them in their notes |
| Lead ruling 1, gates | | Fixed: Phase 2 gate `bhn-mol-psm3.4`, Phase 3 gate `bhn-mol-psm3.5`; `bhn-hmx5` waits on every task |

Counts: 37 rows fixed, 2 to the low bead, none deferred or rejected. The fixed rows hold 28 high and medium review findings (C1 to C7, S1 to S7, T1 to T14), the 12 failed checklist items in one row, and 9 ledger, handoff and ruling items.

## Decisions taken here

- Start and transport failures carry `infra.provider.<name>`; the protocol §10 names stay (FR-065). This meets spec 009 FR-006 without a code list in the CLI.
- The entry-name rule is uniqueness within a manifest, because an entry lives under `benchhand <provider>` and can't shadow a core command (FR-053).
- An `admin` entry can't run on a shared or prebuilt environment (FR-039).
- The host compares the bytes spec 011's step interface hashes with the bytes it validated, and refuses a changed manifest with `infra.provider.manifest_changed` (FR-066). This is how discovery at server start meets spec 011 FR-065.
- The bounds of FR-075 start as constants, research R9's estimates, measured at the Phase 4 gate, as the lead ruled for spec 002's limits.
- The Phase 2 gate's real-record smoke is the read-only `record migrate` dry run; the Phase 3 gate's is `benchhand doctor --json` with a `providers` table.

## Checklists

| | Before | After |
| --- | --- | --- |
| Pass | 12 | 24 |
| Fail | 12 | 0 |

`requirements.md` (16 quality items) stays all pass.

## Coverage

| FRs | Tasks |
| --- | --- |
| FR-001, FR-042, FR-043, FR-046, FR-074 | `bhn-j2yg`, `bhn-gicu` |
| FR-002, FR-004, FR-024, FR-025 | `bhn-oqqf`, `bhn-iqe2` |
| FR-003, FR-005 to FR-009, FR-018, FR-063 | `bhn-alp5`, `bhn-1rpj` |
| FR-010 to FR-013, FR-022, FR-023 | `bhn-mol-psm3.1`, `bhn-4sfp` |
| FR-014 to FR-017, FR-065 | `bhn-mh02` |
| FR-019 to FR-021 | `bhn-348m`, `bhn-rd74`, `bhn-0vaa` |
| FR-026 to FR-028, FR-064 | `bhn-funs` |
| FR-029 | `bhn-4d2`, `bhn-1rpj`, `bhn-0vaa` |
| FR-030, FR-039 | `bhn-utti` |
| FR-031, FR-034, FR-035, FR-038, FR-075 | `bhn-mol-psm3.2`, `bhn-utti` |
| FR-032, FR-033 | `bhn-5lyd`, `bhn-1jr5`, `bhn-k9ib` |
| FR-036, FR-037 | `bhn-wav` |
| FR-040, FR-041 | `bhn-vnfb`, `bhn-4sfp` |
| FR-044 | `bhn-rd74` |
| FR-045 | `bhn-zpcr` |
| FR-047 to FR-050 | `bhn-sr4h` |
| FR-051 to FR-054 | `bhn-falo`, `bhn-mol-psm3.3`, `bhn-07u5`, `bhn-yogm` |
| FR-055, FR-056, FR-069 (runtime) | `bhn-4sfp` |
| FR-057, FR-059 | `bhn-33tz` |
| FR-058 | `bhn-cgdm`, `bhn-0vaa` |
| FR-060, FR-061 | `bhn-80h7` |
| FR-062 | `bhn-1rpj`, `bhn-yogm` |
| FR-066 | `bhn-funs`, `bhn-itzf`, `bhn-mol-psm3.3`, `bhn-gxh5` |
| FR-067, FR-068 | `bhn-1v08`, `bhn-mol-psm3.4` |
| FR-069 (host) | `bhn-niaz` |
| FR-070 | `bhn-gxh5` |
| FR-071 | `bhn-0qeu`, `bhn-yogm` |
| FR-072 | Deferred to the first policy provider's spec, no phase yet, as the spec says |
| FR-073 | `bhn-q48e`, `bhn-mol-psm3.2`, `bhn-07u5` |
| FR-076 | `bhn-5by1` |

## needs-011

None. Spec 011 is settled at `9fee8f37`, and this pass writes against its FR-049, FR-051, FR-062, FR-064, FR-065 and FR-066.

## For other specs

- **Spec 30, fact cache `bhn-ufw`** (S7, T9): key facts by `codeDigest`, and treat an absent digest as no cached fact. The bead has no spec yet, so it isn't edited here; `bhn-4d2` relates to it.
- **Spec 009, `bhn-mol-rk7c.7` and `.8`**: cite `bhn-j2yg`'s launch-side authority tests and `bhn-mh02`'s `-k failure` test, whose start failures now carry `infra.provider.*` codes.

## Owner questions

None. Every call in this pass is technical, ownership or wording, and none changes what a user sees beyond the rules spec 009 FR-061 and the lead's decisions already settle.
