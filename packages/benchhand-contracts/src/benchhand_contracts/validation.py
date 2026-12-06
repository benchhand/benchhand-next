# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Runtime validation against the packaged contracts (ADR-0017).

Schema ids are the ``$id`` of a contract, optionally with a JSON pointer fragment into it, e.g.
``https://benchhand.github.io/benchhand/contracts/provider/protocol.schema.json#/$defs/InitializeParams``.

The Python and the generated TypeScript (Ajv) validators agree: ``format`` is an annotation in both,
``pattern`` is an ECMAScript regular expression in both, NaN and Infinity are never valid numbers, and a string or
object key that holds a lone surrogate is never valid I-JSON.

A violation's ``public_pointer`` shows only the object keys that a schema which always applies declares, reached
from the root through named ``properties``. Every other key is masked as ``*``: a map's keys, every key below a
map key, and a key only an ``anyOf``/``oneOf`` branch declares. Array indices stay.
"""

from __future__ import annotations

import copy
import json
import math
from collections.abc import Callable, Collection, Iterable, Iterator
from dataclasses import dataclass
from functools import cache, lru_cache
from importlib.resources import files
from importlib.resources.abc import Traversable
from typing import Any

import attrs
import regress
from jsonschema import Draft202012Validator, validators
from jsonschema.exceptions import ValidationError, best_match
from referencing import Registry, Resource
from referencing._core import Resolver
from referencing.exceptions import NoSuchResource, Unresolvable
from referencing.jsonschema import DRAFT202012

SCHEMA_SUFFIX = ".schema.json"
I_JSON_RULE = "i-json"
"""The message of a violation for a string or key that holds a lone surrogate, which no schema keyword judges."""


class ContractViolation(ValueError):
    """An instance doesn't match its contract."""

    def __init__(
        self, schema_id: str, pointer: str, schema_path: str, message: str, missing: str | None = None
    ) -> None:
        super().__init__(f"{schema_id}: {pointer or '/'}: {message}")
        self.schema_id = schema_id
        self.pointer = pointer
        """JSON pointer (RFC 6901) to the offending value in the instance; ``""`` is the whole instance."""
        self.schema_path = schema_path
        """Where the failing keyword is, after following every ``$ref``: the ``$id`` of the schema that
        holds it and a JSON pointer, such as ``…/record/common.schema.json#/$defs/revision/pattern``.
        ``""`` for a NaN or Infinity, or a string or key that isn't I-JSON."""
        self.message = message
        """The validator's message. It may quote the instance, so a refusal that leaves the process uses
        ``public_pointer``, ``schema_path`` and ``missing`` instead."""
        self.missing = missing
        """For a ``required`` violation, the property the schema asks for and the instance lacks."""
        self.public_pointer = pointer
        """``pointer`` with every object key that the module's disclosure rule doesn't show, such as a key of a
        map or any key below one, written as ``*``. Array indices stay. ``violations`` sets it;
        a violation built elsewhere keeps ``pointer``."""


class UnknownSchemaError(LookupError):
    """No packaged contract has this schema id, or its fragment doesn't resolve."""


def validate(schema_id: str, instance: Any) -> None:
    """Raise :class:`ContractViolation` unless ``instance`` matches the schema at ``schema_id``."""
    found = violations(schema_id, instance)
    if found:
        raise found[0]


def schema_at(schema_id: str) -> Any:
    """A copy of the schema at ``schema_id``, a packaged contract's ``$id`` with an optional JSON pointer
    fragment, such as a violation's ``schema_path`` without its keyword. Raise :class:`UnknownSchemaError` if
    no packaged contract has it, or its fragment points at nothing or isn't a valid pointer."""
    return copy.deepcopy(_resolved(schema_id))


def root_schema_id(schema_id: str) -> str | None:
    """The ``$id`` of the packaged contract that ``schema_id`` names as a whole, or None when it names a part of
    one, such as ``…#/$defs/Name``. It resolves ``schema_id`` as the validator does, so every spelling the
    validator takes for a contract's root gives that contract's ``$id``: the ``$id`` itself, and, once the
    reference holds a ``#``, every form the URL parser folds when it splits the fragment off. Those are an empty
    fragment (a trailing ``#``), the scheme in any case, an empty query or empty parameters, leading spaces and C0
    controls, and a tab, line feed or carriage return anywhere. A caller that keys a table by a contract's ``$id``
    looks up this, never the reference as spelled (PR #213 review r2, P1). Raise :class:`UnknownSchemaError` as
    :func:`schema_at` does."""
    node = _resolved(schema_id)
    found = node.get("$id") if isinstance(node, dict) else None
    if not isinstance(found, str):
        return None
    try:
        root = _registry()[found].contents
    except NoSuchResource:
        return None
    return found if root is node else None


def _resolved(schema_id: str) -> Any:
    """The packaged schema at ``schema_id`` itself, not a copy, by the resolver the validator uses."""
    try:
        return _registry().resolver().lookup(schema_id).contents
    except (Unresolvable, ValueError) as error:  # A non-numeric index into an array is a ValueError.
        raise UnknownSchemaError(schema_id) from error


def violations(schema_id: str, instance: Any, *, registry: Registry | None = None) -> list[ContractViolation]:
    """Every way ``instance`` breaks the schema at ``schema_id``, the most relevant first; ``[]`` if none.

    A NaN or Infinity is the only violation reported, since the schema can't judge one. So is a string or an
    object key that holds a lone surrogate, whose rule is ``I_JSON_RULE``: I-JSON (RFC 7493) forbids one, RFC 8785
    can't write one, and no ECMAScript pattern the Rust engine also reads can refuse one. A list or object that
    holds itself, as a recursive YAML alias builds one, is refused with the same rule at the container that
    repeats its ancestor, since no JSON text can write it. So is an object with a key that isn't a string, at the
    object, and any other container, such as a tuple or a set, at that container.

    ``registry`` replaces the packaged contracts, for a caller that judges schemas it has just written, such as
    the contracts generator. Nothing is cached for it."""
    catalog = _default_catalog() if registry is None else _catalog_of(registry)
    validator = _validator(schema_id) if registry is None else _validator_in(registry, schema_id)
    boundary = _boundary_violation(schema_id, instance, catalog)
    if boundary is not None:
        return [boundary]
    errors = list(validator.iter_errors(instance))
    if not errors:
        return []
    first = _best_match(errors, catalog)
    rest = [_best_match([error], catalog) for error in errors]
    rest.sort(key=lambda error: _pointer(error.absolute_path))
    found: dict[tuple[str, str, str], ContractViolation] = {}
    for error in [first, *rest]:  # best_match of a oneOf error and of its own best branch can agree
        violation = _violation(schema_id, error, catalog)
        found.setdefault((violation.pointer, violation.schema_path, violation.message), violation)
    return list(found.values())


@dataclass(frozen=True)
class _Catalog:
    """The contracts a validation reads: a registry and the ``$id#pointer`` of each of its subschemas."""

    registry: Registry
    locations: Callable[[], dict[int, str]]


def _default_catalog() -> _Catalog:
    return _Catalog(_registry(), _schema_locations)


def _catalog_of(registry: Registry) -> _Catalog:
    return _Catalog(registry, cache(lambda: _index_registry(registry)))


def _best_match(errors: list[ValidationError], catalog: _Catalog) -> ValidationError:
    """``best_match``, except at a ``oneOf`` whose branches tie and that a ``const`` discriminator decides.

    ``best_match`` stops at a ``oneOf`` when two branches fail equally deep, which happens whenever the
    branches share a property, such as ``lock`` in each ``environment`` branch of provider/manifest. When the
    instance's tags pick exactly one branch (``_discriminated_branch``), the report descends into that branch
    instead."""
    best = best_match(errors)
    while best.validator == "oneOf":
        index = _discriminated_branch(best, catalog)
        if index is None:
            return best
        branch = [
            error
            for error in best.context
            if error.relative_schema_path and error.relative_schema_path[0] == index
        ]
        if not branch:
            return best
        best = best_match(branch)
    return best


def _discriminated_branch(error: ValidationError, catalog: _Catalog) -> int | None:
    """The index of the one ``oneOf`` branch that the instance's tags pick, or ``None``. A tag is a property
    that every branch pins with a ``const``, in the branch itself or behind its ``$ref``. Each tag the instance
    gives must equal its branch's ``const`` (JSON Schema equality, so ``1`` equals ``1.0``). Unless the tags
    leave exactly one branch, the report stays at the ``oneOf``."""
    branches = error.validator_value
    if not isinstance(branches, list) or not branches or not isinstance(error.instance, dict):
        return None
    resolver = _resolver_at(error.schema, catalog)
    pinned = [_pinned_properties(branch, resolver) for branch in branches]
    supplied = set(pinned[0]).intersection(*pinned[1:]) & error.instance.keys()
    if not supplied:
        return None
    candidates = set(range(len(branches)))
    for name in supplied:
        value = error.instance[name]
        candidates &= {index for index, consts in enumerate(pinned) if _json_equal(consts[name], value)}
    return candidates.pop() if len(candidates) == 1 else None


def _resolver_at(schema: Any, catalog: _Catalog) -> Resolver:
    """The resolver in scope at ``schema``, a subschema of a packaged contract, so a relative ``$ref`` in it
    resolves as the validator resolved it."""
    resolver = catalog.registry.resolver()
    location = catalog.locations().get(id(schema))
    return resolver if location is None else resolver.lookup(location).resolver


def _pinned_properties(branch: Any, resolver: Resolver) -> dict[str, Any]:
    """Each property that ``branch`` pins with a ``const`` -> its value, following ``branch``'s ``$ref``
    chain. A ``$ref`` already followed is not followed again, so a cycle ends."""
    consts: dict[str, Any] = {}
    seen: set[int] = set()
    nodes: list[_Node] = [(branch, resolver)]
    while nodes:
        schema, scope = nodes.pop()
        if not isinstance(schema, dict) or id(schema) in seen:
            continue
        seen.add(id(schema))
        properties = schema.get("properties")
        for name, subschema in properties.items() if isinstance(properties, dict) else ():
            if isinstance(subschema, dict) and "const" in subschema:
                consts.setdefault(name, subschema["const"])
        if isinstance(schema.get("$ref"), str):
            nodes.extend(_lookup(scope, schema["$ref"]))
    return consts


def _json_equal(one: Any, other: Any) -> bool:
    """JSON Schema equality: numbers by value, so ``1`` equals ``1.0``; a boolean is never a number."""
    if isinstance(one, bool) or isinstance(other, bool):
        return type(one) is type(other) and one == other
    if isinstance(one, int | float) and isinstance(other, int | float):
        return one == other
    if isinstance(one, list) and isinstance(other, list):
        return len(one) == len(other) and all(map(_json_equal, one, other))
    if isinstance(one, dict) and isinstance(other, dict):
        return one.keys() == other.keys() and all(
            _json_equal(value, other[key]) for key, value in one.items()
        )
    return type(one) is type(other) and one == other


# STUB(bhn-05iz): spec 009's limit registry gives the value.
PATTERN_CACHE_SIZE = 256
"""How many compiled patterns stay cached across calls. The packaged contracts hold under a hundred, and an
explicit registry's patterns can't pile up past the bound."""


@lru_cache(maxsize=PATTERN_CACHE_SIZE)
def _ecmascript_regex(pattern: str) -> regress.Regex:
    # Ajv compiles patterns with the "u" flag.
    return regress.Regex(pattern, "u")


def _pattern(
    validator: Any, pattern: str, instance: Any, _schema: dict[str, Any]
) -> Iterator[ValidationError]:
    # Python's re lets ``$`` match before a trailing newline, so "kernel\n" would match ^[a-z]+$.
    if validator.is_type(instance, "string") and _ecmascript_regex(pattern).find(instance) is None:
        yield ValidationError(f"{instance!r} does not match {pattern!r}")


def _pattern_properties(
    validator: Any, patterns: dict[str, Any], instance: Any, _schema: dict[str, Any]
) -> Iterator[ValidationError]:
    if not validator.is_type(instance, "object"):
        return
    for pattern, subschema in patterns.items():
        for name, value in instance.items():
            if _ecmascript_regex(pattern).find(name) is not None:
                yield from validator.descend(value, subschema, path=name, schema_path=pattern)


ContractValidator = validators.extend(
    Draft202012Validator, {"pattern": _pattern, "patternProperties": _pattern_properties}
)
"""JSON Schema 2020-12 with ECMAScript regular expressions, as the TypeScript validators use."""


def _evolve_keeping_the_class(self: Any, **changes: Any) -> Any:
    """``evolve`` without the switch to the class that a subschema's ``$schema`` names. jsonschema picks the
    class again at each subschema it descends into, so past a ``$ref`` to a contract's root, whose ``$schema``
    is 2020-12, the stock validator would match patterns with Python's ``re`` and accept a final newline that
    Ajv refuses. Every packaged contract is 2020-12, so the class stays."""
    changes.setdefault("schema", self.schema)
    for field in attrs.fields(type(self)):
        if field.init and field.alias not in changes:
            changes[field.alias] = getattr(self, field.name)
    return type(self)(**changes)


ContractValidator.evolve = _evolve_keeping_the_class


@cache
def _validator(schema_id: str) -> Any:
    return _validator_in(_registry(), schema_id)


def _validator_in(registry: Registry, schema_id: str) -> Any:
    try:
        registry.resolver().lookup(schema_id)
    except Unresolvable as error:
        raise UnknownSchemaError(schema_id) from error
    return ContractValidator({"$ref": schema_id}, registry=registry)


def _children(visit: _Visit) -> Iterable[tuple[str | int, Any]]:
    """The edges out of ``visit``'s value: an object's keys, a list's indices, none for a scalar. Raise
    :class:`_NotJson` at a mapping with a key that isn't a string, such as YAML's ``null`` or ``1``, and at any
    other container, such as the tuples YAML's ``!!omap`` and ``!!pairs`` build, a set, or the bytes ``!!binary``
    builds, since none is JSON and a container could hide an edge back to an ancestor."""
    value = visit.value
    if isinstance(value, dict):
        if not all(isinstance(key, str) for key in value):
            raise _NotJson(visit.path())
        return value.items()
    if isinstance(value, list):
        return enumerate(value)
    if isinstance(value, Collection) and not isinstance(value, str):
        raise _NotJson(visit.path())
    return ()


@dataclass(frozen=True)
class _Visit:
    """A value met on a walk, with the key it is under and the visit of its parent, so a path is built only
    for the value found: a path per value would cost quadratic time in a deep instance."""

    value: Any
    key: str | int = ""
    """The key or index the value is under; the root's, which is under none, is never read."""
    parent: _Visit | None = None

    def path(self) -> tuple[str | int, ...]:
        parts: list[str | int] = []
        visit = self
        while visit.parent is not None:
            parts.append(visit.key)
            visit = visit.parent
        return tuple(reversed(parts))


class _NotJson(Exception):
    """A container no JSON text can write: a list or object inside itself, as a recursive YAML alias builds
    one, an object with a key that isn't a string, or a container that is neither a list nor an object. None of
    them is I-JSON."""

    def __init__(self, parts: tuple[str | int, ...]) -> None:
        super().__init__()
        self.parts = parts
        """The path to the container: the one that repeats one of its ancestors, or the one that isn't JSON.
        It never holds the key that isn't a string."""


def _first(value: Any, found: Callable[[_Visit], bool]) -> tuple[str | int, ...] | None:
    """The path to the first value, in document order, for whose visit ``found`` is true. The walk keeps its
    own stack, so an instance of any depth can't exhaust Python's. It keeps the identity of each container on
    the current path and raises :class:`_NotJson` at one that holds itself, so a cyclic instance ends the walk,
    and at a container that isn't JSON (``_children``). A container met twice on different paths, such as a
    YAML alias used twice, is walked twice."""
    open_containers: set[int] = set()
    stack: list[tuple[_Visit, bool]] = [(_Visit(value), False)]
    while stack:
        visit, leaving = stack.pop()
        if leaving:
            open_containers.remove(id(visit.value))
            continue
        if found(visit):
            return visit.path()
        children = list(_children(visit))
        if not children:
            continue
        if id(visit.value) in open_containers:
            raise _NotJson(visit.path())
        open_containers.add(id(visit.value))
        stack.append((visit, True))
        stack.extend((_Visit(child, key, visit), False) for key, child in reversed(children))
    return None


def _non_finite_number(value: Any) -> tuple[str | int, ...] | None:
    """The path to the first NaN or infinity in ``value``: Python's json accepts them, JSON doesn't."""
    return _first(value, lambda visit: isinstance(visit.value, float) and not math.isfinite(visit.value))


def _is_unicode(text: str) -> bool:
    """``text`` holds no surrogate code point: strict UTF-8 refuses one, as I-JSON does."""
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _holds_surrogate(visit: _Visit) -> bool:
    if isinstance(visit.key, str) and not _is_unicode(visit.key):
        return True
    return isinstance(visit.value, str) and not _is_unicode(visit.value)


def _lone_surrogate(value: Any) -> tuple[str | int, ...] | None:
    """The path to the first string in ``value`` that holds a surrogate, or to the value under a key that does.
    Python's json reads ``"\\ud800"`` into one, and regress, the pattern engine, can't take it."""
    return _first(value, _holds_surrogate)


def _with_public_pointer(
    violation: ContractViolation, parts: Iterable[str | int], catalog: _Catalog
) -> ContractViolation:
    violation.public_pointer = redacted_pointer(violation.schema_id, parts, registry=catalog.registry)
    return violation


def _boundary_violation(schema_id: str, instance: Any, catalog: _Catalog) -> ContractViolation | None:
    """The one violation of a value no schema keyword judges, which the schema must never see: a NaN or
    Infinity, a string or key that holds a lone surrogate, or a container that isn't JSON."""
    try:
        parts = _non_finite_number(instance)
        if parts is not None:
            message = "NaN and Infinity are not JSON numbers"
            violation = ContractViolation(schema_id, _pointer(parts), "", message)
            return _with_public_pointer(violation, parts, catalog)
        parts = _lone_surrogate(instance)
    except _NotJson as refused:
        parts = refused.parts
    if parts is None:
        return None
    violation = ContractViolation(schema_id, _pointer(parts), "", I_JSON_RULE)
    return _with_public_pointer(violation, parts, catalog)


_Node = tuple[Any, Resolver]
_UNION = ("anyOf", "oneOf")

# The label pydantic writes into a location for the branch of a union it tried: a class name such as
# BenchhandAuditEntryProvisional1, or a core-schema name such as str or function-after[check(), str].
_PYDANTIC_UNION_LABEL = regress.Regex(r"^[A-Za-z_][A-Za-z0-9_-]*(\[.*\])?$", "u")


def redacted_pointer(
    schema_id: str,
    parts: Iterable[str | int],
    *,
    registry: Registry | None = None,
    union_labels: bool = False,
) -> str:
    """The JSON pointer of ``parts`` in an instance of the schema at ``schema_id``, with every object key written
    as ``*`` unless a subschema that always applies at that depth names it under ``properties``: one reached
    from the root through named ``properties``, array items, ``$ref`` and ``allOf`` alone, never through an
    ``anyOf``/``oneOf`` branch or ``then``/``else``. The value schema of a map (``additionalProperties`` and
    ``patternProperties``) counts as one that always applies below the map key, so a key it declares under
    ``properties``, directly or through ``$ref``/``allOf``, prints (``/*/marker``). A map's own keys are
    masked, and so is every key the value schema doesn't declare (owner decision A, bhn-mol-fvtx.3, over the
    fail-closed ruling on #121).
    It is an allow-list: a key only a branch names is masked, whatever the other branches take, since which
    branch applies is unknown. Each ``$ref`` resolves in the scope of the schema that holds it, entering every
    embedded ``$id`` on the way as the validator does; a key below a ``$ref`` that doesn't resolve, or below an
    ``$id`` that is no string or isn't a valid URI, is masked (fail closed). Below a key no schema takes, every key is masked, since
    the schema says nothing there. The one exception, only when ``union_labels`` says ``parts`` is a pydantic
    location, is the label pydantic writes for a union's branch, which is not in the instance: it is masked,
    and past it the walk stays at the union. An instance path holds no such label, so by default every
    unmatched key clears the walk. Array indices stay. ``registry`` replaces the packaged contracts."""
    nodes = _lookup((_registry() if registry is None else registry).resolver(), schema_id)
    fixed = nodes
    shown: list[str | int] = []
    for part in parts:
        leaves = _leaves(nodes)
        always = _leaves(fixed, conjunctive=True)
        if isinstance(part, int):
            shown.append(part)
            nodes, fixed = _items_at(leaves, part), _items_at(always, part)
            continue
        named, mapped, below = _key_in(leaves, part)
        declared = any(part in schema.get("properties", {}) for schema, _ in always)
        shown.append(part if declared else "*")
        if named or mapped:
            nodes, fixed = below, _key_in(always, part)[2]
        elif not (union_labels and _is_union_label(leaves, part)):
            nodes, fixed = [], []
    return _pointer(shown)


def _enter(resolver: Resolver, segments: tuple[str | int, ...], child: Any) -> list[_Node]:
    """``child``, reached through ``segments`` from a schema in ``resolver``'s scope, with the resolver of its
    own scope: referencing enters ``child``'s ``$id`` where ``segments`` make it a subresource, so a relative
    ``$ref`` in ``child`` resolves as the validator resolves it. ``[]`` when that scope is unknown, an ``$id``
    that is no string or isn't a valid URI, so nothing below ``child`` is trusted."""
    if not isinstance(child, dict):
        return [(child, resolver)]
    if "$id" in child and not isinstance(child["$id"], str):
        return []
    subresource = DRAFT202012.create_resource(child)
    try:
        scope = DRAFT202012.maybe_in_subresource(
            segments=segments, resolver=resolver, subresource=subresource
        )
    except ValueError:  # urllib refuses a malformed $id, such as one with an unclosed IPv6 bracket.
        return []
    return [(child, scope)]


def _subschemas(schema: dict[str, Any], resolver: Resolver, keywords: tuple[str, ...]) -> list[_Node]:
    """The subschemas ``schema`` holds under ``keywords``, each a list such as ``allOf``, in their own scope."""
    return [
        node
        for keyword in keywords
        for index, branch in enumerate(schema.get(keyword, []))
        for node in _enter(resolver, (keyword, index), branch)
    ]


def _is_union_label(leaves: list[_Node], part: str) -> bool:
    """Whether ``part``, which no schema at ``leaves`` takes as a key, is the label pydantic gives a branch of a
    union there: the union is in ``leaves``, and ``part`` has a label's form or is a branch's tag value."""
    branches = [branch for schema, resolver in leaves for branch in _subschemas(schema, resolver, _UNION)]
    if not branches:
        return False
    if _PYDANTIC_UNION_LABEL.find(part) is not None:
        return True
    return any(part in _pinned_properties(branch, resolver).values() for branch, resolver in branches)


def _lookup(resolver: Resolver, ref: str) -> list[_Node]:
    try:
        resolved = resolver.lookup(ref)
    # A non-numeric index into an array, or a malformed $id on the way, is a ValueError; a pointer through a
    # scalar, or through a schema whose $id is no string, is an AttributeError in referencing.
    except (Unresolvable, ValueError, AttributeError):
        return []
    return [(resolved.contents, resolved.resolver)]


def _leaves(nodes: list[_Node], *, conjunctive: bool = False) -> list[_Node]:
    """Every subschema that applies at the same place as ``nodes``, through references and combinators, each in
    its own scope. ``conjunctive`` keeps only those that apply together: ``$ref`` and ``allOf``, not
    alternatives."""
    found: list[_Node] = []
    seen: set[int] = set()
    stack = list(nodes)
    while stack:
        schema, resolver = stack.pop()
        if not isinstance(schema, dict) or id(schema) in seen:
            continue
        seen.add(id(schema))
        found.append((schema, resolver))
        if isinstance(schema.get("$ref"), str):
            stack.extend(_lookup(resolver, schema["$ref"]))
        stack.extend(_subschemas(schema, resolver, ("allOf",)))
        if conjunctive:
            continue
        stack.extend(_subschemas(schema, resolver, _UNION))
        for keyword in ("then", "else"):
            stack.extend(_enter(resolver, (keyword,), schema[keyword]) if keyword in schema else [])
    return found


def _key_in(leaves: list[_Node], key: str) -> tuple[bool, bool, list[_Node]]:
    """Whether a leaf names ``key`` under ``properties``, whether one takes it as an instance-defined key, and
    the subschemas below it, each in its own scope. Neither decides whether ``key`` is shown, only where the
    walk goes on."""
    named = mapped = False
    below: list[_Node] = []
    for schema, resolver in leaves:
        properties = schema.get("properties", {})
        is_named = key in properties
        taken = _map_value_schemas(schema, key, named=is_named)
        if is_named:
            named = True
            below.extend(_enter(resolver, ("properties", key), properties[key]))
        elif taken is not None:
            mapped = True
        for segments, subschema in taken or []:
            below.extend(_enter(resolver, segments, subschema))
    return named, mapped, below


def _map_value_schemas(
    schema: dict[str, Any], key: str, *, named: bool
) -> list[tuple[tuple[str, ...], Any]] | None:
    """The subschemas ``key`` meets in ``schema`` besides its own ``properties`` entry, each with the keywords
    that reach it, or None when ``schema`` takes no such key. Every matching ``patternProperties`` schema
    applies, named or not; ``additionalProperties`` only when neither a property nor a pattern takes ``key``."""
    matched = [
        (("patternProperties", pattern), subschema)
        for pattern, subschema in schema.get("patternProperties", {}).items()
        if _ecmascript_regex(pattern).find(key) is not None
    ]
    additional = schema.get("additionalProperties")
    if matched or named:
        return matched or None
    if additional is False:
        return None
    if additional is not None:
        return [(("additionalProperties",), additional)]
    # An object schema without additionalProperties is open: any other key comes from the instance.
    return [] if schema.get("type") == "object" or "properties" in schema else None


def _items_at(leaves: list[_Node], index: int) -> list[_Node]:
    below: list[_Node] = []
    for schema, resolver in leaves:
        prefix = schema.get("prefixItems", [])
        if index < len(prefix):
            below.extend(_enter(resolver, ("prefixItems", index), prefix[index]))
        elif "items" in schema:
            below.extend(_enter(resolver, ("items",), schema["items"]))
    return below


@cache
def _registry() -> Registry:
    root = files("benchhand_contracts") / "schemas"
    resources = []
    for path in _schema_files(root):
        contents = json.loads(path.read_text(encoding="utf-8"))
        resources.append((contents["$id"], Resource.from_contents(contents)))
    return Registry().with_resources(resources)


def _schema_files(directory: Traversable) -> Iterable[Traversable]:
    for entry in directory.iterdir():
        if entry.is_dir():
            yield from _schema_files(entry)
        elif entry.name.endswith(SCHEMA_SUFFIX):
            yield entry


def _violation(schema_id: str, error: ValidationError, catalog: _Catalog) -> ContractViolation:
    violation = ContractViolation(
        schema_id=schema_id,
        pointer=_pointer(error.absolute_path),
        schema_path=_keyword_location(error, catalog),
        message=error.message,
        missing=_missing_property(error),
    )
    return _with_public_pointer(violation, error.absolute_path, catalog)


def _missing_property(error: ValidationError) -> str | None:
    # jsonschema yields one required error per absent property, and names it only in the message.
    required = error.validator_value
    if (
        error.validator != "required"
        or not isinstance(error.instance, dict)
        or not isinstance(required, list)
    ):
        return None
    absent = [name for name in required if name not in error.instance]
    return next((name for name in absent if error.message.startswith(f"{name!r} ")), None)


def _keyword_location(error: ValidationError, catalog: _Catalog) -> str:
    """The ``$id`` and JSON pointer of the failing keyword. jsonschema leaves ``$ref`` out of an error's
    schema path, so the subschema that failed is found by identity among the loaded contracts."""
    location = catalog.locations().get(id(error.schema))
    if location is None or not isinstance(error.validator, str):
        return ""
    return location + _pointer([error.validator])


@cache
def _schema_locations() -> dict[int, str]:
    """``id()`` of every subschema of the packaged contracts -> its ``$id#pointer``."""
    return _index_registry(_registry())


def _index_registry(registry: Registry) -> dict[int, str]:
    locations: dict[int, str] = {}
    for uri in registry:
        _index_schema(registry.contents(uri), f"{uri}#", locations)
    return locations


def _index_schema(node: Any, location: str, locations: dict[int, str]) -> None:
    if isinstance(node, dict):
        locations[id(node)] = location
        children: Iterable[tuple[str | int, Any]] = node.items()
    elif isinstance(node, list):
        children = enumerate(node)
    else:
        return
    for key, child in children:
        _index_schema(child, location + _pointer([key]), locations)


def _pointer(parts: Iterable[str | int]) -> str:
    return "".join("/" + str(part).replace("~", "~0").replace("/", "~1") for part in parts)
