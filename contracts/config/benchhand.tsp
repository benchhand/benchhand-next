// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

// benchhand.toml, the configuration file (spec 009, FR-061 to FR-063). Each table is another spec's settings
// model, and each lands as an additive minor version once that model has merged (plan, Contracts 1).

import "@typespec/json-schema";
import "../cel/settings.tsp";
import "../jobs/job.tsp";
import "../provider/settings.tsp";
import "../tool/audit.tsp";

using TypeSpec.JsonSchema;

@jsonSchema
@baseUri("https://benchhand.github.io/benchhand/contracts/config/benchhand/")
namespace Config.Benchhand;

/** Provisional: one benchhand.toml, the user's or the project's, and their merge. Every table is optional, and a missing table or file gives each owner's defaults. The object is closed, so an unknown table or key is refused */
@summary("BenchhandConfig")
@id("https://benchhand.github.io/benchhand/contracts/config/benchhand.schema.json")
@extension("x-version", "0.5.0")
@extension("x-status", "provisional")
model BenchhandConfig {
  /** The providers table, spec 010's provider settings: the manifests a file adds and the deadline overrides. A project's file may select among the providers the user's file authorized and lower their deadlines, but a manifest location it alone names stays unstarted until the user's file names it (spec 009, FR-061) */
  providers?: Provider.Settings.ProviderSettings;

  /** The doctor table, the bounds of each probe a doctor check runs (spec 009, FR-066) */
  doctor?: DoctorSettings;

  /** The setup table, the bounds of the managed download and its extraction (spec 009, FR-068) */
  setup?: SetupSettings;

  /** The rules table, the bounds of the walk that rules compile makes for rule lists (spec 009, FR-069) */
  rules?: RulesSettings;

  /** The flow table, the flow engine's bounds (spec 001, FR-063, FR-064, FR-067 and FR-070; research R19) */
  flow?: FlowSettings;

  /** The cel table, spec 002's CEL limits: the bounds the CEL pipeline runs within (spec 002, FR-048 and FR-049; research R20). It holds the limits only, so no benchhand.toml names a compile tool, and a celcheck_path key is refused as unknown */
  cel?: Cel.Settings.CelLimits;

  /** The storage table, the bounds of project storage (spec 003, research R18) */
  storage?: StorageSettings;

  /** The jobs table, spec 004's job settings (spec 004, research R21) */
  jobs?: Jobs.Job.JobSettings;

  /** The assembly table, the bounds of the assembly rules (spec 006, FR-055; research R21) */
  assembly?: AssemblySettings;

  /** The record table, the bounds of the record files that validate reads (spec 007, FR-040 and FR-041; research R16) */
  record?: RecordSettings;

  /** The evidence table, the bounds of the evidence that validate and the assessment read (spec 007, FR-041; research R16) */
  evidence?: EvidenceSettings;

  /** The chain table, the bounds on a call's arguments (spec 011, FR-069; research R21) */
  chain?: ChainSettings;

  /** The audit table, spec 011's audit settings (spec 011, FR-047 and FR-071; research R21) */
  audit?: Tool.Audit.AuditSettings;
}

/** The doctor table of benchhand.toml. Each field is a limit in spec 009's limit registry, which holds its ceiling; a project's benchhand.toml may lower each and raise none (FR-074, FR-077) */
model DoctorSettings {
  /** How long one probe a doctor check runs may take, in seconds. A check that declares a smaller value keeps it (FR-066) */
  @minValue(1)
  probe_timeout_s?: integer = 5;

  /** The most output one probe may give, in bytes. A check that declares a smaller value keeps it (FR-066) */
  @minValue(1)
  probe_max_output_bytes?: integer = 65536;
}

/** The setup table of benchhand.toml. Each field is a limit in spec 009's limit registry, which holds its ceiling; a project's benchhand.toml may lower each and raise none (FR-074, FR-077) */
model SetupSettings {
  /** How long the managed download may take, in seconds (FR-068) */
  @minValue(1)
  download_timeout_s?: integer = 1800;

  /** The most bytes the managed download may fetch (FR-068) */
  @minValue(1)
  download_max_bytes?: integer = 2147483648;

  /** The most bytes the extraction of a download may write (FR-068) */
  @minValue(1)
  extract_max_bytes?: integer = 8589934592;

  /** The most archive entries the extraction of a download may write (FR-068) */
  @minValue(1)
  extract_max_entries?: integer = 200000;
}

/** The rules table of benchhand.toml. Each field is a limit in spec 009's limit registry, which holds its ceiling; a project's benchhand.toml may lower each and raise none (FR-074, FR-077) */
model RulesSettings {
  /** The most directory entries the walk of rules compile may visit under its root (FR-069) */
  @minValue(1)
  max_walk_entries?: integer = 10000;

  /** How many levels below its root the walk of rules compile may descend (FR-069) */
  @minValue(1)
  max_walk_depth?: integer = 32;

  /** The most rule lists one run of rules compile may compile (FR-069) */
  @minValue(1)
  max_lists?: integer = 256;
}

/** The flow table of benchhand.toml. Each field is a limit in spec 009's limit registry, which holds its ceiling; a project's benchhand.toml may lower each, and may raise only excerpt_max_chars and settled_retention_days (spec 001, research R19) */
model FlowSettings {
  /** The largest flow, policy or contribution file, in bytes (spec 001, FR-063) */
  @minValue(1)
  max_file_bytes?: integer = 1048576;

  /** How many levels of collections a flow, policy or contribution file may nest (spec 001, FR-063) */
  @minValue(1)
  max_depth?: integer = 64;

  /** The most issues one load reports before it counts the rest (spec 001, FR-063) */
  @minValue(1)
  max_issues?: integer = 100;

  /** The most entries a list in an evaluation's activation may hold (spec 001, FR-063) */
  @minValue(1)
  max_activation_entries?: integer = 10000;

  /** The most characters of a finding's excerpt (spec 001, FR-064) */
  @minValue(1)
  excerpt_max_chars?: integer = 200;

  /** Days a settled commit is kept (spec 001, FR-061) */
  @minValue(1)
  settled_retention_days?: integer = 14;

  /** How many attempts in a row a finding has before it goes to chat for the owner (spec 001, FR-070) */
  @minValue(1)
  escalate_after_attempts?: integer = 3;

  /** The most packets the issue view holds (spec 001, FR-067) */
  @minValue(1)
  max_view_packets?: integer = 200;
}

/** The storage table of benchhand.toml. Each field is a limit in spec 009's limit registry, which holds its ceiling; a project's benchhand.toml may lower each and raise none (spec 003, research R18) */
model StorageSettings {
  /** The longest path, in bytes, that storage reads from a state subfolder's project file (spec 003, research R17) */
  @minValue(1)
  max_path_bytes?: integer = 4096;

  /** The most bytes a manifest parse reads before it stops with storage.budget_exceeded (spec 003, FR-064, research R17) */
  @minValue(1)
  max_manifest_bytes?: integer = 16777216;

  /** The most entries one manifest may hold before its parse stops with storage.budget_exceeded (spec 003, FR-064, research R17) */
  @minValue(1)
  max_manifest_entries?: integer = 100000;

  /** How many levels of folders a tree walk may descend before it stops with storage.budget_exceeded (spec 003, FR-064, research R17) */
  @minValue(1)
  max_walk_depth?: integer = 64;

  /** The most entries a tree walk may meet before it stops with storage.budget_exceeded (spec 003, FR-064, research R17) */
  @minValue(1)
  max_walk_entries?: integer = 200000;

  /** How many milliseconds a step waits for its fence before it refuses with storage.fence_busy (spec 003, FR-069, an estimate). A limit in the registry; nothing reads it yet */
  @minValue(1)
  fence_wait_ms?: integer = 10000;
}

/** The assembly table of benchhand.toml. Each field is a limit in spec 009's limit registry, which holds its ceiling; a project's benchhand.toml may lower each and raise none (spec 006, research R21) */
model AssemblySettings {
  /** The most part occurrences one assembly may hold (spec 006, FR-055) */
  @minValue(1)
  max_occurrences?: integer = 5000;

  /** The most subassemblies one assembly may hold (spec 006, FR-055) */
  @minValue(1)
  max_subassemblies?: integer = 1000;

  /** The most steps one assembly may hold (spec 006, FR-055) */
  @minValue(1)
  max_steps?: integer = 2000;

  /** The most retained-by ids one assembly may hold (spec 006, FR-055) */
  @minValue(1)
  max_retained_by_ids?: integer = 10000;

  /** How many levels of subassemblies one assembly may nest (spec 006, FR-055) */
  @minValue(1)
  max_depth?: integer = 32;
}

/** The record table of benchhand.toml. Each field is a limit in spec 009's limit registry, which holds its ceiling; a project's benchhand.toml may lower each, and may raise only quote_max_chars (spec 007, research R16) */
model RecordSettings {
  /** The largest verification matrix, in bytes (spec 007, FR-041) */
  @minValue(1)
  max_matrix_bytes?: integer = 4194304;

  /** The most rows of the verification matrix (spec 007, FR-041) */
  @minValue(1)
  max_matrix_rows?: integer = 10000;

  /** The largest bom.csv, in bytes (spec 007, FR-041) */
  @minValue(1)
  max_bom_bytes?: integer = 2097152;

  /** The most rows of bom.csv (spec 007, FR-041) */
  @minValue(1)
  max_bom_rows?: integer = 5000;

  /** The largest other record file, in bytes (spec 007, FR-041) */
  @minValue(1)
  max_document_bytes?: integer = 4194304;

  /** How many levels a record file may nest (spec 007, FR-041) */
  @minValue(1)
  max_document_depth?: integer = 64;

  /** The most part folders a record may hold (spec 007, FR-041) */
  @minValue(1)
  max_part_folders?: integer = 5000;

  /** The most files one record transaction's journal may hold, so one save may write (spec 005, FR-081) */
  @minValue(1)
  max_journal_entries?: integer = 10000;

  /** The most bytes one record transaction's journal may hold: its manifest and every earlier file (spec 005, FR-081) */
  @minValue(1)
  max_journal_bytes?: integer = 67108864;

  /** The most characters of a quote a finding shows (spec 007, FR-040) */
  @minValue(1)
  quote_max_chars?: integer = 120;
}

/** The evidence table of benchhand.toml. Each field is a limit in spec 009's limit registry, which holds its ceiling; a project's benchhand.toml may lower each and raise none (spec 007, research R16) */
model EvidenceSettings {
  /** The most YAML aliases one record file that validate or the assessment reads may hold (spec 007, FR-041) */
  @minValue(1)
  yaml_aliases?: integer = 1000;
}

/** The chain table of benchhand.toml. Each field is a limit in spec 009's limit registry, which holds its ceiling; a project's benchhand.toml may lower each and raise none (spec 011, research R21) */
model ChainSettings {
  /** The largest arguments of one call, in bytes (spec 011, FR-069) */
  @minValue(1)
  max_arguments_bytes?: integer = 1048576;

  /** How many levels the arguments of one call may nest (spec 011, FR-069) */
  @minValue(1)
  max_arguments_depth?: integer = 64;
}

@@example(BenchhandConfig, #{});
@@example(
  BenchhandConfig,
  #{
    providers: #{
      manifests: #[
        "providers/kernel-local/benchhand-provider.toml",
        #{
          path: "/home/dev/providers/solver-casadi/benchhand-provider.toml",
          sha256: "0854c321d7b5270dde084b908806a78f8f201ee929cf9316f75bf9a30ec8922a",
        }
      ],
      timeouts: #{ `solver/solve`: 1800 },
    },
    doctor: #{ probe_timeout_s: 10 },
    setup: #{ download_timeout_s: 3600, extract_max_entries: 100000 },
    rules: #{ max_walk_depth: 16 },
    flow: #{ max_issues: 50, excerpt_max_chars: 400 },
    record: #{ max_bom_rows: 2000 },
    audit: #{ retention_days: 60 },
  }
);
