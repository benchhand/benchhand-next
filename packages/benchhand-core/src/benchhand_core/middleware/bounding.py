# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The call site of spec 008's cut (FR-063, research R17). The chain calls ``cut`` after the outbound provenance
step and before the outbound audit, policy and validation steps. On the MCP and command-line surfaces ``cut``
calls the builder's ``refresh_guidance()`` (spec 008 FR-036), so the findings present at this point set the order
and the guidance; the debug surface prints the result with neither a cut nor a refresh (spec 011 FR-028). Only the
MCP surface is cut, by ``bound``. Each finding keeps the owner it had."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence

from benchhand_contracts import violations
from benchhand_contracts.envelope import ENVELOPE_SCHEMA_ID
from benchhand_contracts.models.common.finding_schema import BenchhandFinding

from benchhand_core.envelope import refresh_guidance
from benchhand_core.middleware.findings import holds_findings
from benchhand_core.middleware.step import CallContext, CallState, Envelope, Surface

REFRESHING_SURFACES = frozenset({Surface.mcp, Surface.cli})
"""The surfaces whose results the cut call site refreshes. Debug prints the result as the steps left it."""


def bound(envelope: Envelope, context: CallContext) -> Envelope:
    """The envelope as the MCP surface sends it."""
    # STUB(bhn-ozek): spec 008's bound(envelope, context, budget) replaces this identity, with the budget less the
    # chain's reserve. It gets the result after the cut call site has refreshed it.
    return envelope


def cuts(context: CallContext) -> bool:
    """Whether a call in ``context`` is cut: only one that came through the MCP surface is."""
    return context.surface is Surface.mcp


def refreshes(call: CallState) -> bool:
    """Whether the cut call site refreshes the call's envelope, with the findings the steps added appended: on a
    refreshing surface, for a result that then meets the envelope contract. A malformed result, from a body or a
    step, stays as it is, so outbound validation reports it rather than a refresh repairing it or failing on it
    (spec 011 FR-037)."""
    envelope = call.envelope
    if envelope is None or call.context.surface not in REFRESHING_SURFACES:
        return False
    if not holds_findings(envelope.findings):
        return False
    appended = envelope.model_copy(update={"findings": [*envelope.findings, *call.added]})
    try:
        return not violations(ENVELOPE_SCHEMA_ID, appended.to_wire())
    except ValueError:  # a value the wire form can't hold
        return False


def cut(call: CallState, *, refresh: bool, send: bool = True) -> None:
    """Refresh the order and guidance of the call's envelope when ``refresh`` holds, the answer of ``refreshes``
    (spec 008 FR-036), then cut it when ``send`` holds and the call came through the MCP surface. A job's final
    result is kept, not sent, so its finalise pass gives ``send`` false (spec 011 FR-062). Findings the steps add
    after this point are appended, so they change neither."""
    before = call.envelope
    if before is None:
        return
    rebuilt = _rebuilt(before) if refresh else None
    after = before if rebuilt is None else _refreshed(rebuilt)
    if send and cuts(call.context):
        after = bound(after, call.context)
    if after is not before:
        origin = before if rebuilt is None else rebuilt
        call.finding_owners = _owners_after(origin.findings, call.owners_of_findings(), after.findings)
    call.envelope = after


def _rebuilt(envelope: Envelope) -> Envelope | None:
    """``envelope`` with each finding rebuilt through its model's validation, so a wire-valid finding that skipped
    it, with a string where the enum belongs, sorts like any other. None when a finding fails the rebuild, so the
    result is left for outbound validation."""
    try:
        rebuilt = [
            type(finding).model_validate(finding.model_dump(mode="json", exclude_unset=True, warnings=False))
            for finding in envelope.findings
        ]
    except ValueError:  # a finding its model refuses
        return None
    return envelope.model_copy(update={"findings": rebuilt})


def _refreshed(envelope: Envelope) -> Envelope:
    """``envelope`` with its order and guidance re-derived, or as it is when the builder refuses it."""
    try:
        return refresh_guidance(envelope)
    except ValueError:
        return envelope


def _owners_after(
    before: Sequence[BenchhandFinding], owners: Sequence[str | None], after: Sequence[BenchhandFinding]
) -> list[str | None]:
    """The owner of each of ``after``, whose findings the cut copied and may have moved or dropped. Equal findings
    have equal severity, so a stable order keeps them in step; a finding the cut made has no owner."""
    waiting: defaultdict[str, list[str | None]] = defaultdict(list)
    for finding, owner in zip(before, owners, strict=True):
        waiting[_identity(finding)].append(owner)
    owned: list[str | None] = []
    for finding in after:
        queue = waiting[_identity(finding)]
        owned.append(queue.pop(0) if queue else None)
    return owned


def _identity(finding: BenchhandFinding) -> str:
    """A key that equal findings share. The text of the fields, not JSON, so a finding holding a lone surrogate,
    which a malformed body result can, still has one."""
    return repr(finding.model_dump())
