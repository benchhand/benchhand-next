<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek
SPDX-License-Identifier: MPL-2.0
-->

# Feature Specification: Project storage

**Feature Branch**: `specs/003-project-storage`

**Created**: 2026-11-28

**Status**: Draft

**Input**: User description: "Platform spec 18 of the owner's list, Project storage. It builds the layout of
ADR-0023: the authored record in `design/`, the machine data in `.benchhand/`, and the deliverables in
`releases/<REV>/`. It covers the `version-snapshots`, `state-database`, `managed-ignores`, `object-store` and
`run-leases` capabilities, the storage side of `scratch-workspaces`, and the storage boundary of
`shared-parts`."

The prototype keeps the authored record and everything the machine writes in one `hw/` tree. A listing of
the whole tree is about 28 times the size of a listing of the authored files, so agents pay for the mix on
every search. The prototype also ignores its sealed versions in git, so a fresh clone can't verify a freeze.
The owner decided the layout on 2026-11-27. This spec turns that decision into testable requirements.

Actors:

- **The user** reviews the authored record, commits the project to git, and hands over the deliverables.
- **The agent** writes the authored record, builds, checks and seals through benchhand's tools.
- **A reviewer** reads a project's history in git, including the sealed text of every version.
- **A maintainer** of benchhand writes the services that build and read the layout.

## Clarifications

### Session 2026-11-28

- Q: Where is a finished job's result kept once the per-job files go? → A: It stays the file the job wrote,
  and the journal holds its path. If the file is gone, the answer names the re-run call (spec 004). The
  version store names staging folders by job id, and the job service removes stale ones when it starts.
- Q: Do leases replace the migrate lock files? → A: A lease replaces the migrate owner file. The recovery
  lock stays a file, moved to `.benchhand/migrate-backups/`.
- Q: Are sealed binaries ignored by git by default, and where is the choice recorded? → A: Ignored by
  default, recorded as a project setting in `design/`.
- Q: How does one `BENCHHAND_STATE_DIR` hold several projects? → A: One subfolder per project, named by a
  hash of the project's path, with a file that records the path.
- Q: How is the main line detected? → A: It is the branch recorded at setup. A project outside git is always
  on the main line. Sealing on any other branch is refused.
- Q: Which tool seals a version? → A: A separate `version.seal`, a write tool that is stage-checked as a seal.
  It snapshots the record and the latest build outputs into `.benchhand/sealed/versions/<V>/`. A build writes
  only to staging, and checks before a seal cite the staged build. This spec adds the staged build's identity,
  carry-forward of its checks, and the cleanup of staging after a seal (FR-054 to FR-058).

### Owner and lead answers after the plan, 2026-11-28

- Label collisions (plan Q1), owner: the user deletes the losing claim in git, and the other seal stands.
  benchhand is built for one person for now, not for several users.
- Where the main line is recorded (plan Q2), lead: `design/product.yaml` `storage.main_line`, written at setup,
  so every clone agrees.
- The object store (plan Q3), owner: a core service, recorded as a justified exception to constitution III.
- Migrate (plan Q4), owner: migrate is deprecated, and nothing is built for it now. A future migrate apply copies
  `hw/` to `design/` and leaves `hw/` untouched. This replaces the second clarify answer above: no lease and no
  moved lock are built for migrate (FR-002, FR-045, FR-049).

## User Scenarios & Testing *(mandatory)*

### User Story 1 - The authored record holds only what people write (Priority: P1)

The user and the agent find the authored record in `design/`, with nothing generated in it. Everything
benchhand writes goes under `.benchhand/`, and the deliverables go under `releases/<REV>/`. A prototype
record under `hw/` still reads, and its sealed history stays where it is.

**Why this priority**: Every other part of the layout depends on these three zones. The rename has to land
before any version is sealed in the new layout. Once versions are sealed, every sealed path would have to
stay readable in two places.

**Independent Test**: Build, check and seal a copy of the public lamp-arm fixture several times. List
`design/` before and after. Then open a prototype record under `hw/` with the `record-migration` flag on.

**Acceptance Scenarios**:

1. **Given** a project with an authored record, **When** the agent builds, checks and seals it three times,
   **Then** `design/` holds the same files as before, and every new file is under `.benchhand/`.
2. **Given** any benchhand tool or service, **When** it writes, **Then** it writes nothing under `hw/`.
3. **Given** a prototype record under `hw/` with sealed versions and the `record-migration` flag on,
   **When** benchhand reads it, **Then** the sealed history verifies where it lies and no byte under
   `hw/versions/`, `hw/checks/` or `hw/releases/` changes.

---

### User Story 2 - Seal a version and verify it later (Priority: P1)

A build writes only to staging, as a staged build with its own identity, and checks run against it. The agent
then seals a version `vN` with `version.seal`: a snapshot of the whole authored record and the latest staged
build, which takes the build's check results with it. Later, any session verifies that version against its
seal, even after the record and the rules have moved on. The freeze and the `--since-version` baselines
compare against sealed versions only.

**Why this priority**: The design freeze (spec 001) and every drift comparison need a version that can't
change. Without one, a freeze means nothing.

**Independent Test**: Build, check the staged build, and seal. Then change the record and verify the version.
Plant OS junk in the record and in the sealed folder. Change a sealed byte. Edit the record between the build
and the seal.

**Acceptance Scenarios**:

1. **Given** a staged build, **When** the agent seals, **Then** `.benchhand/sealed/versions/<V>/` holds the
   record snapshot, the build's text outputs and links to its binaries. Its manifest lists the sha256 of
   every file and the staged build's digest.
2. **Given** two checks of the latest staged build and one of an older build, **When** the agent seals,
   **Then** the two are sealed byte for byte under the new version. The result lists the third as not
   carried.
3. **Given** a sealed version, **When** the record and the rules change and the version is verified,
   **Then** it verifies against its own sealed bytes, and the successor change validates under the
   current rules.
4. **Given** a `.DS_Store` file in the record, **When** the record is sealed, **Then** the snapshot leaves it
   out. **Given** a `.DS_Store` file written into a sealed folder afterwards, **When** the version is
   verified, **Then** it still verifies.
5. **Given** a sealed file whose bytes changed, **When** the version is verified, **Then** verification
   names the file as changed.
6. **Given** a record file edited after the build or while the seal runs, **When** the seal would publish,
   **Then** it is refused. The refusal names each changed path and the record root, and its next action is a
   rebuild.
7. **Given** a successful seal, **When** it ends, **Then** the sealed staged build and every older one are
   gone. Every object that the version cites is still in the object store.
8. **Given** a project with no freeze, **When** the agent compares the record with the freeze, **Then** the
   result says that no freeze exists, and reports no drift against the latest build.
9. **Given** a seal killed after its version folder is published and before its carried checks and cleanup
   finish, **When** the next seal starts, **Then** it completes the carried checks and the cleanup first, and
   no reader ever saw a partial version folder.

---

### User Story 3 - Sealed text goes into git without touching the user's git rules (Priority: P1)

The user commits the project. The sealed text of every version goes into git, so a fresh clone can verify a
freeze. Machine-local data stays out. The sealed binaries follow the project's storage choice. The user's own
ignore rules stay as the user wrote them.

**Why this priority**: The prototype ignored its sealed versions, so a clone couldn't verify a freeze. The
sealed text is small: in the storage study, tracking it grew the git pack by 56 KiB or less per version.

**Independent Test**: Run setup and several seals in a git repository with a hand-written top-level
`.gitignore`. Check what `git status` offers to commit. Clone the repository and verify every version.

**Acceptance Scenarios**:

1. **Given** a project in git with the default storage choice, **When** setup runs and two versions are
   sealed, **Then** git offers only the sealed text, every file of each version's record snapshot and the two
   managed files under `.benchhand/`.
2. **Given** a hand-written top-level `.gitignore`, **When** setup and every seal run, **Then** it stays
   byte-identical.
3. **Given** the default storage choice, **When** the project is cloned, **Then** every version's text and
   record snapshot verify, including a supplier STEP in the record, and each generated binary whose bytes are
   absent is reported as not assessed.
4. **Given** a managed file that someone edited by hand, **When** the next seal runs, **Then** the file is
   restored to its managed content and the restore is reported.

---

### User Story 4 - Evidence and the acceptance digest find sealed paths (Priority: P2)

The evidence service reads the sealed bundles under `.benchhand/sealed/`: versions, checks, analysis,
motion, drawings, renders, captures, concept and docsets. A path elsewhere under `.benchhand/` is scratch and
never counts as sealed evidence. The acceptance digest names artifacts by their project-relative paths.

**Why this priority**: On `main` the evidence reader accepts a bundle only under `hw/`. Every check result and
freeze in the new layout depends on this change.

**Independent Test**: Cite a sealed check bundle under `.benchhand/sealed/checks/`, then a file under
`.benchhand/work/`, in the evidence ledger, and run the evidence assessment.

**Acceptance Scenarios**:

1. **Given** a ledger entry citing a sealed bundle under `.benchhand/sealed/checks/<V>/<S>/`, **When** the
   evidence is assessed, **Then** the bundle is verified and credited.
2. **Given** a ledger entry citing a file under `.benchhand/work/` or `.benchhand/logs/`, **When** the
   evidence is assessed, **Then** it is reported as scratch and not credited.
3. **Given** a prototype digest with `hw/` paths and the `record-migration` flag on, **When** it is
   verified, **Then** it verifies.

---

### User Story 5 - Each binary is stored once and kept while anything cites it (Priority: P2)

Every binary output is stored once, named by its sha256, and linked into each sealed bundle that holds it.
Garbage collection frees what nothing cites and never frees what something does. Copying the project folder
copies everything.

**Why this priority**: Plain git packs the binaries well, but a per-version copy on disk and in LFS costs
megabytes for each one-part edit, by the storage study's estimate. Collecting a cited object would break a
seal.

**Independent Test**: Seal three versions that share byte-identical binaries. Count the objects. Remove one
version's references, run garbage collection, and verify every remaining version.

**Acceptance Scenarios**:

1. **Given** three versions with the same STL bytes, **When** they are sealed, **Then** the object store holds
   that STL once and each version verifies.
2. **Given** an object that no sealed manifest, staging folder or borrowed part cites, **When** garbage
   collection runs, **Then** the object is removed.
3. **Given** an object that a sealed manifest cites, **When** garbage collection runs with the object index
   deleted, **Then** the object is kept.
4. **Given** a freeze on a version whose cited binary is absent, **When** the freeze is attempted, **Then**
   it is refused and the refusal names the absent artifact.

---

### User Story 6 - Deleting the state database costs time, never correctness (Priority: P2)

benchhand keeps derivable and disposable state in one database file. The user can delete it, or move it off
a sync folder, and lose no work.

**Why this priority**: A database on a sync folder or a container bind mount can be torn. The design is safe
only if no table holds the only copy of anything that matters.

**Independent Test**: Seal versions, delete the database file, and run validate, verify and a build. Then
corrupt the file and start again. Then set `BENCHHAND_STATE_DIR` for two projects.

**Acceptance Scenarios**:

1. **Given** a project with sealed versions, decisions and logs, **When** the database file is deleted and the
   next tool runs, **Then** every version verifies, every decision reads back, and the tool succeeds.
2. **Given** a database file that is torn or written by an unknown schema version, **When** benchhand opens
   it, **Then** benchhand starts a fresh database and reports it as information, with no crash.
3. **Given** `BENCHHAND_STATE_DIR` set for two projects, **When** both run, **Then** the directory holds one
   subfolder for each project, each recording its project's path. Neither project writes a database inside
   its own folder, and neither reads the other's state.

---

### User Story 7 - One writer per version, and recovery after a kill (Priority: P2)

Only one writer builds or seals a given version. When a process dies, the next start finds its leftover
work and collects it, and nothing blocks on a dead process.

**Why this priority**: In the prototype a killed build left its staging folder behind for good, and the
store's garbage collection refused to run until someone deleted it by hand (IR-202).

**Independent Test**: Start two seals of one project at once. Kill a build mid-run and start the service
again.

**Acceptance Scenarios**:

1. **Given** a seal that holds the lease on the label it will publish, **When** a second process asks to
   seal, **Then** it is refused, and the refusal names the holder and its start time.
2. **Given** a lease whose holder's process is gone, **When** another process asks for it, **Then** it takes
   the lease over and reports the takeover.
3. **Given** a build killed while staging its version, **When** garbage collection next runs, through the next
   seal or the library entry point (FR-068), **Then** the latest version is unchanged and the collection runs
   without being blocked by the leftover folder. The job service's start removes that folder on its own
   (spec 004).
4. **Given** a staging folder of a job that is still running, **When** a collection runs, **Then** that folder
   and every object it links are kept.

---

### User Story 8 - Versions are sealed on the main line, and merges can't hide a collision (Priority: P3)

Versions are sealed only on the project's main line. A parallel work unit builds in its own scratch copy and
delivers its parts back. When a merge brings two different seals of the same label, benchhand reports it.

**Why this priority**: Two branches that each seal `v4` would give two different histories for one label.
It matters once several sessions or work units run in parallel, which comes after the first freeze.

**Independent Test**: Seal on the main line, then try to seal on another branch. Make two clones that each
seal the same label, merge them, and validate.

**Acceptance Scenarios**:

1. **Given** a project in git on a branch other than the one recorded at setup, **When** the agent seals,
   **Then** the seal is refused and the refusal names the recorded branch. **Given** a project outside git,
   **When** the agent seals, **Then** the seal is allowed.
2. **Given** two clones that each sealed `v4` with different content, **When** they are merged and
   validation runs, **Then** validation reports the collision and names both seals. The next seal or freeze
   is refused until the collision is resolved.
3. **Given** a work unit, **When** it builds, **Then** it builds in `.benchhand/work/<unit>/`, seals nothing,
   and its folder records its reserved record-ID block.

---

### Edge Cases

- The record is not in git. Sealing and verifying give the same snapshot as in git, and the managed files
  are written but have no effect.
- The user's global git excludes ignore a record file. The snapshot is the same as without the excludes.
- The file system can't make a hard link, or the object store is on another device. The store copies the
  bytes, and the bundle verifies the same.
- Someone edits a sealed binary in place, which edits the object through its hard link too. Verification
  hashes the bytes and reports the object and every bundle that names it as changed.
- A seal is killed between writing the bundle and publishing it. No reader sees a partial version, and the
  next seal removes the dead seal's assembly folder and hands its taken results back (FR-060).
- The database is deleted while a build holds a lease. A second seal may start, but publishing never
  overwrites an existing label, so the history stays correct.
- Two seals race for the same next label. One publishes, and the other is refused.
- A sealed folder of the prototype under `hw/` holds record version 2 forms. It verifies on its bytes and is
  read through the in-memory upgrade (record migration contract).
- A supplier STEP that the user added is authored. It stays in `design/`, in git, unless the user's own rules
  exclude it.
- A clone has the sealed text but not the binaries. Validation checks the record's internal consistency.
  Geometry checks, the freeze and the release wait until the bytes are fetched or rebuilt.
- A rebuilt STEP differs from its seal only in its header timestamp, until Phase 4 fixes the timestamp in
  kernel export. Verification compares the sealed bytes, not a rebuild.
- A build completes while a seal runs. The seal seals the build that was latest when it took its lease, and
  the newer staged build stays.
- A check read a record file that changed after the check ran. The seal doesn't carry it, and its result
  names the changed input.
- The agent calls `version.seal` with no completed staged build. The seal is refused, and its next action is
  a build.
- A check result would land after the seal took its staged build. It is refused with `staging.build_taken`,
  and the check can run again on the sealed version (FR-061, FR-067).
- The state database is deleted between a check and the seal. The seal can't confirm that the staged result
  came from benchhand's writer, so it doesn't carry it and names the reason. The check runs again (FR-062).
- An empty folder sits where a bundle would publish, for example one that a git checkout left behind. The
  publish is refused, and the folder is left for the user to remove (FR-008).
- A build's output changes in staging after the build completed. The seal is refused rather than sealing the
  new bytes under the old build digest (FR-062).
- The project's `.git` file or folder is malformed, oversized or unreadable. The seal is refused with its own
  finding, and the project is not treated as outside git (FR-023).
- The disk fills, or the seal is cancelled, while a bundle is assembled. Nothing is published, and no cited
  object or live staging folder is removed (FR-064).
- The disk fills after the seal has published its version folder. The version stands, the seal answers
  `version.seal_incomplete` with the steps left, and the next seal completes them from the seal's intent, even
  with the database deleted (FR-060).
- A check tool opened its build's `results/` folder before a seal took the results, and writes after the take.
  Its write is refused with `staging.build_taken`, and the seal judges only what it listed at the take (FR-061).
- A record file, or a folder on the way to it, is replaced by a link to a file outside the project between
  two reads. The read is refused, and nothing outside the allowed roots is read or written (FR-063).
- A finding names a path in the user's home folder, or a file name holds a newline. The path is shown with
  `~`, the newline is escaped, and the state files are readable by the user only (FR-065).
- A project has never had its main line recorded. Its first seal in git is refused, and the next action is
  the storage setup, which records the current branch (FR-066).

## Requirements *(mandatory)*

### Functional Requirements

**The three zones**

- **FR-001**: The authored record MUST live in `design/`: the product, requirements, interfaces, assembly,
  policy, the ledgers, `parts/<PN>/` with each part's `rev`, manufacturing, decisions, the document templates
  and the human notes. benchhand MUST NOT write generated output into `design/`. (Source: ADR-0023 Decision 1;
  constitution VI.)
- **FR-002**: No benchhand code path MAY write under `hw/`. With the `record-migration` flag on, a prototype
  record under `hw/` MUST still be read. Migrate is deprecated: its dry run and its rules stay, and its apply,
  `--resume` and `--undo` MUST refuse with a finding and write nothing. A future migrate apply copies `hw/` to
  `design/` and leaves `hw/` untouched; nothing is built for it now. (Source: ADR-0023 Consequences; bead
  `bhn-aef`; owner answer 003-Q4.)
- **FR-003**: benchhand MUST write machine data only under `.benchhand/`, to these places: `sealed/<kind>/`,
  `objects/sha256/` with its pins (FR-035), the state database, the staging area `staging/` outside `sealed/`,
  `work/<unit>/`, `logs/` with `logs/jobs/` for job result files (spec 004) and `logs/audit/` (spec 011),
  `rules/` for the host's compiled project rule bundles (spec 002), `flow/` for spec 001's flow commits and its
  lock (FR-070), `jobs/` for spec 004's per-job fence files (FR-063), and the two managed files. (Source: ADR-0023
  Decision 1; owner decision, 2026-11-28, the separate seal; lead decision 002-Q1; ledger 004-M5.)
- **FR-004**: A release MUST go to `releases/<REV>/` at the project root, sealed by its `manifest.json`, which
  names its source version `vN`. Release packaging itself is built in Phase 4, by spec 36 (`bhn-b4an`).
  (Source: ADR-0023 Decisions 1 and 2; design plan, Steps, Phase 4.)
- **FR-005**: The prototype's sealed history under `hw/` MUST be read where it lies and never moved or
  rewritten. This applies only with the `record-migration` flag on. (Source: ADR-0023 Decision 10;
  `docs/contract/record-migration.md:89`.)

**Sealed bundles**

- **FR-006**: Every sealed bundle MUST live under `.benchhand/sealed/<kind>/`, where the kind is one of
  `versions`, `checks`, `analysis`, `motion`, `drawings`, `renders`, `captures`, `concept` or `docsets`.
  (Source: ADR-0023 Decision 1.)
- **FR-007**: A bundle's manifest MUST map each file of the bundle, apart from the manifest itself, by its
  path within the bundle to its sha256. It MUST name the bundle's own project-relative path. The
  bundle-manifest contract change MUST follow ADR-0017, with a version bump. (Source: ADR-0023 Consequences;
  ADR-0017; `contracts/record/bundle-manifest.tsp:13`.)
- **FR-008**: A bundle MUST be published whole or not at all. No reader MAY see a partly written bundle, and
  publishing MUST NOT replace anything at its target: an existing bundle, an empty folder or any other entry
  there MUST refuse the publish and stay as it is. The publish MUST be one atomic no-replace rename relative to
  folder handles: `renameatx_np(RENAME_EXCL)` on macOS and `renameat2(RENAME_NOREPLACE)` on Linux. Where the
  file system offers no such rename, the publish MUST be refused with `storage.publish_unsupported`, naming the
  file system, and MUST NOT fall back to a check followed by a plain rename. The no-replace rename MUST be a
  public primitive that takes two folder handles from FR-063's walk and a name, under any allowed root, so
  spec 001 publishes `.benchhand/flow/commits/<DR-NNN>/` and swaps its effect targets with it. (Source:
  constitution VI, "A sealed version MUST be immutable"; plan-review S9; analyze check S9; spec 001, FR-061.)
- **FR-009**: Sealing, verifying, freezing and releasing MUST hash the bytes on disk. They MUST NOT trust a
  file's size, modification time or inode to stand for its content. (Source: ADR-0023 Decision 5, the
  fingerprint memo; IR-191.)
- **FR-010**: Verification MUST report each listed file that is missing or changed, each unlisted file that
  is not junk, and a symbolic link at any part of the path to the bundle or to a member. Each one MUST be a
  named finding. A listed file is verified by its bytes even when a later junk rule would match it. (Source:
  IR-012; current behaviour in `packages/benchhand-core/src/benchhand_core/record/evidence/reader.py:147-158`;
  plan-review S1.)
- **FR-011**: When the storage choice keeps a listed binary's bytes out of the clone, verification MUST report
  that entry as not assessed, never as pass, and MUST still verify the bundle's text. Under the git LFS choice,
  an entry counts as absent only when its file is a well-formed LFS pointer whose sha256 object ID equals the
  manifest's sha256. A malformed pointer, or one with another object ID, MUST be reported as changed. (Source:
  ADR-0023 Consequences, "A clone without the binaries"; RULE-34; plan-review S6.)

**Evidence paths**

- **FR-012**: The evidence reader MUST accept sealed bundles under `.benchhand/sealed/`. It MUST treat a cited
  path anywhere else under `.benchhand/` as scratch, and MUST NOT credit it as sealed evidence. (Source:
  ADR-0023 Consequences.)
- **FR-013**: The acceptance digest MUST name each cited artifact by its project-relative path. A digest in
  the prototype's sealed history, with `hw/` paths, MUST still verify. (Source: ADR-0023 Context, "A sealed
  path is part of the seal", and Decision 10.)
- **FR-014**: A docset MUST be sealed under `.benchhand/sealed/docsets/<V>/<S>/`. Its manifest, recipe,
  UNKNOWN list and input JSON MUST be sealed text, and its PDFs and PNGs MUST go to the object store. A docset
  MUST stay outside the acceptance digest. The docset producer is built in Phase 4, by spec 37 (`bhn-svnu`),
  and publishes through this spec's bundle publish (FR-008). (Source: ADR-0023 Decision 9; CAD-libraries
  decision D-37.)

**Version snapshots**

- **FR-015**: `version.seal` MUST capture the whole authored record and the latest staged build's outputs
  under `.benchhand/sealed/versions/<V>/`, with its generated binaries in the object store. Every file of the
  record snapshot is a required member, whatever its extension: a supplier STEP or a model source is never an
  optional binary. The version's manifest MUST name the digest of the staged build it sealed. A build MUST NOT
  write under `.benchhand/sealed/`. (Source: owner decision, 2026-11-28, the separate seal; ADR-0023 Decision
  2; capability `version-snapshots`; plan-review C2.)
- **FR-016**: Each new version label MUST be one more than the highest label on the main line, and a label
  MUST never be reused. (Source: ADR-0023 Decision 11.)
- **FR-017**: Snapshot, seal, verify and every copy of the record MUST skip OS and tool junk by one fixed rule
  set. The rule set MUST depend neither on git nor on the user's global excludes. The same record in and
  outside git MUST give the same snapshot. (Source: IR-012.)
- **FR-018**: Junk written into a sealed folder after sealing MUST NOT stale the version. A version sealed
  before a change to the junk rule set MUST still verify. (Source: IR-012.)
- **FR-019**: The seal MUST be refused when a record file differs from the record inputs that the staged
  build recorded, or changes while the seal runs. The refusal MUST name each changed path and the record
  root, and its next action MUST be a rebuild. A build during which a record file changes MUST fail and name
  the same. (Source: bead `bhn-dap`, from prototype bead `benchhand-ovek`; owner decision, 2026-11-28, the
  separate seal.)
- **FR-020**: A sealed version MUST verify against its own sealed bytes after any later change to the record
  or the rules. The change that follows a release MUST be validated at its reopened stage under the current
  rules. (Source: IR-051.)
- **FR-021**: A comparison with a baseline, the freeze or `--since-version`, MUST compare only with a sealed
  version. When the project has no freeze, a comparison with the freeze MUST say so, and MUST NOT report drift
  against the latest build. (Source: IR-086; design plan, Steps, Phase 2.)
- **FR-022**: A build MUST assemble its outputs in the staging folder `.benchhand/staging/<job-id>/`, named by
  the job id its caller passes. Its complete mark is `build.json`, written last. While the folder has no
  `build.json`, the job service removes it when its job has ended (spec 004, FR-033 to FR-038). A completed
  staged build is not a stale staging folder, and it stays until a seal removes it (FR-058). A leftover staging
  folder MUST NOT block garbage collection. This is the one statement of the staging layout and complete mark
  that spec 004 cites. The coordination between the build writer and the job service's removal is spec 004's
  FR-052, cited here, not restated: the service renames a stale folder to `.benchhand/staging/.removing-<job-id>/`
  while it holds the staged build's fence (FR-069). On this side, the build writer MUST create its staging
  folder once, when the build starts, and MUST NOT recreate it: after taking the fence it finds the folder by
  name, and a folder that is gone fails the build with `staging.build_gone` and no `build.json`. A
  `.removing-<job-id>` folder counts as stale: it is never listed as a staged build, never sealed, and never
  blocks a collection. (Source: owner decision, clarify 2026-11-28; IR-202; edit-loop design note, gain 5.
  Also beads `bhn-l9w` and `bhn-98o`, ledger 004-M6, and spec 004, FR-052, commit `2bb68fa8`.)

**Staged builds and the seal**

- **FR-054**: A completed staged build MUST have a manifest that maps each record input it read and each
  output it wrote to its sha256, and lists for each part the outputs that belong to it. An output that no part
  lists is assembly-wide. Its identity MUST be its build digest: the sha256 of that manifest in RFC 8785
  canonical JSON. A staged build has no version label. (Source: owner decision, 2026-11-28, "checks before a
  seal cite the staged build"; design plan §5, the JCS rule; plan-review C3.)
- **FR-055**: A check of a staged build MUST record the build digest it ran against and the sha256 of each
  other input it read. It MUST name artifacts by sha256, never by a staging path, and MUST write its result to
  staging beside the build, outside `sealed/`. Until a seal carries it, a staged check result is scratch for
  the evidence reader (FR-012). (Source: owner decision, 2026-11-28; ADR-0023 Context, "A sealed path is part
  of the seal".)
- **FR-056**: The seal MUST carry forward each staged check result that meets four conditions, and MUST NOT
  rerun any check. The conditions: its build digest is the sealed build's, its staged manifest verifies, its
  writer is confirmed (FR-062), and each input it recorded matches the snapshot's bytes. Each carried result
  MUST be sealed byte for byte under `.benchhand/sealed/<kind>/<V>/<S>/`, with a manifest that names its sealed
  path, the build digest and the version digest (FR-059). (Source: owner decision, 2026-11-28; the reasons are
  in the Assumptions; plan-review S2.)
- **FR-057**: The seal's result MUST list each carried check with its staged identity and its sealed path. It
  MUST also list each staged check it didn't carry, with its reason: another build, a changed input, a
  manifest that doesn't verify, or a writer it can't confirm. Spec 007 decides how the ledger cites a carried
  check. (Source: constitution V, RULE-05.)
- **FR-058**: After the version publishes and its carried checks are sealed, the seal MUST remove the staged
  build it sealed and every staged build before it in the order of FR-061, with their staged check results. It
  MUST keep a staged build after it in that order, and the staging folder of a running job. A refused or failed
  seal MUST leave staging unchanged. Objects that the version cites stay in the object store (FR-035). (Source:
  owner decision, 2026-11-28; plan-review C4.)

**The main line and merges**

- **FR-023**: A version MUST be sealed only on the project's main line: the git branch recorded at setup in
  `design/product.yaml` `storage.main_line`. A project outside git MUST always count as on the main line. A
  seal on any other branch, or on a detached `HEAD`, MUST be refused with a reason that names the recorded
  branch. The service reads git's metadata itself, with no subprocess, and reads only the `.git` entry, the
  folder its `gitdir:` line names, and that folder's `HEAD` and `commondir`, each a regular file under a size
  limit. A `gitdir:` target MUST be one of the two supported layouts: a linked worktree's admin folder
  `<common>/worktrees/<name>/`, whose own `gitdir` file names this project's `.git` file back and whose
  `commondir` leads to `<common>`; or a submodule's folder `<super>/modules/<path>/` inside the git folder of
  a repository that contains the project. Any other target, even one with valid metadata, MUST refuse the seal
  with `version.git_unsupported`, naming the target. A `.git` that is malformed, oversized, unreadable or
  points outside those reads MUST refuse the seal with its own finding, and MUST NOT count as outside git.
  (Source: owner decision, clarify 2026-11-28; lead decision 003-Q2; ADR-0023 Decision 11. Also constitution
  VI, plan-review S7 and analyze check S7.)
- **FR-024**: When a merge brings two different seals of one label, validation MUST report the collision and
  name both seals. The next seal and the next freeze MUST be refused until the collision is resolved. It is
  resolved when the user deletes the losing seal's label claim in git, and the version folder verifies against
  the one claim left. (Source: ADR-0023 Decision 11 and Consequences; owner answer 003-Q1.)
- **FR-025**: A work unit MUST build in `.benchhand/work/<unit>/` and MUST NOT seal a version. Its folder MUST
  record its reserved record-ID block. This applies when the scratch workspaces are built, in Phase 4, by spec
  48 (`bhn-n7f1`). (Source: ADR-0023 Decision 11 and Consequences; RULE-37; capability `scratch-workspaces`;
  analyze check, Deferrals.)

**Managed ignores**

- **FR-026**: benchhand MUST write and keep `.benchhand/.gitignore` and `.benchhand/.gitattributes`, and MUST
  write no other git ignore or attributes file. The user's top-level `.gitignore` MUST stay byte-identical.
  (Source: ADR-0023 Decision 3; IR-012.)
- **FR-027**: The managed `.gitignore` MUST ignore everything under `.benchhand/` by default, so a new
  machine-local file needs no new rule. It MUST un-ignore the sealed text, `*.json`, `*.yaml`, `*.csv` and
  `*.md` under `sealed/`, and every file of each version's record snapshot, `sealed/versions/<V>/record/`,
  whatever its extension. Only generated binaries follow the storage choice (FR-028). (Source: ADR-0023
  Decisions 3 and 4; plan-review C2.)
- **FR-028**: The sealed binaries MUST follow the project's storage choice: ignored, git LFS, or plain git.
  Ignored MUST be the default. The choice MUST be recorded as a project setting in `design/`, so that a clone
  knows which bytes to expect absent. The setting's shape MUST have one source in `contracts/`. (Source: owner
  decision, clarify 2026-11-28; ADR-0023 Decision 4; ADR-0017.)
- **FR-029**: The managed `.gitattributes` MUST mark the sealed folders `linguist-generated -diff -text`, so
  that no checkout conversion changes a hashed byte. Under the git LFS choice, it MUST also route the generated
  binaries under `sealed/` to LFS, and MUST NOT route a record snapshot file. (Source: ADR-0023 Decisions 3
  and 4; plan-review C2.)
- **FR-030**: Setup and every seal MUST restore the two managed files to their managed content, and MUST
  report a restore. (Source: capability `managed-ignores`.)
- **FR-031**: The managed files MUST ignore nothing in `design/`, and MUST NOT cover `releases/`. The user's
  own git rules decide whether a release is committed. (Source: ADR-0023 Decision 3 and Consequences.)

**The object store**

- **FR-032**: Each binary output (STEP, STL, 3MF, GLB, PNG, PDF, SVG, FCStd) MUST be stored once under
  `.benchhand/objects/sha256/`, named by its sha256, and hard-linked into each sealed bundle that holds it.
  (Source: ADR-0023 Decision 1; constitution VI.)
- **FR-033**: Where a hard link can't be made, the store MUST copy the bytes. The bundle MUST verify the same
  as with a link. (Source: ADR-0023 Decision 8; the fallback is an assumption below.)
- **FR-034**: An object MUST be complete, and its bytes MUST match its name, before any bundle names it. From
  its `put` until a durable manifest names it, an object MUST be pinned in the object store, so that no
  collection can remove it in between, with or without the state database. (Source: constitution VI;
  plan-review S3.)
- **FR-035**: Garbage collection MUST NOT remove an object that a sealed manifest, a staged build, a staging
  folder of a running job, a live pin or a borrowed part names or holds. It MUST work from the manifests and
  the pins, not from the object index alone. A pin whose holder's process is gone MUST be removed before the
  objects are judged. A collection's scan of the roots and its removals MUST NOT overlap any writer's span
  from its first `put` to the removal of its pins: a writer holds the object store's shared fence for that
  span, and a collection holds it exclusively from its scan to its last removal. A collection that can't take
  the fence, or finds it unsupported, removes nothing and says so. This MUST hold with the state database
  unavailable. (Source: ADR-0023 Decision 5, `objects_index` is derivable; IR-202; plan-review S3; analyze
  check S3.)
- **FR-036**: The object store MUST belong to one project and sit inside it, so that copying the project
  folder copies every object. (Source: ADR-0023 Decision 8.)
- **FR-037**: A freeze or a release MUST be refused while a cited artifact's bytes are absent, and the refusal
  MUST name each absent artifact. This spec builds the presence check, and a freeze calls it;
  release packaging, spec 36 (`bhn-b4an`), calls it in Phase 4. (Source: ADR-0023 Consequences; IR-012.)
- **FR-038**: The object store MUST hold a borrowed library part's sealed files with their provenance outside
  any version, and garbage collection MUST keep them while the record names the part. Borrowing is built in
  Phase 4 with part sourcing. (Source: owner decision, 2026-11-28, shared parts, IR-228.)

**The state database**

- **FR-039**: The state database MUST be one SQLite file in WAL mode at `.benchhand/state.sqlite`. (Source:
  ADR-0023 Decision 5.)
- **FR-040**: No table MAY hold the only copy of anything that matters. Deleting the file at any point MUST
  lose no sealed bundle, record file, decision or log, and the next tool call MUST succeed. (Source: ADR-0023
  Decision 5; constitution VI.)
- **FR-041**: A database that can't be opened, fails its integrity check, or has a schema version this
  benchhand doesn't know MUST NOT be read. benchhand MUST start a fresh one and report it as information,
  with no crash and no exit 2. (Source: ADR-0023 Consequences; RULE-08.)
- **FR-042**: `BENCHHAND_STATE_DIR` MUST move the database out of the project. Unset, the user state folder is
  the platform default, `platformdirs.user_state_path("benchhand")`, and one helper names it together with the
  user cache folder. The state folder MUST hold one subfolder per project, named by 32 hex digits of the
  sha256 of the project's absolute path, with a file in it that records that path. It also holds spec 011's
  `logs/audit/` for calls with no project, which a hex name can't clash with. With the variable set, benchhand
  MUST write no database inside the project. It MUST NOT read a subfolder whose recorded path differs from the
  project's path, so two projects that share the directory never read each other's state. (Source: owner
  decision, clarify 2026-11-28; ADR-0023 Decision 5 and Consequences; ledger 003-M11 and 010-M5; spec 011,
  FR-045.)
- **FR-043**: Phase 2 MUST build the database with the `jobs`, `objects_index`, `object_uses`, `leases` and
  `staged_results` tables. A table's owner MUST register its table through one registry, and MUST learn from it
  whether the database is available, with the reason when it isn't. Spec 004 owns the shape and lifecycle of
  `jobs`. Its journal holds the path of each finished job's result file under `logs/jobs/`, and the result
  stays the file the job wrote. The database MUST hold no audit table. Each later table lands with the
  capability that fills it. (Source: owner decision, clarify 2026-11-28; spec 004, FR-010 and FR-032; spec
  011, FR-045. Also ADR-0023 Consequences, and ledger 004-M5 and 004-M7.)
- **FR-044**: Logs MUST stay files under `.benchhand/logs/` that can be read with `tail` while they are
  written. The audit entries of spec 011 MUST be log files there. The managed ignores MUST keep them out of
  git, and deleting them MUST cost only their history. (Source: ADR-0023 Decisions 6 and 7; spec 011, FR-045
  and FR-047.)

**Run leases**

- **FR-045**: A process that builds or seals MUST hold a lease in the `leases` table. A build holds it on its
  staged build, and a seal on the label it will publish. The lease MUST name its process identity, and the
  process MUST renew its heartbeat while it works. (Source: ADR-0023 Decision 5; owner decision, clarify
  2026-11-28; owner answer 003-Q4.)
- **FR-046**: A request for a lease that another live process holds MUST be refused. The refusal MUST name the
  holder and its start time, with a next action. (Source: ADR-0023 Decision 5; constitution V.)
- **FR-047**: A lease whose holder's process is gone, or whose heartbeat has expired, MUST count as stale. A
  new request MUST take it over and report the takeover. Renew and release MUST act only on the acquisition
  that took the lease, so a holder whose lease was taken over can neither renew nor clear the new one. That
  holder MUST learn it at its next renew, and MUST stop before it publishes: a build before it writes
  `build.json`, a seal before it publishes its version. The final renew and the publish MUST run inside one
  fence on the subject's folder (FR-069). A takeover MUST take the same fence. So a takeover lands either
  before that renew, which then fails, or after the publish, which the taker then finds. (Source: ADR-0023
  Decision 5; plan-review S8; analyze check S8.)
- **FR-048**: Losing the `leases` table MUST NOT allow a duplicate or corrupt version: FR-008 and FR-016 MUST
  hold without it. (Source: ADR-0023 Decision 5, the disposable rule.)
- **FR-049**: Builds and seals MUST NOT use lock files or PID files as their run guard. (Source: owner decision,
  clarify 2026-11-28; ADR-0023 Decision 5; owner answer 003-Q4.)

**Tools**

- **FR-050**: Each tool this spec owns MUST be declared by a spec 011 tool descriptor, with its input and
  payload contracts in TypeSpec under `contracts/`. Its result MUST be the envelope. This spec owns:
  - `version.parts`: read the parts of a sealed version, each with the outputs its staged build listed for it,
    and the assembly-wide outputs apart (FR-054). Access `read`, class `none`, mode `sync`, no
    idempotency key, phase 3, no flag. Its annotations are read-only, idempotent, not destructive and not
    open-world. Its precondition is a sealed version. A prototype version, whose manifest lists no outputs per
    part, gives its parts with no outputs;
  - `version.seal`: seal the latest staged build and the authored record as a new version `vN` (FR-016),
    carrying forward that build's check results. Its preconditions are a completed staged build whose
    recorded record inputs match the record, the main line (FR-023) and no unresolved label collision
    (FR-024). Access `write`, class `seal`, mode `sync-or-job`, idempotency key field `idempotency_key`, typed
    by spec 004's key scalar, with spec 004's replay and conflict rules. The descriptor lands once, with its
    typed key, never before it. Before any work, the seal estimates its hashing from the staged build's
    manifest and the record's size, and by spec 011's FR-011 threshold answers in the call or starts its own
    job, never through `jobs.start`. The service lands in Phase 2 for the freeze, and the MCP tool in phase 3,
    with no flag. Its annotations set the read-only, destructive, idempotent and open-world hints all to
    false.

  (Source: spec 011, FR-001 to FR-017, FR-023 and FR-057; owner decision, 2026-11-28, the separate seal; the
  catalogue's `version.parts` entry. Also edit-loop design note, gain 5, for the key's field name, and
  plan-review C3 and C6.)
- **FR-051**: A tool that this spec owns MUST report to the chain each input file it read and each provider it
  called. A tool that seals MUST hash the bytes of every input (FR-009). (Source: spec 011, FR-051.)
- **FR-052**: Every refusal in this spec MUST be an envelope: `refused` with a reason and a next action, or
  `error` with named findings, the first actionable one first. None MAY be a raised error. (Source: spec 011;
  constitution V; RULE-08.)
- **FR-053**: This spec MUST NOT define validation, stage-check, audit, provenance, cache or telemetry steps of
  its own: they belong to spec 011's chain. The stage rules for sealing come from spec 001 through that
  chain's policy step. No requirement here MAY read the audit to decide anything. (Source: spec 011, FR-039,
  FR-046 and FR-057; spec 001, FR-043 and FR-046.)

**Added at analyze** (new numbers, so that FR-001 to FR-058 keep their meaning)

- **FR-059**: A sealed version MUST be identified by its version digest: the sha256 of the raw bytes of its
  `manifest.json`. A carried result's `version_manifest_sha256`, the label claim, the tool payloads, the frozen
  marker and `approval.manifest_sha256` MUST all use it. It is a different value from the build digest
  (FR-054), which hashes the staged build manifest in canonical JSON. (Source: plan-review C7; ledger 005-M4.)
- **FR-060**: A seal MUST check its policy before it writes anything: the main line (FR-023) and no unresolved
  label collision (FR-024). A refusal there MUST leave `sealed/`, staging, the managed files and any
  interrupted earlier seal unchanged. The seal MUST then complete any interrupted seal (below). It then needs a
  completed staged build whose build digest no label claim names. Without one, a call that completed an
  interrupted seal answers with that version and `version.recovered`, so a retry needs no new build, and any
  other call answers `version.no_staged_build`. It publishes in this order, each step atomic:
  1. its seal intent, `staging/<job-id>/seal.json`: the label, the version digest, the build digest, and the
     carried checks it chose, each by kind, subject and the sha256 of its staged manifest. Before it writes
     the intent, the seal MUST take the staged build's fence exclusively (FR-069) and hold it until its
     staging cleanup ends. The intent MUST be written to a temporary file, synced, renamed into place, and its
     folder synced, all before the commit point;
  2. the version folder, `sealed/versions/<V>/`, which is the commit point: before it, no reader sees the
     version; after it, the version stands and is immutable. Once the publishing rename succeeds, the
     version counts as published. `sealed/versions/` MUST then be synced; if that `fsync` fails, the seal
     still succeeds, with the warning `storage.durability_unconfirmed`, and recovery treats the visible
     version as committed;
  3. its label claim, which is derived from the version folder;
  4. each carried check that the intent lists, one bundle at a time;
  5. the managed files;
  6. the cleanup of staging (FR-058), then garbage collection (FR-068). Before the cleanup discards the
     intent, the claim and each carried bundle MUST be synced, with their folders. The cleanup removes the
     staged builds before the sealed one and those that a label claim names, always excluding the build that
     holds the current intent, and then removes that intent before its build. A staging cleanup failure MUST be the warning `storage.cleanup_failed`,
     reported apart from a collection failure, and MUST NOT fail the seal.

  A reader MAY use a version once its folder is published. A missing claim or carried check is not assessed
  until it lands, never pass. Before the commit point, a failure, a full disk or a cancellation MUST leave the
  version unpublished and hand the results back (FR-064). After it, the version MUST stay published,
  and the seal MUST NOT stop for a cancellation before step 5 ends. A failure after the commit point, a full disk
  included, MUST answer `version.seal_incomplete`, naming the version, which stands, and the steps left.

  Recovery MUST take each intent's fence without waiting. A held fence means the seal that wrote the intent
  is still running: recovery refuses with `version.seal_busy`, naming the label. A free fence means that
  seal is abandoned, since the lock ends with its process, so this holds without the state database. An
  abandoned intent is eligible for completion when its version folder and that folder's `manifest.json`
  exist. Before any replay, the sha256 of that published `manifest.json` MUST equal the version digest the
  intent records; otherwise recovery answers `version.check_conflict`, naming the version, and changes
  nothing. Completion MUST hash the version's files against its manifest and write the claim. For each listed
  check it MUST hash every file of the staged result against its staged manifest, and that manifest against
  the listed sha256; a match is carried, and anything else is `version.carry_lost`, not assessed. A check
  already at its target with the same bytes is accepted; with other bytes, recovery refuses with
  `version.check_conflict`, naming the path. Completion then restores the managed files and cleans up, with
  `version.recovered`. It MUST NOT judge carry-forward again and MUST NOT need the state database. An
  abandoned intent with no version published and its staged build still complete comes from a seal stopped
  before its commit point; it is removed with the hand-back. One with no version published and its build gone
  is cleaned up, and the seal answers `version.seal_incomplete`, whose next action is a new build. A version
  with no claim and no intent, because staging was deleted, gets its claim once its files match its manifest,
  and its missing checks stay not assessed until a check of the sealed version adds them (FR-067). (Source:
  plan-review C1; analyze check C1, T2 and S4; re-check of `214c601c`, lead rulings 1 to 3; constitution VI.)
- **FR-061**: Staged builds MUST be ordered by their completion time, then by job id, and that one order MUST
  serve the seal's choice of the latest build and its cleanup (FR-058). The seal MUST take the chosen build's
  staged check results in one atomic step. A result published before that step is judged for carry-forward. A
  result that would land after it MUST be refused with `staging.build_taken`, whose next action is a check of
  the sealed version (FR-067). A seal that is refused afterwards MUST hand the results back unchanged. The take
  and each result's admission MUST exclude each other through the staged build's fence (FR-069): the writer
  admits a result only while it holds that fence and finds `results/` by name under it, never through a
  folder handle it opened before. The seal judges only the results it listed while it held the fence for the
  take; a result that appears later isn't judged, and the cleanup removes it. (Source: plan-review C4; analyze
  check C4.)
- **FR-062**: The seal MUST hash the bytes it writes into the version as it writes them, and the manifest MUST
  list those hashes. An output whose bytes differ from the staged build manifest MUST refuse the seal with
  `version.build_changed` and a rebuild as next action. A staged check result MUST be carried only when
  benchhand's staged-result writer published it: the writer records each result it publishes in the
  `staged_results` table, and a result with no matching row is not carried, with the reason that its writer
  can't be confirmed. The trust boundary is the writer: the rule guards against a result that didn't come
  through it, such as a copy by hand, another tool's output or a stale folder. It doesn't guard against
  another process of the same user, which could write the table too. Holding the staged build's fence, the
  writer inserts the row first and then renames the result in, so a writer interrupted between the two leaves
  a row with no result, which credits nothing, and the seal's take never sees a result whose row is still to
  come. A lost table costs the checks a rerun, never a false credit. No audit entry is the source of that trust
  (FR-053). (Source: plan-review S2; analyze check S2; constitution V.)
- **FR-063**: Every storage read and write MUST start from one project anchor, the project folder reached once
  from the file-system root, one part at a time without following a link (links on the way are read and
  resolved by the walk itself), and MUST reach each allowed root from that anchor one part at a time without
  following a link. A link at `.benchhand/`, at a root, or at any part between the anchor and a root MUST be
  refused. Storage refuses to create or write below a folder that another local user could rename or replace:
  every folder from the file-system root down to the one written in must be owned by this user or by root, and
  must not be writable by group or others unless it has the sticky bit and the next folder down is owned by
  this user or root, and no folder may carry an access-control list that grants another user write access
  (lead ruling 2026-12-05, bhn-mol-9jv.11). A folder whose access-control list can't be checked, on a platform
  or file system where the query is unavailable or fails, MUST be refused as if it granted access. The refusal
  is `storage.ancestry_unprotected`, covers every create, write, replace, removal, rename, link and mode change
  (both folders of a rename or a link), and changes nothing (ADR-0025). The same rule covers every existing entry
  that storage reads as its own state, removes, renames, replaces, links or sets aside. Storage acquires the entry
  from its held folder without following a link and without opening anything other than a regular file or a
  folder. It checks the entry's type, owner, mode, access-control list, file system and mount instance against
  its folder on that handle before the act. The act then runs by name on the same held folder, after storage
  confirms that the name still gives the checked inode, or reads through the checked handle. An entry counts as
  absent only when its folder chain passed and the lookup gave `ENOENT`, and only such an absence decides a write
  or a recovery. A refusal is never taken as damage. Every operation that changes more than one entry checks all
  of them first. On macOS, storage refuses to open a file below a folder another user could change; on Linux
  without `/proc`, it refuses the same open with its own text, naming the missing `/proc`. Before SQLite opens the
  database, the state folder passes the entry check as a folder (owned; no group or other write; no access-control
  grant of write, nor of any access for the state subfolder; same mount) and the database passes the leaf check.
  SQLite's own later opens, truncations and unlinks of its sidecars then happen inside a folder only this user can
  change. A folder storage makes in the project
  is 0755 before the umask, so a umask of 002 doesn't make storage refuse its own folders; a project folder
  checked out 0775 under a umask of 002 is refused, with "remove group and other write from the project folder
  and its parents" in the message, because group membership can't be established. These checks protect the
  project from other users and from a process that crashes or stops part-way; a process running as the same user
  counts as the user, and a change it makes to the project folder while benchhand runs is outside this guarantee.
  The allowed roots, with their access, are:
  - `design/`: read, where the storage setup writes only `design/product.yaml` (FR-066), and spec 001's flow
    write boundary writes its effect targets, `product.yaml`, `policy.yaml` and `decisions/`, by the swap
    of FR-070;
  - `.benchhand/sealed/`, `.benchhand/staging/` and `.benchhand/objects/`: read and write;
  - `.benchhand/flow/`: read and write, for spec 001 only: `commits/<DR-NNN>/` and the lock file `.lock`
    (FR-070);
  - `.benchhand/jobs/`: read and write, for spec 004 only: the per-job fence files `<job-id>.fence`, each an
    `fcntl.flock` fence on an existing regular file under FR-069's rules. Like `flow/`, it stays out of git,
    because the managed `.gitignore` never un-ignores it, and garbage collection neither reads it as a root
    nor removes anything under it (spec 004, commit `6ff18a37`);
  - `.benchhand/logs/`: the folder and the storage log files (FR-065);
  - `.benchhand/.gitignore` and `.benchhand/.gitattributes`: the two managed files (FR-026);
  - `.benchhand/` itself: only to create the folders above;
  - `hw/`: read, with the `record-migration` flag on.

  `.benchhand/rules/`, `.benchhand/work/` and `releases/` belong to the specs that produce them, which use
  the same walk. Two roots lie outside the project anchor, each with its own anchor. The git metadata of
  FR-023 is read only, from the `.git` entry and from the supported `gitdir:` target. The other is the
  state subfolder of FR-042. The database is the one storage file that is not opened through a folder
  handle, because stdlib `sqlite3` takes a path. Its boundary MUST be the one that can be enforced:
  - before the open, the walk from the anchor, with folder handles, finds the database's folder (`.benchhand/`
    or the state subfolder) a real folder and `state.sqlite` a regular file, neither a link, by
    `fstatat(AT_SYMLINK_NOFOLLOW)`, creating the file through the folder handle with `O_EXCL` when it is
    absent, and records the device and inode of both;
  - the service opens the database by that folder's anchored absolute path, then `os.stat`s the path again
    and checks that `PRAGMA database_list` names the same path. A changed device or inode of the folder or
    the file, or another path, MUST refuse with `storage.path_refused` and close the database;
  - before the open, each of `state.sqlite-wal`, `state.sqlite-shm` and `state.sqlite-journal` that exists
    MUST pass `fstatat(AT_SYMLINK_NOFOLLOW)` relative to the anchored folder handle; one that is a link or
    isn't a regular file MUST refuse with `storage.state_unsafe`, naming it, and the database isn't opened;
  - SQLite opens the `-wal`, `-shm` and `-journal` sidecars itself, by path, inside that checked folder; they
    and `state.sqlite` are the only names allowed there.

  What remains is a swap made by another process of the same user, or by root, between the second check and
  SQLite's own later opens; no other local user can make it, because every folder on the database's path is
  protected. This spec doesn't guard against this user's own processes. A manifest key or path MUST be
  relative, with no `..`, no empty part and no absolute part.
  Each part MUST be opened from its parent folder's handle without following a link, and only regular files
  and folders MUST be accepted, so that a path replaced during the work can't move a read, write, link or
  removal outside its root. A path that breaks the rule MUST give a named finding, never an exception. This
  applies to snapshot, publish, verification, staging, collection, setup, the managed files, logs, the git
  read, the state folder and legacy reads. (Source: plan-review S1; analyze check S1; CWE-22, CWE-59, CWE-367.)
- **FR-064**: Every manifest parse and tree walk MUST have a budget for bytes, entries and depth, and a
  breach MUST give a named finding without reading further. A full disk or a cancellation during a publish, a
  `put`, or a seal before its commit point MUST leave the target unpublished, MUST NOT remove a live or cited
  artifact, and MUST give a named refusal. After a seal's commit point, FR-060 applies. The seal's result MUST
  report the bytes that staging still holds. (Source: plan-review S4; analyze check S4; CWE-400, CWE-703.) Each number here is a default, held in spec 009's limit registry with its ceiling, the non-tunable maximum. The user's file and `--limit` may raise a value up to its ceiling, and a project's file may lower it and raise only an entry marked `project_may_raise` (009 FR-071, FR-072, FR-074; ADR-0024). Research R18 lists the entries.
- **FR-065**: The state subfolder, its `project` file and the database MUST be private to the user: folders
  mode 0700 and files 0600, and so MUST `.benchhand/logs/` when this spec creates it. Storage MUST make each of
  these folders with mode 0700, open it without following links, check that the descriptor's inode and owner
  match the folder it made, and then set its exact mode through that descriptor, whatever the umask; it MUST
  NEVER read or change the process umask. On an identity mismatch it MUST close the descriptor and refuse. If the
  mode can't be set, it MUST refuse, and it MUST remove only an assembly folder it just made and verified; it MUST
  NEVER remove a folder it didn't make, and a finding MUST say when a folder was left.
  An existing state file or state folder that another user owns MUST be refused. A state file (the database, its
  sidecars, the reset intent, and a state subfolder's `project` file) that group or others may read or write, or
  that carries an access-control list entry granting another user or a group any access, MUST be refused. The
  state subfolder outside the project MUST be mode 0700 and carry no such entry. The in-project state folder
  `.benchhand/` MUST be refused when group or others may write it, or when an access-control list entry grants
  another user or a group write access; group and other read and search are allowed there, and the 0700 mode
  applies to the state subfolder only. A refused entry is never read, opened by SQLite or changed: storage MUST
  NOT narrow its mode or strip its access-control list. The finding MUST give the fix for its location: in the
  project, the state files to remove from `.benchhand/` (never `.benchhand/` itself), or the change to make to
  `.benchhand/`; outside it, removing the state subfolder, which benchhand rebuilds. A reset MUST persist its
  intent before its first deletion, and an interrupted reset MUST be completed, never reopened.
  A storage finding MUST
  name a host path relative to the project, or with `~` for the home folder through spec 008's `host_path`. It
  MUST escape control characters in a path or label, and MUST carry no credential-bearing value, such as a
  remote URL with a token. This spec's log writer MUST create each log file mode 0600, whatever the umask, and
  MUST write each line by the same rules as a finding. Storage logs and spec 004's job files under
  `logs/jobs/` use it. The audit's own rules stay spec 011's. (Source: plan-review S5; analyze check S5;
  constitution X; spec 008, `host_path`.)
- **FR-066**: A storage setup operation MUST record the current branch as `storage.main_line` in
  `design/product.yaml` when none is recorded, never overwriting one, and MUST restore the two managed files,
  reporting what it did. It is a library entry point in Phase 2, which the Phase 2 review gate uses. Spec
  009's `benchhand setup` calls it in phase 3. (Source: lead decision 003-Q2; plan-review C5; spec 009,
  FR-039.)
- **FR-067**: A check of a version that is already sealed MUST publish its own version-bound bundle under
  `sealed/<kind>/<V>/<S>/`, by the bundle rules of FR-008, and is class `none`. When a bundle already stands
  at that path, the check is refused and the sealed bundle stands. (Source: plan M2; ledger 003-M2; spec 001,
  FR-044.)
- **FR-068**: This spec MUST invoke its own garbage collection: the seal runs it after its cleanup, and a
  library entry point runs it on request. A collection failure MUST be reported in the seal's result and MUST
  NOT fail the seal. Spec 004's job-service start removes stale staging folders and doesn't run collection,
  and no project open runs it either: the seal is its one automatic caller. (Source: plan M5; ledger 003-M5;
  spec 004, FR-033 to FR-038.)
- **FR-069**: A fence MUST be an advisory lock on an open handle of a folder that already exists, held across
  one short step and released by its holder or by its process's exit. It is not a lock file and not a run
  guard: the lease stays the run guard and names its holder (FR-045, FR-049). The fences are:
  - the object store, `objects/`: shared by a writer from its first `put` to the removal of its pins, and
    exclusive for a collection's scan and removals (FR-035);
  - a staged build, `staging/<job-id>/`. It is shared by the staged-result writer for each admission. It is
    exclusive for the seal's take (FR-061) and for a seal from its intent until its staging cleanup ends.
    Recovery takes it exclusively without waiting, to tell a live seal from an abandoned one (FR-060), and so
    does spec 004's start while it checks a stale folder and renames it to `.removing-<job-id>/` (spec 004,
    FR-052). It is also exclusive for the build's final renew and its `build.json` write, and for a takeover
    of its `build:` lease (FR-047);
  - `sealed/versions/`: exclusive for a seal's final renew and publish, and for a takeover of a `seal:`
    lease (FR-047).

  A collection that can't take its fence at once removes nothing and says so. Any other step waits a bounded
  time for its fence, then refuses with `storage.fence_busy`, naming the fence. Where the file system doesn't
  support the lock, the step MUST be refused with `storage.fence_unsupported`, and MUST NOT run unfenced.
  The same lock MAY be taken on a regular file that already exists, opened through FR-063's walk: spec 001's
  `.benchhand/flow/.lock` is such a fence (FR-070). (Source: analyze check C4, S2, S3 and S8; spec 001,
  FR-061.)
- **FR-070**: `.benchhand/flow/` MUST belong to spec 001: its commits `commits/<DR-NNN>/`, published by the
  no-replace primitive (FR-008), and `.lock`, an `fcntl.flock` fence (FR-069) that the storage layout creates
  once and never removes. The folder MUST stay out of git: the managed `.gitignore` never un-ignores it
  (FR-027). Garbage collection MUST NOT read it as a root or remove anything under it, and it lies outside
  `staging/`, so spec 004's start-time cleanup never judges it. Spec 001 swaps a flow effect target under
  `design/` by renaming it aside to `<target>.flow-prev-<DR-NNN>` and putting the new bytes in place by the
  no-replace primitive; the swap touches no staging folder, staged result or `staged_results` row, so FR-061
  and FR-062 don't apply to it. The record walk of a build's input hash and of a seal's snapshot MUST refuse a
  leftover `*.flow-prev-*` file under `design/` with `version.flow_unsettled`, naming it, with a flow call,
  which settles it, as next action, so a set-aside file is never hashed or sealed as record.
  (Source: spec 001, FR-061, commit `a55a49a0`; lead steer, 2026-11-28.)

### Key Entities

- **Authored record**: everything a person or the agent writes and the user reviews, in `design/`, as text in
  git. It includes each part's `rev` and user-supplied sources such as supplier STEP files.
- **Machine data**: everything under `.benchhand/`, which nobody edits by hand.
- **Version (`vN`)**: a sealed snapshot of the whole authored record and its build outputs, sealed on the main
  line. Its label is unique.
- **Revision (`rev`)**: a part's authored revision, in `design/`.
- **Release (`<REV>`)**: one frozen version packaged under `releases/<REV>/`. Its manifest names the version.
- **Sealed bundle**: an immutable folder under `.benchhand/sealed/<kind>/` with a manifest. Versions, check
  results, analyses, motion runs, drawings, renders, captures, concepts and docsets are bundles.
- **Manifest**: a bundle's map from each file to its sha256, with the bundle's own project-relative path.
- **Object**: one binary file's bytes under `.benchhand/objects/sha256/`, named by its sha256.
- **Storage choice**: the project's setting for the sealed binaries: ignored, git LFS or plain git. It is
  recorded in `design/`, and ignored is the default.
- **Managed files**: `.benchhand/.gitignore` and `.benchhand/.gitattributes`.
- **State database**: `.benchhand/state.sqlite`, or the project's subfolder under `BENCHHAND_STATE_DIR`. It
  holds only derivable or disposable tables, and no audit.
- **Lease**: a row that says which process holds which build or seal, with its heartbeat and the token of the
  acquisition that took it.
- **Staging folder**: the folder where a build assembles its outputs, named by the id of the job that makes
  it. Incomplete while the build runs.
- **Staged build**: a completed staging folder with its manifest. The build digest identifies it, and it has
  no version label. Checks bind to it, and a seal removes it.
- **Build digest**: the sha256 of a staged build's manifest in canonical JSON.
- **Version digest**: the sha256 of the raw bytes of a version's `manifest.json`, which every binding to a
  sealed version uses (FR-059).
- **Label claim**: a file beside a version folder that names the label, the version digest and the build
  digest, so that a merge keeps both claims of one label.
- **Seal intent**: a file in a staged build's folder, written before the seal's commit point, that names the
  label, the version digest, the build digest and the checks the seal will carry, so recovery completes the
  seal without the database (FR-060).
- **Fence**: an advisory lock on an existing folder, held for one short step, that keeps two steps apart
  without a lock file (FR-069).
- **Pin**: an extra hard link that holds an object from its `put` until a durable manifest names it.
- **Staged check result**: a check's result on a staged build, kept in staging until a seal carries it into
  the version's sealed bundles.
- **Work unit folder**: `.benchhand/work/<unit>/`, a parallel work unit's scratch copy of the record, with its
  reserved record-ID block.
- **Main line**: the git branch recorded at setup, on which versions are sealed. A project outside git is
  always on it.
- **Audit log**: spec 011's log files of tool calls, under `.benchhand/logs/`. They are disposable and never
  an input to a decision.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: On the lamp-arm fixture after 3 builds, 3 check runs and 1 seal, `design/` gains 0 files, and a
  listing of `design/` is the same size as before the runs.
- **SC-002**: On a fresh clone with the default storage choice, 100% of sealed versions verify their text,
  and 100% of absent binaries are reported as not assessed, with 0 reported as pass.
- **SC-003**: Across setup and 10 seals, the user's top-level `.gitignore` changes by 0 bytes. With the
  default storage choice, git offers 0 files under `.benchhand/` other than the sealed text, the files of each
  version's record snapshot and the two managed files, and a fresh clone verifies 100% of record snapshot
  files, a supplier STEP included.
- **SC-004**: For every pattern of the junk rule set, a planted file enters 0 snapshots. A junk file written
  into a sealed folder afterwards stales 0 versions.
- **SC-005**: N sealed versions that share a byte-identical binary hold 1 copy of it in the object store.
- **SC-006**: After the state database is deleted at any point of a session, 0 sealed versions, decisions or
  logs are lost, and the next tool call succeeds.
- **SC-007**: In 20 runs that kill a build while it stages, the killed build leaves no `build.json` every
  time, the latest version is unchanged, and the next garbage collection, run through spec 003's own entry
  point, runs with the leftover folder present and is never blocked. Spec 004's job-service start removes the
  folder separately.
- **SC-008**: In 20 runs of two seals started at once on one project, exactly one publishes each label, and 0
  versions are overwritten or corrupt.
- **SC-009**: After a merge that brings two different seals of one label, validation reports the collision
  every time, and 0 versions are overwritten.
- **SC-010**: A garbage collection run with the object index deleted removes 0 objects that a sealed manifest
  names.
- **SC-011**: When the agent seals after N checks of the latest staged build, all N are sealed byte for byte,
  0 checks are rerun, and 0 checks of another build are carried.
- **SC-012**: After a successful seal, 0 staged builds at or before the sealed one in the order of FR-061
  remain, and every staged build after it remains.
- **SC-013**: For each publish boundary of FR-060, a seal killed there leaves 0 partial version folders, and the
  next seal completes it in 100% of 20 runs, with the state database present and with it deleted.

## Assumptions

- **The record folder.** Until bead `bhn-aef` lands, the code writes `hw/`. The rename comes first, before the
  first version is sealed in the new layout.
- **Phases.** Phase 2 builds the zones, the rename, version snapshots, the object store, the managed ignores,
  the state database with its Phase 2 tables (FR-043), and the leases. Phase 3 builds the two MCP tools. Phase
  4 builds the docsets, release packaging, borrowing and the STEP timestamp fix. `work_units` lands with the
  scratch workspaces, whose phase is open.
- **Junk rule set.** benchhand ships one fixed set of junk rules for every project. A project can't
  add its own ignore patterns for the record, because nothing in `design/` is ignored.
- **Hard links.** A hard link needs the object store and the sealed folder on one file system. Both sit inside
  the project, so this holds except on unusual mounts, where FR-033's copy applies.
- **Lease timing.** A heartbeat interval of seconds and an expiry of a few intervals is enough. A seal is
  short next to a build, and FR-048 keeps the history correct even when a lease is lost.
- **Carry forward, not rerun.** The seal carries a staged check forward and never reruns it (FR-056):
  - the check is bound by digest to the exact bytes the version seals, and the seal verifies its other inputs
    against the snapshot. A rerun on the same bytes and code would give the same result and cost only time;
  - checks take seconds to minutes (FEA, sweeps), and the seal is a stage-checked step that the user waits
    on;
  - running checks belongs to the check tools and check orchestration, which run at any stage. A seal that
    ran checks would duplicate them;
  - a check the seal can't carry is missing from the version, so the evidence assessment reports it as not
    assessed, never as pass (RULE-34).

  A carried check keeps the checker code it ran with, and its provenance stamp names that code. Whether a
  changed checker makes it stale is the evidence assessment's call (spec 007).
- **Staged builds between seals.** Every completed staged build stays until the next seal. A project seals
  often enough that this costs disk only. The objects are shared, so most of that cost is text.
- **A seal is checked against the stage.** `version.seal` has class `seal`. Spec 011's policy step applies
  spec 001's stage check to it (spec 001, FR-043 and FR-046). This spec doesn't decide at which stages sealing
  is allowed.
- **Trust in a staged result.** FR-062's `staged_results` row shows that benchhand's writer published a
  result. It is not tamper-proof against a person with shell access to the project and the state folder, and
  benchhand is built for one person for now. It stops a result that was only dropped into staging from being
  credited.
- **The main line.** Setup records the current branch as the main line. Renaming or deleting that branch
  makes every seal refuse until setup records a branch again.
- **The state folder of a moved project.** With `BENCHHAND_STATE_DIR` set, a project that moves gets a new
  subfolder, because its path hash changes. The old subfolder is orphaned, which costs time only.
- **The storage choice.** Changing the setting changes the managed files at the next seal. It doesn't rewrite
  git history.
- **STEP headers.** Until Phase 4 fixes the STEP `FILE_NAME` timestamp in kernel export, a rebuilt STEP is a
  new object. Verification compares sealed bytes, so it is unaffected.
- **Measurements.** The storage study measured on one Apple M4 Pro with APFS. STEP byte equality across
  platforms, WAL on container bind mounts and the Linux timings weren't measured, so no success criterion
  depends on them.

Other specs own these, and this spec depends on them:

- **Spec 001, flow engine and gate policy**: the frozen marker, the freeze approval (its FR-047 and FR-048)
  and the stage check of seal and release tools. This spec supplies the sealed version, the comparison with
  the freeze and the presence check of FR-037, and the reader of the frozen marker, `Records.Product`'s
  `frozen` (ledger 003-M1). It also supplies the `.benchhand/flow/` root, the no-replace primitive and the
  fence that spec 001's flow write boundary uses (FR-008, FR-063, FR-069, FR-070).
- **Spec 004, jobs**: the job id that names a staging folder, and the removal of stale staging folders when
  the job service starts (its FR-033 to FR-038). That removal MUST spare a staged build marked complete
  (FR-022), whose job has ended by design, and doesn't run collection (FR-068). Also the shape of the `jobs`
  table, the idempotency key scalar, the `interrupted` answer and the result file that the journal names (its
  FR-032). This spec supplies the database file, its location override, its WAL mode, its schema versioning,
  its delete-and-rebuild rule, its table registry, `logs/` and the staging folders (spec 004, FR-010).
- **Spec 011, tool contract and middleware**: the tool descriptors of FR-050, the chain's validation,
  policy, audit, provenance, cache and telemetry steps, the argument budget, and the result finaliser that ends
  a seal run as a job. This spec supplies `logs/`, where the audit lives, and keeps it out of git and out of the
  state database.
- **Spec 005, record model extensions**: the retirement of the boolean `storage_results_in_git` in favour of
  the three-value storage choice (plan M4). A part's `rev` already exists (`contracts/record/part.tsp:19`).
- **Spec 007, record validation and evidence**: the evidence assessment and the validation findings, how the
  ledger cites a carried check (FR-057), and whether a gate before the seal reads staged check results. This
  spec supplies the sealed paths that the reader accepts (FR-012) and the collision finding (FR-024).

Out of scope:

- Release packaging and its refusal checks, the docset producer, borrowing library parts, and the fact,
  render, search and preview tables: Phase 4 and Phase 5, each with its capability.
- Which component moves a provider's verified artifacts into the object store (the catalogue's open question
  `artifact-placement`).
- A per-user object store shared across projects, which the owner didn't adopt.
- The scratch workspace service itself: copying, building, delivering and merging a unit (capability
  `scratch-workspaces`, IR-016, IR-017, IR-026, IR-027, IR-190).
- The record migration from `hw/` to `design/` of a prototype project's authored files. Migrate is deprecated
  (owner answer 003-Q4); a future apply copies `hw/` to `design/` and leaves `hw/` untouched (spec 46).
- The warning before a user commits supplier files whose terms forbid redistribution (bead `bhn-1fn`, Phase 4
  supplier STEP import, RULE-41).

## Current state

On `main` at `bb817137`:

- **Record folder.** The record service reads and writes `hw/`
  (`packages/benchhand-core/src/benchhand_core/record/documents.py:28`).
- **Junk.** A fixed rule set of OS and tool junk that no record service reads, rewrites or counts
  (`packages/benchhand-core/src/benchhand_core/record/ignore.py:16-28`).
- **Sealed bundles.** The evidence reader verifies a sealed bundle against its manifest's sha256 map and
  refuses a symbolic link on the way. It accepts a bundle only under `hw/`
  (`packages/benchhand-core/src/benchhand_core/record/evidence/reader.py:150`).
- **Acceptance digest.** It maps `hw/<path>` to sha256
  (`packages/benchhand-core/src/benchhand_core/record/evidence/digest.py:9`).
- **Bundle manifest contract.** Provisional, with only the keys the evidence service reads. Phase 2 versioning
  owns its extension (`contracts/record/bundle-manifest.tsp:13`).
- **Jobs.** One JSON run record per job under `.benchhand/runs/`, guarded by a lock file
  (`packages/benchhand-core/src/benchhand_core/jobs/store.py:41`). Spec 004 replaces it.
- **Migrate.** Backups go to `.benchhand/migrate-backups/`. An owner file created exclusively keeps a second
  migration out, and a lock file under `hw/` names the backup to resume or undo
  (`packages/benchhand-core/src/benchhand_core/record/migrate/recovery.py:14-18`).
- **Flag.** `record-migration` is off by default (`packages/benchhand/src/benchhand/flags.yaml:11`).
- **Not built.** The `design/` rename, staged builds, `version.seal`, `.benchhand/sealed/`, the object store,
  the managed files, the state database, the leases, the staging collection, the main-line check and the
  collision finding. The catalogue has no `version.seal` entry yet.
