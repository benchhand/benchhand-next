# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The flow engine's decision writer (spec 012, AP-1; bead `bhn-pu2`).

`FlowDecisionWriter` implements spec 001's `DecisionWriter` seam. It renders the version 3 decision file that
the write boundary (`flow.boundary`) puts into its record transaction, through the record store's one renderer
(`render_new_decision`), which checks the file name, the front matter and that the id matches. It reads no file,
never calls `save_decision` and takes no lock (FR-005): the boundary holds the project lock, gives the decision
its number (`next_decision_id`: one past the highest number any decision file name carries, starting at DR-001,
and refused past DR-999, FR-006), writes the file and regenerates `design/decisions/index.md` in the same
transaction (FR-008). A refusal happens before the transaction writes, so `design/decisions/` stays as it was
(FR-007).

A new gate decision is complete when it carries:

- `evidence_sha256`, the evidence assessment's digest at the decision, on every gate decision (FR-032);
- `transition`, the edge it approves, on every gate decision but the release decision, which sits on no edge and
  carries none (FR-015, FR-054).

The engine fills both from the request and the record; the writer refuses a gate decision that lacks one, with a
finding that carries a stable code, the decision file's path, the field's JSON pointer and the action that fixes
it (FR-044). Whether the transition is one the flow declares is the interpreter's check (spec 012, FR-016).

An update of a decision that exists (`render_update`) applies none of these rules, so a gate decision written in
the 2.0.0 shape, which has neither field, still takes a retitle or a status change (FR-054, FR-013).
"""

from __future__ import annotations

from dataclasses import dataclass

from benchhand_contracts import Finding
from benchhand_contracts.models.record.decision_schema import GateDecision

from benchhand_core.flow.findings import EVIDENCE_DIGEST_MISSING, TRANSITION_MISSING
from benchhand_core.record.errors import RecordError
from benchhand_core.record.finding import error, pointer
from benchhand_core.record.model import Decision
from benchhand_core.record.store import render_new_decision

RELEASE_GATE = "release"
"""The one gate that sits on no edge (spec 001, FR-057): its decision carries no transition."""

_TRANSITION_MISSING = "the gate decision names no transition, and only the release gate sits on no edge"
_TRANSITION_ACTION = "Set transition to the declared edge the gate decision approves."
_EVIDENCE_DIGEST_MISSING = "the gate decision carries no evidence_sha256"
_EVIDENCE_DIGEST_ACTION = "Set evidence_sha256 to the evidence assessment's digest at the decision."


class TransitionMissingError(RecordError):
    """A new gate decision on an edge names no transition."""

    code = TRANSITION_MISSING

    def findings(self) -> list[Finding]:
        return [
            error(
                TRANSITION_MISSING,
                self.path,
                _TRANSITION_MISSING,
                pointer=pointer("transition"),
                action=_TRANSITION_ACTION,
            )
        ]


class EvidenceDigestMissingError(RecordError):
    """A new gate decision carries no evidence digest."""

    code = EVIDENCE_DIGEST_MISSING

    def findings(self) -> list[Finding]:
        return [
            error(
                EVIDENCE_DIGEST_MISSING,
                self.path,
                _EVIDENCE_DIGEST_MISSING,
                pointer=pointer("evidence_sha256"),
                action=_EVIDENCE_DIGEST_ACTION,
            )
        ]


def _check_gate_fields(decision: Decision, path: str) -> None:
    front = decision.front
    if not isinstance(front, GateDecision):
        return
    if front.evidence_sha256 is None:
        raise EvidenceDigestMissingError(path, _EVIDENCE_DIGEST_MISSING)
    if front.transition is None and front.gate != RELEASE_GATE:
        raise TransitionMissingError(path, _TRANSITION_MISSING)


@dataclass(frozen=True)
class FlowDecisionWriter:
    """The decision writer of the flow engine: the record store's rendering of a new decision file, and, for a
    new gate decision, the transition and the evidence digest the contract leaves optional for a record written
    before them."""

    def render(self, decision: Decision) -> tuple[str, str]:
        path, text = render_new_decision(decision)
        _check_gate_fields(decision, path)
        return path, text

    def render_update(self, decision: Decision) -> tuple[str, str]:
        return render_new_decision(decision)


__all__ = ["RELEASE_GATE", "FlowDecisionWriter"]
