<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# Security checklist: Tool contract and middleware

**Purpose**: Review trust boundaries, input restrictions and data exposure requirements.

**Created**: 2026-11-28

**Feature**: [Specification](../spec.md) and [plan](../plan.md)

`[x]` means the reviewer found the requirement satisfactory. An unchecked item failed this review. Neither mark says whether the feature works.

## Boundaries and caller rules

- [x] CHK001 - Does the spec distinguish stage guidance from caller authentication? [Clarity: FR-008, FR-039 to FR-041] **Pass:** The flow engine owns stage rules, and the policy step explicitly does not check caller identity or tokens.
- [ ] CHK002 - Do the admin requirements cover direct calls as well as discovery, and state who can assert the CLI surface? [Coverage: FR-006, FR-007, FR-018, FR-022, FR-042] **Fail:** The plan describes filtering the MCP view, but it does not require the dispatcher to reject direct admin calls from MCP, `debug call` or provider forwarding.
- [x] CHK003 - Is the launch route for a stage-checked job explicit? [Clarity: FR-017, FR-023, FR-032] **Pass:** The owning tool starts the job after its stage check. Generic `jobs.start` cannot start those job kinds, and an unknown stage never allows them.
- [ ] CHK004 - Do the input requirements cover ambiguity in parsing and bound the raw input admitted to validation? [Coverage: FR-024, FR-035, FR-036] **Fail:** The plan says not to coerce but leaves parse ambiguity, input limits and the relationship between validation and digesting unspecified.
- [ ] CHK005 - Does the plan define where client or provider paths may resolve before a file is opened or hashed? [Completeness: FR-009, FR-035, FR-049, FR-051] **Fail:** A project-relative string constraint does not define filesystem containment, including links and provider-reported paths.

## Data handling and availability

- [ ] CHK006 - Are the audit and provenance secrecy requirements defined for free text, paths, provider metadata and digests? [Completeness: FR-043, FR-044, FR-049, FR-054] **Fail:** The prohibition names what must not leak, but the required fields have no matching rules for safe sources or omission.
- [ ] CHK007 - Do the bounded-result requirements state where a handle is valid and how much retained state a session may consume? [Dependency: FR-037, FR-048, FR-058] **Fail:** Spec 008 owns the handle, but 011 does not record the scope, expiry and resource limits its boundary relies on.
- [ ] CHK008 - Does the generated-registry boundary define what the runtime trusts and how mismatches fail? [Completeness: FR-003, FR-010, FR-036, FR-037] **Fail:** The plan requires generation and drift checking, but does not require the loader to verify schema identity, package containment or the body-to-entry binding.

## Notes

The [security review](../security-review.md) distinguishes missing requirements from controls intentionally outside 011.
