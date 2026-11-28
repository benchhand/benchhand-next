<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek
SPDX-License-Identifier: MPL-2.0
-->

# API and contract checklist: Record model extensions

**Purpose**: Review contract and tool requirements before analyze.  
**Created**: 2026-11-28  
**Feature**: [Spec 005](../spec.md)

The reviewer marks `[x]` for pass and `[ ]` for fail. A pass is about the requirement, not the implementation.

## Completeness and consistency

- [x] CHK001 — Pass. Do the requirements name a single contract source and say how consumers of the old quantity definition keep their references? (FR-043, FR-049, FR-061)
- [ ] CHK002 — Fail. Do the compatibility and versioning promises allow the same acceptance changes as the dimension rule? (FR-044, FR-046, FR-053, FR-060; [C1](../critique.md#c1--dimension-validation-changes-what-the-record-accepts))
- [ ] CHK003 — Fail. Do the profile requirements specify the tool calls and their results, including who declares the descriptors and how an inapplicable or refused answer is represented? (FR-001 to FR-005, FR-008; [C6](../critique.md#c6--b11-does-not-specify-the-profile-tool-boundary))
- [x] CHK004 — Pass. Does the spec distinguish an unlisted unit from a listed unit of the wrong dimension and require distinct, located findings? (FR-047, FR-053, FR-054)
- [x] CHK005 — Pass. Are the four optional identity fields, their one-line constraint and the meaning of absence stated? (FR-023 to FR-026)
- [ ] CHK006 — Fail. Does the supplier calibration contract state one revision rule that also preserves earlier records? (FR-018, FR-046; [C3](../critique.md#c3--supplier-calibration-rules-disagree-on-admissible-evidence))

## Acceptance criteria

- [x] CHK007 — Pass. Are the requirements explicit about the two quantity forms and the treatment of bare numbers in quantity fields? (FR-049, FR-052, FR-058)
- [ ] CHK008 — Fail. Does the conversion criterion specify finite supported inputs, a comparison outcome for overlapping intervals and a tolerance that is defined at zero? (FR-049, FR-051, FR-055, FR-056; [C4](../critique.md#c4--quantity-comparison-and-tolerance-are-underspecified))

## Notes

This review does not change the built-in `requirements.md` checklist.
