<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# Guidance requirements checklist

Reviewed 2026-11-28. A pass applies to the written requirement, not to the code.

- [x] CHK022. Pass: Does the spec enumerate the guide's required contents for an open project? [FR-014]
- [x] CHK023. Pass: Does it distinguish an unknown role from a known role with no fragment? [FR-015]
- [x] CHK024. Pass: Does it define a successful no-project response and the next step? [FR-020]
- [x] CHK025. Pass: Are tool notes and profile or policy filtering required? [FR-018, FR-032]
- [x] CHK026. Pass: Are fragment coverage, example validity and the start and intent rules stated? [FR-021, FR-023 to FR-026]
- [x] CHK027. Pass: Is one source required across the delivery channels, with a plain-tool fallback? [FR-028, FR-033]
- [x] CHK028. Pass: Are the bootstrap message, its limits and the agent profile's scope defined? [FR-029 to FR-031; SC-008]
- [ ] CHK029. Fail: Does a unit request define which record item it means and which next action wins when the global first action is unrelated? [FR-014, FR-016, FR-017; C5]
- [ ] CHK030. Fail: Does first-actionable guidance specify what to show when the location is not a project file or has no line? [FR-007, FR-036, FR-043; C3, C6]

**Result: 7 pass, 2 fail.**
