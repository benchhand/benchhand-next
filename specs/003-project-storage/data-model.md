<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek
SPDX-License-Identifier: MPL-2.0
-->

# Data model: Project storage

**Spec**: [spec.md](spec.md) | **Plan**: [plan.md](plan.md) | **Date**: 2026-11-28

This file describes the entities in prose. Their shapes have one source, the TypeSpec files that
[plan.md, Contracts](plan.md#contracts-typespec-under-contracts) lists. Nothing here is a schema, and no shape
may be copied from here into code (ADR-0017). Field names below are the planned TypeSpec names.

## The layout on disk

```text
<project>/
├── design/                      the authored record (FR-001); product.yaml holds the storage settings
├── releases/<REV>/              Phase 4 release packaging (FR-004)
├── hw/                          prototype only: read with the record-migration flag on, never written (FR-002, FR-005)
└── .benchhand/
    ├── .gitignore, .gitattributes       the managed files (FR-026 to FR-031)
    ├── sealed/<kind>/                   versions, checks, analysis, motion, drawings, renders, captures, concept, docsets
    │   ├── versions/<V>/                record/, build/, build.json, manifest.json (FR-015)
    │   └── versions/<V>.<sha12>.claim.json   the label claim (research R9, owner answer 003-Q1)
    ├── objects/sha256/<sha256>          read-only objects (FR-032)
    ├── objects/pins/<holder>/<sha256>   pins: hard links held from put to durable publication (FR-034, research R4)
    ├── staging/<job-id>/                build/, build.json (the complete mark), results/<kind>/<S>/ (FR-022, FR-055)
    ├── staging/<job-id>/results.taken/  the results a seal took (FR-061, research R6)
    ├── staging/<job-id>/seal.json       the seal intent, written before the commit point (FR-060, research R6)
    ├── staging/.seal-<pid>-<identity>/  a seal's assembly folder (research R6)
    ├── staging/.removing-<job-id>/      a stale folder spec 004's start is removing; stale, never a build (FR-022)
    ├── state.sqlite                     unless BENCHHAND_STATE_DIR moves it (FR-039, FR-042)
    ├── rules/                           the host's compiled project rule bundles (spec 002, lead decision 002-Q1)
    ├── flow/commits/<DR-NNN>/, flow/.lock   spec 001's flow commits and its fence; not in git, not collected (FR-070)
    ├── jobs/<job-id>.fence              spec 004's per-job fence files (FR-069); not in git, not collected (FR-063)
    ├── work/<unit>/                     scratch workspaces, Phase 4, spec 48 (FR-025)
    └── logs/                            jobs/ for job result files (spec 004) and audit/ (spec 011) (FR-044)
```

A version folder holds `record/`, the snapshot of `design/` at its own relative paths. Every file of `record/`
is a required member, tracked in git whatever its extension (FR-015, FR-027). It also holds `build/`, the
staged build's outputs, and `build.json`, the staged build manifest that the build digest hashes. Only the
generated binaries of `build/` follow the storage choice.

A `.benchhand/migrate-backups/` folder that the prototype or an earlier apply left stays as it is. Nothing new
writes it, because migrate's apply refuses (FR-002, owner answer 003-Q4).

## The two digests

- **Version digest**: the sha256 of the raw bytes of a version's `manifest.json` (FR-059). The label claim's
  `manifest_sha256`, a carried result's `version_manifest_sha256`, both tool payloads' `manifest_sha256`, the
  frozen marker and `approval.manifest_sha256` all hold this value.
- **Build digest**: the sha256 of a staged build's `build.json` in RFC 8785 canonical JSON (FR-054). A
  version's `build_digest`, a staged result's `build_digest` and the label claim's `build_digest` hold it.

The two are different values, even for the copy of `build.json` in the version folder.

## Wire entities, which have contracts

### Bundle manifest (changed)

Source: `contracts/record/bundle-manifest.tsp`, namespace `Records.BundleManifest`, model `BundleManifest`. It is
the `manifest.json` of every sealed bundle and of every staged result. Every new field is optional, so each
prototype manifest under `hw/` still validates.

| Field | Meaning | Rule | FR |
| --- | --- | --- | --- |
| `files` | sha256 of each file in the bundle but `manifest.json`, by path within the bundle | unchanged; the hashes of the bytes written (FR-062); each key is a relative path by FR-063 | FR-007 |
| `path` | the bundle's own project-relative path, such as `.benchhand/sealed/checks/v4/LMP-0001` | new; written on every new bundle; absent only in prototype manifests and staged results | FR-007 |
| `kind` | the bundle kind | new; `BundleKind`, one of the nine kinds | FR-006 |
| `version` | the version label the bundle belongs to | new; `Records.Common.version` | FR-015, FR-056 |
| `build_digest` | the staged build the bundle sealed or ran against | new; `Common.sha256`; the build digest | FR-015, FR-055, FR-056 |
| `inputs` | sha256 of each other input a check read, by project-relative path | new; checks and analyses only | FR-055, FR-056 |
| `binaries` | which keys of `files` are generated object-store binaries | new; each must be a key of `files` (a tool rule); never a key under `record/` | FR-011, FR-015, FR-032 |
| `version_manifest_sha256` | the binding of a version-bound bundle to its version | unchanged; the version digest | FR-056, FR-059 |
| `parts` | a version's parts by PN | unchanged | FR-015 |
| `parts.<PN>.source_sha256` | sha256 of the model source | unchanged | |
| `parts.<PN>.rev` | the part's `rev` at the seal | new; `Common.revision` | `version.parts` |
| `parts.<PN>.outputs` | the paths within `build/` that belong to the part | new; each a key of `files` under `build/`; an output that no part lists is assembly-wide | FR-054, `version.parts` |

`binaries` keeps a verification honest when the list of binary extensions changes later: it states which
entries may be absent in a clone, so verification doesn't infer it again (FR-018). A manifest parse is bounded
by FR-064's budgets.

### Staged build manifest (new)

Source: `contracts/record/staged-build.tsp`, namespace `Records.StagedBuild`, model `StagedBuildManifest`. It is
`build.json` in a staging folder, and its copy in the version folder.

| Field | Meaning | Rule | FR |
| --- | --- | --- | --- |
| `job_id` | the build's job | `Jobs.Job.JobId`; equals the staging folder's name; passed by the build's caller | FR-022 |
| `completed_at` | when the build completed | `Jobs.Job.Timestamp`; with `job_id`, the order of FR-061 | FR-058, FR-061 |
| `inputs` | sha256 of each record file the build read, by path relative to the record root | required | FR-019, FR-054 |
| `outputs` | sha256 of each output, by path within `build/` | required | FR-054, FR-062 |
| `binaries` | which keys of `outputs` are object-store binaries | each a key of `outputs` | FR-032 |
| `parts` | the parts built, by PN, each with `source_sha256` and `outputs` | reuses the bundle manifest's `version_part` | FR-015, FR-054 |

**Build digest**: the sha256 of this document in RFC 8785 canonical JSON (FR-054). It has no version label.

**Order**: staged builds are ordered by `completed_at`, then by `job_id`. The latest build in that order is the
one a seal takes, and the seal's cleanup removes it and every build before it (FR-058, FR-061).

### Label claim (new, owner answer 003-Q1)

Source: `contracts/record/label-claim.tsp`, namespace `Records.LabelClaim`, model `LabelClaim`. It is one file per
seal beside the version folder (research R9).

| Field | Meaning | Rule | FR |
| --- | --- | --- | --- |
| `version` | the label | `Records.Common.version` | FR-016, FR-024 |
| `manifest_sha256` | the version digest | its first 12 hex digits are in the file name | FR-024, FR-059 |
| `build_digest` | the sealed staged build | `Common.sha256` | FR-024 |

A claim is derived from its version folder. A version folder without its claim is completed by the next seal
(FR-060).

### Seal intent (new, analyze check C1)

Source: `contracts/record/seal-intent.tsp`, namespace `Records.SealIntent`, model `SealIntent`. It is
`staging/<job-id>/seal.json`. The seal writes it under the build's exclusive fence, which it holds until its
staging cleanup ends: to a temporary file, synced, renamed into place, with the folder synced, all before the
commit point. The cleanup removes it before the build (FR-060, research R6). It is never sealed and never
cited.

| Field | Meaning | Rule | FR |
| --- | --- | --- | --- |
| `version` | the label the seal publishes | `Records.Common.version` | FR-016, FR-060 |
| `manifest_sha256` | the version digest of the manifest it publishes | `Common.sha256` | FR-059, FR-060 |
| `build_digest` | the staged build it seals | `Common.sha256` | FR-054 |
| `carried[]` | each check it chose to carry: `kind`, `subject` and `staged_manifest_sha256` | sorted by `kind`, then `subject` | FR-057, FR-060 |

Recovery takes the build's fence without waiting, and refuses with `version.seal_busy` while it is held. An
abandoned intent is completed when its version folder and `manifest.json` exist. Completion hashes the
version's files against that manifest and carries exactly `carried[]`. A check is carried only when every
file of its staged result matches its staged manifest and that manifest has the listed sha256. It reads no
table to do so.

### The storage settings (changed)

Source: `contracts/record/product.tsp`, namespace `Records.Product`, the `storage` block of `Product`.

| Field | Meaning | Rule | FR |
| --- | --- | --- | --- |
| `sealed_binaries` | the storage choice for sealed generated binaries | new; `ignored`, `lfs` or `git`; absent means `ignored` | FR-028 |
| `main_line` | the git branch that versions are sealed on | new (lead decision 003-Q2); a non-empty branch name; written by the storage setup operation | FR-023, FR-066 |
| `results_in_git` | the prototype's boolean | unchanged here; its retirement goes with spec 005's profile question (plan M4) | |

The frozen marker, `Product`'s `frozen` with its `version` and `manifest_sha256`, is on `main` already
(`contracts/record/product.tsp:326`). Spec 001's freeze writes it, and this spec's baseline reads it (ledger
003-M1).

### `version.parts`

Source: `contracts/version/parts.tsp`, namespace `Version.Parts`.

**Descriptor** (`const VersionPartsTool: Tool.Descriptor.ToolDescriptor`):

| Field | Value |
| --- | --- |
| `name`, `title` | `version.parts`, "Parts of a sealed version" |
| `description` | Lists the parts of a sealed version: each part's PN, `rev`, model source sha256 and the outputs built for it, then the assembly-wide outputs, with whether each output's bytes are present. Needs a sealed version. Without a `version` it reads the latest one, and it refuses while that label has an unresolved collision. |
| `access`, `stage_gate_class` | `read`, `none` |
| `execution_mode`, `idempotency_key` | `sync`, none |
| `phase`, `flag` | 3, none |
| `annotations` | `read_only` true, `destructive` false, `idempotent` true, `open_world` false |

**Input** `VersionPartsInput`: `version?` (`Records.Common.version`) and `pn?` (`Records.Common.pn`), to read one
part.

**Payload** `VersionPartsPayload`:

| Field | Meaning |
| --- | --- |
| `version`, `path` | the label and the sealed folder's project-relative path |
| `manifest_sha256`, `build_digest` | the version digest and its sealed build |
| `parts[]` | `pn`, `rev?`, `source_sha256?` and `outputs[]`; a prototype version's parts have an empty `outputs[]` |
| `parts[].outputs[]` | `path` within the version folder, `sha256`, and `present`, false when the storage choice keeps the bytes out of this clone |
| `assembly_outputs[]` | the outputs that no part lists, in the same form as `parts[].outputs[]`; absent when `pn` is given |

### `version.seal`

Source: `contracts/version/seal.tsp`, namespace `Version.Seal`.

**Descriptor** (`const VersionSealTool: Tool.Descriptor.ToolDescriptor`). It lands once, with
`VersionSealInput.idempotency_key` typed (plan-review C6):

| Field | Value |
| --- | --- |
| `name`, `title` | `version.seal`, "Seal a version" |
| `description` | Seals the latest completed staged build and the authored record as the next version `vN` under `.benchhand/sealed/versions/`, with its binaries in the object store, and carries forward that build's staged check results. Needs a completed staged build whose recorded record inputs match the record, the project's main line, and no unresolved version-label collision. |
| `access`, `stage_gate_class` | `write`, `seal` |
| `execution_mode`, `idempotency_key` | `sync-or-job`, `idempotency_key` |
| `phase`, `flag` | 3, none |
| `annotations` | `read_only`, `destructive`, `idempotent` and `open_world` all false |

**Input** `VersionSealInput`: `idempotency_key?`, typed by spec 004's `Jobs.Job.IdempotencyKey` scalar (its
FR-026, bead `bhn-vtvb`).

**Sync or job**: before any work, the tool body estimates the seal from the staged build manifest's output
bytes and the record's file count and bytes, and by spec 011's FR-011 threshold of 30 s answers in the call or
returns `pending` with its own job (FR-050).

**Payload** `VersionSealPayload`:

| Field | Meaning | FR |
| --- | --- | --- |
| `version`, `path`, `manifest_sha256`, `build_digest` | the new version, by its version digest and build digest | FR-015, FR-016, FR-059 |
| `carried[]` | `kind`, `subject`, `staged_manifest_sha256` (the staged identity) and `sealed_path` | FR-057 |
| `not_carried[]` | `kind`, `subject`, `staged_manifest_sha256`, `reason` (`other_build`, `changed_input`, `manifest_unverified` or `writer_unverified`) and `changed_inputs[]` for `changed_input` | FR-057, FR-062 |
| `managed_files_restored[]` | each managed file the seal restored | FR-030 |
| `staging_removed[]` | the job ids of the staged builds removed | FR-058 |
| `staging_retained_bytes` | the bytes that staging still holds after the cleanup | FR-064 |
| `recovered?` | the label of an interrupted seal that this seal completed first, with what it completed | FR-060 |

A refusal is the envelope's `refused` with a reason and a next action, or `error` with findings, never a
payload (FR-052). A collection failure after the cleanup is a warning finding beside the payload (FR-068).

### Contracts reused unchanged

`Records.Common.sha256`, `version`, `pn` and `revision`; `Jobs.Job.JobId` and `Timestamp`; the envelope; and
`Finding` for every refusal and verification finding, with spec 008's `host_path` for a path outside the
project (FR-065).

## Finding codes

The codes follow `Finding.code`'s pattern. A refusal's first finding is its first actionable one (constitution
V). Every path in a message is project-relative or shown with `~`, with control characters escaped (FR-065).

| Code | Severity | Raised by | FR |
| --- | --- | --- | --- |
| `version.record_changed` | error | a build or seal whose record inputs differ; names each path and the record root; next action a rebuild | FR-019 |
| `version.build_changed` | error | a seal whose staged output bytes differ from `build.json`; names each output; next action a rebuild | FR-062 |
| `version.no_staged_build` | error | a seal with no completed staged build; next action a build | edge cases |
| `version.not_main_line` | error | a seal off the recorded branch, or on a detached `HEAD`; names the recorded branch | FR-023 |
| `version.main_line_unset` | error | a seal in git with no recorded branch; next action the storage setup (`benchhand setup` from phase 3) | FR-023, FR-066 |
| `version.git_unreadable` | error | a `.git` that is malformed, oversized, unreadable or points outside the allowed reads | FR-023 |
| `version.flow_unsettled` | error | a build's input hash or a seal's snapshot that finds a `*.flow-prev-*` file under `design/`; names it, with a flow call as next action | FR-070 |
| `version.git_unsupported` | error | a `gitdir:` target that is neither a linked worktree's admin folder nor a submodule's folder; names the target | FR-023 |
| `version.label_collision` | error | validation, seal and freeze; names both seals | FR-024 |
| `version.label_taken` | error | a publish that lost the race for a label, or found any entry at its target | FR-008, FR-048 |
| `version.recovered` | info | a seal that first completed an interrupted seal's claim, carried checks or cleanup | FR-060 |
| `version.seal_busy` | refused reason | recovery that found an intent's fence held by a live seal; names the label | FR-060 |
| `version.check_conflict` | error | recovery that found other bytes at a listed check's target, naming the path, or a published manifest whose digest differs from the intent's, naming the version; changes nothing | FR-060 |
| `version.seal_incomplete` | error | a seal that failed after its commit point, naming the version, which stands, and the steps left; or recovery of an uncommitted intent whose build is gone, with a new build as next action | FR-060 |
| `version.carry_lost` | warning | recovery of a check the intent lists whose staged manifest is gone or changed; not assessed | FR-060 |
| `version.file_changed`, `version.file_missing`, `version.file_unlisted`, `version.symlink` | error | verification; `file_changed` also for a malformed or mismatched LFS pointer | FR-010, FR-011 |
| `version.bytes_absent` | info | verification of a binary that the storage choice keeps out; the entry is not assessed | FR-011 |
| `version.no_freeze` | info | a comparison with the freeze when none exists | FR-021 |
| `bundle.exists` | error | a publish of a non-version bundle onto any entry at its target; also a check of a sealed version whose bundle already stands | FR-008, FR-067 |
| `staging.build_gone` | error | a staged result for a build whose folder is gone; names the build | FR-055 |
| `staging.build_taken` | error | a staged result that would land after a seal took its build; next action a check of the sealed version | FR-061 |
| `storage.path_refused` | error | a path or manifest key outside its root, with `..`, an absolute or empty part, a link at any part, or a non-regular file | FR-063 |
| `storage.ancestry_unprotected` | error | a create, write, replace, removal, rename, link or mode change below a folder that another local user could rename or replace: a folder from `/` down to the one written in that is owned by another user, writable by group or others without the sticky bit (or with it, when the next folder down isn't this user's or root's, or it is the folder written in), or carries an access-control list that grants another user write access or that can't be checked on its platform or file system. The fixed message names the reason and the fix, and at most an errno name; `path` names the folder, escaped, only at or below the project folder. Nothing is changed (ADR-0025). A folder the user can search but not read is held search-only (Linux `O_PATH`, macOS `O_SEARCH`) and checked, never skipped; on macOS its ACL is read only through a handle for reading, and on a platform with neither flag it can't be opened at all, so there such a folder above the one written in refuses, failing closed. It also covers an existing entry storage reads as its own state, removes, renames, replaces, links or sets aside, when another user owns it or group or others may write it. It covers such an entry with an access-control list entry that grants another user or a group write access, or one that can't be checked or doesn't parse. It covers such an entry on another mount instance than its folder.It covers a file below such a folder that macOS can't open safely, or that Linux without `/proc` can't reopen safely (its own text, naming `/proc`); and a mount identity the system can't report. An entry counts as absent only after its folder chain passed | FR-063 |
| `storage.budget_exceeded` | error | a manifest or tree walk past its byte, entry or depth budget; names the budget | FR-064 |
| `storage.disk_full`, `storage.cancelled` | error | a publish, `put` or seal stopped by `ENOSPC` or a cancellation before its commit point; nothing published | FR-064 |
| `storage.publish_unsupported` | error | a publish on a file system without a no-replace rename; names the file system | FR-008 |
| `storage.fence_busy` | error | a step whose fence stayed held past its bounded wait; names the fence | FR-069 |
| `storage.fence_unsupported` | error | a step on a file system without the advisory lock; nothing done | FR-069 |
| `storage.collect_deferred` | info | a collection that found a writer holding the object store's fence; removes nothing | FR-035, FR-069 |
| `storage.cleanup_failed` | warning | a seal's staging cleanup that failed after the commit point; reported apart from a collection failure. Also an assembly folder's cleanup stopped by an error such as `EIO`, given beside the operation's primary refusal, which it never replaces; names only the errno | FR-060, FR-064 |
| `storage.durability_unconfirmed` | warning | a seal whose `fsync` of `sealed/versions/` failed after the publishing rename; the version counts as published | FR-060 |
| `objects.changed` | error | an object whose bytes don't match its name; names every bundle that names it | edge cases |
| `objects.absent` | error | the presence check before a freeze or release; names each artifact | FR-037 |
| `objects.manifest_unreadable` | error | garbage collection, which then removes nothing | FR-035 |
| `state.database_reset` | info | a torn, unreadable or unknown-version database replaced by a fresh one | FR-041 |
| `state.unavailable` | info | a locked or read-only database; the work runs without it | FR-040 |
| `storage.state_unsafe` | error | a database sidecar, `-wal`, `-shm` or `-journal`, that is a link or not a regular file before the open; names it, and the database isn't opened. Also an existing state file (the database, its sidecars, the reset intent `state.sqlite.reset`, a state subfolder's `project` file) or state folder that fails FR-065's rules; it is never read, opened or narrowed. The fixed text depends on the location: in the project, "Remove these files from .benchhand/: <each existing state file, in order>. benchhand rebuilds them; keep the rest of .benchhand/.", or, when only `.benchhand/` itself fails, "Remove group and other write access, and any access-control entry that grants write, from .benchhand/."; outside the project, "Remove the benchhand state folder (<location kind>); benchhand rebuilds it." | FR-063, FR-065 |
| `state.foreign_project` | info | a state subfolder that records another path, left unread | FR-042 |
| `lease.held` | refused reason | a lease another live process holds; names the holder and its start time | FR-046 |
| `lease.taken_over` | info | a stale lease taken over | FR-047 |
| `lease.lost` | error | a renew that finds the lease taken over; the holder stops before it publishes | FR-047 |
| `lease.unavailable` | info | work that ran without a lease because the database was unavailable | FR-048 |
| `ignores.restored` | info | a managed file restored to its managed content | FR-030 |
| `migrate.deprecated` | refused reason | migrate's apply, `--resume` or `--undo`; writes nothing | FR-002 |
| `evidence.scratch_path` | unchanged | a cited path under `.benchhand/` outside `sealed/`; the existing code of `record/evidence/paths.py` | FR-012 |

## The state database's tables

These are SQLite tables of benchhand's own storage. They cross no process boundary other than benchhand's own, and no
other program reads them. Each is derivable or disposable (FR-040).

| Table | Owner | Columns, in prose | Kind |
| --- | --- | --- | --- |
| `jobs` | spec 004 | the job journal (spec 004, FR-003 to FR-006) | disposable |
| `objects_index` | this spec | an object's sha256 (key), size, media type and last use | derivable |
| `object_uses` | this spec | an object's sha256 and the project-relative path of each bundle or staged build that names it | derivable |
| `leases` | this spec | the subject (key), the acquisition token, the holder's pid, start identity and host, the start time and the last heartbeat | disposable |
| `staged_results` | this spec | a staged result's build digest, kind, subject and manifest sha256, the job id of the build, and when the writer published it | disposable: losing a row costs that check a rerun, never a false credit (FR-062) |

The file's `user_version` is the schema version of all registered tables together.

## In-process entities, which are not wire shapes

These are Python types in `benchhand_core.storage`. Whatever of them reaches the wire goes through a contract
above.

| Entity | Holds | Notes |
| --- | --- | --- |
| `ProjectLayout` | the project root, every zone path, `legacy_record` (the flag's value from the edge) | the one source of zone paths; research R13 |
| `SafeRoot` | an open folder handle on one allowed root, and the opens, links, renames and removals relative to it | FR-063; research R16 |
| `Budgets` | the byte, entry and depth limits, and a cancellation token | FR-064; research R17 |
| `StateDatabase` or `StateUnavailable` | an open connection, or the reason none could be opened | research R11 |
| `TableSchema` | a table's name and statements, registered by its owner, who learns from the registry whether the database is available | spec 004 registers `jobs` |
| `UserFolders` | the user state folder and the user cache folder | FR-042; the edge passes `BENCHHAND_STATE_DIR` |
| `ObjectStore` | `put`, `link_into`, `has`, `verify`, `collect`, and the pin each `put` returns | a Protocol with one filesystem implementation; research R4, R14 |
| `Lease` | subject, token, holder, start, heartbeat thread | a context manager; research R12 |
| `StagedBuild` | job id, folder, manifest, build digest | research R5 |
| `SealOutcome` | the payload's facts, plus the input files read for provenance | the tool body maps it to the payload and reports the inputs to spec 011's chain (FR-051) |
| `SetupOutcome` | whether the main line was recorded, and the managed files restored | FR-066 |
| `Verification` | the findings of one bundle's check | FR-010, FR-011 |
| `Baseline` | the sealed version a comparison uses, or "no freeze" | FR-021 |

## State transitions

**A staging folder** (FR-022, FR-058, FR-061; spec 004, FR-033):

```text
created by a build (incomplete) ─┬─ build fails or is killed ─ job ended ─ removed at job-service start (spec 004)
                                 └─ build.json written (complete) ─┬─ results taken by a seal ─┬─ seal refused ─ results handed back
                                                                   │                           ├─ intent written ─ killed before commit ─ intent removed, results handed back
                                                                   │                           └─ version published ─ removed by the seal, intent first
                                                                   ├─ before the sealed one in the order ─ removed by the seal
                                                                   └─ after the sealed one in the order ─ kept for a later seal
```

**A lease** (FR-045 to FR-047): free, then held under one acquisition token with heartbeats, then released. A held
lease turns stale when its holder's process is gone or its heartbeat expires, and the next request takes it over
with a new token. The old holder's next renew fails with `lease.lost`, and it stops before it publishes. Its final
renew and its publish share a fence with any takeover (FR-069), so no takeover lands between them.

**A version label** (FR-016, FR-024, FR-060): free, then committed when its version folder publishes, then
claimed when its claim lands. A merge that brings a second claim makes the label collided. It is resolved when
the user deletes the losing claim in git and `<V>/` verifies against the one left (owner answer 003-Q1).

**An object** (FR-034, FR-035): put and pinned, then named by a durable manifest and unpinned, then collectable
once no root names it, its link count is 1, and the collection holds the object store's fence (FR-069).

**The state database** (FR-041): absent or bad, then fresh, then open. Deleting it at any point brings it back to
absent.
