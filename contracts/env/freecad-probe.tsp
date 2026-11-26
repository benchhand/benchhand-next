import "@typespec/json-schema";

using TypeSpec.JsonSchema;

@jsonSchema
@baseUri("https://benchhand.github.io/benchhand/contracts/env/freecad-probe/")
namespace Env.FreecadProbe;

/** The result of the FreeCAD compatibility probe (ADR-0005): the FreeCAD found on the host, run headless, and judged against freecad-versions.toml. verdict is about the version alone; a module the probe could not import is an error among the findings. */
@summary("benchhand FreeCAD probe report")
@id("https://benchhand.github.io/benchhand/contracts/env/freecad-probe.schema.json")
@extension("x-version", "1.0.0")
model FreecadProbeReport {
  verdict: ProbeVerdict;

  /** The FreeCADCmd that was run; absent when none was found */
  executable?: string;

  found_via?: LookupSource;

  /** The version FreeCADCmd reported; absent when it could not be run or did not report one */
  @pattern("^[0-9]+\\.[0-9]+\\.[0-9]+$")
  version?: string;

  /** Whether each module benchhand needs imported, by name; absent when FreeCADCmd could not be run */
  modules?: Record<boolean>;

  findings: DoctorFinding.DoctorFinding[];
}

/** supported: on the list as supported. deprecated: on the list as deprecated. unsupported: not on the list, listed as removed, or its version could not be read. absent: no FreeCAD was found. unknown: unsupported, but --allow-unsupported asked to go on, so no check that depends on FreeCAD may pass. */
union ProbeVerdict {
  "supported",
  "deprecated",
  "unsupported",
  "absent",
  "unknown",
}

/** Which place of the lookup order found it: the FREECADCMD variable, benchhand's managed install, PATH, the macOS app bundle, ~/.local/bin or the Windows Program Files. */
union LookupSource {
  "environment",
  "managed",
  "path",
  "macos-app",
  "home-link",
  "program-files",
}

@@example(
  FreecadProbeReport,
  #{
    verdict: "supported",
    executable: "/Applications/FreeCAD.app/Contents/Resources/bin/freecadcmd",
    found_via: "macos-app",
    version: "1.1.4",
    modules: #{ Part: true, Import: true, TechDraw: true },
    findings: #[
      #{
        code: "freecad.ok",
        severity: "info",
        message: "FreeCAD 1.1.4 at /Applications/FreeCAD.app/Contents/Resources/bin/freecadcmd is supported.",
      }
    ],
  }
);
@@example(
  FreecadProbeReport,
  #{
    verdict: "absent",
    findings: #[
      #{
        code: "freecad.absent",
        severity: "error",
        message: "No FreeCAD was found: FREECADCMD is not set, and neither the managed install, PATH nor the standard install places have one.",
        action: "Run `benchhand setup` to install a supported FreeCAD (1.1.4), or set FREECADCMD.",
      }
    ],
  }
);
