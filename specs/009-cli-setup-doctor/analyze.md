<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# Analyze: CLI, setup and doctor

**Spec:** [CLI, setup and doctor](spec.md) | **Date:** 2026-11-28 | **Molecule:** `bhn-mol-6pqx`, implement step
`bhn-mol-rk7c`

This pass applied the plan-level review ([critique](critique.md), [security review](security-review.md) and
the four checklists), the [task-level review](task-review.md) and the cross-spec ledger's 009 section. It
follows the owner's severity rule: every high and medium finding is fixed, and the one low finding is in bead
`bhn-obnl`.

## Findings

| Source | Severity | Disposition |
| --- | --- | --- |
| C1 build graph | High | Fixed. plan.md, Build order: each table is its own task with `related` leaves only, and the wheel smoke test moved to Distribution. Beads: `bhn-ikuf` links `bhn-rd74` and `bhn-j2yg`, not spec 010's epic; `bhn-j02u` moved under spec 42 (T1). |
| C2 doctor fold and FreeCAD | High | Fixed. spec.md FR-022 (required checks only; all skipped is `unknown`), FR-028 (FreeCAD optional, warns naming `benchhand setup`), user stories and quickstart. Beads: `bhn-wh1k` `test_fold`, `bhn-mfw8`. |
| C3 exit mapping | Medium | Fixed. FR-006 (`infra.` first finding exits 2, no exit code field), FR-045. Bead `bhn-je3` links spec 010's `bhn-mh02`. |
| C4 debug job handle | Medium | Fixed. FR-048, research R10, plan B8. New bead `bhn-mol-rk7c.2` (the terminal result); `bhn-ne1a` compares a job's final result. |
| C5 pre-dispatch output and parity | Medium | Fixed. FR-064 (the output table), FR-007 (a location with no file or line), SC-007 (compared fields). Beads `bhn-x2rw`, `bhn-ne1a`. |
| C6 setup no-change and audit | Medium | Fixed. FR-032, FR-033 (the CLI retry), FR-070 (one entry per chained call), SC-012. Beads `bhn-wqqi`, `bhn-mol-rk7c.3`. |
| C7 provenance coverage | Medium | Fixed. FR-058. Stamp tests in `bhn-5z9q`, `bhn-95yf`, `bhn-wqqi`, `bhn-iby0`, `bhn-tkym`, `bhn-grp9` and `bhn-mol-rk7c.1`. |
| C8 task ownership | Medium | Fixed. plan.md, FRs by block; the warm contract in B11 only; B12 split by owner; FR-053. `bhn-vuf2` narrowed to the name rule; `bhn-f2gy` runs the Debian step. |
| C9 config and compile drift | Medium | Fixed. FR-063 (each file validated on its own), FR-043 and FR-056 (`RuleListCompile`). Beads `bhn-un52` (masked invalid value), `bhn-hge6`. |
| S1 project authority | High | Fixed. FR-061. Tests in `bhn-ikuf`: `test_project_only_manifest_location_not_handed_to_discovery`, `test_authorized_location_outside_root_refused`. |
| S2 consent binding | High | Fixed. FR-067. `bhn-yvp5` `test_plan_digest_binds` on the prompt and `--yes` paths; `bhn-eopi` carries the digest field. |
| S3 raw input in diagnostics | High | Fixed. FR-065, FR-007. `test_seeded_secret_absent` (`bhn-x2rw`), `test_doctor_secret_absent` (`bhn-cegg`), `test_debug_arguments_secret_absent` (`bhn-li5a`), `test_compile_diagnostic_hides_seeded_secret` (`bhn-iby0`). |
| S4 contained install | Medium | Fixed. FR-068. `bhn-unr7` cites spec 28's producer tests and runs `test_setup_freecad_download.py` in Phase 4. |
| S5 compiler paths and binary | Medium | Fixed. FR-069, FR-044. `bhn-iby0` `test_link_leaving_root_refused`, `test_untrusted_binary_refused`. |
| S6 probe budget | Medium | Fixed. FR-066, FR-023, SC-003. `bhn-cegg` `test_probe_allowlist`, `test_probe_timeout`, `test_probe_output_cap`; `bhn-1024` observes child processes. |
| S7 work limits | Medium | Fixed. FR-068, FR-069. `bhn-iby0` `test_list_count_limit`, `test_list_size_limit`, `test_compile_timeout_finding`; `bhn-unr7` cites spec 28's limit tests. |
| CHK, 13 failing items | Medium | Fixed. Each now passes, citing its FR (Checklists below). |
| T1 wheel swap holds a gate | High | Fixed. `bhn-j02u` moved under spec 42 (`bhn-x4uy`), Phase 7, linked `related` to `bhn-tkym`; no gate waits on it. |
| T2 two owners of the mount | High | Fixed. `bhn-vuf2` keeps only FR-053's rule and its doctor finding, `related` to spec 010's `bhn-07u5`; `bhn-grp9` lands first because it doesn't need the finding. |
| T3 fake download step | High | Fixed. `bhn-unr7` runs the real spec 28 step over a controlled transport, then doctor. |
| T4 epic links | Medium | Fixed. Leaves: `bhn-c9p` (`bhn-hge6`), `bhn-9143` (`bhn-iby0`, `bhn-tkym`), `bhn-mh02` (`bhn-je3`), `bhn-rd74` and `bhn-j2yg` (`bhn-ikuf`), `bhn-zpcr`, `bhn-utti`, `bhn-itzf`, `bhn-wav`, `bhn-07u5`; `bhn-y6x2` links spec 24. `bhn-un52`'s link to `bhn-e1u0` is removed: the loader uses `platformdirs` for the configuration folder, and the helper covers state and cache folders. |
| T5 missing local waits | Medium | Fixed. `bhn-ne1a` waits on `bhn-xl9n`; `bhn-dgsa` waits on `bhn-x2a0` and `bhn-nxyx`. |
| T6 viewer, host and launcher swaps | Medium | Fixed in part, rest deferred. `bhn-ne1a` now verifies the real launcher, `env.doctor` registration and the shared binding. The viewer-cache and host checks are deferred to specs 39 and 41, Phase 6 for the host, which own those producers: their epics `bhn-u6x1` and `bhn-udyv` carry a handoff note naming the swap test. |
| T7 descriptor, budget and finaliser checks | Medium | Fixed. `bhn-ne1a` (generated annotations, over-budget refusal on both surfaces), `bhn-95yf` (`test_doctor_over_budget_refused`), `bhn-mol-rk7c.2` (stamped, audited job result through `bhn-zjg6`). `needs-011`. |
| T8 exit and stream rows | Medium | Fixed. `bhn-je3` covers every FR-006 row, first and later `infra.` findings, `bhn-mh02`'s boundary test and the two IR-085 regressions. `bhn-x2rw` `test_output_table` covers every FR-064 row. |
| T9 security gaps | Medium | Fixed. See S1, S3, S6 and S7. |
| T10 input reporting | Medium | Fixed. See C7; `bhn-grp9` and `bhn-mol-rk7c.1` link `bhn-itzf`. |
| T11 admin audit and plan binding | Medium | Fixed. `bhn-mol-rk7c.3` `test_admin_audit_matrix`; `bhn-yvp5` `test_plan_digest_binds`; `bhn-mol-rk7c.1` audits warm. |
| T12 shared FR gaps | Medium | Fixed. `bhn-mol-rk7c.3` covers the write allowlist, the help and fix inventory, the flag definitions and FR-061's lack of overrides. `bhn-8cz7` restores managed files. `bhn-xooa` shows a recorded decision, the default and the rigor. `bhn-y6x2` confines `docset preview`. |
| T13 fold verdicts and IR-164 | Medium | Fixed. `bhn-wh1k` `test_fold` with expected verdicts; `bhn-tkym` cites `bhn-9143` for SC-008; `bhn-he29` names the IR-164 cases. |
| T14 mixed tasks | Medium | Fixed. `bhn-6u5n` is the `env/warm` contract; `bhn-mol-rk7c.1` is the body and `doctor --warm`. `bhn-li5a` is synchronous dispatch; `bhn-mol-rk7c.2` handles jobs, and `bhn-ne1a` waits on it. |
| T15 vague criteria | Low | Deferred to `bhn-obnl`. |
| Ruling 1, gates per phase | n/a | Fixed. New gates `bhn-mol-rk7c.4` (Phase 2) and `bhn-mol-rk7c.5` (Phase 3); `bhn-nzsx` is the final Phase 4 gate and waits on every task. Each names its smoke command on a mktemp copy. |
| Ledger 004-M8 | n/a | Fixed. FR-062; `bhn-nxyx`. |
| Ledger 010-M4, 009-M3/Q1, 009-M14/Q2 | n/a | Fixed. FR-006, FR-045; `bhn-je3`. |
| Ledger 009-M4 | n/a | Fixed. FR-053; `bhn-vuf2`. |
| Ledger 009-M8/Q3 | n/a | Fixed. FR-048; `bhn-mol-rk7c.2`. |
| Ledger 002-M7 | n/a | Fixed. FR-043, FR-056; `bhn-hge6`. |

Counts: 38 rows. 36 are fixed, one is fixed in part with the rest deferred to the producer specs (T6), and
one low finding is in `bhn-obnl` (T15). None was rejected.

## Checklists

| Checklist | Before: pass / fail | After: pass / fail |
| --- | --- | --- |
| requirements.md | 16 / 0 | 16 / 0 |
| api-contract.md | 5 / 3 | 8 / 0 |
| cli-operations.md | 5 / 4 | 9 / 0 |
| security.md | 2 / 6 | 8 / 0 |
| Total | 28 / 13 | 41 / 0 |

No item fails, so none needs a deferral.

## Coverage

Every FR maps to at least one task. Producer-owned parts name the spec that owns them.

| FR | Tasks |
| --- | --- |
| FR-001 | `bhn-dj6m`, `bhn-rs52` |
| FR-002 | `bhn-mol-rk7c.3` |
| FR-003 | `bhn-n48f`, `bhn-ne1a`; `serve` and `install` under specs 38 and 41 |
| FR-004 | `bhn-dj6m` |
| FR-005, FR-006 | `bhn-je3` |
| FR-007 | `bhn-x2rw`, `bhn-un52` |
| FR-008, FR-009 | `bhn-x2rw` |
| FR-010 | `bhn-mol-rk7c.3`, `bhn-cegg` |
| FR-011, FR-013 to FR-015 | `bhn-5z9q` |
| FR-012 | `bhn-dj6m`, `bhn-mol-rk7c.3` |
| FR-016 | `bhn-mol-rk7c.3` |
| FR-017 | `bhn-2dm` |
| FR-018 | `bhn-dj6m` |
| FR-019 | `bhn-cegg`, `bhn-grp9`, `bhn-f2gy`, `bhn-mfw8`, `bhn-he29`; viewer and host checks under specs 39 and 41 |
| FR-020, FR-021 | `bhn-wh1k`, `bhn-cegg` |
| FR-022 | `bhn-wh1k` |
| FR-023 | `bhn-1024` |
| FR-024 | `bhn-6u5n`, `bhn-mol-rk7c.1` |
| FR-025 | `bhn-cegg`, `bhn-he29` |
| FR-026 | `bhn-95yf` |
| FR-027 | `bhn-5gaq` |
| FR-028, FR-029 | `bhn-mfw8` |
| FR-030 | `bhn-cegg` |
| FR-031 | `bhn-95yf` |
| FR-032, FR-033 | `bhn-yvp5`, `bhn-wqqi` |
| FR-034 | `bhn-unr7` |
| FR-035 | `bhn-yvp5`, `bhn-unr7` |
| FR-036 | `bhn-grp9` |
| FR-037 | `bhn-f2gy` |
| FR-038 | `bhn-wqqi` |
| FR-039 | `bhn-8cz7` |
| FR-040 to FR-042 | `bhn-xooa` |
| FR-043 to FR-045 | `bhn-iby0`, `bhn-tkym` |
| FR-046, FR-047 | `bhn-li5a` |
| FR-048 | `bhn-mol-rk7c.2`, `bhn-ne1a` |
| FR-049 to FR-051 | `bhn-y6x2` |
| FR-052 | spec 010's `bhn-07u5` |
| FR-053 | `bhn-vuf2` |
| FR-054 to FR-057 | `bhn-5gaq`, `bhn-eopi`, `bhn-hge6`, `bhn-6u5n` |
| FR-058 | `bhn-5z9q`, `bhn-95yf`, `bhn-wqqi`, `bhn-iby0`, `bhn-tkym`, `bhn-grp9`, `bhn-mol-rk7c.1` |
| FR-059 | `bhn-x2rw` |
| FR-060 | `bhn-rs52` |
| FR-061 | `bhn-un52`, `bhn-ikuf` |
| FR-062 | `bhn-qp88`, `bhn-x2a0`, `bhn-nxyx`, `bhn-ikuf` |
| FR-063 | `bhn-un52` |
| FR-064 | `bhn-x2rw` |
| FR-065 | `bhn-x2rw`, `bhn-cegg` |
| FR-066 | `bhn-cegg`, `bhn-1024` |
| FR-067 | `bhn-eopi`, `bhn-yvp5` |
| FR-068 | `bhn-unr7` |
| FR-069 | `bhn-iby0` |
| FR-070 | `bhn-mol-rk7c.3`, `bhn-wqqi`, `bhn-xooa`, `bhn-tkym`, `bhn-mol-rk7c.1` |

## The task graph

The implement step has 43 children: the 38 task beads that remain after `bhn-j02u` left for spec 42, and five
new beads, `bhn-mol-rk7c.1` to `bhn-mol-rk7c.5`. The three gates wait through `blocks` on their phase's tasks;
`bhn-nzsx` waits on all 42 others. `tasks.graph.json` was regenerated from `bd list --parent bhn-mol-rk7c
--json`: 40 nodes, with the three enrolled beads `bhn-je3`, `bhn-x2rw` and `bhn-2dm` named by id, and 211
edges. A script then compared its nodes and edges with the live beads, and found no difference. `bd dep cycles`
reports no cycle. The low-findings bead `bhn-obnl` has no parent, so the graph leaves it out.

## needs-011

Spec 011's second fix pass is changing these. The tasks follow 011's current FRs, and the lead reconciles them.

- The finaliser signature: `bhn-mol-rk7c.2` finalises a job's result through `bhn-zjg6`.
- The wire-size bound and argument budget: the over-budget refusals in `bhn-95yf` and `bhn-ne1a`.
- The audit job id: `bhn-mol-rk7c.2` asserts the job's audit entry carries it.

## Owner questions

None. Each call this pass made is technical or about ownership, and is recorded above. Examples are the probe
limits of FR-066, the compile limits of FR-069, the wheel smoke test's move to spec 42, and the split of the
warm and job tasks. No call changes what a user sees or the constitution.
