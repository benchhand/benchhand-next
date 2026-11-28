<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# Guidance requirements checklist

Reviewed 2026-11-28. Re-marked at analyze, 2026-11-28, against the fixed spec. A pass judges the written
requirement only.

- [x] CHK022. Pass: Does the spec enumerate the guide's required contents for an open project? [FR-014]
- [x] CHK023. Pass: Does it distinguish an unknown role from a known role with no fragment? [FR-015]
- [x] CHK024. Pass: Does it define a successful no-project response and the next step? [FR-020]
- [x] CHK025. Pass: Are tool notes and profile or policy filtering required? [FR-018, FR-032]
- [x] CHK026. Pass: Are fragment coverage, example validity and the start and intent rules stated? [FR-021, FR-023 to FR-026]
- [x] CHK027. Pass: Is one source required across the delivery channels, with a plain-tool fallback? [FR-028, FR-033]
- [x] CHK028. Pass: Are the bootstrap message, its limits and the agent profile's scope defined? [FR-029 to FR-031; SC-008]
- [x] CHK029. Pass: Does a unit request define which record item it means and which next action wins when the global first action is unrelated? The engine's state decides what concerns the unit, an ambiguous unit is refused, and an unrelated action is never the unit's. [FR-016, FR-017; SC-006]
- [x] CHK030. Pass: Does first-actionable guidance specify what to show when the location is not a project file or has no line? [FR-036]

**Result: 9 pass, 0 fail** (before analyze: 7 pass, 2 fail).
