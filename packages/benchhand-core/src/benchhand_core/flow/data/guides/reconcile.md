<!--
SPDX-FileCopyrightText: 2026 Sjors Robroek

SPDX-License-Identifier: MPL-2.0
-->

# Reconcile

Goal: Resolve every finding of the critique by a fix, a decline or a waiver, rerun only the checks that the changes affect, and leave each finding with a recorded disposition.

The lead does this stage itself and dispatches the rework units. A rework unit is sized as a parts or a detail unit, and the lead runs at most three writer units at once.

## Steps

1. Read the findings of both reviewers with `record.read`. Group them by the part, the interface or the case they concern, and by the stage the fix belongs to.
2. Decide what each finding needs. A finding that names a defect gets a fix. A finding that names an unknown gets the missing evidence, or an explicit acceptance. Never treat a finding as closed because the work moved on.
3. Ask `flow.impact` what each change affects: the parts, the dependents, the cases and the checks that are now stale. Unaffected parts keep their evidence. Recheck from the earliest stage that a change affects.
4. Dispatch a rework unit for each affected part or case, with a self-contained brief that names the finding, the part numbers and the absolute paths of the inputs. Apply a returned delivery only after its scratch build passed. Otherwise dispatch the unit again. Apply accepted proposals to the shared record yourself, and record why you declined a proposal.
5. Build a fixed version. Run the checks of the stale cases and parts with `checks.run`, and run only the finite-element cases that the impact marks stale. A fix in an earlier stage reopens that stage and every stage built on it: rebuild them on the fixed version before you go on.
6. Before you commit a change to the record, run `recheck.verify`. A refusal names the reason. Fix it, and verify again.
7. Record a disposition for each finding. The disposition names the finding, the producer bundle it came from, its status and the reason.
   - `resolved` needs replacement evidence or a decision.
   - `declined` needs a decision.
   - `accepted_waiver` needs a decision and the waiver's subject, criterion, operating envelope, consequence and authority.
   - `accepted_not_verified` accepts one unknown result as it stands. It names the requirement, the version and the obligation.
8. When every finding has a disposition, call `flow.transition` to move to the design freeze. The flow refuses the move while a finding has no disposition.

A decline or a waiver never turns a mandatory fail or unknown into a pass. The original outcome is judged together with the disposition. A decline needs a decision with your reason. A waiver and the acceptance of an unknown are choices of the user: ask the user first, and record the decision with the user's words only after the user has answered. An earlier disposition is never edited. A later one supersedes it.

```yaml https://benchhand.github.io/benchhand/contracts/record/manufacturing-findings.schema.json
dispositions:
  - finding: wall_below_minimum_1
    producer:
      bundle: hw/checks/v3/LMP-0001
      manifest_sha256: aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
    status: declined
    reason: The lower link carries no load in service, so the thin wall stays.
    decision: DR-031
```

Report the findings by disposition, the changes you made with the version that holds them, the checks you reran, and the checks you did not need to rerun, with the reason. Give every file as an absolute path on its own line.

## Tools

- `record.read`
- `flow.impact`
- `checks.run`
- `record.add_evidence`
- `record.write_decision`
- `recheck.verify`
- `flow.transition`
