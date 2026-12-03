<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# Research: FreeCAD runtime

**Spec**: [spec.md](spec.md) | **Plan**: [plan.md](plan.md) | **Date**: 2026-12-03

The spec has no open clarification. Each entry records a design decision, the reason for it and the alternatives considered.

## R1. Where the host side lives

- **Decision**: the list, the lookup, the locator, the download and the addon build step live in `benchhand_core.freecad`. The provider that runs under FreeCAD's Python lives in `providers/freecad`.
- **Rationale**: spec 010 FR-040 forbids the core from importing a provider's code. Spec 009's doctor check must read the lookup without starting a provider or using the network (009 FR-028, `bhn-mfw8`). The FreeCAD seam is already a core module, `benchhand_core.providers.environments.freecad` (spec 010 plan). The host side imports nothing from FreeCAD, so Constitution III holds. The prior branch made the same split for its code.
- **Alternatives**: all of it in `providers/freecad`, as the catalogue's owner field has it. Then the core would import a provider package, against spec 010 FR-040. The catalogue's owner field gains `packages/benchhand-core` when F1's contracts publish.

## R2. What the prior branch gives

- **Decision**: rebase the prior branch's FreeCAD commits (`e2958384` to `aa7591cd`), keep the code and tests that match this spec, and change the rest as the plan's blocks say.
- **Rationale**: Constitution VIII. The branch has 13 commits with about 1,550 test lines, and a security review of its install path that produced the ownership, ancestor and staging checks.
- **Reused**:
  - `contracts/env/freecad-versions.tsp` and `freecad-install.tsp`, and `freecad-versions.toml` with 1.1.4 from FreeCAD's release checksums (F1);
  - `versions.py` and `test_freecad_versions.py` (F1);
  - the lookup and version judgement in `probe.py` and `test_freecad_probe.py`. The lookup order is already the variable, then the managed install, then PATH, as clarify Q2 chose (F2);
  - `install.py`, `unpack.py` and `test_freecad_install.py`: staging, the extraction budgets, the entry counting, the ownership and ancestor checks, and the resolved launch path (F2, F3);
  - `in_freecad.py`'s marker-line report, which ignores FreeCAD's own start-up output (F6);
  - `docs/freecad-install.md`'s accepted limits, as user docs (F3).
- **Changed**:
  - the managed root moves from the macOS cache folder to the user data folder (R4);
  - Windows and the `7z` and `zip` archive kinds go (R5);
  - the probe's own `DoctorFinding` model gives way to `env/doctor`'s fields;
  - the download bounds read spec 009's registry;
  - the module list is FR-039's base cases: Part, TechDraw and Assembly, where the prior list had `Import` in place of `Assembly`.
- **Alternatives**: rewrite from the spec alone. That loses tested security fixes.

## R3. Reading a candidate's version

- **Decision**: the lookup runs `<candidate> --version` with an empty stdin, under `freecad.version_read_timeout_s`, with the allowlisted environment of spec 010 A-4. It reads the first three-part version from the output. A candidate whose read fails, times out or prints no such version is unlisted (spec edge cases).
- **Rationale**: `--version` starts no GUI and imports no workbench, so it is fast enough for SC-002. The prototype's `CAD_TOOL.version_args` is `("--version",)` (`reference/skills/cad-flow/tests/test_preflight.py:445`).
- **Alternatives**: run the module probe for every candidate. That takes seconds per candidate and belongs to the probe (FR-037).

## R4. The managed root

- **Decision**: `platformdirs.user_data_path("benchhand") / "freecad" / <version>`. On Linux this is `~/.local/share/benchhand/freecad/<version>`, or under `$XDG_DATA_HOME`, and on macOS `~/Library/Application Support/benchhand/freecad/<version>`. `BENCHHAND_FREECAD_ROOT` replaces the folder (FR-044).
- **Rationale**: clarify Q5. ADR-0024 already makes `platformdirs` a direct dependency of `benchhand`. The variable isn't a limit, so ADR-0024's rule against setting limits from the environment doesn't apply. It has its own name, because the prior branch's `BENCHHAND_CACHE_DIR` moved more than FreeCAD.
- **Alternatives**: D5's literal path on every platform. It ignores the macOS convention, which clarify Q5 chose.

## R5. Platforms and archive kinds

- **Decision**: the version-list contract names four platforms, `macos-arm64`, `macos-x86_64`, `linux-x86_64` and `linux-aarch64`, and two archive kinds, `dmg` and `appimage`. An entry lists only the platforms that FreeCAD's release has a download for.
- **Rationale**: benchhand runs natively only on macOS and Linux (spec 010 A-2, spec FR-004). The prior branch's Windows support and its `7z` and `zip` extractors have no user. Adding a platform later is a minor version.
- **Alternatives**: keep them for the container's build. The container image installs FreeCAD in its own build (spec A-6), not through the managed download.

## R6. How the provider's packages and the addons reach FreeCAD's Python

- **Decision**: F4 builds each environment in spec 010's folder for its key:
  - `site/`: the lock's packages, installed with `uv pip install --require-hashes --no-deps --target site/ --python-version <FreeCAD's> --python-platform <host's>` from the lock file, after its sha256 matches (FR-022). spec 010's builder policy decides the index and the network;
  - `Mod/<addon>/`: each addon checkout (R7);
  - `user/`: an empty FreeCAD user folder.

  The job runs `freecadcmd` with `PYTHONPATH=site/` and with `FREECAD_USER_HOME`, `FREECAD_USER_DATA` and `FREECAD_USER_TEMP` pointing into `user/`, whose `Mod` is a link to `Mod/`. So FreeCAD reads neither the user's settings nor their addons, and writes to neither (FR-023).
- **Rationale**: a folder installed with `--target` needs no virtual environment built on FreeCAD's interpreter. An AppImage's interpreter path changes on each run, so a venv tied to it breaks. The FreeCAD user folder variables are FreeCAD's own. F7 has a case that checks them on each qualified version, because their behaviour is FreeCAD's and can change.
- **Alternatives**:
  - a venv on FreeCAD's Python with system site packages. That breaks on AppImages, as above;
  - installing into FreeCAD's own `Mod` or site folders. FR-018 and FR-023 forbid it.
- **Open**: owner decision D1 settles which packages the lock may hold.

## R7. Fetching an addon at its commit

- **Decision**: for each addon, `git init`, then `git fetch --depth 1 --no-tags --no-recurse-submodules <url> <commit>`, then `git checkout --detach FETCH_HEAD`, then `git rev-parse HEAD`. The last result must equal the pinned commit (FR-020). Git runs with `core.hooksPath` set to an empty folder, `protocol.allow=never` with only `https` allowed, no credential helper, and the allowlisted environment. Each fetch is bounded by `freecad.addon_fetch_timeout_s`, and the checkout's size by `freecad.addon_fetch_max_bytes` (FR-021). The `.git` folder is removed after the check.
- **Rationale**: GitHub and most hosts serve a fetch of a single commit. A checkout by commit id needs no tag or branch to exist. The rev-parse check catches a host that answers with another object, which spec 005's handoff asks for (plan M19).
- **Alternatives**:
  - a source archive by commit. Its URL form differs per host, and its content can't be checked against the commit id;
  - `git clone`. It fetches every branch, and it follows the default branch first.
- **Need**: `git` on the host. Doctor reports it through the provider's manifest needs, and its absence fails F4's build with a fix.

## R8. The job runner

- **Decision**: each hook call writes a job spec to its `outDir`, then starts `freecadcmd job_main.py` as a fresh process in the provider's process group (FR-027, FR-043). The job spec's path travels in an environment variable, because `freecadcmd` opens every argument after the script as a document. The job writes its result to a temporary name and renames it, and the result carries the run's id (FR-028). The runner polls for a complete result, reads it once more after the job exits, and kills the job's group when it returns or at the deadline (FR-029 to FR-031).
- **Rationale**: these are the prototype's runner behaviours, each with a test (R11). The environment-variable channel is from the prior branch's probe and the prototype's `CAD_DRAWING_JOB` (`reference/skills/cad-drawings/tests/freecad_views_job.py`).
- **Alternatives**: running the hook's work in the provider's own FreeCAD process. Clarify Q3 chose fresh processes.

## R9. The probe

- **Decision**: the probe is the provider's `cli/run` hook `probe`. It runs `job_main.py` in probe mode, which prints one marker line with the version and the result of each module import. It returns an `Env.FreecadProbe` report. Where the host refuses to start the provider, the lookup's reason is the answer (owner decision D3).
- **Rationale**: FR-036 and FR-037. The marker line is from the prior branch's `in_freecad.py`.
- **Alternatives**: see owner decision D3.

## R10. The compatibility suite in CI

- **Decision**: `tests/freecad_compat/` runs in its own workflow, `freecad-compat.yml`. It runs on a pull request that changes `freecad-versions.toml` or `providers/freecad`, and nightly on `main`, on `ubuntu-24.04`, `ubuntu-24.04-arm` and `macos-14` runners. It installs each `supported` and candidate entry through the real download step, and caches the archives by sha256. The base cases are a headless start, the version read, the imports Part, TechDraw and Assembly, the TechDraw templates, and the private user folder of R6. A hook spec adds its golden case under the same harness (FR-045). A check in the PR job refuses a list in which an entry became `supported` without a passing run for its sha256 (FR-039).
- **Rationale**: `docs/testing.md` keeps FreeCAD out of the PR job. The nightly run catches a runner image change. Checking by the archive's sha256 ties the pass to the exact file.
- **Alternatives**: run the suite in the end-to-end job. It would run on every labelled PR and nightly, but it couldn't gate the list change on its own.
- **Limit**: `macos-x86_64` has no GitHub-hosted runner that is still current. That platform's entries are qualified on `macos-13` while it is available, and are otherwise listed only after a manual run.

## R11. The prototype oracles ported as tests

Each prototype case is ported only if it guards behaviour benchhand still has (`docs/testing.md`). From `reference/skills/cad-flow/tests/test_preflight.py`:

| Prototype case | Ported as | Change |
| --- | --- | --- |
| `test_configured_command_takes_priority` | `test_freecadcmd_wins_over_every_place` | none |
| `test_required_freecad_rejects_an_unusable_override_without_falling_back` | `test_unusable_freecadcmd_is_refused_without_fallback` | now without `CAD_REQUIRE_FREECAD`: it always refuses (FR-006) |
| `test_path_command_precedes_app_bundle_and_user_command` | `test_managed_then_path_then_bundle_then_appimage` | the managed folder comes first (clarify Q2) |
| `test_macos_bundle_precedes_user_command` | covered by the order case above | none |
| `test_installer_managed_appimage_location_is_not_searched` | `test_freecad_outside_the_searched_places_is_not_found` | the prototype's `/opt` location becomes any unsearched folder |
| `test_missing_configured_freecad_fails_with_install_hint` | `test_absent_freecad_fix_names_setup` | the fix names `benchhand setup`, not a manual install (spec 009 FR-028) |
| `test_templates_listed_inside_freecad_pass_after_its_mount_is_gone` | `test_appimage_paths_are_read_during_the_run` (F6) | none |

From `reference/skills/cad-motion/tests/test_freecad_assembly.py`, in F5's runner tests:

| Prototype case | Ported as |
| --- | --- |
| `test_result_must_be_valid_and_for_this_run` | `test_stale_or_invalid_result_is_refused` |
| `test_run_job_returns_on_valid_result_and_reaps_lingering_child` | `test_valid_result_returns_and_reaps_the_group` |
| `test_a_job_that_writes_its_result_and_exits_after_the_first_read_is_read_again` | `test_result_written_at_exit_is_read_again` |
| `test_a_partial_result_read_before_the_job_exits_is_read_again` | `test_partial_result_is_read_again_after_exit` |
| `test_the_job_never_leaves_a_partial_result_at_the_result_path` | `test_interrupted_job_leaves_no_partial_result` |

Not ported:

- `test_setup.py`'s cases that stop setup on a missing FreeCAD. The owner made the FreeCAD check optional (spec 009, lead decision 009-Q4), so they guard behaviour benchhand no longer has;
- `test_clean_envs.py`. Spec 010 retires the environment cleaner (010 FR-034);
- `freecad_views_job.py`. It is the drawings spec's golden case, not a runtime test.

## R12. The limits

- **Decision**: F1 registers the four entries of FR-040 in spec 009's registry, with `project may raise` false and ceilings of 16 times the default (ADR-0024 decision 7). F3 reads spec 009's `setup.download_*` entries, which spec 009 registers (`bhn-9ljy`). F5 registers no limit of its own, because the hook deadlines are spec 010's.
- **Rationale**: ADR-0024 decisions 2, 5 and 7.
- **Alternatives**: hook-level deadlines for each job. They would double spec 010's timers.
