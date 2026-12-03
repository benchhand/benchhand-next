// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

import "@typespec/json-schema";
import "../provider/protocol.tsp";

using TypeSpec.JsonSchema;

@jsonSchema
@baseUri("https://benchhand.github.io/benchhand/contracts/cel/settings/")
namespace Cel.Settings;

/** Provisional: spec 002's CEL settings: the bounds the CEL pipeline reads and runs within (CelLimits), and the development build of the compile tool. Past a bound the pipeline refuses with cel.limit.exceeded. config/benchhand composes only CelLimits into benchhand.toml, as its cel table, so neither the user's nor the project's benchhand.toml can set celcheck_path */
@summary("benchhand CEL settings, provisional")
@id("https://benchhand.github.io/benchhand/contracts/cel/settings.schema.json")
@extension("x-version", "0.2.0")
@extension("x-status", "provisional")
model CelSettings {
  ...CelLimits;

  /** A development build of the compile tool, an absolute path. The environment variable BENCHHAND_CELCHECK overrides it. It has no default */
  celcheck_path?: Provider.Protocol.AbsPath;
}

/** The bounds of the cel table, each a positive integer that takes its default when unset and is the limit registry's entry cel.<field>. They are the only part of the cel table that config/benchhand composes into benchhand.toml, so no benchhand.toml names a compile tool */
model CelLimits {
  /** The largest rule-list source, in bytes */
  @minValue(1)
  max_source_bytes?: integer = 262144;

  /** The largest bundle, manifest or descriptor set, in bytes */
  @minValue(1)
  max_artifact_bytes?: integer = 4194304;

  /** The deepest JSON nesting the pipeline reads */
  @minValue(1)
  max_json_depth?: integer = 64;

  /** The deepest expression nesting the pipeline checks */
  @minValue(1)
  max_expression_depth?: integer = 64;

  /** The longest one compile may run, in seconds */
  @minValue(1)
  compile_timeout_seconds?: integer = 10;

  /** The most the compile tool may write to its output, in bytes */
  @minValue(1)
  max_output_bytes?: integer = 1048576;

  /** The most the compile tool may write to its error stream, in bytes */
  @minValue(1)
  max_error_bytes?: integer = 65536;

  /** The most authored text a finding may show, in bytes: an explanation's result, or a design-parameter rule's message */
  @minValue(1)
  max_authored_text_bytes?: integer = 1024;
}

@@example(CelSettings, #{});
@@example(
  CelSettings,
  #{
    max_source_bytes: 131072,
    max_artifact_bytes: 2097152,
    max_json_depth: 32,
    max_expression_depth: 32,
    compile_timeout_seconds: 20,
    max_output_bytes: 524288,
    max_error_bytes: 32768,
    max_authored_text_bytes: 512,
    celcheck_path: "/home/dev/benchhand/tools/celcheck/benchhand-celcheck",
  }
);
