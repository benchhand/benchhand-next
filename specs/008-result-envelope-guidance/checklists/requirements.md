<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# Specification Quality Checklist: Result envelope and guidance

**Purpose**: Validate specification completeness and quality before proceeding to planning

**Created**: 2026-11-28

**Feature**: [spec.md](../spec.md)

## Content Quality

- [x] No implementation details (languages, frameworks, APIs)
- [x] Focused on user value and business needs
- [x] Written for non-technical stakeholders
- [x] All mandatory sections completed

## Requirement Completeness

- [x] No [NEEDS CLARIFICATION] markers remain
- [x] Requirements are testable and unambiguous
- [x] Success criteria are measurable
- [x] Success criteria are technology-agnostic (no implementation details)
- [x] All acceptance scenarios are defined
- [x] Edge cases are identified
- [x] Scope is clearly bounded
- [x] Dependencies and assumptions identified

## Feature Readiness

- [x] All functional requirements have clear acceptance criteria
- [x] User scenarios cover primary flows
- [x] Feature meets measurable outcomes defined in Success Criteria
- [x] No implementation details leak into specification

## Notes

- Validation ran twice on 2026-11-28. The first pass found two issues, both fixed:
  - FR-014 and FR-025 repeated the test-print rule, so they were merged into FR-024.
  - FR-007 required a path with a line, which the finding contract already requires.
- Implementation details: the spec names only the product surfaces that binding decisions fix: the result
  envelope and its fields, `flow.guide`, the guide fragments, the server instructions and the bootstrap
  skill. It names no package, module, file layout or library.
- Audience: the project owner, who reads the domain terms (envelope, finding, gate, stage). The Key Entities
  section defines each one.
- Clarification markers: none. The clarify session of 2026-11-28 answered five questions, recorded under
  Clarifications in the spec:
  - the split with spec 001;
  - `warm` without a provider;
  - bounded results;
  - the value and limit in findings;
  - the meaning of `unit`.

  The checklist ran again after the answers were applied, and every item still passes.
- Re-marked at analyze, 2026-11-28: all 16 items pass. The analyze FRs (FR-047 to FR-052) and the edited FRs
  name behaviour, not modules. The few constants they cite, such as `FALLBACK_REASON_BYTES`, are spec 011's
  wire limits, named so the two specs agree.
- Scope: the intro's Boundary list and the Assumptions section name the specs this one depends on and what is
  out of scope.
