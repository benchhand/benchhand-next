# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""A scope declaration checked against the scope's loaded profile, before ``CelHost.eval`` validates an
activation by it (spec 002, FR-027).

The caller gives ``CelHost`` each scope's ``Cel.Scope.ScopeDeclaration``. The profile is the verified packaged
artifact, so the declaration is used only when it describes the scope the profile was generated from:

- it declares the profile's variables, by name;
- each message-typed variable's schema node gives, by the generator's naming rule, the message the profile types
  the variable as, and that message's fields are the node's properties less the variable's top-level omissions;
- each primitive-typed variable's schema node has the JSON type of the variable's CEL type.

The schema node is the one ``pointer`` names in the published schema ``schema``, through a chain of nodes that
hold only a ``$ref``. Any other shape is refused rather than guessed: a pointer through ``oneOf``, ``anyOf`` or
``allOf``, a ``$ref`` beside other keywords, a node that isn't a sealed object, and a combinator branch that carries
a shape. The profile records only each variable's type, not its schema node, so the fully sound check would put
the schema and pointer on ``Cel.Profile.VariableDeclaration``; this one mirrors the generator's naming instead,
and a drift test holds the two together over every scope of ``contracts/cel/scopes.yaml``.
"""

from __future__ import annotations

import posixpath
import re
from collections.abc import Iterator, Mapping
from typing import Any
from urllib.parse import urljoin

from benchhand_contracts.models.cel.profile_schema import PrimitiveType
from benchhand_contracts.models.cel.scope_schema import ScopeDeclaration, ScopeVariable
from benchhand_contracts.validation import schema_at
from google.protobuf.descriptor import Descriptor

from benchhand_core.cel.findings import ACTIVATION_INVALID, eval_finding
from benchhand_core.cel.profile import EnvironmentProfile
from benchhand_core.record.finding import Finding

CONTRACTS_BASE = "https://benchhand.github.io/benchhand/contracts/"
SCHEMA_SUFFIX = ".schema.json"
PROTO_ROOT = "benchhand.contracts"

DECLARATION_MISMATCH = "the scope's declaration doesn't match its profile's variables, so it can't be used"

# STUB(bhn-ektj): mirrors contracts_gen.cel_scopes.MAX_WALK_DEPTH until spec 009's limit registry gives it.
MAX_SCHEMA_HOPS = 64
"""How many ``$ref`` hops, and how many nested combinators, the check follows before it refuses."""

_REF_ONLY_KEYS = frozenset({"$ref", "description", "title", "$comment"})
_SHAPE_KEYWORDS = frozenset(
    {"type", "properties", "patternProperties", "additionalProperties", "items", "prefixItems", "$ref"}
    | {"enum", "const"}
)
"""``contracts_gen.cel_scopes._SHAPE_KEYWORDS``: the keywords that give a node a shape."""
_COMBINATORS = ("oneOf", "anyOf", "allOf")
_JSON_TYPES = {
    PrimitiveType.int: "integer",
    PrimitiveType.double: "number",
    PrimitiveType.string: "string",
    PrimitiveType.bool: "boolean",
}
"""The JSON type of each CEL primitive the generator types a schema scalar as; any other primitive is refused."""


class _Unresolved(Exception):
    """A schema node the check can't stand behind."""


def declaration_refusals(
    manifest: EnvironmentProfile, messages: Mapping[str, Descriptor], declaration: ScopeDeclaration
) -> list[Finding]:
    """Every way ``declaration`` fails to describe the scope of ``manifest``, whose message-typed variables have
    the descriptors ``messages``; ``[]`` when it describes it. Each finding is ``cel.activation.invalid`` with a
    fixed message naming the variable."""
    scope = manifest.name
    declared = [variable.name for variable in declaration.variables]
    if declaration.name != scope or sorted(declared) != sorted(v.name for v in manifest.variables):
        return [eval_finding(ACTIVATION_INVALID, scope, DECLARATION_MISMATCH)]
    types = {variable.name: variable.type for variable in manifest.variables}
    found = []
    for variable in declaration.variables:
        omitted = {omit.path for omit in declaration.omit if omit.variable == variable.name}
        try:
            matches = _matches(variable, types[variable.name], messages, omitted)
        except _Unresolved:
            matches = False
        if not matches:
            message = (
                f"the schema node of variable {variable.name} isn't the one its profile types it by, "
                "so the scope's declaration can't be used"
            )
            found.append(eval_finding(ACTIVATION_INVALID, scope, message))
    return found


def _matches(
    variable: ScopeVariable,
    type_name: PrimitiveType | str,
    messages: Mapping[str, Descriptor],
    omitted: set[str],
) -> bool:
    schema_id, pointer, node = _schema_node(variable.schema_, variable.pointer)
    if _combinator_shape(node):
        return False
    if isinstance(type_name, PrimitiveType):
        expected = _JSON_TYPES.get(type_name)
        return expected is not None and node.get("type") == expected
    properties = node.get("properties")
    if node.get("additionalProperties") is not False or not isinstance(properties, dict):
        return False
    if "patternProperties" in node or _message_name(schema_id, pointer) != type_name:
        return False
    fields = {field.name for field in messages[variable.name].fields}
    return fields == set(properties) - omitted


def _schema_node(schema_id: str, pointer: str) -> tuple[str, str, dict[str, Any]]:
    """The node ``pointer`` names in ``schema_id``, through a chain of ``$ref``-only nodes, with the schema and
    pointer it is at. Raises ``_Unresolved`` for anything else."""
    for _ in range(MAX_SCHEMA_HOPS):
        if not schema_id.startswith(CONTRACTS_BASE) or not schema_id.endswith(SCHEMA_SUFFIX):
            raise _Unresolved
        if any(token in _COMBINATORS for token in _tokens(pointer)):
            raise _Unresolved
        node = _resolved(schema_id, pointer)
        if "$ref" not in node:
            return schema_id, pointer, node
        reference = node["$ref"]
        if not node.keys() <= _REF_ONLY_KEYS or not isinstance(reference, str):
            raise _Unresolved
        schema_id, _, pointer = urljoin(schema_id, reference).partition("#")
    raise _Unresolved


def _resolved(schema_id: str, pointer: str) -> dict[str, Any]:
    try:
        node = schema_at(f"{schema_id}#{pointer}" if pointer else schema_id)
    except Exception:  # any resolution failure of a caller's pointer refuses, with fixed text
        raise _Unresolved from None
    if not isinstance(node, dict):
        raise _Unresolved
    return node


def _combinator_shape(node: dict[str, Any]) -> bool:
    """Whether a ``oneOf``, ``anyOf`` or ``allOf`` branch of ``node``, at any depth, carries a shape. Too deep a
    nesting counts as one."""
    pending: list[tuple[Any, int]] = [
        (branch, 1) for key in _COMBINATORS for branch in _branches(node.get(key))
    ]
    while pending:
        branch, depth = pending.pop()
        if depth > MAX_SCHEMA_HOPS:
            return True
        if not isinstance(branch, dict):
            continue
        if _SHAPE_KEYWORDS & branch.keys():
            return True
        pending.extend((inner, depth + 1) for key in _COMBINATORS for inner in _branches(branch.get(key)))
    return False


def _branches(value: object) -> list[Any]:
    return value if isinstance(value, list) else []


# --- the generator's message naming ---------------------------------------------------------------------------


def _message_name(schema_id: str, pointer: str) -> str:
    """The full name of the message that types the object node at ``pointer`` in ``schema_id``. It mirrors
    ``contracts_gen.cel_scopes.message_name``, whose module docstring states the rule."""
    rel_path = schema_id.removeprefix(CONTRACTS_BASE)
    package = rel_path.removesuffix(SCHEMA_SUFFIX).replace("/", ".").replace("-", "_")
    tokens = _tokens(pointer)
    if len(tokens) >= 2 and tokens[0] == "$defs":
        name, rest = _pascal(tokens[1]), tokens[2:]
    else:
        name, rest = _pascal(posixpath.basename(rel_path).removesuffix(SCHEMA_SUFFIX)), tokens
    return f"{PROTO_ROOT}.{package}.{name}{''.join(_name_parts(rest))}"


def _name_parts(tokens: list[str]) -> Iterator[str]:
    position = 0
    while position < len(tokens):
        token = tokens[position]
        if token in ("properties", "$defs") and position + 1 < len(tokens):
            yield _pascal(tokens[position + 1])
            position += 2
        else:
            yield {"items": "Item", "additionalProperties": "Value"}.get(token, _pascal(token))
            position += 1


def _pascal(name: str) -> str:
    return "".join(part[:1].upper() + part[1:] for part in re.split(r"[_\-.]", name) if part)


def _tokens(pointer: str) -> list[str]:
    if not pointer:
        return []
    return [token.replace("~1", "/").replace("~0", "~") for token in pointer.split("/")[1:]]
