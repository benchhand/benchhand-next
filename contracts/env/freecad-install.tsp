import "@typespec/json-schema";

using TypeSpec.JsonSchema;

@jsonSchema
@baseUri("https://benchhand.github.io/benchhand/contracts/env/freecad-install/")
namespace Env.FreecadInstall;

/** What the managed download installed (ADR-0005), kept as install.json in the install directory under benchhand's cache directory. It is written last, so a directory without it is an install that didn't finish. */
@summary("benchhand managed FreeCAD install record")
@id("https://benchhand.github.io/benchhand/contracts/env/freecad-install.schema.json")
@extension("x-version", "1.0.0")
model FreecadInstall {
  @pattern("^[0-9]+\\.[0-9]+\\.[0-9]+$")
  version: string;

  platform: FreecadVersions.PlatformName;
  kind: FreecadVersions.ArchiveKind;

  /** Where the file was downloaded from */
  url: string;

  /** The sha256 the downloaded file had before it was unpacked */
  sha256: FreecadVersions.ArchiveSha256;

  /** FreeCADCmd inside the install directory, relative to it, with / separators. It names no drive and no .. component, so it can't leave the directory. */
  @minLength(1)
  @pattern("^[^/\\\\:][^\\\\:]*$")
  @extension("not", #{ pattern: "(^|/)\\.\\.(/|$)" })
  freecadcmd: string;

  installed_at: Jobs.Job.Timestamp;
}

@@example(
  FreecadInstall,
  #{
    version: "1.1.4",
    platform: "macos-arm64",
    kind: "dmg",
    url: "https://github.com/FreeCAD/FreeCAD/releases/download/1.1.4/FreeCAD_1.1.4-macOS-arm64-py311.dmg",
    sha256: "071343b4abb70492b75c973f41eaf1d2528f9b9c7ea018d22a4f46ae14d27ac0",
    freecadcmd: "FreeCAD.app/Contents/Resources/bin/freecadcmd",
    installed_at: "2026-11-30T09:12:44+00:00",
  }
);
