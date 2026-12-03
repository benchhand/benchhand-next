<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# Research: Decisions and approvals

Each item states what this plan decides, why, and the options it sets aside. Items that need the owner point to the plan's
"Decisions for the owner".

## R1. Where the writer sits

**Decision**: The writer implements spec 001's `DecisionWriter` protocol (`flow/decisions.py`). It renders the
decision file, and spec 001's write boundary (`flow/boundary.py`) assigns the id, holds the flock, checks the hashes
and publishes. The writer ends stub `STUB(bhn-6en6)`, which spec 001's task T012 swaps.

**Why**: The boundary is on `main` and already does the crash-safe publish and recovery that FR-007 needs. A second
publisher would race it.

**Set aside**: a writer that saves through `store.save_decision` directly. It bypasses the boundary, which spec 001's
FR-018 and FR-061 forbid.

**Open**: the index, updates, renames and link rewrites don't fit the boundary's effect list. See plan D1.

## R2. Numbering

**Decision**: A new decision takes the number after the highest, as FR-006 says. Under the boundary that is the
parent's number plus one, or before the first commit one more than the highest id in any file name, readable or not.
The writer's documentation and its result state the rule (IR-240).

**Why**: The rule never reuses a number, so nothing that cites a deleted number points at a different decision.

**Set aside**: the "next free number" the prototype documented (IR-240), which reuses gaps.

## R3. The per-item fingerprint

**Decision**: An item's fingerprint is the SHA-256 of the canonical JSON of its per-domain fingerprints from
`subject_fingerprints` (`record/evidence/fingerprints.py:513`), as `{domain: sha256}` with sorted keys. It uses the
same canonical form as the evidence service's digest (`record/evidence/digest.py`), not RFC 8785, to match spec 007's
assumption.

**Why**: It takes the evidence fingerprints unchanged (REQ-9), and a change in any one domain changes the item.
Concept, envelope and joint become subjects in spec 007 (FR-048) and are fingerprinted the same way.

**Set aside**: one fingerprint over the whole record (it reopens everything), and a new fingerprint scheme (which
REQ-9 forbids without a compatibility review).

## R4. Which items an approval covers

**Decision**: Every item of the five `ApprovedItemKind` kinds present in the record at the approved version (Q3,
FR-024). The engine reads them from the version's record, not from the request.

**Why**: The user approves the gate as a whole, as the owner decided. A request with an item list would let the agent
narrow an approval.

## R5. The diff at the next gate

**Decision**: The diff compares the item's values in the sealed version the approval names (spec 003's version
snapshots) with its values now, per domain (A-5). An item whose approved version isn't sealed shows its fingerprints
only, and the listing says why.

**Why**: The approval binds to its version (FR-033), so its values are the version's.

## R6. `reapproval_scope`

**Decision**: The flow loader compiles it through spec 002's pipeline at start (FR-030), with the scope that
`flow/flow` declares for the slot. The engine evaluates it per change and approved item. An expression that doesn't
compile fails the load with a finding that names it.

**Why**: Every flow condition is CEL (D14, ADR-0014), and spec 002's FR-002 already lists the slot.

## R7. Link rewriting

**Decision**: A retitle rewrites Markdown links whose target is the old decision file name, in the record documents
the record store reads and in the index (A-6). Decision ids (`DR-012`) don't change, so a citation by id needs no
rewrite. Text in code spans and fenced blocks is left alone.

**Why**: The file name is the only part a retitle changes. The id-based citations of the contracts stay valid.

## R8. Contract bump sequencing

**Decision**: One `record/decision` minor bump carries every field of this spec (plan, Contract deltas). The change
that merges second takes the next minor and rebases. `flow/flow` is provisional, so its change takes the next minor
of `0.x` (`docs/contract/versioning.md`, Provisional contracts).

**Why**: Specs 001 and 005 also change `record/decision`. One bump gives spec 001's swap tasks one version to wait
on.

## R9. An approval on a `void`

**Decision**: The contract drops the rule that a `void` gate decision carries no approval (`decision.tsp:57-58`), and
validate refuses a `void` whose approval is channel `auto`. The writer fills the approval only on a VOID the user
named (Q2, FR-047).

**Why**: It is a widening, so it is a minor bump. The breaking-change check may report the conditional as
`unproven-change`, as it did for 1.1.0 (`docs/contract/versioning.md:344`). The change is argued in review, as that
precedent was.
