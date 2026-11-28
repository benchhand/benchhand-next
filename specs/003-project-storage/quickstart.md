<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek
SPDX-License-Identifier: MPL-2.0
-->

# Quickstart: validating project storage

**Spec**: [spec.md](spec.md) | **Plan**: [plan.md](plan.md) | **Data model**: [data-model.md](data-model.md)

Each scenario below names its commands and expected outcomes, not code. The test files are the ones in
[plan.md, Project Structure](plan.md#source-code-repository-root). Every test makes its own temporary project, from
synthetic files or a copy of `reference/examples/lamp-arm/`.

## Prerequisites

- The tools that `mise.toml` pins: `mise install`.
- The Python workspace: `uv sync --all-packages`.
- The TypeSpec toolchain: `pnpm --dir contracts install --frozen-lockfile`.
- `git` on `PATH`, for the tests that make repositories, clones and merges. The services themselves don't run
  it.

## 1. The contracts compile and generate (B2; FR-007, FR-028, FR-050, FR-054)

```sh
just contracts
just contracts-drift
uv run pytest tests/test_contracts.py tests/test_contracts_gen_breaking.py
```

Expected:

- `record/bundle-manifest` is at `1.0.0`, `record/product` at `1.1.0`, and `record/staged-build`,
  `record/label-claim`, `version/parts` and `version/seal` at `0.1.0`.
- The breaking-change check reports no breaking change for the two changed contracts.
- Every example validates, and a prototype manifest from `packages/benchhand-core/tests/record/evidence/`
  validates against `1.0.0`.
- Once spec 011 B1 has merged, `registry.json` lists both tools with the descriptor values in data-model.

## 2. The record lives in `design/`, and `hw/` is never written (B1; US1; FR-001 to FR-005)

```sh
uv run pytest packages/benchhand-core/tests/record packages/benchhand-core/tests/storage/test_layout.py
```

Expected:

- Every record, validation, evidence and migrate test passes against `design/`.
- A test that runs the build, check and seal services three times finds the same files in `design/` before and
  after, and every new file under `.benchhand/` (SC-001).
- With `legacy_record` on, a synthetic prototype tree under `hw/` with sealed versions verifies where it lies.
  The sha256 of every file under `hw/versions/`, `hw/checks/` and `hw/releases/` is unchanged.
- With `legacy_record` off, nothing under `hw/` is opened.

## 3. Seal and verify (B5, B6, B7; US2; FR-008 to FR-011, FR-015 to FR-022, FR-054 to FR-058)

```sh
uv run pytest packages/benchhand-core/tests/storage/test_bundles.py \
  packages/benchhand-core/tests/storage/test_staging.py \
  packages/benchhand-core/tests/storage/test_seal.py
```

Expected:

- A seal of a staged build publishes `.benchhand/sealed/versions/v1/` with `record/`, `build/`, `build.json` and
  `manifest.json`. The manifest's `build_digest` equals the RFC 8785 sha256 of `build.json`.
- Two staged results of that build are sealed byte for byte under `sealed/checks/v1/<S>/`. A result of an older
  build is listed in `not_carried` with `other_build` (SC-011).
- A record file edited between the build and the seal refuses the seal with `version.record_changed`, naming
  the path and `design/`. Staging is unchanged.
- After the seal, the sealed staged build and every older one are gone, and a later one stays (SC-012).
- A `.DS_Store` file in `design/` isn't in the snapshot. One written into the sealed folder later doesn't stale
  it. A changed sealed byte gives `version.file_changed` (SC-004).
- With no freeze, the comparison with the freeze gives `version.no_freeze` and no drift.

## 4. The managed files and a clone (B8, B5; US3; FR-011, FR-026 to FR-031)

```sh
uv run pytest packages/benchhand-core/tests/storage/test_ignores.py
```

Expected:

- In a git repository with a hand-written top-level `.gitignore`, setup and ten seals leave it byte-identical.
  `git status --porcelain` lists only the sealed text and the two managed files under `.benchhand/` (SC-003).
- A clone verifies every version's text. Each absent binary gives `version.bytes_absent` (info, not assessed),
  and none is reported as passing (SC-002).
- A managed file edited by hand is restored by the next seal, and the seal's result lists it in
  `managed_files_restored`.
- Under the `lfs` choice, `.gitattributes` routes the sealed binaries to LFS, and an LFS pointer in a clone is
  reported as not assessed.

## 5. Evidence reads sealed paths (B9; US4; FR-012, FR-013)

```sh
uv run pytest packages/benchhand-core/tests/record/evidence
```

Expected:

- A ledger entry citing `.benchhand/sealed/checks/v1/<S>/` is verified and credited.
- One citing `.benchhand/staging/…`, `.benchhand/work/…` or `.benchhand/logs/…` gives `evidence.scratch_path`
  and is not credited.
- The captured prototype digest, `lamp_arm_acceptance.412b5d9.json`, with its `hw/` keys, still verifies with
  `legacy_record` on.

## 6. The object store and garbage collection (B5; US5; FR-032 to FR-038)

```sh
uv run pytest packages/benchhand-core/tests/storage/test_objects.py \
  packages/benchhand-core/tests/storage/test_collect.py
```

Expected:

- Three versions with the same STL bytes hold one object, and each version verifies (SC-005).
- On a file system where `os.link` fails, the bytes are copied and the bundle verifies the same.
- With `objects_index` deleted, collection removes no object that a sealed manifest names (SC-010). It removes
  an object that nothing names and nothing links.
- An unreadable manifest stops collection with `objects.manifest_unreadable`, and nothing is removed.
- A freeze precondition on a version whose cited binary is absent gives `objects.absent`, naming it.

## 7. The state database (B3; US6; FR-039 to FR-044)

```sh
uv run pytest packages/benchhand-core/tests/storage/test_state.py
```

Expected:

- Deleting `state.sqlite` at any step of the API test's session loses no version, decision or log, and the next
  call succeeds (SC-006).
- A torn file, and a file with an unknown `user_version`, are replaced. `state.database_reset` is reported as
  info, with no exception.
- With a state directory for two projects, it holds two hex subfolders, each with a `project` file naming its
  project. No `state.sqlite` is inside either project, and a subfolder whose `project` file names another path
  isn't opened.

## 8. Leases, kills and races (B4, B7; US7; FR-045 to FR-049)

```sh
uv run pytest packages/benchhand-core/tests/storage/test_leases.py \
  packages/benchhand-core/tests/storage/test_seal.py -k "kill or race"
```

Expected:

- A second seal of the same label is refused with `lease.held`, naming the holder's pid, host and start time.
- A lease whose holder was killed is taken over, and `lease.taken_over` is reported.
- In 20 runs that kill a build while it stages, the job service's start removes the folder, the latest version
  is unchanged, and collection runs (SC-007).
- In 20 runs of two seals started at once, exactly one publishes each label. With the database deleted first,
  the rename still lets only one publish (SC-008, FR-048).
- `benchhand record migrate --apply` takes `migrate:record`. No `hw/.benchhand-migrate.owner` is created, and the recovery lock
  is at `.benchhand/migrate-backups/recovery.lock`.

## 9. The main line and collisions (B7; US8; FR-023 to FR-025)

```sh
uv run pytest packages/benchhand-core/tests/storage/test_mainline.py \
  packages/benchhand-core/tests/storage/test_labels.py
```

Expected:

- A seal on a branch other than `storage.main_line` gives `version.not_main_line`, naming the recorded branch. A
  detached `HEAD` does too. A project outside git seals.
- Two clones that each seal `v4` and are merged give `version.label_collision` in validation, naming both claims.
  The next seal and the freeze precondition refuse until one claim is left (SC-009).

## 10. The whole path (API test)

```sh
uv run pytest packages/benchhand-core/tests/api/test_version_lifecycle.py
```

Expected: one test stages, checks, seals, changes the record, verifies, clones, collects and deletes the
database on a copy of the lamp-arm fixture, and every step's outcome matches scenarios 2 to 9. It reports the
seal and verify timings for the phase doc.

## 11. The phase-gate run

At the Phase 2 review gate, run the built services against a copy of a real project record, and record the
commands and outputs in `docs/phases/phase-2.md`:

1. Copy the record into a temporary git repository, as `design/`, and run setup's storage step.
2. Write a staged build of it with the staged-build writer, because Phase 2 has no kernel provider.
3. Seal it, verify it, edit a record file, and verify again.
4. Clone the repository, verify the clone, and run `git status` in both.

Expected: the outcomes of scenarios 3, 4 and 6, on real data. The phase doc says that the build in step 2 was
written by the writer, not by a kernel.

## Full check

```sh
just check
```
