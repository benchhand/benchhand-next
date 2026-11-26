import "@typespec/json-schema";

using TypeSpec.JsonSchema;

@jsonSchema
@baseUri("https://benchhand.github.io/benchhand/contracts/env/doctor-finding/")
namespace Env.DoctorFinding;

/** One result of an environment check, in the shape env.doctor reports (plan section 8): a stable code, a severity and the fix. Unlike a record finding it is about the machine, not a file of the project. error blocks what needs the tool; warning and info never do. */
@summary("benchhand environment finding")
@id("https://benchhand.github.io/benchhand/contracts/env/doctor-finding.schema.json")
@extension("x-version", "1.0.0")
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

@@example(
  DoctorFinding,
  #{
    code: "freecad.module_missing",
    severity: "error",
    message: "FreeCAD 1.1.4 at /opt/freecad/bin/freecadcmd can't import TechDraw: No module named 'TechDraw'",
    action: "Install the complete FreeCAD bundle, or run `benchhand setup` to install a supported version.",
  }
);
