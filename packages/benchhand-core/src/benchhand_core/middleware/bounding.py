# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The call site of spec 008's cut (FR-063, research R17). The chain calls ``cut`` after the outbound provenance
step and before the outbound audit, policy and validation steps. On the MCP surface the cut is ``bound``; on every
other surface nothing is cut, and ``cut`` calls the builder's ``refresh_guidance()`` there instead (spec 008
FR-036). Either way the findings present at this point set the order and the guidance, and each finding keeps the
owner it had."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence

from benchhand_contracts.models.common.finding_schema import BenchhandFinding

from benchhand_core.envelope import refresh_guidance
from benchhand_core.middleware.step import CallContext, CallState, Envelope, Surface


def bound(envelope: Envelope, context: CallContext) -> Envelope:
    """The envelope as the MCP surface sends it."""
    # STUB(bhn-ozek): spec 008's bound(envelope, context, budget) replaces this, with the budget less the chain's
    # reserve. It cuts nothing yet, and like the real one re-derives the order and guidance first (FR-036).
    return _refreshed(envelope)


def cuts(context: CallContext) -> bool:
    """Whether a call in ``context`` is cut: only one that came through the MCP surface is."""
    return context.surface is Surface.mcp


def cut(call: CallState) -> None:
    """Cut the call's envelope when the call came through the MCP surface, and refresh its order and guidance
    when it did not (spec 008 FR-036). Findings the steps add after this point are appended, so they change
    neither."""
    before = call.envelope
    if before is None:
        return
    after = bound(before, call.context) if cuts(call.context) else _refreshed(before)
    if isinstance(before.findings, list) and isinstance(after.findings, list):
        call.finding_owners = _owners_after(before.findings, call.owners_of_findings(), after.findings)
    call.envelope = after


def _refreshed(envelope: Envelope) -> Envelope:
    """``envelope`` with its order and guidance re-derived. One that the contract refuses, as a malformed body
    result is, stays as it is, for the outbound validation step to report."""
    if not isinstance(envelope.findings, list):
        return envelope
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
