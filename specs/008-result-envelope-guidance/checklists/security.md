<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# Security requirements checklist

Reviewed 2026-11-28. A pass applies to the written requirement, not to the code.

- [x] CHK013. Pass: Is the engine the sole source of gates, and is the guide required to leave the record and stage unchanged? [FR-017, FR-019]
- [x] CHK014. Pass: Are retrieval and continuation defined as reads rather than execution of the original call? [FR-039]
- [ ] CHK015. Fail: Is a handle tied to an authorized caller and project across same-process reconnects and stale lookups? [FR-039, FR-040; S1]
- [ ] CHK016. Fail: Are the allowed contents, access and retention of stored replay arguments defined? [FR-040; S2]
- [ ] CHK017. Fail: Do the requirements protect sensitive parser diagnostics in outputs and logs? The spec always requires the offending value. [FR-035, FR-036; S2]
- [ ] CHK018. Fail: Do the requirements limit guide reads to trusted files when a fragment points outside the guide root or through a symlink? [FR-014, FR-021, FR-028; S3]
- [ ] CHK019. Fail: Do the requirements separate storage limits from the wire cap and say what happens when either store is full? [FR-037, FR-039, FR-040; S4]
- [ ] CHK020. Fail: Do the requirements apply current access, approval and idempotency rules to replay suggestions? [FR-039, FR-040; S5]
- [ ] CHK021. Fail: Do the requirements separate record values and diagnostic text from steps and gate instructions? [FR-013, FR-016, FR-035, FR-036; S6]

**Result: 2 pass, 7 fail.**
