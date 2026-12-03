# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The call site of spec 008's cut (FR-063, research R17). The chain calls ``cut`` after the outbound
provenance step and before the outbound audit, policy and validation steps, and only a call on the MCP surface
is cut."""

from __future__ import annotations

from benchhand_core.middleware.step import CallContext, CallState, Envelope, Surface


def bound(envelope: Envelope, context: CallContext) -> Envelope:
    """The envelope as the MCP surface sends it."""
    # STUB(bhn-ozek): spec 008's bound(envelope, context, budget) replaces this identity, with the budget less
    # the chain's reserve.
    return envelope


def cuts(context: CallContext) -> bool:
    """Whether a call in ``context`` is cut: only one that came through the MCP surface is."""
    return context.surface is Surface.mcp


def cut(call: CallState) -> None:
    """Cut the call's envelope when the call came through the MCP surface."""
    if cuts(call.context) and call.envelope is not None:
        call.envelope = bound(call.envelope, call.context)
