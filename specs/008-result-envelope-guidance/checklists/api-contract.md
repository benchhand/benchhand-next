<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# API and contract requirements checklist

Reviewed 2026-11-28. A pass applies to the written requirement, not to the code.

- [x] CHK001. Pass: Is the source of the envelope shape and its versioning rule explicit? [FR-001]
- [x] CHK002. Pass: Are the result statuses and the condition for carrying a verdict stated? [FR-034]
- [x] CHK003. Pass: Are the no-provider, warm and cold cases distinguishable? [FR-002, FR-003]
- [x] CHK004. Pass: Do the requirements distinguish unassessed work from a pass? [FR-004, FR-005]
- [x] CHK005. Pass: Is the pending result's job follow-up specified, including its arguments? [FR-006]
- [x] CHK006. Pass: Is finding order deterministic within and across severity levels? [FR-008, FR-009]
- [ ] CHK007. Fail: Do the requirements assign tool descriptors to each tool owner and the shared descriptor shape to spec 011? The spec and plan disagree. [FR-019, FR-039; C3]
- [ ] CHK008. Fail: Is the size bound restricted to MCP in the requirements? The owner settled this, but the spec still says every result. [FR-037; C3]
- [ ] CHK009. Fail: Are the bound, verdict and first-finding guarantees consistent when one indivisible part is too large? [FR-037, FR-039, FR-041; C1]
- [ ] CHK010. Fail: Are the conditions for a valid payload slice and the meaning of joining pages defined without contradiction? [FR-037, FR-039; C2]
- [ ] CHK011. Fail: Do retrieval requirements distinguish mid-session loss, no open project and unavailable disposable state? [FR-039, FR-040; C4, S4]
- [ ] CHK012. Fail: Do the requirements cover the location of project, argument and host diagnostics? The agreed host case is missing. [FR-007, FR-036, FR-043; C3]

**Result: 6 pass, 6 fail.**
