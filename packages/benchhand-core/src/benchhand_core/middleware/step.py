# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The step interface of the chain (spec 011, research R6; data-model.md, "In-process entities").

Every step method takes one ``CallState`` (ruff ``PLR0913``). ``CallState`` holds no raw arguments: the chain
keeps the raw value outside it and hands it to the validation step alone, through ``ValidationStep.check``,
which the chain calls in place of validation's ``inbound`` (FR-024). These types cross no process boundary, so
ADR-0017 doesn't apply; whatever of them reaches the wire goes through a contract."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any, Protocol

from benchhand_contracts.models.envelope.envelope_schema import BenchhandMcpToolResultEnvelopeProvisional

from benchhand_core.middleware.descriptors import ToolDescriptor
from benchhand_core.record.finding import Finding

Envelope = BenchhandMcpToolResultEnvelopeProvisional

JsonObject = dict[str, Any]
"""A JSON object as the strict parser builds it: plain ``dict`` and ``list`` values (research R4)."""


class Surface(StrEnum):
    """Where a call came from. Edge code sets it, never a client value (FR-064)."""

    mcp = "mcp"
    debug = "debug"
    cli = "cli"


@dataclass(frozen=True, kw_only=True)
class CallContext:
    """What trusted edge code knows about one call (FR-024, FR-065). The named roots are the folders of
    ``user-config``, ``package`` and ``provider``; a root the call has no folder for is None."""

    project_root: Path | None
    session_id: str
    call_id: str
    benchhand_version: str
    surface: Surface
    user_config_root: Path | None = None
    package_root: Path | None = None
    provider_root: Path | None = None


@dataclass(frozen=True)
class RefusedArgument:
    """One violation of a refused validation: its finding code and the JSON Pointer of the argument, never a
    value (FR-024)."""

    code: str
    pointer: str


@dataclass
class ToolReport:
    """The input files and providers a tool body reports, which provenance reads (FR-051, FR-065). Containment
    (bhn-u5hi) adds ``open_input`` and provenance (bhn-r4e5) adds the reported entries, whose shapes are the
    stamp's contract."""


@dataclass(kw_only=True)
class CallState:
    """The state of one call, the one argument of every step method (research R6)."""

    descriptor: ToolDescriptor
    context: CallContext
    report: ToolReport = field(default_factory=ToolReport)
    arguments: JsonObject | None = None
    """The validated arguments, set by the validation step only when validation passed, never changed after."""
    refusal: tuple[RefusedArgument, ...] | None = None
    """A refused validation's codes and pointers, with no values."""
    envelope: Envelope | None = None
    """The result: a refusal, a cache answer or the body's envelope, once there is one."""
    added: list[Finding] = field(default_factory=list)
    """The findings steps added that the chain hasn't yet placed in the envelope."""

    def add_finding(self, finding: Finding) -> None:
        """Add a finding to the envelope through the chain, which places it by severity (FR-027, FR-028)."""
        self.added.append(finding)


class Step(Protocol):
    """One of the chain's six steps (FR-020, FR-021, FR-026)."""

    def inbound(self, call: CallState) -> Envelope | None:
        """Before the body: None to go on, or an envelope that ends the inbound pass."""
        ...

    def outbound(self, call: CallState) -> None:
        """After the body or the envelope that ended the inbound pass, in reverse order."""
        ...

    def commit(self, call: CallState) -> None:
        """After the whole outbound pass, on the audit and telemetry steps only: record the final result."""
        ...


class ValidationStep(Step, Protocol):
    """The validation step, the only step that receives the raw arguments (FR-024)."""

    def check(self, raw: JsonObject, call: CallState) -> Envelope | None:
        """Called in place of ``inbound``: set ``call.arguments`` and return None, or set ``call.refusal`` and
        return the refusal."""
        ...
