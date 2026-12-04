# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The per-kind field rules of an assembly step, read from the published record/assembly schema (ADR-0017).

`contracts/record/assembly.tsp` owns them, and its `assembly_operation` states them as `allOf` if/then rules:
the fields each kind requires, the fields a kind may carry only (a bench step's few), the fields a kind must not
carry (a place step's joint facts and `closes`), and the fields only some kinds may carry (`retained_by`, the hold
fields, `fixture` and `orientation`). The sub-build key's pattern is the schema's too. Every field name read here
is checked against the generated model's fields, so a schema this reader can't follow fails at import, never
loosens the normalizer. Pure: the packaged schema only, no file of the record.
"""

from __future__ import annotations

import types
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from benchhand_contracts.models.record.assembly_schema import AssemblyOperation as OperationModel

from benchhand_core.record import documents
from benchhand_core.record.contracts import schema

FIELDS = frozenset(
    field.alias or name for name, field in OperationModel.model_fields.items()
)  # every field record/assembly's assembly_operation has


class StepSchemaError(RuntimeError):
    """The packaged schema's assembly_operation has a rule this reader doesn't know how to read."""


@dataclass(frozen=True)
class StepRules:
    """The per-kind field rules of record/assembly's assembly_operation, by kind."""

    required: Mapping[str, tuple[str, ...]]  # kind -> the fields it requires, in the schema's order
    only: Mapping[
        str, frozenset[str]
    ]  # kind -> the only fields it may carry, for a kind that has such a list
    forbids: Mapping[str, tuple[str, ...]]  # kind -> the fields it must not carry, in the schema's order
    gated: Mapping[str, frozenset[str]]  # field -> the only kinds that may carry it
    sub_build_pattern: str  # a sub-build key: the id of the record subassembly the unit builds


def _field(name: Any) -> str:
    if name not in FIELDS:
        raise StepSchemaError("assembly_operation names a field its generated model lacks")
    return name


def _fields(names: Iterable[Any]) -> tuple[str, ...]:
    return tuple(_field(name) for name in names)


def _kinds(node: Mapping[str, Any]) -> tuple[str, ...]:
    """The kinds a schema node's `properties.kind` const or enum names; () when it names none."""
    kind = node.get("properties", {}).get("kind", {})
    if "const" in kind:
        return (kind["const"],)
    return tuple(kind.get("enum", ()))


def _required_sets(node: Mapping[str, Any] | None) -> tuple[str, ...]:
    """The fields of `{required: [...]}` or `{anyOf: [{required: [...]}, ...]}`, each one a field that counts alone."""
    if not node:
        return ()
    if "anyOf" in node:
        return tuple(name for part in node["anyOf"] for name in _fields(part.get("required", ())))
    return _fields(node.get("required", ()))


def _kind_rule(rules: dict[str, dict[str, Any]], kinds: tuple[str, ...], then: Mapping[str, Any]) -> None:
    for kind in kinds:
        mine = rules.setdefault(kind, {"required": [], "forbids": []})
        mine["required"].extend(_fields(then.get("required", ())))
        mine["forbids"].extend(_required_sets(then.get("not")))
        if "propertyNames" in then:
            mine["only"] = frozenset(_fields(then["propertyNames"]["enum"]))


def _gate(gated: dict[str, frozenset[str]], condition: Mapping[str, Any], then: Mapping[str, Any]) -> None:
    """A rule `if <fields present> then <kind in ...>`: those fields only on those kinds. A rule whose `then` asks
    more than the kind (the path rule, which also requires direction) is the normalizer's own check."""
    kinds = _kinds(then)
    if not kinds or set(then) != {"properties"} or set(then["properties"]) != {"kind"}:
        return
    for name in _required_sets(condition):
        gated[name] = frozenset(kinds)


def _resolved(document: Mapping[str, Any], node: Mapping[str, Any]) -> Mapping[str, Any]:
    """`node`, or the definition of the document its local `$ref` names."""
    ref = node.get("$ref")
    if ref is None:
        return node
    if not isinstance(ref, str) or not ref.startswith("#/$defs/"):
        raise StepSchemaError("assembly_operation refers outside its schema's definitions")
    return document["$defs"][ref.removeprefix("#/$defs/")]


def read(document: Mapping[str, Any]) -> StepRules:
    """The StepRules of a record/assembly schema document's assembly_operation definition."""
    operation = document["$defs"]["assembly_operation"]
    rules: dict[str, dict[str, Any]] = {}
    gated: dict[str, frozenset[str]] = {}
    for rule in operation.get("allOf", ()):
        condition, then = rule.get("if", {}), rule.get("then", {})
        kinds = _kinds(condition)
        if kinds:
            _kind_rule(rules, kinds, then)
        else:
            _gate(gated, condition, then)
    pattern = _resolved(document, operation["properties"][_field("sub_build")]).get("pattern")
    if not isinstance(pattern, str):
        raise StepSchemaError("assembly_operation's sub_build has no pattern")
    return StepRules(
        required=types.MappingProxyType({kind: tuple(mine["required"]) for kind, mine in rules.items()}),
        only=types.MappingProxyType({kind: mine["only"] for kind, mine in rules.items() if "only" in mine}),
        forbids=types.MappingProxyType({kind: tuple(mine["forbids"]) for kind, mine in rules.items()}),
        gated=types.MappingProxyType(gated),
        sub_build_pattern=pattern,
    )


RULES = read(schema(documents.ASSEMBLY.contract))
