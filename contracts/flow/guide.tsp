// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

// The input of flow.guide and the tool entry of its payload (spec 008, FR-014 to FR-016, FR-018, FR-032;
// data-model.md, "Guide request and guide payload"; lead decision 001-Q2 / 008-Q1). Spec 008 owns the request,
// the payload and the descriptor. GuidePayload and the flowGuideTool descriptor join in later versions.

import "@typespec/json-schema";
import "../tool/descriptor.tsp";

using TypeSpec.JsonSchema;

@jsonSchema
@baseUri("https://benchhand.github.io/benchhand/contracts/flow/guide/")
namespace Flow.Guide;

/** Provisional: the arguments of flow.guide. The object is closed. role holds no pattern, because the flow's role names are data in flow.yaml, and a copy of the FlowGuides key pattern would be a second source */
@summary("benchhand guide request, provisional")
@id("https://benchhand.github.io/benchhand/contracts/flow/guide.schema.json")
@extension("x-version", "0.1.0")
@extension("x-status", "provisional")
model GuideRequest {
  /** An agent profile, such as cad-part-designer. The service refuses a role that the flow doesn't name */
  @minLength(1)
  role?: string;

  /** One item of the record, such as a part number or a concept variant. The service refuses a unit that the record doesn't hold */
  @minLength(1)
  unit?: string;
}

/** A tool relevant now, with its note */
model GuideTool {
  tool: Tool.Descriptor.ToolName;

  /** The note from guides/tools.md */
  @minLength(1)
  note: string;
}

@@example(GuideRequest, #{});
@@example(GuideRequest, #{ role: "cad-part-designer", unit: "PN-0001" });
@@example(
  GuideTool,
  #{
    tool: "env.doctor",
    note: "Run it first when a provider or FreeCAD is missing.",
  }
);
