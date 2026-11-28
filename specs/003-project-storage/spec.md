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
2. **Given** a sealed version, **When** the record and the rules change and the version is verified,
   **Then** it verifies against its own sealed bytes, and the successor change validates under the
   current rules.
3. **Given** a `.DS_Store` file in the record, **When** the record is sealed, **Then** the snapshot leaves it
   out. **Given** a `.DS_Store` file written into a sealed folder afterwards, **When** the version is
   verified, **Then** it still verifies.
4. **Given** a sealed file whose bytes changed, **When** the version is verified, **Then** verification
   names the file as changed.
5. **Given** a record file edited after the build or while the seal runs, **When** the seal would publish,
   **Then** it is refused. The refusal names each changed path and the record root, and its next action is a
   rebuild.
6. **Given** a successful seal, **When** it ends, **Then** the sealed staged build and every older one are
   gone. Every object that the version cites is still in the object store.
7. **Given** a project with no freeze, **When** the agent compares the record with the freeze, **Then** the
   result says that no freeze exists, and reports no drift against the latest build.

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
   sealed, **Then** git offers only the sealed text and the two managed files under `.benchhand/`.
2. **Given** a hand-written top-level `.gitignore`, **When** setup and every seal run, **Then** it stays
   byte-identical.
3. **Given** the default storage choice, **When** the project is cloned, **Then** every version's text
   verifies, and each binary whose bytes are absent is reported as not assessed.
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
3. **Given** a build killed while staging its version, **When** the job service starts again, **Then** the
   staging folder is removed, the latest version is unchanged, and garbage collection runs.
4. **Given** a staging folder of a job that is still running, **When** another start collects leftovers,
   **Then** that folder is kept.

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
  next start collects the staging folder.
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

## Requirements *(mandatory)*

### Functional Requirements

**The three zones**

- **FR-001**: The authored record MUST live in `design/`: the product, requirements, interfaces, assembly,
  policy, the ledgers, `parts/<PN>/` with each part's `rev`, manufacturing, decisions, the document templates
  and the human notes. benchhand MUST NOT write generated output into `design/`. (Source: ADR-0023 Decision 1;
  constitution VI.)
- **FR-002**: No benchhand code path MAY write under `hw/`. With the `record-migration` flag on, a prototype
  record under `hw/` MUST still be read. (Source: ADR-0023 Consequences; bead `bhn-aef`.)
- **FR-003**: benchhand MUST write machine data only under `.benchhand/`, to these places: `sealed/<kind>/`,
  `objects/sha256/`, the state database, a staging area outside `sealed/`, `work/<unit>/`, `logs/`,
  `migrate-backups/` and the two managed files. (Source: ADR-0023 Decision 1; owner decision, 2026-11-28,
  the separate seal.)
- **FR-004**: A release MUST go to `releases/<REV>/` at the project root, sealed by its `manifest.json`, which
  names its source version `vN`. Release packaging itself is built in Phase 4. (Source: ADR-0023 Decisions 1
  and 2; design plan, Steps, Phase 4.)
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
  publishing MUST NOT overwrite an existing bundle. (Source: constitution VI, "A sealed version MUST be
  immutable".)
- **FR-009**: Sealing, verifying, freezing and releasing MUST hash the bytes on disk. They MUST NOT trust a
  file's size, modification time or inode to stand for its content. (Source: ADR-0023 Decision 5, the
  fingerprint memo; IR-191.)
- **FR-010**: Verification MUST report each listed file that is missing or changed, each unlisted file that
  is not junk, and a symbolic link on the way to the bundle. Each one MUST be a named finding. (Source: IR-012;
  current behaviour in `packages/benchhand-core/src/benchhand_core/record/evidence/reader.py:147-158`.)
- **FR-011**: When the storage choice keeps a listed binary's bytes out of the clone, verification MUST report
  that entry as not assessed, never as pass, and MUST still verify the bundle's text. (Source: ADR-0023
  Consequences, "A clone without the binaries"; RULE-34.)

**Evidence paths**

- **FR-012**: The evidence reader MUST accept sealed bundles under `.benchhand/sealed/`. It MUST treat a cited
  path anywhere else under `.benchhand/` as scratch, and MUST NOT credit it as sealed evidence. (Source:
  ADR-0023 Consequences.)
- **FR-013**: The acceptance digest MUST name each cited artifact by its project-relative path. A digest in
  the prototype's sealed history, with `hw/` paths, MUST still verify. (Source: ADR-0023 Context, "A sealed
  path is part of the seal", and Decision 10.)
- **FR-014**: A docset MUST be sealed under `.benchhand/sealed/docsets/<V>/<S>/`. Its manifest, recipe,
  UNKNOWN list and input JSON MUST be sealed text, and its PDFs and PNGs MUST go to the object store. A docset
  MUST stay outside the acceptance digest. The docset producer is built in Phase 4. (Source: ADR-0023
  Decision 9; CAD-libraries decision D-37.)

**Version snapshots**

- **FR-015**: `version.seal` MUST capture the whole authored record and the latest staged build's outputs
  under `.benchhand/sealed/versions/<V>/`, with its binaries in the object store. The version's manifest MUST
  name the digest of the staged build it sealed. A build MUST NOT write under `.benchhand/sealed/`. (Source:
  owner decision, 2026-11-28, the separate seal; ADR-0023 Decision 2; capability `version-snapshots`.)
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
- **FR-022**: A build MUST assemble its outputs in a staging folder named by its job id. While the folder is
  incomplete, the job service removes it when its job has ended (spec 004, FR-033 to FR-038). A completed
  staged build MUST be marked complete. It is not a stale staging folder, and it stays until a seal removes
  it (FR-058). A leftover staging folder MUST NOT block garbage collection. (Source: owner decision, clarify
  2026-11-28; IR-202; edit-loop design note, gain 5; beads `bhn-l9w` and `bhn-98o`.)

**Staged builds and the seal**

- **FR-054**: A completed staged build MUST have a manifest that maps each record input it read and each
  output it wrote to its sha256. Its identity MUST be its build digest: the sha256 of that manifest in RFC 8785
  canonical JSON. A staged build has no version label. (Source: owner decision, 2026-11-28, "checks before a
  seal cite the staged build"; design plan §5, the JCS rule.)
- **FR-055**: A check of a staged build MUST record the build digest it ran against and the sha256 of each
  other input it read. It MUST name artifacts by sha256, never by a staging path, and MUST write its result to
  staging beside the build, outside `sealed/`. Until a seal carries it, a staged check result is scratch for
  the evidence reader (FR-012). (Source: owner decision, 2026-11-28; ADR-0023 Context, "A sealed path is part
  of the seal".)
- **FR-056**: The seal MUST carry forward each staged check result that meets three conditions, and MUST NOT
  rerun any check. The conditions: its build digest is the sealed build's, its staged manifest verifies, and
  each input it recorded matches the snapshot's bytes. Each carried result MUST be sealed byte for byte under
  `.benchhand/sealed/<kind>/<V>/<S>/`, with a manifest that names its sealed path and the build digest.
  (Source: owner decision, 2026-11-28; the reasons are in the Assumptions.)
- **FR-057**: The seal's result MUST list each carried check with its staged identity and its sealed path. It
  MUST also list each staged check it didn't carry, with its reason: another build, a changed input, or a
  manifest that doesn't verify. Spec 007 decides how the ledger cites a carried check. (Source: constitution
  V, RULE-05.)
- **FR-058**: After the version publishes, the seal MUST remove the staged build it sealed and every staged
  build that completed before it, with their staged check results. It MUST keep a staged build that completed
  after it, and the staging folder of a running job. A refused or failed seal MUST leave staging unchanged.
  Objects that the version cites stay in the object store (FR-035). (Source: owner decision, 2026-11-28.)

**The main line and merges**

- **FR-023**: A version MUST be sealed only on the project's main line: the git branch recorded at setup. A
  project outside git MUST always count as on the main line. A seal on any other branch MUST be refused with
  a reason that names the recorded branch. (Source: owner decision, clarify 2026-11-28; ADR-0023 Decision 11;
  constitution VI.)
- **FR-024**: When a merge brings two different seals of one label, validation MUST report the collision and
  name both seals. The next seal and the next freeze MUST be refused until the collision is resolved.
  (Source: ADR-0023 Decision 11 and Consequences.)
- **FR-025**: A work unit MUST build in `.benchhand/work/<unit>/` and MUST NOT seal a version. Its folder MUST
  record its reserved record-ID block. This applies when the scratch workspaces are built, in a phase still
  open. (Source: ADR-0023 Decision 11 and Consequences; RULE-37; capability `scratch-workspaces`.)

**Managed ignores**

- **FR-026**: benchhand MUST write and keep `.benchhand/.gitignore` and `.benchhand/.gitattributes`, and MUST
  write no other git ignore or attributes file. The user's top-level `.gitignore` MUST stay byte-identical.
  (Source: ADR-0023 Decision 3; IR-012.)
- **FR-027**: The managed `.gitignore` MUST ignore everything under `.benchhand/` by default, so a new
  machine-local file needs no new rule. It MUST un-ignore the sealed text: `*.json`, `*.yaml`, `*.csv` and
  `*.md` under `sealed/`. (Source: ADR-0023 Decisions 3 and 4.)
- **FR-028**: The sealed binaries MUST follow the project's storage choice: ignored, git LFS, or plain git.
  Ignored MUST be the default. The choice MUST be recorded as a project setting in `design/`, so that a clone
  knows which bytes to expect absent. The setting's shape MUST have one source in `contracts/`. (Source: owner
  decision, clarify 2026-11-28; ADR-0023 Decision 4; ADR-0017.)
- **FR-029**: The managed `.gitattributes` MUST mark the sealed folders `linguist-generated -diff`. Under the
  git LFS choice, it MUST also route the sealed binaries to LFS. (Source: ADR-0023 Decisions 3 and 4.)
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
- **FR-034**: An object MUST be complete, and its bytes MUST match its name, before any bundle names it.
  (Source: constitution VI.)
- **FR-035**: Garbage collection MUST NOT remove an object that a sealed manifest, a staged build, a staging
  folder of a running job or a borrowed part names. It MUST work from the manifests, not from the object index
  alone. (Source: ADR-0023 Decision 5, `objects_index` is derivable; IR-202.)
- **FR-036**: The object store MUST belong to one project and sit inside it, so that copying the project
  folder copies every object. (Source: ADR-0023 Decision 8.)
- **FR-037**: A freeze or a release MUST be refused while a cited artifact's bytes are absent, and the refusal
  MUST name each absent artifact. (Source: ADR-0023 Consequences; IR-012.)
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
- **FR-042**: `BENCHHAND_STATE_DIR` MUST move the database out of the project. The directory MUST hold one
  subfolder per project, named by a hash of the project's absolute path, with a file in it that records that
  path. With the variable set, benchhand MUST write no database inside the project. It MUST NOT read a
  subfolder whose recorded path differs from the project's path, so two projects that share the directory
  never read each other's state. (Source: owner decision, clarify 2026-11-28; ADR-0023 Decision 5 and
  Consequences.)
- **FR-043**: Phase 2 MUST build the database with the `jobs`, `objects_index` and `leases` tables. Spec 004
  owns the shape and lifecycle of `jobs`. Its journal holds the path of each finished job's result file, and
  the result stays the file the job wrote. The database MUST hold no audit table. Each later table lands
  with the capability that fills it. (Source: owner decision, clarify 2026-11-28; spec 004, FR-010 and
  FR-032; spec 011, FR-045; ADR-0023 Consequences.)
- **FR-044**: Logs MUST stay files under `.benchhand/logs/` that can be read with `tail` while they are
  written. The audit entries of spec 011 MUST be log files there. The managed ignores MUST keep them out of
  git, and deleting them MUST cost only their history. (Source: ADR-0023 Decisions 6 and 7; spec 011, FR-045
  and FR-047.)

**Run leases**

- **FR-045**: A process that builds, seals or migrates MUST hold a lease in the `leases` table. A build holds
  it on its staged build, a seal on the label it will publish, and a migration on the record. The
  lease MUST name its process identity, and the process MUST renew its heartbeat while it works. (Source:
  ADR-0023 Decision 5; owner decision, clarify 2026-11-28.)
- **FR-046**: A request for a lease that another live process holds MUST be refused. The refusal MUST name the
  holder and its start time, with a next action. (Source: ADR-0023 Decision 5; constitution V.)
- **FR-047**: A lease whose holder's process is gone, or whose heartbeat has expired, MUST count as stale. A
  new request MUST take it over and report the takeover. (Source: ADR-0023 Decision 5.)
- **FR-048**: Losing the `leases` table MUST NOT allow a duplicate or corrupt version: FR-008 and FR-016 MUST
  hold without it. (Source: ADR-0023 Decision 5, the disposable rule.)
- **FR-049**: Builds, seals and migrations MUST NOT use lock files or PID files as their run guard. A lease
  MUST replace the migrate owner file. The migrate recovery lock, which names the backup to resume or undo,
  MUST stay a file and MUST move to `.benchhand/migrate-backups/`. (Source: owner decision, clarify
  2026-11-28; ADR-0023 Decision 5.)

**Tools**

- **FR-050**: Each tool this spec owns MUST be declared by a spec 011 tool descriptor, with its input and
  payload contracts in TypeSpec under `contracts/`. Its result MUST be the envelope. This spec owns:
  - `version.parts`: read the parts of a sealed version. Access `read`, class `none`, mode `sync`, no
    idempotency key, phase 3, no flag. Its annotations are read-only, idempotent, not destructive and not
    open-world. Its precondition is a sealed version;
  - `version.seal`: seal the latest staged build and the authored record as a new version `vN` (FR-016),
    carrying forward that build's check results. Its preconditions are a completed staged build whose
    recorded record inputs match the record, the main line (FR-023) and no unresolved label collision
    (FR-024). Access `write`, class `seal`, mode `sync-or-job`, idempotency key field `idempotency_key` with
    spec 004's replay and conflict rules. The service lands in Phase 2 for the freeze, and the MCP tool in
    phase 3, with no flag. Its annotations set the read-only, destructive, idempotent and open-world hints
    all to false.

  (Source: spec 011, FR-001 to FR-017 and FR-057; owner decision, 2026-11-28, the separate seal; the
  catalogue's `version.parts` entry; edit-loop design note, gain 5, for the key's field name.)
- **FR-051**: A tool that this spec owns MUST report to the chain each input file it read and each provider it
  called. A tool that seals MUST hash the bytes of every input (FR-009). (Source: spec 011, FR-051.)
- **FR-052**: Every refusal in this spec MUST be an envelope: `refused` with a reason and a next action, or
  `error` with named findings, the first actionable one first. None MAY be a raised error. (Source: spec 011;
  constitution V; RULE-08.)
- **FR-053**: This spec MUST NOT define validation, stage-check, audit, provenance, cache or telemetry steps of
  its own: they belong to spec 011's chain. The stage rules for sealing come from spec 001 through that
  chain's policy step. No requirement here MAY read the audit to decide anything. (Source: spec 011, FR-039,
  FR-046 and FR-057; spec 001, FR-044 to FR-046.)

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
- **Lease**: a row that says which process holds which version, build or migration, with its heartbeat.
- **Staging folder**: the folder where a build assembles its outputs, named by the id of the job that makes
  it. Incomplete while the build runs.
- **Staged build**: a completed staging folder with its manifest. The build digest identifies it, and it has
  no version label. Checks bind to it, and a seal removes it.
- **Build digest**: the sha256 of a staged build's manifest in canonical JSON.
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
  default storage choice, git offers 0 files under `.benchhand/` other than the sealed text and the two
  managed files.
- **SC-004**: For every pattern of the junk rule set, a planted file enters 0 snapshots. A junk file written
  into a sealed folder afterwards stales 0 versions.
- **SC-005**: N sealed versions that share a byte-identical binary hold 1 copy of it in the object store.
- **SC-006**: After the state database is deleted at any point of a session, 0 sealed versions, decisions or
  logs are lost, and the next tool call succeeds.
- **SC-007**: In 20 runs that kill a build while it stages, the next start collects the staging folder every
  time, the latest version is unchanged, and garbage collection is never blocked.
- **SC-008**: In 20 runs of two seals started at once on one project, exactly one publishes each label, and 0
  versions are overwritten or corrupt.
- **SC-009**: After a merge that brings two different seals of one label, validation reports the collision
  every time, and 0 versions are overwritten.
- **SC-010**: A garbage collection run with the object index deleted removes 0 objects that a sealed manifest
  names.
- **SC-011**: When the agent seals after N checks of the latest staged build, all N are sealed byte for byte,
  0 checks are rerun, and 0 checks of another build are carried.
- **SC-012**: After a successful seal, 0 staged builds that completed at or before the sealed one remain, and
  every staged build that completed after it remains.

## Assumptions

- **The record folder.** Until bead `bhn-aef` lands, the code writes `hw/`. The rename comes first, before the
  first version is sealed in the new layout.
- **Phases.** Phase 2 builds the zones, the rename, version snapshots, the object store, the managed ignores,
  the state database with `jobs`, `objects_index` and `leases`, and the leases. Phase 4 builds the docsets,
  release packaging, borrowing and the STEP timestamp fix. `work_units` lands with the scratch workspaces,
  whose phase is open.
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
  spec 001's stage check to it (its FR-044). This spec doesn't decide at which stages sealing is allowed.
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
  the freeze and the presence check of FR-037.
- **Spec 004, jobs**: the job id that names a staging folder, and the removal of stale staging folders when
  the job service starts (its FR-033 to FR-038). That removal MUST spare a staged build marked complete
  (FR-022), whose job has ended by design. Also the shape of the `jobs` table, idempotency keys, the
  `interrupted` answer and the result file that the journal names (its FR-032). This spec supplies the
  database file, its location override, its WAL mode, its schema versioning, its delete-and-rebuild rule,
  `logs/` and the staging folders (spec 004, FR-010).
- **Spec 011, tool contract and middleware**: the tool descriptors of FR-050, and the chain's validation,
  policy, audit, provenance, cache and telemetry steps. This spec supplies `logs/`, where the audit lives,
  and keeps it out of git and out of the state database.
- **Spec 005, record model extensions**: a part's `rev` field and any other record field that the layout
  names.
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
- The record migration from `hw/` to `design/` of a prototype project's authored files, which the record
  migration contract covers.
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
