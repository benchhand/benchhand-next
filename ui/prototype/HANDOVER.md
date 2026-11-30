# benchhand live UI prototype: handover

This prototype is the live page a designer keeps open while benchhand's agent works on a product. It holds:

- the stage rail;
- what needs the designer next;
- the current stage's content;
- a docked 3D viewer;
- a detail drawer for any object.

It runs on the copied record of the test project `gem-harness-anchor`.

Bead: `bhn-mol-ufvj` (design-surface molecule). The visual-approval gate (`bhn-mol-688i`) is open for you.

## Information architecture (redesign round, 2026-11-30)

One live page. Every route renders inside the same shell, and the 3D viewer never unmounts.

### Shell

| Region | Job | Content |
|---|---|---|
| Top bar | Set the context | wordmark, project id once, version picker, one indicator when a gate needs you, search (Ctrl-K or Cmd-K), live status (its menu holds the build replay), the dark theme switch |
| Stage rail | Switch stages | the 13 stages with their gate states, then History and Files. The only navigation |
| Main panel | Show what's next | "Next for you" (the open gate or question), the stage's own content, then tabs Decisions, Requirements, Checks |
| Viewer dock | Watch the model | the live 3D view of the selected version, compare overlay or side by side, camera controls |
| Drawer | Detail on demand | any part, interface, decision, requirement, check, gate step or file, in sub-tabs |

Breakpoints, one column grid for every route:

| Width | Grid |
|---|---|
| 1280 and up | rail 13rem · main `minmax(0, 1fr)` · viewer `minmax(24rem, 0.9fr)`, sticky under the top bar at full height |
| 768 to 1279 | rail 12rem · one column: a sticky viewer strip, `max(30vh, 14rem)`, above the main panel. **Expand viewer** grows it to 70vh |
| under 768 | top bar · one row: a **Stage NN · name** button that opens the stage list, then History and Files · a sticky viewer strip, `max(28vh, 12rem)`, under that row. **Expand viewer** makes it full screen |

The collapsed strip hides the camera buttons, Isolate and Capture; Expand shows them. The focused canvas takes the
arrow keys in either size.

From 1024 up, the drawer is a non-modal dialog in its own column on the right: 26rem from 1280, 24rem from 1024.
It pushes the page instead of covering the viewer. Under 1024 it is `min(30rem, 100vw)` and modal: the page behind
is inert and Tab wraps inside it. A route change closes it.

```wireloom
window "benchhand":
  header:
    row:
      text "benchhand" bold
      text "gem-harness-anchor"
      combo "Version" value="v36"
      button "Search" icon=search
      text "Live"
      button "Dark"
  row:
    col 180:
      list:
        item "01 Ground"
        item "02 Intent"
        item "07 Detail (now)"
        item "13 Release"
      divider
      list:
        item "History"
        item "Files"
    col fill:
      section "Next for you" accent=warning:
        text "Approve the detail on v36"
        row:
          button "Approve" primary
          button "Send back"
      section "Detail":
        text "Stage content, outputs, linked IDs"
      tabs:
        tab "Decisions" active
        tab "Requirements"
        tab "Checks"
    col fill:
      image label="Live 3D viewer" height=320
      row:
        button "Overlay"
        button "Side by side"
        button "Reset view"
```

Nobody rendered the wireframe: the project has no wireloom renderer installed.

### Routes and overlays

| Route | Shows |
|---|---|
| `#/stage/<id>` (home is the current stage) | Next for you, the stage, the Decisions, Requirements and Checks tabs |
| `#/history?from=&to=&obj=` | the version picker (any two), the part and field diff, the drawing and render slider; the viewer shows the compare. `obj` filters to one object |
| `#/files?kind=&part=` | every output of the selected version, grouped by kind, filtered by part |
| `#/files/release` | the release package: what ships and what is missing |

History and Files are the two subpages. History spans two versions, and the rest of the shell shows one. Files is a
list of outputs to fetch, not a stage's work.

Overlays: the detail drawer (part, interface, decision, requirement, check family, gate step, file), the search
dialog, the image lightbox, and the provenance popover on a known value.

### Removed

| Removed | Why |
|---|---|
| Flow page | its strip is the stage rail; its gate table is the rail's gate states and Next for you |
| Walkthrough and its Next/Previous bar | the stage rail switches stages in place |
| Gate card page | the decision block in the stage panel; a past gate step opens in the drawer |
| Viewer page and Open in 3D | the viewer is always docked |
| Compare and Versions pages | History |
| Record page | Decisions, Requirements and Checks tabs; use case in Ground; BOM in the BOM stage and Files |
| Concepts page | variant cards in the Concept stage, with a lightbox |
| Gallery | renders and drawings follow the version, in Files and in the stage that made them |
| Events page | the live status speaks each event; the event list is in this file |
| Developer: API calls | the endpoints are in this file |
| Mock-data badges, page subtitles, helper lines | they described the page instead of changing what the user does |

### Owner notes mapped

| Owner note | Change |
|---|---|
| Easier way to switch stages | the stage rail, always visible, switches in place |
| Clicking a stage in Flow jumps to the walkthrough | Flow and Walkthrough are one main panel |
| The purpose of the walkthrough | gone; each stage panel shows what is next for you |
| Microcopy; "Developer: API calls" adds nothing | removed; copy pass over every string |
| Several ways to switch stages | one: the rail |
| One screen per stage, live viewer always | the shell mounts the viewer dock once and keeps it across routes |
| What is the gate card for | a "Next for you" decision block: what you approve, what changed, blockers in words, CEL behind a disclosure |
| One overview, overlays for detail, subpages only when needed | the shell, the drawer, History and Files |
| Decisions and requirements only reachable through the viewer | tabs under every stage |
| Mouse controls don't work side by side | one orbit control per view, sharing one camera and target |
| Text needs structure (IF-027) | interfaces render as parts, joint, fit table, assumptions and decisions; prose behind "Original text" |
| Inspector too dense; viewer and inspector separate | the drawer, opening on a summary, with sub-tabs |
| Compare two specific versions; Open in 3D duplicates | History's from and to pickers drive the docked viewer |
| Versions combined with compare and history | one History view |
| Data still JSON (use case) | known values render as value, status badge and a provenance popover |
| Record inspector too narrow | the drawer is 24rem to 26rem in its own column from 1024, up to 30rem below |
| Some record items clickable, others not | every reference ID is a link that opens the drawer; nothing else looks like one |
| Remove the descriptive or hedging slop | subtitles, helper lines and repeated product ids removed |
| Access to STEP, BOM, assembly guide (addendum) | Files, the release package, search |
| One guided live page; gallery illogical; concepts lightbox (addendum 2) | reading order rail → Next for you → stage → drawer; Gallery removed; concept cards with a lightbox |

## Five minutes: run it and what to look at

```sh
python3 ui/prototype/tools/serve.py        # http://127.0.0.1:8765/
```

The server only serves files. It needs no install, and the JSON under `ui/prototype/api/` is committed.

1. **Home** opens on the current stage, Detail. **Next for you** says what you approve on v36, folds what changed
   since the gate's last step, and lists each gate rule in words with its CEL behind **CEL**. Approve is off
   because the full check `assembly-access` fails; the failing check is a link to its findings.
2. **Stage rail.** Click any stage: the main panel changes and the viewer stays. Ground shows the use case as
   values with a status and a sources popover; Concept shows the variant cards (click an image for the lightbox);
   BOM, Analysis, Critique and Reconcile show their tables.
3. **Any underlined ID** (`GHA-0005`, `IF-027`, `DR-042`, `REQ-001`, `@bush-s`, a check, a file) opens the drawer.
   `IF-027` shows its parts, fit table, the assumption flagged ASSUMED and the decisions, with the prose under
   **Original text**. A part opens on a summary with tabs for parameters, interfaces, decisions, history and files.
4. **Search**: press Ctrl-K (Cmd-K on a Mac), type `IF-027` or `bush`, press Enter.
5. **Version picker** (top bar). Drawings, files, checks and the viewer follow it. v26, v29, v33 and v36 have 3D.
6. **History** (rail). Pick any two versions. The viewer draws the compare; try **Side by side** and drag in
   either view. Below are the part and field diff, the gate steps between the two, the checks, and the drawing
   and render slider. `?obj=GHA-0005` filters to one object.
7. **Files** (rail). Every output of the selected version by kind, filtered by part; **Release package** lists
   what ships and what's missing.
8. **Live** (top bar) opens the replay: the v33 to v36 build plays as events, and the viewer swaps to v36 with the
   camera and selection kept.
9. **Components** (`stories.html`).

To rebuild the API from a fresh copy of the test project:

```sh
uv run --all-packages python ui/prototype/tools/build_api.py <copy-of-benchhand-test-project>
python3 ui/prototype/tools/build_files.py                                        # api/files/<v>.json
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
