<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# Specification Quality Checklist: CLI, setup and doctor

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

- This is a platform spec, so the stakeholders are the user, the agent and the maintainers. Names such as
  `env.doctor`, `flags.yaml`, OpenFeature, `benchhand-celcheck` and the command names come from accepted
  ADRs, the constitution and the owner's decisions. They are the vocabulary of the requirements, not a
  design.
- "Current state" names files on `main`, because the spec template of this project asks for what is
  already built.
- The owner answered the five clarify questions on 2026-11-28. The spec records them under Clarifications,
  with the decisions of specs 002, 010 and 011 that it applies.
- Checked against spec 011's conformance checklist: the four descriptors of FR-054 to FR-060 meet items 1
  to 11. Item 12 is a catalogue edit that FR-060 requires at implementation. `record migrate` has no
  descriptor; migration is deprecated, and this spec builds nothing for it (FR-018).
- Validation ran twice. Every item passed after wording fixes that slopvac asked for.

## Re-marked at analyze (2026-11-28)

Every item still passes. The analyze fixes touched these items:

- "Requirements are testable and unambiguous": pass. FR-006 (the exit table), FR-022 (the fold), FR-064 (the
  output table) and FR-066 to FR-069 (limits stated as numbers) remove the ambiguities the reviews found.
- "Success criteria are measurable": pass. SC-003 names child processes, SC-007 the compared fields, and
  SC-012 the per-call audit rule.
- "Edge cases are identified": pass. The changed plan, the missing FreeCAD warning, the job wait and a
  secret in a broken setting are new edge cases.
- "Dependencies and assumptions identified": pass. The dependencies name spec 010's discovery (FR-061) and
  spec 28's download rules (FR-068).
- "All functional requirements have clear acceptance criteria": pass. Each FR maps to a task with a named
  test ([analyze.md](../analyze.md), Coverage).
