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

### The designs on the Design page

The Design page shows every candidate the mock API holds, one card each: name, sketch, decision status, score with
its breakdown, and the three criteria that weigh most. The test project has more design choices than the API
serves:

| Where | Record | `concepts.json` | Page |
|---|---|---|---|
| Intent gate, DR-001: five directions (A, B, C, D, B'), D and B' carried on | 5 | 0 | 0 |
| Variant gate, DR-004: D chosen, B not chosen (`.cad-work/variant-*`) | 2 | 2 | 2 |
| Concept study `study-clamp-concepts`: A to F, sketched and scored | 6 | 6 | 6 |

The API and the page drop nothing. The earlier page read as two designs because DR-004's two options filled the
main column as "Alternatives weighed", and the six scored concepts sat in a narrow side column below the
out-of-date notes.

Proposed, so each card can show what the owner chooses by:

- `decisions[].options`: the considered options of a decision record, each with `id`, `label` and `chosen`. With
  it, the page can show DR-001's directions and DR-051's layouts.
- On each variant in `concepts.handoff`: `image` (a render of the concept scene) and `score`, when the variant gate
  scored them.
- On a concept study: `decision`, the decision record that settled it. No decision in the test project names
  `study-clamp-concepts`, so its cards read "No decision yet".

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

### A version's change summary

Develop and verify lists every built version with its check outcomes. `versions.json` has no summary of what each
version changed, so the rows show none. Proposed: `versions[].summary`, one line the build records with the
version, such as "Hinge hanger tongue 9 to 8.9 mm; bush stop -3.65 to -3.6".

### When a commitment's basis changed

No proposal: the record has the field. "Out of date" renders only from `flow.commitments[].invalidations` (record
product 1.2.0, `contracts/record/product.tsp`, model `commitment`). The chip names the basis items an invalidation
lists, such as `variant:chosen`, `scores:<candidate>` or `interface:IF-027`. Check results are never a basis item
(spec 001, FR-068 and FR-069), so a changed result never puts a commitment out of date. The flow API serves
`commitments` as the record holds them. The test project's record is legacy, has no commitments and shows no chip.

## Live updates

`/api/events` is an open Server-Sent Events stream with keep-alive comments only (`ui/companion/tools/serve.py`).
`?live=replay` plays `api/mock/events.json` on the page; `&at=<ms>` sets when it starts. `?debug` keeps an event log on
`window.__bhEvents`.
