---
version: alpha
name: benchhand companion
description: Read-only companion page for a benchhand hardware record, in the kit style. The live 3D model of the shown version leads; the version timeline, compare and the record of that version sit beside it.
colors:
  ground: "#ffffff"
  surface: "#ffffff"
  surface-2: "#f2f2f2"
  viewer: "#ffffff"
  ink: "#111111"
  ink-muted: "#474747"
  line: "#b8b8b8"
  line-strong: "#111111"
  accent: "#0b4aa2"
  accent-ink: "#ffffff"
  focus: "#0b4aa2"
  fail: "#a8001b"
  warn: "#7a5000"
  pass: "#1d6a2b"
  nodata: "#5c5c5c"
  stale: "#7a5000"
  changed: "#d0101e"
  added: "#1d6a2b"
  removed: "#a8001b"
  ghost: "#b5b5b5"
  select: "#0b4aa2"
  fail-tint: "#fbe3e3"
  changed-tint: "#fbe6e6"
typography:
  legend:
    fontFamily: IBM Plex Sans
    fontSize: 0.75rem
    fontWeight: 400
    lineHeight: 1.3
  part-label:
    fontFamily: IBM Plex Sans
    fontSize: 0.8125rem
    fontWeight: 500
    lineHeight: 1.3
  small:
    fontFamily: IBM Plex Sans
    fontSize: 0.875rem
    fontWeight: 400
    lineHeight: 1.5
  body:
    fontFamily: IBM Plex Sans
    fontSize: 0.9375rem
    fontWeight: 400
    lineHeight: 1.5
  heading:
    fontFamily: IBM Plex Sans
    fontSize: 1.0625rem
    fontWeight: 600
    lineHeight: 1.3
  title:
    fontFamily: IBM Plex Sans
    fontSize: 1.25rem
    fontWeight: 600
    lineHeight: 1.3
  value:
    fontFamily: IBM Plex Mono
    fontSize: 0.875rem
    fontWeight: 400
    lineHeight: 1.5
rounded:
  "1": 0px
  "2": 0px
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
  part-label-number:
    textColor: "{colors.accent-ink}"
    backgroundColor: "{colors.changed}"
  delta-new:
    textColor: "{colors.ink}"
    backgroundColor: "{colors.changed-tint}"
---

## Overview

The companion is open on a second screen while the owner talks to the agent in chat. It is an Operate surface:
the owner watches the design change version by version, compares two versions, sees what blocks the next
milestone, and fetches files. It is read-only. The model is the subject of every screen; everything else is the
record of the version the model shows.

The style is **kit**: a model-kit instruction sheet. Its character is in the linework (2 px ink rules between
regions, square corners), the boxed part numbers, the circled version numbers and the sheet's two print colours,
red and blue. It is not in the type: every word is set in one plain reading face.

The token carrier is `ui/companion/css/tokens.css`; the kit signature is `ui/companion/css/styles/kit.css`.
Components use the custom properties only; this file records the same values and the rules for using them.

## Colors

Two print colours on white, and state colours that only ever carry meaning.

- The sheet red (`--kit-red`, the same value as `changed`) is the change colour: changed parts on the model, the filled part number on a part
  label, and the band's top stripe. The sheet blue (`--kit-blue`) is the `accent`: the current phase, the selected tab, the
  compared version's ring, the selection, and focus. Nothing decorative takes either.
- `fail`, `warn`, `pass` and `nodata` are check outcomes. Each one always appears with its own Lucide shape
  (circle-x, circle-help, circle-check, circle-minus) and a word, so colour never stands alone.
- `changed`, `added` and `removed` paint the model in a compare. `select` paints the selected parts when the
  selection colour is on; every other part keeps its own paint.
- Customer equipment (reference geometry) is always drawn in `ghost`, translucent, so it frames the product
  without competing with it. It is context, not an essential graphic. Against the viewer it measures 1.4 to 2.0:1,
  under the 3:1 that WCAG 1.4.11 asks of essential graphics. The product's own parts carry everything the
  owner acts on. The product's lit surfaces hold at least 3:1 against the viewer in both themes
  (`tools/model_contrast.py`).
- Tints (`fail-tint`, `changed-tint`) sit only behind text of their own state.

## Themes

Light follows `prefers-color-scheme`; the band's theme switch overrides it for the session.

| Token | Light | Dark |
|---|---|---|
| ground | #ffffff | #1f2227 |
| surface | #ffffff | #262a30 |
| viewer | #ffffff | #2c3037 |
| surface-2 | #f2f2f2 | #30353c |
| ink | #111111 | #eef0f2 |
| line-strong | #111111 | #e6e8eb |
| ink-muted | #474747 | #b9bec6 |
| line | #b8b8b8 | #4f555e |
| accent, focus, select | #0b4aa2 | #8fb4ff |
| accent-ink | #ffffff | #1f2227 |
| fail, removed | #a8001b | #ff8a8a |
| warn, stale | #7a5000 | #e8bd63 |
| pass, added | #1d6a2b | #8ad694 |
| changed | #d0101e | #ff7070 |

## Typography

IBM Plex Sans (400, 500, 600) for every word, and IBM Plex Mono (400) for two things only: a raw number in a
value cell (`.val`, `.data .num`) and a file path (`.path`). Part numbers, parameter names, check names,
operation ids, finding codes, headings and tooltips are all in Plex Sans. Both faces are self-hosted from
`ui/companion/vendor/fonts` under the SIL Open Font License 1.1. No face is condensed.

Fixed rem steps: 12 (legend), 13 (part labels on the model), 14 (rows, tables, controls), 15 (body), 17
(headings), 20 (the version title and a page title). Body text is 15 px on a 1.5 line height with a 68ch measure.
Numerals are tabular everywhere. Headings and tooltips are in sentence case; nothing is set in capitals except
the product name in the band.

## Layout

The frame is desktop only. It fills any window from 1280 to 2560 px wide and from 720 px tall, and works from
1024. The window holds the frame; the record column, the timeline and a phase page scroll inside it
(`tools/check.py` checks this from 1280 × 720 to 2560 × 1080).

- **Band** (top, always on screen): product and project id; the five phases in a row, each with what it
  committed; the live status, the Follow latest toggle and the theme switch. Under them, the blocker as one line.
- **Model** (left, the rest of the width, full height): the version title and the view controls above, the 3D
  view, the colour legend bottom left, fit and camera controls bottom right.
- **Timeline** (under the model): one circled step per version, v1 to the latest; it scrolls sideways when the
  versions outrun the width and keeps the shown version in view.
- **Record column** (right, 23rem from 1280, 20rem below): tabs Changes, Checks, Parts and Files. Only the tab
  body scrolls.
- **Phase pages**: Brief (`#/brief`), Design (`#/design`) and Develop and verify (`#/develop`) replace the model
  and the record column under the band. Brief reads the decision on the left, at most 40rem wide, with the
  requirements beside it. Design spreads the decision and every candidate across the width, and an out-of-date
  commitment sits beside them. Develop and verify lists every built version, newest first: its label and its check
  outcomes (passed, failed, not verified, n/a) summed over its checks. A row opens that version in the workbench,
  and Back returns to the list. The record holds no per-version change summary yet, so the rows carry none.

One spacing scale, 4/8 px: 4, 8, 12, 16, 24, 32 and 48. Every region's content starts on one left edge, the
16 px inset of the band, the viewer bar and the record column. Nothing floats outside its container except
tooltips.

Each kind of information has one home:

- status and blockers: the band;
- changes: Changes;
- check results and findings: Checks;
- parts and parameters: Parts;
- downloads: Files;
- history: the timeline;
- the brief and the design choice: their pages.

## Elevation & Depth

Drawn rules, no shadows. Regions are separated by 2 px `line-strong` rules; rows by 1 px `line` rules.
`--shadow-float` is `none`: labels, the camera pad and tooltips float over the model with a border of their own.

## Shapes

Square: radius `1` and `2` are 0. `pill` is kept for status dots and the version circles.

## Components

- **Phase**: a top rule (accent when current, ink-muted when done, dashed when off) over the phase name
  and its commitments ("Approved · DR-001", the chosen concept). Brief and Design are links to their
  pages and show `aria-current="page"` while open. An approval whose check results changed since adds a small
  warning mark at the end of the phase's line; its tooltip names the changed results.
- **Blocker**: one line, "Design freeze blocked on v36 · Assembly access", then a toggle with the reason count and
  a chevron. Open, a three-column table: the reason with its status shape, the count, and an icon button
  (arrow-up-right, "Open in Checks") that opens that finding group in Checks. At most three rows show before the
  table scrolls. With no failed check the line states that nothing blocks the milestone.
- **Timeline step**: a 32 px circle with the 14 px version number. It is solid when the version has a model and
  dashed when it has none. Under it sits a result bar: solid fail, dotted warn, solid pass, grey no result. A
  diamond marks a version that carries an approval. The shown version is filled ink, and the compared one has an
  accent ring. Hover shades the circle; focus draws the focus ring around it. The steps are one radio group:
  arrows, Home and End move.
- **Compare**: a "Compare with" select at the control height, as wide as its longest option ("No comparison"),
  and a segmented control, Single · Overlay · Side by side. No comparison shows the shown version alone, with no
  change paint, and writes `?compare=none` to the URL.
- **Part labels**: each changed part carries a label, joined to it by a leader.
  - The label: the part number in a filled `changed` box, then one change per line. The parameter name is
    regular and `9 → 8.9` is medium, all Plex Sans 13 px with tabular figures and 4/8 padding. Three lines show,
    and "+N more" opens the rest in place.
  - The leader: 1.5 px (`--kit-leader`) with round caps and joins, at sub-pixel points, over a 3 px halo in the
    surface colour.
  - The anchor: a point on the part's surface, kept in the part's own frame, so it turns with the model. A covered
    anchor is a hollow dot with a dimmed leader. The page picks a new point only once the camera has settled and
    the old one has stayed covered.
  - Layout: two columns at the pane edges, never overlapping. A label keeps its side until its anchor is 15% of
    the pane past the centre line, and it keeps its place in the column until another anchor passes it by a
    row. While the camera moves, nothing swaps sides. Once it has stopped, one eased relayout runs. Labels move
    at most 600 px/s. Under reduced motion they hold, then snap.
  - Off screen, the anchor clamps to the edge with an arrow that slides along it. Side by side gives each pane its
    own values. The L key and the Labels button turn them on and off.
- **Changed value**: running text: the name, the old value struck through in `ink-muted`, the new one on
  `changed-tint`. A changed record text is a paragraph with the removed words struck and the added words tinted.
- **Reference**: a boxed part number in Plex Sans medium. Pressing it selects the part on the model and in Parts;
  Shift, Cmd or Ctrl adds it to the selection.
- **Finding**: one grid per finding, the operation and the field names in the first column, the part and the
  values in the second, so part numbers line up down the list.
- **Parts row**: an eye, the part number, the title and a fold.
  - The eye is a toggle button, and the only visibility control. The header's "Show all parts" is an eye too:
    pressed, off, or mixed with "N of M hidden".
  - A row click selects the part, and Shift, Cmd or Ctrl adds it. The fold opens its details in place without
    selecting it, and any number of rows can be open.
  - Hiding a part leaves the selection alone.
- **Record column**: `clamp(380px, 30vw, 560px)` wide. The separator beside it drags or takes the arrow keys, and
  it keeps the width in localStorage. A double-click resets it.
- **View controls**: Labels (tag) and Highlight (highlighter), each a labelled pressed toggle with a tooltip. Full
  screen (maximize, F) fills the screen with the viewer column, labels and controls included. Esc leaves it.
- **Picking on the model**: a click selects the part under the cursor, Shift, Cmd or Ctrl adds or removes it, and
  a click off the model clears. A second click on the same spot, within 4 px, steps into the stack under the
  cursor, with "2 of 4 · GHA-0118" by the cursor. Alt-click or right-click opens a menu of that stack, which
  highlights each part as it is hovered or focused. Hidden parts are never picked, and a pick leaves the camera
  where it is.
- **Out of date**: a chip on a commitment whose basis the record says changed, read from
  `flow.commitments[].invalidations`. Its definition names the changed items, such as the chosen variant, a
  candidate's scores or an interface, and pressing it lists them with the version they changed on. Check results
  are never part of a basis, so a changed result never shows it. A record without commitments shows none.
- **Score**: a concept's score opens its breakdown: criterion, weight, score and weighted value, then the total.
  Weighted is weight × score ÷ 5.
- **Lightbox**: every image opens in a modal dialog with its caption. Arrows step through its group, and Z or
  the button switches between fit and 1:1. Esc closes it, and focus returns to the image.
- **Status**: shape, word and colour from one value.
- **Term**: dotted underline; its definition shows on hover, focus and tap, stays while the pointer is on it,
  closes on Escape, and stays inside the viewport. Tooltips are sentence case in Plex Sans.
- **Follow latest**: a pressed toggle beside the live status, on by default. On, a released version is shown at
  once; off, the band offers "v37 ready" and the view stays where it is.

States every data region carries: loading (a skeleton after 120 ms, `aria-busy`), empty (what is missing and the
next step), error (what failed, the message, "Try again"), no result (a check family the gate needs with no result
on the version), no model (the nearest version with one, and a button to show it), no recorded diff (the part
lists compared instead, labelled), live (building with percent; released, shown or offered), and not connected.

Motion: two durations (`--dur-fast`, `--dur-base`), one ease-out curve, for colour and opacity changes only. The live dot and
skeleton pulse; under `prefers-reduced-motion` both stop and both durations are 0. A newly released model loads into
the same scene and keeps the camera.

## Do's and Don'ts

- Do render only record fields and fixed labels or templates from `ui/companion/js/copy.js`.
- Don't show a field because the data has it. A value without meaning for the owner's task (mass with no
  density) is left out.
- Don't hide where the design stands behind a menu, button or sidebar.
- Don't add forms, approve buttons, prompts or suggested replies. Decisions happen in chat.
- Don't use colour as the only carrier of a state.
- Don't set a part number, a name or a heading in mono, and don't use a condensed face.
- Don't write a raw colour, space, radius, shadow or duration in a component; add a token first.

## Known Gaps

- The alternative a decision didn't choose carries only its label in the record; its summary and parameters
  are a proposed mock-API field (HANDOVER.md).
- A check result carries no criterion, measured value or limit; the Checks tab shows the findings the record
  holds and HANDOVER.md proposes the rest.
- The timeline scrolls sideways once a project passes about 28 versions at 1280 px.
- The record's file list names files that the record server doesn't hold. Files lists only what it can fetch.
