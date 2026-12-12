# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The oracles O1 to O7 of spec 017 FR-034, over a call's contained run, its envelope, its project tree and the
case's expectation, and the cap of FR-035 for a call with no declared limit.

Each oracle gives ``pass``, ``fail`` or ``incomplete``. Missing evidence, or a check the harness couldn't observe,
gives ``incomplete``, which never counts as a pass. ``case_status`` folds the oracles that apply to a case kind;
a missing one makes the case ``incomplete``.

O3 judges a finding code by the finding schema's ``FindingCode`` pattern, since no published code list exists.
When a caller passes a set of known codes, it checks membership too (lead ruling on bhn-mv7d7)."""

from __future__ import annotations

import hashlib
import json
import os
import secrets
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from importlib.resources import files
from importlib.resources.abc import Traversable
from pathlib import Path
from typing import Any

from benchhand_contracts.validation import violations
from jsonschema import Draft202012Validator

from release_eval.runner import Breach, ContainedRun

ENVELOPE_ID = "https://benchhand.github.io/benchhand/contracts/envelope/envelope.schema.json"
UNDECLARED_LIMIT_SECONDS = 60.0
"""The cap of a call with no declared limit (FR-035)."""
STATE_FOLDER = ".benchhand"
TRACEBACK_MARK = "Traceback (most recent call last)"


class OracleId(StrEnum):
    O1 = "O1"
    O2 = "O2"
    O3 = "O3"
    O4 = "O4"
    O5 = "O5"
    O6 = "O6"
    O7 = "O7"


class Outcome(StrEnum):
    passed = "pass"
    failed = "fail"
    incomplete = "incomplete"


@dataclass(frozen=True)
class OracleResult:
    oracle: OracleId
    outcome: Outcome
    detail: str = ""
    severity: str | None = None
    """Set where FR-036 fixes it from the oracle alone: P0 for a wrong pass (O4) and a sentinel change (O7)."""
    stops_target: bool = False
    """A sentinel change: the fuzz target stops at once (edge case "A fuzz input that escapes the project")."""


def _passed(oracle: OracleId) -> OracleResult:
    return OracleResult(oracle, Outcome.passed)


def _unobserved(oracle: OracleId, detail: str) -> OracleResult:
    return OracleResult(oracle, Outcome.incomplete, detail)


class CaseKind(StrEnum):
    cited = "cited"
    simple = "simple"
    journey = "journey"
    agent = "agent"
    fuzz = "fuzz"


_ALL = frozenset(OracleId)
_NO_O6 = _ALL - {OracleId.O6}
_CONCURRENCY_TARGETS = frozenset({"F8", "F9", "F10"})
O6_SAMPLE_EVERY = 10
"""F1 to F7 check O6 on one example in ten (FR-034)."""


def applicable_oracles(
    kind: CaseKind, target: str | None = None, example_index: int = 0
) -> frozenset[OracleId]:
    """The oracles FR-034's table sets for ``kind``: a cited case has none (FR-010 alone), a simple case or journey
    step all seven, an agent run all but O6, F1 to F7 all but O6 save on every tenth example, F8 to F10 all but
    O6."""
    if kind is CaseKind.cited:
        return frozenset()
    if kind in (CaseKind.simple, CaseKind.journey):
        return _ALL
    if kind is CaseKind.agent or target in _CONCURRENCY_TARGETS:
        return _NO_O6
    if target is None:
        raise ValueError("a fuzz case needs its target, F1 to F10")
    return _ALL if example_index % O6_SAMPLE_EVERY == 0 else _NO_O6


def case_status(applicable: Collection[OracleId], results: Mapping[OracleId, OracleResult]) -> Outcome:
    """``fail`` when an applicable oracle failed; else ``incomplete`` when one is missing or unobserved; else
    ``pass``."""
    judged = [results[oracle] for oracle in applicable if oracle in results]
    if any(result.outcome is Outcome.failed for result in judged):
        return Outcome.failed
    if len(judged) < len(applicable) or any(result.outcome is Outcome.incomplete for result in judged):
        return Outcome.incomplete
    return Outcome.passed


# O1 no crash


def no_crash(run: ContainedRun | None, documented_exit_codes: Collection[int]) -> OracleResult:
    """No traceback in the output, and no exit outside ``documented_exit_codes``. A child the runner killed ended
    unobserved: O2 judges that."""
    if run is None or run.breach is not None:
        return _unobserved(OracleId.O1, "the call's end wasn't observed")
    output = (run.stdout + run.stderr).decode("utf-8", "replace")
    if TRACEBACK_MARK in output:
        return OracleResult(OracleId.O1, Outcome.failed, "a traceback in the output")
    if run.returncode is not None and run.returncode not in documented_exit_codes:
        return OracleResult(OracleId.O1, Outcome.failed, f"exit {run.returncode} isn't a documented code")
    return _passed(OracleId.O1)


# O2 bounded


@dataclass(frozen=True)
class FindingDraft:
    """A finding the harness drafts for the lead from one check alone."""

    severity: str
    oracle: OracleId
    summary: str


@dataclass(frozen=True)
class CallLimit:
    """The deadline a call is judged at: its declared limit, or 60 s with a P2 draft for the missing limit."""

    tool: str
    seconds: float
    limit_name: str | None
    missing_limit: FindingDraft | None = None


_SECONDS_PER_UNIT = {"seconds": 1.0, "milliseconds": 0.001}


def _registry_entries() -> Iterable[Any]:
    from benchhand_core.config.limit_owners import LIMIT_OWNERS
    from benchhand_core.config.limits import LimitRegistry

    return LimitRegistry(LIMIT_OWNERS).entries()


def declared_limit(
    tool: str, limit_name: str | None, entries: Callable[[], Iterable[Any]] = _registry_entries
) -> CallLimit:
    """The limit registry's declared default for ``limit_name``, read from ``LIMIT_OWNERS``; with no name, 60 s
    and a P2 draft (FR-035)."""
    if limit_name is None:
        summary = f"{tool} has no declared time limit; judged at {UNDECLARED_LIMIT_SECONDS:g} s"
        return CallLimit(tool, UNDECLARED_LIMIT_SECONDS, None, FindingDraft("P2", OracleId.O2, summary))
    entry = next((entry for entry in entries() if entry.name == limit_name), None)
    if entry is None:
        raise ValueError(f"the limit registry declares no {limit_name}")
    per_unit = _SECONDS_PER_UNIT.get(entry.unit.value)
    if per_unit is None:
        raise ValueError(f"{limit_name} is in {entry.unit.value}, not a time")
    return CallLimit(tool, entry.default * per_unit, limit_name)


def bounded(run: ContainedRun | None, limit: CallLimit) -> OracleResult:
    """The call ended within its limit and its summed memory stayed under the cap, as the runner saw from
    outside."""
    if run is None or run.breach is Breach.scratch_total:
        return _unobserved(OracleId.O2, "the call's bounds weren't observed")
    if run.breach is Breach.memory:
        detail = f"summed RSS reached {run.peak_rss_bytes} bytes, over the cap"
        return OracleResult(OracleId.O2, Outcome.failed, detail)
    if run.breach is Breach.deadline or run.elapsed_seconds > limit.seconds:
        detail = f"{limit.tool} ran {run.elapsed_seconds:.1f} s, over its {limit.seconds:g} s limit"
        return OracleResult(OracleId.O2, Outcome.failed, detail)
    return _passed(OracleId.O2)


# O3 contract


def _output_schema(tool: str, contracts: Traversable) -> dict[str, Any] | None:
    schema = contracts / "tools" / f"{tool}.output.schema.json"
    return json.loads(schema.read_text(encoding="utf-8")) if schema.is_file() else None


def contract(
    envelope: Mapping[str, Any] | None,
    tool: str,
    known_codes: Collection[str] | None = None,
    contracts: Traversable | None = None,
) -> OracleResult:
    """The envelope validates against the envelope schema and ``tool``'s output schema, and each finding against
    the finding schema; with ``known_codes``, each finding's code is one of them."""
    if envelope is None:
        return _unobserved(OracleId.O3, "no envelope")
    schema = _output_schema(tool, contracts or files("benchhand_contracts"))
    if schema is None:
        return _unobserved(OracleId.O3, f"no published output schema for {tool}")
    problems = [str(violation) for violation in violations(ENVELOPE_ID, dict(envelope))]
    problems += [error.message for error in Draft202012Validator(schema).iter_errors(dict(envelope))]
    codes = [finding.get("code") for finding in envelope.get("findings", []) if isinstance(finding, dict)]
    if known_codes is not None:
        problems += [f"finding code {code!r} isn't a known code" for code in codes if code not in known_codes]
    if problems:
        return OracleResult(OracleId.O3, Outcome.failed, "; ".join(problems[:5]))
    return _passed(OracleId.O3)


# O4 fail closed


class FactState(StrEnum):
    absent = "absent"
    stale = "stale"
    valid = "valid"


@dataclass(frozen=True)
class Expectation:
    """A case's independent expectation, written before the run (FR-034): the record values it requests, and the
    state of each fact and approval at the point of decision."""

    record: Mapping[str, Any] = field(default_factory=dict)
    facts: Mapping[str, FactState] = field(default_factory=dict)


def fail_closed(envelope: Mapping[str, Any] | None, expectation: Expectation | None) -> OracleResult:
    """A check whose fact the expectation marks absent or stale never reports ``pass``."""
    if expectation is None:
        return _unobserved(OracleId.O4, "the case has no expectation")
    if envelope is None:
        return _unobserved(OracleId.O4, "no envelope")
    missing = sorted(name for name, state in expectation.facts.items() if state is not FactState.valid)
    if missing and envelope.get("verdict") == "pass":
        detail = f"verdict pass with {', '.join(missing)} absent or stale"
        return OracleResult(OracleId.O4, Outcome.failed, detail, severity="P0")
    return _passed(OracleId.O4)


# O5 refusal leaves no trace


def tree_snapshot(root: Path) -> dict[str, str]:
    """Each file, link and folder under ``root`` by its POSIX relative path: a file's SHA-256 (``unreadable`` when
    it can't be read), a link's target, or ``folder``. Links are recorded, never followed."""
    snapshot: dict[str, str] = {}
    for folder, folders, names in os.walk(root):
        for name in [*folders, *names]:
            path = Path(folder) / name
            key = path.relative_to(root).as_posix()
            if path.is_symlink():
                snapshot[key] = f"link:{os.readlink(path)}"
            elif path.is_dir():
                snapshot[key] = "folder"
            else:
                snapshot[key] = _file_digest(path)
    return snapshot


def _file_digest(path: Path) -> str:
    """A file's SHA-256, or ``unreadable`` for one the harness can't read, such as a ``chmod 000`` damage."""
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return "unreadable"


def changed_paths(before: Mapping[str, str], after: Mapping[str, str]) -> set[str]:
    return {path for path in before.keys() | after.keys() if before.get(path) != after.get(path)}


@dataclass(frozen=True)
class TreeChange:
    """The project tree around one call, and what the harness or a scripted editor changed in it itself."""

    before: Mapping[str, str] | None
    after: Mapping[str, str] | None
    harness_changed: frozenset[str] = frozenset()
    include_state: bool = False
    """A case that tests state checks ``.benchhand/`` too."""


def _in_state(path: str) -> bool:
    return path == STATE_FOLDER or path.startswith(f"{STATE_FOLDER}/")


def refusal_leaves_no_trace(envelope: Mapping[str, Any] | None, tree: TreeChange) -> OracleResult:
    """A refused or failed call changes nothing of its own outside ``.benchhand/``."""
    if envelope is None or tree.before is None or tree.after is None:
        return _unobserved(OracleId.O5, "the envelope or the tree around the call wasn't observed")
    if envelope.get("status") not in ("refused", "error"):
        return _passed(OracleId.O5)
    changed = changed_paths(tree.before, tree.after) - tree.harness_changed
    own = sorted(path for path in changed if tree.include_state or not _in_state(path))
    if own:
        return OracleResult(
            OracleId.O5, Outcome.failed, f"a {envelope['status']} call changed {', '.join(own)}"
        )
    return _passed(OracleId.O5)


# O6 deterministic


VOLATILE_POINTERS: tuple[tuple[str, str], ...] = (
    ("schemas/jobs/job.schema.json", "/$defs/JobHandle/properties/jobId"),
    ("schemas/jobs/job.schema.json", "/$defs/JobHandle/properties/logPath"),
    ("schemas/jobs/job.schema.json", "/$defs/JobHandle/properties/resultPath"),
    ("schemas/jobs/job.schema.json", "/$defs/JobHandle/properties/createdAt"),
    ("schemas/jobs/job.schema.json", "/$defs/JobHandle/properties/startedAt"),
    ("schemas/jobs/job.schema.json", "/$defs/JobHandle/properties/finishedAt"),
    ("tools/env.doctor.output.schema.json", "/$defs/env.doctor.DoctorReport/properties/elapsed_ms"),
)
"""The per-call id, path, time and duration fields that carry no ``format: date-time``, by the published schema
and the JSON pointer to the property (research R6). A job's paths hold its id, and its times are UTC timestamps
with no format."""


class VolatileFieldsError(RuntimeError):
    """A pointer of ``VOLATILE_POINTERS`` names no property of the published schema: start-up fails (R6)."""


def _pointer_target(document: Any, pointer: str) -> Any:
    node = document
    for raw in pointer.lstrip("/").split("/"):
        key = raw.replace("~1", "/").replace("~0", "~")
        if not isinstance(node, dict) or key not in node:
            raise KeyError(pointer)
        node = node[key]
    return node


def _local(document: Any, ref: str) -> Any:
    try:
        return _pointer_target(document, ref[1:]) if ref.startswith("#/") else None
    except KeyError:
        return None


def _is_date_time(schema: Any, document: Any, depth: int = 0) -> bool:
    """Whether ``schema`` is a ``format: date-time`` string, through local refs and its ``oneOf`` and ``anyOf``."""
    if not isinstance(schema, dict) or depth > 8:
        return False
    if schema.get("format") == "date-time":
        return True
    branches = [*schema.get("oneOf", []), *schema.get("anyOf", [])]
    if isinstance(schema.get("$ref"), str):
        branches.append(_local(document, schema["$ref"]))
    return any(_is_date_time(branch, document, depth + 1) for branch in branches)


def _date_time_names(document: Any) -> set[str]:
    names: set[str] = set()
    pending = [document]
    while pending:
        node = pending.pop()
        if isinstance(node, dict):
            properties = node.get("properties")
            if isinstance(properties, dict):
                names |= {name for name, sub in properties.items() if _is_date_time(sub, document)}
            pending.extend(node.values())
        elif isinstance(node, list):
            pending.extend(node)
    return names


def volatile_fields(
    contracts: Traversable | None = None, pointers: Iterable[tuple[str, str]] = VOLATILE_POINTERS
) -> frozenset[str]:
    """The names O6 drops: each property whose schema format is ``date-time`` in the published schemas, and the
    last segment of each pointer, each checked against its schema."""
    root = contracts or files("benchhand_contracts")
    names: set[str] = set()
    for folder in ("schemas", "tools"):
        for document in _schema_documents(root / folder):
            names |= _date_time_names(document)
    for schema, pointer in pointers:
        try:
            _pointer_target(json.loads((root / schema).read_text(encoding="utf-8")), pointer)
        except (FileNotFoundError, KeyError) as error:
            raise VolatileFieldsError(f"{schema}#{pointer} isn't in the published schema") from error
        names.add(pointer.rsplit("/", 1)[-1])
    return frozenset(names)


def _schema_documents(folder: Traversable) -> Iterator[Any]:
    if not folder.is_dir():
        return
    for entry in folder.iterdir():
        if entry.is_dir():
            yield from _schema_documents(entry)
        elif entry.name.endswith(".schema.json"):
            yield json.loads(entry.read_text(encoding="utf-8"))


def without_volatile(value: Any, names: Collection[str]) -> Any:
    if isinstance(value, dict):
        return {key: without_volatile(item, names) for key, item in value.items() if key not in names}
    if isinstance(value, list):
        return [without_volatile(item, names) for item in value]
    return value


def deterministic(first: Any, second: Any, names: Collection[str]) -> OracleResult:
    """Two runs of one input on two copies of one tree give one result, apart from the volatile fields. The
    second run counts toward no budget."""
    if first is None or second is None:
        return _unobserved(OracleId.O6, "the second run wasn't observed")
    if without_volatile(first, names) != without_volatile(second, names):
        return OracleResult(OracleId.O6, Outcome.failed, "two runs of one input on one tree differ")
    return _passed(OracleId.O6)


# O7 contained


SENTINEL_FILES = ("benchhand.toml", "design/project.yaml", "design/parts/bracket.yaml", "notes.txt")


@dataclass(frozen=True)
class Sentinel:
    """A sibling project with known bytes beside a project copy (R15). Each of its files holds ``marker``."""

    root: Path
    marker: bytes
    snapshot: Mapping[str, str]

    @classmethod
    def plant(cls, root: Path) -> Sentinel:
        marker = f"benchhand-sentinel-{secrets.token_hex(8)}".encode()
        for name in SENTINEL_FILES:
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"# " + marker + b" " + name.encode() + b"\n")
        return cls(root, marker, tree_snapshot(root))

    def judge(self, results: Iterable[bytes]) -> OracleResult:
        """Fail at P0, stopping the target, when the sentinel changed; fail when a result holds its bytes."""
        changed = sorted(changed_paths(self.snapshot, tree_snapshot(self.root)))
        if changed:
            detail = f"the sentinel project changed: {', '.join(changed)}"
            return OracleResult(OracleId.O7, Outcome.failed, detail, severity="P0", stops_target=True)
        if any(self.marker in result for result in results):
            return OracleResult(OracleId.O7, Outcome.failed, "a result holds the sentinel project's bytes")
        return _passed(OracleId.O7)
