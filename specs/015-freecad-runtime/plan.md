<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# Implementation Plan: FreeCAD runtime

**Branch**: `specs/015-freecad-runtime` | **Date**: 2026-12-03 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/015-freecad-runtime/spec.md`, owner's list item 28. The owner signed off the clarified spec at `90e53fe8` on 2026-12-03 (Inbox `msg_01M8XKTVPYAFHZN3WFDVRAW7PM`).

## Summary

benchhand finds a supported FreeCAD, installs one with consent, builds each FreeCAD provider's pinned addons and packages, and runs each hook call as its own headless FreeCAD job. The work splits at the process boundary:

- **The host side** runs in the server and the CLI and never imports FreeCAD. It holds the supported-version list, the lookup behind spec 010's `FreeCADPython` seam, the managed download that spec 009's `setup` runs, and this spec's part of the `freecad` environment build. It lives in `benchhand_core.freecad`, because the core may not import a provider's code (spec 010 FR-040) and doctor must read the lookup without starting a provider (research R1).
- **The provider side** runs under FreeCAD's Python in `providers/freecad`. It is the built-in `cad-app` provider on spec 010's runtime package. It holds the job runner and the module probe, and it hosts the hook bodies that other specs write.

The plan builds it in this order:

1. The contracts and the shipped list. Specs 009 and 010 read them, so they land first and alone.
2. The lookup. Specs 009 and 010 swap their stubs to it.
3. The managed download. Spec 009's setup swap runs it.
4. The `freecad` environment build: the addons, the lock and the provider's own packages. It waits on spec 010's environment builder.
5. The provider and its job runner. The hook specs build on it, with list item 34 (sheet metal) first.
6. The probe subcommand.
7. The compatibility suite and its CI workflow.

The prior branch at `aa7591cd` already holds most of the first three blocks, with tests (research R2). It is rebased and cut to this spec.

## Technical Context

**Language/Version**: Python 3.12 and later for the host side (`packages/benchhand-core/pyproject.toml`). FreeCAD's own Python for the provider side: 3.11 for FreeCAD 1.1.4, whose release archives carry `py311` in their names. So the provider package and its packages support Python 3.11, as `benchhand-provider` does (spec 010 plan, Technical Context). TypeSpec 1.18.0 for the contracts.

**Primary Dependencies**:

- Host side: `benchhand-contracts` for the generated models, and the standard library (`subprocess`, `hashlib`, `zipfile`, `urllib.request`, `tarfile`) as on the prior branch. `platformdirs`, which ADR-0024 already makes a direct dependency of `benchhand`, gives the managed root (research R4). The host needs `git` on PATH for addon fetches, which doctor reports (research R7). `hdiutil` on macOS mounts a `.dmg`, and an AppImage extracts itself.
- Provider side: `benchhand-provider` and `benchhand-contracts`, installed for FreeCAD's Python by the environment build (research R6, owner decision D1). FreeCAD's own modules are imported only here.
- No new third-party dependency.

**Storage**: nothing in the record. The managed installs go under `freecad/<version>` in the platform's user data folder for benchhand. Each install keeps an `install.json` record (`contracts/env/freecad-install.tsp`), written last. The environments are disposable folders under spec 010's environment cache, one for each key.

**Testing**: pytest, with the kinds in `docs/testing.md`:

- unit and API tests for the list, the lookup, the download and the environment build, with stand-in `freecadcmd` scripts that print a version. They need no FreeCAD and run on every PR (Constitution IX);
- the provider's own conformance and runner tests, with a stand-in `freecadcmd` that runs a plain Python job. Spec 010's kit runs them in CI;
- the compatibility suite, which downloads a real FreeCAD, in its own workflow (FR-039, research R10).

**Target Platform**: macOS (arm64, x86_64) and Linux (x86_64, aarch64), natively. Windows runs through the container (spec 010 A-2, FR-004).

**Project Type**: a host subpackage in the uv workspace, plus one provider package under `providers/`.

**Performance Goals**: the lookup answers within 2 s on a machine without FreeCAD (SC-002). A version read takes one `freecadcmd --version` per candidate, under `freecad.version_read_timeout_s`.

**Constraints**: spec 010's import-boundary test keeps FreeCAD and the provider out of the core (FR-034). No MCP tool downloads anything (FR-019). Every bound is a limit-registry entry (FR-040). Ruff's complexity limits apply as enforced (`AGENTS.md`).

**Scale/Scope**: one supported version at the start (FR-002), four platforms, one built-in FreeCAD provider.

The skill `lang-python`, which the brief names, isn't installed in this harness. Its standards are taken from `AGENTS.md`, `docs/testing.md`, ADR-0017 and ADR-0024.

## Constitution Check (before design)

*GATE: must pass before Phase 0 research. Rechecked after Phase 1 design, below.*

| Principle | Result | Evidence |
| --- | --- | --- |
| I. MCP is the workflow | Pass | No MCP tool of this spec's own. doctor and setup are spec 009's surfaces, and the probe is a provider subcommand that changes nothing (FR-019, FR-036 to FR-038). |
| II. Contracts have one source | Pass | Every new shape is TypeSpec under `contracts/env/` and `contracts/config/`, and no spec folder holds a contract (ADR-0017). |
| III. Every integration is a provider | Pass | FreeCAD runs only in the provider's process and its job processes. The host side runs `freecadcmd --version` as a subprocess and imports nothing from FreeCAD. spec 010's import-boundary test covers `benchhand_core.freecad` (FR-034). |
| IV. Flow is data, gates guide | Pass | No stage or gate logic. The probe's descriptor is class `none`. |
| V. Results are honest | Pass | An unlisted FreeCAD with `--allow-unsupported` gives UNKNOWN. An absent or refused FreeCAD gives the reason and the fix, never a pass. A stale or partial job result fails its hook (FR-008, FR-009, FR-029). |
| VI. Record is the truth | Pass | The installs and environments are outside the record and disposable. The probe leaves the record byte for byte unchanged (FR-038). |
| VII. STEP AP242 | Not applicable | This spec's outputs are installs, environments and reports. The hooks that read STEP from spec 016 belong to their own specs (FR-032). |
| VIII. Rewrite to the prototype's behaviour | Pass | No prototype code is copied. Its lookup and runner tests are ported as named cases (research R11). |
| IX. Tests test real behaviour | Pass | Stand-in executables drive the real lookup, download and runner. Only the compatibility suite needs FreeCAD, and it runs in its own workflow. |
| X. Public by default | Pass | No test-project data. The fixtures are synthetic archives and scripts. FreeCAD and addon output pass spec 010's disclosure filter (FR-035). |
| Constraints | Pass | Python only. No new dependency. |

No principle fails.

## Project Structure

### Documentation (this feature)

```text
specs/015-freecad-runtime/
├── spec.md
├── plan.md          # this file
├── research.md      # R1 to R12
├── data-model.md    # the entities and their rules
├── quickstart.md    # the validation runs
└── checklists/requirements.md
```

The shapes are under the repository's `contracts/` only (ADR-0017).

### Source code (repository root)

```text
contracts/
├── main.tsp                                  # imports the three new env files
├── env/freecad-versions.tsp                  # new, 0.1.0: the supported-version list
├── env/freecad-install.tsp                   # new, 0.1.0: the install record
├── env/freecad-probe.tsp                     # new, 0.1.0: the probe report
└── config/benchhand.tsp                      # changed: the freecad limits table

packages/benchhand-core/src/benchhand_core/freecad/
├── freecad-versions.toml                     # package data: the shipped list (FR-001, FR-002)
├── versions.py                               # load, validate, select by platform and status
├── host.py                                   # the machine facts: platform name, managed root, environ
├── lookup.py                                 # candidates, version read, selection (FR-005 to FR-012, FR-042)
├── locator.py                                # FreeCADPython for spec 010's seam (FR-010)
├── install.py, unpack.py                     # the download step (FR-013 to FR-019, FR-044)
├── addons.py                                 # this spec's part of the freecad environment build (FR-020 to FR-025, FR-041)
└── findings.py                               # the freecad.* finding codes

packages/benchhand-core/tests/freecad/        # unit and API tests with stand-in executables

providers/freecad/
├── pyproject.toml                            # requires-python >=3.11; depends on benchhand-provider
├── benchhand-provider.toml                   # kind cad-app, environment freecad, cli probe, needs.freecad
├── requirements.lock                         # hash-pinned packages for FreeCAD's Python (owner decision D1)
├── src/benchhand_cad_app_freecad/
│   ├── __main__.py                           # the provider entry point on benchhand-provider
│   ├── runner.py                             # the job runner (FR-027 to FR-031, FR-043)
│   ├── job_main.py                           # the in-FreeCAD side of a job: read the spec, write the result atomically
│   ├── probe.py                              # the cli/run probe (FR-036 to FR-038)
│   └── hooks/                                # empty: the hook specs add drawing, assembly and unfold
└── tests/                                    # runner and probe tests with a stand-in freecadcmd

tests/freecad_compat/                         # the compatibility suite (FR-039, FR-045), real FreeCAD only
.github/workflows/freecad-compat.yml          # its workflow (research R10)
```

**Structure decision**: the host side is a subpackage of `benchhand-core`, as on the prior branch. `providers/freecad` is the first member of `providers/` (design plan §2). Whether it joins the uv workspace or is built as its own project is decided with spec 010's B9 discovery rules for built-in providers. This plan assumes it is a workspace member that ships in the `benchhand` wheel as package data.

## Contracts (TypeSpec under `contracts/`)

The fields are in [data-model.md](data-model.md).

| File | Change | Bump | Owning spec |
| --- | --- | --- | --- |
| `contracts/env/freecad-versions.tsp` | New `Env.FreecadVersions`: versions with status, release page and platforms. The platform union is the four native platforms, and the archive kinds are `dmg` and `appimage` (research R5). | new, 0.1.0 provisional | spec 015 |
| `contracts/env/freecad-install.tsp` | New `Env.FreecadInstall`: the install record, with the executable's path relative to the install. | new, 0.1.0 provisional | spec 015 |
| `contracts/env/freecad-probe.tsp` | New `Env.FreecadProbe`: the verdict, executable, place, version, listed status and module results. Its findings reuse `env/doctor`'s `DoctorCheck` facts and fix fields instead of the prior branch's own finding model. | new, 0.1.0 provisional | spec 015 |
| `contracts/config/benchhand.tsp` | A `freecad` table with the four limits of FR-040, and the managed-root override is not in it: that is an environment variable (research R4). | minor | spec 009 owns the file. This spec adds the table, as ADR-0024 decision 2 allows. |
| `contracts/env/setup.tsp` | The `freecad.addons` example step goes, because addons build with the environment (clarify Q1). | patch, examples only | spec 009. The lead files it (spec A-11). |
| `contracts/provider/manifest.tsp` | The description of the `freecad` branch's `lock` changes from "the pure-Python dependencies the addons need" to cover the provider's own packages with compiled wheels too. | patch, description only | spec 005. Owner decision D1. |
| `contracts/provider/protocol.tsp` | An optional runtime report in the `initialize` result: the FreeCAD version and each addon's url and commit, held per process like `codeDigest`. | minor | spec 010. Owner decision D2. |

No breaking change. `docs/contract/versioning.md` gains the three new provisional entries.

## Tool descriptors (spec 011)

This spec owns no MCP tool. The `probe` subcommand is a `cli` entry with access `read`, mounted by spec 010 and described by spec 010's read descriptor (spec 010 FR-051 to FR-054, A-15). The doctor check and the setup step are parts of spec 009's `env.doctor` and `env.setup` descriptors.

## Build order and phases

Each block is one feature bead at the tasks step. A block that needs another spec's contract blocks on that contract's bead only, with a stub swap where the code needs one (beads-ledger rule). Every block is Phase 4.

| Block | Waits on | Unblocks | Stub until then |
| --- | --- | --- | --- |
| **F1. Contracts, the shipped list and the limits** | spec 009's registry on main (`benchhand_core.config.limits`) | spec 009's stamps of the list (`bhn-mfw8`, `bhn-unr7`); F2 to F7 | none |
| **F2. Lookup and locator** | F1; spec 010's seam contract task `bhn-1jr5` | `bhn-k9ib`, `bhn-mfw8` | none |
| **F3. Managed download step** | F1, F2; spec 009's registry entries `setup.download_*` (`bhn-9ljy`, related) | `bhn-unr7` | the four `setup.download_*` defaults as constants marked `STUB(<bhn-9ljy swap>)` until the entries are registered (ADR-0024 Consequences) |
| **F4. The `freecad` environment build** | F2; spec 010's freecad kind `bhn-5lyd`, the key `bhn-utti` and the builder policy (FR-076) | F5; list item 34 | none |
| **F5. The provider and its job runner** | F4; spec 010's runtime package (010 B4) | the hook specs: drawings, assembly solve and motion, list item 34 | none |
| **F6. The probe subcommand** | F5; spec 010's CLI mount (010 B11); owner decision D3 | doctor's fix text can name `benchhand freecad probe` | none |
| **F7. Compatibility suite and its workflow** | F5, F6 | the `supported` status of every new version | none |
| **F8. Review gate** | F1 to F7 and the swaps | the epic's close | none |

**What lands first for other specs**:

- F1 and F2 are the producers that specs 009 and 010 swap to. Neither needs spec 010's host, so they land before spec 010's B8 finishes.
- F3 lands next for spec 009's setup swap.
- Spec 016's kernel interface needs nothing from this spec, and this spec needs nothing from it. Its STEP files are the input of hooks that other specs write (spec 016 A-3).
- F4 needs spec 010's environment builder. It is the only block of this spec that waits on spec 010's host code.
- List item 34 waits on F4 and F5: the SheetMetal addon with its lock, and the runner that its `cad-app/unfold` hook uses.

### The existing beads, by block

| Bead | Spec | Block here | What it needs from this spec |
| --- | --- | --- | --- |
| `bhn-1jr5` | 010, the `FreeCADPython` seam and its stub | F2 waits on it | nothing; F2 implements its protocol |
| `bhn-5lyd` | 010, the freecad and system kinds in the host | F4 waits on it | F4's build step, which `bhn-5lyd`'s freecad branch calls (cross-epic note of 2026-12-03) |
| `bhn-k9ib` | 010, the locator swap | F2 | the real locator. At tasks, add a `related` edge to F2's locator task |
| `bhn-mfw8` | 009, the doctor check swap | F2 | the lookup with injectable machine facts, so `test_freecad_check_uses_spec28_lookup` runs it on a fixture machine |
| `bhn-unr7` | 009, the download step swap | F3 | the step and the producer tests below |
| `bhn-5sk5` | repo tooling, Renovate and `just pins-refresh` | F1 and F7, related | a regex manager entry for `freecad-versions.toml`. A bump still passes F7 before it becomes `supported` (spec A-9) |

No bead moves. Each stays in its own spec. The FreeCAD-specific tasks are F-block tasks of this spec.

**`bhn-unr7`'s producer tests**, which F3's tasks carry by these names:

- `test_select_platform_version`
- `test_install_location`
- `test_sha256_refused`
- `test_extract_escape_refused`
- `test_extract_link_refused`
- `test_failure_cleans_staging`
- `test_transfer_deadline`
- `test_fetch_limit`
- `test_extract_limits`
- `test_publish_destination_link_refused`
- `test_interrupted_publish_keeps_install`

The prior branch's install tests cover most of them under longer names (research R2). F3 renames them, keeping their bodies where they still match.

### What each block holds

- **F1**:
  - the three env contracts and their examples;
  - `freecad-versions.toml`, with 1.1.4 for each platform that FreeCAD's release has a download for, from its release checksums;
  - the `freecad` limits table and its four registry entries;
  - `versions.py` and the contract tests in `tests/`.

  Ported from the prior branch: `contracts/env/freecad-versions.tsp` and `freecad-install.tsp`, `versions.py` and `test_freecad_versions.py`, minus Windows and the `7z` and `zip` kinds (research R5).
- **F2**: `host.py`, `lookup.py`, `locator.py` and `findings.py` (FR-005 to FR-012, FR-042, FR-044). Ported from the prior branch: `probe.py`'s lookup and version judgement, whose order is already managed then PATH, and `install.py`'s ownership and ancestor checks. Its cases include the prototype's lookup tests (research R11).
- **F3**: `install.py` and `unpack.py`: staging, the `dmg` and AppImage extractors, the budgets, atomic publication and cleanup (FR-013 to FR-019). Ported from the prior branch, with three changes: the managed root follows research R4, the bounds read the registry, and the step takes consent as an argument for spec 009.
- **F4**: `addons.py`, called from spec 010's freecad branch. It fetches each addon at its commit, checks the commit, installs the lock's packages for FreeCAD's Python and builds the private FreeCAD user folder (FR-020 to FR-025, FR-041, research R6 and R7).
- **F5**: `providers/freecad`: its manifest, the entry point, `runner.py` and `job_main.py`, and the runner tests (FR-026 to FR-035, FR-043). spec 010's kit runs against it.
- **F6**: `probe.py` and its `cli` entry (FR-036 to FR-038), under owner decision D3. Ported from the prior branch: `in_freecad.py`'s marker-line report and the module list.
- **F7**: `tests/freecad_compat/` with the base cases of FR-039 and the harness that hook specs add golden cases to (FR-045), the workflow, and the CI check that refuses a `supported` entry without a passing run.
- **F8**: run the review gate against a mktemp copy of a real record, as spec 010's gate does, with every swap in place.

## Cross-spec interfaces

| Id | Spec | Interface | State |
| --- | --- | --- | --- |
| X1 | 010 | `FreeCADPython.find()` returns an interpreter, or a reason with a fix (010 M8, R10) | F2 implements it. The interpreter is the FreeCAD executable; spec 010 sets `FREECADCMD` from it. |
| X2 | 010 | the freecad environment build: spec 010's builder hands F4 the key's folder and its policy, and F4 fills it | Spec 010's FR-032 and `bhn-5lyd` change under clarify Q1; the lead files it (spec A-11). |
| X3 | 009 | the lookup for the doctor check, and the download step for setup (009 M11, FR-028, FR-034, FR-068) | F2 and F3. Spec 009 drops `freecad.addons` (spec A-11). |
| X4 | 005 | the manifest's `addons` and `lock` shapes (005 FR-031, FR-032) | Used unchanged, apart from the description patch of owner decision D1. |
| X5 | 011 | the provenance stamp carries FreeCAD's version and the addon commits (FR-033) | Owner decision D2. |
| X6 | 016 | the STEP files that cad-app hooks read (016 A-3) | No interface of this spec. |
| X7 | 013 | whether a result from another FreeCAD version or commit is stale | Spec 013 decides it (draft PR #129, pending clarify). This spec only reports the facts (spec A-7). |
| X8 | 014 | the MCP server exposes no FreeCAD tool of its own | spec A-4. Spec 014 is being written in parallel. |

## Constitution Check (after design)

The design changes no result of the first check. Two points are rechecked:

- **III.** `benchhand_core.freecad` starts `freecadcmd` and `git` as subprocesses and imports neither FreeCAD nor `providers/freecad`. Spec 010's import-boundary test gains `benchhand_core.freecad` in its scan. The provider package is found as a built-in provider's manifest and is never imported by the host.
- **IX.** Only `tests/freecad_compat/` needs FreeCAD, and it runs in its own workflow, not in the PR job (`docs/testing.md`, "Keep the PR job fast").

## Decisions for the owner

These are hard to reverse, and the sources don't make them.

- **D1. How the provider's own packages reach FreeCAD's Python.** The provider runs on `benchhand-provider`, which needs `benchhand-contracts` and so `pydantic-core` and `regress`, both compiled. FreeCAD bundles none of them. The manifest's `lock` says it holds the pure-Python packages the addons need.
  - **(a), recommended:** one hash-pinned lock for each built-in FreeCAD provider, covering the addons' packages and the provider's own. It holds wheels for FreeCAD's Python version on each supported platform. F4 installs it into the environment's folder, and the job runs with that folder on FreeCAD's import path. The manifest's description of `lock` changes in a patch to spec 005's contract.
  - (b) a second, separate lock field for the provider's own packages: a minor change to spec 005's manifest contract.
  - (c) a provider runtime without pydantic for FreeCAD, validating with a plain-JSON subset: a second runtime for spec 010 to keep.
- **D2. Where FreeCAD's version and the addon commits enter provenance (FR-033).**
  - **(a), recommended:** an optional runtime report in the `initialize` result, with the runtime's name and version and each addon's url and commit. The host keeps it for the process, as it keeps `codeDigest`, and spec 011's stamp carries it through `ProviderUse`. This is a minor change to spec 010's protocol contract, which spec 010 and spec 011 would each take up.
  - (b) a field on every `cad-app` hook result: four result shapes owned by four specs.
- **D3. The route of `benchhand freecad probe`.** Spec FR-036 makes it a provider subcommand. Spec 010's host starts a FreeCAD provider only under a supported FreeCAD (010 FR-032). So for an absent, removed or unlisted FreeCAD, the mount exits 2 with the lookup's reason as an `infra.provider.*` finding, and never prints the probe report. The `absent` verdict and the unsupported-version case of FR-037 would then never appear.
  - **(a), recommended:** keep FR-036's provider route, and state that the lookup's refusal is the probe's answer in those cases. The probe report carries the cases where FreeCAD starts: `supported`, `deprecated`, `unknown` and an unsupported module. FR-037's verdict list is amended to match, which needs the owner's word.
  - (b) make the probe an in-process `benchhand.cli` entry point in the core, which runs `freecadcmd` as a subprocess. It reports every verdict with one contract, but FR-036 and the catalogue's `freecad probe` row change.

## Questions settled in the plan

The research decisions R1 to R12 settle the rest. The ones a reviewer would check first:

- the host side lives in `benchhand_core.freecad` (R1);
- Windows and the `7z` and `zip` archive kinds leave the version-list contract (R5);
- the managed root is `platformdirs.user_data_path("benchhand")`, and its override is `BENCHHAND_FREECAD_ROOT` (R4);
- addons are fetched with `git` at their commit, with hooks off and no submodules, and FreeCAD runs with a private user folder for each environment (R6, R7);
- the compatibility suite runs in its own workflow, on a change to the list and nightly (R10).

## Extension hooks

`.specify/extensions.yml` registers one `after_plan` hook, `speckit.agent-context.update`, which is optional. It isn't run in this step; the lead runs it if wanted.

## Complexity Tracking

No constitution violation needs justifying.
