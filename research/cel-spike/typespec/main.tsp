// Minimal activation types for the CEL spike, mirroring the examples in docs/design-plan.md section 5.
// Not the real flow, policy or envelope contracts (another lane writes those).
// The @field numbers are only for the protobuf route; the JSON Schema emitter ignores them.
import "@typespec/json-schema";
import "@typespec/protobuf";

using Protobuf;
using TypeSpec.JsonSchema;

@jsonSchema
@package({ name: "bh.act" })
namespace Act;

model Check {
  @field(1) id: string;
  @field(2) status: "pass" | "fail" | "unknown";
  @field(3) detail?: string;
}

model Version {
  @field(1) id: string;
  @field(2) fast_checks: Check[];
  @field(3) created_at: string;
  @field(4) tags: string[];
  @field(5) mass_g: float64;
  @field(6) revision: int32;
}

model HumanGate {
  @field(1) approved: boolean;
  @field(2) decided_at?: string;
}

model Policy {
  @field(1) mode: "ask" | "chat" | "auto";
}

model Answer {
  @field(1) present: boolean;
  @field(2) text?: string;
}

model StageInfo {
  @field(1) id: string;
  @field(2) order: int32;
}

model Part {
  @field(1) id: string;
  @field(2) process: string;
  @field(3) operation: string;
  @field(4) material: string;
  @field(5) mass_g: float64;
  @field(6) count: int32;
  @field(7) tags: string[];
  @field(8) note?: string;
}

model Project {
  @field(1) rigor: "standard" | "regulated";
  @field(2) name: string;
}

model Item {
  @field(1) id: string;
  @field(2) kind: "part" | "drawing" | "interface";
  @field(3) fingerprint: string;
  @field(4) approved_fingerprint?: string;
}

/** The variables a gate's `requires` expressions see. */
model GateActivation {
  @field(1) version: Version;
  @field(2) full_check: Check;
  @field(3) prev_human_gate: HumanGate;
  @field(4) policy: Policy;
  @field(5) answer: Answer;
}

/** The variables a `void_scope` expression sees. */
model VoidActivation {
  @field(1) stages: StageInfo[];
  @field(2) void_stage: StageInfo;
}

/** The variables an ordered rule list's `when` expressions see. */
model RuleActivation {
  @field(1) stage: string;
  @field(2) iteration: "draft" | "commit" | "release";
  @field(3) part: Part;
  @field(4) parts: Part[];
  @field(5) version: Version;
  @field(6) policy: Policy;
  @field(7) project: Project;
}

/** The variables of the rule that selects the items an approval no longer covers (ADR-0019). */
model ApprovalActivation {
  @field(1) stage: string;
  @field(2) items: Item[];
}
