# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The chain's telemetry slot (spec 011, FR-054; research R14).

Until the MCP server spec defines the OpenTelemetry boundary the slot is empty and every call passes through.
No OpenTelemetry package is a dependency. Whatever fills the slot sees the finished envelope at commit, read
only, and MUST carry no argument values, secrets or test-project data."""

from __future__ import annotations

from typing import Protocol

from benchhand_core.middleware.step import CallState, Envelope


class Telemetry(Protocol):
    """What fills the telemetry slot."""

    def record(self, envelope: Envelope) -> None:
        """Take note of the call's final envelope. It is a copy: a change to it changes nothing the chain
        returns. Nothing but the envelope is passed, so no argument value reaches the telemetry."""
        ...


class TelemetryStep:
    """The telemetry slot's step: it hands the finished envelope to the telemetry at commit."""

    def __init__(self, telemetry: Telemetry) -> None:
        self._telemetry = telemetry

    def inbound(self, call: CallState) -> Envelope | None:
        return None

    def outbound(self, call: CallState) -> None:
        return None

    def commit(self, call: CallState) -> None:
        if call.envelope is not None:
            self._telemetry.record(call.envelope.model_copy(deep=True))
