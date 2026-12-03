// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

// benchhand.toml, the configuration file (spec 009, FR-061 to FR-063). Each table is another spec's settings
// model, and each lands as an additive minor version once that model has merged (plan, Contracts 1).

import "@typespec/json-schema";
import "../provider/settings.tsp";

using TypeSpec.JsonSchema;

@jsonSchema
@baseUri("https://benchhand.github.io/benchhand/contracts/config/benchhand/")
namespace Config.Benchhand;

/** Provisional: one benchhand.toml, the user's or the project's, and their merge. Every table is optional, and a missing table or file gives each owner's defaults. The object is closed, so an unknown table or key is refused */
@summary("BenchhandConfig")
@id("https://benchhand.github.io/benchhand/contracts/config/benchhand.schema.json")
@extension("x-version", "0.3.0")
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
  }
);
