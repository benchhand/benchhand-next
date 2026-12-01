# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

One hobbyist who designs hardware with an AI agent. The owner talks to the agent in their own chat harness and
keeps the companion page open on a second screen while the agent works. They are the project owner: they
commit the brief, the approach, the freeze and the issue, and they do it in chat, not on the page.

Their jobs on the page, in priority order:

1. Watch the design evolve live as the agent iterates, version by version. This is the primary task.
2. Compare versions: what changed, geometrically and in parameters.
3. See where the design stands and what blocks the next milestone.
4. Get files: view drawings, PDFs and renders; download STEP, STL and 3MF.
5. Look up a part's parameters or a check's numbers when needed.

## Product Purpose

Benchhand is an MCP platform for designing hardware with an agent: 3D-printed parts, assemblies and bought
hardware. The agent does the CAD (build123d), the checks (FreeCAD, FEA, motion sweeps, assembly access) and the
outputs (STEP AP242, STL, 3MF, Typst drawings, BOM). The record is a git repository of immutable versions
v1 to vN.

The companion page gives structured, read-only access to that record and live views of it. Success: the owner
glances at the second screen and sees the newest version, what changed from the last one, and what still blocks
the next milestone, without asking the agent.

## Positioning

The page is a window on an immutable, versioned engineering record that an agent writes. Every number on it comes
from a check result or a record file of a named version, and every version can be set beside any other.

## Operating Context

- Second screen, beside a chat harness. Long sessions; the agent produces a new version every few minutes during
  development (the test project spent 26 builds in Develop and verify).
- Live updates arrive as server-sent events: build progress, a new model released, a check finished, a gate
  opened. The page reads them and sends nothing back.
- The record gives five phases:
  - Brief;
  - Design;
  - Develop and verify, where most of the time goes;
  - Issue a revision;
  - Make and test, optional and off by default.
- The owner commits four things in chat: the brief, the approach (at the end of layout), the freeze and the issue.
  Approval states: approved; stale ("Approved on v4 · 3 results changed since"); accepted, not verified.
- A failed full check can never freeze or issue.

## Capabilities and Constraints

- Read-only. No questions, prompts, forms, approve buttons, suggested replies or copy-to-chat boxes. All
  conversation happens in chat.
- Render only record fields and fixed labels or templates. No narrative prose written for a mock.
- Show only what serves one of the five jobs. No field appears because the data has it (a mass column with no
  value was noise).
- Information has one home per kind: status and blockers, parts, checks, files and history.
- Where the design stands is always on screen, never behind a menu or sidebar.
- Static HTML, CSS and plain ES modules with no build step; three.js vendored; Lucide icons vendored.
- Works at 1440, 1024, 768 and 375 CSS px wide, in light and dark, with no sideways scroll.
- The 3D model exists only for some versions (in the test project v26, v29, v33 and v36); diffs exist only for
  precomputed pairs. A version without a model or a pair without a diff is a stated data gap, never a guess.
- Terminology from the record: version (v36), part number (GHA-0005), decision (DR-004), requirement (REQ-004),
  interface (IF-027), check family (`assembly-access`, `cad`), gate.

## Evidence on Hand

- The test project `gem-harness-anchor`. `ui/prototype/tools/build_api.py` and `build_files.py` copy it into
  `ui/prototype/api/` and `ui/prototype/data/`. It holds 36 versions, 22 parts on v36, 63 decisions, check
  results, files with sizes and SHA-256, GLBs for v26, v29, v33 and v36, and diffs for the six pairs among them.
- Facts the page must render correctly: on v36, assembly access fails (2 insertion paths blocked, 1 tool envelope
  missing, 5 paths not proven clear; 74 passed, 11 not applicable, of 93) and CAD passes (28 of 28). v36 has no
  FEA or sweep result. Concept D was chosen (DR-004).
- The live stream is a scripted replay (`ui/prototype/api/mock/events.json`); proposed phase fields are
  hand-written in `ui/prototype/api/mock/phases.json`. Neither is to be presented as more than it is.
- No customers, testimonials or benchmarks exist; none may be invented.

## Product Principles

1. The model is the subject. The newest version, and how it differs from the last, leads every screen.
2. Show the record, not commentary. Every string is a record field or a fixed label.
3. Relevance over completeness. Each element answers one of the owner's five jobs, or it goes.
4. One home per kind of information, in the same place on every screen.
5. A gap is shown as a gap: "No model for v35", "No result on v36", never a blank or a guess.

## Accessibility & Inclusion

WCAG 2.2 AA. Every status carries a shape and a word as well as its colour. The 3D view has a keyboard path and a text
alternative listing what changed and what fails. Reduced motion is honoured.
