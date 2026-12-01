// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

import "@typespec/json-schema";
import "../common/finding.tsp";

using TypeSpec.JsonSchema;

@jsonSchema
@baseUri("https://benchhand.github.io/benchhand/contracts/provider/manifest/")
@extension(
  "x-keyword-order",
  #[
    "properties",
    "required",
    "additionalProperties",
    "items",
    "minItems",
    "uniqueItems"
  ]
)
namespace Provider.Manifest;

/** A provider's manifest, benchhand-provider.toml: its name and version, the protocol version and kinds it serves, its hooks, how to start it (command, environment, timeouts), what it needs, and its CLI. */
@summary("benchhand-provider.toml")
@id("https://benchhand.github.io/benchhand/contracts/provider/manifest.schema.json")
@extension("x-version", "1.1.0")
@extension("x-keyword-order", #["additionalProperties", "required"])
model Manifest {
  @pattern("^[a-z][a-z0-9-]{1,63}$")
  name: string;

  version: string;
  summary?: string;
  protocol: {
    @minValue(1)
    min: integer;

    @minValue(1)
    max: integer;
  };

  @minItems(1)
  @uniqueItems
  kinds: Protocol.HookKind[];

  @minItems(1)
  hooks: Protocol.HookDecl[];

  resident?: boolean = false;

  @minItems(1)
  command: @minLength(1) scalar extends string[];

  @doc("Seconds per hook method, e.g. {\"solver/solve\": 3600}.")
  timeouts?: Record<ManifestTimeoutsValue>;

  @oneOf
  environment:
    | {
        kind: "uv";
        `requires-python`: string;
        dependencies: string[];
      }
    | {
        kind: "freecad";

        /** The FreeCAD addons the provider needs, each pinned to a full commit id */
        @minItems(1)
        @uniqueItems
        addons?: FreecadAddon[];

        /** The hashed lock of the pure-Python dependencies the addons need: a requirements file with a hash for every package */
        lock?: EnvironmentLock;
      }
    | {
        kind: "system";
      };

  needs: Protocol.Needs;
  cli?: {
    @pattern("^[a-z][a-z0-9-]*$")
    name: string;

    summary: string;
  }[];
}

@extension("x-inline", true)
@minValue(1)
scalar ManifestTimeoutsValue extends integer;

/** An https URL with a nonempty host, an optional port and no userinfo, so it can't carry credentials. No backslash or whitespace appears anywhere: a URL parser reads a backslash as a / and could then find userinfo in what looks like the path. The pattern leaves control characters to the not, which refuses a C0 or C1 control (U+0000 to U+001F, U+007F to U+009F) anywhere, a final newline included */
@pattern("^https://[^/?#@: \\u00a0\\u1680\\u2000-\\u200a\\u2028\\u2029\\u202f\\u205f\\u3000\\ufeff\\\\]+(:[0-9]{1,5})?([/?#][^ \\u00a0\\u1680\\u2000-\\u200a\\u2028\\u2029\\u202f\\u205f\\u3000\\ufeff\\\\]*)?$")
@extension("not", #{ pattern: "[\\u0000-\\u001f\\u007f-\\u009f]" })
scalar HttpsUrl extends string;

/** A full git commit id, 40 lowercase hex digits. The not refuses a final newline, which a pattern's $ admits in some engines */
@pattern("^[0-9a-f]{40}$")
@extension("not", #{ pattern: "[\\u0000-\\u001f\\u007f]" })
scalar GitCommitId extends string;

/** A FreeCAD addon pinned to one commit of its repository */
model FreecadAddon {
  /** The addon's git repository */
  url: HttpsUrl;

  /** The full commit id, never a branch, a tag or an abbreviated id */
  commit: GitCommitId;
}

/** A lock file in the provider package and the sha256 of its bytes. The environment builder checks the bytes against sha256 before it installs */
model EnvironmentLock {
  /** The lock file, relative to the provider package root, not the project root: / separators, no leading /, no .. segment and no drive letter */
  path: Common.Finding.ProjectPath;

  /** The SHA-256 of exactly the lock file's bytes */
  sha256: Protocol.Sha256;
}

@@example(
  Manifest,
  #{
    name: "kernel-build123d",
    version: "1.0.0",
    protocol: #{ min: 1, max: 1 },
    kinds: #["kernel"],
    hooks: #[
      #{ kind: "kernel", id: "build" },
      #{ kind: "kernel", id: "export" },
      #{ kind: "kernel", id: "inspect" }
    ],
    resident: false,
    command: #["python", "-m", "benchhand_kernel_build123d"],
    environment: #{
      kind: "uv",
      `requires-python`: ">=3.12,<3.13",
      dependencies: #[
        "build123d==0.13.0",
        "cadquery-ocp-novtk==8.0.1.1.0",
        "bd_warehouse==0.4.0",
        "benchhand-provider"
      ],
    },
    needs: #{ freecad: false, chromium: false, network: false },
    cli: #[#{ name: "probe", summary: "Check the build123d environment." }],
  }
);

@@example(
  Manifest,
  #{
    name: "cad-app-freecad",
    version: "1.0.0",
    protocol: #{ min: 1, max: 1 },
    kinds: #["cad-app"],
    hooks: #[
      #{ kind: "cad-app", id: "drawing" },
      #{ kind: "cad-app", id: "unfold" }
    ],
    command: #[
      "freecadcmd",
      "-c",
      "import benchhand_cad_app_freecad; benchhand_cad_app_freecad.main()"
    ],
    environment: #{
      kind: "freecad",
      addons: #[
        #{
          url: "https://github.com/shaise/FreeCAD_SheetMetal",
          commit: "5c2a6d3e9f0b1a4c7d8e2f3a6b9c0d1e4f5a7b8c",
        },
        #{
          url: "https://github.com/shaise/FreeCAD_FastenersWB",
          commit: "e1f0d9c8b7a6958473625140f9e8d7c6b5a49382",
        }
      ],
      lock: #{
        path: "locks/addons.requirements.txt",
        sha256: "9f2b6c1e8a4d7035b2e9c6f1a8d4b7e0c3f6a9d2b5e8c1f4a7d0b3e6c9f2a5d8",
      },
    },
    needs: #{ freecad: true, chromium: false, network: false },
  }
);
