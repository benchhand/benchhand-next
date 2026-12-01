# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The standalone CEL expressions of a flow file, found from its contract (spec 001, research R4).

Every node that the flow contract types as `Common.Cel.CelExpression` or `CelExpressions` is a standalone
expression, found by following the schema's `$ref`s alongside the document, as docs/contract/versioning.md says
the interpreter finds them. A slot a later contract version adds is found the same way. The walk reads the raw
document, so it finds the expressions of a file that breaks its contract elsewhere too.
"""

from __future__ import annotations

import functools
from dataclasses import dataclass
from typing import Any
from urllib.parse import urldefrag, urljoin

from benchhand_contracts import schema_at

from benchhand_core.record.finding import pointer as json_pointer

_CEL_SCHEMA = "https://benchhand.github.io/benchhand/contracts/common/cel.schema.json"
CEL_EXPRESSION = f"{_CEL_SCHEMA}#/$defs/CelExpression"
CEL_EXPRESSIONS = f"{_CEL_SCHEMA}#/$defs/CelExpressions"


@dataclass(frozen=True)
class FoundExpression:
    """A standalone expression: its JSON pointer in the document and its text."""

    pointer: str
    text: str


@dataclass(frozen=True)
class _Visit:
    schema: Any
    base: str
    """The `$id` of the schema document the node is in, which its relative `$ref`s resolve against."""
    instance: Any
    pointer: str


@functools.cache
def _schema(uri: str) -> Any:
    # schema_at copies; the walk only reads, so one copy per uri serves every load.
    return schema_at(uri)


def _resolved(visit: _Visit, reference: str) -> _Visit:
    target = urljoin(visit.base, reference)
    return _Visit(_schema(target), urldefrag(target).url, visit.instance, visit.pointer)


def _discriminated(branch: _Visit) -> bool:
    # A union branch fits when every const property it names has that value in the instance.
    properties = branch.schema.get("properties", {}) if isinstance(branch.schema, dict) else {}
    if not isinstance(branch.instance, dict):
        return True
    return all(
        "const" not in rule or branch.instance.get(name, rule["const"]) == rule["const"]
        for name, rule in properties.items()
        if isinstance(rule, dict)
    )


def _cel(visit: _Visit, target: str) -> list[FoundExpression]:
    if target == CEL_EXPRESSION:
        texts = [(visit.pointer, visit.instance)]
    else:
        items = visit.instance if isinstance(visit.instance, list) else []
        texts = [(visit.pointer + json_pointer(index), item) for index, item in enumerate(items)]
    return [FoundExpression(at, text) for at, text in texts if isinstance(text, str)]


def _union(visit: _Visit) -> list[_Visit]:
    schema = visit.schema
    branches = [*schema.get("oneOf", []), *schema.get("anyOf", [])]
    resolved = [
        _resolved(visit, branch["$ref"])
        if "$ref" in branch
        else _Visit(branch, visit.base, visit.instance, visit.pointer)
        for branch in branches
    ]
    parts = [_Visit(part, visit.base, visit.instance, visit.pointer) for part in schema.get("allOf", [])]
    return [branch for branch in resolved if _discriminated(branch)] + parts


def _members(visit: _Visit) -> list[_Visit]:
    schema, instance = visit.schema, visit.instance
    children: list[_Visit] = []
    if isinstance(instance, dict):
        properties = schema.get("properties", {})
        extra = schema.get("additionalProperties")
        for key, value in instance.items():
            rule = properties.get(key, extra)
            if isinstance(rule, dict):
                children.append(_Visit(rule, visit.base, value, visit.pointer + json_pointer(key)))
    elif isinstance(instance, list) and isinstance(schema.get("items"), dict):
        children.extend(
            _Visit(schema["items"], visit.base, item, visit.pointer + json_pointer(index))
            for index, item in enumerate(instance)
        )
    return children


def standalone_expressions(schema_id: str, document: Any) -> list[FoundExpression]:
    """Every standalone expression in `document`, read against the contract at `schema_id`, in pointer order."""
    found: dict[str, FoundExpression] = {}
    pending = [_Visit(_schema(schema_id), schema_id, document, "")]
    while pending:
        visit = pending.pop()
        if not isinstance(visit.schema, dict):
            continue
        reference = visit.schema.get("$ref")
        if isinstance(reference, str):
            target = urljoin(visit.base, reference)
            if target in (CEL_EXPRESSION, CEL_EXPRESSIONS):
                found.update((expression.pointer, expression) for expression in _cel(visit, target))
            else:
                pending.append(_resolved(visit, reference))
            continue
        pending.extend(_union(visit))
        pending.extend(_members(visit))
    return [found[at] for at in sorted(found)]
