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
@extension("x-version", "0.2.0")
@extension("x-status", "provisional")
model BenchhandConfig {
  /** The providers table, spec 010's provider settings: the manifests a file adds and the deadline overrides. A project's file may select among the providers the user's file authorized and lower their deadlines, but a manifest location it alone names stays unstarted until the user's file names it (spec 009, FR-061) */
  providers?: Provider.Settings.ProviderSettings;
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
  }
);
