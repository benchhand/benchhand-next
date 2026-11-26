import "@typespec/json-schema";

using TypeSpec.JsonSchema;

@jsonSchema
@baseUri("https://benchhand.github.io/benchhand/contracts/env/freecad-versions/")
@extension(
  "x-keyword-order",
  #["properties", "required", "additionalProperties", "items", "minItems"]
)
namespace Env.FreecadVersions;

/** freecad-versions.toml (ADR-0005): every FreeCAD version benchhand knows, with its status and the download of each platform. The managed download offers only a supported version. A host FreeCAD must be a supported or deprecated one; a removed version stays listed so that the probe can name it. A new version is qualified in CI and added in a release. */
@summary("benchhand freecad-versions.toml")
@id("https://benchhand.github.io/benchhand/contracts/env/freecad-versions.schema.json")
@extension("x-version", "0.1.0")
model FreecadVersions {
  @minItems(1)
  versions: FreecadVersion[];
}

/** supported: offered for the managed download and accepted on the host. deprecated: accepted with a warning, no longer offered. removed: refused. */
union VersionStatus {
  "supported",
  "deprecated",
  "removed",
}

/** An operating system and CPU architecture. The architecture is the name the OS gives it: arm64 on macOS, aarch64 on Linux. */
union PlatformName {
  "macos-arm64",
  "macos-x86_64",
  "linux-x86_64",
  "linux-aarch64",
  "windows-x86_64",
}

/** What the download is, and so how it is unpacked. appimage is extracted with its own --appimage-extract, dmg is mounted and its .app copied, 7z and zip are extracted into the install directory. */
union ArchiveKind {
  "appimage",
  "dmg",
  "7z",
  "zip",
}

@pattern("^[0-9a-f]{64}$")
scalar ArchiveSha256 extends string;

model FreecadVersion {
  /** The three-part version FreeCADCmd reports, as in 1.1.4 */
  @pattern("^[0-9]+\\.[0-9]+\\.[0-9]+$")
  version: string;

  status: VersionStatus;

  /** The page of the release the downloads and their checksums come from */
  @pattern("^https://[^ ]+$")
  release_url: string;

  /** One entry for each platform the release has a download for, with no platform twice */
  @minItems(1)
  platforms: FreecadPlatform[];
}

model FreecadPlatform {
  name: PlatformName;
  kind: ArchiveKind;

  /** Where the file is downloaded from. The sha256 is what makes the download trustworthy, and it is checked before anything is unpacked. */
  @pattern("^https?://[^ ]+$")
  url: string;

  /** The sha256 of the downloaded file, from the release's own checksum file */
  sha256: ArchiveSha256;
}

@@example(
  FreecadVersions,
  #{
    versions: #[
      #{
        version: "1.1.4",
        status: "supported",
        release_url: "https://github.com/FreeCAD/FreeCAD/releases/tag/1.1.4",
        platforms: #[
          #{
            name: "macos-arm64",
            kind: "dmg",
            url: "https://github.com/FreeCAD/FreeCAD/releases/download/1.1.4/FreeCAD_1.1.4-macOS-arm64-py311.dmg",
            sha256: "071343b4abb70492b75c973f41eaf1d2528f9b9c7ea018d22a4f46ae14d27ac0",
          },
          #{
            name: "linux-x86_64",
            kind: "appimage",
            url: "https://github.com/FreeCAD/FreeCAD/releases/download/1.1.4/FreeCAD_1.1.4-Linux-x86_64-py311.AppImage",
            sha256: "f6dc6ba676e5ac96a565ebc8d657232f94c6158e85b4352141bd1a46f6b43434",
          }
        ],
      },
      #{
        version: "1.0.2",
        status: "deprecated",
        release_url: "https://github.com/FreeCAD/FreeCAD/releases/tag/1.0.2",
        platforms: #[
          #{
            name: "windows-x86_64",
            kind: "7z",
            url: "https://example.com/freecad/FreeCAD_1.0.2-Windows-x86_64.7z",
            sha256: "a3c1f0e29b8d47c6a5e2d1b0938f7e6c5d4a3b2c1e0f9a8b7c6d5e4f3a2b1c0d",
          }
        ],
      }
    ],
  }
);
