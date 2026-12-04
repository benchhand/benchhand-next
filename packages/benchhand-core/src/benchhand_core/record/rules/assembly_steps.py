# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Assembly steps: the one normalizer of assembly.yaml `operations`, and their order and closure checks.

A port, unchanged in behaviour, of the prototype's assembly_operations.py (skills/cad-record/scripts at
release.toml reference_commit 412b5d9): `normalize` (:185), `sequence` (:400), `check_order` (:460) and
`access_plan` (:589). Its `check_joints` lives in record/evidence/joints.py. Pure: no file reads, no kernel.

Order model (assembly_operations.py:17). Record order is the assembly sequence; `predecessors` are
constraints that sequence must satisfy. A part an installing step puts in place is absent before it and
present after it, until a `disassemble` removes it. The one occurrence no step installs is present from the
start: the base, which with an inventory is the first such occurrence the sequence names. Any other one fails
`assembly.never_installed`. A `close` step encloses its `closes` parts, so no later step reaches them.
`check_order` judges this declared sequence only; whether a part and its tools can travel to their places is
`assembly.access`, a geometric check this module only plans (`access_plan`).

One check here is spec 006's, not the pin's: `direction_frame_findings` (FR-028, research R14). A step's
`direction` is in the receiving part's model frame; it warns when the receiver's composed placement rotates it
and the direction is an axis of the assembly frame but of none of the receiver's axes. Stated limit: a rotation
by a multiple of 90 degrees about a principal axis maps the axis set onto itself, so this check can't tell the
two frames apart there and gives no warning. The stronger check, a fasten's direction taken into the assembly
frame against its joint axis, is the access check's (IR-220, Phase 4).
"""

from __future__ import annotations

import math
import types
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from benchhand_core.record import documents
from benchhand_core.record.finding import Finding, error, pointer, warning
from benchhand_core.record.model import Record, as_json
from benchhand_core.record.rules.assembly import TOO_LARGE, Inventory, Occurrence, too_large
from benchhand_core.record.rules.nesting import PARENT_UNKNOWN
from benchhand_core.record.rules.pose import Quaternion, net_pose, rotate

ASSEMBLY = documents.ASSEMBLY.path

Vec = tuple[float, float, float]
JsonDict = dict[str, Any]

# The kinds and their required fields, as the prototype states them; SchemaParity in
# tests/record/test_assembly_order.py holds them to the published record/assembly schema.
KINDS = (
    "press_fit",
    "heat_set",
    "retaining_ring",
    "insert",
    "fasten",
    "join",
    "close",
    "adjust",
    "inspect",
    "disassemble",
)
INSTALLING = frozenset(("press_fit", "heat_set", "retaining_ring", "insert", "fasten", "join", "close"))
JOINING = frozenset(("press_fit", "heat_set", "retaining_ring", "insert", "fasten", "join"))
ACCEPTANCE = {
    "seated": 2,
    "standoff": 2,
    "flush": 2,
    "engaged": 1,
    "torqued": 1,
    "adjusted": 1,
    "inspected": 1,
}
GEOMETRIC_ACCEPTANCE = frozenset(
    ("seated", "standoff", "flush", "engaged")
)  # measurable on the assembled model
REQUIRED = {
    "press_fit": ("into", "interface", "direction", "acceptance"),
    "heat_set": ("into", "interface", "direction", "acceptance"),
    "retaining_ring": ("into", "interface", "direction", "acceptance"),
    "insert": ("into", "direction", "acceptance"),
    "fasten": ("into", "direction", "acceptance"),
    "join": ("into", "direction", "acceptance"),
    "close": ("into", "closes"),
    "adjust": ("acceptance",),
    "inspect": ("acceptance",),
    "disassemble": ("into", "direction"),
}
PATH_ALIGNMENT = 1e-6  # sine of the largest angle between a path's last leg and `direction`
RULE_SOURCE = types.MappingProxyType(
    {
        "kind": "policy",
        "reference": "cad-record assembly_operations order and closure rules",
        "origin": "benchhand",
        "document": "skills/cad-record/scripts/assembly_operations.py",
    }
)
ORDER_METHOD = (
    "declared assembly sequence: predecessors, parts present, closure state (cad-record assembly_operations)"
)
ORDER_COVERAGE = (
    "the declared sequence only: the receiving part present, the part not enclosed or installed twice, "
    "predecessors earlier; part paths and tool reach are assembly.access, a geometric check, not covered"
)
ORDER_CRITERION_VALUE = (
    "receiving part present, part reachable (not enclosed), installed once, predecessors earlier"
)
ORDER_TOOL = "cad-record assembly_operations.py"
PRODUCT_ORDER = "assembly.order@product"


class OperationsError(ValueError):
    """Operations that cannot be normalized; `code` is intent.dual_authority (drawing.operations) or intent.schema."""

    def __init__(self, message: str, code: str = "intent.schema") -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Tool:
    """A tool that must reach the step: a display name (`declared` False: plain `tools`) or a `tool_access`
    entry with its optional capability, approach, reach and envelope facts."""

    name: str
    declared: bool
    capability: str | None = None
    approach: Vec | None = None
    reach: Mapping[str, Any] | None = None
    envelope: Mapping[str, Any] | None = None

    @property
    def reach_known(self) -> bool:
        return isinstance(self.reach, Mapping) and self.reach.get("status") == "known"

    @property
    def envelope_artifact(self) -> tuple[str, str] | None:
        """(path below design/, sha256) of the solid a known envelope cites, else None: a name has no geometry."""
        if not isinstance(self.envelope, Mapping) or self.envelope.get("status") != "known":
            return None
        for source in self.envelope.get("sources") or ():
            if isinstance(source, Mapping) and source.get("artifact") and source.get("sha256"):
                return source["artifact"], source["sha256"]
        return None


@dataclass(frozen=True)
class AssemblyOperation:
    """One assembly step, normalized. `direction` is a unit vector in the receiving part's model frame. The
    joint facts (engagement, torque, retention, service_access, edge_distance) stay in `raw`: no order rule
    reads them, and record/evidence/joints.py judges them from the record."""

    id: str
    index: int  # position in record order
    kind: str
    part: str  # a part reference: PN or @occurrence
    into: str | None
    interface: str | None
    direction: Vec | None
    acceptance: str | None
    features: tuple[str, ...]
    predecessors: tuple[str, ...]
    closes: tuple[str, ...]
    tools: tuple[Tool, ...]
    consumables: tuple[str, ...]
    verify_joint: str | None
    inspection: str | None
    raw: Mapping[str, Any]
    path: tuple[Vec, ...] | None = (
        None  # declared insertion path: start, then via, mm offsets (receiver frame)
    )

    @property
    def installs(self) -> bool:
        return self.kind in INSTALLING

    @property
    def removes(self) -> bool:
        return self.kind == "disassemble"

    @property
    def geometric_acceptance(self) -> bool:
        return self.acceptance in GEOMETRIC_ACCEPTANCE

    @property
    def tool_names(self) -> tuple[str, ...]:
        return tuple(tool.name for tool in self.tools)


@dataclass(frozen=True)
class Operations:
    """The normalized steps of one record. `authority` names the list they came from (operations, or none);
    `unknown` holds the reason when the record states them unknown or holds none."""

    authority: str
    items: tuple[AssemblyOperation, ...]
    unknown: str | None = None

    @property
    def ids(self) -> tuple[str, ...]:
        return tuple(item.id for item in self.items)


# --------------------------------------------------------------------------- normalization


def _within_budget(assembly: Mapping[str, Any]) -> None:
    """OperationsError `assembly.too_large` when the record is past FR-055's size budget."""
    refusal = too_large(assembly)
    if refusal is not None:
        raise OperationsError(refusal.message, TOO_LARGE)


def _inventory_within_budget(inventory: Inventory | None) -> None:
    """OperationsError `assembly.too_large` for an inventory past the size budget, the one refusal every step
    entry point gives, so a caller tells a refused record from one with no steps (FR-055)."""
    if inventory is not None and inventory.size_refusal is not None:
        raise OperationsError(inventory.size_refusal.message, TOO_LARGE)


def normalize(assembly: Mapping[str, Any]) -> Operations:
    """The steps of a parsed assembly.yaml: its top-level `operations` (assembly_operations.py:185).
    OperationsError when `drawing.operations` is present, an entry is malformed or the record is past the size
    budget (FR-055), so no build state is made from it."""
    if not isinstance(assembly, Mapping):
        raise OperationsError("assembly.yaml must be a mapping")
    _within_budget(assembly)
    drawing = assembly.get("drawing")
    legacy = drawing.get("operations") if isinstance(drawing, Mapping) else None
    if legacy is not None:
        message = "assembly.yaml holds installation operations in drawing.operations: keep them in top-level operations only"
        raise OperationsError(message, "intent.dual_authority")
    if "operations" not in assembly:
        return Operations("none", (), "assembly.yaml records no operations")
    data = assembly["operations"]
    if isinstance(data, Mapping) and data.get("status") in ("unknown", "not_applicable"):
        return Operations("operations", (), str(data.get("reason") or f"operations are {data['status']}"))
    return Operations("operations", _items(data, "operations"))


def from_record(record: Record) -> Operations:
    """The steps of a loaded record, read as the prototype's from_record reads a normalized one
    (assembly_operations.py:201; manufacturing_intent.py:1997). OperationsError past the size budget."""
    assembly = as_json(record.assembly)
    _within_budget(assembly)
    data = assembly.get("operations")
    if isinstance(data, Mapping):
        return Operations("operations", (), str(data.get("reason") or f"operations are {data.get('status')}"))
    if not isinstance(data, list):
        return Operations("operations", (), "assembly.yaml has no operations")
    return Operations("operations", _items(data, "operations"))


def _items(data: Any, where: str) -> tuple[AssemblyOperation, ...]:
    if not isinstance(data, list):
        raise OperationsError(f"{where} must be a list, or an unknown fact with its reason")
    items = tuple(_operation(raw, index, f"{where}/{index}") for index, raw in enumerate(data))
    counts = Counter(item.id for item in items)
    duplicates = sorted(ident for ident, count in counts.items() if count > 1)
    if duplicates:
        raise OperationsError(f"{where}: operation ids repeat: {', '.join(duplicates)}")
    return items


def _text(value: Any, where: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise OperationsError(f"{where} must be a non-empty string")
    return value


def _optional_text(raw: Mapping[str, Any], key: str, where: str) -> str | None:
    return None if raw.get(key) is None else _text(raw[key], f"{where}/{key}")


def _finite(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)


def _point(value: Any, where: str) -> Vec:
    if not isinstance(value, list | tuple) or len(value) != 3 or not all(_finite(v) for v in value):
        raise OperationsError(f"{where} must be three finite numbers")
    return (float(value[0]) + 0.0, float(value[1]) + 0.0, float(value[2]) + 0.0)


def _vector(value: Any, where: str) -> Vec:
    point = _point(value, where)
    length = math.hypot(*point)
    if length < 1e-9:
        raise OperationsError(f"{where} must not be zero")
    return (point[0] / length + 0.0, point[1] / length + 0.0, point[2] / length + 0.0)


def _arrives_along(last: Vec, direction: Vec) -> bool:
    """Whether the leg from `last` to the installed pose (the origin) runs along `direction`."""
    length = math.hypot(*last)
    cross = (
        last[1] * direction[2] - last[2] * direction[1],
        last[2] * direction[0] - last[0] * direction[2],
        last[0] * direction[1] - last[1] * direction[0],
    )
    toward = -sum(a * b for a, b in zip(last, direction, strict=True))
    return toward > 0.0 and math.hypot(*cross) <= PATH_ALIGNMENT * length


def _path(raw: Mapping[str, Any], kind: str, direction: Vec | None, where: str) -> tuple[Vec, ...] | None:
    """The declared insertion path's points, start then via (the installed pose, the origin, is not
    listed): legs of non-zero length, the last one arriving along `direction` (assembly_operations.py:250)."""
    data = raw.get("path")
    if data is None:
        return None
    at = f"{where}/path"
    if kind not in INSTALLING or direction is None:
        raise OperationsError(f"{at}: only an installing operation with a direction has an insertion path")
    if not isinstance(data, Mapping) or "start" not in data or not isinstance(data.get("via") or [], list):
        raise OperationsError(f"{at} needs a start and, optionally, a list of via points")
    via = data.get("via") or []
    points = (_point(data["start"], f"{at}/start"), *(_point(p, f"{at}/via/{i}") for i, p in enumerate(via)))
    for number, (a, b) in enumerate(zip(points, (*points[1:], (0.0, 0.0, 0.0)), strict=True)):
        if math.dist(a, b) < 1e-9:
            raise OperationsError(f"{at}: leg {number + 1} has zero length")
    if not _arrives_along(points[-1], direction):
        raise OperationsError(f"{at}: the last leg must arrive along direction")
    return points


def _names(raw: Mapping[str, Any], key: str, where: str) -> tuple[str, ...]:
    values = raw.get(key) or []
    if not isinstance(values, list):
        raise OperationsError(f"{where}/{key} must be a list")
    return tuple(_text(value, f"{where}/{key}") for value in values)


def _fact(raw: Mapping[str, Any], key: str) -> Mapping[str, Any] | None:
    value = raw.get(key)
    return value if isinstance(value, Mapping) else None


def _acceptance(raw: Mapping[str, Any], where: str) -> tuple[str | None, tuple[str, ...]]:
    """The acceptance kind and the one or two features it names (assembly_operations.py:299)."""
    acceptance = raw.get("acceptance")
    if acceptance is None:
        return None, ()
    if not isinstance(acceptance, Mapping) or acceptance.get("kind") not in ACCEPTANCE:
        raise OperationsError(f"{where}/acceptance needs kind {'|'.join(ACCEPTANCE)}")
    names = acceptance.get("features")
    if (
        not isinstance(names, list)
        or not 1 <= len(names) <= 2
        or not all(isinstance(f, str) and f for f in names)
    ):
        raise OperationsError(f"{where}/acceptance names one or two features")
    kind = acceptance["kind"]
    wanted = ACCEPTANCE[kind]
    if kind in GEOMETRIC_ACCEPTANCE and len(names) != wanted:
        raise OperationsError(f"{where}/acceptance {kind} names {wanted} feature(s)")
    return kind, tuple(names)


def _tools(raw: Mapping[str, Any], where: str) -> tuple[Tool, ...]:
    """The plain `tools` names, then each `tool_access` entry (assembly_operations.py:310)."""
    tools = [Tool(name, declared=False) for name in _names(raw, "tools", where)]
    for number, entry in enumerate(raw.get("tool_access") or []):
        at = f"{where}/tool_access/{number}"
        if not isinstance(entry, Mapping):
            raise OperationsError(f"{at} must be a mapping")
        approach = entry.get("approach")
        tool = Tool(
            _text(entry.get("tool"), f"{at}/tool"),
            declared=True,
            capability=entry.get("capability"),
            approach=None if approach is None else _vector(approach, f"{at}/approach"),
            reach=_fact(entry, "reach"),
            envelope=_fact(entry, "envelope"),
        )
        tools.append(tool)
    return tuple(tools)


def _kind(raw: Any, where: str) -> str:
    """The step's kind, once it has every field the kind requires."""
    if not isinstance(raw, Mapping):
        raise OperationsError(f"{where} must be a mapping")
    kind = raw.get("kind")
    if kind not in KINDS:
        raise OperationsError(f"{where}/kind must be one of {', '.join(KINDS)}")
    missing = [key for key in REQUIRED[kind] if key not in raw]
    if missing:
        raise OperationsError(f"{where}: a {kind} operation needs {', '.join(missing)}")
    return kind


def _operation(entry: Any, index: int, where: str) -> AssemblyOperation:
    """One step (assembly_operations.py:288). `raw` is a shallow copy of `entry` behind a read-only proxy, as
    at the pin (:334), so any Mapping is read as it is. The fields are read in the prototype's order, so a step
    with several faults names the same one first."""
    kind = _kind(entry, where)
    raw: dict[str, Any] = dict(entry)
    acceptance, features = _acceptance(raw, where)
    tools = _tools(raw, where)
    if "edge_distance" in raw and kind not in JOINING:
        raise OperationsError(f"{where}/edge_distance: a {kind} operation makes no joint")
    direction = None if raw.get("direction") is None else _vector(raw["direction"], f"{where}/direction")
    return AssemblyOperation(
        id=_text(raw.get("id"), f"{where}/id"),
        index=index,
        kind=kind,
        part=_text(raw.get("part"), f"{where}/part"),
        into=_optional_text(raw, "into", where),
        interface=_optional_text(raw, "interface", where),
        direction=direction,
        acceptance=acceptance,
        features=features,
        predecessors=_names(raw, "predecessors", where),
        closes=_names(raw, "closes", where),
        tools=tools,
        consumables=_names(raw, "consumables", where),
        verify_joint=_optional_text(raw, "verify_joint", where),
        inspection=_optional_text(raw, "inspection", where),
        raw=types.MappingProxyType(raw),
        path=_path(raw, kind, direction, where),
    )


# --------------------------------------------------------------------------- sequence and presence


@dataclass(frozen=True)
class StepState:
    """One step in sequence with the assembly state just before it: the occurrences present and the
    enclosed ones (occurrence -> the close step that enclosed it). `part`, `into` and `closes` are resolved
    occurrence ids (the raw references without an inventory)."""

    operation: AssemblyOperation
    part: str
    into: str | None
    closes: tuple[str, ...]
    present: frozenset[str]
    closed: Mapping[str, str]


@dataclass(frozen=True)
class AssemblyState:
    steps: tuple[StepState, ...]
    base: frozenset[str]  # present from the start: every occurrence no step installs
    unresolved: Mapping[str, str] = field(
        default_factory=dict
    )  # step id -> why its references do not resolve
    ground: str | None = (
        None  # with an inventory: the one base, the first uninstalled occurrence the sequence names
    )
    floating: frozenset[str] = frozenset()  # with an inventory: the other occurrences no step installs


Resolved = tuple[AssemblyOperation, str, str | None, tuple[str, ...]]


def resolve_reference(inventory: Inventory, ref: str) -> Occurrence | str:
    """The occurrence `ref` names (`@id`, or a PN placed once), or the pin's reason it names none, which lists
    the occurrences it could have named (assembly_data.py:130-146 at 412b5d9)."""
    found = inventory.resolve(ref)
    if isinstance(found, Occurrence) or inventory.too_large:
        return found
    occurrences = list(inventory.occurrences.values())
    if ref.startswith("@"):
        known = ", ".join(o.ref for o in occurrences if o.explicit) or "none"
        return f"{ref} names no occurrence; explicit occurrences: {known}"
    placed = inventory.of(ref)
    if not placed:
        return f"{ref} names no occurrence; occurrences: {', '.join(o.ref for o in occurrences)}"
    refs = ", ".join(o.ref for o in placed)
    return f"{ref} is ambiguous: it is placed {len(placed)} times; name one of {refs}"


def _resolved(
    operations: Operations, inventory: Inventory | None, unresolved: dict[str, str]
) -> list[Resolved]:
    """Each step with its part, receiver and closed parts as occurrence ids; a reference the inventory cannot
    resolve stands for itself, and its step's reason is kept in `unresolved`."""

    def resolve(ref: str, op: AssemblyOperation) -> str:
        if inventory is None:
            return ref
        found = resolve_reference(inventory, ref)
        if isinstance(found, Occurrence):
            return found.id
        unresolved.setdefault(op.id, found)
        return ref

    return [
        (
            op,
            resolve(op.part, op),
            None if op.into is None else resolve(op.into, op),
            tuple(resolve(ref, op) for ref in op.closes),
        )
        for op in operations.items
    ]


def _states(resolved: list[Resolved], base: frozenset[str]) -> tuple[StepState, ...]:
    present = set(base)
    closed: dict[str, str] = {}
    steps = []
    for op, part, into, closes in resolved:
        steps.append(
            StepState(op, part, into, closes, frozenset(present), types.MappingProxyType(dict(closed)))
        )
        if op.installs:
            present.add(part)
        if op.removes:
            present.discard(part)
        if op.kind == "close":
            for ref in closes:
                closed.setdefault(ref, op.id)
    return tuple(steps)


def sequence(operations: Operations, inventory: Inventory | None = None) -> AssemblyState:
    """The assembly state before each step, in record order (assembly_operations.py:400). With an inventory,
    references resolve to occurrence ids and every occurrence counts; without one, the raw references stand
    for themselves and the base is every referenced part no step installs. OperationsError
    `assembly.too_large` for an inventory past the size budget, before any step state is made."""
    _inventory_within_budget(inventory)
    unresolved: dict[str, str] = {}
    resolved = _resolved(operations, inventory, unresolved)
    installed = {part for op, part, _into, _closes in resolved if op.installs}
    named = list(
        dict.fromkeys(
            ref for _op, part, into, closes in resolved for ref in (part, into, *closes) if ref is not None
        )
    )
    everyone = set(inventory.occurrences) if inventory is not None else set(named)
    base = frozenset(everyone - installed)
    # The record names no base. The first uninstalled occurrence the sequence names is the base, or the first
    # occurrence of the inventory when the sequence names none (an empty known sequence). The rest float.
    ground = None
    floating: frozenset[str] = frozenset()
    if inventory is not None:
        ground = next((ref for ref in (*named, *inventory.occurrences) if ref in base), None)
        floating = frozenset(base - {ground})
    steps = _states(resolved, base)
    return AssemblyState(steps, base, types.MappingProxyType(unresolved), ground, floating)


# --------------------------------------------------------------------------- findings


@dataclass(frozen=True)
class Problem:
    """What one order rule found wrong, before it becomes a producer finding."""

    code: str
    measured: str
    consequence: str
    remedy: str
    severity: str = "critical"
    alternatives: tuple[tuple[str, str], ...] = ()  # (text, tradeoffs)


def _finding(ident: str, problem: Problem, obligation: str, subject: Mapping[str, Any]) -> JsonDict:
    """A record/common finding of the assembly.order family (assembly_operations.py:418)."""
    data: JsonDict = {
        "id": ident,
        "code": problem.code,
        "subject": dict(subject),
        "severity": problem.severity,
        "outcome": "fail",
        "measured": {"text": problem.measured},
        "criterion": {
            "property": "assembly_order",
            "operator": "equals",
            "value": ORDER_CRITERION_VALUE,
            "source": dict(RULE_SOURCE),
        },
        "method": {"name": ORDER_METHOD, "tool": ORDER_TOOL},
        "uncertainty": "none: the declared record decides it",
        "consequence": problem.consequence,
        "remedy": problem.remedy,
        "recheck": {"families": ["assembly.order"], "scope": [dict(subject)], "earliest_stage": "detail"},
        "obligation": obligation,
    }
    if problem.alternatives:
        data["alternatives"] = [
            {"text": text, "tradeoffs": tradeoffs} for text, tradeoffs in problem.alternatives
        ]
    return data


def _slug(text: str) -> str:
    out = "".join(c if c.isalnum() else "_" for c in text.lower()).strip("_")
    return out if out and out[0].isalpha() else f"op_{out}"


@dataclass(frozen=True)
class OrderReport:
    """The obligation outcomes (record/common obligation_outcome) and producer findings (record/common
    finding) of check_order; the prototype's Report (assembly_operations.py:446)."""

    outcomes: tuple[JsonDict, ...]
    findings: tuple[JsonDict, ...]

    def outcome(self, obligation: str) -> JsonDict:
        for row in self.outcomes:
            if row["obligation"] == obligation:
                return row
        raise KeyError(obligation)


Installers = Mapping[str, list[AssemblyOperation]]


def _predecessor_problems(op: AssemblyOperation, position: Mapping[str, int]) -> list[Problem]:
    problems = []
    for predecessor in op.predecessors:
        if predecessor not in position:
            problems.append(
                Problem(
                    "assembly.predecessor_unknown",
                    f"predecessor {predecessor} is not an operation",
                    "the declared order cannot be followed",
                    f"name an existing operation, or remove {predecessor}",
                    severity="major",
                )
            )
        elif position[predecessor] >= op.index:
            problems.append(
                Problem(
                    "assembly.order_impossible",
                    f"{op.id} comes before its predecessor {predecessor} in the sequence",
                    f"{op.id} cannot be carried out in the declared sequence",
                    f"move {op.id} after {predecessor}, or correct its predecessors",
                )
            )
    return problems


def _enclosed(step: StepState) -> list[str]:
    """The step's part or receiver that an earlier close encloses; a close may close into its own receiver."""
    op = step.operation
    return [
        ref
        for ref in (step.part, step.into)
        if ref is not None and ref in step.closed and not (op.kind == "close" and ref == step.into)
    ]


def _closed_problems(step: StepState, enclosed: list[str]) -> list[Problem]:
    op = step.operation
    problems = []
    for ref in enclosed:
        closer = step.closed[ref]
        alternatives = (
            (f"reorder: {op.id} before {closer}", "check that nothing else needs the open state after it"),
            (
                f"split the closing part so {ref} stays reachable",
                "adds a joint, fasteners and a tolerance stack",
            ),
        )
        problems.append(
            Problem(
                "assembly.closed_before_install",
                f"{op.id} ({op.kind}) reaches {ref}, which {closer} encloses earlier in the sequence",
                f"{ref} cannot be reached once {closer} has closed it: the {op.kind} is impossible",
                f"install {ref} before {closer}, or give {ref} an access path that {closer} does not close",
                alternatives=alternatives,
            )
        )
    return problems


def _later(installers: Installers, ref: str, op: AssemblyOperation) -> list[str]:
    return [other.id for other in installers.get(ref, []) if other.index > op.index]


def _into_problems(step: StepState, enclosed: list[str], installers: Installers) -> list[Problem]:
    op = step.operation
    if step.into is None or step.into in step.present or enclosed:
        return []
    later = _later(installers, step.into, op)
    when = f" (installed later by {', '.join(later)})" if later else " (removed earlier)"
    return [
        Problem(
            "assembly.into_absent",
            f"{op.id} puts {op.part} into {op.into}, which is not in place yet{when}",
            "the receiving part is missing at this step: the declared order is impossible",
            f"install {op.into} before {op.id}",
        )
    ]


def _presence_problems(step: StepState, enclosed: list[str]) -> list[Problem]:
    op = step.operation
    if op.installs and step.part in step.present:
        return [
            Problem(
                "assembly.installed_twice",
                f"{op.id} installs {op.part}, which is already in place",
                "the sequence installs the same occurrence twice",
                "remove the duplicate step, or disassemble first",
                severity="major",
            )
        ]
    if not op.installs and step.part not in step.present and not enclosed:
        return [
            Problem(
                "assembly.part_absent",
                f"{op.id} ({op.kind}) needs {op.part}, which is not in place",
                f"the {op.kind} cannot be done at this step",
                f"move {op.id} after {op.part} is installed",
            )
        ]
    return []


def _closes_problems(step: StepState, installers: Installers) -> list[Problem]:
    """Each part a close encloses that is not in place; one installed later fails at that later step instead."""
    op = step.operation
    if op.kind != "close":
        return []
    return [
        Problem(
            "assembly.part_absent",
            f"{op.id} encloses {ref}, which is not in place",
            f"{ref} is missing inside the closed assembly",
            f"install {ref} before {op.id}",
        )
        for ref in step.closes
        if ref not in step.present and ref != step.part and not _later(installers, ref, op)
    ]


def _step_problems(step: StepState, position: Mapping[str, int], installers: Installers) -> list[Problem]:
    """Every order rule on one step, in the prototype's order (assembly_operations.py:487-534)."""
    enclosed = _enclosed(step)
    return [
        *_predecessor_problems(step.operation, position),
        *_closed_problems(step, enclosed),
        *_into_problems(step, enclosed, installers),
        *_presence_problems(step, enclosed),
        *_closes_problems(step, installers),
    ]


def _step_findings(op: AssemblyOperation, problems: list[Problem], obligation: str) -> list[JsonDict]:
    """One finding per problem; a code found twice on one step takes its position as a suffix."""
    mine: list[JsonDict] = []
    subject = {"assembly_operation": op.id}
    for problem in problems:
        ident = f"{_slug(op.id)}_{problem.code.split('.')[-1]}"
        if any(f["id"] == ident for f in mine):
            ident = f"{ident}_{len(mine) + 1}"
        mine.append(_finding(ident, problem, obligation, subject))
    return mine


def _outcome(obligation: str, mine: list[JsonDict]) -> JsonDict:
    row: JsonDict = {
        "obligation": obligation,
        "outcome": "fail" if mine else "pass",
        "level": "process_planned",
        "method": ORDER_METHOD,
        "coverage": ORDER_COVERAGE,
    }
    if mine:
        row["findings"] = [f["id"] for f in mine]
    return row


def check_order(operations: Operations, inventory: Inventory | None = None) -> OrderReport:
    """`assembly.order@op:<id>` for every step, and `assembly.order@product` with an inventory (or
    `intent.assembly_operations@product` unknown when the steps are unknown): pass when the declared sequence
    is possible, else fail with its findings (assembly_operations.py:460). OperationsError
    `assembly.too_large` for an inventory past the size budget (FR-055)."""
    _inventory_within_budget(inventory)
    if operations.unknown is not None:
        row = {
            "obligation": "intent.assembly_operations@product",
            "outcome": "unknown",
            "level": "process_planned",
            "method": ORDER_METHOD,
            "coverage": "no operations are recorded",
            "uncertainty": operations.unknown,
        }
        return OrderReport((row,), ())
    state = sequence(operations, inventory)
    position = {op.id: op.index for op in operations.items}
    installers: dict[str, list[AssemblyOperation]] = {}
    for step in state.steps:
        if step.operation.installs:
            installers.setdefault(step.part, []).append(step.operation)
    outcomes: list[JsonDict] = []
    findings: list[JsonDict] = []
    for step in state.steps:
        op = step.operation
        obligation = f"assembly.order@op:{op.id}"
        if op.id in state.unresolved:
            uncertainty = f"{op.id}: {state.unresolved[op.id]}"
            outcomes.append({**_outcome(obligation, []), "outcome": "unknown", "uncertainty": uncertainty})
            continue
        mine = _step_findings(op, _step_problems(step, position, installers), obligation)
        findings.extend(mine)
        outcomes.append(_outcome(obligation, mine))
    if inventory is not None:
        never = _never_installed(state, inventory)
        outcomes.append(_outcome(PRODUCT_ORDER, never))
        findings.extend(never)
    return OrderReport(tuple(outcomes), tuple(findings))


def _never_installed(state: AssemblyState, inventory: Inventory) -> list[JsonDict]:
    """A finding per occurrence of the inventory that no step installs and that is not the assembly's one
    base: it would pass as a second base, but nothing says where it comes from (assembly_operations.py:548)."""
    found: list[JsonDict] = []
    taken: set[str] = set()
    base = inventory.occurrences[state.ground].ref if state.ground else "none"
    for occurrence_id in sorted(state.floating):
        occurrence = inventory.occurrences[occurrence_id]
        subject: JsonDict = {"PN": occurrence.pn}
        if occurrence.explicit:
            subject["occurrence"] = occurrence.ref
        ident = f"{_slug(occurrence_id)}_never_installed"
        while ident in taken:  # `clip-a` and `clip_a` slug alike
            ident = f"{ident}_2"
        taken.add(ident)
        ref = occurrence.ref
        problem = Problem(
            "assembly.never_installed",
            f"no operation installs {ref}, and the assembly has one base (the base is {base})",
            f"{ref} is in the assembly but the sequence never puts it in place, so it floats "
            "beside the base and the assembly cannot be built as recorded",
            f"add the installing operation for {ref}, or remove the occurrence from the assembly",
        )
        found.append(_finding(ident, problem, PRODUCT_ORDER, subject))
    return found


# --------------------------------------------------------------------------- validate


def validator_findings(assembly: Mapping[str, Any], inventory: Inventory | None) -> list[Finding]:
    """The order findings validate gives: one error per producer finding about a step, at assembly.yaml and
    that step's pointer, or one error when the steps cannot be normalized. The product-level
    `assembly.never_installed` findings stay in the OrderReport: as at the pin, they reach the user through a
    producer packet and the evidence assessment (NeverInstalledPacketTests)."""
    try:
        operations = normalize(assembly)
    except OperationsError as problem:
        return [error(problem.code, ASSEMBLY, str(problem))]
    position = {op.id: op.index for op in operations.items}
    findings = []
    for item in check_order(operations, inventory).findings:
        step = item["subject"].get("assembly_operation")
        if step not in position:
            continue
        at = pointer("operations", position[step])
        message = item["measured"]["text"]
        findings.append(
            error(item["code"], ASSEMBLY, message, pointer=at, subject=step, action=item["remedy"])
        )
    return findings


# --------------------------------------------------------------------------- direction frame (FR-028)

DIRECTION_FRAME = "assembly.direction_frame"
# STUB(bhn-05iz): spec 009's limit registry gives the axis tolerance: the largest distance of a unit direction
# from a unit axis still read as along that axis (research R14).
AXIS_TOLERANCE = 1e-6
_UNIT_AXES: tuple[Vec, ...] = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))


def _along(direction: Vec, axis: Sequence[float]) -> bool:
    """Whether the unit `direction` is within the axis tolerance of the unit `axis`, either way along it."""
    reverse = [-component for component in axis]
    return min(math.dist(direction, axis), math.dist(direction, reverse)) <= AXIS_TOLERANCE


def _looks_assembly_frame(direction: Vec, rotation: Quaternion) -> bool:
    """An axis of the assembly frame but of none of the receiver's axes, each turned by `rotation`."""
    if not any(_along(direction, axis) for axis in _UNIT_AXES):
        return False
    return not any(_along(direction, rotate(rotation, axis)) for axis in _UNIT_AXES)


def _receiver_rotation(op: AssemblyOperation, inventory: Inventory) -> tuple[Occurrence, Quaternion] | None:
    """The occurrence `into` names and the rotation of its composed placement; None when it doesn't resolve,
    has no composed placement, or isn't rotated."""
    if op.into is None:
        return None
    receiver = inventory.resolve(op.into)
    if not isinstance(receiver, Occurrence):
        return None
    chain = inventory.placements.get(receiver.id)
    pose = None if chain is None else net_pose(chain)
    if pose is None or pose.rotation is None:
        return None
    return receiver, pose.rotation


def _direction_frame(op: AssemblyOperation, inventory: Inventory) -> Finding | None:
    found = _receiver_rotation(op, inventory)
    if op.direction is None or found is None or not _looks_assembly_frame(op.direction, found[1]):
        return None
    receiver = found[0].ref
    message = (
        f"step {op.id}'s direction is an axis of the assembly frame but not of {receiver}'s model frame, which "
        f"its composed placement rotates; direction is read in the receiving part's model frame"
    )
    action = f"state direction in {receiver}'s model frame"
    at = pointer("operations", op.index, "direction")
    return warning(DIRECTION_FRAME, ASSEMBLY, message, pointer=at, subject=op.id, action=action)


def direction_frame_findings(
    assembly: Mapping[str, Any], inventory: Inventory, nested: Sequence[Finding]
) -> list[Finding]:
    """One `assembly.direction_frame` warning per step whose direction looks written in the assembly frame
    (research R14). Steps that can't be normalized give none here: `validator_findings` reports them.

    A receiver's composed placement is its pose only when the record's placement chains are whole, so there is
    no warning when the inventory is refused (an occurrence in two subassemblies, say, whose chain depends on
    record order) or `nested`, the nesting check's findings, has a parent that names no subassembly, which cuts
    the chain short. Both already give their own error."""
    if inventory.refused or any(finding.code == PARENT_UNKNOWN for finding in nested):
        return []
    try:
        operations = normalize(assembly)
    except OperationsError:
        return []
    found = (_direction_frame(op, inventory) for op in operations.items)
    return [finding for finding in found if finding is not None]


# --------------------------------------------------------------------------- access plan


@dataclass(frozen=True)
class AccessRequest:
    """What a geometric access check of one step needs (assembly_operations.py:575): the operated occurrence
    (`part`), the one that travels (`moving`, None when the step moves no part) and its direction in the
    `frame` occurrence's model frame, the tools, and the occurrences present at that state as obstacles (the
    moving part and its receiver excluded for the part path; the operated part excluded for the tools).
    `path` is the declared insertion path (receiver frame), None for the default straight line along
    `direction`. `unknown` lists what keeps reach unknown."""

    operation: AssemblyOperation
    part: str
    frame: str
    direction: Vec | None
    path_obstacles: frozenset[str]
    tool_obstacles: frozenset[str]
    tools: tuple[Tool, ...]
    unknown: tuple[str, ...]
    path: tuple[Vec, ...] | None = None

    @property
    def moving(self) -> str | None:
        """The occurrence that travels: the part of a joining, close or disassemble step, else None."""
        return self.part if travels(self.operation) else None

    @property
    def removal(self) -> bool:
        """Whether the part path runs away from the receiver (along direction): a disassemble."""
        return self.operation.removes


def travels(op: AssemblyOperation) -> bool:
    """Whether the step moves its part along a path: a joining step, a close or a disassemble."""
    return op.kind in JOINING or op.kind in ("close", "disassemble")


def _tool_unknowns(tool: Tool) -> list[str]:
    if not tool.declared:
        return [f"tool {tool.name!r} is a name only: its reach and envelope are unknown"]
    unknown = []
    if tool.envelope_artifact is None:
        unknown.append(f"tool {tool.name!r} has no sourced envelope solid: its reach is unknown")
    if tool.approach is None:
        unknown.append(f"tool {tool.name!r} has no approach direction")
    return unknown


def _access_unknowns(op: AssemblyOperation, state: AssemblyState) -> tuple[str, ...]:
    unknown: list[str] = []
    if travels(op) and op.direction is None:
        unknown.append(f"{op.id} has no direction: its part path is unknown")
    if op.id in state.unresolved:
        unknown.append(state.unresolved[op.id])
    for tool in op.tools:
        unknown.extend(_tool_unknowns(tool))
    return tuple(unknown)


def access_plan(operations: Operations, inventory: Inventory | None = None) -> tuple[AccessRequest, ...]:
    """One AccessRequest per step, from the declared sequence (assembly_operations.py:589). OperationsError
    `assembly.too_large` for an inventory past the size budget (FR-055)."""
    _inventory_within_budget(inventory)
    state = sequence(operations, inventory)
    requests = []
    for step in state.steps:
        op = step.operation
        after = set(step.present) | ({step.part} if op.installs else set())
        path_obstacles = frozenset(after - {step.part} - ({step.into} if step.into else set()))
        request = AccessRequest(
            op,
            step.part,
            step.into or step.part,
            op.direction,
            path_obstacles,
            frozenset(after - {step.part}),
            op.tools,
            _access_unknowns(op, state),
            op.path,
        )
        requests.append(request)
    return tuple(requests)


# --------------------------------------------------------------------------- summary


def _tool_row(tool: Tool) -> JsonDict:
    artifact = tool.envelope_artifact
    return {
        "name": tool.name,
        "declared": tool.declared,
        "reach_known": tool.reach_known,
        "envelope": None if artifact is None else artifact[0],
    }


def _summary_row(op: AssemblyOperation) -> JsonDict:
    """One step's row: its set text fields, then its direction and path, then its non-empty lists, then its
    tools, in the pin's key order (assembly_operations.py:825)."""
    row: JsonDict = {"id": op.id, "kind": op.kind, "part": op.part}
    texts = {
        "into": op.into,
        "interface": op.interface,
        "acceptance": op.acceptance,
        "verify_joint": op.verify_joint,
        "inspection": op.inspection,
    }
    row.update({key: value for key, value in texts.items() if value is not None})
    if op.direction is not None:
        row["direction"] = list(op.direction)
    if op.path is not None:
        row["path"] = [list(point) for point in op.path]
    lists = {
        "features": op.features,
        "predecessors": op.predecessors,
        "closes": op.closes,
        "consumables": op.consumables,
    }
    row.update({key: list(value) for key, value in lists.items() if value})
    if op.tools:
        row["tools"] = [_tool_row(tool) for tool in op.tools]
    return row


def summary(operations: Operations) -> list[JsonDict]:
    """The normalized semantics as JSON, for drawing recipes and guide provenance (assembly_operations.py:825)."""
    return [_summary_row(op) for op in operations.items]
