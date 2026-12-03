# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The step interface of the chain (spec 011, research R6; data-model.md, "In-process entities").

Every step method takes one ``CallState`` (ruff ``PLR0913``). ``CallState`` holds no raw arguments: the chain
keeps the raw value outside it and hands it to the validation step alone, through ``ValidationStep.check``,
which the chain calls in place of validation's ``inbound`` (FR-024). These types cross no process boundary, so
ADR-0017 doesn't apply; whatever of them reaches the wire goes through a contract."""

from __future__ import annotations

import copy
import hashlib
import os
import time
from dataclasses import dataclass, field
from enum import StrEnum
from io import BufferedIOBase, BufferedReader
from os import PathLike
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from benchhand_contracts import Envelope, violations
from benchhand_contracts.provenance import PROVENANCE_SCHEMA_ID
from pydantic import BaseModel

from benchhand_core.files import FileIdentity, file_identity
from benchhand_core.middleware.containment import (
    ContainedFile,
    InputOutsideRoots,
    NamedRoot,
    check_contained,
    open_contained,
)
from benchhand_core.middleware.descriptors import ToolDescriptor
from benchhand_core.record.finding import Finding

if TYPE_CHECKING:
    from collections.abc import Buffer

NO_PROVIDER_RAN = "no provider ran"
"""The ``warm_reason`` of a result whose work ran in no provider, which carries ``warm`` true (spec 008, FR-003)."""

JsonObject = dict[str, Any]
"""A JSON object as the strict parser builds it: plain ``dict`` and ``list`` values (research R4)."""

INPUT_DEF = f"{PROVENANCE_SCHEMA_ID}#/$defs/ProvenanceInput"
"""The stamp's input entry in the contract, whose ``sha256`` rule an input's digest must meet."""
_DIGEST_REFUSED = "A reported input's sha256 is not 64 lowercase hex digits."
_DIGEST_MISMATCH = "A reported input's bytes don't match the sha256 expected of them."
_IDENTITY_CHANGED = "A reported input is no longer the file read before the call."


class InputDigestMismatch(Exception):
    """The bytes of an input opened by ``ToolReport.read_input_matching`` don't hash to the sha256 the caller
    expected, so nothing was registered. Core gives it no finding code: the caller maps it to its own refusal. Its
    message is fixed and names neither the path nor either digest (FR-066)."""

    def __init__(self) -> None:
        super().__init__(_DIGEST_MISMATCH)


class InputIdentityChanged(Exception):
    """The file ``ToolReport.pre_read_unchanged`` opened isn't the identity the caller's own read saw, so nothing
    was registered: the caller reads the bytes again to vouch for them. Core gives it no finding code. Its message
    is fixed and names no path (FR-066)."""

    def __init__(self) -> None:
        super().__init__(_IDENTITY_CHANGED)


class CacheOutcome(StrEnum):
    """How the cache slot answered a call that reached it."""

    hit = "hit"
    miss = "miss"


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
    state_dir: Path | None = None
    """The user state directory the edge read from ``BENCHHAND_STATE_DIR``, or None for the platform's user state
    folder (spec 011, FR-045; spec 003, FR-042). The core reads no environment variable of its own.
    The CLI edge sets it. STUB(bhn-mol-fvtx.5): the MCP edge still has to resolve BENCHHAND_STATE_DIR into this
    field; until it does, an MCP call leaves it None."""


@dataclass(frozen=True)
class CallFacts:
    """What the chain knows of a call that no step decides: when it began (``time.monotonic``, read before
    dispatch), whether dispatch refused it (FR-064), and the job whose final result this pass finalises, which
    only the finaliser sets (FR-043, FR-062). The audit entry reads them."""

    started: float = field(default_factory=time.monotonic)
    dispatch_refused: bool = False
    finalised_job_id: str | None = None

    def duration_ms(self) -> int:
        """The wall time of the call so far, in whole milliseconds, never negative: the ``duration_ms`` the audit
        entry and the telemetry record carry (FR-043, FR-066)."""
        return max(0, int((time.monotonic() - self.started) * 1000))


@dataclass(frozen=True)
class RefusedArgument:
    """One violation of a refused validation: its finding code and the JSON Pointer of the argument, never a
    value (FR-024)."""

    code: str
    pointer: str


@dataclass(frozen=True)
class ReportedInput:
    """An input file a body opened through ``open_input``: its root (None for the project), its path relative to
    that root with ``/`` separators, and the sha256 of the bytes the body read through the handle (FR-051,
    FR-065)."""

    root: NamedRoot | None
    path: str
    sha256: str


class InputHandle(BufferedIOBase):
    """The read-only handle ``open_input`` returns. It hashes each byte as the body reads it, so the digest is of
    the bytes the body consumed: a partial read digests only what was read, and an edit in place between two
    reads digests what the body saw (FR-065, research R10). It can't seek, so no byte is read twice or skipped
    over."""

    def __init__(self, inner: BufferedReader) -> None:
        super().__init__()
        self._inner = inner
        self._hash = hashlib.sha256()

    def hexdigest(self) -> str:
        """The sha256 of the bytes read so far."""
        return self._hash.hexdigest()

    def readable(self) -> bool:
        return True

    def read(self, size: int | None = -1, /) -> bytes:
        return self._seen(self._inner.read(size))

    def read1(self, size: int = -1, /) -> bytes:
        return self._seen(self._inner.read1(size))

    def readinto(self, buffer: Buffer, /) -> int:
        return self._seen_into(buffer, self._inner.readinto(buffer))

    def readinto1(self, buffer: Buffer, /) -> int:
        return self._seen_into(buffer, self._inner.readinto1(buffer))

    def readline(self, size: int | None = -1, /) -> bytes:
        return self._seen(self._inner.readline(-1 if size is None else size))

    def close(self) -> None:
        try:
            self._inner.close()
        finally:
            super().close()

    def _seen(self, data: bytes) -> bytes:
        self._hash.update(data)
        return data

    def _seen_into(self, buffer: Buffer, count: int) -> int:
        with memoryview(buffer) as view:
            self._hash.update(view.cast("B")[:count])
        return count


@dataclass(frozen=True)
class _OpenedInput:
    """An input as it was opened: where it lies, and the handle whose digest grows as the body reads."""

    root: NamedRoot | None
    path: str
    handle: InputHandle

    def reported(self) -> ReportedInput:
        return ReportedInput(root=self.root, path=self.path, sha256=self.handle.hexdigest())


@dataclass
class ToolReport:
    """The input files and providers a tool body reports, which provenance reads (FR-051, FR-065).

    While the body runs, each opened input's digest grows with its reads. ``freeze`` fixes each at the bytes read
    so far, and the chain calls it as the body returns, so no read after that changes the stamp. A copy is
    frozen the same way: it holds no handle, and a later read changes no copy."""

    context: CallContext
    refusals: list[Finding] = field(default_factory=list)
    """The ``chain.provenance.input_outside_roots`` finding of each refused input, which has no digest."""
    providers: list[str] = field(default_factory=list)
    """The registered name of each provider the body reported, in the order it reported them."""
    _opened: list[_OpenedInput | ReportedInput] = field(default_factory=list, repr=False)

    @property
    def inputs(self) -> list[ReportedInput]:
        """The inputs opened inside an allowed root, in the order the body opened them, each with the digest of
        the bytes read through its handle so far."""
        return [item.reported() if isinstance(item, _OpenedInput) else item for item in self._opened]

    def provider(self, name: str) -> None:
        """Report that the call used the provider registered as ``name``. Only the name is taken: the stamp reads
        the provider's version and code digest from what spec 010's host keeps, never from the provider's reply
        (FR-066)."""
        self.providers.append(str(name))

    def open_input(self, path: str | PathLike[str]) -> InputHandle:
        """Open a reported input inside an allowed root and return its read-only handle, which the body reads and
        closes. The digest is of the bytes the body reads through that handle; the path is never opened again.
        A refused input is kept in ``refusals`` and raises ``InputOutsideRoots``."""
        contained = self._open_contained(path)
        handle = InputHandle(contained.handle)
        self._opened.append(_OpenedInput(root=contained.root, path=contained.path, handle=handle))
        return handle

    def read_input_matching(self, path: str | PathLike[str], expected_sha256: str) -> bytes:
        """Open a reported input as ``open_input`` does, read all of it, and return its bytes, registering the
        input only when they hash to ``expected_sha256``. The stamp then names the bytes the caller checked.

        On a mismatch nothing is registered and ``InputDigestMismatch`` is raised, which is neither a refusal
        nor any other failure here. The checks of ``open_input`` still apply (FR-065): a refused input is kept in
        ``refusals`` and raises ``InputOutsideRoots``. An ``expected_sha256`` that breaks the contract's pattern
        raises ``ValueError`` with a fixed message before the file is opened, as in ``pre_read_input``."""
        expected = _given_digest(None, expected_sha256)
        contained = self._open_contained(path)
        with contained.handle as handle:
            data = handle.read()
        digest = hashlib.sha256(data).hexdigest()
        if digest != expected:
            raise InputDigestMismatch
        self._opened.append(ReportedInput(root=contained.root, path=contained.path, sha256=digest))
        return data

    def _open_contained(self, path: str | PathLike[str]) -> ContainedFile:
        try:
            return open_contained(path, self.context)
        except InputOutsideRoots as refused:
            self.refusals.append(refused.finding.model_copy(deep=True))
            raise

    def pre_read_input(
        self,
        root: NamedRoot | None,
        path: str,
        *,
        data: bytes | None = None,
        sha256: str | None = None,
    ) -> None:
        """Report an input the edge read before the call, under ``root`` (None for the project) at the contained
        relative path ``path``, with either the bytes it read (``data``) or their ``sha256``. The stamp then
        carries that digest, so it names the bytes the loader read and validated, and the file isn't read again.

        The checks of ``open_input`` still apply (FR-065): the file is opened and closed unread, and ``path`` must
        be the contained relative path of ``root``. A file missing inside ``root`` raises ``FileNotFoundError``.
        One that isn't a regular file contained under ``root`` is refused: its finding is kept in ``refusals`` and
        ``InputOutsideRoots`` is raised. Neither registers anything. A ``sha256`` that breaks the contract's
        pattern raises ``ValueError`` with a fixed message before the file is opened and registers nothing;
        giving both or neither of ``data`` and ``sha256`` raises ``TypeError``.

        This checks where the file lies, never its bytes: the trusted edge that calls it vouches that ``data`` or
        ``sha256`` is what its own earlier read of that file gave."""
        digest = _given_digest(data, sha256)
        try:
            check_contained(root, str(path), self.context)
        except InputOutsideRoots as refused:
            self.refusals.append(refused.finding.model_copy(deep=True))
            raise
        self._opened.append(ReportedInput(root=root, path=str(path), sha256=digest))

    def pre_read_unchanged(self, path: str | PathLike[str], sha256: str, identity: FileIdentity) -> None:
        """Report an input the edge read before the call at ``path``, as ``open_input`` takes it, with the
        ``sha256`` of the bytes it read, when the file is still the one that read went through. The file is opened
        once, inside an allowed root, and closed unread. The ``fstat`` of that descriptor must give ``identity``,
        what ``file_identity`` gave of the descriptor of the edge's own read, and the input is registered under
        the root and contained path that same open names, so a link is reported at its target and, where roots
        nest, under the first that holds the file.

        A different identity raises ``InputIdentityChanged`` and registers nothing: the caller reads the bytes
        again to vouch for them. A refused input is kept in ``refusals`` and raises ``InputOutsideRoots``; a
        missing one raises ``FileNotFoundError``. A ``sha256`` that breaks the contract's pattern raises
        ``ValueError`` with a fixed message before the file is opened."""
        digest = _given_digest(None, sha256)
        contained = self._open_contained(path)
        with contained.handle as handle:
            found = file_identity(os.fstat(handle.fileno()))
        if found != identity:
            raise InputIdentityChanged
        self._opened.append(ReportedInput(root=contained.root, path=contained.path, sha256=digest))

    def freeze(self) -> None:
        """Fix each opened input's digest at the bytes read through its handle so far."""
        self._opened = list(self.inputs)

    def __deepcopy__(self, memo: dict[int, Any]) -> ToolReport:
        copied = ToolReport(
            copy.deepcopy(self.context, memo),
            [finding.model_copy(deep=True) for finding in self.refusals],
            list(self.providers),
        )
        copied._opened = list(self.inputs)  # frozen entries: the copy shares no handle
        return copied


def _given_digest(data: bytes | None, sha256: str | None) -> str:
    """The digest of an input read before the call: of ``data``, or ``sha256`` once it meets the contract."""
    if (data is None) == (sha256 is None):
        raise TypeError("Report an input read before the call with either its bytes or its sha256.")
    if data is not None:
        return hashlib.sha256(bytes(data)).hexdigest()
    digest = str(sha256)
    if violations(f"{INPUT_DEF}/properties/sha256", digest):  # judged alone, so no path violation can hide it
        raise ValueError(_DIGEST_REFUSED)
    return digest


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
    facts: CallFacts = field(default_factory=CallFacts)
    """The chain's facts of the call, which no step changes."""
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
    cache_outcome: CacheOutcome | None = None
    """What the cache slot did with the call: None when it didn't look (an empty slot, a refused call, or a failed
    lookup), ``miss`` when the cache had no answer, ``hit`` when it answered, in which case the envelope carries
    the miss's stamp with ``cached`` true and the provenance step leaves that stamp alone (FR-050, FR-053)."""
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
        """After the whole outbound pass, on the audit, cache and telemetry steps only, in that order: record the
        final result, and on the cache step store an ``ok`` miss."""
        ...


class ValidationStep(Step, Protocol):
    """The validation step, the only step that receives the raw arguments (FR-024)."""

    def check(self, raw: JsonObject, call: CallState) -> Envelope | None:
        """Called in place of ``inbound``: set ``call.arguments`` and ``call.input`` and return None, or set
        ``call.refusal`` and return the refusal."""
        ...
