# Companion: handover

The companion page (`ui/companion/`) reads the prototype's mock record API (`ui/prototype/api/`) unchanged.
This note lists what the page needs from that API and doesn't get yet.

## Proposed mock-API fields

### Parameter titles and units

Parts and diffs name parameters by their record key (`tongue_w`, `x_stop`, `aim_z`). The page shows the key as it is,
because the key is the record's own name for the value. It adds a unit only when the key carries one (`_mm`, `_deg`).

Proposed: a `param_meta` map per part in `parts/<PN>.json`, beside `params`:

```json
"param_meta": {
  "tongue_w": { "title": "Tongue width", "unit": "mm" },
  "x_stop":   { "title": "Stop position along x", "unit": "mm" }
}
```

With it, the page shows the title and unit and keeps the key as the reference. Without it, the page shows the key only.
The titles come from the part's CAD source (the parameter's comment or docstring), not from the page.

### The alternatives a decision didn't choose

Choose a design lists the alternatives DR-004 weighed. The chosen one (`concepts.handoff.variant`) has a summary
and parameters; an alternative in `concepts.handoff.alternatives` has only `id`, `label` and `disposition`, so
its row shows its name and "Not chosen" and nothing else.

Proposed: the same `summary` and `params` on each alternative, plus the reason it lost, from the decision record:

```json
"alternatives": [
  { "id": "fixed", "label": "B · Fixed shaft-root clamp", "disposition": "not-chosen",
    "summary": "…", "params": { "clamp_od_mm": 46 }, "reason": "…" }
]
```

### What a check measured

A check result has outcome counts and findings (`code`, `severity`, `subject`, `uncertainty`, `consequence`,
`remedy`). It has no criterion, no measured value and no limit, so Checks can't show "measured against the
limit". Proposed, per finding:

```json
{ "criterion": "insertion path clear of every other part", "measured": 0.0, "limit": 0.5, "unit": "mm" }
```

The page adds a unit only where the record gives one.

### A check's report file

A check's row in Files has no `url`. The page asks the record server for
`record/checks/<version>/<family>/result.json` and offers it when that answers. Proposed: a `url` on the file entry,
as the other files have.

### When an approval's basis changed

`api/mock/phases.json` `stale` is hand-written: the record keeps no hash of the results an approval rested on.
Proposed: the gate history records the check results it relied on, so "changed since" is a lookup rather than a
comparison the page makes.

## Live updates

`/api/events` is an open Server-Sent Events stream with keep-alive comments only (`ui/companion/tools/serve.py`).
`?live=replay` plays `api/mock/events.json` on the page; `&at=<ms>` sets when it starts. `?debug` keeps an event log on
`window.__bhEvents`.
