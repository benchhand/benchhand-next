// SPDX-FileCopyrightText: 2026 Sjors Robroek
//
// SPDX-License-Identifier: MPL-2.0

import "@typespec/json-schema";
import "./flow.tsp";
import "./activation.tsp";
import "../record/decision.tsp";
import "../record/manufacturing-selection.tsp";
import "../record/requirements.tsp";
import "../record/trial.tsp";
import "../record/verification-row.tsp";

using TypeSpec.JsonSchema;
using Flow.Activation;
using Flow.Flow;

@jsonSchema
@baseUri("https://benchhand.github.io/benchhand/contracts/flow/view/")
namespace Flow.View;

/** Provisional: the read-only data of one phase's view (spec 001, FR-067). The engine gives it from one server-side assessment of the version, so the page and the agent read the same blockers; the page reads it and asks nothing. The phase is derived on every read and never stored (FR-066). A view holds record fields and the profile's fixed labels only, never prose of its own. One variant per view of flow/flow's FlowPhaseView, told apart by view */
@summary("benchhand per-phase view data, provisional")
@id("https://benchhand.github.io/benchhand/contracts/flow/view.schema.json")
@extension("x-version", "0.1.0")
@extension("x-status", "provisional")
@oneOf
union PhaseView {
  ObligationsView,
  RisksAndOptionsView,
  IterationsAndCoverageView,
  PacketsView,
  TrialsView,
}

/** What every phase's view holds, beside its own data. An alias, so each variant holds the fields itself. Each variant's if/then holds its phase's view to the variant's own view */
alias PhaseViewCommon = {
  /** The phase the record shows, derived from the stage, the commitments and the profile (FR-066). Its view is the variant's view */
  phase: FlowPhase;

  // STUB(bhn-p7y1): blockers and commitments join once flow/transition's blockers and CommitmentState are on
  // main (docs/contract/flow-hybrid-delta.md, "contracts/flow/transition.tsp").

  /** The owner's decisions on the version the view assesses ("your decisions on this version") */
  decisions_on_version: OwnerDecision[];

  /** The result rows the assessment lets through on an accepted unknown: each row's accepted_not_verified is true and its outcome unknown (FR-071) */
  accepted_not_verified: ResultFacts[];

  /** The version's findings, grouped by their FindingFacts.activity, the activity the profile's route table gives each (FR-070). The builder groups them by that field, and routes none itself */
  findings_by_route: FindingsOfActivity[];
};

/** One of the owner's decision records, a gate decision or a design decision, as record/decision holds it */
@oneOf
union OwnerDecision {
  Records.Decision.gate_decision,
  Records.Decision.design_decision,
}

/** The findings that share one FindingFacts.activity. activity is absent for the findings that no route matches, whose FindingFacts.activity is absent */
model FindingsOfActivity {
  activity?: FlowActivity;

  @minItems(1)
  findings: FindingFacts[];
}

/** Brief: the obligations, with their verification method (FR-067) */
@extension("if", #{ required: #["phase"] })
@extension(
  "then",
  #{
    properties: #{
      phase: #{ properties: #{ view: #{ `const`: "obligations" } } },
    },
  }
)
model ObligationsView {
  @extension("const", "obligations")
  view: FlowPhaseView;

  ...PhaseViewCommon;

  /** hw/requirements.yaml, each requirement with its verification method. Absent until the document exists */
  requirements?: Records.Requirements.Requirements;

  /** The rows of hw/verification.csv. Empty until the document exists */
  verification: Records.VerificationRow.VerificationRow[];
}

/** Choose a design: the risks and the options (FR-067) */
@extension("if", #{ required: #["phase"] })
@extension(
  "then",
  #{
    properties: #{
      phase: #{ properties: #{ view: #{ `const`: "risks_and_options" } } },
    },
  }
)
model RisksAndOptionsView {
  @extension("const", "risks_and_options")
  view: FlowPhaseView;

  ...PhaseViewCommon;

  /** hw/requirements.yaml, each requirement with its risk. Absent until the document exists */
  requirements?: Records.Requirements.Requirements;

  /** The concept selection, whose candidates are the options. Absent until the document exists */
  selection?: Records.ManufacturingSelection.ManufacturingSelection;
}

/** Develop and verify: the iterations and the coverage (FR-067) */
@extension("if", #{ required: #["phase"] })
@extension(
  "then",
  #{
    properties: #{
      phase: #{
        properties: #{ view: #{ `const`: "iterations_and_coverage" } },
      },
    },
  }
)
model IterationsAndCoverageView {
  @extension("const", "iterations_and_coverage")
  view: FlowPhaseView;

  ...PhaseViewCommon;
  // STUB(bhn-1w2n): the iterations and the coverage join once FR-067 names the record data they read.
}

/** Issue a revision: the packets and their entry criteria (FR-067) */
@extension("if", #{ required: #["phase"] })
@extension(
  "then",
  #{
    properties: #{ phase: #{ properties: #{ view: #{ `const`: "packets" } } } },
  }
)
model PacketsView {
  @extension("const", "packets")
  view: FlowPhaseView;

  ...PhaseViewCommon;
  // STUB(bhn-1w2n): the packets and their entry criteria join once FR-067 names the record data they read.
}

/** Make and test: the trials (FR-067) */
@extension("if", #{ required: #["phase"] })
@extension(
  "then",
  #{
    properties: #{ phase: #{ properties: #{ view: #{ `const`: "trials" } } } },
  }
)
model TrialsView {
  @extension("const", "trials")
  view: FlowPhaseView;

  ...PhaseViewCommon;

  /** The trials of hw/trials.yaml, as the document holds them. Empty until the document exists */
  trials: Records.Trial.trial[];
}

const briefBeforeTheDocuments = #{
  view: "obligations",
  phase: #{
    id: "brief",
    label: "Brief",
    view: "obligations",
    stages: #[
      Records.Common.stage.ground,
      Records.Common.stage.intent,
      Records.Common.stage.specify
    ],
  },
  decisions_on_version: #[],
  accepted_not_verified: #[],
  findings_by_route: #[],
  verification: #[],
};

const issueARevisionOfV3 = #{
  view: "packets",
  phase: #{
    id: "issue",
    label: "Issue a revision",
    view: "packets",
    stages: #[Records.Common.stage.release],
  },
  decisions_on_version: #[],
  accepted_not_verified: #[
    #{
      check: "sweep.full",
      bundle: ".benchhand/sealed/checks/v3/assembly-access",
      obligation: "assembly.access@op:op-1",
      outcome: "unknown",
      due: true,
      in_scope: true,
      accepted_not_verified: true,
    }
  ],
  findings_by_route: #[],
};

@@example(PhaseView, briefBeforeTheDocuments);
@@example(PhaseView, issueARevisionOfV3);
@@example(ObligationsView, briefBeforeTheDocuments);
@@example(PacketsView, issueARevisionOfV3);
