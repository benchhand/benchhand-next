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

## Live updates

`/api/events` is an open Server-Sent Events stream with keep-alive comments only (`ui/companion/tools/serve.py`).
`?live=replay` plays `api/mock/events.json` on the page; `&at=<ms>` sets when it starts. `?debug` keeps an event log on
`window.__bhEvents`.
