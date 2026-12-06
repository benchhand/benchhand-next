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

Builds (spec 006 FR-021 to FR-023, data-model.md "Build" and "State over a step list"; prototype #334 at merge
95999a32). A step with a `sub_build` key belongs to that bench sub-build; every other step is the main build's. Each
build has its own base, steps, occurrences in place and closed set, and each step is judged against its own build's
state. A `bench` step opens a sub-build and names its base as `part`; a #334 sub-build with no `bench` keeps #334's
inferred base. The main build keeps the pin's inferred base over its own steps, so a record without sub-builds is
judged exactly as at the pin. A sub-build owns its subassembly's occurrences and every occurrence its steps name; the
main build owns only what it installs, and an occurrence two builds own fails `assembly.sub_build_shared`. A `place`
or joining step whose `part` is a sub-build id installs that unit.

Fail closed (spec 006, data-model.md "Rules that the validator states"). Validate gives findings, not outcome rows, so
a step left `unknown` must still meet an error that blocks the record. Each path that leaves one: a step whose
reference names no single occurrence of a usable inventory gives `assembly.step_reference`, and a bench step whose
base does gives `assembly.bench_misplaced`; a refused inventory (with a sub-build, every step is unknown) has its
own `assembly.occurrence`, `assembly.model_frame` or `assembly.subassembly_cycle` error, and one past the size
budget its `assembly.too_large`, given before any step state; a bench step with no role facts is unknown only when
`check_order` is called without them, and validate gives them for every inventory it doesn't refuse, with a role
for each occurrence. Every validate message here is fixed text: an id goes in the finding's `subject` only.

One check here is spec 006's, not the pin's: `direction_frame_findings` (FR-028, research R14). A step's
`direction` is in the receiving part's model frame; it warns when the receiver's composed placement rotates it
and the direction is an axis of the assembly frame but of none of the receiver's axes. Stated limit: a rotation
by a multiple of 90 degrees about a principal axis maps the axis set onto itself, so this check can't tell the
two frames apart there and gives no warning. The stronger check, a fasten's direction taken into the assembly
frame against its joint axis, is the access check's (IR-220, Phase 4).
"""

from __future__ import annotations

import math
import re
import types
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from benchhand_contracts.models.record.assembly_schema import Role

from benchhand_core.record import documents
from benchhand_core.record.finding import Finding, error, pointer, warning
from benchhand_core.record.model import Assembly, Part, Record, as_json
from benchhand_core.record.rules.assembly import (
    TOO_LARGE,
    ComposedPlacement,
    Inventory,
    Occurrence,
    too_large,
)
from benchhand_core.record.rules.nesting import PARENT_UNKNOWN
from benchhand_core.record.rules.pose import Quaternion, net_pose, rotate
from benchhand_core.record.rules.roles import resolve_occurrences
from benchhand_core.record.rules.step_fields import RULES as STEP_RULES

ASSEMBLY = documents.ASSEMBLY.path

Vec = tuple[float, float, float]
JsonDict = dict[str, Any]

# The kinds and their required fields: the prototype's 10, then record/assembly 1.2.0's `place` and `bench` (spec 006
# FR-015); SchemaParity in tests/record/test_assembly_order.py holds them to the published record/assembly schema.
# STUB(bhn-b120): `hold`, the 13th kind, is taught with the hold rules.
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
    "place",
    "bench",
)
# The installing and joining kinds (FR-015) and the acceptance kinds' feature counts are the pin's semantics, kept
# local: record/assembly 1.2.0 (contracts/record/assembly.tsp) names no such set and states no per-kind feature count.
# Its schema agrees with them where it touches them: a path only on an installing kind, edge_distance only on a
# joining one, one or two acceptance features.
INSTALLING = frozenset(
    ("press_fit", "heat_set", "retaining_ring", "insert", "fasten", "join", "close", "place")
)
JOINING = frozenset(("press_fit", "heat_set", "retaining_ring", "insert", "fasten", "join"))
# The kinds whose `part` may be a sub-build id, which installs that unit (FR-024). Kept local: record/assembly 1.2.0
# (contracts/record/assembly.tsp) lets any kind's `part` match a subassembly id, and validate states the rule.
UNIT_INSTALLING = JOINING | {"place"}
# record/assembly's sub-build key, which a sub-build key and a unit's `part` match (FR-023); a PN and an
# occurrence reference never do.
SUB_BUILD_ID = re.compile(STEP_RULES.sub_build_pattern)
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
REQUIRED = {kind: STEP_RULES.required[kind] for kind in KINDS if kind in STEP_RULES.required}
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

    def __init__(self, message: str, code: str = "intent.schema", subject: str | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.subject = subject  # the step id the message leaves out, when one step is at fault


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
    envelope_part: str | None = None  # the PN of a project part whose built geometry is the envelope (FR-053)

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
    sub_build: str | None = None  # the key of the sub-build the step belongs to; None for the main build

    @property
    def installs(self) -> bool:
        return self.kind in INSTALLING

    @property
    def installs_unit(self) -> bool:
        """Whether the step installs a sub-build's unit: a place or joining step whose part is a sub-build id."""
        return self.kind in UNIT_INSTALLING and SUB_BUILD_ID.fullmatch(self.part) is not None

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
        raise OperationsError(f"{where}: an operation id repeats", subject=duplicates[0])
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
            envelope_part=_optional_text(entry, "envelope_part", at),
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
    missing = [key for key in REQUIRED.get(kind, ()) if key not in raw]
    if missing:
        raise OperationsError(f"{where}: a {kind} operation needs {', '.join(missing)}")
    return kind


def _sub_build(raw: Mapping[str, Any], where: str) -> str | None:
    """The step's sub-build key, `^[a-z][a-z0-9_-]*$` (FR-023), or None for a step of the main build."""
    if "sub_build" not in raw:
        return None
    value = raw["sub_build"]
    if not isinstance(value, str) or SUB_BUILD_ID.fullmatch(value) is None:
        raise OperationsError(f"{where}/sub_build must be a sub-build id: lower case letters, digits, - or _")
    return value


def _kind_fields(raw: Mapping[str, Any], kind: str, where: str) -> str | None:
    """The step's sub-build key, once the step carries only fields record/assembly's schema allows its kind
    (step_fields.RULES): a bench step its own few (FR-021), no place step a joint fact or `closes` (FR-016), and a
    field that only some kinds carry (`retained_by`, `fixture`, `orientation`, the hold fields) on one of those."""
    only = STEP_RULES.only.get(kind)
    if only is not None and not set(raw) <= only:
        raise OperationsError(f"{where}: a {kind} step carries only {', '.join(sorted(only))}")
    forbidden = [key for key in STEP_RULES.forbids.get(kind, ()) if key in raw]
    forbidden += [key for key, kinds in STEP_RULES.gated.items() if key in raw and kind not in kinds]
    if forbidden:
        raise OperationsError(f"{where}/{forbidden[0]}: a {kind} step has no {forbidden[0]}")
    return _sub_build(raw, where)


def _operation(entry: Any, index: int, where: str) -> AssemblyOperation:
    """One step (assembly_operations.py:288). `raw` is a shallow copy of `entry` behind a read-only proxy, as
    at the pin (:334), so any Mapping is read as it is. The fields are read in the prototype's order, so a step
    with several faults names the same one first; the fields 1.2.0 added are read after the pin's."""
    kind = _kind(entry, where)
    raw: dict[str, Any] = dict(entry)
    acceptance, features = _acceptance(raw, where)
    tools = _tools(raw, where)
    if "edge_distance" in raw and kind not in JOINING:
        raise OperationsError(f"{where}/edge_distance: a {kind} operation makes no joint")
    sub_build = _kind_fields(raw, kind, where)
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
        sub_build=sub_build,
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
    build: str | None = None  # the key of the step's build: its sub_build, None for the main build


@dataclass(frozen=True)
class Build:
    """The main build or one sub-build: #334's per-build order state (spec 006 data-model.md, Build). The
    per-step state is each StepState's `present` and `closed`; this is the build's whole.

    Hooks for the rules still to come: bhn-jv5p's unit installation moves a unit's `present` and `closed` into the
    receiving build at each of `unit_installs` (`_advance`), and judges `assembly.never_installed` per build over
    `starting` less `base`; bhn-02o2's `retained_by` reads `steps` for the later joining steps of the same build."""

    key: str | None  # None for the main build
    # The main build: the pin's inferred base over its own steps (FR-022). A sub-build: its first bench step's part
    # (FR-021), else #334's inferred one. None without an inventory for the main build, as at the pin.
    base: str | None
    steps: tuple[AssemblyOperation, ...]  # in record order
    # A sub-build's own occurrences: its subassembly's, and every one its steps name. Empty for the main build.
    members: frozenset[str]
    starting: frozenset[
        str
    ]  # in place at its start: every occurrence it owns that none of its steps installs
    installed: frozenset[str]  # every occurrence its steps install
    present: frozenset[str]  # in place after its last step
    closed: Mapping[
        str, str
    ]  # after its last step: each enclosed occurrence -> the close step that encloses it
    unit_installs: tuple[str, ...] = ()  # the steps that install its unit, in record order
    benches: tuple[AssemblyOperation, ...] = ()  # its bench steps, in record order

    @property
    def unit_installed(self) -> bool:
        return bool(self.unit_installs)


@dataclass(frozen=True)
class AssemblyState:
    steps: tuple[StepState, ...]
    base: frozenset[str]  # present from the start of the main build: every occurrence of it no step installs
    unresolved: Mapping[str, str] = field(
        default_factory=dict
    )  # step id -> why its references do not resolve
    ground: str | None = (
        None  # with an inventory: the main build's one base, the first uninstalled occurrence it names
    )
    floating: frozenset[str] = (
        frozenset()
    )  # with an inventory: the main build's other occurrences no step installs
    # The main build (key None), then each sub-build in the order its first step comes.
    builds: Mapping[str | None, Build] = field(default_factory=dict)
    # Each occurrence -> the builds that own it, in claim order (#334): a sub-build claims its subassembly's
    # occurrences, then what its steps name; the main build claims what it installs.
    claims: Mapping[str, tuple[str | None, ...]] = field(default_factory=dict)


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
            op.part if op.installs_unit else resolve(op.part, op),
            None if op.into is None else resolve(op.into, op),
            tuple(resolve(ref, op) for ref in op.closes),
        )
        for op in operations.items
    ]


def _refs(op: AssemblyOperation, part: str, into: str | None, closes: tuple[str, ...]) -> tuple[str, ...]:
    """The occurrence references a step names: its part (not a unit's id), its receiver and what it closes."""
    head = () if op.installs_unit else (part,)
    return tuple(ref for ref in (*head, into, *closes) if ref is not None)


def _claimed(op: AssemblyOperation, part: str, into: str | None, closes: tuple[str, ...]) -> tuple[str, ...]:
    """What a step claims for its build (#334 `_claimed`): every occurrence it names in a sub-build, the part it
    installs in the main build."""
    if op.sub_build is not None:
        return _refs(op, part, into, closes)
    return (part,) if op.installs and not op.installs_unit else ()


def _groups(inventory: Inventory | None, keys: Sequence[str]) -> dict[str, list[str]]:
    """Each sub-build key that is a subassembly id -> that subassembly's occurrences, in inventory order."""
    wanted = set(keys)
    groups: dict[str, list[str]] = {}
    for ident, subassembly in (inventory.subassembly_of if inventory is not None else {}).items():
        if subassembly in wanted:
            groups.setdefault(subassembly, []).append(ident)
    return groups


def _claims(
    resolved: list[Resolved], groups: Mapping[str, list[str]], inventory: Inventory | None
) -> dict[str, tuple[str | None, ...]]:
    """Each occurrence -> the builds that claim it, in claim order (#334 `_claims`). With an inventory, a
    reference that names no occurrence claims nothing: its step stays unknown, and validate refuses it."""
    claims: dict[str, dict[str | None, None]] = {}

    def claim(ref: str, key: str | None) -> None:
        # An insertion-ordered set: a repeat claim keeps its first place.
        claims.setdefault(ref, {})[key] = None

    for key, occurrences in groups.items():
        for ident in occurrences:
            claim(ident, key)
    for op, part, into, closes in resolved:
        for ref in _claimed(op, part, into, closes):
            claim(ref, op.sub_build)
    known = inventory.occurrences if inventory is not None else None
    return {ref: tuple(owners) for ref, owners in claims.items() if known is None or ref in known}


def _members(
    claims: Mapping[str, tuple[str | None, ...]], keys: Sequence[str]
) -> dict[str | None, frozenset[str]]:
    """Each sub-build -> the occurrences it owns, in one pass over the claims."""
    owned: dict[str, set[str]] = {key: set() for key in keys}
    for ref, owners in claims.items():
        for key in owners:
            if key is not None:
                owned[key].add(ref)
    return {key: frozenset(refs) for key, refs in owned.items()}


@dataclass
class _Owned:
    """One build's own steps, its bench steps, the occurrences they name in order, and those they install; filled
    by `_by_build` in one pass over the steps."""

    steps: list[Resolved] = field(default_factory=list)
    benches: list[Resolved] = field(default_factory=list)
    named: list[str] = field(default_factory=list)
    installed: set[str] = field(default_factory=set)


def _by_build(resolved: list[Resolved]) -> dict[str | None, _Owned]:
    """The main build (None), then each sub-build in the order its first step comes, with its own steps."""
    owned: dict[str | None, _Owned] = {None: _Owned()}
    for item in resolved:
        op, part, into, closes = item
        mine = owned.setdefault(op.sub_build, _Owned())
        mine.steps.append(item)
        if op.kind == "bench":
            mine.benches.append(item)
        mine.named.extend(_refs(op, part, into, closes))
        if op.installs and not op.installs_unit:
            mine.installed.add(part)
    for mine in owned.values():
        mine.named[:] = dict.fromkeys(mine.named)
    return owned


def _main_base(
    owned: Mapping[str | None, _Owned], members: frozenset[str], inventory: Inventory | None
) -> tuple[frozenset[str], str | None, frozenset[str]]:
    """The main build's starting occurrences, its base and the rest that float: the pin's rule over its own steps
    (assembly_operations.py:400 at 412b5d9, FR-022). With an inventory every occurrence no sub-build owns counts;
    without one, every reference no sub-build claims."""
    main = owned[None]
    if inventory is not None:
        everyone = set(inventory.occurrences)
    else:
        everyone = {ref for mine in owned.values() for ref in mine.named}
    base = frozenset(everyone - members - main.installed)
    if inventory is None:
        return base, None, frozenset()
    # The record names no base. The first uninstalled occurrence the build names is the base, or the first
    # occurrence of the inventory when it names none (an empty known sequence). The rest float.
    ground = next((ref for ref in (*main.named, *inventory.occurrences) if ref in base), None)
    return base, ground, frozenset(base - {ground})


def _sub_base(mine: _Owned, members: frozenset[str], group: Sequence[str]) -> str | None:
    """A sub-build's base: its first bench step's part (FR-021), else #334's inference, the first uninstalled
    occurrence it names, then its subassembly's, then its other members. A bench part that names no occurrence
    stands for itself, and the bench step fails `assembly.bench_misplaced`."""
    if mine.benches:
        return mine.benches[0][1]
    starting = members - mine.installed
    return next((ref for ref in (*mine.named, *group, *sorted(members)) if ref in starting), None)


def _advance(
    resolved: Resolved, present: set[str], closed: dict[str, str], units: dict[str, list[str]]
) -> None:
    """One step's change to its own build's state."""
    op, part, _into, closes = resolved
    if op.installs_unit:
        # STUB(bhn-jv5p): installing a unit moves its present members and its closures into this build. Until it
        # does, a later main-build step into a unit member fails `assembly.into_absent` on a valid record (User
        # Story 4 scenario 1), as test_us4_a_fasten_that_retains_a_placed_unit_is_into_absent_until_bhn_jv5p pins.
        units.setdefault(part, []).append(op.id)
        return
    if op.installs:
        present.add(part)
    if op.removes:
        present.discard(part)
    if op.kind == "close":
        for ref in closes:
            closed.setdefault(ref, op.id)


@dataclass(frozen=True)
class _Walked:
    steps: tuple[StepState, ...]
    present: Mapping[str | None, set[str]]
    closed: Mapping[str | None, dict[str, str]]
    units: Mapping[str, list[str]]


def _walk(resolved: list[Resolved], starting: Mapping[str | None, frozenset[str]]) -> _Walked:
    """Each step with its own build's state just before it, in record order, and each build's final state."""
    present = {key: set(parts) for key, parts in starting.items()}
    closed: dict[str | None, dict[str, str]] = {key: {} for key in starting}
    units: dict[str, list[str]] = {}
    steps = []
    for item in resolved:
        op, part, into, closes = item
        key = op.sub_build
        state = StepState(
            op, part, into, closes, frozenset(present[key]), types.MappingProxyType(dict(closed[key])), key
        )
        steps.append(state)
        _advance(item, present[key], closed[key], units)
    return _Walked(tuple(steps), present, closed, units)


@dataclass(frozen=True)
class _Starts:
    """Each build's members, base and starting occurrences, by key."""

    members: Mapping[str | None, frozenset[str]]
    bases: Mapping[str | None, str | None]
    starting: Mapping[str | None, frozenset[str]]


def _builds(owned: Mapping[str | None, _Owned], starts: _Starts, walked: _Walked) -> dict[str | None, Build]:
    return {
        key: Build(
            key,
            starts.bases[key],
            tuple(op for op, _part, _into, _closes in mine.steps),
            starts.members[key],
            starts.starting[key],
            frozenset(mine.installed),
            frozenset(walked.present[key]),
            types.MappingProxyType(dict(walked.closed[key])),
            tuple(walked.units.get(key, ())) if key is not None else (),
            tuple(op for op, _part, _into, _closes in mine.benches),
        )
        for key, mine in owned.items()
    }


def sequence(operations: Operations, inventory: Inventory | None = None) -> AssemblyState:
    """The state of each step's build before it, in record order (assembly_operations.py:400; #334's per-build
    `sequence`). With an inventory, references resolve to occurrence ids and every occurrence counts; without one,
    the raw references stand for themselves and a build's starting set is every reference it owns that none of its
    steps installs. A record without sub-builds is the pin's one build. OperationsError `assembly.too_large` for an
    inventory past the size budget, before any step state is made."""
    _inventory_within_budget(inventory)
    unresolved: dict[str, str] = {}
    resolved = _resolved(operations, inventory, unresolved)
    owned = _by_build(resolved)
    keys = [key for key in owned if key is not None]
    groups = _groups(inventory, keys)
    claims = _claims(resolved, groups, inventory)
    members = _members(claims, keys)
    base, ground, floating = _main_base(owned, frozenset().union(*members.values()), inventory)
    members[None] = frozenset()
    starting: dict[str | None, frozenset[str]] = {
        key: frozenset(members[key] - owned[key].installed) for key in keys
    }
    starting[None] = base
    bases: dict[str | None, str | None] = {
        key: _sub_base(owned[key], members[key], groups.get(key, ())) for key in keys
    }
    bases[None] = ground
    walked = _walk(resolved, starting)
    builds = _builds(owned, _Starts(members, bases, starting), walked)
    return AssemblyState(
        walked.steps,
        base,
        types.MappingProxyType(unresolved),
        ground,
        floating,
        types.MappingProxyType(builds),
        types.MappingProxyType(claims),
    )


@dataclass(frozen=True)
class BuildFacts:
    """What the bench rules read from the rest of the record: its subassembly ids, and each occurrence's role as
    `roles.resolve_occurrences` resolves it (FR-021)."""

    subassemblies: frozenset[str]
    roles: Mapping[str, Role]


def build_facts(assembly: Assembly, parts: Mapping[str, Part], placed: Inventory) -> BuildFacts:
    """The BuildFacts of a record whose inventory isn't refused. AssemblyTooLargeError past the size budget."""
    resolved = resolve_occurrences(assembly, parts, placed)
    roles = {ident: found.role for ident, found in resolved.items()}
    subassemblies = frozenset(item.id for item in assembly.subassemblies)
    return BuildFacts(subassemblies, types.MappingProxyType(roles))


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
    finding) of check_order; the prototype's Report (assembly_operations.py:446). `unresolved` names, in record
    order, the steps of a usable inventory whose references name no single occurrence: their outcome is
    unknown, as at the pin, and validate refuses each with `assembly.step_reference`."""

    outcomes: tuple[JsonDict, ...]
    findings: tuple[JsonDict, ...]
    unresolved: tuple[str, ...] = ()

    def outcome(self, obligation: str) -> JsonDict:
        for row in self.outcomes:
            if row["obligation"] == obligation:
                return row
        raise KeyError(obligation)


Installers = Mapping[tuple[str | None, str], list[AssemblyOperation]]  # (build, occurrence) -> its installers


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
    """The step's part or receiver that an earlier close encloses; a close may close into its own receiver. A
    unit's id is no occurrence, even when an occurrence has the same id."""
    op = step.operation
    part = None if op.installs_unit else step.part
    return [
        ref
        for ref in (part, step.into)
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


def _later(installers: Installers, ref: str, step: StepState) -> list[str]:
    """The steps of `step`'s own build that install `ref` after it."""
    op = step.operation
    return [other.id for other in installers.get((step.build, ref), []) if other.index > op.index]


def _into_problems(step: StepState, enclosed: list[str], installers: Installers) -> list[Problem]:
    op = step.operation
    if step.into is None or step.into in step.present or enclosed:
        return []
    later = _later(installers, step.into, step)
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
    if op.installs_unit:  # STUB(bhn-jv5p): a unit installed twice is a unit installation rule
        return []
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
        if ref not in step.present and ref != step.part and not _later(installers, ref, step)
    ]


# --------------------------------------------------------------------------- build rules (FR-021, FR-023)

# Each rule's text names no record value: the step is the finding's subject and its pointer.
BENCH_MISPLACED = "assembly.bench_misplaced"
BENCH_SUBASSEMBLY_UNKNOWN = "assembly.bench_subassembly_unknown"
SUB_BUILD_UNKNOWN = "assembly.sub_build_unknown"
SUB_BUILD_UNFINISHED = "assembly.sub_build_unfinished"
SUB_BUILD_SHARED = "assembly.sub_build_shared"
STEP_REFERENCE = "assembly.step_reference"
UNDECIDED_BENCH = (
    "the record's subassemblies and resolved roles weren't given, so whether the bench step's base is a product "
    "occurrence of a record subassembly is unknown"
)
REFUSED_BUILDS = (
    "the assembly inventory is refused, so no build state is made and the step's order is unknown"
)


@dataclass(frozen=True)
class _Context:
    """What the order rules of one record read beside a step."""

    state: AssemblyState
    position: Mapping[str, int]
    installers: Installers
    first_claims: Mapping[tuple[str | None, str], int]  # (build, occurrence) -> the index of its first claim
    pending: Mapping[int, int]  # a unit-installing step's index -> its unit's own steps still to come
    facts: BuildFacts | None

    def build(self, step: StepState) -> Build:
        return self.state.builds[step.build]


def _context(operations: Operations, state: AssemblyState, facts: BuildFacts | None) -> _Context:
    installers: dict[tuple[str | None, str], list[AssemblyOperation]] = {}
    first: dict[tuple[str | None, str], int] = {}
    for step in state.steps:
        op = step.operation
        if op.installs and not op.installs_unit:
            installers.setdefault((step.build, step.part), []).append(op)
        for ref in _claimed(op, step.part, step.into, step.closes):
            first.setdefault((step.build, ref), op.index)
    position = {op.id: op.index for op in operations.items}
    return _Context(state, position, installers, first, _pending(state), facts)


def _pending(state: AssemblyState) -> dict[int, int]:
    """Each unit-installing step's index -> how many of its unit's own steps come after it, in one ordered pass:
    the unit's step count less those already passed."""
    passed: Counter[str | None] = Counter()
    pending: dict[int, int] = {}
    for step in state.steps:
        passed[step.build] += 1
        unit = state.builds.get(step.part) if step.operation.installs_unit else None
        if unit is not None:
            pending[step.operation.index] = len(unit.steps) - passed[step.part]
    return pending


def _bench_repeated(step: StepState, context: _Context) -> list[Problem]:
    if context.build(step).benches[0] is step.operation:
        return []
    return [
        Problem(
            BENCH_MISPLACED,
            "a second bench step for its sub-build: a sub-build has at most one",
            "the unit's base is named twice, so its bench setup is ambiguous",
            "keep one bench step for the sub-build and remove the others",
        )
    ]


def _bench_not_first(step: StepState, context: _Context) -> list[Problem]:
    if context.build(step).steps[0] is step.operation:
        return []
    return [
        Problem(
            BENCH_MISPLACED,
            "the bench step isn't the first step of its sub-build in record order",
            "steps of the unit come before its base is on the bench",
            "move the bench step before every other step of its sub-build",
        )
    ]


def _bench_base_unresolved(step: StepState, context: _Context) -> list[Problem]:
    if step.operation.id not in context.state.unresolved:
        return []
    return [
        Problem(
            BENCH_MISPLACED,
            "the bench step's base names no single occurrence of the assembly",
            "the unit has no base, so its bench setup can't be followed",
            "name as the base one occurrence of the record subassembly the unit builds",
        )
    ]


def _bench_base_installed(step: StepState, context: _Context) -> list[Problem]:
    if step.part not in context.build(step).installed:
        return []
    return [
        Problem(
            BENCH_MISPLACED,
            "a step of its sub-build installs the occurrence the bench step names as the base",
            "the unit's base is installed into its own unit, so the unit has no base",
            "name as the base an occurrence that no step of the sub-build installs",
        )
    ]


def _bench_not_product(step: StepState, context: _Context) -> list[Problem]:
    role = None if context.facts is None else context.facts.roles.get(step.part)
    if role is None or role is Role.product:
        return []
    return [
        Problem(
            BENCH_MISPLACED,
            "the bench step's base doesn't resolve to the product role",
            "a unit of the product is built on a base that isn't delivered",
            "name a product occurrence as the base, or correct the occurrence's role",
        )
    ]


def _bench_subassembly_unknown(step: StepState, context: _Context) -> list[Problem]:
    facts = context.facts
    if facts is None or step.operation.sub_build in facts.subassemblies:
        return []
    return [
        Problem(
            BENCH_SUBASSEMBLY_UNKNOWN,
            "the bench step's sub_build names no subassembly of the record",
            "the unit builds no subassembly, so its members and its place in the product tree are unknown",
            "set sub_build to the id of the subassembly the unit builds, or add that subassembly",
        )
    ]


def _bench_problems(step: StepState, context: _Context) -> list[Problem]:
    """FR-021: one bench per sub-build, first in it, its base one occurrence, not installed in it and a product
    occurrence, its sub_build a record subassembly."""
    return [
        *_bench_repeated(step, context),
        *_bench_not_first(step, context),
        *_bench_base_unresolved(step, context),
        *_bench_base_installed(step, context),
        *_bench_not_product(step, context),
        *_bench_subassembly_unknown(step, context),
    ]


def _unit_unknown(step: StepState, context: _Context) -> list[Problem]:
    """#334: a step installs a sub-build that no step belongs to."""
    if not step.operation.installs_unit or step.part in context.state.builds:
        return []
    return [
        Problem(
            SUB_BUILD_UNKNOWN,
            "the step installs a sub-build that no step belongs to",
            "nothing builds the unit this step puts in place",
            "give the unit's steps its sub_build key, or name an existing sub-build",
        )
    ]


def _unit_unfinished(step: StepState, context: _Context) -> list[Problem]:
    """#334: a step installs a sub-build before the unit's own last step."""
    pending = context.pending.get(step.operation.index, 0)
    if not pending:
        return []
    return [
        Problem(
            SUB_BUILD_UNFINISHED,
            f"the step installs its sub-build before {pending} of the unit's own steps",
            "the unit goes into the assembly unfinished: its later bench steps can't be done in place",
            "move the step after the last step of the sub-build it installs",
        )
    ]


def _build_name(key: str | None, own: bool) -> str:
    if key is None:
        return "the main build"
    return "its sub-build" if own else "another sub-build"


def _shared(step: StepState, context: _Context) -> list[Problem]:
    """#334: an occurrence two builds own fails at the first step of each later claimant that claims it."""
    op = step.operation
    problems = []
    for ref in _claimed(op, step.part, step.into, step.closes):
        owners = context.state.claims.get(ref, ())
        if len(owners) < 2 or owners[0] == step.build:
            continue
        if context.first_claims.get((step.build, ref)) != op.index:
            continue
        here, first = _build_name(step.build, own=True), _build_name(owners[0], own=False)
        problems.append(
            Problem(
                SUB_BUILD_SHARED,
                f"the step uses an occurrence in {here} that {first} also uses",
                f"one physical part can't be built into {len(owners)} builds",
                "keep the occurrence in one build, or add an occurrence for the other",
            )
        )
    return problems


def _problems(step: StepState, context: _Context) -> list[Problem]:
    """Every order rule on one step against its own build's state: a bench step's rules, else the pin's, then
    #334's unit rules; then whether it shares an occurrence with another build.

    STUB(bhn-jv5p): the unit installation rules (sub_build_not_installed, a unit installed twice or into an open
    sub-build, closed_before_install of a unit's members, sub_build_part_kind, sub_build_joint_end, existing
    equipment) join here. STUB(bhn-02o2): the retained_by rules join here, over the step's build's `steps`."""
    if step.operation.kind == "bench":
        own = _bench_problems(step, context)
    else:
        own = [
            *_step_problems(step, context.position, context.installers),
            *_unit_unknown(step, context),
            *_unit_unfinished(step, context),
        ]
    return [*own, *_shared(step, context)]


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


def _unknown_row(obligation: str, uncertainty: str) -> JsonDict:
    return {**_outcome(obligation, []), "outcome": "unknown", "uncertainty": uncertainty}


def _doubt(step: StepState, context: _Context) -> str | None:
    """Why a step with no finding still can't pass: a bench step whose role and subassembly facts are missing."""
    if step.operation.kind != "bench":
        return None
    facts = context.facts
    return UNDECIDED_BENCH if facts is None or step.part not in facts.roles else None


def _step_row(step: StepState, context: _Context) -> tuple[JsonDict, list[JsonDict]]:
    """One step's order outcome and its findings."""
    op = step.operation
    obligation = f"assembly.order@op:{op.id}"
    if op.id in context.state.unresolved and op.kind != "bench":
        return _unknown_row(obligation, f"{op.id}: {context.state.unresolved[op.id]}"), []
    mine = _step_findings(op, _problems(step, context), obligation)
    doubt = None if mine else _doubt(step, context)
    return (_outcome(obligation, mine) if doubt is None else _unknown_row(obligation, doubt)), mine


def _refused_builds(operations: Operations, inventory: Inventory | None) -> OrderReport | None:
    """Every step and the product unknown when a refused inventory would carry a sub-build: it may resolve a
    reference to a guess, so no build state is made from it. A record without sub-builds keeps the pin's check."""
    if inventory is None or not inventory.refused:
        return None
    if not any(op.sub_build is not None for op in operations.items):
        return None
    rows = [_unknown_row(f"assembly.order@op:{op.id}", REFUSED_BUILDS) for op in operations.items]
    rows.append(_unknown_row(PRODUCT_ORDER, REFUSED_BUILDS))
    return OrderReport(tuple(rows), ())


def check_order(
    operations: Operations, inventory: Inventory | None = None, facts: BuildFacts | None = None
) -> OrderReport:
    """`assembly.order@op:<id>` for every step, and `assembly.order@product` with an inventory (or
    `intent.assembly_operations@product` unknown when the steps are unknown): pass when the declared sequence
    is possible, else fail with its findings (assembly_operations.py:460), each step judged in its own build.
    `facts` decides a bench step's role and subassembly rules; without it a bench step with no other finding is
    unknown. OperationsError `assembly.too_large` for an inventory past the size budget (FR-055)."""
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
    refused = _refused_builds(operations, inventory)
    if refused is not None:
        return refused
    state = sequence(operations, inventory)
    context = _context(operations, state, facts)
    outcomes: list[JsonDict] = []
    findings: list[JsonDict] = []
    for step in state.steps:
        row, mine = _step_row(step, context)
        outcomes.append(row)
        findings.extend(mine)
    if inventory is not None:
        never = _never_installed(state, inventory)
        outcomes.append(_outcome(PRODUCT_ORDER, never))
        findings.extend(never)
    return OrderReport(tuple(outcomes), tuple(findings), _unresolved_steps(operations, state, inventory))


def _unresolved_steps(
    operations: Operations, state: AssemblyState, inventory: Inventory | None
) -> tuple[str, ...]:
    """The non-bench steps whose references a usable inventory can't resolve; a refused inventory's own finding
    blocks, and a bench step's unresolved base is `assembly.bench_misplaced`."""
    if inventory is None or inventory.refused:
        return ()
    return tuple(op.id for op in operations.items if op.id in state.unresolved and op.kind != "bench")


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

# The validate message and action of each pin rule: fixed text, as the OrderReport's text quotes step ids and
# parts. The step is the finding's subject and its pointer.
VALIDATE_TEXT = types.MappingProxyType(
    {
        "assembly.predecessor_unknown": (
            "a predecessor of the step names no operation",
            "name an existing operation as the predecessor, or remove it",
        ),
        "assembly.order_impossible": (
            "the step comes before one of its predecessors in the sequence",
            "move the step after its predecessors, or correct its predecessors",
        ),
        "assembly.closed_before_install": (
            "the step reaches a part that an earlier close step encloses",
            "install the part before the close step, or give it an access path the close step doesn't close",
        ),
        "assembly.into_absent": (
            "the step's receiving part isn't in place at this step",
            "install the receiving part before the step",
        ),
        "assembly.installed_twice": (
            "the step installs an occurrence that is already in place",
            "remove the duplicate step, or disassemble the occurrence first",
        ),
        "assembly.part_absent": (
            "the step needs a part that isn't in place at this step",
            "install the part before the step",
        ),
        STEP_REFERENCE: (
            "the step names a part, a receiver or a closed part that resolves to no single occurrence of the assembly",
            "name an occurrence by its @id, or a PN the assembly places exactly once",
        ),
    }
)
# The build rules, whose OrderReport text already names no record value.
VALUE_FREE = frozenset(
    (BENCH_MISPLACED, BENCH_SUBASSEMBLY_UNKNOWN, SUB_BUILD_UNKNOWN, SUB_BUILD_UNFINISHED, SUB_BUILD_SHARED)
)
UNLISTED_TEXT = ("the step breaks an assembly order rule", "correct the step against the declared sequence")


def _validate_text(item: Mapping[str, Any]) -> tuple[str, str]:
    """The message and action validate gives a producer finding: fixed text, never a record value."""
    code = item["code"]
    if code in VALUE_FREE:
        return item["measured"]["text"], item["remedy"]
    return VALIDATE_TEXT.get(code, UNLISTED_TEXT)


def validator_findings(
    assembly: Mapping[str, Any], inventory: Inventory | None, facts: BuildFacts | None = None
) -> list[Finding]:
    """The order findings validate gives: one error per producer finding about a step, and one
    `assembly.step_reference` per step whose references a usable inventory can't resolve, each at assembly.yaml
    and that step's pointer with fixed text; or one error when the steps cannot be normalized. The product-level
    `assembly.never_installed` findings stay in the OrderReport: as at the pin, they reach the user through a
    producer packet and the evidence assessment (NeverInstalledPacketTests). `facts` decides the bench rules."""
    try:
        operations = normalize(assembly)
    except OperationsError as problem:
        return [error(problem.code, ASSEMBLY, str(problem), subject=problem.subject)]
    position = {op.id: op.index for op in operations.items}
    report = check_order(operations, inventory, facts)
    found = [
        (item["subject"].get("assembly_operation"), item["code"], *_validate_text(item))
        for item in report.findings
    ]
    found += [(step, STEP_REFERENCE, *VALIDATE_TEXT[STEP_REFERENCE]) for step in report.unresolved]
    found.sort(key=lambda row: position.get(row[0], len(position)))
    return [
        error(
            code,
            ASSEMBLY,
            message,
            pointer=pointer("operations", position[step]),
            subject=step,
            action=action,
        )
        for step, code, message, action in found
        if step in position
    ]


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
    message = (
        "the step's direction is an axis of the assembly frame but of none of its receiving part's model axes, "
        "which the receiver's composed placement rotates; direction is read in the receiving part's model frame"
    )
    action = "state direction in the receiving part's model frame"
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


# --------------------------------------------------------------------------- tool envelopes (FR-053, FR-054)

ENVELOPE_PART_UNKNOWN = "assembly.envelope_part_unknown"
ENVELOPE_CONFLICT = "assembly.envelope_conflict"


Unplaced = Literal["incomplete_ancestry", "unresolved_part", "ambiguous_part", "unknown_unit"]


@dataclass(frozen=True)
class EnvelopePlacement:
    """One `tool_access` entry's envelope placement: the step and the entry's index in that step's `tool_access`,
    the operated occurrence's id, and its composed placement (outermost first; an empty chain is the identity).
    `placement` is None, and `unplaced` says why, when the entry can't be placed: None means unknown, never the
    identity. `occurrence` is empty then, unless the occurrence is known (an incomplete ancestry)."""

    step: str
    entry: int
    tool: str
    occurrence: str
    placement: ComposedPlacement | None
    unplaced: Unplaced | None = None


def _envelope_entry_findings(op: AssemblyOperation, inventory: Inventory) -> list[Finding]:
    """FR-053 on one step: each `tool_access` entry that cites a part the record doesn't hold, or both an
    `envelope` and an `envelope_part`. Fixed text: the part number and the tool name stay out of it."""
    found: list[Finding] = []
    for number, tool in enumerate(tool for tool in op.tools if tool.declared):
        if tool.envelope_part is not None and tool.envelope_part not in inventory.part_numbers:
            at = pointer("operations", op.index, "tool_access", number, "envelope_part")
            message = "the tool_access entry's envelope_part names no part of the record"
            action = "name a part number the record holds, or use envelope"
            found.append(
                error(ENVELOPE_PART_UNKNOWN, ASSEMBLY, message, pointer=at, subject=op.id, action=action)
            )
        if tool.envelope_part is not None and tool.envelope is not None:
            at = pointer("operations", op.index, "tool_access", number)
            message = "the tool_access entry has both envelope and envelope_part"
            action = "keep one of envelope and envelope_part"
            found.append(
                error(ENVELOPE_CONFLICT, ASSEMBLY, message, pointer=at, subject=op.id, action=action)
            )
    return found


def envelope_findings(assembly: Mapping[str, Any], inventory: Inventory) -> list[Finding]:
    """`assembly.envelope_part_unknown` and `assembly.envelope_conflict` (FR-053), in step order. Steps that can't
    be normalized, or an inventory past the size budget, give none here: `validator_findings` reports them."""
    if inventory.too_large:
        return []
    try:
        operations = normalize(assembly)
    except OperationsError:
        return []
    return [found for op in operations.items for found in _envelope_entry_findings(op, inventory)]


def _operated(op: AssemblyOperation, state: AssemblyState, inventory: Inventory) -> Occurrence | Unplaced:
    """The occurrence the step operates (FR-054); else why none.

    A step that installs a unit operates the unit's base, and any other part is an occurrence reference."""
    if op.installs_unit:
        unit = state.builds.get(op.part)
        if unit is None:
            return "unknown_unit"
        base = None if unit.base is None else inventory.occurrences.get(unit.base)
        return "unresolved_part" if base is None else base
    found = inventory.resolve(op.part)
    if isinstance(found, Occurrence):
        return found
    several = not op.part.startswith("@") and len(inventory.of(op.part)) > 1
    return "ambiguous_part" if several else "unresolved_part"


def _placed_entry(
    op: AssemblyOperation, number: int, tool: Tool, operated: Occurrence | Unplaced, inventory: Inventory
) -> EnvelopePlacement:
    if isinstance(operated, str):
        return EnvelopePlacement(op.id, number, tool.name, "", None, operated)
    chain = inventory.placements.get(operated.id)
    if chain is None or operated.id in inventory.incomplete_ancestry:
        return EnvelopePlacement(op.id, number, tool.name, operated.id, None, "incomplete_ancestry")
    return EnvelopePlacement(op.id, number, tool.name, operated.id, chain)


def envelope_placements(assembly: Mapping[str, Any], inventory: Inventory) -> tuple[EnvelopePlacement, ...]:
    """Each `tool_access` entry's operated occurrence and its placement in the assembly frame (FR-054).

    Frame contract. A tool envelope's geometry is in the model frame of the step's operated part, its `part` or a
    sub-build's base occurrence, at the engaged pose; a project-part envelope (`envelope_part`) is that part's
    geometry in its own model frame, placed the same way. The engaged pose is where the geometry is authored
    relative to the operated part, so it adds no transform. The placement returned is exactly the operated
    occurrence's composed placement (FR-012) at its installed pose, taken from the inventory unchanged: a step's
    `path` offsets and its `approach` (in the receiving part's model frame, as `direction` is) don't change it.
    This function only returns it; the Phase 4 access check applies it to the geometry.

    Fail closed: a refused inventory, or one past the size budget, gives no entries (`()`); so do steps that can't
    be normalized; validate blocks those. Otherwise every declared `tool_access` entry comes back exactly once, and
    `placement` None means unknown for any consumer, with `unplaced` the reason: `incomplete_ancestry` (a
    subassembly above the operated occurrence names a missing parent, so its chain is partial), `unresolved_part`,
    `ambiguous_part` (a bare PN placed several times) or `unknown_unit` (a sub-build id no step builds). An
    unknown unit fails `assembly.sub_build_unknown`; the part-number and occurrence cases fail
    `assembly.step_reference`."""
    if inventory.refused:
        return ()
    try:
        operations = normalize(assembly)
    except OperationsError:
        return ()
    state = sequence(operations, inventory)
    found: list[EnvelopePlacement] = []
    for op in operations.items:
        declared = [tool for tool in op.tools if tool.declared]
        operated = _operated(op, state, inventory) if declared else "unresolved_part"
        found += (_placed_entry(op, n, tool, operated, inventory) for n, tool in enumerate(declared))
    return tuple(found)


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
    """Whether the step moves its part along a path: a joining step, a place, a close or a disassemble."""
    return op.kind in JOINING or op.kind in ("place", "close", "disassemble")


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
