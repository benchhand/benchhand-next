<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# API and contract requirements checklist

Reviewed 2026-11-28. Re-marked at analyze, 2026-11-28, against the fixed spec. A pass judges the written
requirement only.

- [x] CHK001. Pass: Is the source of the envelope shape and its versioning rule explicit? [FR-001]
- [x] CHK002. Pass: Are the result statuses and the condition for carrying a verdict stated? [FR-034]
- [x] CHK003. Pass: Are the no-provider, warm and cold cases distinguishable? [FR-002, FR-003]
- [x] CHK004. Pass: Do the requirements distinguish unassessed work from a pass? [FR-004, FR-005]
- [x] CHK005. Pass: Is the pending result's job follow-up specified, including its arguments? [FR-006]
- [x] CHK006. Pass: Is finding order deterministic within and across severity levels? [FR-008, FR-009]
- [x] CHK007. Pass: Do the requirements assign tool descriptors to each tool owner and the shared descriptor shape to spec 011? The Boundary, FR-019, FR-032 and FR-039 have this spec write both descriptors in spec 011's shape. [FR-019, FR-039; lead 001-Q2 / 008-Q1]
- [x] CHK008. Pass: Is the size bound restricted to MCP in the requirements? [FR-037; owner 008-Q3]
- [x] CHK009. Pass: Are the bound, verdict and first-finding guarantees consistent when one indivisible part is too large? Spec 011's fallback is the one over-bound shape, and FR-053 lists per status the guarantees it overrides. FR-041 covers a first finding that doesn't fit, sending an `error` result to the fallback so it never shows zero findings. FR-037 decides the cut against the chain's budget, and FR-049 covers an item too large for any part. [FR-037, FR-041, FR-049, FR-053; analyze check C1]
- [x] CHK010. Pass: Are the conditions for a valid payload slice and the meaning of joining pages defined without contradiction? Retrieval is exact for the saved items it shows and leaves out `synthetic: true` and `after_cut: true` findings. A lossy part says so. After a fallback, the leading parts return the saved metadata in a fixed order, split across parts that set `metadata_continues` when it doesn't fit in one. [FR-037 (the prefix rule), FR-039 (the join rule), FR-049, FR-054, SC-012; analyze check C2]
- [x] CHK011. Pass: Do retrieval requirements distinguish mid-session loss, no open project and unavailable disposable state? [FR-040, FR-048]
- [x] CHK012. Pass: Do the requirements cover the location of project, argument and host diagnostics? [FR-036, FR-043, FR-047]

**Result: 12 pass, 0 fail** (before analyze: 6 pass, 6 fail).
