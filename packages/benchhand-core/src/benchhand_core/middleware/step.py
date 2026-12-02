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
from io import BufferedReader
from os import PathLike
from pathlib import Path
from typing import Any, Protocol

from benchhand_contracts import Envelope
from pydantic import BaseModel

from benchhand_core.middleware.containment import InputOutsideRoots, NamedRoot, open_contained
from benchhand_core.middleware.descriptors import ToolDescriptor
from benchhand_core.middleware.digest import file_sha256
from benchhand_core.record.finding import Finding

NO_PROVIDER_RAN = "no provider ran"
"""The ``warm_reason`` of a result whose work ran in no provider, which carries ``warm`` true (spec 008, FR-003)."""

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


@dataclass(frozen=True)
class ReportedInput:
    """An input file a body opened through ``open_input``: its root (None for the project), its path relative to
    that root with ``/`` separators, and the sha256 of the bytes of the opened handle (FR-051, FR-065)."""

    root: NamedRoot | None
    path: str
    sha256: str


@dataclass
class ToolReport:
    """The input files and providers a tool body reports, which provenance reads (FR-051, FR-065)."""

    context: CallContext
    inputs: list[ReportedInput] = field(default_factory=list)
    """The inputs opened inside an allowed root, in the order the body opened them."""
    refusals: list[Finding] = field(default_factory=list)
    """The ``chain.provenance.input_outside_roots`` finding of each refused input, which has no digest."""
    providers: list[str] = field(default_factory=list)
    """The registered name of each provider the body reported, in the order it reported them."""

    def provider(self, name: str) -> None:
        """Report that the call used the provider registered as ``name``. Only the name is taken: the stamp reads
        the provider's version and code digest from what spec 010's host registered, never from the provider's
        reply (FR-066)."""
        self.providers.append(str(name))

    def open_input(self, path: str | PathLike[str]) -> BufferedReader:
        """Open a reported input inside an allowed root and return its read-only handle, which the body reads and
        closes. The digest is of that handle's bytes; the path is never opened again. A refused input is kept
        in ``refusals`` and raises ``InputOutsideRoots``."""
        try:
            contained = open_contained(path, self.context)
        except InputOutsideRoots as refused:
            self.refusals.append(refused.finding.model_copy(deep=True))
            raise
        handle = contained.handle
        try:
            sha256 = file_sha256(handle)
            handle.seek(0)
        except BaseException:
            handle.close()
            raise
        self.inputs.append(ReportedInput(root=contained.root, path=contained.path, sha256=sha256))
        return handle


@dataclass(kw_only=True)
class CallState:
    """The state of one call, the one argument of every step method (research R6)."""

    descriptor: ToolDescriptor | None
    """The tool's descriptor; None only on the ``chain.dispatch.unknown_tool`` refusal, on which no inbound step
    and no body runs (FR-064)."""
    unknown_tool_digest: str | None = None
    """On the ``chain.dispatch.unknown_tool`` refusal only, the sha256 of the UTF-8 name the caller sent, which the
    audit entry and the stamp carry in its place (FR-043, FR-049). The raw name never enters the call's state, so no
    step can copy it (FR-066)."""
    context: CallContext
    report: ToolReport = field(init=False)
    """What the body reports, over the call's context."""
    arguments: JsonObject | None = None
    """The validated arguments, set by the validation step only when validation passed, never changed after."""
    input: BaseModel | None = None
    """The validated arguments as the tool's generated input model, built in strict JSON mode from the RFC 8785
    bytes of ``arguments``; set with ``arguments`` (FR-067, research R4)."""
    refusal: tuple[RefusedArgument, ...] | None = None
    """A refused validation's codes and pointers, with no values."""
    envelope: Envelope | None = None
    """The result: a refusal, a cache answer or the body's envelope, once there is one."""
    added: list[Finding] = field(default_factory=list)
    """The findings steps added that the chain hasn't yet placed in the envelope."""
    added_owners: list[str | None] = field(default_factory=list)
    """The step that added each of ``added``, by index, which the chain fills in after each step; None for one the
    body added."""
    finding_owners: list[str | None] = field(default_factory=list)
    """The step that added each finding of ``envelope``, by index, which the chain carries through placement by
    the finding object, never by its value; None for the tool's own findings and those of an envelope that ended
    the inbound pass (FR-037).

    The limit: ``owners_of_findings`` notices a change outside the chain's placement only when the number of
    findings changed. A step that reorders the findings and keeps their count goes unnoticed, and its findings
    keep the owners of the places they moved to. Steps are the chain's own code, and the constitution's
    single-user threat model (spec 003, FR-063) doesn't count a step as an adversary, so this isn't guarded."""

    def add_finding(self, finding: Finding) -> None:
        """Add a copy of a finding to the envelope through the chain, which places it (FR-027, FR-028). The
        copy keeps a later edit in the chain off an object the step keeps."""
        self.added.append(finding.model_copy(deep=True))

    def owners_of_findings(self) -> list[str | None]:
        """``finding_owners``, or None for every finding when a change outside the chain's placement left the two
        out of step, so that no finding of the tool's is then taken for a step's. An envelope whose ``findings``
        is no list, which only a malformed body result has, has no owners."""
        findings = None if self.envelope is None else self.envelope.findings
        count = len(findings) if isinstance(findings, list) else 0
        owners = self.finding_owners
        return list(owners) if len(owners) == count else [None] * count

    def __post_init__(self) -> None:
        self.report = ToolReport(self.context)


class Step(Protocol):
    """One of the chain's six steps (FR-020, FR-021, FR-026).

    The chain isolates the state it owns: the arguments, the descriptor, the envelope, the report and the added
    findings. It copies each as it comes in, and puts back its copy when a step fails. A step MUST NOT keep a
    reference to the call's state past its pass, and MUST store a copy of anything it keeps, such as a cached
    envelope."""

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
        """Called in place of ``inbound``: set ``call.arguments`` and ``call.input`` and return None, or set
        ``call.refusal`` and return the refusal."""
        ...
