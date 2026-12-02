# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Whether a bundled tool schema is self-contained (spec 011, FR-070; research R19; CWE-345).

A bundle must hold no reference that leaves it, so validating against it never reaches past the installed
package. This walks what a JSON Schema 2020-12 validator can evaluate as a schema: the root, every subschema
keyword below a schema it evaluates, and the target of every ``$ref``, ``$dynamicRef`` or ``$recursiveRef``,
found with the ``referencing`` resolver the validator itself uses. A local pointer into an annotation or a data
keyword is followed too, because the validator evaluates whatever it points at. Data and annotations that no
reference reaches are never read as schemas."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from referencing import Registry
from referencing._core import Resolver
from referencing.exceptions import Unresolvable
from referencing.jsonschema import DRAFT202012

from benchhand_core.record.finding import pointer

REF_KEYWORDS = ("$ref", "$dynamicRef", "$recursiveRef")
ROOT = "/"
"""The pointer ``non_local_refs`` reports for the document's root."""


def non_local_refs(schema: object) -> list[str]:
    """The JSON Pointer of each schema in ``schema`` that a validator can reach and that holds a reference
    leaving the document, a local reference to nothing or to no schema, a nested ``$id`` (which would change what
    a local reference below it means), or a subschema keyword whose value isn't a schema. ``ROOT`` names the root,
    and stands for the whole document when it isn't an object with a string ``$id`` or none."""
    if not isinstance(schema, dict) or not isinstance(schema.get("$id", ""), str):
        return [ROOT]
    root = DRAFT202012.create_resource(schema)
    resolver = Registry().resolver_with_root(root)
    places = _places(schema)
    found: set[str] = set()
    pending: list[Any] = [schema]
    seen: set[int] = set()
    while pending:
        node = pending.pop()
        if id(node) in seen:
            continue
        seen.add(id(node))
        reached, sound = _reached(node, resolver, nested=node is not schema)
        if not sound:
            found.add(places.get(id(node), ROOT))
        pending.extend(reached)
    return sorted(found)


def _reached(node: dict[str, Any], resolver: Resolver[Any], *, nested: bool) -> tuple[list[Any], bool]:
    """The object schemas the validator can evaluate next from ``node``, and whether ``node`` is sound."""
    sound = not (nested and "$id" in node)
    try:
        children = list(DRAFT202012.subresources_of(node))
    except (AttributeError, TypeError):  # a subschema map or list that isn't one
        children, sound = [], False
    for key in REF_KEYWORDS:
        if key in node:
            target = _target(node[key], resolver)
            sound = sound and target is not None
            children.extend(target or ())
    sound = sound and all(isinstance(child, dict | bool) for child in children)
    return [child for child in children if isinstance(child, dict)], sound


def _target(ref: object, resolver: Resolver[Any]) -> tuple[Any] | None:
    """What the local reference ``ref`` resolves to, or ``None`` when it leaves the document or reaches nothing."""
    if not isinstance(ref, str) or not ref.startswith("#"):
        return None
    try:
        return (resolver.lookup(ref).contents,)
    except (
        Unresolvable,
        LookupError,
        TypeError,
        ValueError,
    ):  # a non-numeric index into an array is a ValueError
        return None


def _places(schema: dict[str, Any]) -> dict[int, str]:
    """The JSON Pointer of every object in ``schema``, by its identity: an object held at two places, which a
    document parsed from JSON never has, is named at one of them."""
    places: dict[int, str] = {}
    pending: list[tuple[Any, tuple[str | int, ...]]] = [(schema, ())]
    while pending:
        node, parts = pending.pop()
        if isinstance(node, dict):
            places.setdefault(id(node), pointer(*parts) or ROOT)
        pending.extend((child, (*parts, key)) for key, child in _items(node))
    return places


def _items(node: object) -> Iterable[tuple[str | int, object]]:
    if isinstance(node, dict):
        return node.items()
    if isinstance(node, list):
        return enumerate(node)
    return ()
