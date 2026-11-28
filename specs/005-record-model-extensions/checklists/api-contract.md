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

- [x] CHK001: Pass; re-marked at analyze, still pass. Do the requirements name a single contract source and say how consumers of the old quantity definition keep their references? (FR-043, FR-049, FR-061)
- [x] CHK002: Pass at analyze (was fail). Do the compatibility and versioning promises allow the same acceptance changes as the dimension rule? FR-046 and SC-009 now name the one exception, FR-060 states why it is minor, FR-044 puts it in each versioning entry, and FR-086 gives the verdict per validator. It gives the TypeScript keyword to spec 38. Fix pass 2: FR-061 limits its unchanged-validity promise to the B1 move. (FR-044, FR-046, FR-053, FR-060, FR-086; [C1](../critique.md#c1--dimension-validation-changes-what-the-record-accepts))
- [x] CHK003: Pass at analyze (was fail). Do the profile requirements specify the tool calls and their results, including who declares the descriptors and how an inapplicable or refused answer is represented? A-10 and FR-077 give the descriptors to this spec and state each payload, the inapplicable reason and the refusal order. FR-078 gives the input reporting. Fix pass 2: FR-077 declares `project.check_profile`'s input (`NoArguments`), status and verdict, and `bhn-6bia` asserts them through the chain. (FR-001 to FR-005, FR-008, FR-077, FR-078; [C6](../critique.md#c6--b11-does-not-specify-the-profile-tool-boundary))
- [x] CHK004: Pass; re-marked at analyze, still pass. Does the spec distinguish an unlisted unit from a listed unit of the wrong dimension and require distinct, located findings? (FR-047, FR-053, FR-054)
- [x] CHK005: Pass; re-marked at analyze, still pass. Are the four optional identity fields, their one-line constraint and the meaning of absence stated? (FR-023 to FR-026)
- [x] CHK006: Pass at analyze (was fail). Does the supplier calibration contract state one revision rule that also preserves earlier records? FR-018 needs a revision only without a sample count and keeps the legacy supplier case valid. (FR-018, FR-046; [C3](../critique.md#c3--supplier-calibration-rules-disagree-on-admissible-evidence))

## Acceptance criteria

- [x] CHK007: Pass; re-marked at analyze, still pass. Are the requirements explicit about the two quantity forms and the treatment of bare numbers in quantity fields? (FR-049, FR-052, FR-058)
- [x] CHK008: Pass at analyze (was fail). Does the conversion criterion specify finite supported inputs, a comparison outcome for overlapping intervals and a tolerance that is defined at zero? FR-056 gives the five outcomes, `overlap` included, and the non-finite case. SC-011 gives a combined absolute and relative tolerance over a fixed vector with 0. (FR-049, FR-051, FR-055, FR-056, SC-011; [C4](../critique.md#c4--quantity-comparison-and-tolerance-are-underspecified))

## Notes

This review does not change the built-in `requirements.md` checklist. Analyze (2026-11-28) re-marked every item: 8 of 8 pass, up from 4 (analyze.md).
