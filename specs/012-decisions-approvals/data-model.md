<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# Data model: Decisions and approvals

Shapes live in `contracts/` (ADR-0017). This page names the fields and their meaning. It is not a copy of the
contracts.

## Wire entities, which have contracts

### `TransitionRequest` (`flow/flow`, B1; replaces `GateDecisionRequest`, plan D2)

| Field | Meaning | Rule |
| --- | --- | --- |
| `to` | the stage the step moves to | optional; absent for a step on the current gate |
| `version` | the built version the step decides on | required for a provisional step (FR-020) |
| `decision` | `void`, a VOID the user names | needs `approval` and a provisional to withdraw (FR-010) |
| `approval` | `{channel, by, quote}` | channel `chat` or `app`; `by` and `quote` non-blank; never `form` (FR-002) |

The request has no item list (R4) and no interval citation (FR-004).

### Gate decision (`record/decision`, `gate_decision`, B1)

Fields on `main`: `id`, `kind: gate`, `title`, `date`, `status`, `gate`, `stage`, `version?`, `evidence?`,
`supersedes?`, `approval?`, `commits?`.

Added by this spec, each optional and always filled by the writer:

| Field | Meaning | FR |
| --- | --- | --- |
| `transition` | `{from, to}`, the declared edge the decision approves; absent only on the edgeless release gate | FR-015, FR-054 |
| `scope` | an `ApprovalScope`: the items, each `{kind, id, fingerprint}` | FR-024 |
| `evidence_sha256` | the evidence assessment's canonical digest at the decision | FR-032 |
| `confirms` | the migrated decisions this approval confirms | FR-046 |
| `approval` on `void` | now allowed; filled on a user-named VOID | FR-047 |
| `relaxation` | the decision that set a gate's mode other than `ask` (plan D3) | FR-051 |
| `accepts_intervals` | the decision on the same version that accepts the unproved intervals (plan D3) | FR-051 |

Spec 005 adds `approval.manifest_sha256` beside `scope` (its FR-027).

### Design decision (`record/decision`, `design_decision`, B1)

Added, each optional:

- the chosen options and the carry-forward disposition (FR-018);
- `policy`, the policy file's sha256 before and after, for a policy change (FR-052, plan D4);
- the prototype gate-key trace `{from, to}`, which only `record migrate` writes and the engine only reads (FR-053,
  plan D5).

### Approval scope and item state (`flow/flow`, read)

`ApprovalScope.items[]` is `{kind, id, fingerprint}`, and may be empty (FR-057): an empty scope covers no items, and a missing `scope` marks an unscoped decision. `ApprovedItemState` is `{kind, id, decision, status,
fingerprint}`, with `status` `approved`, `changed_since_approval` or `removed`; a removed item has no current fingerprint (FR-056, FR-059, plan D7). `ApprovedItemKind` holds nine kinds: `concept`, `envelope`, `interface`, `joint`, `part`, `requirement`, `verification`, `variant` and `scores` (FR-058, plan D6). A confirming gate decision lists confirmed removals in `removes` (FR-059). Both stay `x-status: provisional` until the
owner decides after B7.

## In-process entities, which are not wire shapes

- **Decision writer**: implements spec 001's `DecisionWriter`; renders a new decision, an update, the index and the
  link rewrites. Spec 001's boundary commits them (plan D1, task `bhn-mol-g7o.7`).
- **Decision index**: `hw/decisions/index.md`, rendered from the decisions in number order.
- **Addition**: an item at the next gate that no approval scope lists.
- **Unconfirmed items**: the derived list of B8: every `changed_since_approval` item and every migrated gate approval
  that no decision's `confirms` lists. Spec 001's commitment staleness reads it (FR-049).
- **Gate listing**: what the next human gate shows. It holds the changed items with their diffs, the additions and
  the unconfirmed migrated decisions. The `gate-packet` capability renders it.

## State of one approved item

```text
            approve (fingerprint F0 recorded)
  (absent) ───────────────────────────────▶ approved
                                             │  ▲
          fingerprint now ≠ F0, or item gone │  │ fingerprint back to F0
                                             ▼  │
                                   changed_since_approval
                                             │
              next human gate approves       │ (new decision cites the original,
                                             ▼  records F1)
                                          approved (under the new decision)
```

A freeze is refused while any item is `changed_since_approval` or any migrated decision is unconfirmed (FR-036,
FR-042). The stage and `flow.stage` never move on a change (FR-029).
