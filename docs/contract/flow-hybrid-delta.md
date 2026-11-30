# Flow contract delta for the hybrid phase model (proposal)

Status: proposal for the owner's review. Bead `bhn-db47`, 2026-11-30. **No file under `contracts/` is changed.** The changes below are made after the owner approves them, each in the task bead the [spec 001 amendment](../../specs/001-flow-engine-gate-policy/spec.md#2026-11-30-hybrid-amendment) lists. The decisions come from the council memo of 2026-11-30 and the owner's notes on `bhn-db47`. The evidence is the [replay](../phases/phase-hybrid-replay.md).

Semver follows [versioning.md](versioning.md): an optional field or a new enum value is a minor bump, a narrowing is a major one, and a new file starts at `0.1.0`, provisional. A contract that is planned but not yet on `main` takes its additions before it lands, and needs no bump.

## What is stored and what is derived

| Concept | Stored where | Derived from |
|---|---|---|
| Phase | nowhere: payloads only | the stage, the commitments and the profile (FR-066) |
| Per-phase view | the flow definition names it, and a payload carries its data | one server-side assessment (FR-067) |
| Commitment and its basis | `record/product` `flow.commitments` | not derived |
| Stale state | nowhere: payloads only | the commitment's basis hashes against the current bytes (FR-069) |
| Finding and disposition | `record/manufacturing-findings` | not derived |
| Accepted, not verified | a disposition status | not derived |
| Failed version | `record/manufacturing-findings` `failures`, append-only | not derived |
| Route and attempt count | nowhere: payloads only | the profile's route table and the failure history (FR-070) |
| Trial | `record/trial`, new | not derived |
| Profile identity | `record/product` `flow.definition` | not derived |

## Per file

### `contracts/flow/flow.tsp`: 0.2.0 to 0.3.0, minor, still provisional

All additions are optional, so the prototype fixture and any 0.2.0 flow stay valid. A flow without `phases` is the legacy profile: the engine derives no phase, and every human step asks.

- `phases?: FlowPhase[]`. A `FlowPhase` has:
  - `id`, `label`;
  - `view`, one of `obligations`, `risks_and_options`, `iterations_and_coverage`, `packets` and `trials`;
  - `stages`, a list of `Common.stage`;
  - `optional?`, true for Make and test.

  The phase is the projection's *input*. No record field holds a phase.
- `asks_user?: boolean` on `FlowSingleHumanGate` and `FlowStagedGate`, applying to the human step. Absent means true, the legacy behaviour (FR-074).
- `commitments?: FlowCommitments`, with `brief`, `approach`, `freeze` and `issue`, each holding:
  - `gate`, a `Records.Common.gate_id`;
  - `basis`, a list of basis selectors, such as `requirements`, `interfaces`, `verification`, `variant`, `runs` or `outputs` (FR-068).
- `expects?: {freeze: RunKind[], issue?: RunKind[]}`. A `RunKind` is the producer bundle kind (`cad`, `process`, `motion`, `drawings`, `assembly-access`, `stop-reaction` and so on). It is a string with a pattern, not an enum, so a provider can add a kind (FR-072).
- `finding_routes?: {prefix: string, activity: string}[]`, where `prefix` is the start of a `Common.finding_code`. Each activity names a stage and a role that the stage's `guides` declare (FR-070).
- **Loader rules**, which the schema can't express:
  - every stage sits in exactly one phase;
  - `asks_user: false` is refused on `design_freeze` and `release`;
  - a commitment names a declared gate;
  - a route's activity names a declared stage and role.
- **No schema change for the brief.** `gate_id` is a plain string, so the shipped hybrid flow adds a `brief` gate of kind `single-human` on the edge out of `specify`, beside that edge's guard.

### `contracts/flow/activation.tsp`: planned 0.1.0 (bead `bhn-sock`), no bump

- `GateActivation` and `StageCheckActivation` gain:
  - `commitments`, a list of `{kind, version, current}`;
  - `version.failed`, a boolean;
  - `version.expected_runs`, a list of `{kind, present, current, complete}`;
  - `version.results`, a list of `{obligation, outcome, accepted_not_verified}`;
  - `trials`, a list of `{requirement, revision, specimen, result}`;
  - `release_purpose.claims_trial_evidence`.
- The shipped `design_freeze` and `release` requirements read them, so the invariant is CEL data like every other requirement, not code.

### `contracts/flow/transition.tsp`: planned 0.1.0 (bead `bhn-p7y1`), no bump

- `TransitionPayload` gains:
  - `phase`, with its id and label, *derived*;
  - `commitments`, a list of `CommitmentState`;
  - `blockers`, a list of `{reason, owner}`, where `owner` is `agent` or `user`.
- A `CommitmentState` has:
  - `kind`, `version`, `decision`;
  - `state`, `current` or `stale`;
  - `changed`, a list of basis items;
  - `migrated`, a boolean.

  This is the stale state's only wire form ("Approved on v4 · 3 results changed since"). The record holds no stale flag.

### `contracts/flow/view.tsp`: new, 0.1.0, provisional

- `PhaseView` is the read-only payload of one phase's view. It holds:
  - `phase`, `view`, `blockers`, `commitments`;
  - `decisions_on_version`, the owner's decisions on the current version (memo, "Accepted findings");
  - `accepted_not_verified`;
  - `findings_by_route`.

  It also holds the view's own data: obligations with their verification method, risks and options, iterations and coverage, packets and their entry criteria, or trials.
- Which tool returns it is open. It's either spec 008's `flow.guide` or a new read tool of this spec. The page reads it and asks nothing.

### `contracts/record/product.tsp`: 1.1.0 to 1.2.0, minor

- `flow.definition?: {id, revision}`: the profile the record runs under. Absent means the pinned legacy profile (FR-075).
- `flow.commitments?: commitment[]`. Each `commitment` has:
  - `kind`, which is `brief`, `approach`, `freeze` or `issue`;
  - `version`, a `Common.version`;
  - `decision`, a `Common.decision`;
  - `basis`, a list of `{item, sha256}`;
  - `migrated_from?`, the legacy decision a migration took it from, which marks it unconfirmed.

  `flow.frozen` stays. Validation checks that a freeze commitment and `flow.frozen` name the same version and decision.
- `flow.make_and_test?: boolean`: the project's opt-in for the fifth phase.
- `flow.release_purpose?: {revision, claims_trial_evidence}` (FR-073).

### `contracts/record/manufacturing-findings.tsp`: 1.0.0 to 1.1.0, minor

This file already holds the lead's dispositions of producer findings, each bound to a producer bundle and its manifest sha256. The hybrid extends it rather than adding a second disposition record.

- `disposition.status` gains `accepted_not_verified`. With it, `requirement` and `decision` are required, by a validation rule, and the finding's outcome must be `unknown`. A disposition with that status on a `fail` is refused (FR-071).
- `failures?: {version, bundle, manifest_sha256, obligation}[]`, append-only: every failed result ever produced on a version. A rerun adds to it, and nothing removes from it. This is the failed-version ledger (FR-072).
- **Open.** The file name and its `hw/manufacturing/findings.yaml` path are narrower than their use, since access, motion and CAD findings go here too. Renaming either is a major bump, so it waits for a release boundary.

### `contracts/record/trial.tsp`: new, 0.1.0, provisional

- `hw/trials.yaml` holds `trials`, a list. Each trial has:
  - `id`, `revision`, `version`, `specimen`, `requirement`;
  - `conditions`, `observed`;
  - `result`, which is `pass`, `fail` or `inconclusive`;
  - `decision?`.
- A trial names a revision and a specimen. Geometry alone doesn't identify what was tested (memo, "The invariant"; DR-016).

### `contracts/record/requirements.tsp`: 1.0.0 to 1.1.0, minor

- `verification.trial?`, which is `freeze` or `issue`: the requirement calls for a trial before that commitment. Absent means no trial is due before issue. Method T alone doesn't make a trial due: the test project has 4 such requirements and no trial before freeze (replay, "Trials").

### `contracts/record/evidence-assessment.tsp`: 1.0.0 to 1.1.0, minor

- `accepted_not_verified?: obligation_id[]`: the obligations the assessment let through on an accepted unknown, so the freeze's evidence digest covers them and the view lists them.
- `missing_runs?: string[]`: the expected run kinds absent on the version.

### `contracts/record/policy.tsp`: planned 2.0.0 (bead `bhn-4hxg`) to 2.1.0, minor

- `gates.<id>.asks_user?: true`. A policy may make an agent-owned step ask, which adds assurance and needs no citation. Only `true` is allowed: a policy can't stop a step from asking.

### `contracts/record/decision.tsp`: 1.0.0 to 1.1.0, minor (the approvals spec owns it)

- A `gate_decision` gains `commitment?`, the commitment kind it records.
- A `design_decision` gains `accepts?: {requirement, obligation, version}`, for a decision that accepts an unknown as not verified.
- Both requested here, made in the approvals spec's contract task.

### No change

- `contracts/common/finding.tsp`: the finding shape stays, and the route and attempt count are derived.
- `contracts/flow/rules.tsp`: no new rule-list kind.
- `contracts/policy/contribution.tsp`: a contribution can add requirements to a commitment's gate as it can to any gate.

## Summary

| File | Kind | Version |
|---|---|---|
| `flow/flow.tsp` | phases, views, `asks_user`, commitments, expected runs, routes | 0.2.0 → 0.3.0, minor |
| `flow/activation.tsp` | the invariant's variables | planned 0.1.0 |
| `flow/transition.tsp` | phase, commitment state, blockers | planned 0.1.0 |
| `flow/view.tsp` | per-phase view payload | new 0.1.0 |
| `record/product.tsp` | profile identity, commitments, Make and test opt-in, release purpose | 1.1.0 → 1.2.0, minor |
| `record/manufacturing-findings.tsp` | `accepted_not_verified`, failure ledger | 1.0.0 → 1.1.0, minor |
| `record/trial.tsp` | trials | new 0.1.0 |
| `record/requirements.tsp` | `verification.trial` | 1.0.0 → 1.1.0, minor |
| `record/evidence-assessment.tsp` | accepted and missing runs | 1.0.0 → 1.1.0, minor |
| `record/policy.tsp` | `asks_user: true` per gate | planned 2.0.0 → 2.1.0, minor |
| `record/decision.tsp` | commitment kind, scoped acceptance | 1.0.0 → 1.1.0, minor |

No change is major, and only `record/trial.tsp` adds a document to `hw/`.
