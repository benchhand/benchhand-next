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

from benchhand_contracts.validation import ContractValidator
from referencing import Registry, Resource
from referencing._core import Resolver
from referencing.exceptions import Unresolvable
from referencing.jsonschema import specification_with

from benchhand_core.record.finding import pointer

BUNDLE_DIALECT: str = ContractValidator.META_SCHEMA["$id"].rstrip("#")
"""The one JSON Schema dialect a bundled tool schema may declare: the runtime validator's
(``ContractValidator``), and the one this module and the validation step resolve references in."""
BUNDLE_SPECIFICATION = specification_with(BUNDLE_DIALECT)
REF_KEYWORDS = ("$ref", "$dynamicRef", "$recursiveRef")
METADATA_KEYWORDS = ("$schema", "$id", "$anchor", "$dynamicAnchor")
"""The keywords the resolver reads from every subschema it crawls to find an anchor, each as a string."""
ROOT = "/"
"""The pointer ``non_local_refs`` reports for the document's root."""


def declares_bundle_dialect(schema: dict[str, Any]) -> bool:
    """Whether ``schema`` declares no ``$schema``, or the bundle dialect. A bundle that declares another one
    would have its references resolved by that dialect's rules at validation, not the rules checked here."""
    dialect = schema.get("$schema", BUNDLE_DIALECT)
    return isinstance(dialect, str) and dialect.rstrip("#") == BUNDLE_DIALECT


def bundle_resource(schema: dict[str, Any]) -> Resource[Any]:
    """``schema`` as a resource of the bundle dialect, whatever its ``$schema`` says: the startup check and the
    validation step both build their resolver from this, so the two resolve each reference alike."""
    return BUNDLE_SPECIFICATION.create_resource(schema)


def malformed_metadata(schema: dict[str, Any]) -> list[str]:
    """The JSON Pointer of each subschema the resolver crawls to find an anchor whose ``$schema``, ``$id``,
    ``$anchor`` or ``$dynamicAnchor`` isn't a string. The resolver raises on such a value rather than refusing it,
    so this is checked before any reference is resolved. The root's own ``$schema`` is the caller's check."""
    return sorted({place for node, place in _crawled(schema) if _malformed(node, root=node is schema)})


def _malformed(node: dict[str, Any], *, root: bool) -> bool:
    keywords = METADATA_KEYWORDS[1:] if root else METADATA_KEYWORDS
    return any(not isinstance(node.get(key, ""), str) for key in keywords)


def _crawl_unsafe(schema: dict[str, Any]) -> list[str]:
    """The pointer of each subschema the anchor crawl would raise on or read by another dialect's rules."""
    return sorted(
        {
            place
            for node, place in _crawled(schema)
            if _malformed(node, root=node is schema)
            or (node is not schema and not declares_bundle_dialect(node))
        }
    )


def _crawled(schema: dict[str, Any]) -> Iterable[tuple[dict[str, Any], str]]:
    """Each object subschema the resolver crawls from the root to find an anchor, with its pointer. A subschema
    in another dialect, or with a malformed ``$schema``, is yielded but not descended into."""
    places = _places(schema)
    pending: list[dict[str, Any]] = [schema]
    seen: set[int] = set()
    while pending:
        node = pending.pop()
        if id(node) in seen:
            continue
        seen.add(id(node))
        yield node, places.get(id(node), ROOT)
        if node is not schema and not declares_bundle_dialect(node):
            continue
        try:
            children = list(BUNDLE_SPECIFICATION.subresources_of(node))
        except (AttributeError, TypeError):  # a subschema map or list that isn't one
            continue
        pending.extend(child for child in children if isinstance(child, dict))


def non_local_refs(schema: object) -> list[str]:
    """The JSON Pointer of each schema in ``schema`` that a validator can reach and that holds a reference
    leaving the document, a local reference to nothing or to no schema, a nested ``$id`` (which would change what
    a local reference below it means), a nested ``$schema`` naming another dialect, or a subschema keyword whose
    value isn't a schema. ``ROOT`` names the root, and stands for the whole document when it isn't an object with
    a string ``$id`` or none. The root's own ``$schema`` is the caller's check (``declares_bundle_dialect``)."""
    if not isinstance(schema, dict) or not isinstance(schema.get("$id", ""), str):
        return [ROOT]
    unsafe = _crawl_unsafe(schema)
    if unsafe:
        return unsafe
    resolver = Registry().resolver_with_root(bundle_resource(schema))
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
    sound = not (nested and ("$id" in node or not declares_bundle_dialect(node)))
    try:
        children = list(BUNDLE_SPECIFICATION.subresources_of(node))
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
