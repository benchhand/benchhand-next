// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

// The arguments and the payload of provider.trust, which `benchhand provider trust` runs (spec 009, FR-078;
// spec 010, FR-045 and FR-074). The entry it writes into the user's benchhand.toml is spec 010's
// Provider.Settings.PinnedManifest, in providers.manifests; this contract doesn't restate it.

import "@typespec/json-schema";
import "../provider/manifest.tsp";
import "../provider/protocol.tsp";
import "../tool/descriptor.tsp";

using TypeSpec.JsonSchema;

@jsonSchema
@baseUri("https://benchhand.github.io/benchhand/contracts/config/trust/")
namespace Config.Trust;

const providerTrustTool: Tool.Descriptor.ToolDescriptor = #{
  name: "provider.trust",
  title: "Trust a provider manifest",
  description: "Reads the provider manifest at one location and reports its name and the SHA-256 of its bytes. With consent and the SHA-256 the user saw, pins the location and that digest in the user's benchhand.toml, replacing a stale pin, and refuses without writing when the manifest's bytes no longer match. Needs a terminal. Starts, builds, installs and downloads nothing.",
  access: "admin",
  stage_gate_class: "none",
  execution_mode: "sync",
  phase: 4,
  annotations: #{
    read_only: false,
    destructive: false,
    idempotent: true,
    open_world: false,
  },
};

/** Provisional: the arguments of provider.trust, which benchhand provider trust runs (spec 009, FR-078). Without consent the call reads the manifest, reports its identity and writes nothing. With consent it carries the manifest_sha256 the user saw; the body rereads the manifest and refuses a different digest with provider.trust.manifest_changed and the new identity, writing nothing. The entry written is spec 010's Provider.Settings.PinnedManifest */
@summary("benchhand provider trust arguments, provisional")
@id("https://benchhand.github.io/benchhand/contracts/config/trust.schema.json")
@extension("x-version", "0.1.0")
@extension("x-status", "provisional")
@extension("x-tool", providerTrustTool)
@extension("x-tool-payload", ProviderTrustResult)
@extension(
  "if",
  #{ properties: #{ consent: #{ `const`: true } }, required: #["consent"] }
)
@extension("then", #{ required: #["manifest_sha256"] })
model ProviderTrustInput {
  /** The manifest location, as the user or the project's file wrote it; a relative location resolves from the project root */
  @minLength(1)
  location: string;

  /** The user confirmed at the prompt in a terminal, or gave --yes there */
  consent?: boolean = false;

  /** The SHA-256 of the manifest the user saw, ProviderTrustResult.manifest_sha256 of the reading call. Required with consent */
  manifest_sha256?: Provider.Protocol.Sha256;
}

/** The manifest's identity, and whether this call pinned it. written and already_trusted are never both true. previous_sha256 is present only when this call replaced a stale pin, so only with written */
@extension(
  "allOf",
  #[
    #{
      not: #{
        properties: #{
          written: #{ `const`: true },
          already_trusted: #{ `const`: true },
        },
        required: #["written", "already_trusted"],
      },
    },
    #{
      `if`: #{ required: #["previous_sha256"] },
      then: #{ properties: #{ written: #{ `const`: true } } },
    }
  ]
)
model ProviderTrustResult {
  /** The resolved location, shown with ~ for the home folder (FR-065) */
  @minLength(1)
  location: string;

  /** The manifest's provider name */
  name: Provider.Manifest.ProviderName;

  /** The SHA-256 of the manifest bytes this call read */
  manifest_sha256: Provider.Protocol.Sha256;

  /** Whether this call wrote the pinned entry into the user's benchhand.toml */
  written: boolean;

  /** Whether the user's benchhand.toml already pinned this location with this SHA-256 */
  already_trusted: boolean;

  /** The stale pin this call replaced, present only when it replaced one */
  previous_sha256?: Provider.Protocol.Sha256;
}

@@example(
  ProviderTrustInput,
  #{ location: "providers/cad/benchhand-provider.toml" }
);
@@example(
  ProviderTrustInput,
  #{
    location: "providers/cad/benchhand-provider.toml",
    consent: true,
    manifest_sha256: "0f1e2d3c4b5a69788796a5b4c3d2e1f00f1e2d3c4b5a69788796a5b4c3d2e1f0",
  }
);
@@example(
  ProviderTrustResult,
  #{
    location: "~/projects/lamp/providers/cad/benchhand-provider.toml",
    name: "cad",
    manifest_sha256: "0f1e2d3c4b5a69788796a5b4c3d2e1f00f1e2d3c4b5a69788796a5b4c3d2e1f0",
    written: false,
    already_trusted: false,
  }
);
@@example(
  ProviderTrustResult,
  #{
    location: "~/projects/lamp/providers/cad/benchhand-provider.toml",
    name: "cad",
    manifest_sha256: "0f1e2d3c4b5a69788796a5b4c3d2e1f00f1e2d3c4b5a69788796a5b4c3d2e1f0",
    written: false,
    already_trusted: true,
  }
);
@@example(
  ProviderTrustResult,
  #{
    location: "~/projects/lamp/providers/cad/benchhand-provider.toml",
    name: "cad",
    manifest_sha256: "0f1e2d3c4b5a69788796a5b4c3d2e1f00f1e2d3c4b5a69788796a5b4c3d2e1f0",
    written: true,
    already_trusted: false,
    previous_sha256: "9a1f3c5e7b9d1f3a5c7e9b1d3f5a7c9e1b3d5f7a9c1e3b5d7f9a1c3e5b7d9f1a",
  }
);
