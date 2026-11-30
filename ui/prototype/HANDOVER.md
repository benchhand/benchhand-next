# benchhand live UI prototype: handover

This prototype covers the pages a designer uses while benchhand's agent works on a product. The pages are the flow view, the
gate card, the 3D viewer, compare, the record inspector, concepts, the gallery and the event stream. It runs on
the copied record of the test project `gem-harness-anchor`. Where the record can't reach a state, the page uses
mock data and carries a **Mock data** badge.

Bead: `bhn-mol-ufvj` (design-surface molecule). The visual-approval gate (`bhn-mol-688i`) is open for you.

## Information architecture (redesign round, 2026-11-30)

One live page. Every route renders inside the same shell, and the 3D viewer never unmounts.

### Shell

| Region | Job | Content |
|---|---|---|
| Top bar | Set the context | wordmark, project id once, version picker, search (`/` or Ctrl-K), live status (its menu holds the build replay), theme |
| Stage rail | Switch stages | the 13 stages with their gate states, then History and Files. The only navigation |
| Main panel | Show what's next | "Next for you" (the open gate or question), the stage's own content, then tabs Decisions, Requirements, Checks |
| Viewer dock | Watch the model | the live 3D view of the selected version, compare overlay or side by side, camera controls |
| Drawer | Detail on demand | any part, interface, decision, requirement, check, gate step or file, in sub-tabs |

Breakpoints, one column grid for every route:

| Width | Grid |
|---|---|
| 1280 and up | rail 13rem · main `minmax(0, 1fr)` · viewer `minmax(24rem, 0.9fr)`, viewer sticky |
| 768 to 1279 | rail 12rem · one column: viewer (40vh) above the main panel |
| under 768 | the rail becomes a scrolling strip under the top bar · viewer (35vh) · main panel |

The drawer is `min(34rem, 100vw)` wide and slides over the viewer column, so it is never a sliver.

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
| One screen per stage, live viewer at all times | the viewer dock never unmounts |
| What is the gate card for | a "Next for you" decision block: what you approve, what changed, blockers in words, CEL behind a disclosure |
| One overview, overlays for detail, subpages only when needed | the shell, the drawer, History and Files |
| Decisions and requirements only reachable through the viewer | tabs under every stage |
| Mouse controls don't work side by side | one orbit control per view, sharing one camera and target |
| Text needs structure (IF-027) | interfaces render as parts, joint, fit table, assumptions and decisions; prose behind "Original text" |
| Inspector too dense; viewer and inspector separate | the drawer, opening on a summary, with sub-tabs |
| Compare two specific versions; Open in 3D duplicates | History's from and to pickers drive the docked viewer |
| Versions combined with compare and history | one History view |
| Data still JSON (use case) | known values render as value, status badge and a provenance popover |
| Record inspector very narrow | the drawer is up to 34rem wide on every route |
| Some record items clickable, others not | every reference ID is a link that opens the drawer; nothing else looks like one |
| Remove the descriptive or hedging slop | subtitles, helper lines and repeated product ids removed |
| Access to STEP, BOM, assembly guide (addendum) | Files, the release package, search |
| One guided live page; gallery illogical; concepts lightbox (addendum 2) | reading order rail → Next for you → stage → drawer; Gallery removed; concept cards with a lightbox |

## Five minutes: run it and what to look at

```sh
python3 ui/prototype/tools/serve.py        # http://127.0.0.1:8765/
```

The server only serves files. It needs no install, and the JSON under `ui/prototype/api/` is committed.

1. **Flow** (`#/flow`). The 13 stages on one line, with the gates as diamonds between them. Stage 7, Detail, is
   the current stage. Below the strip are the waiting gate, every gate's state, and every provisional, void and
   approved step the record holds (DR-017 to DR-055).
2. **Walkthrough** (`#/stage/ground`, then **Next ▶** for each stage). For each stage: what you see, what you
   decide, which gate applies, which page to open, and which API call feeds it.
3. **Gate card** (`#/gate/detail`). The real v36 packet: the full check `assembly-access` fails with major and
   critical findings, so Approve is off and the page says why. Switch **Packet** to *Mock: v36 with every
   check passing* and approve. **Show as the App card** shows the MCP App form, without the page chrome.
4. **Viewer** (`#/viewer`). This is the real v36 GLB. Click a part in 3D or in the tree: both show the same
   selection, and the inspector shows its properties, parameters, interfaces, checks, decisions and history. With
   nothing selected, the inspector sums up the assembly. Turn the camera with the buttons under the view, or focus
   the view and use the arrows, Shift with the arrows, and + and −. Try Isolate, Ghost the rest,
   **Compare with v29** in Overlay and in Side by side, the version timeline, and Capture.
5. **Replay a build** (header). Start it from `#/viewer?v=v33`. The scripted event stream replays the v33 to v36
   build, and the viewer swaps to the v36 model with the camera and the selection kept. A failed check and a
   gate step follow as notices. **Events** shows the raw stream.
6. **Compare** (`#/diff`). Part, parameter and record-field diffs for six version pairs, with long text compared
   word by word, and a before/after slider for a drawing and a render.
7. **Components** (`stories.html`). Each component alone, in every state it has.

To rebuild the API from a fresh copy of the test project:

```sh
uv run --all-packages python ui/prototype/tools/build_api.py <copy-of-benchhand-test-project>
uv run --no-project --with playwright==1.65.2 python ui/prototype/tools/shots.py   # screenshots
```

`build_api.py` expects `flow.yaml` at the copy's root. The prototype took it from
`tests/fixtures/flow/prototype-412b5d9/flow.yaml`.

## Stage walkthrough

| | |
|---|---|
| ![Flow](shots/flow-1440.png) | ![Ground](shots/stage-ground-1440.png) |
| Flow view: stages, gates and history | 1 Ground |
| ![Intent](shots/stage-intent-1440.png) | ![Specify](shots/stage-specify-1440.png) |
| 2 Intent | 3 Specify |
| ![Concept](shots/stage-concept-1440.png) | ![Layout](shots/stage-layout-1440.png) |
| 4 Concept | 5 Layout |
| ![Parts](shots/stage-parts-1440.png) | ![Detail](shots/stage-detail-1440.png) |
| 6 Parts | 7 Detail (current) |
| ![BOM](shots/stage-bom-1440.png) | ![Analysis](shots/stage-analysis-1440.png) |
| 8 BOM | 9 Analysis |
| ![Critique](shots/stage-critique-1440.png) | ![Reconcile](shots/stage-reconcile-1440.png) |
| 10 Critique (mock findings) | 11 Reconcile (mock dispositions) |
| ![Design freeze](shots/stage-design_freeze-1440.png) | ![Release](shots/stage-release-1440.png) |
| 12 Design freeze | 13 Release |

The pages:

| | |
|---|---|
| ![Gate card, detail](shots/gate-detail-1440.png) | ![App card](shots/gate-app-card-1440.png) |
| Gate card: detail on v36, with a full check failing | The same packet as the MCP App card |
| ![Gate card, design freeze](shots/gate-design-freeze-1440.png) | ![Viewer](shots/viewer-1440.png) |
| A gate the record hasn't reached (mock badge) | Viewer: tree, 3D view, inspector, timeline |
| ![Overlay](shots/viewer-overlay-1440.png) | ![Compare](shots/diff-1440.png) |
| Viewer compare, v29 overlaid on v33 | Compare: parts, parameters, record fields, sliders |
| ![Record](shots/record-decisions-1440.png) | ![Versions](shots/versions-1440.png) |
| Record inspector: decisions | Versions with their gate steps and checks |
| ![Concepts](shots/concept-1440.png) | ![Gallery](shots/gallery-1440.png) |
| Concepts, with the chosen variant marked | Gallery |
| ![Events](shots/events-1440.png) | ![Components](shots/components-1440.png) |
| Event stream and event types | Components in every state |

The same pages at 768 and 375:

| 768 | 375 |
|---|---|
| ![](shots/flow-768.png) | ![](shots/flow-375.png) |
| ![](shots/gate-detail-768.png) | ![](shots/gate-detail-375.png) |
| ![](shots/viewer-768.png) | ![](shots/viewer-375.png) |
| ![](shots/diff-768.png) | ![](shots/diff-375.png) |

## Feature inventory

Status: **built** means the page shows it from the real record; **mock** means the page shows it from
invented data, badged; **gap** means the prototype doesn't answer it.

| Stage | You see, inspect or decide | Surface | Data source | Status |
|---|---|---|---|---|
| 1 Ground | Use case: purpose, users, environment, loads; open questions | Record › Use case, Open questions | `hw/product.yaml` `use_case`, `hw/requirements.yaml` | built |
| 2 Intent | The intent decision; approve the intent gate | Gate card `intent`, Record › Decisions | `flow.yaml` gate `intent`, DR-001 | built (history); approval mock |
| 3 Specify | Requirements, assumptions, interfaces, verification methods | Record › Requirements, Interfaces, Verification | `requirements.yaml`, `interfaces.yaml`, `verification.csv` | built |
| 4 Concept | Alternatives side by side, with scores; pick the variant | Concepts, Gate card `variant` | `.cad-work/study-clamp-concepts/*.png`, `scoring.csv`, `hw/concept/handoff.json` | built |
| 5 Layout | Assembly in 3D; fast and full checks; provisional and void history | Viewer, Versions, Gate card `layout_freeze` | `versions/vN/assembly.glb`, `part-map.json`, DR-017 to DR-024 | built |
| 6 Parts | Each part's parameters, material, process, interfaces, checks; build-to-build changes | Viewer inspector, Compare | `versions/vN/manifest.json` `parts.*.params`, `hw/parts/*/part.yaml` | built |
| 7 Detail | Drawings; fits on interfaces; every full-check finding and what it blocks | Gate card `detail`, Gallery, Compare | `checks/vN/*/result.json`, `drawings/vN/` | built; "all checks pass" packet is mock |
| 8 BOM | BOM against the assembly | Record › BOM, stage page | `bom.csv`, `assembly.yaml` | BOM built; reconciliation mock |
| 9 Analysis | Stack-ups and sweeps against requirements | Record › Analysis, Gate card `analysis` | `hw/analysis/cases/*/case.yaml` | cases built; gate state not reached |
| 10 Critique | Mechanical and DFM verdicts and findings | Stage page | none in the record | mock |
| 11 Reconcile | A disposition for each finding | Stage page | none in the record | mock |
| 12 Design freeze | The version to seal, the gates it rests on, changes since each approval | Gate card `design_freeze`, Versions | `flow.yaml`, versions | packet layout built; state not reached |
| 13 Release | The frozen version and its release bundle | Gate card `release`, Gallery | versions, drawings | packet layout built; bundle is a gap |
| All | Version timeline v1 to v36 with gate marks; pick any point | Viewer timeline, Versions | `versions.json` | built (3D for v26, v29, v33, v36 only) |
| All | Geometry diff: overlay and side by side, colour and shape coded, one selection | Viewer compare | `diff/<a>-<b>.json`, GLBs | built |
| All | Record and parameter diff, field by field | Compare | `versions/vN/record/*.yaml`, manifests | built |
| All | Drawing and render before/after slider | Compare | `drawings/v29,v36`, `renders/v4,v10` | built; follows the compare pair only for v29 → v36 drawings, and says why otherwise |
| All | Per-object history: each change, with its parameter or field changes | Inspector › History | manifests per version; `versions/vN/record/interfaces.yaml` | built; the decision or gate that caused each change is a gap |
| All | Gate re-approval: what changed since the gate's last step | Gate card › What changed | `diff/<a>-v36.json` | built |
| All | `changed_since_approval` items (ADR-0019) | Gate card | none | gap (shown as the part diff since the last step) |
| All | Live updates: build progress, GLB hot swap, gate opened | Header status, viewer, notices | mock SSE replay | mock |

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
| `GET /api/partmap/<v>` | `versions/vN/part-map.json` | the file | proposed (no record contract) |
| `GET /api/concepts` | concept study PNGs, `scoring.csv`, `hw/concept/handoff.json` | `{study, images, scoring, handoff}` | proposed |
| `GET /api/analysis` | `hw/analysis/**/*.yaml` | `{cases[]}` | proposed |
| `GET /data/glb/<v>.glb` | `versions/vN/assembly.glb` | binary | n/a |
| `GET /api/events` | see below | `text/event-stream` | proposed |
| `POST /api/gates/<id>/decision` | → `flow.transition` | `{version, decision, note, channel: "app"}` | gap: the gate card fakes it |

The static server maps each call to a file: `/api/diff?from=v29&to=v33` reads `api/diff/v29-v33.json`.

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
The prototype plays the stream from `api/mock/events.json`. **Drop stream** shows the reconnecting state.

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

## Mocks

| Mock | Stands in for | Where |
|---|---|---|
| Stage guidance (see, decide, where to look) | the guidance the server sends with each stage (ADR-0011) | `mock/stages.json`, Walkthrough |
| BOM reconciliation result | the BOM stage's check | Walkthrough › BOM |
| Critique findings MECH-01, DFM-03, DFM-05 | the critique stage's verdicts | Walkthrough › Critique |
| Their dispositions | the reconcile stage | Walkthrough › Reconcile |
| "v36 with every check passing" packet | a detail gate whose full check passes, so Approve works | Gate card › Packet |
| An approval or change request, and its `gate.decided` event | `flow.transition` with `channel: app` | Gate card |
| The build replay: job ids, revisions, progress steps | the live event stream | `mock/events.json`, header |
| Gate cards for analysis, design freeze and release | gates the record hasn't reached | Gate card, badged |
| Requirement evaluation marked *unknown* | CEL evaluation of the gate's requirements | Gate card › What this gate needs |

## Gaps

- The decision or gate that caused each change in an object's history. The record doesn't link a version to a
  decision, so the history shows what changed but not why.
- `changed_since_approval` (ADR-0019). The gate card shows the part diff since the gate's last step instead.
- 3D for any version other than v26, v29, v33 and v36. The other versions show their record and checks.
- Picking a face or an edge: the per-face GLB doesn't exist yet.
- A drawing and render slider for any pair. Renders stop at v10 and drawings start at v21.
- Measurement, section and explode, which the reference viewer had.
- The POST for a gate decision, and how a page authenticates to the preview host.
- A record migration: most files fail the current contracts (see above).
- The release bundle contents at stage 13.
- The App `postMessage` payloads between the MCP App shell and the page.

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
