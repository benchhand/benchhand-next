<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# Plan critique: Flow engine and gate policy

**Date**: 2026-11-28
**Feature**: [spec.md](spec.md)
**Plan**: [plan.md](plan.md)
**Verdict**: Proceed with updates.

## Executive summary

The prototype left stage moves and decisions to the agent. The new transition service gives that work one owner and tells the caller what to do after a refusal (`spec.md:17-30`). Keep that design. Resolve the release approval path, build dependencies, and Phase 2 evidence inputs before treating the plan as ready. This review covers the plan; the task graph is not yet available.

## Product lens

| ID | Severity | Category | Evidence and problem | Proposed fix |
| --- | --- | --- | --- | --- |
| C1 | High | Release journey; constitution IV | `spec.md:302,330`, `research.md:118-121,176-183`. The release condition sees only the current stage. The release gate sits on no edge, and the draft names no transition that records its human approval. At `release`, the plan cannot show how an open gate blocks packaging and gives the user a callable next step. | Define the terminal release approval step under `flow.transition`. Specify how the release stage check reads its human decision and supplies that transition when approval is absent. Test an unapproved record already at `release`. Keep the check in 001 and the packaging tool in its later spec. |
| C4 | Medium | Success measurement | `spec.md:302,392`, `quickstart.md:76-78`. SC-005 rejects defaults that FR-027 expressly accepts and resolves to `ask` at the two protected gates. | Split SC-005: reject explicit per-gate `auto` on either protected gate; accept a cited `default: auto` and prove both protected gates still need approval. |
| C6 | Medium | VOID recovery | `spec.md:286-287,319`, `research.md:136-142`. The spec says what reopens. Only research says when `flow.stage` moves back. Neither assigns the invocation of the engine's automatic VOID to the check producer or to a transition, so the timing of the stage change and next action is unclear. | Specify when a failing full check or MAJOR light review is processed by the transition service. State the stage after a VOID, the first next action, and the outcome when the same result is delivered again. Keep one transition writer. |

## Engineering lens

| ID | Severity | Category | Evidence and problem | Proposed fix |
| --- | --- | --- | --- | --- |
| C2 | High | Build dependencies | `plan.md:289,294,351-356`; spec 008 `plan.md:261`; spec 011 `plan.md:269`. 001 B3 waits for guide files from 008 B4, which waits for 001 B3's fragment names; 008 already has a fixture to proceed. 001 B8 and 011 B4 name each other as prerequisites, although both describe how to work before the final binding. A hard edge between whole features can stall the swaps. | Let B3 publish fragment names before guide files land. Put file presence checks in a guide integration task. Split 011's protocol from its stage-check swap: B8 uses the protocol or its declared signature and the swap bead `bhn-ibwg` depends on the real B8 implementation. |
| C7 | High | Phase 2 evidence inputs | `research.md:41-43`, `data-model.md:61-64,89-90`, `plan.md:296,340-341`. Selection, concept handoff, light review and critique facts need producers or readers. Some are deferred, yet the fixture requires them before freeze (`tests/fixtures/flow/prototype-412b5d9/flow.yaml:67,74,131-132,200-204`). Guarding a missing fact makes the rule well-typed; it does not supply the fact needed for SC-006. | Identify the Phase 2 source or read interface for each required fact. Feed schema-valid synthetic evidence through those interfaces in B10 while preserving the shipped rules. If a required interface lands later, identify the exact verification that waits for its swap. |
| C3 | Medium | Phase 3 tool binding | `plan.md:297,342-349`, `spec.md:338-361`. B11 makes descriptors, contracts and an API test explicit but assigns no task to bind the tool bodies. B11 waits for spec 24's registration even though the chain test needs only callable bodies and registration consumes the registry. | Give each 001-owned tool a binding task with acceptance through 011's chain, independent of MCP registration. Put 009's CLI invocation and 24's MCP registration downstream. Cover routing `policy.set` as admin in that acceptance. |
| C5 | Medium | Loader acceptance | `spec.md:263-271,390`, `research.md:79-84`. The strict YAML parse may stop on a structural error before independent CEL and cross-reference diagnostics can be collected. “Every issue” does not define what can be diagnosed after an invalid document prevents a location map. | Distinguish structural parse failure from aggregation over a parseable document. State which independent problems aggregate, with a case containing several invalid values that can still be located. Assign the parser-finding bridge (FR-042) to B2. |
| C8 | Low | Block coverage | `plan.md:288-346`, `spec.md:318,361`. FR-037 and FR-055 have no explicit block home. Their substance is shared with 008 and 011, but B11's API test does not say how it proves the shared builder and chain are the only routes or that gate evaluation works without the audit. | Mark FR-037 and FR-055 as dependency-backed B11 requirements and map them to the chain acceptance and audit-absent case. Mark FR-033 as already met on `main`. |

## Cross-lens assessment

- Split B5 into plain and human transitions, staged transitions, and VOID recovery tasks. B10 should exercise the public services after the real adapters land. Account for SC-006 and SC-011 separately from tests of the stubs.
- Constitution I and II fit the one transition entry point and generated contracts. The missing terminal approval path is a constitution IV problem (C1). The principle VI exception for `hw/` expires with the storage rename. Verify the phase gate on a real record copy as planned in `quickstart.md:166-176`.
- Spec 011 conformance: class `none` on `flow.transition`, the shared envelope, and the ban on audit as input are consistent. The tool descriptors are synchronous, so job rules do not apply. C1 and C3 cover the stage-check and binding seams. Descriptor ownership and provenance still need the settled corrections below. The security review covers file containment and freeze integrity.

## Settled corrections still missing from the draft

These are ledger verification results for analyze. The recorded decisions stand.

| Ledger items | What remains |
| --- | --- |
| 001-Q1, Q6 | Replace the approvals and selection epic waits with early contract or service dependencies. Keep the approved stub writer and the digest swap (`plan.md:290-297,452-459,494-499`). |
| 001-Q2, Q3, M10 | Move `flow.guide` ownership to 008 and declare `policy.set` as the tool name, separate from `benchhand policy set`. Require reporting every consulted file input and stamp policy contributions as providers (`spec.md:340-361`; 011 FR-049, FR-051). |
| 001-Q4, 007-M6 | Cite 007's service-class table. At tasks, link B6's swap to 007 B1 and use `scope.in_scope()`; an unknown class keeps every obligation in scope (`plan.md:292`; `research.md:153-158`). |
| 001-Q5, 007-M3, 005-M10 | Add the `FlowStage.outputs` requirement. B3 lists `product.yaml` for `ground`; `requirements.yaml`, `interfaces.yaml` and `verification.csv` for `specify`; and `assembly.yaml`, `bom.csv` and `parts/` for `layout`. Assign profile findings to a stage and keep IR-166 with 008's guide (`plan.md:216-217,311-316`; `spec.md:421`). |
| 003-M1, M2 | Name absent bytes and label collision as freeze refusals and cite 003's frozen-marker reader. Specify with 003 whether a check on an already-sealed version writes its own sealed bundle (`spec.md:328,334`; `research.md:197-205`). |
| 001-M4, 002-M1 to M4 | Drop `when` and name the adapter operation `eval`. 002 B8 writes the lists and bundles that 001 B3 references. Declare later facts as optional messages with `has()` guards. 001 validates source records and 002 validates activations (`spec.md:271,276`; `plan.md:310-316`; `research.md:41-43,91-94`). |

The critique extension's prerequisite helper is absent. The shared Spec Kit helper located the feature and available artifacts.
