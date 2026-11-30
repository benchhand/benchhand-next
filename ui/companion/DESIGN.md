---
version: alpha
name: benchhand companion
description: Read-only companion page for a benchhand hardware record. The live 3D model of the shown version leads; the version timeline, compare and the record of that version sit beside it.
colors:
  ground: "#f4f4f2"
  surface: "#fbfbfa"
  surface-2: "#ececea"
  viewer: "#e6e7e4"
  ink: "#1c1d1f"
  ink-muted: "#55585e"
  line: "#d3d4d0"
  line-strong: "#a9aba6"
  accent: "#2a55a8"
  accent-ink: "#fbfbfa"
  focus: "#2a55a8"
  fail: "#b3261e"
  warn: "#8a5a00"
  pass: "#2f6b34"
  nodata: "#6b6e74"
  stale: "#8a5a00"
  changed: "#c2570c"
  added: "#2f6b34"
  removed: "#b3261e"
  ghost: "#9a9c99"
  select: "#2a55a8"
  fail-tint: "#f6e4e2"
  warn-tint: "#f4ead6"
  changed-tint: "#f6e7db"
typography:
  label:
    fontFamily: Helvetica Neue
    fontSize: 0.75rem
    fontWeight: 650
    lineHeight: 1.25
  small:
    fontFamily: Helvetica Neue
    fontSize: 0.8125rem
    fontWeight: 400
    lineHeight: 1.45
  body:
    fontFamily: Helvetica Neue
    fontSize: 0.875rem
    fontWeight: 400
    lineHeight: 1.45
  heading:
    fontFamily: Helvetica Neue
    fontSize: 1rem
    fontWeight: 650
    lineHeight: 1.25
  title:
    fontFamily: Helvetica Neue
    fontSize: 1.25rem
    fontWeight: 650
    lineHeight: 1.25
  data:
    fontFamily: SF Mono
    fontSize: 0.8125rem
    fontWeight: 400
    lineHeight: 1.45
rounded:
  "1": 2px
  "2": 4px
  pill: 999px
spacing:
  "1": 0.25rem
  "2": 0.5rem
  "3": 0.75rem
  "4": 1rem
  "5": 1.5rem
  "6": 2rem
  "7": 3rem
components:
  tab-selected:
    textColor: "{colors.ink}"
    backgroundColor: "{colors.surface}"
  step-shown:
    textColor: "{colors.surface}"
    backgroundColor: "{colors.ink}"
  blocker:
    textColor: "{colors.fail}"
    backgroundColor: "{colors.fail-tint}"
  button-accent:
    textColor: "{colors.accent-ink}"
    backgroundColor: "{colors.accent}"
  delta-new:
    textColor: "{colors.ink}"
    backgroundColor: "{colors.changed-tint}"
---

## Overview

The companion is open on a second screen while the owner talks to the agent in chat. It is an Operate surface:
the owner watches the design change version by version, compares two versions, sees what blocks the next
milestone, and fetches files. It is read-only. The model is the subject of every screen; everything else is the
record of the version the model shows.

The token carrier is `ui/companion/css/tokens.css`. Components use its custom properties only; this file records
the same values and the rules for using them. The colour and type values are a neutral placeholder until the
visual world is chosen (see Known Gaps). The names, the scales and every rule below hold across that change.

## Colors

Restrained: tinted neutrals, one accent, and state colours that only ever carry meaning.

- `accent` marks the current phase, the selected tab, a released version waiting to be shown, and focus. Nothing
  decorative takes it.
- `fail`, `warn`, `pass` and `nodata` are check outcomes. Each one always appears with its own Lucide shape
  (circle-x, circle-help, circle-check, circle-minus) and a word, so colour never stands alone.
- `changed`, `added` and `removed` paint the model in a compare and mark the matching rows in Changes.
  `select` paints the selected part; every other part fades to `ghost`.
- Customer equipment (reference geometry) is always drawn in `ghost`, translucent, so it frames the product
  without competing with it.
- Tints (`fail-tint`, `changed-tint`) sit only behind text of their own state.

## Themes

Light follows `prefers-color-scheme`; the band's theme switch overrides it for the session.

| Token | Light | Dark |
|---|---|---|
| ground | #f4f4f2 | #17181a |
| surface | #fbfbfa | #1e1f22 |
| surface-2 | #ececea | #26282b |
| viewer | #e6e7e4 | #222427 |
| ink | #1c1d1f | #e8e8e5 |
| ink-muted | #55585e | #a6a8ad |
| line | #d3d4d0 | #34363a |
| line-strong | #a9aba6 | #4d5055 |
| accent, focus, select | #2a55a8 | #8fb1f0 |
| fail, removed | #b3261e | #f2908a |
| warn, stale | #8a5a00 | #e3b864 |
| pass, added | #2f6b34 | #8fcf93 |
| changed | #c2570c | #f4a261 |

## Typography

One UI family with fixed rem steps (12, 13, 14, 16, 20 px; a ratio near 1.14). The monospace `data` scale is for
record identifiers and values only: part numbers, operation ids, parameter names and values, file names.
Numerals are tabular everywhere. `label` is used uppercase only for group headings inside the record column.
Nothing is smaller than 12 px.

## Layout

The frame, from 1024 px wide:

- **Band** (top, always on screen): product and project id; the five phases in a row, each with what it
  committed; the live status, the Follow latest toggle; the theme switch. Under it, one blocker line: the next milestone, the version it is
  blocked on, the failed check and its finding counts. The band never scrolls away.
- **Model** (left, the rest of the width, full height): the version title and compare controls above, the 3D view,
  the colour legend bottom left, fit and camera controls bottom right.
- **Timeline** (under the model, full model width): one step per version, v1 to the latest.
- **Record column** (right, 23rem from 1280, 20rem from 1024): tabs Changes, Checks, Parts and Files. Only the
  tab body scrolls.

Under 1024 px the frame stacks and the full band scrolls with the page. Once it leaves the screen, a pinned
one-line status bar (under 56 px) keeps the current phase with its step out of five and the blocker with its
counts on screen; each part opens the full band, and focused content scrolls clear of the bar; the model takes `max(22rem, 58dvh)` (`max(20rem, 52dvh)`
under 768); the timeline and the record column follow and the page scrolls. At 768 and under every control is a 44 px target and the timeline becomes a previous/next pair and a slider. Under
768 each phase shows its short name (its number alone under 360), with its full name and commitments in its
tooltip. Compare modes keep their
words at every width. Nothing scrolls sideways at 375 or 320.

One home per kind of information: status and blockers in the band, changes in Changes, check results and
findings in Checks, parts and parameters in Parts, downloads in Files, history in the timeline.

## Elevation & Depth

Rules, not shadows. Regions are separated by 1 px `line` rules and by the `viewer` ground. The one shadow,
`--shadow-float`, is for things that float over the model: part tags, the camera pad and tooltips.

## Shapes

Radius `1` (2 px) for small marks, tags and timeline steps; `2` (4 px) for controls and panels; `pill` for dots.

## Components

- **Phase**: a top rule (accent when current, ink-muted when done, dashed when not planned) over the phase name and its
  commitments: "Approved · DR-001", the chosen concept, or the stale approval as a term whose tooltip lists the
  changed results.
- **Blocker line**: shown only when the latest version has a failed check; otherwise one status line.
- **Timeline step**: version number; a dot, filled when the version has a 3D model; a result bar (solid fail,
  dotted warn, solid pass, grey no result); a diamond when an approval was recorded on it. The shown step is
  inverted (ink on surface); the compared step has a dashed outline; a building version is a dashed accent step
  whose bar fills with progress. The steps are one radio group: arrows, Home and End move.
- **Compare**: a "Compare with" select (versions without a model are labelled so) and a three-way segmented
  control, Single · Overlay · Side by side. Choosing a step compares it with the closest earlier version with a
  model.
- **Part tags**: on the Changes tab, each changed part carries a boxed part number joined to it by a leader line in
  its change colour. Hidden in side by side and while a part is selected.
- **Changed value**: the old value struck through in `ink-muted`, the new one bold on `changed-tint`.
- **Reference**: a part number as a dotted-underlined monospace button. Pressing it selects the part on the model
  and in Parts; pressing again clears it.
- **Status**: shape, word and colour from one value.
- **Term**: dotted underline; its definition shows on hover, focus and tap, stays while the pointer is on it,
  closes on Escape, and stays inside the viewport. In the band it opens beside its term, clear of the blocker.
- **Follow latest**: a pressed toggle beside the live status, on by default. On, a released version is shown at
  once; off, the band offers "v37 ready" and the view stays where it is.

States every data region carries: loading (a skeleton after 120 ms, `aria-busy`), empty (what is missing and the
next step), error (what failed, the message, "Try again"), no result (a check family the gate needs with no result
on the version), no model (the nearest version with one, and a button to show it), no recorded diff (the part
lists compared instead, labelled), live (building with percent; released, shown or offered), and not connected.

Motion: two durations, 120 and 200 ms, one ease-out curve, for colour and opacity changes only. The live dot and
skeleton pulse; under `prefers-reduced-motion` both stop and both durations are 0. A newly released model loads into
the same scene and keeps the camera.

## Do's and Don'ts

- Do render only record fields and fixed labels or templates from `ui/companion/js/copy.js`.
- Don't show a field because the data has it. A value without meaning for the owner's task (mass with no
  density) is left out.
- Don't hide where the design stands behind a menu, button or sidebar.
- Don't add forms, approve buttons, prompts or suggested replies. Decisions happen in chat.
- Don't use colour as the only carrier of a state.
- Don't write a raw colour, space, radius, shadow or duration in a component; add a token first.

## Known Gaps

- The visual world is pending the owner's choice. When it lands it replaces the `colors` and `typography`
  values and adds the world's signature on the timeline and the part tags; the token names stay.
- The placeholder font stacks are system faces; the chosen world names a self-hosted face.
