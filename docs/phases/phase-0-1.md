# Phases 0 and 1: gate document

Status: waiting for the owner's review. Written 2026-11-27 against `main` at `fb9cb2e`. It replaces the 2026-11-25 version, written at `41598c2`, which is out of date: it listed migrate and evidence as not built. Phase 2 stays unmerged until the owner approves this (`docs/design-plan.md`, Steps).

Verdict:

- **Phase 0: partly met.** Everything is on `main` except two probe results. The Codex / ChatGPT desktop app was never run, and Kiro's tools never reach the model.
- **Phase 1: partly met.**
  - On `main`: the record, jobs and provider-protocol contracts, the record service (read, write, validate, migrate, evidence) and the job service. They ran against a copy of the test project.
  - Pending merge: the envelope, flow and policy contracts.
  - Partial: the port of the prototype's record test cases.
  - The current test project can't migrate as it stands. It uses three changes that landed in the prototype after the pinned commit `412b5d9`.

## Exit criteria

Criteria are the bullets of Phase 0 and Phase 1 in `docs/design-plan.md:539-550`. Log numbers refer to the raw logs listed at the end.

### Phase 0: repo and contracts

| # | Criterion | Status | Evidence |
|---|---|---|---|
| 0.1 | Repo with a uv workspace, a pnpm `ui/`, CI, complexity limits, the slopvac prose check, and the repo name only in `release.toml` | met | Workspace of `packages/*`: `pyproject.toml:9`. pnpm: `ui/pnpm-workspace.yaml`. CI steps (ruff, pytest, reference map, wheel tests, ui typecheck, contracts check and drift, prose gate): `.github/workflows/ci.yml:72-89`. Complexity limit 10, enforced with no baseline: `pyproject.toml:34-39`. Repo name: `release.toml:3`. CI run 45962901036 on `fb9cb2e` succeeded. CodeQL default setup is configured with 0 open alerts (log 16). The prose gate runs on pull requests only (`ci.yml:84`). |
| 0.2 | Reference material imported with its history | met | `c4aed06`; `reference/` holds 35 prototype `cad-record` test files (`reference/skills/cad-record/tests/`). The prototype's commits sit below the import in `git log` (for example `827ee45`). |
| 0.3 | ADRs for D1 to D17 | met | `docs/adr/0001` to `0017` match D1 to D17 by number (`docs/adr/README.md`). ADR-0018 to 0020 came after. |
| 0.4 | Provider protocol contract, as prose and as `contracts/` | met | `docs/contract/provider-protocol.md`; `contracts/provider/protocol.tsp` and `manifest.tsp`; conformance fixtures for every message shape (`5c7fa30`). |
| 0.5 | Dev probe run by hand in the 7 hosts, results in `docs/client-support.md` | partly met | Rows exist for Claude Code CLI (headless and interactive), Codex CLI, OpenCode (headless; the run aborted at the form), Pi (headless and interactive) and Claude Desktop (`docs/client-support.md:9-16`). Kiro lists the probe tools, and they never reach the model (`:15`). The Codex / ChatGPT desktop row is empty, "manual run needed" (`:17`). Two probe fixes wait for a rerun: Claude Code's form call (`:13`) and the Claude Desktop widget (`:16`). The plan expected the "?" cells settled in Phase 0 (`docs/design-plan.md:647`). |

### Phase 1: contracts and core

| # | Criterion | Status | Evidence |
|---|---|---|---|
| 1.1 | Record contracts | met | 20 record contracts in `contracts/record/*.tsp`. With common (1), jobs (1) and provider (2), 24 schemas are published under `packages/benchhand-contracts/src/benchhand_contracts/schemas/`. |
| 1.2 | Provider protocol contract | met | As 0.4. |
| 1.3 | Envelope, flow and policy contracts | pending merge | `main` has the finding contract (`contracts/common/finding.tsp`) and the gate-mode contract of `hw/policy.yaml` (`contracts/record/policy.tsp`). It has no envelope, no `flow.yaml` contract and no rule-list or contribution contract. They are on `pi-subagents/task-1-292fbf0-6f05-s0-t0` (7 commits ahead, tip `c5699bc`), in their final fix round. See [Pending merge](#pending-merge-envelope-flow-and-policy-contracts). |
| 1.4 | Codegen with a CI drift check | met | `just contracts-check` exited 0 (log 15): 25 TypeSpec files formatted, 25 schemas meta-validated, generated files up to date. `ci.yml:81-83` runs the check and the drift step. The breaking-change half is tested (`tests/test_contracts_gen_breaking.py`), but it was skipped on this run: "no release tag reachable from HEAD". It has not yet compared against a real release. |
| 1.5 | `benchhand-contracts` | met | Generated models and validators (`packages/benchhand-contracts/src/benchhand_contracts/validation.py:55`); the 2 wheel tests install it in a fresh venv and pass (log 12c). |
| 1.6 | Record service: typed reads and writes | met | `packages/benchhand-core/src/benchhand_core/record/store.py:313` (`read_record`), `:330` (`load_record`), `:457` (`save_record`, which checks file identity and round trip before touching a file); 39 tests in `tests/record/test_record_store.py`. On the migrated copy: 26 parts and 45 decisions read, 0 read errors. |
| 1.7 | `validate` | met | `record/validate.py:43`; 54 tests in `test_record_validate.py`. On the migrated copy: 0 findings. On the unmigrated copy: 364, the designed refusal. |
| 1.8 | `migrate` | met at the pinned commit | `record/migrate/service.py:674` (`migrate`) and `:822` (`undo`); 11 rules in `record/migrate/rules.py:28`; 81 tests in `test_migrate_service.py` and `test_migrate_rules.py`. Dry run, apply, undo, and resume after a stop all ran on the test-project copy ([Verification](#verification-on-the-test-project)). It refuses the current project until three prototype changes are ported. |
| 1.9 | `evidence` | met as a library, one gap on real data | `record/evidence/assess.py:383` (`assess`), `reader.py:394` (`read_built_version`); 128 tests, with lamp-arm goldens pinned to `412b5d9` (`tests/record/evidence/lamp_arm_*.412b5d9.json`). It reads and assesses; nothing writes evidence, and no CLI or tool calls it yet. On the test project, build staleness is not computed for v10, v17 or v18. |
| 1.10 | Keep migrate extendable; port each later prototype change by its own step | partly met | The mechanism exists: one table row and one fixture per prototype change (`docs/contract/record-migration.md:51`) and `just reference-changes`. Nothing has been ported since `412b5d9` (`release.toml:9`). Since then 13 prototype PRs merged and 26 are open (log 03). A survey of #331 to #341 is on the unmerged branch `pi-subagents/task-1-cedbffd-427e-s0-t0` (`086dccc`). |
| 1.11 | Port the `cad-agent` record test cases as acceptance fixtures | partly met | Ported: the validator cases that still hold (`test_record_validate.py:1`), the evidence cases (`test_evidence.py:1-5`) with the lamp-arm goldens, one fixture pair per migrate rule, and the process and run-record cases of the job service (`test_job_process.py:1`, `test_job_recovery.py:1`). The prototype has 35 `cad-record` test files and no list says which are ported; only `test_evidence.py` is cited by path. Version and release cases wait for Phases 2 and 4. `examples/lamp-arm/` exists only under `reference/`. |
| 1.12 | Job service | met | `packages/benchhand-core/src/benchhand_core/jobs/service.py:119`; 40 tests. Live on the copy: a shell job ended `succeeded` and returned its result, and `sleep 30` ended `cancelled` with exit -15 (log 18). |
| n/a | Versioning (snapshot, seal, verify) and release packaging | moved | Moved out of Phase 1 by the owner on 2026-11-25: versioning to Phase 2, release packaging to Phase 4 (`docs/design-plan.md:547`). |

Tests at `fb9cb2e`: 658 passed and 0 skipped (376 under `packages/`, 282 under `tests/`), plus 2 wheel tests (logs 12, 12b, 12c). The first full run skipped 14 tests under `tests/` because `pnpm install` hadn't run in `contracts/` and `ui/`. `just typecheck` exited 0, and `just reference-map` passed (205 entries) with `BENCHHAND_REFERENCE_DIR` set.

### Built ahead, waiting for their gate

These are later phases. They are not part of the Phase 0 and 1 criteria, and they are not on `main`.

| Work | Branch | State | Phase |
|---|---|---|---|
| Provider runtime (framing, initialize negotiation, hook dispatch, cancel, progress, artifacts, conformance kit) | `pi-subagents/task-4-a307ae9-5a16-s0-t0` | 7 commits ahead, tip `92099ba` | 4 |
| FreeCAD (`freecad-versions.toml`, managed install) | `pi-subagents/task-5-e1402fe-4bd3-s0-t0` | 13 commits ahead, tip `aa7591c` | 4 |

Also on `main`, outside the criteria: the architecture pages and function map (`docs/architecture/`), the D2 domain-model diagrams, the CEL research (`research/`), and ADR-0019 and ADR-0020.

### Pending merge: envelope, flow and policy contracts

Branch `pi-subagents/task-1-292fbf0-6f05-s0-t0`. The supervisor fills in this section after the merge.

- Merge commit:
- Contracts that landed (envelope, flow, rule lists, policy contribution):
- Drift check and tests on the merged `main`:
- Status of criterion 1.3:
- Owner decision recorded on composing providers' rule lists:

## Verification on the test project

Source: `/Users/sjors/personal/dev/benchhand-test-project/hw`, 4,220 files, 418 MB, 26 parts, 45 decisions, `record_version: 2`, stage `detail`, latest build v18. The project has moved since the 2026-11-25 run, which saw 29 parts.

The original was only read. I copied it to a `mktemp -d` directory (`diff -rq` found the copy identical, log 00), ran everything on copies, and deleted the directory at the end. Raw logs are in `.git/agent-scratch/phase-gate/` in the main repo's git dir, not committed.

`main` has no `record validate` and no evidence command. `benchhand --help` lists `version` and `record`, and `record` has only `migrate` (`packages/benchhand/src/benchhand/cli.py:21,29`). I ran `validate()` and `assess()` through the Python API with the driver scripts kept beside the logs. `benchhand` below means `uv run benchhand` from this worktree.

| Step | Command | Exit | Result |
|---|---|---|---|
| 1. Before migrate | `validate.py <project>` (`read_record`, `validate`) | 1 | 50 read errors, 364 findings: 211 `decision.reference`, 150 `record.schema`, 2 `record.unreadable`, 1 `record.version_unsupported`. 26 parts read, 0 decisions read. Log 01. |
| 2. Migrate, dry run | `benchhand record migrate hw` | 1 | Refused. 49 files would change; 18 `migrate.gate_decision` (info); 7 `record.schema` errors: 6 `limits_mm` keys in `hw/interfaces.yaml` and 1 `bench` kind at `hw/assembly.yaml#/operations/0/kind`. Log 02. |
| 3. Migrate, apply | `benchhand record migrate --apply hw` | 1 | `refused: 0 of 49 files`. `hw/` stayed byte-identical, with no backup and no lock. Log 04. |
| 4. Strip what v3 can't hold | `strip.py` on a second copy | 0 | Dropped 8 `bench` and 18 `place` operations (76 to 50), every `instructions` key and 6 `limits_mm` keys. The dry run then ended `ready: 49 files`, exit 0. Log 05. |
| 5. Apply on the stripped copy | `benchhand record migrate --apply hw` | 0 | `applied: 49 of 49 files`. The preimages went to `.benchhand/migrate-backups/<UTC>/` with `manifest.json` and `COMPLETE`; the command printed its `--undo` line. `diff -rq` listed exactly 49 changed files, so the other 4,171 are byte-identical. Log 06. |
| 6. Validate after | `validate.py <project>` | 0 | `record_version: 3`; 0 read errors, 0 findings; 26 parts, 45 decisions read. Log 07. |
| 7. Undo | `benchhand record migrate --undo <backup>` | 0 | `undone: 49 files`; `diff -rq` against the pre-apply tree found no difference; the backup stays. Log 10. |
| 8. Stop mid-apply, then recover | `crash_apply.py <project> N` kills the apply after N written files, as `test_migrate_service.py::_crash_after` does | | Log 11. |
| 8a. Stop after 1 file | rerun `--apply` | 1 | `migrate.locked`, naming `--resume` and `--undo`. |
| 8b. | `--apply --resume` | 0 | `applied: 48 of 48 files`, one backup, tree identical to a clean apply. |
| 8c. Stop after 25 files | rerun `--apply`, then `--apply --resume` | 1, 0 | Same refusal; resume wrote 24 files; identical to the clean apply. |
| 8d. Stop after 25 files | `--undo <backup>` | 0 | `undone: 25 files`; identical to the original. |
| 9. Evidence, v18 | `evidence.py <project> v18 [<prototype guidelines>]` (`read_built_version`, `assess`) | 0 | 558 obligations: 27 pass, 6 stale, 453 unknown, 72 waived. One finding: `evidence.staleness_not_computed` (error). The acceptance digest formed. The result is the same with and without the shipped guideline sets. Logs 08. |
| 10. Evidence, v17 and v10 | same | 0 | Same tally. v17: 1 packet collected. v10: 3 packets, 37 `packet.unexpected` warnings, plus the same error. Logs 09. |
| 11. Jobs | `jobs_smoke.py <project>` | 0 | See criterion 1.12. Log 18. |

### Surprises

1. **No validate or evidence command.** Only `record migrate` exists as a CLI. The plan's CLI lists (D1 and Phase 3) name neither. The record operations arrive as `record.*` MCP tools in Phase 3.
2. **The test project is ahead of the pin.** It uses `bench` operations (prototype #334), `instructions` keys on operations (#334), and `limits_mm` on fits (open PR #348). It also uses `place` operations, which the plan schedules for Phase 2 (section 12b). Migrate refuses it, correctly, until the contracts and rules for these exist.
3. **The sealed snapshots carry the same keys.** The v18 and v17 snapshots hold `limits_mm`, and the v10 snapshot holds a `bench` operation. The in-memory upgrade can't read them, so staleness comes back `not_computed` with one error per version. For v18 the error names `interfaces.yaml: /interfaces/19/limits/locating_fit`.
4. **Packets don't change the tally.** v10, v17 and v18 give identical counts (27, 6, 453, 72) although they collect 3, 1 and 0 packets. I did not trace why. A likely cause is the missing staleness, which is an assumption.
5. **The breaking-change check had nothing to compare.** `contracts-check` printed "no release tag reachable from HEAD; skipping the breaking-change check".
6. **The shipped guideline sets aren't a package asset.** `read_built_version` takes a directory (`record/evidence/reader.py:394`). I passed the prototype copy's `skills/cad-record/assets/manufacturing/guidelines`.

## Open items for the owner

1. **Composing policy providers' rule lists** (`docs/adr/0020-cel-rule-pipeline.md:207-213`; `docs/design-plan.md:162,648`). The contracts branch proposes the following, pending confirmation:
   - per kind, evaluate the contributed lists in ascending provider name, then the flow's own list;
   - for `checks_by_iteration`, `dispatch` and `fidelity`, the first list whose output is not the kind's no-match value (`[]`, `"unknown"`, `"none"`) wins;
   - for `rigor`, every list must give true;
   - a contributed list ends with its kind's no-match value.

   The owner confirms or changes this composition and its order. Until then it is undecided, and Phase 2 builds the merge after it is decided.
2. **53 `basis: inferred` entries in the reference map.** They are entries of `docs/architecture/reference-map.yaml` whose home the plan's behavioural reference map doesn't name (header, `:18`). They are not in the migrate output, which has no such notion. They cover 127 prototype files, which is the "about 130" (`inferred.py`, log 13). By status: 36 `planned`, 7 `partial`, 9 `dropped` and 1 `ported`. By phase: 8 in Phase 1, 15 in Phase 2, 5 in Phase 3, 13 in Phase 4, 1 each in Phases 5 and 6, and 10 with no phase. The owner confirms or corrects the homes. The 10 with no phase need a phase first.
3. **Probe gaps.** Run the Codex / ChatGPT desktop app, and settle Kiro's tool exposure (`docs/client-support.md:15,17`). The 2026-11-25 document records both as paused at the owner's request.
4. **Advance the pin.** 13 merged and 26 open prototype PRs follow `412b5d9`. The owner picks which to port first and when `release.toml` `reference_commit` moves (ADR-0015, `just reference-changes`).
5. **Scope of decisions that migrate leaves unscoped** (ADR-0019, line 31). Migrated decisions carry no approval scope. Phase 2 must treat them either as covering the whole stage or as needing confirmation at the next gate.
6. **Shipped guideline sets** become a package asset when the guideline catalog is ported (`docs/design-plan.md:649`). Until then the caller names the directory.
7. **No ledger of ported test cases.** Criterion 1.11 can't be checked mechanically. Adding a `tests` field to the reference map is a possible fix; the owner decides.
8. **Gaps the architecture pages list.** Each is a plan gap, not a Phase 1 defect:
   - the middleware chain, the provider host, `viewer-ocp` and `policy-default` have no phase (`docs/architecture/containers.md:181`);
   - the envelope and the annotation set each appear in two phases (`docs/architecture/layers.md`, "Where the plan and the code differ");
   - a freeze without a digest, artifact placement and the migrate entry point are open (`docs/architecture/data-flow.md:344-351`).
9. **Beads** `benchhand-fct` (drawing fixes, Phase 4) and `benchhand-3fc` (ignore rules for setup, release and validate) carry over from the 2026-11-25 document. I did not recheck them.

## What Phase 2 starts with

1. Merge the envelope, flow and policy contracts and fill in the section above. The flow engine builds on them.
2. The owner's answers to open items 1 and 5.
3. The prototype changes the test project already needs, each as its own reviewed step with a contract change, a migrate rule, a fixture, and a pin move:
   - `make_buy: existing` and the occurrence `role` (#333, #337);
   - the `bench` kind and `instructions` (#334);
   - `place` with `retained_by` (plan section 12b);
   - fits by explicit limits (#348, still open in the prototype).

   The annotation set and test-coupon evidence follow (plan Phase 2).
4. Version snapshots, seal and verify. Evidence staleness for v10 to v18 depends on reading these snapshots, and the freeze and `--since-version` baselines use them.
5. `flow.yaml` and its interpreter, the CEL pipeline of ADR-0020 and the rule lists. ADR-0020 leaves four choices to Phase 2: where a user's bundle lives, how a scope is declared, the first profile's extensions, and the enum lint (`docs/adr/0020-cel-rule-pipeline.md:214-217`).
6. Decision records, the VOID cascade, scoped approvals (ADR-0019), and `flow/guides/*.md`.

## Raw logs

In `.git/agent-scratch/phase-gate/`: `00-copy` to `18-jobs-smoke`, the driver scripts (`validate.py`, `evidence.py`, `strip.py`, `crash_apply.py`, `jobs_smoke.py`, `inferred.py`), and the evidence results as JSON.
