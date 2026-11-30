# benchhand live UI prototype: handover

This prototype is the live page a designer keeps open beside the agent conversation while benchhand's agent works on a
product. It is read-only: structured access to the design record and live views. It holds:

- the phase rail, with what each phase committed;
- a status strip: where the design stands and what blocks the next milestone;
- a phase's main view or a stage's facts;
- a docked 3D viewer;
- a detail view for any object.

It runs on the copied record of the test project `gem-harness-anchor`.

Bead: `bhn-mol-ufvj` (design-surface molecule). The visual-approval gate (`bhn-mol-688i`) is open for you.

## Council round (2026-11-30)

This round follows the phase-model council (`.git/agent-scratch/phases-council/MEMO.md`) and the owner's decisions
on it. Bead `bhn-mol-ciqp`.

### Owner decisions

1. **Five phases, derived from the stage**: Brief, Choose a design, Develop and verify, Issue a revision, and Make and
   test (optional, off). The rail shows the five phases and what each committed. The 13 stage rows are gone from it.
   Stages appear in History ("Stages", under the comparison) and in search.
2. **Accepted, not verified.** A result the check could not prove, accepted by a scoped owner decision, shows as
   "Accepted, not verified · DR-###". The brief's example was "the pivot range 40 to 55°, accepted in DR-036". DR-036
   accepted something else: the unproved between-sample intervals of the v10 full sweep, at the Parts gate. The sweep
   found no collision at its 44 sampled poses. It proved 73,602 of 128,438 leaf intervals and left 54,836 unproved,
   on 43 pairs. The page shows that. The range 40 to 55° appears in no decision or requirement in the test project.
3. **Stale approvals** are their own state. The example is Layout, approved on v4 (DR-024): "Approved on v4 · 3
   results changed since". The three come from the record:
   - assembly-access: no result on v4, failed on v36;
   - process: not verified on v4, no result on v36;
   - stop-reaction: passed on v4, no result on v36.
   The rule that makes this "stale" is proposed, because the record keeps no hash of an approval's basis.

### Changes

| Item | What changed | Where |
|---|---|---|
| Phase views | Brief (obligations), Choose a design (risks), Issue a revision (packets) and Make and test (trials) are built from the mockups in `~/unison/benchhand-flow-mockups/phase-*.html`, with the record's data in place of the mockups' scenario data | `js/pages/phase.js` |
| Concept choice | "D chosen · DR-004 · scored 80.0; A scored 82.0", then the chosen variant's label from `concepts.json`, the study entry the score belongs to, and DR-004's title and summary. The mockups said "A chosen over D", which is wrong | Choose a design |
| Blocker panel | "What blocks the design freeze on v36", in Develop and in Issue. Each item names what fails or is missing, with its status and the operation it concerns. It states facts and holds no prompt | Develop, Issue |
| v36 counts | **Corrected.** The earlier "6 tool paths not verified" was wrong. `hw/checks/v36/assembly-access/result.json` has 2 tie insertions that collide with bundle-s (s-tie-1 and s-tie-2, fail), 1 missing tool envelope (s-bush-press: the bench vise and the pusher slug have names only), and 5 paths not proven clear (s-thumb-1 to s-thumb-4 with 1 segment each, s-bolt with 440). CAD passes | `gates.js` `failureGroups` |
| Your decisions on this version | The owner's decisions since the last approval (Parts on v10, DR-037): DR-038 to DR-063, 26 in all. One line each; the reference opens the decision. DR-049 shows as Withdrawn | Develop |
| Status shapes | Failed ×, Not verified ?, Accepted, not verified ◐, Verified ✓, Stale △, and Missing with a short dash. Each status has its own shape and a word (WCAG 1.4.1) | `ui.js` `status` |
| Viewer text alternative | With nothing selected, parts with findings are coloured on the model: failed in the failure colour, not verified in the warning colour. "Findings on the model" under the viewer lists the same parts as text, each with its findings linked. The selected part's row is marked `aria-current`. The part detail now also finds findings whose operation names its part by occurrence (`@bush-s`); before, it missed them | `dock.js`, `drawer.js` |
| Plain copy | "freeze" and "issue" have glossary tooltips on first use: the blocker heading and the release package | `glossary.json` |
| Mock toggle | `/?make=on` turns on Make and test | `api.js` |
| Screenshots | Every phase view at 1440, 1024, 768 and 375; Develop and Issue in dark at 1440 and 375. `shots.py` also checks every phase route for width at 375 and 320 | `tools/shots.py` |

### Correction: the workbench and record-only text

The owner's correction (`.git/agent-scratch/ui-council-round-correction.md`) overrides the round's brief in two ways.
First, a phase view is one panel inside the workbench, not a replacement for it. Second, the page renders only
record fields and fixed labels or templates.

| Item | What changed | Where |
|---|---|---|
| Workbench tabs | The top bar holds Overview, Parts, Checks, Files and History / Compare, the same from every phase. Overview opens the last phase viewed. The rail keeps the five phases, and the viewer stays docked on the right (above the pane under 1024) | `js/app.js` |
| Checks | One row per check kind on the selected version: kind, status, key numbers and findings. Assembly access shows its outcome counts (2 failed, 6 not verified, 74 passed, 11 not applicable, of 93 expected) and the three finding groups. CAD validity shows 28 of 28 passed and "Kernel valid: 8 of 8 made parts" from the manifest. Load simulation (max stress, safety factor) and motion sweep (minimum clearance) show "no result" because v36 has no such result file. A row opens the check's findings | `js/pages/checks.js` |
| Parts | Each part with quantity, material, mass, volume, bounding box and print route, from the version's `metrics.json` and `manifest.json`. Mass reads "No result" on every part: the record has no density for `asa_generic_fdm` | `js/pages/bom.js` |
| Part drawer | Summary gains "Metrics · v36" (mass, volume, area, bounding box, solids, material, print route, kernel validity, manufacturing outputs). Parameters gain a Unit column with glossary tooltips for mm and deg. Files reads "Files · v36", with size, SHA-256 and a download for each file. It opens the same from any phase | `js/drawer.js` |
| Files | Every file the record holds carries its real size, its SHA-256 and a `record/...` URL: assembly STEP, each made part's STEP, STL and 3MF, and each drawing's PDF and SVG (all sheets). `serve.py --record` serves them read-only. Drawings preview inline, from the record when it serves them, else from the PNG. Develop and Issue carry "Files for v36" | `tools/build_files.py`, `tools/serve.py` |
| Compare | Develop's candidate chips and a "Compare v36 with" select set `compare`. The viewer draws overlay and side by side, as History does. The part changes and the link to the field diff appear under the chips. A version without a GLB compares against the nearest version that has one, and the viewer title names both ("compared with v30 (model v29)") | `js/pages/phase.js`, `js/dock.js` |
| Live | The viewer stays docked on every phase. `shots.py` replays the stream on Develop. It asserts that the viewer shows v33 while the build runs and has reloaded to v36 with a canvas after `glb.released`. Shots: `live-building-*`, `live-released-*` | `tools/shots.py` |

Rule 1 audit. These rendered strings were neither a record field nor a fixed label or template. Each one is removed:

- Brief: "Each requirement with the proof it needs. Status is the evidence on v36, not what was known when the brief
  was agreed."
- Choose: "Why D: the shaft-root swivel works whether or not a mount's shaft turns with Dec. The lead recommended it,
  and you chose it at the variant gate." DR-004's summary now shows under "Decision summary" instead.
- Choose: "The concept study's D is a bought clamp collar in a printed pocket. The chosen D, the shaft-root swivel, is
  a different design, and the record does not link the two." Replaced by the field "Study entry scored".
- Choose: "The weighted scores compare designs in the concept study. They are not test results."
- Choose, Develop, Issue and Make: the five "The record has no ... field: ... proposed" sentences. A "Proposed data"
  badge with a fixed tooltip replaces them.
- Choose: the risk table's "Open" column, prose written for the mock (`risks[].open`, removed from the mock).
- Develop: "Accepted, not verified" carried mock prose (`accepted[].item`, `evidence`, `scope`, removed). It now shows
  DR-036's title and the version.
- Issue: "The full check on v36 fails, so it cannot be frozen. A new version that passes can be.", "The full check on
  v36 passes. These requirements are still open.", "The packet groups existing gate, requirement and check records.
  Its shape is a proposed endpoint.", "Release needs a frozen version. None is recorded.", "No decision confirms the
  set is complete.", "The v36 files are working copies.", "Planned, no evidence yet."
- Make: "Each trial tests a printed specimen of an issued revision. A finding that needs a design change opens the next
  revision and links back to the specimen.", "Needed only when a requirement or the release purpose calls for one."
- `gates.js`: the long forms of three gate requirements ("Evidence for every range between tested positions, or a
  decision accepting the unverified ranges on this version.", "At least one joint sweep passes.", "Every load
  simulation passes."). The short labels stay.
- Detail stage: "Not verified means the record does not establish access; it is not a collision. A decision cannot
  waive a failed check; it passes only when the check reruns clean."
- Parts: "The BOM is the current record, not a snapshot of the selected version." Now the template "Parts list:
  current record · metrics: v36".
- Files and History: four sentences in the file preview and the compare notice, rewritten as label and value
  templates.
- `ui.js`: none. Its strings are status words and control labels.

### Proposed fields

`GET /api/phases` (proposed) is `mock/phases.json`, hand-written from the record. Each entry names its source.

| Field | Holds | Taken from |
|---|---|---|
| `stale[]` | gate, `approved_on`, decision, `compared_with`, `changed[]` (check, was, now) | `versions.json`, v4 against v36 |
| `accepted[]` | decision, version, gate | DR-036 |
| `risks[]` | severity, title, linked requirement, check, decisions | DR-044, DR-036, DR-061 and the v36 check; severity is a proposed field |
| `trials[]` | title, aim, specimen part numbers | `phase-make.html`, with the record's parts and DR-044's −20 to +90° hinge range |
| Trial register (not in the mock) | trial kind, issued revision, specimen (part, print run, material), observation, measurement, evidence reference, finding, next revision | `phase-make.html` |
| Freeze-readiness packet | entries by criterion, state, version and source | computed in `phase.js` from `flow.json`, `versions.json`, `requirements.json` and `verification.json` |
| Release manifest | expected deliverables, linked to the frozen version and the issue decision | previewed from `files/v36.json` |
| `GET /api/metrics?version=` | per part: volume, area, mass, density, bounding box, solids, material, mass status, and for made parts the print process, route, kernel validity and output state | `versions/<v>/metrics.json` and `manifest.json`, by `build_api.py` `build_metrics` |
| `versions[].checks[]` `expected`, `outcome_counts` | outcomes expected and counted by outcome | `checks/<v>/<family>/result.json` |
| `files[]` `sha256`, `url`, `sheets` | the record file's hash, its URL under `/record/`, and each drawing sheet | `build_files.py <record>` |
| Parameter units | a unit for each parameter | Not in the record: `part.yaml` gives `units: mm` for the model only. The page reads `_deg` as degrees, `_n` as a count and any other number as mm. The rule is proposed |

`phase-brief.html` proposed a method and criterion for its scenario's REQ-007 and REQ-011. They are not needed:
`verification.json` has both for all nine requirements. In the record REQ-007 is the controlled breakaway, and there
is no REQ-011.

`versions.json` findings now carry `uncertainty`, a field `result.json` already has. `build_api.py` emits it.
`api/versions.json` was patched from the same result files, not rebuilt, so no other generated file changed.

### Left open

- "Scored 80.0" is the concept study's D, a bought clamp collar in a printed pocket. The chosen D is the shaft-root
  swivel. The page names the study entry next to the score, but the record does not link the two designs.
- No FEA or sweep result file exists for v36, so Checks shows "no result" for max stress, safety factor and minimum
  clearance. Sweep data exists only in `.cad-work/study-compact/`, which is not record.
- `api/versions.json` and `api/metrics/` come from `build_api.py` functions run on the record, not from a full
  rebuild.
- Risk severities are proposed. The record has no risk register.
- The stale rule compares check results only. Changes to geometry or to requirements are not counted.
- Only DR-036 shows as accepted, not verified. DR-023 accepted the same kind of result on v4 and is not shown.
- "Your decisions on this version" lists decisions since the last approval. The record does not tie a decision to
  a version.
- The viewer colours findings only with nothing selected and no compare.
- The memo's next step, a design critique and an accessibility audit, did not run this round. No one tested with a
  screen reader. The warning colour measures 4.88:1 on the panel surface in light and 9.27:1 in dark.

## Information architecture (design panel round, 2026-11-30)

The page is a read-only companion to the agent conversation. It gives structured access to the design record and
live views, and nothing else. It asks no questions, shows no prompts or suggested replies, and submits nothing.
A decision shows only once the record holds it: a gate event makes the page reread `GET /api/flow`, and a receipt
appears only when that record has the step for the same gate and version. Sources: the panel's
`.git/agent-scratch/ui-panel/{1-data-ia,2-ux-flow,3-layout-visual}.md` and the owner's rulings in "Design panel round".

### Shell

A fixed frame. Only the phase rail and the reading pane scroll. The viewer never moves and nothing covers it.

| Region | Job | Content |
|---|---|---|
| Top bar | Set the context | wordmark, project id, version picker, the views (Parts list, Files, History), search (Ctrl-K or Cmd-K), live status, the dark theme switch |
| Phase rail | Find the work | the five phases from `GET /api/flow` `phases`, each linked to its main view, with what it committed (approved gate steps with version and DR id, or the stale state). No stage rows: stages are in History and search |
| Status strip | Where the design stands | on every phase and stage page: current phase, last approval with its DR, the next milestone and what blocks it ("Design freeze blocked: assembly-access fails on v36"), and the agent's current build or check from the live stream |
| Reading pane | Evidence | a phase's main view, a stage page, the parts list, Files or History. The detail view for any object takes the pane's place, with ◀ Back |
| Viewer | Watch the model | the selected version's 3D model; a part picker; icon buttons for fit, isolate, save image, expand/shrink; camera moves behind "Move camera" |

The rail reads everything from `flow.json` and `GET /api/phases` (proposed), so another flow concept needs only new
data. The flat 13-stage option (`RAIL_GROUPING`) is gone with the stage rows.

Breakpoints:

| Width | Grid |
|---|---|
| 1280 and up | rail 11.5rem · reading pane · viewer 34rem (1440: 184 + 712 + 544 px) |
| 1024 to 1279 | reading pane · viewer 25rem. The rail opens over the reading pane from the **Phases** button |
| under 1024 | stacked: top bar with the views on a second row; a viewer strip `clamp(10rem, 24dvh, 18rem)`; the reading pane below |

**Expand viewer** gives the viewer two thirds of the width (wide) or 55dvh (stacked). The reading pane keeps the rest.

### Phases and their main views

`flow.json` `phases` (proposed) groups the 13 stages into Brief, Choose a design, Develop and verify, and Issue a
revision, plus an optional Make and test. Each phase has a `view`. The empty route opens the current phase's view.

| Phase | `view` | State |
|---|---|---|
| Brief | `obligations` | built: each requirement with its status and its proof, folded; the Approach approval; open assumptions |
| Choose a design | `risks` | built: D chosen per DR-004 with the reason; Layout stale since v4; the open risks (proposed); the study scores |
| Develop and verify | `iterations+coverage` | built: the blocker panel, your decisions since the Parts approval, the last ten versions as chips (checks, gate decision, 3D), the diff since the last gate decision (or "no recorded diff"), the coverage ledger, and results accepted by your decision (DR-036) |
| Issue a revision | `packets` | built: the blocker panel, the freeze-readiness packet and the release package (proposed shape) |
| Make and test | `trials` | `optional: true`, `enabled: false`. The rail shows one muted line, "Make and test · off for this project". `?make=on` turns it on: the trial register and planned trials (proposed) |

The **coverage ledger** lists each check and requirement on the selected version as Failed, Not verified (no evidence
yet) or Verified, then the flagged assumptions (open ASM records) with how each gets checked. "Freeze blocked: …"
sits on top. In the fixture: 1 failed (assembly access), 9 not verified (every REQ's verification is `planned`),
1 verified (the CAD check).

### Stage pages

In reading order: status strip, stage name and purpose, the gate as facts, the stage's own content, its files on
the selected version, and the design records (Decisions, Requirements, Checks).

**The gate as facts** (`js/gates.js`, a stand-in for the proposed `GET /api/gates/<id>?version=`):

- a headline: Approved · v4, Blocked: full check fails, Not reached, Reopened, or "Requirements met; no approval recorded";
- the steps: Quick checks, Full check, Approval. A single-approval gate has one step;
- the last approval and the last quick-check decision. Detail's is v27 · DR-055, never shown as a v36 pass;
- **Why the full check failed**: "2 insertion paths blocked, 1 tool envelope missing, 5 paths not proven clear", each operation opening its finding;
- **What it needs**: each requirement, its status and who can unblock it (Agent, Owner, or Agent or a decision).
  Freeze carries the conditional requirement "Physical trial", due only when a requirement or the release purpose calls for one.

Only the mock record's evidence is evaluated: the version's checks and the gate's recorded steps. Everything else
reads "Waiting". Stages with no gate state when they complete ("No gate. …").

**Status** (`ui.js` `status`): icon, words and colour come from one result. ✓ met, × failing, ⊘ blocked, ? waiting
or not verified, a dash for not reached, ↩ reopened, ◇ conditional, ◐ accepted, not verified, △ stale. "Passed" never sits next to a failed result.

### Tables

Columns while the pane is 544 px or wider, labelled rows below that (`@container pane`). Each cell after the first
carries its column name in the DOM, shown only in the narrow form. Nothing scrolls sideways; long identifiers break.
`tools/shots.py` fails on any table wrapper or region wider than its box, and on `{"` in the page text.

### Parts list (BOM)

`#/bom` and the Parts list stage. Groups: Made (8 lines · 8 pcs), Bought (10 lines · 20 pcs) and Customer-furnished,
not supplied (4 lines · 4 pcs); 22 lines · 32 pcs in total. Two columns, part (name over PN) and quantity. Material,
supplier and catalogue numbers are in the part's detail; a missing supplier reads "Not recorded". The customer-furnished
group comes from the designation or material text naming the customer; the PN prefix is not used. A supply-responsibility
field is proposed. A line under the BOM says it is the current record, which does not change with the version picker.

### Selection, viewer and glossary

- One selection: clicking a part in 3D, choosing it in the viewer's part picker, or clicking a Parts or BOM row
  selects that part number. The model highlights it, the rows carrying `data-pn` mark it, and its detail opens.
  Isolate needs a selection.
- Icons: five Lucide icons (ISC, `vendor/lucide/`, licence in `LICENSES/ISC.txt`), drawn with CSS masks, so they
  follow the theme. Each button has an aria-label and the same words as tooltip.
- Glossary: `glossary.json`, copied to `api/glossary.json` (proposed `GET /api/glossary`), keyed by field context
  and token. E is Young's modulus on a material parameter (GHA-0114) and Datum E on a drawing. A term is a focusable
  button with a dotted underline; its definition opens on hover, focus and tap, stays while the pointer is on it,
  and closes on Escape.

### Files and the preview rule

One rule (`drawer.js` `preview`): PDF and SVG render inline from the file; GLB, STEP, STL and 3MF open in the viewer;
anything else downloads, with its size. The mock has only GLB bytes, so STEP, STL and 3MF show their part in the
version's GLB and say so. A mock entry without bytes says "File unavailable" rather than offering a dead download.

### History

The last ten versions as chips (check result, gate decision, 3D model). A chip compares it with the version before.
The From and To pickers still choose any pair. A pair with no recorded diff says "No recorded diff between … Recorded
diffs: …", then compares each version's recorded part list. It never makes up field changes.

### Removed

- Approve, Send back, the note box and every form.
- The "gate needs you" banner.
- The labels "Next for you", "Now", "This stage", "Cites", "Run by" and "Outcomes".
- The phrases "what ships and what is missing" and "use their own application".
- The build replay button. `window.__bhReplay()` runs it from the console.
- The modal drawer.
- The open-questions panel, every suggested reply and every copy-to-chat box.
- PROVISIONAL, FULL, HUMAN and VOID as user words, and raw CEL.

## Design panel round (2026-11-30)

### Owner notes mapped

| Owner note | Change |
|---|---|
| How would feedback to the agent even work? | It doesn't happen here. The page is view-only; interaction is through the agent. Decisions appear once the record holds them |
| "Approve the detail gate, or name a VOID" | Gone. The gate shows facts: Blocked: full check fails, and what it needs |
| PDFs and SVGs: a few render inline, the others say "use their own application" | One preview rule (Files and the preview rule) |
| Standard icons for shrink and capture | Lucide icons with accessible names and tooltips |
| Too much data in the main view; sideways scrolling | One evidence pane, detail in place of it; labelled narrow rows; shots.py fails on any sideways scroll |
| Slop such as "what ships and what is missing on v36" | Cut with the panel's slop audit (Removed) |
| "The full check passes: assembly-access, 8 findings" next to a failed icon | Status words, icon and colour come from one result: "Failing: assembly-access · 8 findings" |
| "Run by cad-motion access.py" | Removed |
| No way to select a part in the viewer | Part picker, 3D click and list rows share one selection |
| "Next for you" and "Now" | Removed |
| "Cites" | Removed |
| Fields labelled E and l | Glossary terms by field context |
| A more efficient BOM | Parts list grouped by made, bought and customer-furnished, counted as lines and pieces |
| We cannot approve the detail gate | The gate says why: 2 insertion paths blocked, 1 tool envelope missing, 5 paths not proven clear (corrected in the council round); the last quick-check decision is v27 · DR-055 |
| A clear overview per gate and a clear step overview | Steps, requirements with status and who can unblock them, and a rail with phases, commitments and one status line per stage |

Mock fixes: Detail's last quick-check decision is v27 / DR-055; concept totals come from the scoring's `total` row
(A 82.0, D 80.0), not a sum that counted it again.

### Owner rulings this round

1. View-only: no Approve, Send back, note box or form.
2. Phases: Brief, Choose a design, Develop and verify, Issue a revision, optional Make and test (off). Rail data-driven.
3. Companion only: no questions, prompts, suggested replies or copy boxes. Q-### and ASM-### stay browsable records.
   This supersedes the earlier `asks_user` flag and the open-questions area, both removed.
4. Flow concept: phases (concept 1) with requirement coverage (concept 3); iterations (concept 2) under History and in
   the Develop view. One main view per phase, set by `view`.

### Open questions

- **The phase model** (owner): the four phases are a UI grouping over the engine's 13 stages and their gates. The
  engine still enforces every gate; the phase model awaits a replay of the same record that shows the blocked v36
  can neither freeze nor issue under it.
- Brief, Choose a design and Issue views: ported in the council round.
- Make and test: the `trials` view and how a project turns the phase on.
- `milestones` in `flow.json` (proposed) names the four commitments by gate id. Confirm the list.
- The physical trial before freeze is conditional data on the design_freeze gate. Which requirement field or release
  purpose triggers it is not modelled.
- A supply-responsibility BOM field, to replace the text match for customer-furnished lines.
- The concept handoff names D "Shaft-root swivel" (DR-004); the scoring's D is "Bought clamp collar in a printed
  pocket". The page shows both as recorded and does not reconcile them.
- No live agent-presence signal exists. The agent line shows the last build or check event, else "No build or check running".

## Five minutes: run it and what to look at

```sh
python3 ui/prototype/tools/serve.py 8765 --record <copy-of-benchhand-test-project>   # http://127.0.0.1:8765/
```

The server only serves files. It needs no install, and the JSON under `ui/prototype/api/` is committed. Without
`--record` the page still runs, but the STEP, STL, 3MF and drawing downloads under `/record/` return 404.

1. **Home** opens on the current phase, Develop and verify. The status strip says "Design freeze blocked:
   assembly-access fails on v36". Below: the blocker panel, your 26 decisions since the Parts approval, the version
   chips v27 to v36, the coverage ledger (1 failed, 9 not verified, 1 verified), the flagged assumptions, and the
   DR-036 result accepted, not verified.
2. **Rail.** The five phases with what each committed: Approach approved · DR-001; Concept approved · DR-004;
   Layout · DR-024, approved on v4 with 3 results changed since; Parts approved · v10 · DR-037. Open Brief, Choose a
   design and Issue a revision. Make and test is off; open `/?make=on` to see its view. Stages are under History
   ("Stages") and in search; a stage page still shows its gate, for example Detail: Blocked, with the last
   quick-check decision v27 · DR-055.
3. **Any underlined ID** (`GHA-0005`, `IF-027`, `DR-042`, `REQ-001`, `s-tie-1`, a check, a file) opens its detail
   in place of the reading pane; ◀ Back returns to the same scroll position. The viewer stays.
4. **Search**: press Ctrl-K (Cmd-K on a Mac), type `IF-027` or `bush`, press Enter.
5. **Version picker** (top bar). Drawings, files, checks and the viewer follow it. v26, v29, v33 and v36 have 3D.
6. **Viewer.** Click a part, or choose it in the part picker: it highlights, its detail opens, and its Parts list
   row is marked. The icon buttons fit, isolate, save an image and expand.
7. **Parts** (top bar). Made, Bought, Customer-furnished, with material, mass, volume, bounding box and print;
   open GHA-0114 and hover or focus `E`. **Checks** (top bar): one row per check kind on the selected version.
8. **History / Compare** (top bar). Click a version chip, or pick any two. v27 to v36 says no diff is recorded;
   v33 to v36 shows the field diff. `?obj=GHA-0005` filters to one object. Develop's chips compare in the viewer
   too.
   **Files** (top bar): every output of the selected version; a PDF previews inline, a STEP opens the viewer.
   The build replay runs from the console: `window.__bhReplay()`.
9. **Components** (`stories.html`).

To rebuild the API from a fresh copy of the test project:

```sh
uv run --all-packages python ui/prototype/tools/build_api.py <copy-of-benchhand-test-project>
python3 ui/prototype/tools/build_files.py <copy-of-benchhand-test-project>         # api/files/<v>.json, sizes and sha256
uv run --no-project --with playwright==1.65.2 python ui/prototype/tools/shots.py   # screenshots, raw-JSON check
```

`build_api.py` expects `flow.yaml` at the copy's root. The prototype took it from
`tests/fixtures/flow/prototype-412b5d9/flow.yaml`.

## Screens

| | |
|---|---|
| ![Detail](shots/stage-detail-1440.png) | ![Ground](shots/stage-ground-1440.png) |
| Detail, the current stage: Next for you with the gate decision | Ground: the use case as known values |
| ![Concept](shots/stage-concept-1440.png) | ![IF-027](shots/drawer-if-027-1440.png) |
| Concept: variant cards, the chosen one marked | Drawer: IF-027 as structured facts |
| ![Part](shots/drawer-part-1440.png) | ![BOM file](shots/drawer-bom-1440.png) |
| Drawer: a part's summary | Drawer: the BOM file, with its table and CSV |
| ![History](shots/history-1440.png) | ![Side by side](shots/history-side-1440.png) |
| History: v29 to v36 | History, side by side in the viewer |
| ![Files](shots/files-1440.png) | ![Release package](shots/release-package-1440.png) |
| Files on v36 | Release package: what ships and what's missing |

Every stage at 1440 is in `shots/stage-<id>-1440.png`. The shell at the other widths:

| 1024 | 768 | 375 |
|---|---|---|
| ![](shots/stage-detail-1024.png) | ![](shots/stage-detail-768.png) | ![](shots/stage-detail-375.png) |
| ![](shots/history-1024.png) | ![](shots/history-768.png) | ![](shots/history-375.png) |
| ![](shots/files-1024.png) | ![](shots/files-768.png) | ![](shots/files-375.png) |

## Feature inventory

Status: **built** means the page shows it from the real record; **mock** means the page shows it from
invented data, badged; **gap** means the prototype doesn't answer it.

| Stage | You see, inspect or decide | Surface | Data source | Status |
|---|---|---|---|---|
| 1 Ground | Use case: purpose, users, environment, loads; open questions | Ground | `hw/product.yaml` `use_case`, `hw/requirements.yaml` | built |
| 2 Intent | The intent decision; approve the intent gate | Intent, Decisions tab | `flow.yaml` gate `intent`, DR-001 | built (history); approval mock |
| 3 Specify | Requirements, assumptions, interfaces, verification methods | Specify, Requirements tab, drawer | `requirements.yaml`, `interfaces.yaml`, `verification.csv` | built |
| 4 Concept | Alternatives side by side, with scores; pick the variant | Concept | `.cad-work/study-clamp-concepts/*.png`, `scoring.csv`, `hw/concept/handoff.json` | built |
| 5 Layout | Assembly in 3D; fast and full checks; provisional and void history | Layout, viewer, History | `versions/vN/assembly.glb`, `part-map.json`, DR-017 to DR-024 | built |
| 6 Parts | Each part's parameters, material, process, interfaces, checks; build-to-build changes | Parts, drawer, History | `versions/vN/manifest.json` `parts.*.params`, `hw/parts/*/part.yaml` | built |
| 7 Detail | Drawings; fits on interfaces; every full-check finding and what it blocks | Detail, Files, History | `checks/vN/*/result.json`, `drawings/vN/` | built; "all checks pass" packet is mock |
| 8 BOM | BOM against the assembly | BOM, Files | `bom.csv`, `assembly.yaml` | BOM built; reconciliation mock |
| 9 Analysis | Stack-ups and sweeps against requirements | Analysis | `hw/analysis/cases/*/case.yaml` | cases built; gate state not reached |
| 10 Critique | Mechanical and DFM verdicts and findings | Critique | none in the record | mock |
| 11 Reconcile | A disposition for each finding | Reconcile | none in the record | mock |
| 12 Design freeze | The version to seal, the gates it rests on, changes since each approval | Design freeze, History | `flow.yaml`, versions | packet layout built; state not reached |
| 13 Release | The frozen version and its release bundle | Release, Release package | versions, drawings | packet layout built; bundle is a gap |
| All | Version timeline v1 to v36 with gate marks; pick any point | Version picker, History | `versions.json` | built (3D for v26, v29, v33, v36 only) |
| All | Geometry diff: overlay and side by side, colour and shape coded, one selection | History, viewer | `diff/<a>-<b>.json`, GLBs | built |
| All | Record and parameter diff, field by field | History | `versions/vN/record/*.yaml`, manifests | built |
| All | Drawing and render before/after slider | History | `drawings/v29,v36`, `renders/v4,v10` | built; follows the compare pair only for v29 → v36 drawings, and says why otherwise |
| All | Per-object history: each change, with its parameter or field changes | Drawer › History, History `?obj=` | manifests per version; `versions/vN/record/interfaces.yaml` | built; the decision or gate that caused each change is a gap |
| All | Gate re-approval: what changed since the gate's last step | Next for you › Changed since | `diff/<a>-v36.json` | built |
| All | `changed_since_approval` items (ADR-0019) | Next for you | none | gap (shown as the part diff since the last step) |
| All | Every output of a version: models, drawings, BOM, guide, print layout, reports, script, renders | Files, drawer › Files | `/api/files?version=` | mock (no model files in the copy) |
| All | Global search over parts, interfaces, joints, decisions, requirements, checks, files | Search | the endpoints above | built |
| All | Live updates: build progress, GLB hot swap, gate opened | Live status, viewer, notices | mock SSE replay | mock |

## Proposed preview-host API

None of these endpoints has a contract yet. The design plan lists "the preview-host HTTP API and the App
`postMessage` payloads" as contracted shapes (`docs/design-plan.md` §6a); the prototype proposes them. Where a
response carries a whole record file, the record contract already covers that file.

| Endpoint | Source files | Shape | Contract |
|---|---|---|---|
| `GET /api/project` | `hw/product.yaml` | `{id, units, regime, stage, use_case, general_tolerance}` | proposed; body fields from `record/product` |
| `GET /api/flow` | `flow.yaml`, `hw/product.yaml` `flow`, `hw/decisions/*.md` | `{stage, profile, stages[{id,index,title,purpose}], gates[flow gate + state + history[{decision,state,version}]], edges, void_scope}` | proposed; gate definitions from `flow/flow` |
| `GET /api/requirements` | `hw/requirements.yaml` | the file | `record/requirements` |
| `GET /api/interfaces` | `hw/interfaces.yaml` | the file | `record/interfaces` |
| `GET /api/assembly` | `hw/assembly.yaml` | the file | `record/assembly` |
| `GET /api/bom` | `hw/bom.csv` | `{rows[]}` | rows: `record/bom-row`; envelope proposed |
| `GET /api/verification` | `hw/verification.csv` | `{rows[]}` | rows: `record/verification-row` |
| `GET /api/decisions` | `hw/decisions/*.md` | `{decisions[{id,file,title,status,date,makers,gate,summary,refs}]}` | proposed; front matter `record/decision` |
| `GET /api/parts/index`, `/api/parts/<PN>` | `hw/parts/<PN>/part.yaml`, `bom.csv`, `interfaces.yaml`, manifests | `{part, bom, params, interfaces, decisions, history[{version,change,params}]}` | `part`: `record/part`; rest proposed |
| `GET /api/versions` | `versions/vN/manifest.json`, `checks/vN/*/result.json`, decisions | `{latest, versions[{label,parts,glb,gate_events,sealed,checks[{family,result,findings}]}]}` | proposed |
| `GET /api/diff?from=&to=` | manifests, `versions/vN/record/*.yaml`, checks | `{from,to,parts[{PN,change,params}],record[{file,count,changes}],checks{from,to}}` | proposed |
| `GET /api/history/<id>` | `versions/vN/record/interfaces.yaml` | `{id, history[{version,change,fields}]}` | proposed |
| `GET /api/files?version=` | `versions/vN/` exports, drawings, renders, checks, BOM, assembly guide | `{version, sealed, files[{id,name,kind,format,part,version,size,sealed,stage,url?,image?,check?,result?}]}` | proposed; written by `tools/build_files.py`, model entries mock |
| `GET /api/partmap/<v>` | `versions/vN/part-map.json` | the file | proposed (no record contract) |
| `GET /api/concepts` | concept study PNGs, `scoring.csv`, `hw/concept/handoff.json` | `{study, images, scoring, handoff}` | proposed |
| `GET /api/analysis` | `hw/analysis/**/*.yaml` | `{cases[]}` | proposed |
| `GET /data/glb/<v>.glb` | `versions/vN/assembly.glb` | binary | n/a |
| `GET /api/events` | see below | `text/event-stream` | proposed |
| `POST /api/gates/<id>/decision` | → `flow.transition` | `{version, decision, note, channel: "app"}` | gap: the decision block fakes it |

The static server maps each call to a file: `/api/diff?from=v29&to=v33` reads `api/diff/v29-v33.json`, and
`/api/files?version=v36` reads `api/files/v36.json`.

The calls behind each stage, which the old Developer disclosure listed:

| Stage | Calls |
|---|---|
| Ground | `/api/project` (`use_case`), `/api/requirements` (`open_questions`) |
| Intent, Concept | `/api/flow`, `/api/decisions`, `/api/concepts` |
| Specify | `/api/requirements`, `/api/interfaces`, `/api/verification` |
| Layout, Parts | `/api/assembly`, `/api/bom`, `/api/versions`, `/api/parts/<PN>`, `/data/glb/vN.glb` |
| Detail | `/api/versions` (checks), `/api/files?version=`, `/api/interfaces` (limits) |
| BOM, Analysis | `/api/bom`, `/api/analysis` |
| Critique, Reconcile | `/api/critique` (proposed) |
| Design freeze, Release | `/api/flow`, `/api/versions`, `/api/files?version=` |
| History | `/api/diff?from=&to=`, `/api/history/<id>`, `/api/parts/<PN>` |

### Record files against the generated contracts

`build_api.py` checks each record file with `benchhand_contracts.validation.violations`. The full results are in
`api/validation.json`. The test record predates the current contracts, so most files don't fit:

| File | Result | First violation |
|---|---|---|
| `hw/requirements.yaml` | fits | |
| `hw/parts/*/part.yaml` (22) | all fit | |
| `hw/product.yaml` | doesn't fit | `record_version` 2, contract wants 3; `flow.profile.human_approval` not allowed |
| `hw/interfaces.yaml` | doesn't fit | `limits.*.limits_mm` not allowed |
| `hw/assembly.yaml` | doesn't fit | operation `kind: bench` is not in the enum |
| `hw/bom.csv` (22 rows) | no row fits | `specification_ref` and `specification_rev`, contract names `specification_reference` |
| `hw/verification.csv` (9 rows) | no row fits | `requirement_id`, contract names `requirement` |
| `hw/decisions/*.md` front matter (63) | none fit | `id` and `kind` are required |

The pages read these files anyway. A real preview host has to migrate the record first or refuse it.

### Live updates: the event contract

The design plan has no push channel. The prototype proposes **Server-Sent Events** on `GET /api/events`: one
stream per page, one-way, reconnecting on its own with `Last-Event-ID`, and served over the same loopback HTTP
as the pages. A WebSocket isn't needed, because the page never pushes to the server on this channel; decisions
go through a POST.

| Event | Data | Raised by |
|---|---|---|
| `record.changed` | `path`, `revision`, `source` | a file watcher on `design/` and `hw/` |
| `job.queued`, `job.started`, `job.finished` | `job`, `kind`, `family`, `version`, `result`, `findings` | the job store |
| `build.started`, `build.progress`, `build.finished` | `job`, `version`, `step`, `percent`, `result` | the job store (build jobs) |
| `glb.released` | `version`, `url` | a build job, after the version seals |
| `gate.opened`, `gate.decided` | `gate`, `version`, `state` or `decision`, `channel` | a `flow.transition` commit (SQLite WAL) |
| `facts.changed` | `table`, `revision` | a fact-cache commit (SQLite WAL) |

On `glb.released` the viewer loads the new model into the same scene and keeps the camera and the selection.
The prototype plays the stream from `api/mock/events.json`. For maintainers: `dropConnection()` in `js/api.js`
shows the reconnecting state; the UI has no control for it.

## Decisions to confirm

The owner delegated the INTENT and SYSTEM gates. Each decision took the recommended option and is recorded on
its gate bead (`bhn-mol-ppm3` intent, `bhn-mol-y7a4` system).

| # | Decision | Reason | Where |
|---|---|---|---|
| I1 | A loopback preview-host web UI for one designer working with the agent; desktop first at 1440, usable at 768 and 375 | design plan D4, D6 | INTENT |
| I2 | Drafting Table identity; dials variance 3, motion 2, density 7 | the only identity in the repo; a dense technical tool | INTENT |
| I3 | Static HTML, CSS and plain ES modules, no build step; three.js r170 vendored; the flow strip in HTML and CSS | no new dependency in any lockfile; React Flow stays the production choice for the flow view | INTENT |
| I4 | Pages read only the mock API; a build script makes it from a record copy | design plan §6a | INTENT |
| I5 | The viewer uses the record's real per-version GLBs and selects per part, through mesh names `<PN> <title>` from `part-map.json` | the real export was available; the per-face GLB (D-21) doesn't exist yet | INTENT |
| I6 | Live updates over SSE, `GET /api/events` | one-way, reconnects on its own, plain HTTP | INTENT |
| I7 | Done means: all 13 stages walkable, a gate card that approves and requests changes, timeline, the three diff forms, per-object history, screenshots at three widths | brief | INTENT |
| S1 | A prototype-scoped scale in `css/tokens.css`: 4px spacing, type 12/14/16/20/28, 2px radius, rules instead of shadows, 120 and 200 ms motion; colour values copied from `site/src/styles/theme.css` under the same names, plus five state colours. Labels are 0.75rem (12px), not theme.css's 0.72rem, so no text falls under 12px | theme.css has colours and fonts but no spacing, type, radius, elevation or motion tokens | SYSTEM; label size changed in the critique round |
| D1 | Light (paper) is the default theme; dark is a toggle | the work is drafting | build |
| D2 | The gate card takes an optional note with Request changes | ADR-0018 drops form elicitation, but a note in the App's own page is not an elicitation form. Confirm. | build |
| D3 | Customer-furnished reference geometry (subassembly `customer-equipment`) is ghosted by default | it dwarfs the product | build |
| D4 | Approve is off while a required check fails, and the page says why | spec 001: a failing full check gives a pending VOID | build |
| D5 | `flow.yaml` comes from the prototype fixture | the test project has none | build |
| D6 | The 3D canvas is a focusable `role="application"`, so it takes the arrow keys; the camera buttons are the path that needs no drag or keyboard | WCAG 2.1.1 and 2.5.7 from the critique | critique |
| R1 | One shell on every route: top bar, stage rail, main panel, docked viewer; a drawer for detail | owner review 2026-11-30 | redesign |
| R2 | Two subpages only: History (spans two versions) and Files (outputs to fetch) | owner hard cap: rail, History, Files, Search | redesign |
| R3 | The gate decision lives in Next for you on the gate's stage, and is judged against the version in the picker | the gate card's purpose was unclear | redesign |
| R4 | The standalone gate card and its MCP App form (`?embed=1`) are removed. If the App card stays, it needs one bare route that renders the decision block | brief §3; confirm whether the App card is still wanted | redesign |
| R5 | The event log page is removed; the live status speaks each event and this file lists them | top-level nav cap | redesign |
| R6 | Reference IDs are the only link-styled text: an underlined monospace button. Navigation links are plain | owner: some things clickable, others not | redesign |
| R7 | Interface prose is structured on the client from the description and `limits`; the proposed fields below would make it exact | brief §7 | redesign |
| R8 | Drawer: from 1024 a non-modal column that pushes the page, 26rem from 1280 and 24rem from 1024; under 1024 modal, `min(30rem, 100vw)`. It closes on a route change | owner: the inspector was too narrow; round 3: it covered the viewer | redesign, round 3 |
| R9 | Viewer sizes: full height from 1280; a sticky `max(30vh, 14rem)` strip from 768 that expands to 70vh; a sticky `max(28vh, 12rem)` strip under 768 that expands to full screen. The collapsed strip hides the camera buttons | round 3: the viewer must stay visible at every width | round 3 |
| R10 | Search opens with Ctrl-K or Cmd-K only. No single-key shortcut until a settings page can turn it off | WCAG 2.1.4 | round 3 |
| R11 | History's From defaults to the version before To, even when that version has no model (the viewer then shows To alone). To defaults to the top-bar version | round 3: one version context | round 3 |
| R12 | Next for you shows the stage's own state; the top bar holds the one "gate needs you" link | round 3 | round 3 |
| P1 | The page is view-only; nothing submits, simulates or acknowledges a decision | owner decision 2026-11-30; design plan line 354 | design panel |
| P2 | Rail grouped by `flow.json` `phases` (proposed), `RAIL_GROUPING = "phases"` in `js/state.js`; each phase has a `view` | owner: phases with coverage; flow concept may still change | design panel |
| P3 | No questions, prompts or suggested replies on the page; Q and ASM records stay browsable | owner: "an assistant to the agent to get structured access to data and live views" | design panel |
| P4 | A lead ruling made `layout_freeze` the single "choose the approach" checkpoint, with `variant` as agent work (`asks_user`). The owner then removed `asks_user`; kept here for the record | superseded by P3 | design panel |
| P5 | The detail view takes the reading pane's place instead of a drawer column or modal | panel doc 3: never cover the viewer | design panel |
| P6 | Make and test is an optional fifth phase, off (`optional: true`, `enabled: false`, `view: "trials"`) | owner decision | design panel |

## Mocks

| Mock | Stands in for | Where |
|---|---|---|
| Stage asks (`decide`) and the BOM, critique and reconcile tables | the guidance the server sends with each stage (ADR-0011) | `mock/stages.json`; Next for you, BOM, Critique, Reconcile |
| Critique findings MECH-01, DFM-03, DFM-05 and their dispositions | the critique and reconcile stages | Critique, Reconcile |
| An approval or a send-back, and its `gate.decided` event | `flow.transition` with `channel: app` | Next for you |
| The build replay: job ids, revisions, progress steps | the live event stream | `mock/events.json`, Live menu |
| STEP, STL, 3MF, print layout, parametric script, analysis report: names, sizes, no bytes | the record's exports; the partial copy has none | `api/files/<v>.json` (`mock: true`) |
| Gate rule results other than the full check | CEL evaluation of the gate's requirements | Next for you |

The UI carries no mock badge. The `mock` flag on a file entry is for the prototype's maintainers only. To approve
a gate whose checks all pass, choose v35 in the version picker: its full check passes.

## Gaps

- The decision or gate that caused each change in an object's history. The record doesn't link a version to a
  decision, so the history shows what changed but not why.
- `changed_since_approval` (ADR-0019). Next for you shows the part diff since the gate's last step instead.
- 3D for any version other than v26, v29, v33 and v36. The other versions show their record, checks and files.
- Field diffs for pairs other than the six precomputed ones: History shows the part set change for those.
- A drawing and render slider for any pair: drawings exist for v29 and v36, renders for v4 and v10.
- Picking a face or an edge: the per-face GLB doesn't exist yet.
- Measurement, section and explode, which the reference viewer had.
- Overlaying a concept variant on the live viewer (bhn-c9e).
- The POST for a gate decision, and how a page authenticates to the preview host.
- A record migration: most files fail the current contracts (see above).
- The App `postMessage` payloads between the MCP App shell and the page. The standalone gate card page, which
  served the MCP App card, is gone; the App card needs its own route if it stays (see R4).

## Owner review 2026-11-30

Each note and its change. "Done" means built and seen in a screenshot or a scripted check this round.

| Owner note | Change | State |
|---|---|---|
| Need an easier way to switch stages | stage rail on every route, in place | done |
| Clicking a stage in Flow jumps to the walkthrough | Flow and Walkthrough merged into the stage panel | done |
| Confused about the purpose of the walkthrough | gone; Next for you says what the stage asks | done |
| Apply microcopy; "Developer: API calls" adds nothing | removed; endpoints in this file; subtitles and helper lines cut | done |
| Several ways to switch stages | one: the rail. The stage strip, Next/Previous and the gate links are gone | done |
| No consistent layout; one screen per stage with a live viewer | one grid; the shell mounts the viewer dock once and keeps it across routes | done |
| What is the gate card for | Next for you: what you approve, what changed, rules in words, CEL folded, Approve and Send back | done |
| One overview, clickable overlays, subpages only if needed | the drawer; History and Files as the only subpages | done |
| Decisions and requirements only reachable through the viewer | Decisions, Requirements and Checks tabs under every stage; search | done |
| Mouse controls don't work side by side | one orbit control per view on one camera and target; drag and wheel in the right view move both (scripted check) | done |
| Text needs structure (the IF-027 example) | drawer: parts, joint, fit table, ASSUMED with reason, decided by; prose under Original text | done for interfaces; other long fields are linkified, not structured |
| Inspector too dense; viewer and inspector separate | drawer opens on a summary; Parameters, Interfaces, Decisions, History, Files tabs | done |
| Compare two specific versions; Open in 3D duplicates | History's From and To pickers drive the docked viewer; Open in 3D removed | done |
| Versions, compare and history combined | one History view; `?obj=` for one object | done |
| Data still JSON (use case) | known values render as value, status badge, sources popover, note; `shots.py` fails on `{"` | done |
| Record inspector too narrow | drawer in its own column from 1024 (R8) | done |
| Some things clickable, others not | every reference ID in any text is a ref; nothing else looks like one | done |
| Remove the slop ("gem-harn…") | the project id shows once, in the top bar; the Record subtitle and its kind are gone | done |
| Access to STEP, BOM, assembly guide (addendum) | Files by kind and part, previews in the drawer, BOM CSV, assembly guide steps, release package | done; model files mock |
| One guided live page; gallery; concepts lightbox (addendum 2) | reading order rail → Next for you → stage → drawer; version picker in the top bar; Gallery removed; variant cards with a lightbox | done; concept overlay on the viewer is a gap |

Round-2 critic findings carried over:

| Finding | State |
|---|---|
| Compare auto-selects GHA-0903 and its tint buries the model | fixed: History selects nothing; the selection glow is 0.3, was 0.6 |
| 375 px compare columns off-screen | fixed: History is one column at 375; the side-by-side views split the dock |
| Stage 13 clipped | fixed: the rail lists all 13 at 768 and up, and scrolls at 375 |
| The fold hides the word changes | not fixed: History opens short diffs, but a long word diff still folds to three lines and can hide its changes |
| Raw CEL shown | fixed: behind **CEL** per rule |
| Unchanged parts low-contrast in dark mode | changed: unchanged parts in a compare are at 0.45 opacity, were 0.25. Not checked in dark screenshots |

Round-1 accessibility fixes kept: keyboard camera and buttons, the skip link, focus return after a re-render
(and to the opener after the drawer, search and lightbox close), the polite live region, reduced motion.

### Proposed contract fields (from brief §7)

The drawer derives IF-027's facts from prose. These fields on `record/interfaces` would make them exact. All proposed:

| Field | Shape |
|---|---|
| `interfaces[].parts` | `[{ref: PN or @occurrence, role}]` |
| `interfaces[].joint` | joint id, for example `J-002` |
| `interfaces[].fits[]` | `{feature, hole: [min, max], shaft: [min, max], clearance: [min, max], source: {kind, reference}}` |
| `interfaces[].assumptions[]` | `{text, reason, confirm_at}`, rendered as ASSUMED |
| `interfaces[].decisions[]` | decision ids and dated user decisions |
| `interfaces[].description` | kept, shown as Original text |

The same split applies to `analysis.cases[].note`, `decisions[].summary` and `requirements[].rationale`.

## Handover: done and left

Done:
- Information architecture and wireframe (this file).
- Shell, stage rail, Next for you with the gate decision, per-stage content.
- Docked viewer, side-by-side mouse fix.
- Detail drawer with sub-tabs for parts, interfaces, joints, decisions, requirements, assumptions, questions, checks, gate steps, files.
- Reference links everywhere, known values with provenance.
- History with any two versions; Files, release package, `/api/files?version=` mock; search.
- Concept variant cards with a lightbox; Gallery, Flow, Walkthrough, Gate card, Viewer, Compare, Versions, Record, Events pages removed.
- Shots at 1440, 1024, 768 and 375 with the raw-JSON check.

Left:
- Structured rendering for long fields other than interfaces (analysis notes, decision summaries).
- Concept overlay on the live viewer (bhn-c9e).
- A bare route for the MCP App card, if R4 keeps it.
- Dark-theme review of every screen.
- A design and accessibility critique of this round.
- `mock/stages.json` still carries the old `surfaces` and `data` fields; the page reads only `decide` and `panel`.

## What the prototype left out of the record copy

The test project is 5.9 GB. The copy took `hw/` without `hw/motion` (1 GB) and without STEP and STL files, the
JSON, YAML and CSV under `hw/versions`, four GLBs, and `.cad-work/study-clamp-concepts`. The GLBs are the
record's tessellated exports, not the kernel's per-face GLB.

## Process notes

- Children couldn't start from the lead's process: every scout and worker launch failed on the agent's
  `mcp:context7` tool selection. The lead built the prototype itself, and the supervisor ran the critique
  children.
- Changes outside `ui/prototype/`: `LICENSES/OFL-1.1.txt` for the vendored font, and `_typos.toml`, which now
  excludes `ui/prototype/vendor/` and `ui/prototype/api/` and allows `collet` and `metalness`.

## Round 3 fixes (2026-11-30)

The design critic and the accessibility auditor both returned **MAJOR**. Each finding and its fix:

| Finding | Status | What changed |
|---|---|---|
| HIGH: 416px wide at 375; the rail strip hides History and Files | fixed | The main grid track is `minmax(0, 1fr)`. Under 768 the stage list folds behind a **Stage NN · name** button beside History and Files. All 13 stage routes, History and Files are 375 wide, and 320 at 320 |
| HIGH: the viewer scrolls away at 1024 and under | fixed | A sticky strip with **Expand viewer** (R9) |
| A stray "null" in `main` on Concept | fixed | Page renders go through `fill()`, which skips null. Every page-level `replaceChildren` call now uses it |
| The Concept scoring table needs a horizontal scroll | fixed | The criterion column wraps, the score columns are narrow, and under 768 each row stacks |
| History record fields hide the change | fixed | A folded long value starts a few words before its first change |
| The drawer stays open, covers the viewer, has no dialog role | fixed | `role="dialog"`, closes on a route change, and pushes the page from 1024 (R8). Fit limits are two lines |
| Next for you repeats "Waiting for you: Detail gate" | fixed | Each stage shows its own state (R12) |
| DRAFT on every Files row | fixed | The version's state is in the header. A row carries a badge only when its check fails |
| "NAMES" in the decision drawer | fixed | Renamed **Cites** |
| "Drop the stream" in the Live menu | fixed | Removed; noted under the event contract |
| Two version controls disagree | fixed | R11. The viewer label leads with the top-bar version: `v36, compared with v33` |
| Side-by-side crops the model | fixed | The camera frames the model for the pane's aspect, again on each switch |
| Files has no Renders section or Download | fixed | A Renders section says which versions have renders. Every row has a Download link |
| DR and GHA chips carry no names | fixed | A chip shows a short name where no title column does; every part and decision ref has its name in its tooltip and accessible name |
| The Dark toggle hides its state | fixed | A `role="switch"` with `aria-checked` and a visible Off or On |
| 2.4.11: focus reaches a covered control | fixed | The drawer covers nothing from 1024; under it, the page is inert and Tab wraps (checked at 320: Shift+Tab from Close lands on the last drawer control) |
| 1.4.10: 416px at 320, 597px with Sources open | fixed | As the first HIGH. Under 768 the Sources popover opens in the flow |
| 4.1.2: the Live toggle exposes `status` | fixed | A button with `aria-expanded` controls the menu. The connection state is spoken by the page's live region |
| 2.1.4: `/` opens search anywhere | fixed | R10 |
| 2.5.3: "2 sources" is named "Sources" | fixed | The summary has no separate name |
| 1.3.1: `/` and `#/` lack `aria-current` | fixed | The empty route resolves to the current stage before the rail marks it |
| Policy: CEL disclosures | kept | Native `<details>`. Each summary reads "CEL for: <rule>" |
| Round-4 re-check: content scrolls under the sticky strip | fixed | `--strip-h` sets both the strip's height and the page's `scroll-padding-top` (through `--sticky-h`). A route change scrolls the stage heading to just below the strip, and a focused control under it scrolls out. Tabbing through Detail, Ground, Concept, History and Files at 1024 and 375 covered no focused control. The strip clips its own content, so the compare legend no longer paints over the page |
| Round-4 re-check, 2.4.11: the expanded viewer covers History after a resize | fixed | A breakpoint change collapses the expanded viewer (checked: expand at 800, resize to 320) |
| Round-4 re-check, 2.4.3: the stage-list toggle loses focus | fixed | The toggle changes in place; focus stays on it |
| Round-4 re-check, 1.4.10: the record tabs need 404px at 320 | fixed | The tab strip wraps |
| Round-4 re-check: theme default | fixed | The theme follows `prefers-color-scheme`; the switch overrides it for the session |

`tools/shots.py` now also fails when the page is wider than the viewport. It checks every stage route at 375
and 320, Ground at 375 with Sources open, and shoots dark mode at 1440 and 375.

Not verified this round: no screen reader; Chromium only; the expanded full-screen viewer and the stacked
scoring table were checked in a screenshot, not by a critic.

## Critique

Two children reviewed the prototype at 1440, 768 and 375 wide. The design critic's verdict was **MINOR**. The
accessibility auditor checked against WCAG 2.2 AA, and its verdict was **MAJOR**. This round fixed every major
and medium finding, and the low findings that took one line. None was rejected or deferred.

### Accessibility (WCAG 2.2 AA)

| Finding | Status | What changed |
|---|---|---|
| 2.1.1 and 2.5.7: the 3D view needs a mouse drag | fixed | The canvas takes focus. The arrow keys orbit, Shift with the arrows pans, + and − zoom, and 0 resets. Buttons under the view do the same, and **Reset view** replaces Fit. |
| 2.4.1: the skip link changes the route | fixed | It moves focus to the page and leaves the URL alone. |
| 2.4.3: focus is lost after a replay step or a packet change | fixed | A re-render puts focus back on the control that caused it. If that control is now disabled, as Approve is after an approval, focus goes to the page. |
| 1.4.10: Compare is 711px wide at 320px | fixed | Field paths break at `.` and `]`, summaries wrap, and wide tables scroll inside their panel. Every route measured at 320px, Compare included, is 320px wide. |
| 4.1.3: replay milestones and events aren't announced | fixed | A hidden polite live region speaks each event that has no notice: a record change, build start, progress and finish, the model release, and a passing check. |
| 1.4.3: the note placeholder is under 4.5:1 | fixed | The placeholder uses the muted text colour: 7.14:1 in light and 8.39:1 in dark. |
| Motion policy: the live pip pulses under reduced motion | fixed | With `prefers-reduced-motion`, the live pip and the loading skeletons don't pulse. The busy spinner on a button still turns. |
| Low: the wordmark is under 24px tall at 375 | fixed | It is 32px tall. The Needs you gate link, at 21px, is now 24px too. |
| Low: some text is under 12px | fixed | Labels went from 0.72rem to 0.75rem (S1). |

### Design

| Finding | Status | What changed |
|---|---|---|
| Tree part names wrap to 4 lines at 1440 | fixed | A name stays on one line and ends in an ellipsis. The full name is its tooltip and stays in the accessible name. The column keeps its width. |
| The inspector is empty with nothing selected | fixed | It shows the version, part, subassembly, interface and operation counts, the change since the previous model, the current gate and the checks. |
| Flow: Needs you stretches, and stage 13 is hidden | fixed | Needs you fits its content. The strip still scrolls, with a shade at each edge that has more stages past it. |
| `#/stage/*` shows a literal "null", and unknown ids fall back to Ground | fixed | The stray null is gone. An unknown id shows a not-found state that offers the stage whose id contains it: `freeze` offers Design freeze. |
| Compare: field diffs are whole values | fixed | Long strings are compared word by word, with removed words struck through and added words underlined. Text over 240 characters folds to three lines behind **Show full text**. |
| Gate re-approval diff is below the evidence, flat, and terse | fixed | It sits above the evidence. Each part row opens to its before and after fields, and a removed part shows a dash. The lead line says in words which step and version it compares. |
| Per-object history sits at the end of a long inspector | fixed | A **History (N)** button at the top jumps to it. |
| The 3D selection is a thin rim | fixed | The selected part is tinted and glows in the accent colour, and the other parts fade 40% toward grey. |
| The slider misaligns the two images and uses the removed red | fixed | Both images are letterboxed into one 4:3 frame, and the divider is the accent colour. |
| The render and drawing pair is fixed | fixed | Each slider uses the compare pair when the prototype has both images, and otherwise the closest pair it has, and says why. Only the v29 → v36 drawing matches. Renders stop at v10, so no render matches. |
| The stage Data card shows raw endpoints | fixed | The API calls sit behind a **Developer** disclosure, and the stage navigation has space above it. |
| The gate page ends on "Without Apps…" | fixed | It now says that without the card, the agent posts a link in the chat and your reply there counts the same. |
| Low: no scroll cue on the mobile nav | fixed | The nav has the same edge shade as the flow strip. |
| Low: a redundant 2px selection stripe in the tree | fixed | Removed. The selected row keeps its background. |

### Not verified

- No screen reader ran. The live region, the canvas's `role="application"` and the camera buttons' names were
  checked in the DOM only.
- The checks ran in headless Chromium alone: widths at 320, 375, 768 and 1440, focus after re-renders, the
  keyboard and button camera moves (the canvas changes on each), placeholder contrast, and reduced motion.
  Firefox and Safari weren't tried.
- Only the placeholder contrast was measured in the dark theme. No one looked at dark screenshots.
- Neither critic re-reviewed the fixes.
