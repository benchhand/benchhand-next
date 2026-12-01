// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

import "@typespec/json-schema";

using TypeSpec.JsonSchema;

@jsonSchema
@baseUri("https://benchhand.github.io/benchhand/contracts/record/manufacturing-findings/")
namespace Records.ManufacturingFindings;

/** The lead's dispositions of immutable producer findings. Each names the finding id and the exact producer bundle manifest it lives in; producer rows are never copied or edited here. The file is append-only: a later disposition of the same finding in the same bundle manifest supersedes an earlier one, and a rerun publishes a new bundle beside the old one, so it adds findings and never removes a fail. The activity that owns a finding is derived from its code by the flow profile's route table, and is not stored. Declining or waiving a finding never turns a mandatory fail or unknown into a pass: the original outcome is evaluated together with the permitted, scoped disposition */
@summary("benchhand finding dispositions (hw/manufacturing/findings.yaml)")
@id("https://benchhand.github.io/benchhand/contracts/record/manufacturing-findings.schema.json")
@extension("x-version", "1.1.0")
model ManufacturingFindings {
  dispositions: disposition[];
}

/** One disposition of one producer finding. An accepted_not_verified disposition accepts one unknown row as accepted, not verified: it names one requirement, one version, the result bundle with its manifest sha256 (producer), one obligation in that bundle, and the owner's decision. It counts only while that row reads unknown and the decision's scope names the same requirement, obligation, version, bundle and manifest sha256; the row still reads unknown, and the same obligation in another bundle stays unverified. A disposition with that status on a row that reads pass or fail is refused */
@extension(
  "allOf",
  #[
    #{
      `if`: #{ properties: #{ status: #{ `const`: "accepted_waiver" } } },
      then: #{ required: #["waiver", "decision"] },
      `else`: #{ not: #{ required: #["waiver"] } },
    },
    #{
      `if`: #{ properties: #{ status: #{ `const`: "declined" } } },
      then: #{ required: #["decision"] },
    },
    #{
      `if`: #{ properties: #{ status: #{ `const`: "resolved" } } },
      then: #{
        anyOf: #[
          #{ required: #["replacement_evidence"] },
          #{ required: #["decision"] }
        ],
      },
    },
    #{
      `if`: #{ properties: #{ status: #{ `const`: "accepted_not_verified" } } },
      then: #{
        required: #["requirement", "version", "obligation", "decision"],
      },
    }
  ]
)
model disposition {
  finding: Common.semantic_id;
  code?: Common.finding_code;
  producer: {
    /** the producer bundle directory, project-relative */
    bundle: Common.project_path;

    manifest_sha256: Common.sha256;
  };
  status:
    | "open"
    | "resolved"
    | "accepted_waiver"
    | "declined"
    | "accepted_not_verified";
  reason: Common.text;
  decision?: Common.decision;

  /** the built version the finding was given on */
  version?: Common.version;

  /** the requirement an accepted_not_verified disposition is scoped to */
  requirement?: Common.requirement_id;

  /** the obligation of the producer bundle whose row the disposition names */
  obligation?: Common.obligation_id;

  @minItems(1)
  @uniqueItems
  replacement_evidence?: Common.evidence_id[];

  waiver?: Common.waiver;
}

@@example(
  ManufacturingFindings,
  #{
    dispositions: #[
      #{
        finding: "overhang_1",
        producer: #{
          bundle: "hw/checks/v1/TST-0001",
          manifest_sha256: "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        },
        status: "accepted_waiver",
        reason: "trial print",
        decision: "DR-001",
        waiver: #{
          decision: "DR-001",
          subject: #{ PN: "TST-0001" },
          criterion: "creep",
          operating_envelope: "below 30 deg_C",
          until_change: "any load change",
          reason: "trial",
          consequence: "sag",
          authority: "lead",
        },
      }
    ],
  }
);

@@example(
  ManufacturingFindings,
  #{
    dispositions: #[
      #{
        finding: "access_op_1",
        code: "assembly.access.unknown",
        producer: #{
          bundle: "hw/checks/v2/assembly-access",
          manifest_sha256: "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
        },
        status: "accepted_not_verified",
        reason: "no tool reach model yet; the owner accepts the row unverified",
        decision: "DR-020",
        version: "v2",
        requirement: "REQ-001",
        obligation: "assembly.access@op:op-1",
      }
    ],
  }
);
