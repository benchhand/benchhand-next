# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The chain's telemetry slot (spec 011, FR-054, FR-066; research R14; data-model.md, "Field allowlists").

Until the MCP server spec defines the OpenTelemetry boundary the slot is empty and every call passes through.
No OpenTelemetry package is a dependency. Whatever fills the slot gets, at commit, one ``TelemetryRecord`` of the
finished call and nothing else: never the envelope, the arguments or the call's state. The record is built from
the telemetry allowlist, so its fields are the allowlist whatever fills the slot later: the tool's name (left
out for an unknown tool name), its access and stage-gate class (left out on a dispatch refusal), the envelope's
status, each finding's code, the duration and whether a cache answered. It holds no path, digest, argument
value, message or reason (FR-066).

The record crosses no process boundary, so ADR-0017 doesn't apply; its enums are the generated contract types.
Whatever spec 24 emits from it goes through a contract of its own."""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass
from typing import Protocol

from benchhand_contracts.models.envelope.envelope_schema import EnvelopeStatus
from benchhand_contracts.models.tool.descriptor_schema import Access, StageGateClass

from benchhand_core.middleware.step import CacheOutcome, CallState, Envelope, JsonObject


@dataclass(frozen=True, kw_only=True)
class TelemetryRecord:
    """One finished call as telemetry may see it: the telemetry allowlist of data-model.md, field for field."""

    tool: str | None
    """The tool's name; None for an unknown tool name, whose name never reaches telemetry (FR-066)."""
    access: Access | None
    """The descriptor's access; None when dispatch refused the call."""
    stage_gate_class: StageGateClass | None
    """The descriptor's stage-gate class; None when dispatch refused the call."""
    status: EnvelopeStatus
    finding_codes: tuple[str, ...]
    """Each finding's code, in the envelope's order; never a message."""
    duration_ms: int
    cached: bool
    """Whether the cache slot answered the call (FR-053)."""

    def to_json(self) -> JsonObject:
        """The record as a plain JSON object, less each field that is None."""
        wire: JsonObject = {
            "tool": self.tool,
            "access": None if self.access is None else self.access.value,
            "stage_gate_class": None if self.stage_gate_class is None else self.stage_gate_class.value,
            "status": self.status.value,
            "finding_codes": list(self.finding_codes),
            "duration_ms": self.duration_ms,
            "cached": self.cached,
        }
        return {key: value for key, value in wire.items() if value is not None}


TELEMETRY_FIELDS = frozenset(field.name for field in dataclasses.fields(TelemetryRecord))
"""The telemetry allowlist (data-model.md, "Field allowlists"): the only fields a telemetry record has."""


def telemetry_record(call: CallState, envelope: Envelope) -> TelemetryRecord:
    """The record of ``call``, whose final envelope is ``envelope``, from the telemetry allowlist alone."""
    descriptor = call.descriptor
    access, stage_gate_class = None, None
    if descriptor is not None and not call.facts.dispatch_refused:
        access, stage_gate_class = descriptor.access, descriptor.stage_gate_class
    found = envelope.findings if isinstance(envelope.findings, list) else []
    return TelemetryRecord(
        tool=None if descriptor is None else str(descriptor.name),
        access=access,
        stage_gate_class=stage_gate_class,
        status=envelope.status,
        finding_codes=tuple(str(finding.code) for finding in found),
        duration_ms=call.facts.duration_ms(),
        cached=call.cache_outcome is CacheOutcome.hit,
    )


class Telemetry(Protocol):
    """What fills the telemetry slot."""

    def record(self, record: TelemetryRecord) -> None:
        """Take note of one finished call. The record is immutable and is all telemetry gets: no envelope and no
        argument value reaches it, so it can change nothing the chain returns (FR-054)."""
        ...


class TelemetryStep:
    """The telemetry slot's step: it hands the finished call's record to the telemetry at commit."""

    def __init__(self, telemetry: Telemetry) -> None:
        self._telemetry = telemetry

    def inbound(self, call: CallState) -> Envelope | None:
        return None

    def outbound(self, call: CallState) -> None:
        return None

    def commit(self, call: CallState) -> None:
        if call.envelope is not None:
            self._telemetry.record(telemetry_record(call, call.envelope))
