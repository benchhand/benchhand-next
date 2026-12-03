<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# Implementation Plan: Build kernel interface

**Branch**: `specs/016-build-kernel-interface` | **Date**: 2026-12-03 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/016-build-kernel-interface/spec.md`, owner's list item 29. The owner signed off the clarified spec on 2026-12-03 (Inbox `msg_01M8XMKGT1F84FWFT5JFB54T6D`).

## Summary

The plan gives the `kernel` provider kind real hook contracts, two built-in kernel providers, the `model.*` tools over them and the part SDK. It builds them in this order:

1. **K1, the contracts.** The kernel hook params and results, the tool inputs and descriptors, the version-diff result, the part build record and the kernel settings table. This is what other specs block on, so it lands first and alone.
2. **K2, the part SDK** (`benchhand-sdk`). It needs no host and no provider, so it runs in parallel with K3.
3. **K3, the kernel provider package**: header parsing, the worker pool, the write guard, quiet OCCT logs and the stdout capture.
4. **K4, the build**, in two halves: the `kernel/build` hook in the provider (K4a), and `model.build` in the server (K4b), which writes the staged build.
5. **K5, export** (STL and the 3MF writer). **K6, inspect.** **K7, diff.** These three can run in parallel once K4a lands.
6. **K8, the standalone script** (FR-050), and the closing end-to-end build.

Every block is Phase 4. Until K4b passes its end-to-end test, the `model.*` tools ship behind the flag `kernel-tools`, which is off by default.

## Technical Context

**Language/Version**: Python 3.12 and later for the host and core (`pyproject.toml:6`, ruff `py312`). Each kernel provider runs the Python that its lock names, CPython 3.12 for both at first: CadQuery on OCP 7.9, and build123d on OCP 8.0 (plan §6; ADR-0013). TypeSpec 1.18.0 for the contracts.

**Primary Dependencies**:

- Host side: `benchhand-core`, with spec 010's `benchhand_core.providers`, spec 004's job service, spec 003's storage, spec 006's resolver, spec 007's completeness rule, spec 005's parameter specs and spec 011's chain. Nothing new.
- Provider side: `benchhand-provider` (spec 010's runtime package) and `benchhand-contracts`. The kernel itself comes from each provider's lock, never from the workspace environment (research R1).
- Kernel pins: `cadquery` for one provider; `build123d`, `bd_warehouse==0.4.0` and `bd_materials==0.2.6` for the other (CAD D-10; bead `bhn-s63`).
- The 3MF writer uses the standard library only: `zipfile` and `xml` (research R6). The test suite reads the result back with `trimesh`, which the prototype already uses, and with `lib3mf` in strict mode where a wheel exists.
- One digest helper: `benchhand_core.record.evidence.fingerprints.digest`. The part key uses it (research R4). No second canonical-JSON hasher is written.

**Storage**: none of its own. `model.build` writes the staged build into spec 003's `.benchhand/staging/<job-id>/`, with `build.json` last (FR-014). A provider writes only under the request's `outDir` (FR-055).

**Testing** (`docs/testing.md`):

- Unit tests: `packages/benchhand-core/tests/kernel/` for the host side (part key, tree message, staging write, limits), and `providers/kernel/tests/unit/` for the parts that need no kernel (header parser, 3MF writer, mesh checks, STEP header fixer, the diff budget logic).
- Contract tests in `tests/`, for the new contracts' examples.
- API tests in `packages/benchhand-core/tests/api/test_model_tools.py`. They drive the tools through spec 011's chain and spec 010's host against a fake kernel provider, with no real kernel.
- Kernel tests, which need a real kernel, are the provider's own tests (`docs/testing.md`, Rules). They live in `providers/kernel/tests/kernel/` and `packages/benchhand-sdk/tests/`, and run in each kernel's environment as their own CI job (`just kernel-test cadquery|build123d`).
- End to end: `tests/e2e/test_lamp_arm_build.py`, the public lamp-arm example built and exported through MCP.
- The prototype oracles are ported as named cases; see [Prototype oracles](#prototype-oracles).

**Target Platform**: macOS and Linux natively, Windows through the container (spec 010, FR-069).

**Project Type**: one provider package in the uv workspace, a library package (the SDK) published to PyPI, host-side modules in `benchhand-core`, and new contracts.

**Performance Goals** (estimates; bead `bhn-3muc.1` re-measures them):

- A cold build of one small part takes under about 5 s beyond the kernel import. No measurement backs this estimate yet.
- An unchanged rebuild is served from stored records, with zero kernel calls (SC-003).
- A diff of two lamp-arm versions finishes inside `kernel.diff_time_budget_s`, default 30 s.

**Constraints**:

- ruff at zero, with `C901` at 10, and `just typecheck` clean;
- no host or core module imports a kernel (spec 010 FR-040, and its import test);
- limits come from the registry, marked `STUB(bhn-ektj)` until an entry exists (ADR-0024);
- no new dependency in `benchhand-core`.

**Scale/Scope**: 55 FRs, 7 stories, 8 tools. The largest fixture is lamp-arm, with 19 STEP files.

## Constitution Check (before design)

*Gate: must pass before Phase 0 research. Rechecked after Phase 1 design, below. Constitution v1.0.0.*

| Principle | Result | Evidence |
| --- | --- | --- |
| I. MCP is the workflow | Pass | Each `model.*` tool is a spec 011 descriptor, which spec 014 registers. `sdk://describe` is an enhancement over the baseline tool `sdk.describe` (FR-049). No step needs more than tool calls with text results. |
| II. Contracts have one source | Pass | Every new shape is TypeSpec under `contracts/` (K1). This spec has no `contracts/` folder of its own. The generated pydantic models are the only Python form. |
| III. Every integration is a provider | Pass | The kernels run only in `kernel-cadquery` and `kernel-build123d`. The core imports no kernel (FR-040 of spec 010, and its import test). |
| IV. Flow is data, gates guide | Pass | `model.build` runs at any stage (FR-015). The kernel tools hold no stage rule and give no verdict over the record. `model.check` moves to list item 31 (clarify Q1). |
| V. Results are honest | Pass | A missing hook gives UNKNOWN (FR-004). An abstaining agreement is UNKNOWN (FR-024). A diff past its budget labels each unreached part `approximate` or `unknown` (FR-040). Kernel warnings are diagnosis text only (FR-046). |
| VI. Record is the truth | Pass | A provider writes only under its `outDir` (FR-055). The staged build is derived state, and spec 003's seal takes it. |
| VII. STEP AP242 | Pass | Every build writes STEP AP242 with a fixed header (FR-019, FR-022), and a product file and a scene file (FR-021). |
| VIII. Rewrite to the prototype's behaviour | Pass | No prototype code is copied. The prototype's tests are ported as named cases, and `reference/` stays read-only. |
| IX. Tests test real behaviour | Pass | Kernel tests run the real kernels in their own environments. API tests use a fake provider over the real host. All fixtures are synthetic or lamp-arm. |
| X. Public by default | Pass | New files carry SPDX headers, and the SDK and provider package are MPL-2.0. Logs carry no home paths (spec 010 FR-073). |
| Constraints | Pass, with one flag | The kernel tools sit behind the flag `kernel-tools` until K4b's end-to-end test passes. The flag's owner is this spec, and its removal date is the Phase 4 review gate. |

No principle fails.

## Project Structure

### Documentation (this feature)

```text
specs/016-build-kernel-interface/
├── spec.md
├── plan.md              # this file
├── research.md          # Phase 0
├── data-model.md        # Phase 1
├── quickstart.md        # Phase 1
└── checklists/requirements.md
```

No `contracts/` folder here: `contracts/` at the root is the only source of shapes (ADR-0017).

### Source code (repository root)

```text
contracts/
├── provider/protocol.tsp             # changed: kernel hook params and results (K1)
├── model/
│   ├── build.tsp                     # new: model.build input, payload, descriptor
│   ├── export.tsp                    # new: model.export
│   ├── inspect.tsp                   # new: model.measure, section, mass_props, interference, inspect
│   └── diff.tsp                      # new: model.diff and VersionDiffResult, the contract list item 30 reuses
├── sdk/describe.tsp                  # new: sdk.describe, the baseline tool of sdk://describe
├── record/part-build.tsp             # new: the per-part build record in a staged build
└── kernel/settings.tsp               # new: KernelSettings, the limits' table

providers/kernel/                     # one distribution, benchhand-kernel; a uv workspace member (research R1)
├── pyproject.toml                    # no kernel dependency; each environment's lock adds the kernel
├── manifests/kernel-cadquery.toml, kernel-build123d.toml
├── locks/                            # one hash-pinned lock per provider, generated in CI
├── src/benchhand_kernel/
│   ├── provider.py                   # hook registration on benchhand-provider
│   ├── header.py                     # the model.py inline script header (FR-008)
│   ├── pool.py                       # the per-part worker pool (FR-018)
│   ├── guard.py                      # the write guard (FR-011, FR-056; ruling D2)
│   ├── quiet.py                      # OCCT printers to $/log (FR-012)
│   ├── capture.py                    # part stdout and stderr, the report hook (FR-013)
│   ├── build.py, readback.py, manufacture.py, fonts.py
│   ├── step.py                       # AP242 write, fixed header, data-section sha256
│   ├── glb.py                        # per-face GLB and the edge layer
│   ├── threemf.py, stl.py, mesh.py   # kernel-free: the 3MF writer and the mesh checks
│   ├── inspect.py, diff.py
│   └── adapters/cadquery.py, build123d.py
└── tests/unit/, tests/kernel/

packages/benchhand-sdk/src/benchhand_sdk/
├── safe.py, guards.py, warnings.py, fillets.py, holes.py, components.py, fonts.py, report.py
├── threads.py                        # build123d only (FR-048)
└── describe.py                       # the signature listing (FR-049)

packages/benchhand-core/src/benchhand_core/kernel/
├── tools.py                          # the model.* and sdk.describe handlers
├── build.py                          # model.build: budget, completeness, part keys, dispatch, staging write
├── keys.py                           # the part key, on fingerprints.digest
├── trees.py                          # the product and scene tree message, from spec 006's resolver
├── staging.py                        # the writer half of the staged build, on spec 003's storage
├── limits.py                         # kernel.* entries, STUB(bhn-ektj) until the registry entry lands
└── diff.py                           # the STEP-sha256 fast path; the rest goes to the provider
```

**Structure decision**: the provider code is one distribution, `benchhand-kernel`, under `providers/kernel/`, as a uv workspace member. That follows the lead ruling of 2026-12-03 for spec 015, which adds `providers/*` to the workspace members. Two manifests make two providers from it, `kernel-cadquery` and `kernel-build123d` (FR-006). How a user's machine gets the distribution is owner decision D1.

## Contracts (TypeSpec under `contracts/`)

Each new contract starts provisional at `0.1.0` (`docs/contract/versioning.md`). The fields are in [data-model.md](data-model.md). Each file takes one bump for this spec's delta.

| File | Change | Kind | Owner |
| --- | --- | --- | --- |
| `contracts/provider/protocol.tsp` | `KernelBuildParams`, `KernelBuildResult`, `KernelExportParams`, `KernelExportResult`, `KernelInspectParams` and `KernelInspectResult` replace the hook-base placeholders. `KernelBuildPart` and `KernelBuildPartResult` gain their fields. The inspect params carry an operation union, which includes `diff`. | minor, the next free minor at merge (`1.3.0` if no other lands first). Narrowing an open `input` is allowed before the first release, and no provider implements the kernel hooks yet (spec 010 plan, its own 1.2.0 note). | spec 016 (spec 010 FR-063 leaves them here) |
| `contracts/model/build.tsp` | New `Model.Build`: `BuildInput`, `BuildPayload` and the `model.build` descriptor. | new, 0.1.0 provisional | spec 016 |
| `contracts/model/export.tsp` | New `Model.Export`: `ExportInput`, `ExportPayload` and the descriptor. | new, 0.1.0 provisional | spec 016 |
| `contracts/model/inspect.tsp` | New `Model.Inspect`: one input model per tool, with five descriptors, and a shared `InspectPayload`. | new, 0.1.0 provisional | spec 016 |
| `contracts/model/diff.tsp` | New `Model.Diff`: `DiffInput`, the descriptor, and `VersionDiffResult`, which is both the tool payload and the inspect result of the `diff` operation (FR-042). | new, 0.1.0 provisional | spec 016 |
| `contracts/sdk/describe.tsp` | New `Sdk.Describe`: `DescribeInput`, `SdkDescription` and the `sdk.describe` descriptor. | new, 0.1.0 provisional | spec 016 |
| `contracts/record/part-build.tsp` | New `Records.PartBuild`: `PartBuildRecord`, written per part into the staged build and listed in `build.json`'s `outputs`. | new, 0.1.0 provisional | spec 016 |
| `contracts/kernel/settings.tsp` | New `Kernel.Settings`: `KernelSettings` with `build_workers` and `diff_time_budget_s`. | new, 0.1.0 provisional | spec 016 |
| `contracts/config/benchhand.tsp` | An optional `kernel: Kernel.Settings.KernelSettings` table. | minor, 0.1.0 to 0.2.0 | spec 009 (009 FR-062; requested here, made in spec 009's contract task) |

**Not changed**: `contracts/record/staged-build.tsp` and `bundle-manifest.tsp` (spec 003). The part build records are ordinary outputs of the staged build, so `build.json` needs no new field (research R3). `contracts/record/assembly.tsp` and `part.tsp` (specs 005 and 006): the tree message refers to their `role`, `context_group` and `purchased_class` as they are (spec 006 plan, M6).

**Generated**, never written: the pydantic models, the TypeScript types, the reference docs and each tool's bundled schemas.

`docs/contract/versioning.md` gains the seven new provisional entries. No breaking change.

## Build order and phases

Each block becomes one feature bead at the tasks step, with its tasks under it. A block that needs another spec's work blocks on that spec's contract bead only. Where code stands in for that work, it has a stub swap bead (beads ledger rule). All blocks are Phase 4.

| Block | Waits on | Stub until then, and its swap point |
| --- | --- | --- |
| **K1. Contracts** (first deliverable) | nothing | none |
| **K2. Part SDK** | K1 (the `sdk.describe` payload only) | none |
| **K3. Kernel provider package** | K1; spec 010's runtime package and conformance kit | none. The block waits on spec 010's runtime feature. |
| **K4a. The `kernel/build` hook** | K2, K3 | none |
| **K4b. `model.build` in the server** | K1 and K4a, and six other specs (list below the table) | The `kernel.*` limits are constants marked `STUB(bhn-ektj)`. **Swap**: spec 009's swap task registers them once `contracts/config/benchhand.tsp` 0.2.0 lands. |
| **K5. Export** | K4a; K4b for the tool | none |
| **K6. Inspect** | K4a; K4b for the tools | none |
| **K7. Diff** | K6 (the inspect hook); spec 003's version snapshots | none |
| **K8. Standalone script** | K2; list item 42 for the PyPI publish | SC-009 installs a locally built wheel of the same version (spec A-11). **Swap**: the test switches to the index once list item 42 publishes. |
| **Closing** | K4b to K8 | The flag `kernel-tools` is removed once the end-to-end test passes. |

K4b waits on these other specs:

- spec 010's host and `ProviderRequestWork`;
- spec 004's `JobWork` (B8);
- spec 003's staged builds (B6);
- spec 006's resolver (B2, `bhn-trjk`);
- spec 007's `completeness.py` (B5);
- spec 005's `parameters.py`;
- spec 009's registry entry (`bhn-ektj`), behind the stub.

What each block holds:

- **K1**:
  - the nine contract rows above;
  - the catalogue's `model-*` and `part-sdk` tool rows, filled with their inputs and outputs;
  - the capability owner fields, changed to `providers/kernel`;
  - `sdk.describe` as `part-sdk`'s baseline tool;
  - `docs/contract/kernel.md`.
- **K2** (FR-043 to FR-049, FR-054):
  - `safe.py`, with the volume bounds and the slack (FR-044);
  - the opt-in guards of `bhn-0ml` and `bhn-96l` (FR-045);
  - the kernel warnings of `bhn-a7y` (FR-046);
  - the fillet rule (FR-047), the hole helper, components and fonts;
  - the report hook, FR-013's SDK half;
  - the build123d thread helper with its always-on guard (FR-048);
  - `describe.py` (FR-049);
  - the MPL-2.0 licence and the PyPI metadata (FR-054).
- **K3** (FR-006 to FR-013):
  - the distribution, two manifests and two locks;
  - the inline header parser (FR-008) and the kernel adapters;
  - the worker pool, with results in request order (FR-018);
  - the write guard and its refusal test (FR-011, FR-056);
  - quiet OCCT logs, beads `bhn-bjed` and `bhn-8ru` (FR-012);
  - the stdout and stderr capture, bead `bhn-i7m` (FR-013);
  - the pins, bead `bhn-s63`, and the bd_warehouse row audit (FR-009);
  - the conformance kit in CI (FR-007);
  - the `just kernel-env` and `just kernel-test` recipes, and the CI job that runs the kernel suites.
- **K4a** (FR-002 to FR-005, FR-019, FR-021 to FR-027):
  - STEP AP242, with the fixed header and the data-section sha256;
  - the per-face GLB and its edge layer;
  - the product and scene files from the tree message, bead `bhn-cpd`;
  - the GLB-to-STEP agreement, and the solid and validity read-back;
  - the manufacturing state, fonts and the error location.
- **K4b** (FR-014 to FR-020, FR-028, FR-029, FR-051 to FR-053, FR-055, and FR-056's descriptor text):
  - the descriptor;
  - the budget and completeness checks before dispatch;
  - the part key and reuse, and the tree message;
  - the job and the staging writer;
  - the `PARAMS` comparison and the limits.
- **K5** (FR-030 to FR-033): STL, the 3MF writer, the mesh checks and `model.export`.
- **K6** (FR-034 to FR-038): the five inspect operations, the STEP query, the strict Boolean report and the five tools.
- **K7** (FR-039 to FR-042): the fast path on the host, the exact partition under the budget, the labelled fallback, error rows and `model.diff`.
- **K8** (FR-050, SC-009): the standalone run of a build123d `model.py` with the pinned SDK, in a fresh environment.
- **Closing**: `tests/e2e/test_lamp_arm_build.py`, which builds, exports, inspects and diffs lamp-arm through MCP. Then the flag's removal, and the kernel section of `docs/phases/phase-4.md`.

**What lands first for other specs**: K1. Each of these specs blocks on K1's contract bead, never on its implementation:

- list item 30, fast edit loop: `VersionDiffResult` and the kernel build result;
- list item 31, checks: `KernelInspectResult` and `PartBuildRecord`'s read-back;
- list items 35 and 36, renders, drawings and release: `PartBuildRecord` and the export payload;
- list item 39, viewer: the per-face GLB's layout in `PartBuildRecord`;
- list items 33 and 34: K2's SDK, for the generators.

## Prototype oracles

Each case is ported as behaviour under the name given, never as code. Kernel cases run in the provider's own suites.

| Prototype test (`reference/skills/cad-model/tests/`) | Ported to | FR |
| --- | --- | --- |
| `test_runner_parallel.py`: `test_default_is_half_the_cpus_capped_by_parts_and_four`, `test_results_follow_request_order_not_completion_order`, `test_a_failing_part_fails_alone_with_the_serial_error`, `test_one_job_and_several_give_the_same_results_and_step_bytes`, `test_a_worker_that_dies_fails_only_the_parts_it_did_not_finish`, `test_killing_the_runners_group_takes_the_server_and_every_worker` | `providers/kernel/tests/kernel/test_pool.py`. The default case changes with the lead's ruling: 4, capped by the CPU count and the parts, in place of half the CPUs. | FR-018, FR-019 |
| `test_scriptenv.py`: `test_a_script_without_one_header_block_is_rejected`, `test_pins_and_dependency_names_come_from_the_header` | `providers/kernel/tests/unit/test_header.py` | FR-008 |
| `test_cad_model.py`: `test_explicit_kernel_must_match_every_part`, `test_ap242_header_and_product_names_read_back`, `test_an_invalid_made_part_blocks_the_version`, `test_the_hashed_manifest_holds_no_volatile_field`, `test_kernels_produce_identical_json`, `test_text_fixtures_build_identically_in_both_kernels`, `test_runner_refuses_text_without_font_path` | `providers/kernel/tests/kernel/test_build.py` | FR-008, FR-019, FR-022, FR-025, FR-027 |
| `test_cad_model.py`: `test_a_hook_needs_its_declaration_and_a_declaration_its_callable_hook`, `test_a_different_state_without_a_tolerance_is_refused_before_the_kernels`, `test_volume_drift_solid_count_and_an_invalid_state_block_the_version` | `providers/kernel/tests/kernel/test_manufacture.py` | FR-026 |
| `test_cad_model.py`: `test_only_the_changed_part_is_built_and_unchanged_outputs_are_stored_once`, `test_a_part_whose_stored_object_went_is_built_again`; `test_store.py`: `test_the_key_changes_with_every_build_input_and_never_with_output_paths`, `test_a_record_stands_in_only_for_a_successful_build_with_the_files_it_needs` | `packages/benchhand-core/tests/kernel/test_keys.py` and `tests/api/test_model_tools.py` | FR-020 |
| `test_cad_model.py`: `test_metrics_volumes_and_mass`, `test_check_measures_each_read_back_shape_once`, `test_check_reads_declarations_from_the_version_snapshot_not_hw` | `providers/kernel/tests/kernel/test_inspect.py` | FR-034, FR-037 |
| `test_cad_model.py`: `test_diff_reports_the_arm_extension`; `test_safe_edits.py`: `test_diff_splits_identical_parts_into_shared_only`, `test_diff_splits_overlapping_and_nested_parts`, `test_diff_reports_any_failure_as_an_error_row_and_keeps_going` | `providers/kernel/tests/kernel/test_diff.py` | FR-039, FR-041 |
| `test_threemf.py`: `test_entries_are_in_the_fixed_order_stored_and_dated_1980`, `test_two_writes_of_the_same_mesh_are_byte_identical`, `test_a_name_and_material_with_markup_are_escaped`, `test_a_colour_or_material_change_stales_the_3mf_artifact_of_that_part_and_a_finish_change_does_not`, `test_a_missing_triangle_is_a_crack`, `test_the_3mf_holds_the_triangles_the_stl_holds`, `test_every_xml_part_validates_against_the_3mf_consortium_schemas`; `test_cad_model.py`: `test_a_cracked_stl_fails_check` | `providers/kernel/tests/unit/test_threemf.py` and `test_mesh.py`, with the schemas under `fixtures/3mf-schema/` copied as test data | FR-029, FR-031 to FR-033 |
| `test_agreement.py`: `test_a_mesh_of_the_same_shape_agrees`, `test_a_cylinder_of_the_blocks_volume_does_not_agree`, `test_a_reference_mesh_beyond_its_budget_makes_the_verdict_unknown`; `test_agreement_reference.py`: `test_compare_agrees_on_the_reference` | `providers/kernel/tests/kernel/test_agreement.py` | FR-024 |
| `test_safe_edits.py`: the volume bound, slack, input, result and wrapper cases, such as `test_the_slack_has_a_floor_of_one_millionth_of_a_cubic_millimetre`, `test_a_cut_cannot_add_volume`, `test_the_first_bad_input_in_argument_order_is_the_one_reported`, `test_an_empty_result_is_refused_by_each_edit`, `test_the_modules_import_without_loading_a_kernel`, `test_a_workplane_gets_one_new_workplane_with_one_object_back` | `packages/benchhand-sdk/tests/test_safe.py` | FR-043, FR-044 |
| `test_fillets.py`: `test_successful_smaller_radius_is_returned_after_kernel_retry`, `test_exhausted_cosmetic_edge_is_logged_and_leaves_shape_unchanged`, `test_functional_edge_raises_last_kernel_failure`, `test_model_warning_is_carried_in_runner_part_result` | `packages/benchhand-sdk/tests/test_fillets.py` | FR-047, FR-046 |
| `test_occ_derived.py`: `test_volume_slack_is_relative_with_an_absolute_floor` | `packages/benchhand-sdk/tests/test_safe.py` | FR-044 |

New cases with no prototype oracle:

- the opt-in guards with the study's B1 and B2 control cases (SC-007; beads `bhn-0ml`, `bhn-96l`);
- the coplanar Boolean warning (bead `bhn-a7y`);
- the OCCT banner test, which writes a STEP file and finds no banner byte and no ANSI escape on stderr (SC-006);
- the write guard, and the stdout capture by part (IR-219);
- the GLB node mesh check (IR-158), and the product and scene trees (IR-227);
- the diff's status and verdict (IR-201), and a small valid intersection (IR-125);
- the standalone script (FR-050).

**Not ported**: `test_holes.py` and `test_check_recipe.py`, which test the prototype's form check and read-back recipe. They belong to list item 31 (clarify Q1). `test_output_budget.py` tests the prototype's summary output, which spec 008 owns. `test_store.py`'s garbage collection cases belong to spec 003.

## Existing beads

Each bead is enrolled under its block's feature at the tasks step with `bd update <id> --parent <feature> --spec-id 016-build-kernel-interface`. None is reparented now.

| Bead | Block | FR | Single task? |
| --- | --- | --- | --- |
| `bhn-0ml`, safe_cut guard | K2 | FR-045 | Yes |
| `bhn-96l`, safe_fuse guard | K2 | FR-045 | Yes |
| `bhn-a7y`, Boolean warnings | K2 | FR-046 | Yes |
| `bhn-s63`, pin bd_materials | K3 | FR-009 | Yes |
| `bhn-bjed`, quiet OCCT logs | K3 | FR-012 | Yes |
| `bhn-8ru`, IR-203 | K3 | FR-012 | No task. It is a duplicate of `bhn-bjed`, which closes it once `bhn-wav` lands (lead triage, 2026-12-02). |
| `bhn-i7m`, model print output | K3 (capture) and K2 (report hook) | FR-013 | Yes, as one task in K3 that adds the hook to the SDK too |
| `bhn-cpd`, product export apart from the check scene | K4a | FR-021 | Yes |
| `bhn-hdy4`, parametric output decision | K8 | FR-050, FR-054 | No task. It is a decision bead; K8 cites it. |

## Cross-spec interfaces

| # | Spec | What this spec needs | How it is met |
| --- | --- | --- | --- |
| X1 | spec 010 | The runtime package, the conformance kit, the host, `ProviderRequestWork`, the verified copies (010 FR-015) | K3 and K4b block on spec 010's runtime and host features. |
| X2 | spec 004 | `JobWork` (B8) and the job handle | K4b. |
| X3 | spec 003 | Staged builds (B6), the seal and the version snapshots | K4b writes the staged build through spec 003's storage. K7 reads sealed versions. The handover was confirmed by the clarify answer to Q4 (cross-epic note on `bhn-zmoz`). |
| X4 | spec 006 | The resolver's roles, groups and tree paths (B2, `bhn-trjk`); the record budget (FR-055) | K4b builds the tree message from them (spec 006 plan M6). |
| X5 | spec 007 | `completeness.py` (B5) | K4b calls it before dispatch (007 FR-018). |
| X6 | spec 005 | `parameters.py` (FR-068) | K4b compares `PARAMS` defaults (FR-028). |
| X7 | spec 009 | The `kernel` table in `config/benchhand.tsp` and the registry entries | Contract row above; `STUB(bhn-ektj)` until it lands. |
| X8 | spec 011 | The descriptor, the chain and the provenance stamp | K1 declares the descriptors; K4b runs through the chain. |
| X9 | spec 014 | Registration and the `sdk://describe` resource | Nothing to wait on. Spec 014 registers from the registry. |
| X10 | spec 015 | None. The STEP file is the only boundary (015 A-3, X6). | This spec neither feeds spec 015 nor waits on it. |
| X11 | list items 30, 31, 33, 34, 35, 36, 39 | Consumers of K1 and K2 | They block on K1's or K2's contract bead. |
| X12 | list item 42 | PyPI publishing of `benchhand-sdk`, and of the provider distributions if D1 is accepted | K8's swap. |
| X13 | spec 010 and spec 015 | The kernel's pins (FR-005) | Spec 010's environment key (010 FR-030) is the single source. Spec 015's `RuntimeReport` reports what is installed and pins nothing, so this spec doesn't read it (lead ruling, 2026-12-03). |

## Constitution Check (after design)

| Principle | Result | Change from the first check |
| --- | --- | --- |
| II | Pass | Seven new contracts and two changed ones, all in `contracts/`. The diff result is one contract that list item 30 reuses. |
| III | Pass | One provider distribution with two manifests, so no kernel code sits in two places. The import test of spec 010 covers `benchhand_kernel`. |
| V | Pass | The fast path compares data-section hashes, so a header change never reads as a geometry change (edit-loop Q6). |
| IX | Pass | Kernel tests run in the kernels' own environments, as `docs/testing.md` asks. |

Every other row is unchanged. No principle fails.

## Decisions for the owner

This decision is hard to reverse, and no source makes it.

- **D1. How the provider code reaches a user's machine. Pending owner.** It covers the kernel providers and spec 015's FreeCAD provider with one rule (former reviewer question 1, folded in by the lead on 2026-12-03). Spec 010 installs a provider's code into its environment from the manifest's dependencies (spec 010 research, discovery), so something must publish that code.
  - **Recommended**: each built-in provider's code is one distribution under MPL-2.0, published to PyPI with each release at benchhand's exact version, as `benchhand-sdk` is. For the kernels that distribution is `benchhand-kernel`, with two manifests. For FreeCAD it is spec 015's provider package, installed from its lock. Each manifest pins its distribution with `==<version>` beside its other pins. In development and CI, the manifest's source is a wheel built from the workspace member.
  - **Alternatives**: two kernel distributions, one per kernel, which copy the kernel-free code or need a third shared package. Or wheels shipped as package data of `benchhand`, for which spec 010's builder would need a new source kind.
  - **Why**: one rule and one route for every built-in provider, no copied code, and the same route as the SDK. A published name can't be taken back.

## Rulings on the plan's decisions

The lead ruled on the plan at `1a37c5e7` on 2026-12-03.

- **Approved as written**: the delivery order K1 to K8 with the lamp-arm end-to-end test, the flag `kernel-tools` off until that test passes, the contract list and the bead map. `bhn-8ru` is marked as a duplicate of `bhn-bjed` with a note and a related edge. It stays open until the lead confirms.
- **D2, the write guard: accepted.** A Python audit hook in the kernel worker refuses each write, rename, remove and `chdir` outside the run folder, and each subprocess start, before the model runs (research R9). Its stated limit is in spec FR-056, and the same words go into the `model.build` descriptor's `description`: "The write guard is a guard against accidents in agent-written model code, not a sandbox: native code can bypass it. Run untrusted models through the container." K3's test `providers/kernel/tests/kernel/test_guard.py::test_a_write_outside_the_run_folder_is_refused` shows the refusal, with `kernel.write_refused` and the part failed.
- **Kernel pins**: spec 010's environment key is the single source (spec A-12). Spec 015's `RuntimeReport` only reports what is installed and pins nothing. See X13.
- **`benchhand` depends on `benchhand-sdk`**: approved. Both are MPL-2.0 (spec A-13; research R15).
- **`kernel.build_workers`**: a registry entry with default 4, minimum 1 and ceiling 64, which is 16 times the default (ADR-0024 decision 7). It is an estimate. A project's file may lower it and never raise it. The pool caps it at use by the CPU count and the number of parts. It stays a constant marked `STUB(bhn-ektj)` until the entry lands (research R11).

## Extension hooks

`.specify/extensions.yml` registers one `after_plan` hook, `speckit.agent-context.update`. It is optional, and isn't run in this step. The lead runs it if wanted.

## Complexity Tracking

| Item | Why it's needed | Simpler option rejected because |
| --- | --- | --- |
| The flag `kernel-tools` | Eight tools arrive over five blocks, and a half-built `model.build` must not reach users. | Merging all of K4 to K7 in one PR gives a change too large to review. |
| Two test homes for kernel tests | `docs/testing.md` keeps kernel tests out of the PR job. | One home would put a kernel install in every PR run. |
