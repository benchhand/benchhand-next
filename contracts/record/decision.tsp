// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

import "@typespec/json-schema";

using TypeSpec.JsonSchema;

@jsonSchema
@baseUri("https://benchhand.github.io/benchhand/contracts/record/decision/")
namespace Records.Decision;

/** The YAML front matter between the two --- lines at the top of a decision record; the Markdown body after it is kept verbatim and has no required sections. kind gate records a flow gate state (approved, provisional or void); kind design records a design decision (proposed, accepted, rejected or superseded). A decision cited as the approval of a freeze, an engineering change or the flow profile must be a gate decision with status approved or a design decision with status accepted */
@summary("benchhand decision record front matter (design/decisions/DR-###-<slug>.md)")
@id("https://benchhand.github.io/benchhand/contracts/record/decision.schema.json")
@extension("x-version", "1.3.0")
@extension(
  "oneOf",
  #[#{ $ref: "#/$defs/gate_decision" }, #{ $ref: "#/$defs/design_decision" }]
)
model Decision {
  id: Common.decision;
  kind: "gate" | "design";
  ...Record<unknown>;
}

/** The characters str.splitlines breaks a line at: LF, VT, FF, CR, U+001C to U+001E, NEL, LS and PS. The title pattern's padding classes and its not name this one set */
const lineBreaks = "\\n\\v\\f\\r\\u001c-\\u001e\\u0085\\u2028\\u2029";

/** One line of text: at least one character that isn't whitespace, and no line break of any kind */
@pattern("^[^${lineBreaks}]*[^${lineBreaks}\\t \\u00a0\\u1680\\u2000-\\u200a\\u202f\\u205f\\u3000\\ufeff][^${lineBreaks}]*$")
@extension("not", #{ pattern: "[${lineBreaks}]" })
scalar title extends string;

@minItems(1)
@uniqueItems
model decisions is Common.decision[];

@minItems(1)
model people is title[];

/** Who approved a gate and through which channel: app (an MCP App), form (a form elicitation), chat (the user's words in the conversation) or auto (the policy mode auto, without a human). Every channel but auto names who approved and quotes their words. manifest_sha256 is the sha256 of the sealed version manifest the approver saw, the bytes of the file a freeze records the same hash of (spec 005, FR-028); a gate decision whose approval carries it names its version. That the hash matches the sealed manifest of that version is a validation rule, not a schema rule (FR-029, FR-030) */
@extension("if", #{ properties: #{ channel: #{ `const`: "auto" } } })
@extension("then", #{ not: #{ required: #["quote"] } })
@extension("else", #{ required: #["by", "quote"] })
model approval {
  channel: approval_channel;
  by?: Common.text;
  quote?: Common.text;

  /** The sha256 of the sealed version manifest the approver saw */
  manifest_sha256?: Common.sha256;
}

@extension("x-inline", true)
union approval_channel {
  "app",
  "form",
  "chat",
  "auto",
}

/** A flow gate state. provisional: the fast checks passed and the flow may build on it until the full check and the human gate; approved: the gate is passed; void: a provisional or approved gate is withdrawn. An approved gate supersedes its provisional one, and a void supersedes what it withdraws. An approved gate carries its approval unless the policy mode of its gate is auto, which validation checks against design/policy.yaml. A provisional gate carries no approval, or one with channel auto: the engine records the provisional layout_freeze step itself (spec 001, FR-014 and FR-034). A void gate carries no approval. A decision that commits records the owner's commitment (spec 001, FR-069), so it is approved, in chat, and names who approved and quotes their words, each with at least one character that isn't whitespace (Common.nonblank_text), as the transition request's approval does; channel auto never commits. That by names the project owner (record/product's owner) is a validation rule, not a schema rule */
@extension("if", #{ properties: #{ status: #{ `const`: "void" } } })
@extension("then", #{ not: #{ required: #["approval"] } })
@extension(
  "allOf",
  #[
    #{
      `if`: #{ required: #["commits"] },
      then: #{
        required: #["approval"],
        properties: #{
          status: #{ `const`: "approved" },
          approval: #{
            required: #["by", "quote"],
            properties: #{
              channel: #{ `const`: "chat" },
              by: #{ $ref: "common.schema.json#/$defs/nonblank_text" },
              quote: #{ $ref: "common.schema.json#/$defs/nonblank_text" },
            },
          },
        },
      },
    },
    #{
      `if`: #{ properties: #{ status: #{ `const`: "provisional" } } },
      then: #{
        properties: #{
          approval: #{ properties: #{ channel: #{ `const`: "auto" } } },
        },
      },
    },
    #{
      `if`: #{ not: #{ required: #["version"] } },
      then: #{
        properties: #{
          approval: #{ not: #{ required: #["manifest_sha256"] } },
        },
      },
    }
  ]
)
model gate_decision {
  id: Common.decision;
  kind: "gate";
  title: title;
  date: Common.date;
  status: "approved" | "provisional" | "void";
  gate: Common.gate_id;

  /** The flow stage the gate belongs to */
  stage: Common.stage;

  /** The built version the gate decided on */
  version?: Common.version;

  /** The result files the gate decided on */
  @minItems(1)
  @uniqueItems
  evidence?: Common.project_path[];

  supersedes?: decisions;
  approval?: approval;

  /** The owner's commitment this decision records. Only a decision with this scope satisfies a commitment, and only for the kind, the version and the basis it names; an accepted decision with another scope, or none, authorizes no commitment */
  commits?: commitment_scope;
}

/** The four commitments of the hybrid flow profile, each an owner act on its gate (spec 001, FR-068): brief, the human step on the edge out of specify; approach, the layout_freeze human step; freeze, the design_freeze human step; issue, the release step */
union commitment_kind {
  "brief",
  "approach",
  "freeze",
  "issue",
}

/** What a commitment decision commits to: the commitment's kind, the version it is made on, and the sha256 of its basis, the named items with their sha256 that record/product's flow.commitments entry holds */
model commitment_scope {
  kind: commitment_kind;
  version: Common.version;
  basis: Common.sha256;
}

/** The one result row a decision accepts as not verified (spec 001, FR-071): the requirement, the obligation, the version, the sealed result bundle under .benchhand/sealed/, and result, the sha256 of that bundle's manifest. It covers that exact row and no rerun of it */
model acceptance_scope {
  requirement: Common.requirement_id;
  obligation: Common.obligation_id;
  version: Common.version;
  bundle: BundleManifest.sealed_bundle_path;
  result: Common.sha256;
}

/** A design decision. superseded names the decisions that replace it in superseded_by; no other status has superseded_by */
@extension("if", #{ properties: #{ status: #{ `const`: "superseded" } } })
@extension("then", #{ required: #["superseded_by"] })
@extension("else", #{ not: #{ required: #["superseded_by"] } })
model design_decision {
  id: Common.decision;
  kind: "design";
  title: title;
  date: Common.date;
  status: "proposed" | "accepted" | "rejected" | "superseded";
  superseded_by?: decisions;
  decision_makers?: people;
  consulted?: people;
  informed?: people;

  /** The unknown result this decision accepts as not verified. A decision that accepts results without it is an unscoped acceptance, which counts for no result */
  accepts?: acceptance_scope;

  /** The migrated decisions the owner confirms by this decision, which lifts their block on freeze and issue */
  confirms?: decisions;

  /** The prototype gate this decision recorded, kept by record migrate when it turns a prototype gate decision into a design decision (docs/contract/record-migration.md). Provenance only: it grants no consent, and the commitment a migration to the hybrid profile takes from it is unconfirmed (spec 001, FR-075). Only record migrate writes it; the engine only reads it, and its write boundary refuses it on any other write */
  migrated_gate?: migrated_gate;
}

/** A prototype gate, by the flow edge it approved: the stage it moved from and the stage it moved to */
model migrated_gate {
  from: Common.stage;
  to: Common.stage;
}

@@example(
  Decision,
  #{
    id: "DR-012",
    kind: "gate",
    title: "Provisional layout freeze of v3",
    date: "2026-11-22",
    status: "provisional",
    gate: "layout_freeze",
    stage: "layout",
    version: "v3",
    evidence: #["hw/checks/v3/assembly/result.json"],
  }
);
@@example(
  Decision,
  #{
    id: "DR-013",
    kind: "gate",
    title: "Layout freeze of v3",
    date: "2026-11-23",
    status: "approved",
    gate: "layout_freeze",
    stage: "layout",
    version: "v3",
    supersedes: #["DR-012"],
    approval: #{
      channel: "chat",
      by: "the user",
      quote: "Yes, freeze the layout.",
    },
  }
);
@@example(
  Decision,
  #{
    id: "DR-014",
    kind: "gate",
    title: "The approach of v3 agreed",
    date: "2026-11-24",
    status: "approved",
    gate: "layout_freeze",
    stage: "layout",
    version: "v3",
    supersedes: #["DR-012"],
    approval: #{
      channel: "chat",
      by: "A. Owner",
      quote: "Yes, that's the approach.",
    },
    commits: #{
      kind: "approach",
      version: "v3",
      basis: "5d41402abc4b2a76b9719d911017c592ae0f1e3b5c7f1fc2b2f9a6c1d3e4f5a6",
    },
  }
);
@@example(
  Decision,
  #{
    id: "DR-015",
    kind: "gate",
    title: "Design freeze of v3, on the manifest the owner saw",
    date: "2026-11-27",
    status: "approved",
    gate: "design_freeze",
    stage: "design_freeze",
    version: "v3",
    approval: #{
      channel: "app",
      by: "A. Owner",
      quote: "Freeze v3.",
      manifest_sha256: "0c4f2a9e7d3b1c5a8f6e2d4b9a7c3e1f5d8b2a6c4e9f1d3b7a5c8e2f4d6b9a1c",
    },
  }
);
@@example(
  Decision,
  #{
    id: "DR-020",
    kind: "design",
    title: "Access of op-1 accepted, not verified",
    date: "2026-11-25",
    status: "accepted",
    decision_makers: #["A. Owner"],
    accepts: #{
      requirement: "REQ-001",
      obligation: "assembly.access@op:op-1",
      version: "v3",
      bundle: ".benchhand/sealed/checks/v3/assembly-access",
      result: "9b74c9897bac770ffc029102a200c5de4c5e7d1f3a2b6c8d9e0f1a2b3c4d5e6f",
    },
  }
);
@@example(
  Decision,
  #{
    id: "DR-021",
    kind: "design",
    title: "The migrated layout freeze confirmed",
    date: "2026-11-26",
    status: "accepted",
    decision_makers: #["A. Owner"],
    confirms: #["DR-002"],
  }
);
@@example(
  Decision,
  #{
    id: "DR-024",
    kind: "design",
    title: "Layout freeze on v4",
    date: "2026-11-24",
    status: "accepted",
    decision_makers: #["the user"],
    migrated_gate: #{ from: Common.stage.layout, to: Common.stage.parts },
  }
);
@@example(
  Decision,
  #{
    id: "DR-003",
    kind: "design",
    title: "Press-fit pivot pins",
    date: "2026-10-26",
    status: "superseded",
    superseded_by: #["DR-004"],
  }
);
@@example(
  Decision,
  #{
    id: "DR-005",
    kind: "design",
    title: "Print the PETG parts in-house on a Bambu Lab H2D",
    date: "2026-11-18",
    status: "accepted",
    decision_makers: #["the user"],
  }
);
