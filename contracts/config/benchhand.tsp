// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

// benchhand.toml, the configuration file (spec 009, FR-061 to FR-063). Each table is another spec's settings
// model, and each lands as an additive minor version once that model has merged (plan, Contracts 1).

import "@typespec/json-schema";

using TypeSpec.JsonSchema;

@jsonSchema
@baseUri("https://benchhand.github.io/benchhand/contracts/config/benchhand/")
namespace Config.Benchhand;

/** Provisional: one benchhand.toml, the user's or the project's, and their merge. Every table is optional, and a missing table or file gives each owner's defaults. The object is closed, so an unknown table or key is refused */
@summary("benchhand configuration file, provisional")
@id("https://benchhand.github.io/benchhand/contracts/config/benchhand.schema.json")
@extension("x-version", "0.1.0")
@extension("x-status", "provisional")
model BenchhandConfig {}

@@example(BenchhandConfig, #{});
