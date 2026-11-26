import "@typespec/json-schema";

using TypeSpec.JsonSchema;

@jsonSchema
@baseUri("https://benchhand.github.io/benchhand/contracts/env/freecad-probe/")
namespace Env.FreecadProbe;

/** The result of the FreeCAD compatibility probe (ADR-0005): the FreeCAD found on the host, run headless, and judged against freecad-versions.toml. verdict says whether this FreeCAD can be used: a version on the list is not enough, it must also have run cleanly and imported every module benchhand needs. version_status says only what the list holds for the version. */
@summary("benchhand FreeCAD probe report")
@id("https://benchhand.github.io/benchhand/contracts/env/freecad-probe.schema.json")
@extension("x-version", "0.1.0")
model FreecadProbeReport {
  verdict: ProbeVerdict;

  /** The FreeCADCmd that was run; absent when none was found */
  executable?: string;

  found_via?: LookupSource;

  /** The version FreeCADCmd reported; absent when it could not be run or did not report one */
  @pattern("^[0-9]+\\.[0-9]+\\.[0-9]+$")
  version?: string;

  /** What freecad-versions.toml holds for version; absent when no version was read */
  version_status?: ListedStatus;

  /** Whether each module benchhand needs imported, by name. A module the report did not mention is false. Absent when FreeCADCmd could not be run or gave no report. */
  modules?: Record<boolean>;

  findings: DoctorFinding[];
}

/** One result of an environment check, in the shape env.doctor reports (plan section 8): a stable code, a severity and the fix. Unlike a record finding it is about the machine, not a file of the project. error blocks what needs the tool; warning and info never do. It lives in this contract until env.doctor needs it on its own. */
model DoctorFinding {
  /** Stable, and names the check, such as freecad.module_missing */
  @pattern("^[a-z][a-z0-9]*(\\.[a-z0-9_]+)+$")
  code: string;

  severity: "error" | "warning" | "info";

  @minLength(1)
  message: string;

  /** What fixes it */
  @minLength(1)
  action?: string;
}

/** supported: the version is listed as supported, FreeCADCmd exited 0, and every module benchhand needs imported. deprecated: the same, with the version listed as deprecated. unsupported: the version is unlisted or removed, its version could not be read, FreeCADCmd exited non-zero, or a module failed to import. absent: no FreeCAD was found. unknown: the version is unlisted, removed or unreadable and --allow-unsupported asked to go on, so no check that depends on FreeCAD may pass. */
union ProbeVerdict {
  "supported",
  "deprecated",
  "unsupported",
  "absent",
  "unknown",
}

/** What freecad-versions.toml holds for a version: its status, or unlisted when the version is not in the file. */
union ListedStatus {
  "supported",
  "deprecated",
  "removed",
  "unlisted",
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
    version_status: "supported",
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
