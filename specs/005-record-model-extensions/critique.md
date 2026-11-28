<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek
SPDX-License-Identifier: MPL-2.0
-->

# Plan critique: Record model extensions

**Verdict: proceed with updates, not implementation.** The spec gives downstream tools a reason to use each record addition. The quantity contract can land independently. Fix the compatibility and fidelity contradictions before accepting the plan. This is a plan review; it does not assess task beads or implementation.

**Reviewed**: [spec](spec.md), [plan](plan.md), [research](research.md), [data model](data-model.md), and [quickstart](quickstart.md), against the constitution, design plan, cross-spec ledger, and spec 011 at `95509e6b`. The critique prompt was available; its setup script was absent, so the repository's common prerequisite script located the plan.

## Findings

| ID | Lens | Severity | Location | Finding | Fix |
| --- | --- | --- | --- | --- | --- |
| C1 | Both | High | `spec.md:491–497`, `spec.md:544–545`, `plan.md:235–236` | The plan promises unchanged validity but knowingly narrows it. | Decide and document the compatibility boundary, then test it in each relevant validator. |
| C2 | Both | High | `spec.md:391–401`, `data-model.md:72–77`, `research.md:145–156` | The planned predicate clears F3 without the envelope the spec requires. | Define evidence states and their effect on a fidelity reading. |
| C3 | Both | Medium | `spec.md:413–424`, `research.md:170–185` | Supplier revision and measured-evidence rules don't agree across artifacts. | State the compatibility case, admissibility rules and same-rank selection. |
| C4 | Engineering | Medium | `spec.md:516–517`, `spec.md:531–532`, `spec.md:654–656`, `research.md:114–123` | Comparison has no defined overlap outcome or workable near-zero rounding criterion. | Define the numeric domain, interval outcomes and tolerance cases. |
| C5 | Engineering | Medium | `spec.md:383–384`, `plan.md:299–304` | The profile block couples independent deliverables and claims a guide test another spec owns. | Split B9 and put the prose acceptance where the guide ships. |
| C6 | Engineering | Medium | `spec.md:681–684`, `spec.md:821–827`, `plan.md:209–221`, `plan.md:261`, `plan.md:334` | The Phase 3 tool boundary lacks requirements for its arguments, payloads and complete input reporting. | Specify all descriptors and ownership, and put registration after generation. |
| C7 | Product | Medium | `spec.md:481–483`, `data-model.md:154–174` | Annotation regeneration has no entry identity or orphan-edit rule. | Define the edit keys and conflict behavior now; leave derivation to Phase 4. |
| C8 | Both | Medium | `spec.md:352–380`, `spec.md:582–602`, `plan.md:251–261` | Settled per-part FDM settings and appearance fields have no requirement or plan block. | Add the record-only contract work and name the consuming specs. |

### C1 — Dimension validation changes what the record accepts

FR-046 and SC-009 say every previously valid record stays valid. FR-060 and B2 let the runtime reject an existing quantity with a listed but wrong-dimension unit. Hiding the rule from the breaking checker as an annotation doesn't make the behavior additive. The Python-only keyword also leaves generated Ajv validation unspecified (constitution II; `docs/adr/0017-contracts.md:29–39`).

**Fix:** Separate the compatible alias move from the B2 tightening. At analyze, reconcile FR-044, FR-046, FR-053, FR-060, SC-009 and SC-010 with the applicable pre-release or migration policy. Specify the verdict across Python and generated validators and how they derive it from the same TypeSpec contract. Add a prior-valid, wrong-dimension fixture that records the intended verdict at each boundary.

### C2 — A dimension source alone can clear F3

FR-012 requires both envelope geometry and a dimension source; the data model and R8 grant `F3-envelope` from the citation alone. They also grant `F3-as-bought` whenever `step` is present, even though R8's check can find changed bytes. FR-015 permits a URL and digest without local bytes; that case differs from a recorded local artifact which is corrupt or required but missing.

**Fix:** Replace the predicate with a decision table for absent envelope, missing dimension source, URL-only STEP, local STEP with a mismatch, and required-but-missing STEP. Identify the existing record evidence that establishes an envelope. Require the fidelity consumer to use the findings alongside the derived basis rather than clear a part from a contradictory basis alone. Add the absent-envelope case to SC-003.

### C3 — Supplier calibration rules disagree on admissible evidence

FR-018 requires revision for supplier calibration; R9 requires it only without `samples`, to keep older records valid. R9 also equates every non-supplier source with measured data, but `contracts/record/common.tsp:248–260` includes `estimate`, `calculation` and `guideline`. FR-022 ranks tiers but says nothing about two matching records in the same tier.

**Fix:** State the legacy supplier exception or revise the compatibility promise. Define measured eligibility independently of the source not being `supplier`, and say whether an ambiguous same-tier selection is refused or has a deterministic tie rule. B5 should cover these cases along with the precedence and supplier label.

### C4 — Quantity comparison and tolerance are underspecified

FR-049 admits closed intervals. FR-056 promises comparison without saying how to handle overlapping intervals, or a scalar inside an interval. SC-011's relative tolerance is undefined at zero and not workable for all inputs with R6's float arithmetic: the round trip of `1e-9` °C through Kelvin has about `1.06e-5` relative error. A finite input can also overflow during conversion.

**Fix:** Define outcomes for touching or overlapping intervals, the valid range for conversion, and the finding for an unrepresentable result. Specify finite conformance vectors and a combined absolute and relative tolerance. Keep the original quantity in the record.

### C5 — The profile block needs smaller deliverables and a guide owner

B9 includes questions, applicability, conflict checks, a multi-file store change, and oracle and guide tests. The rules and question cases do not need the writer's transaction to land. FR-010 covers both questions and guide prose, but only spec 008 FR-024 and B4 own the guide text and its acceptance.

**Fix:** Give the question and applicability contract, writer and store transaction, and record conflict checks separate acceptance entries within B9, with edges only where they share an input. State the prohibition as “must not” in FR-010. Keep the question check here and link the shipped-prose check to spec 008 B4 rather than enroll a second guide task.

### C6 — B11 does not specify the profile tool boundary

The ledger already assigns the three descriptors to 005; the spec still calls them out of scope. Only `project.questions` has a named argument contract. B11 doesn't state the required question, answer, status or finding data in the remaining payloads. The provenance row names a decision the writer writes but omits the cited decision, requirements, interfaces and FEA inputs FR-008 and FR-009 require the checker to read. B11 also waits for spec 24 registration even though registration consumes its generated descriptors. Spec 011 FR-002, FR-051 and FR-057 cover these boundaries.

**Fix:** Apply the settled ownership wording and state each descriptor, input and payload, including refusal and actionable finding order. Specify reporting every actual input through 011, including a previous file read before rewriting it, not a list of outputs. Put spec 24 after B11's generated descriptors and bindings; give a Phase 3 chain acceptance case to the boundary owner. Leave middleware with 011.

### C7 — Annotation edits have no stable merge identity

The edits file keys sets by subject, but within a set only `group` has an entry ID. Two notes can share a scope, and a regenerated callout target can change. An `origin` flag shows where an output came from; it doesn't tell the consumer which authored entry to preserve or whether a missing target is an error.

**Fix:** Specify a stable edit identity or explicit add and replace semantics by entry kind, plus a located finding for orphan edits. B10 can publish these rules and test that a dangling edit stays authored; Phase 4 still owns regeneration and rendering.

### C8 — The settled FDM record fields have no requirement or block

The owner decisions recorded against `bhn-mntz.1` and `bhn-mntz.2` assign the FDM record fields to 005. The current plan has project-wide profile answers and unrelated design parameters, but no requirements, contract entries or block for per-part infill recommendations and overrides, feature modifiers, ironing, visible-in-use faces or recorded appearance trade-offs. Detail, analysis and release would have no stable fields to share.

**Fix:** Add a record-only contract block for the settled fields, with absence and reference rules and tests using synthetic data. Name the consumers that recommend, analyze and publish the data. Keep those behaviors and 3MF production outside this spec.

## Dependency and phase checks

- Keep B1 independent for the shared quantity consumers. At the tasks step link consumer features to the required contract deliverable, as the ledger records; do not make B1 wait on the 011 runtime or on an entire consuming spec.
- B6, B9 and B10 name swap points. Give each swap its own acceptance on the real dependency. Apply the ledger's early approvals contract, storage choice, canonical CEL units, 006 links, shared lock model and citation updates at analyze or tasks as marked there. These are settled, not new questions.
- The Phase 2 library and contract split, Phase 3 tool exposure, and later provider and release consumers fit the design plan. The blocked review items concern compatibility, evidence integrity and coverage; they do not call for moving work into a provider or introducing another workflow surface.
