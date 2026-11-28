<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek
SPDX-License-Identifier: MPL-2.0
-->

# Research: Project storage

**Spec**: [spec.md](spec.md) | **Plan**: [plan.md](plan.md) | **Date**: 2026-11-28

Each item resolves one open point of the Technical Context. An item marked **owner question** carries the plan's
recommendation, and the plan proceeds on it until the owner answers ([plan.md, Questions for the
owner](plan.md#questions-for-the-owner)).

## R1. Where the code lives

- **Decision**: one new subpackage, `benchhand_core.storage`, in `packages/benchhand-core`. Its modules are
  listed in [plan.md, Project Structure](plan.md#source-code-repository-root). The junk rule set stays where it
  is, in `benchhand_core.record.ignore`, and every storage module imports it from there. The `jobs` table's
  schema stays with spec 004 in `benchhand_core.jobs`. The database module only creates the tables that their
  owners register with it.
- **Rationale**: the catalogue gives `version-snapshots`, `state-database`, `object-store`, `managed-ignores`
  and `run-leases` the owner `packages/benchhand-core` (`docs/architecture/capabilities.yaml:931` to `:1100`).
  One subpackage keeps the seams between them in-process. The record service and the evidence reader already
  live in `benchhand_core.record`, and keep reading and writing the authored record.
- **Alternatives**: a new workspace package `benchhand-storage`. Rejected: it would add a package boundary with
  one consumer. A module per capability directly under `benchhand_core`: rejected, because the five
  capabilities share the layout and the hashing.

## R2. Publishing a bundle whole, and never over another

- **Decision**: a bundle is assembled in a folder under `.benchhand/staging/`, on the same file system as
  `sealed/`. Every file and the folder are synced, and the manifest is written last. The folder is then
  renamed onto its target with `os.rename`, and the parent is synced. When the target exists, the rename
  fails with `ENOTEMPTY` or `EEXIST`, and the publish is refused as "label taken" or "bundle exists".
- **Rationale**: POSIX `rename(2)` replaces a target directory only when that directory is empty, and is
  atomic. A published bundle is never empty, because it always holds `manifest.json`. So a reader sees either
  no bundle or the whole bundle (FR-008), and two writers that race for one target leave exactly one bundle
  (FR-048, SC-008). This holds without the lease, so a deleted database can't corrupt history. The platforms
  are macOS and Linux, and Windows runs the core in the Linux container (spec 010, FR-069).
- **Alternatives**:
  - `renameat2(RENAME_NOREPLACE)` and `renamex_np(RENAME_EXCL)` through `ctypes`: they add nothing for a
    target that is never empty, and need platform code.
  - Writing in place and publishing by the manifest alone: a reader would see a partial folder (FR-008).
  - A copy under the lease alone: a lost lease would let two writers mix one folder (FR-048).

## R3. Hashing

- **Decision**: seal, verify, freeze and the presence check stream every file through `hashlib.file_digest`
  with sha256. There is no fingerprint memo in this spec. It arrives with the `facts` table in Phase 4, and
  seal-class work never reads it (FR-009).
- **Rationale**: FR-009 and IR-191. The lamp-arm record is about 184 KB of authored text and 28 MB of unique
  bytes (ADR-0023 Context), so hashing everything takes well under a second on the measured machine
  (estimate).
- **Alternatives**: a size and mtime short cut. Rejected by FR-009.

## R4. The object store and its garbage collection

- **Decision**:
  - **Layout**: an object is `.benchhand/objects/sha256/<sha256>`, in one flat folder, read-only (mode
    0444).
  - **Put**: the bytes go to a temporary file in `objects/sha256/`, which is synced and hashed. The temporary
    file is then linked to the object's name with `os.link`, and the temporary file is removed. When the name
    exists, the existing object's bytes are hashed. If they match, the put is a hit. If they don't, the put
    is refused and the object named as changed. An object is complete and matches its name before any
    manifest names it (FR-034).
  - **Link into a bundle**: `os.link(object, target)`. On `EXDEV`, `EPERM`, `EMLINK` or `ENOTSUP` the bytes
    are copied, and the copy is hashed against the object's name (FR-033).
  - **The roots of garbage collection**: the sha256 values that are named by any of these:
    - a sealed manifest under `sealed/**`;
    - a staged build's `build.json` or a staged result's manifest under `staging/`;
    - a borrowed part, an empty set until Phase 4 part sourcing.

    A manifest that can't be read stops the collection with a named finding, and nothing is removed.
  - **What may go**: an object that no root names and whose link count is 1, which means no bundle or
    staging folder holds a hard link to it. The link-count rule keeps the objects of a running build, whose
    manifest isn't written yet (FR-035). A running build that had to copy loses nothing either, because it
    still holds the bytes and puts them again.
  - **`objects_index`**: a derivable table of each object's sha256, size, media type and last use, and of the
    bundles that name it. Publishing and collection refresh it, and nothing trusts it alone. Collection works
    from the manifests even when the table is empty or the database is gone (SC-010).
- **Rationale**: FR-032 to FR-036 and SC-005. The oracle cases are `reference/skills/cad-model/tests/test_store.py:55`,
  `:68`, `:81`, `:104` and `:136`, and `reference/skills/cad-record/tests/test_store.py:103`, `:185`, `:949`,
  `:977` and `:984`.
- **Alternatives**:
  - Two-level fan-out, `sha256/ab/<sha256>`. Not needed for thousands of objects. It can be added without
    touching a seal, because a manifest names an object by its sha256, never by its store path.
  - Collection from `objects_index` alone: rejected by FR-035.
  - Refusing to collect while any staging folder exists: that is the prototype's IR-202 failure.

## R5. Staged builds and staged results

- **Decision**:
  - **Layout**: a build that runs as job `<job-id>` assembles `.benchhand/staging/<job-id>/`:
    - `build/`, its outputs, with the binaries linked from the object store;
    - `build.json`, its staged build manifest;
    - `results/<kind>/<S>/`, the staged check results that bind to it.
  - **The complete mark** is `build.json`. It is written last, by an atomic rename. A folder without it is
    incomplete, which is the mark spec 004 reads (its FR-033 and FR-038).
  - **The record inputs** are hashed when the build starts and again when it ends. A difference fails the build
    with each changed path and the record root (FR-019, bead `bhn-dap`, oracle
    `reference/skills/cad-model/tests/test_cad_model.py:3504`).
  - **The build digest** is the sha256 of `build.json` in RFC 8785 canonical JSON. It is computed by spec
    011's `benchhand_core.middleware.digest`, the one JCS function of the repo (spec 004, FR-020; spec 011,
    research R5). A copy of `build.json` is sealed into the version, so the digest stays checkable after the
    staging folder is gone.
  - **A staged result** is written by the check tool through this spec's writer. It goes to
    `results/<kind>/<S>/` of the build it ran against, beside that build, by the same atomic rename as a
    bundle. Its manifest is the bundle manifest, with the build digest and the sha256 of each other input it
    read. It names artifacts by sha256 (FR-055). If the build's folder is gone when the result would land,
    the write fails with a finding that names the build.
- **Rationale**: FR-022 and FR-054 to FR-058, and spec 004 FR-033 and FR-038. Putting a result beside its
  build lets the seal remove a build with its results in one step (FR-058). It also keeps a result of an
  older build from being mistaken for one of the latest.
- **Alternatives**:
  - `.partial-<PID>` names, the prototype's shape: rejected by the owner's clarify answer (named by job id).
  - Results in their own staging tree, keyed by build digest: two trees to keep in step, for no gain.
  - A separate `COMPLETE` marker file beside `build.json`: two files for one fact.

## R6. The seal, step by step

- **Decision**: `version.seal`'s service runs these steps. Each failure leaves staging and `sealed/` unchanged
  (FR-058):
  1. Check the tool rules: the main line (R8), no unresolved label collision (R9), and a completed staged build.
     The stage check isn't here: spec 011's chain applies spec 001's stage check to class `seal`.
  2. Take the latest completed staged build, by `completed_at`, and compute the next label (R8).
  3. Take the lease `seal:<label>` (R12). A second seal of the same label is refused, naming the holder.
  4. Snapshot the record. Walk `design/`, skipping junk, and copy each file into the seal's assembly folder
     while it is hashed. Compare the hashes with the build's recorded inputs, and refuse on any difference,
     naming each path and the record root. The next action is a rebuild.
  5. Lay down the build's outputs: text is copied, binaries are linked from the object store.
  6. Judge each staged result of that build for carry-forward (R7).
  7. Hash the record again. Any change since step 4 refuses the seal the same way (FR-019).
  8. Write the manifest and publish `sealed/versions/<V>/` (R2), then write its label claim (R9).
  9. Publish each carried result as `sealed/<kind>/<V>/<S>/`.
  10. Restore the managed files and report any restore (FR-030).
  11. Remove the sealed staged build, every staged build that completed before it, and their results. Then
      refresh `objects_index` and release the lease.
- **The seal's assembly folder** is `.benchhand/staging/.seal-<pid>-<identity>/`. The dot keeps it outside the
  job-id pattern, so spec 004's start-up removal never judges it. The next seal removes such a folder when its
  process identity is gone (spec 004, FR-034; `benchhand_core.jobs.identity`).
- **A kill between steps 8 and 9** leaves a version without some of its carried results. The version is
  immutable and correct. A missing result is not assessed by the evidence assessment, never pass (RULE-34).
  Its staged copy stays until the next seal's cleanup, and a check of the sealed version can replace it. That
  check is building or checking, class `none` (spec 001, FR-044).
- **Rationale**: FR-015 to FR-019, FR-023, FR-024, FR-054 to FR-058, and the edge cases "A build completes while
  a seal runs" and "A seal is killed between writing the bundle and publishing it".
- **Alternatives**: publishing the carried results first. Rejected: a kill would then leave
  `sealed/checks/<V>/` for a label that has no version, and the next seal of `<V>` would find its result path
  taken.

## R7. Carry-forward

- **Decision**: a staged result is carried when its build digest is the sealed build's, its staged manifest
  verifies, and each input it recorded matches the snapshot's bytes. Its files are copied byte for byte. Its
  sealed manifest keeps `files`, `inputs` and `build_digest`, and adds `path`, `kind`, `version` and
  `version_manifest_sha256`. Otherwise it is listed as not carried, with one of the reasons `other_build`,
  `changed_input` or `manifest_unverified`, and with the changed inputs for `changed_input`. No check is rerun
  (FR-056).
- **Rationale**: FR-055 to FR-057 and the spec's assumption "Carry forward, not rerun".
  `version_manifest_sha256` is the binding that the evidence reader checks today
  (`contracts/record/bundle-manifest.tsp:22`), so a carried result reads like any version-bound bundle.
- **Alternatives**: a sealed manifest that only points at the staged one. Rejected: the staged one is removed
  (FR-058).

## R8. Labels and the main line

- **Decision**:
  - **The next label** is one more than the highest label among the folders and label claims under
    `sealed/versions/`. With the `record-migration` flag on, `hw/versions/` counts too, so a new seal never
    reuses a prototype label (FR-016).
  - **The current branch** is read from the git metadata directly. The service follows a `.git` file's
    `gitdir:` line for a worktree, and reads `HEAD`. A symbolic ref names the branch. A detached `HEAD` is not
    on any branch, so the seal is refused. A project with no `.git` above it is outside git and always on the
    main line (FR-023).
  - **Where the main line is recorded**: `design/product.yaml`, as `storage.main_line`, written by `benchhand
    setup` through this spec's service. This is an **owner question** (plan Q2). Without it, a seal in git is
    refused, and its next action is `benchhand setup`.
- **Rationale**: reading `HEAD` costs one file read and needs no git binary in the container. Recording the
  branch in `design/` puts it in git, so every clone agrees on it. A clone that is checked out on a feature
  branch is then refused, which is what FR-023 is for.
- **Alternatives**:
  - Running `git symbolic-ref`: it needs git on `PATH` in every runtime, and a subprocess per seal.
  - Recording the branch under `.benchhand/`: each clone's own setup would record its own branch, and a
    feature-branch clone would count as the main line.
  - Using the remote's default branch: not every project has a remote.

## R9. Label collisions after a merge

- **Decision** (**owner question**, plan Q1): next to each version folder, the seal writes a label claim,
  `sealed/versions/<V>.<manifest-sha256-prefix>.claim.json`. It holds the label, the version manifest's
  sha256 and the build digest. Two seals of one label then have two claim files with different names, so a
  git merge keeps both without a conflict on them. Validation reports a collision when two claims name one
  label, and names both seals: their manifest sha256, build digest and claim path. The next seal and the next
  freeze are refused until it is resolved (FR-024).

  The plan's recommended resolution is that the user keeps one seal and removes the other's claim file in git.
  The collision is then resolved once `<V>/` verifies against the one claim left. The removed seal stays in
  git history.
- **Rationale**: without a file per seal, git turns two seals into an add/add conflict on `manifest.json`. Once
  the user picks one side, the other seal leaves no trace, and FR-024 can't name both. The claim is sealed
  text, so the managed ignores track it (FR-027).
- **Alternatives**:
  - Reading git's conflict stages (`git ls-files -u`): it works only until the conflict is resolved.
  - A version folder name that carries the digest: it breaks the `sealed/versions/<V>/` path that FR-015 and
    every digest use.
  - Resolving through a decision record: it adds a dependency on the approvals spec's decision writer (item
    16). Offered as option (b) of Q1.

## R10. The managed files and the storage choice

- **Decision**:
  - **The storage choice** is `storage.sealed_binaries` in `design/product.yaml`: `ignored`, `lfs` or `git`.
    An absent value means `ignored` (FR-028).
  - **`.benchhand/.gitignore`** ignores every entry of `.benchhand/` (`/*`). It then un-ignores itself,
    `.gitattributes`, the `sealed/` tree's folders, and `*.json`, `*.yaml`, `*.csv` and `*.md` under
    `sealed/`. Under `lfs` and `git` it also un-ignores the binary extensions of FR-032 under `sealed/`. The
    object store, staging, the database, `work/`, `logs/` and `migrate-backups/` stay ignored whatever the
    choice.
  - **`.benchhand/.gitattributes`** marks `sealed/**` with `linguist-generated -diff`. Under `lfs`, it routes
    the binary extensions under `sealed/` through `filter=lfs diff=lfs merge=lfs -text` (FR-029).
  - **Restore**: setup and every seal compare each file's bytes with the content rendered from the storage
    choice. When they differ, the file is rewritten atomically, and the result lists it (FR-030).
  - **Absent bytes in a clone**: a listed binary that is missing under `ignored`, or that is an LFS pointer
    file under `lfs`, is reported as not assessed, and the bundle's text still verifies (FR-011). Under
    `git`, a missing binary is a missing file.
- **Rationale**: a `.gitignore` in `.benchhand/` governs only paths below it, so the top-level `.gitignore`
  stays untouched (FR-026) and nothing in `design/` or `releases/` can be ignored by it (FR-031). An LFS
  pointer is a small text file that starts `version https://git-lfs.github.com/spec/v1`, so it is told apart
  from real bytes without running git.
- **Alternatives**: a managed block in the top-level `.gitignore`: rejected by ADR-0023 Decision 3.

## R11. The state database

- **Decision**:
  - **Location**: `.benchhand/state.sqlite` by default. When the edge passes a state directory, read from
    `BENCHHAND_STATE_DIR`, the database goes to
    `<dir>/<first 32 hex of sha256(resolved absolute project path)>/state.sqlite`. Beside it, a `project`
    text file holds that path. A subfolder whose `project` file names another path is never opened, and the
    service reports it (FR-042). The subfolder names are hex, so they can't clash with spec 011's
    `logs/audit/` in the same directory.
  - **Open**: `journal_mode=WAL`, `busy_timeout` of a few seconds, and `PRAGMA quick_check`. The schema version
    is `PRAGMA user_version`, a single integer for the whole file (FR-039).
  - **Reset**: a file that won't open, fails `quick_check`, or has a `user_version` other than this
    benchhand's is deleted with its `-wal` and `-shm` files. A fresh one is created, and an `info` finding,
    `state.database_reset`, names the reason (FR-041). There are no migrations, because every table is
    derivable or disposable (FR-040).
  - **Unavailable**: a database that is locked past the timeout, or read-only, yields an unavailable state
    with its reason instead of an exception. Spec 004 runs jobs from memory then (its FR-007), and the storage
    services work without leases and the index (R12, R4).
  - **Tables**: each table's owner registers its schema with the database module. The schema version is
    raised whenever any registered table changes. Phase 2 registers `jobs` (spec 004), `objects_index` and
    `leases`, and no audit table (FR-043).
- **Rationale**: FR-039 to FR-043 and SC-006. The edge reads the environment, just as it evaluates flags
  (constitution, feature flags), so the core stays testable with a temporary directory.
- **Alternatives**:
  - Migrations per table: unnecessary for disposable data, and a second code path.
  - Moving a bad file aside instead of deleting it: it keeps a torn file nobody reads. Deleting costs time
    only (FR-040).
  - A per-table schema version: a single `user_version` is atomic with the file.

## R12. Leases

- **Decision**:
  - **The row**: a `leases` row holds the subject, the holder's process identity (pid and start identity,
    `benchhand_core.jobs.identity`), the host, the start time and the last heartbeat. The subjects are
    `build:<job-id>`, `seal:<label>` and `migrate:record`.
  - **Acquire**: a `BEGIN IMMEDIATE` transaction reads the row. A free subject is taken. A live holder refuses
    the request with its pid, host and start time, and a next action (FR-046). A holder is live when its
    process runs with that identity and its heartbeat is recent. A holder on another host is judged by its
    heartbeat alone. A stale row is taken over, and the result reports the takeover (FR-047).
  - **Heartbeat**: a daemon thread renews the row every 5 s. A row whose heartbeat is older than 30 s is stale
    (estimates, per the spec's "Lease timing" assumption). Release deletes the row.
  - **No database**: the work runs without a lease, and an `info` finding says so. The rename of R2 still keeps
    one writer per label (FR-048).
  - **Migrate**: the lease `migrate:record` replaces `hw/.benchhand-migrate.owner`. The recovery lock moves to
    `.benchhand/migrate-backups/recovery.lock`, and keeps its role of naming the backup to resume or undo
    (FR-049).
- **Rationale**: FR-045 to FR-049. The oracle case is `reference/skills/cad-flow/tests/test_process_lifecycle.py:333`:
  a guard refuses only while its holder runs.
- **Alternatives**: `fcntl` locks on a file. Rejected by FR-049, and they don't name a holder.

## R13. The `hw/` to `design/` rename, and reading prototype history

- **Decision**:
  - **Paths**: one `ProjectLayout` value gives every path of the three zones. The record service, the evidence
    reader, migrate, validation and the tests take their paths from it (bead `bhn-aef`).
  - **The flag**: the edge evaluates `record-migration` once and passes the result to the layout as
    `legacy_record`. With it off, nothing reads `hw/`. With it on, the evidence reader verifies
    `hw/versions/`, `hw/checks/` and the other prototype bundle folders where they lie, and a prototype digest
    with `hw/` keys verifies (FR-002, FR-005, FR-013).
  - **Migrate apply** (**owner question**, plan Q4): FR-002 forbids every write under `hw/`, but the record
    migration contract has apply edit `hw/` in place (`docs/contract/record-migration.md`, "Dry run and
    apply"). The plan recommends that apply copy the authored files from `hw/` to `design/` and migrate the
    copy. `hw/` then stays byte-identical, and the backup, `--resume` and `--undo` keep their roles over
    `design/`.
- **Rationale**: the constitution lets only the edge evaluate a flag. One layout value is the single source of
  the zone paths.
- **Alternatives**: a module-level constant per zone. That is how `record/documents.py:28` holds `hw/` today,
  and why the rename touches many files.

## R14. Where the object store sits under constitution III

- **Decision** (**owner question**, plan Q3): the object store is part of the version service in the core, as
  the catalogue places it (`object-store`, layer `core`, phase 2). Its interface is the `ObjectStore` protocol
  in `benchhand_core.storage.objects`, and the filesystem store is the one implementation. The `store`
  provider kind (`store/put`, `store/get`, `store/list`, Phase 4, `store-fs`) and the open question
  `artifact-placement` decide later whether providers place artifacts through it.
- **Rationale**: constitution III puts "artifact storage" behind a provider interface. ADR-0023 makes the store
  per project and hard-linked into the sealed bundles, and Phase 2's freeze needs it before the provider
  runtime exists (design plan, Steps, Phase 4). The protocol is the swap point, so a Phase 4 provider can take
  over without changing a seal. The plan records this as a justified exception in Complexity Tracking.
- **Alternatives**: waiting for the Phase 4 provider runtime. That leaves the Phase 2 freeze without sealed
  versions.

## R15. Tests and oracle cases

- **Decision**: each kind of test follows `docs/testing.md`, and every test uses a temporary project with
  synthetic files or a copy of the public lamp-arm fixture (`reference/examples/lamp-arm/`).
  - Real git, through the git CLI, appears only in tests: the managed-ignore, clone, branch and merge cases.
  - Real processes appear in the kill and race tests (SC-007, SC-008), 20 runs each.
  - One API test drives the whole path through the services: stage, check, seal, verify, clone, collect.

  The oracle cases ported, by file:
  - `reference/skills/cad-record/tests/test_layout.py`:
    - `:211`, the latest and the next version;
    - `:281`, publish seals a bundle;
    - `:339`, a missing member is stale;
    - `:444`, publish refuses foreign names and missing files;
    - `:466`, publish never clobbers;
    - `:519`, sealed folders neither gain nor lose files;
    - `:544`, junk and strays.
  - `reference/skills/cad-record/tests/test_store.py`: `:103`, `:185`, `:949`, `:977` and `:984` (R4).
  - `reference/skills/cad-model/tests/test_store.py`:
    - `:55`, `:68`, `:81`, `:104` and `:136` (R4);
    - `:277`, junk is never a build input.
  - `reference/skills/cad-model/tests/test_cad_model.py`:
    - `:545`, a version snapshots the record it was built from;
    - `:2213`, a version snapshots requirements, decision records and source bytes. Its "no ledger" part isn't
      ported, because FR-015 seals the whole record;
    - `:3504`, an edit during the build leaves nothing reusable (FR-019).
  - `reference/skills/cad-flow/tests/test_process_lifecycle.py:333` (R12).
  - The prototype digest case already on `main`, `packages/benchhand-core/tests/record/evidence/test_digest.py`
    with `lamp_arm_acceptance.412b5d9.json`, keeps verifying with `hw/` keys (FR-013).
- **Rationale**: these cases guard behaviour that benchhand still has. Prototype tests of `hw/.cad/`, the
  part store's record claims and release packaging aren't ported: the first two are gone in this layout, and
  release packaging is Phase 4.
- **Alternatives**: a fake file system. Rejected: hard links, renames and sync are the behaviour under test.
