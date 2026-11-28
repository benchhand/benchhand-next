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
    │   └── versions/<V>.<sha12>.claim.json   the label claim (research R9, owner question Q1)
    ├── objects/sha256/<sha256>          read-only objects (FR-032)
    ├── staging/<job-id>/                build/, build.json (the complete mark), results/<kind>/<S>/ (FR-022, FR-055)
    ├── staging/.seal-<pid>-<identity>/  a seal's assembly folder (research R6)
    ├── state.sqlite                     unless BENCHHAND_STATE_DIR moves it (FR-039, FR-042)
    ├── work/<unit>/                     scratch workspaces, phase open (FR-025)
    ├── logs/                            job logs (spec 004) and audit/ (spec 011) (FR-044)
    └── migrate-backups/                 backups and recovery.lock (FR-049)
```

A version folder holds `record/`, the snapshot of `design/` at its own relative paths. It also holds `build/`,
the staged build's outputs, and `build.json`, the staged build manifest that the build digest hashes.

## Wire entities, which have contracts

### Bundle manifest (changed)

Source: `contracts/record/bundle-manifest.tsp`, namespace `Records.BundleManifest`, model `BundleManifest`. It is
the `manifest.json` of every sealed bundle and of every staged result. Every new field is optional, so each
prototype manifest under `hw/` still validates.

| Field | Meaning | Rule | FR |
| --- | --- | --- | --- |
| `files` | sha256 of each file in the bundle but `manifest.json`, by path within the bundle | unchanged | FR-007 |
| `path` | the bundle's own project-relative path, such as `.benchhand/sealed/checks/v4/LMP-0001` | new; written on every new bundle; absent only in prototype manifests and staged results | FR-007 |
| `kind` | the bundle kind | new; `BundleKind`, one of the nine kinds | FR-006 |
| `version` | the version label the bundle belongs to | new; `Records.Common.version` | FR-015, FR-056 |
| `build_digest` | the staged build the bundle sealed or ran against | new; `Common.sha256` | FR-015, FR-055, FR-056 |
| `inputs` | sha256 of each other input a check read, by project-relative path | new; checks and analyses only | FR-055, FR-056 |
| `binaries` | which keys of `files` are object-store binaries | new; each must be a key of `files` (a tool rule) | FR-011, FR-032 |
| `version_manifest_sha256` | the binding of a version-bound bundle to its version | unchanged | FR-056 |
| `parts` | a version's parts by PN | unchanged | FR-015 |
| `parts.<PN>.source_sha256` | sha256 of the model source | unchanged | |
| `parts.<PN>.rev` | the part's `rev` at the seal | new; `Common.revision` | `version.parts` |

`binaries` keeps a verification honest when the list of binary extensions changes later: it states which
entries may be absent in a clone, so verification doesn't infer it again (FR-018).

### Staged build manifest (new)

Source: `contracts/record/staged-build.tsp`, namespace `Records.StagedBuild`, model `StagedBuildManifest`. It is
`build.json` in a staging folder, and its copy in the version folder.

| Field | Meaning | Rule | FR |
| --- | --- | --- | --- |
| `job_id` | the build's job | `Jobs.Job.JobId`; equals the staging folder's name | FR-022 |
| `completed_at` | when the build completed | `Jobs.Job.Timestamp`; orders staged builds for FR-058 | FR-058 |
| `inputs` | sha256 of each record file the build read, by path relative to the record root | required | FR-019, FR-054 |
| `outputs` | sha256 of each output, by path within `build/` | required | FR-054 |
| `binaries` | which keys of `outputs` are object-store binaries | each a key of `outputs` | FR-032 |
| `parts` | the parts built, by PN, each with `source_sha256` | reuses the bundle manifest's `version_part` | FR-015 |

**Build digest**: the sha256 of this document in RFC 8785 canonical JSON (FR-054). It has no version label.

### Label claim (new, pending owner question Q1)

Source: `contracts/record/label-claim.tsp`, namespace `Records.LabelClaim`, model `LabelClaim`. It is one file per
seal beside the version folder (research R9).

| Field | Meaning | Rule | FR |
| --- | --- | --- | --- |
| `version` | the label | `Records.Common.version` | FR-016, FR-024 |
| `manifest_sha256` | sha256 of the version's `manifest.json` | its first 12 hex digits are in the file name | FR-024 |
| `build_digest` | the sealed staged build | `Common.sha256` | FR-024 |

### The storage settings (changed)

Source: `contracts/record/product.tsp`, namespace `Records.Product`, the `storage` block of `Product`.

| Field | Meaning | Rule | FR |
| --- | --- | --- | --- |
| `sealed_binaries` | the storage choice for sealed binaries | new; `ignored`, `lfs` or `git`; absent means `ignored` | FR-028 |
| `main_line` | the git branch that versions are sealed on | new, pending owner question Q2; a non-empty branch name; written by setup | FR-023 |
| `results_in_git` | the prototype's boolean | unchanged here; its retirement goes with spec 005's profile question (plan M4) | |

### `version.parts`

Source: `contracts/version/parts.tsp`, namespace `Version.Parts`.

**Descriptor** (`const VersionPartsTool: Tool.Descriptor.ToolDescriptor`):

| Field | Value |
| --- | --- |
| `name`, `title` | `version.parts`, "Parts of a sealed version" |
| `description` | Lists the parts of a sealed version: each part's PN, `rev`, model source sha256 and outputs, with whether each output's bytes are present. Needs a sealed version. Without a `version` it reads the latest one, and it refuses while that label has an unresolved collision. |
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
| `manifest_sha256`, `build_digest` | the version's manifest hash and its sealed build |
| `parts[]` | `pn`, `rev?`, `source_sha256?` and `outputs[]` |
| `parts[].outputs[]` | `path` within the version folder, `sha256`, and `present`, false when the storage choice keeps the bytes out of this clone |

### `version.seal`

Source: `contracts/version/seal.tsp`, namespace `Version.Seal`.

**Descriptor** (`const VersionSealTool: Tool.Descriptor.ToolDescriptor`):

| Field | Value |
| --- | --- |
| `name`, `title` | `version.seal`, "Seal a version" |
| `description` | Seals the latest completed staged build and the authored record as the next version `vN` under `.benchhand/sealed/versions/`, with its binaries in the object store, and carries forward that build's staged check results. Needs a completed staged build whose recorded record inputs match the record, the project's main line, and no unresolved version-label collision. |
| `access`, `stage_gate_class` | `write`, `seal` |
| `execution_mode`, `idempotency_key` | `sync-or-job`, `idempotency_key` |
| `phase`, `flag` | 3, none |
| `annotations` | `read_only`, `destructive`, `idempotent` and `open_world` all false |

**Input** `VersionSealInput`: `idempotency_key?`, typed by spec 004's key scalar in `contracts/jobs/` (its
FR-026).

**Payload** `VersionSealPayload`:

| Field | Meaning | FR |
| --- | --- | --- |
| `version`, `path`, `manifest_sha256`, `build_digest` | the new version | FR-015, FR-016 |
| `carried[]` | `kind`, `subject`, `staged_manifest_sha256` (the staged identity) and `sealed_path` | FR-057 |
| `not_carried[]` | `kind`, `subject`, `staged_manifest_sha256`, `reason` (`other_build`, `changed_input` or `manifest_unverified`) and `changed_inputs[]` for `changed_input` | FR-057 |
| `managed_files_restored[]` | each managed file the seal restored | FR-030 |
| `staging_removed[]` | the job ids of the staged builds removed | FR-058 |

A refusal is the envelope's `refused` with a reason and a next action, or `error` with findings, never a
payload (FR-052).

### Contracts reused unchanged

`Records.Common.sha256`, `version`, `pn` and `revision`; `Jobs.Job.JobId` and `Timestamp`; the envelope; and
`Finding` for every refusal and verification finding.

## Finding codes

The codes follow `Finding.code`'s pattern. A refusal's first finding is its first actionable one (constitution
V).

| Code | Severity | Raised by | FR |
| --- | --- | --- | --- |
| `version.record_changed` | error | a build or seal whose record inputs differ; names each path and the record root; next action a rebuild | FR-019 |
| `version.no_staged_build` | error | a seal with no completed staged build; next action a build | edge cases |
| `version.not_main_line` | error | a seal off the recorded branch, or on a detached `HEAD`; names the recorded branch | FR-023 |
| `version.main_line_unset` | error | a seal in git with no recorded branch; next action `benchhand setup` | FR-023 |
| `version.label_collision` | error | validation, seal and freeze; names both seals | FR-024 |
| `version.label_taken` | error | a publish that lost the rename race | FR-008, FR-048 |
| `version.file_changed`, `version.file_missing`, `version.file_unlisted`, `version.symlink` | error | verification | FR-010 |
| `version.bytes_absent` | info | verification of a binary that the storage choice keeps out; the entry is not assessed | FR-011 |
| `version.no_freeze` | info | a comparison with the freeze when none exists | FR-021 |
| `objects.changed` | error | an object whose bytes don't match its name; names every bundle that names it | edge cases |
| `objects.absent` | error | the presence check before a freeze or release; names each artifact | FR-037 |
| `objects.manifest_unreadable` | error | garbage collection, which then removes nothing | FR-035 |
| `state.database_reset` | info | a torn, unreadable or unknown-version database replaced by a fresh one | FR-041 |
| `state.unavailable` | info | a locked or read-only database; the work runs without it | FR-040 |
| `state.foreign_project` | info | a state subfolder that records another path, left unread | FR-042 |
| `lease.held` | refused reason | a lease another live process holds; names the holder and its start time | FR-046 |
| `lease.taken_over` | info | a stale lease taken over | FR-047 |
| `lease.unavailable` | info | work that ran without a lease because the database was unavailable | FR-048 |
| `ignores.restored` | info | a managed file restored to its managed content | FR-030 |
| `evidence.scratch_path` | unchanged | a cited path under `.benchhand/` outside `sealed/`; the existing code of `record/evidence/paths.py` | FR-012 |

## The state database's tables

These are SQLite tables of benchhand's own storage. They cross no process boundary other than benchhand's own, and no
other program reads them. Each is derivable or disposable (FR-040).

| Table | Owner | Columns, in prose | Kind |
| --- | --- | --- | --- |
| `jobs` | spec 004 | the job journal (spec 004, FR-003 to FR-006) | disposable |
| `objects_index` | this spec | an object's sha256 (key), size, media type and last use | derivable |
| `object_uses` | this spec | an object's sha256 and the project-relative path of each bundle or staged build that names it | derivable |
| `leases` | this spec | the subject (key), the holder's pid, start identity and host, the start time and the last heartbeat | disposable |

The file's `user_version` is the schema version of all registered tables together.

## In-process entities, which are not wire shapes

These are Python types in `benchhand_core.storage`. Whatever of them reaches the wire goes through a contract
above.

| Entity | Holds | Notes |
| --- | --- | --- |
| `ProjectLayout` | the project root, every zone path, `legacy_record` (the flag's value from the edge) | the one source of zone paths; research R13 |
| `StateDatabase` or `StateUnavailable` | an open connection, or the reason none could be opened | research R11 |
| `TableSchema` | a table's name and statements, registered by its owner | spec 004 registers `jobs` |
| `ObjectStore` | `put`, `link_into`, `has`, `verify`, `collect` | a Protocol with one filesystem implementation; research R4, R14 |
| `Lease` | subject, holder, start, heartbeat thread | a context manager; research R12 |
| `StagedBuild` | job id, folder, manifest, build digest | research R5 |
| `SealOutcome` | the payload's facts, plus the input files read for provenance | the tool body maps it to the payload and reports the inputs to spec 011's chain (FR-051) |
| `Verification` | the findings of one bundle's check | FR-010, FR-011 |
| `Baseline` | the sealed version a comparison uses, or "no freeze" | FR-021 |

## State transitions

**A staging folder** (FR-022, FR-058; spec 004, FR-033):

```text
created by a build (incomplete) ─┬─ build fails or is killed ─ job ended ─ removed at job-service start (spec 004)
                                 └─ build.json written (complete) ─┬─ sealed, or completed before the sealed one ─ removed by the seal
                                                                   └─ completed after the sealed one ─ kept for a later seal
```

**A lease** (FR-045 to FR-047): free, then held with heartbeats, then released. A held lease turns stale when its
holder's process is gone or its heartbeat expires, and the next request takes it over.

**A version label** (FR-016, FR-024): free, then sealed on the main line with one claim. A merge that brings a
second claim makes the label collided. It is resolved when one claim is left and `<V>/` verifies against it
(owner question Q1).

**The state database** (FR-041): absent or bad, then fresh, then open. Deleting it at any point brings it back to
absent.
