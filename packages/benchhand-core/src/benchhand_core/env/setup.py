# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The setup planner (spec 009, B5; research R8; data-model.md, Setup and Step states).

Each :class:`StepSource` plans one owner's steps, as ``env/setup``'s ``SetupStep``, and runs them. The
:class:`SetupPlanner` joins the steps of its sources, in source order, into the ``SetupResult`` payload of
``env.setup``. With nothing missing the plan has no step (FR-032), and a source that isn't installed is simply
not given to the planner, so it adds no step.

Consent and the reviewed plan (FR-032, FR-033, FR-067; security S2): a call without ``apply`` returns the plan
and runs nothing. An apply, or a FreeCAD download, without ``consent`` is refused with
``setup.consent_missing``. An apply recomputes the plan and compares its digest with the ``plan_sha256`` the user
reviewed; any difference is refused with ``setup.plan_changed`` and the new plan, before any step runs. The
digest is spec 011's RFC 8785 sha256 of what the contract binds: the project root by its resolved path and its
file-system identity, each step's id, kind, destination and branch, and each download's URL and SHA-256.

The run (FR-035, FR-036): steps run in plan order. A manual step is never run and stays ``planned``. A step that
needs FreeCAD is skipped when the FreeCAD download was declined, failed or was refused on its SHA-256, and every
other step still runs. A failed step keeps the fix its source gave for that kind of failure.

The planner fails closed. A source that raises, or plans a step the contract refuses, is never read as "nothing
missing": the plan carries ``setup.source_failed`` and an apply of it is refused. The planner writes nothing of
its own and registers no agent host (FR-038); every effect is a source's step. Its findings hold fixed messages,
a step or source id and at most an errno or exception name, never a host path or a value a source returned."""

from __future__ import annotations

import errno
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Protocol

from benchhand_contracts import Finding, violations
from benchhand_contracts.models.common.finding_schema import Severity
from benchhand_contracts.models.env.setup_schema import BenchhandSetupArgumentsProvisional as SetupInput
from benchhand_contracts.models.env.setup_schema import SetupResult, SetupStep, StepKind, StepState
from pydantic import JsonValue

from benchhand_core.middleware.digest import canonical_sha256

__all__ = [
    "CONSENT_MISSING",
    "FREECAD_DOWNLOAD_STEP",
    "MAIN_LINE_STEP",
    "PLAN_CHANGED",
    "SOURCE_FAILED",
    "STEP_FAILED",
    "WITHOUT_FREECAD",
    "SetupContext",
    "SetupInput",
    "SetupOutcome",
    "SetupPlanner",
    "StepDone",
    "StepFailed",
    "StepOutcome",
    "StepSkipped",
    "StepSource",
    "display_path",
    "installed_sources",
    "render_plan",
]

CONSENT_MISSING = "setup.consent_missing"
"""An apply or a FreeCAD download without consent (FR-033)."""
PLAN_CHANGED = "setup.plan_changed"
"""An apply whose reviewed digest isn't the recomputed plan's (FR-067)."""
SOURCE_FAILED = "setup.source_failed"
"""A source raised while planning, or planned a step the contract refuses."""
STEP_FAILED = "setup.step_failed"
"""A step whose source raised, or gave no outcome the planner knows, while it ran."""

MAIN_LINE_STEP = "record.main_line"
"""The main-line step's id, the only step that names a branch (``env/setup`` 0.1.0)."""
FREECAD_DOWNLOAD_STEP = "freecad.download"
"""The managed FreeCAD download's step id, the contract's example id, which spec 28's source plans."""
WITHOUT_FREECAD = ("drawings", "assemblies", "FEA")
"""What stays unavailable until a supported FreeCAD is present (FR-035)."""

_STEP_SCHEMA = "https://benchhand.github.io/benchhand/contracts/env/setup.schema.json#/$defs/SetupStep"
_TOOL = "env.setup"
"""The subject of a finding about the whole call."""

_OS_ERROR_FIX = (
    "Check that the step's destination is writable and has free space, then run benchhand setup again."
)
_ERROR_FIX = "Run benchhand doctor to find what is missing, then run benchhand setup again."
_DECLINED = "The FreeCAD download was declined."


def installed_sources() -> tuple[StepSource, ...]:
    """The step sources this install has, in plan order, for the ``env.setup`` body."""
    # STUB(bhn-8cz7): the managed-files, main-line and Linux system-library sources join here.
    # STUB(bhn-unr7): spec 28's managed FreeCAD download source joins here, planning FREECAD_DOWNLOAD_STEP.
    return ()


@dataclass(frozen=True)
class SetupContext:
    """What a source plans and runs against: the resolved project root, and the home folder that ``~`` stands
    for in what the plan shows (FR-065), or None when there is none."""

    root: Path
    home: Path | None

    def display(self, path: Path) -> str:
        """``path`` as a plan shows it, with ``~`` for the home folder."""
        return display_path(path, self.home)


@dataclass(frozen=True)
class StepDone:
    """The step did what it planned. ``written`` names each file it wrote, as :func:`display_path` shows it."""

    written: tuple[str, ...] = ()


@dataclass(frozen=True)
class StepSkipped:
    """The step's precondition doesn't hold, such as the main-line step outside a git repository."""

    reason: str


@dataclass(frozen=True)
class StepFailed:
    """The step failed. ``code`` is the finding code of this kind of failure and ``fix`` what to run next, distinct
    for each kind (FR-036). ``refused_sha256`` marks a download refused on its pinned SHA-256 (FR-034)."""

    code: str
    fix: str
    refused_sha256: bool = False


type StepOutcome = StepDone | StepSkipped | StepFailed


class StepSource(Protocol):
    """One owner's setup steps (data-model.md, Runtime entities)."""

    @property
    def name(self) -> str:
        """The source's stable id, in the step-id form, which a finding names."""
        ...

    def plan(self, context: SetupContext) -> Sequence[SetupStep]:
        """The steps that would install what this source finds missing, each ``planned``, in the order they
        run; empty when nothing is. It reads and never writes. Its destinations, the main-line branch and its
        downloads' URL and SHA-256 are what the plan digest binds, so it must plan the same steps for the same
        machine. It raises when it can't tell what is missing."""
        ...

    def run(self, step: SetupStep, context: SetupContext) -> StepOutcome:
        """Run one of the automatic steps this source planned, a copy of it."""
        ...


@dataclass(frozen=True)
class SetupOutcome:
    """The result of one ``env.setup`` call. ``refusal`` is the reason code of a refused call, and ``result``
    then holds the plan as it is now, with every step ``planned``. ``findings`` come in the order they arose:
    a failed step's finding, or the refusal's. ``written`` names each file the run's steps wrote."""

    result: SetupResult
    findings: tuple[Finding, ...] = ()
    refusal: str | None = None
    written: tuple[str, ...] = ()


@dataclass(frozen=True)
class _Planned:
    source: StepSource
    step: SetupStep


@dataclass(frozen=True)
class _Plan:
    context: SetupContext
    identity: dict[str, JsonValue]
    planned: tuple[_Planned, ...]
    findings: tuple[Finding, ...]

    @property
    def steps(self) -> list[SetupStep]:
        return [item.step.model_copy(deep=True) for item in self.planned]

    @property
    def digest(self) -> str:
        return canonical_sha256(
            {"project_root": self.identity, "steps": [_bound(item.step) for item in self.planned]}
        )

    def result(
        self, steps: list[SetupStep] | None = None, applied: bool = False, unavailable: Sequence[str] = ()
    ) -> SetupResult:
        return SetupResult(
            applied=applied,
            project_root=self.context.display(self.context.root),
            steps=self.steps if steps is None else steps,
            unavailable=list(unavailable),
            plan_sha256=self.digest,
        )


class SetupPlanner:
    """Plans and runs the steps of ``sources``, in their order, for the ``env.setup`` body."""

    def __init__(self, sources: Iterable[StepSource], home: Path | None) -> None:
        self._sources = tuple(sources)
        self._home = home

    def plan(self, root: Path) -> SetupOutcome:
        """The plan for the project at ``root``, running nothing: the first call of research R8."""
        plan = self._plan(root)
        return SetupOutcome(plan.result(), plan.findings)

    def call(self, root: Path, arguments: SetupInput) -> SetupOutcome:
        """One ``env.setup`` call for the project at ``root``: the plan, a refusal, or the run of the plan."""
        plan = self._plan(root)
        if (arguments.apply or arguments.download_freecad) and not arguments.consent:
            message = "Setup changes nothing without consent to the plan."
            return _refused(
                plan, CONSENT_MISSING, message, "Run benchhand setup --yes, or answer yes at its prompt."
            )
        if not arguments.apply:
            return SetupOutcome(plan.result(), plan.findings)
        if plan.findings:
            return SetupOutcome(plan.result(), plan.findings, SOURCE_FAILED)
        if arguments.plan_sha256 != plan.digest:
            message = "The plan changed after it was reviewed, so no step ran."
            return _refused(
                plan, PLAN_CHANGED, message, "Review the new plan, then run benchhand setup again."
            )
        return _Run(plan, arguments.download_freecad).outcome()

    def _plan(self, root: Path) -> _Plan:
        context = SetupContext(root.resolve(), self._home)
        planned: list[_Planned] = []
        findings: list[Finding] = []
        for source in self._sources:
            steps, failure = _source_steps(source, context, {item.step.id for item in planned})
            planned += [_Planned(source, step) for step in steps]
            findings += [] if failure is None else [failure]
        return _Plan(context, _root_identity(context.root), tuple(planned), tuple(findings))


class _Freecad(Enum):
    """Whether FreeCAD is there for a step that needs it, and if not, why."""

    PRESENT = "present"
    PENDING = "pending"
    DECLINED = "declined"
    FAILED = "failed"
    REFUSED = "refused"


_NEEDS_FREECAD = {
    _Freecad.PENDING: "It needs FreeCAD, and the download hasn't run.",
    _Freecad.DECLINED: "It needs FreeCAD, and the download was declined.",
    _Freecad.FAILED: "It needs FreeCAD, and the download failed.",
    _Freecad.REFUSED: "It needs FreeCAD, and the download was refused on its SHA-256.",
}


class _Run:
    """One run of a plan the user consented to."""

    def __init__(self, plan: _Plan, download_freecad: bool) -> None:
        self.plan = plan
        self.download_freecad = download_freecad
        downloads = any(item.step.id == FREECAD_DOWNLOAD_STEP for item in plan.planned)
        self.freecad = _Freecad.PENDING if downloads else _Freecad.PRESENT
        self.ran = False
        self.findings: list[Finding] = []
        self.written: list[str] = []

    def outcome(self) -> SetupOutcome:
        steps = [self._take(item) for item in self.plan.planned]
        unavailable = () if self.freecad is _Freecad.PRESENT else WITHOUT_FREECAD
        result = self.plan.result(steps, self.ran, unavailable)
        return SetupOutcome(result, tuple(self.findings), None, tuple(self.written))

    def _take(self, item: _Planned) -> SetupStep:
        step = item.step
        if step.kind is StepKind.manual:
            return step.model_copy(deep=True)
        if step.id == FREECAD_DOWNLOAD_STEP and not self.download_freecad:
            self.freecad = _Freecad.DECLINED
            return _settled(step, StepState.skipped, skip_reason=_DECLINED)
        if step.needs_freecad and self.freecad is not _Freecad.PRESENT:
            return _settled(step, StepState.skipped, skip_reason=_NEEDS_FREECAD[self.freecad])
        self.ran = True
        outcome, cause = _invoke(item, self.plan.context)
        if step.id == FREECAD_DOWNLOAD_STEP:
            self.freecad = _freecad_after(outcome)
        return self._settle(step, outcome, cause)

    def _settle(self, step: SetupStep, outcome: StepOutcome, cause: str | None) -> SetupStep:
        match outcome:
            case StepDone(written=written):
                self.written += written
                return _settled(step, StepState.done)
            case StepSkipped(reason=reason):
                return _settled(step, StepState.skipped, skip_reason=reason)
            case StepFailed(code=code, fix=fix):
                self.findings.append(_step_failure(step, code, fix, cause))
                return _settled(step, StepState.failed, fix=fix)


def _source_steps(
    source: StepSource, context: SetupContext, taken: set[str]
) -> tuple[list[SetupStep], Finding | None]:
    """The steps ``source`` plans, each a copy, or none and the finding of why they can't be planned."""
    try:
        steps = list(source.plan(context))
    except Exception as error:  # A source that can't tell what is missing fails the plan, never empties it.
        return [], _source_failure(source, _cause(error))
    copies: list[SetupStep] = []
    for step in steps:
        if not _plannable(step) or step.id in taken:
            return [], _source_failure(source, "a step the contract refuses")
        taken = taken | {step.id}
        copies.append(step.model_copy(deep=True))
    return copies, None


def _plannable(step: object) -> bool:
    """Whether ``step`` is a ``planned`` step the ``env/setup`` contract accepts, with its ``if``/``then`` rules,
    which the generated model leaves out: the branch on ``record.main_line`` only, no destination on a manual
    step."""
    if not isinstance(step, SetupStep):
        return False
    if step.state is not StepState.planned:
        return False
    return not violations(_STEP_SCHEMA, step.model_dump(mode="json", exclude_none=True))


def _invoke(item: _Planned, context: SetupContext) -> tuple[StepOutcome, str | None]:
    """The outcome of running ``item``, and the errno or exception name when its source raised."""
    try:
        outcome = item.source.run(item.step.model_copy(deep=True), context)
    except OSError as error:
        return StepFailed(STEP_FAILED, _OS_ERROR_FIX), _cause(error)
    except Exception as error:  # A step's source failing fails that step only (FR-035).
        return StepFailed(STEP_FAILED, _ERROR_FIX), _cause(error)
    if isinstance(outcome, StepDone | StepSkipped | StepFailed) and _wellformed(outcome):
        return outcome, None
    return StepFailed(STEP_FAILED, _ERROR_FIX), "an outcome setup doesn't know"


def _wellformed(outcome: StepOutcome) -> bool:
    match outcome:
        case StepSkipped(reason=reason):
            return bool(reason)
        case StepFailed(code=code, fix=fix):
            return bool(fix) and not violations(_FINDING_CODE_SCHEMA, code)
        case _:
            return all(isinstance(path, str) for path in outcome.written)


_FINDING_CODE_SCHEMA = (
    "https://benchhand.github.io/benchhand/contracts/common/finding.schema.json#/$defs/FindingCode"
)


def _freecad_after(outcome: StepOutcome) -> _Freecad:
    match outcome:
        case StepDone():
            return _Freecad.PRESENT
        case StepFailed(refused_sha256=True):
            return _Freecad.REFUSED
        case _:
            return _Freecad.FAILED


def _settled(step: SetupStep, state: StepState, **fields: str) -> SetupStep:
    return step.model_copy(deep=True, update={"state": state, **fields})


def _bound(step: SetupStep) -> dict[str, JsonValue]:
    """What the plan digest binds of ``step`` (``env/setup`` 0.1.0, ``SetupResult.plan_sha256``)."""
    downloads: list[JsonValue] = [{"url": item.url, "sha256": item.sha256} for item in step.downloads or ()]
    return {
        "id": step.id,
        "kind": step.kind.value,
        "destination": step.destination,
        "branch": step.branch,
        "downloads": downloads,
    }


def _root_identity(root: Path) -> dict[str, JsonValue]:
    """The project root by its resolved path and its file-system identity, the device and inode numbers as
    decimal text, since either can pass the I-JSON integer range. A root that can't be read has no identity."""
    try:
        status = root.stat()
    except OSError:
        return {"path": str(root), "device": None, "inode": None}
    return {"path": str(root), "device": str(status.st_dev), "inode": str(status.st_ino)}


def _cause(error: BaseException) -> str:
    """An errno name, such as EACCES, or the exception's type name: never its text, which can hold a host path."""
    number = getattr(error, "errno", None)
    if isinstance(error, OSError) and isinstance(number, int) and number in errno.errorcode:
        return errno.errorcode[number]
    return type(error).__name__


def _refused(plan: _Plan, code: str, message: str, action: str) -> SetupOutcome:
    finding = Finding.model_validate(
        {"code": code, "severity": Severity.error, "message": message, "action": action, "subject": _TOOL}
    )
    return SetupOutcome(plan.result(), (finding,), code)


def _source_failure(source: StepSource, cause: str) -> Finding:
    message = f"A setup step source couldn't plan its steps ({cause}), so the plan isn't complete."
    fields = {"code": SOURCE_FAILED, "severity": Severity.error, "message": message, "action": _ERROR_FIX}
    return Finding.model_validate(fields | _subject(source.name))


def _step_failure(step: SetupStep, code: str, fix: str, cause: str | None) -> Finding:
    message = f"The step {step.id} failed." if cause is None else f"The step {step.id} failed ({cause})."
    fields = {"code": code, "severity": Severity.error, "message": message, "action": fix, "subject": step.id}
    return Finding.model_validate(fields)


def _subject(name: object) -> dict[str, str]:
    """A source's name as a finding's subject when it is a plain id, else the tool's: a source can name itself
    anything."""
    if isinstance(name, str) and name and not violations(_FINDING_CODE_SCHEMA, name + ".source"):
        return {"subject": name}
    return {"subject": _TOOL}


def display_path(path: Path, home: Path | None) -> str:
    """``path`` as setup shows it: ``~`` for the home folder and ``~/…`` below it (FR-065), else the path."""
    if home is not None and path == home:
        return "~"
    if home is not None and path.is_relative_to(home):
        return "~/" + path.relative_to(home).as_posix()
    return path.as_posix()


def render_plan(result: SetupResult) -> str:
    """The plan as the user approves it, at the prompt or in what ``--yes`` prints before it applies (FR-067):
    the root, and each step with why it is needed, its destination, its branch and each download's URL and
    SHA-256. Every value has its control characters escaped, so none can rewrite the terminal."""
    root = _escaped(result.project_root)
    if not result.steps:
        return f"Nothing to set up for {root}.\n"
    lines = [f"Setup plan for {root}:"]
    for number, step in enumerate(result.steps, 1):
        lines += _step_lines(number, step)
    return "\n".join(lines) + "\n"


def _step_lines(number: int, step: SetupStep) -> list[str]:
    kind = "you run this step yourself" if step.kind is StepKind.manual else "setup runs this step"
    lines = [f"{number}. {_escaped(step.title)} ({kind})", f"   Why: {_escaped(step.reason)}"]
    if step.destination is not None:
        lines.append(f"   Writes to: {_escaped(step.destination)}")
    if step.branch is not None:
        lines.append(f"   Records the branch: {_escaped(step.branch)}")
    for download in step.downloads or ():
        lines.append(f"   Downloads {_escaped(download.name)} from {_escaped(download.url)}")
        lines.append(f"     SHA-256 {_escaped(download.sha256)}")
    return lines


def _escaped(text: str) -> str:
    """``text`` with each backslash doubled, and each control, format or line-separator character, such as an
    escape, a newline or a bidirectional override, written as its ``\\x``, ``\\u`` or ``\\U`` escape."""
    return "".join(_escape(char) for char in text)


def _escape(char: str) -> str:
    if char == "\\":
        return "\\\\"
    if unicodedata.category(char) not in ("Cc", "Cf", "Zl", "Zp"):
        return char
    code = ord(char)
    if code <= 0xFF:
        return f"\\x{code:02x}"
    return f"\\u{code:04x}" if code <= 0xFFFF else f"\\U{code:08x}"
