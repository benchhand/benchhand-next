# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The rule-scope file, ``contracts/cel/scopes.yaml``, and the structural walk of each scope it declares
(ADR-0020, "Structural scopes"; spec 002 FR-001, FR-003 to FR-005, FR-014 and FR-043).

``check_scope_file`` reads the file, the only place scopes are declared, in this order:

1. It validates the whole file against ``Cel.Scope.RuleScopeFile``, then checks that each scope name and each
   variable name within a scope appears once, which JSON Schema can't express. A failure is
   ``cel.scope.file_invalid``, and no scope is read.
2. It resolves each variable's ``schema`` and ``pointer`` and each omitted field's ``variable`` and ``path``.
   One that resolves to nothing is ``cel.scope.file_invalid``.
3. It walks every schema node a rule of the scope can reach and types it by ADR-0020's table, then checks
   each variable's declaration as its manifest will hold it (``check_declared_types``):

   ==============================================  ==================================
   JSON Schema                                     CEL
   ==============================================  ==================================
   required ``string``, ``integer``, ``number``,   ``string``, ``int``, ``double``, ``bool``
   ``boolean``
   optional scalar                                 the scalar (the field isn't required)
   scalar or ``null``                              ``wrapper(T)``, null when absent
   sealed object                                   a message
   ``additionalProperties: {schema}``              ``map(string, V)``
   array                                           ``list(T)``
   ``enum`` of strings                             ``string``; the values aren't checked
   ``enum`` or ``const`` without ``type``          the JSON type its values share
   ==============================================  ==================================

   A node with more than one shape is ``cel.scope.not_structural``, naming its schema location and the
   reason: a ``oneOf`` or ``anyOf`` whose branches carry shapes, an ``allOf`` (or a ``$ref`` beside shape
   keywords) that merges shapes, an untyped node, an object with properties that isn't sealed, a map of lists,
   a message, list or map or ``null``, and a field named with a CEL reserved word. proto3 has no field type for
   a list of lists, a list of maps or a map of maps, nor a field name that isn't an identifier, so those are
   refused as well. Validation-only keywords (``pattern``, bounds, ``if``/``then``/``else``, ``not``, a
   ``oneOf`` of ``required`` clauses and the like) carry no shape and are ignored. No node is typed ``dyn``.

Message naming, which the ``.proto`` writer and the manifests rely on: a message's name follows from the
schema node it types, so one node always has one name.

- The package is ``benchhand.contracts.`` and the schema's path below ``schemas/`` without
  ``.schema.json``, with ``/`` as ``.`` and ``-`` as ``_``: ``record/bom-row.schema.json`` gives
  ``benchhand.contracts.record.bom_row``.
- The name starts with the PascalCase ``$defs`` key for a node under ``/$defs/<key>``, and with the PascalCase
  file stem otherwise (``Part``, ``BomRow``). Each pointer segment below that adds a part: a property its
  PascalCase name, ``items`` ``Item`` and ``additionalProperties`` ``Value``. A ``oneOf``, ``anyOf`` or
  ``allOf`` branch adds nothing. So ``record/part.schema.json#/properties/intent`` is
  ``benchhand.contracts.record.part.PartIntent``.
- Two nodes that get one full name, such as the properties ``foo_bar`` and ``fooBar`` of one object, are
  refused with ``cel.scope.not_structural``, across the whole file.

Stated limit: an omitted field is removed from the message of the schema node that holds it, for the whole
scope. When a second variable of the scope reaches the same node, the field is missing from its message too,
so a rule that reads it there fails the check (fail-closed).

Every finding names ``contracts/cel/scopes.yaml``, a JSON pointer into it and, for a schema node, the node's
location in its published schema. No finding quotes a value of the scope file.
"""

from __future__ import annotations

import posixpath
import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Literal
from urllib.parse import unquote

import yaml
from benchhand_contracts.finding import Finding
from benchhand_contracts.models.common.finding_schema import Severity
from benchhand_contracts.validation import ContractValidator
from jsonschema.exceptions import ValidationError

from .examples import contract_registry
from .sources import CONTRACTS_DIR, PACKAGE_DIR, SCHEMA_SUFFIX, Contract

SCOPE_FILE_NAME = "cel/scopes.yaml"
"""The scope file's path below ``contracts/``."""
SCOPE_FILE = f"{CONTRACTS_DIR}/{SCOPE_FILE_NAME}"
SCOPE_SCHEMA_ID = "https://benchhand.github.io/benchhand/contracts/cel/scope.schema.json"
PROFILE_SCHEMA_ID = "https://benchhand.github.io/benchhand/contracts/cel/profile.schema.json"
PROTO_ROOT = "benchhand.contracts"
PROFILE_DIR = f"{PACKAGE_DIR}/cel"
"""Where each scope's manifest, ``<scope>.profile.json``, is written (spec 002 plan, Project Structure)."""

# STUB(bhn-ektj): spec 009's limit registry gives the value.
MAX_WALK_DEPTH = 64
"""How many schema nodes deep the walk follows one chain of fields and ``$ref``s before it refuses with
``cel.limit.exceeded``. A message is walked once, so a recursive contract stays well inside it."""

FILE_INVALID = "cel.scope.file_invalid"
NOT_STRUCTURAL = "cel.scope.not_structural"
LIMIT_EXCEEDED = "cel.limit.exceeded"
UNKNOWN_TYPE = "cel.profile.unknown_type"

_FILE_ACTION = (
    f"Correct {SCOPE_FILE} against Cel.Scope.RuleScopeFile (docs/contract/cel.md), then run `just contracts`."
)
_WALK_ACTION = (
    "List the field in the scope's omit entries, or make the contract structural (ADR-0020, "
    "Structural scopes), then run `just contracts`."
)
_TYPE_ACTION = (
    f"Point the variable at a scalar or a sealed object in {SCOPE_FILE}, then run `just contracts`; "
    "only the generator writes a manifest."
)

_SCALARS = {"string": "string", "integer": "int", "number": "double", "boolean": "bool"}
_SHAPE_KEYWORDS = frozenset(
    {"type", "properties", "patternProperties", "additionalProperties", "items", "prefixItems", "$ref"}
    | {"enum", "const"}
)
_UNIONS = ("oneOf", "anyOf")
_UNION_NAMES = {"oneOf": "a oneOf", "anyOf": "an anyOf"}
_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


# --- typed results -----------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Location:
    """A node of a published schema: its path below ``schemas/`` and a JSON pointer into it."""

    rel_path: str
    pointer: str

    def child(self, *tokens: str) -> Location:
        return Location(self.rel_path, self.pointer + "".join(f"/{_escape(token)}" for token in tokens))

    def __str__(self) -> str:
        return f"{self.rel_path}#{self.pointer}"


@dataclass(frozen=True)
class CelType:
    """The CEL type of a schema node. ``name`` is the scalar's CEL name or the message's full name;
    ``element`` is a list's item or a map's value type."""

    kind: Literal["scalar", "message", "list", "map"]
    name: str = ""
    element: CelType | None = None
    nullable: bool = False

    @property
    def cel_name(self) -> str:
        """The type as CEL writes it, such as ``int``, ``wrapper(string)`` or ``map(string, list(int))``."""
        if self.kind == "list" and self.element is not None:
            return f"list({self.element.cel_name})"
        if self.kind == "map" and self.element is not None:
            return f"map(string, {self.element.cel_name})"
        return f"wrapper({self.name})" if self.nullable else self.name


@dataclass(frozen=True)
class MessageField:
    name: str
    type: CelType
    required: bool


@dataclass(frozen=True)
class MessageType:
    """The message that types one sealed object node, without the fields its scope omits."""

    full_name: str
    source: Location
    fields: tuple[MessageField, ...]


@dataclass(frozen=True)
class TypedVariable:
    name: str
    type: CelType


@dataclass(frozen=True)
class TypedScope:
    """One structural scope: its variables' types and every message they reach, ordered by full name."""

    name: str
    variables: tuple[TypedVariable, ...]
    messages: tuple[MessageType, ...]

    def message_names(self) -> frozenset[str]:
        return frozenset(message.full_name for message in self.messages)


class ScopeFileRefused(Exception):
    """The scope file, or a scope it declares, is refused. ``findings`` holds every reason."""

    def __init__(self, findings: Sequence[Finding]) -> None:
        self.findings = tuple(findings)
        lines = [f"{f.code} {f.path}#{f.pointer or ''}: {f.message}" for f in self.findings]
        super().__init__(f"{SCOPE_FILE} is refused:\n" + "\n".join(f"  {line}" for line in lines))


# --- the entry point ---------------------------------------------------------------------------------------


def check_scope_file(path: Path, contracts: Sequence[Contract]) -> tuple[TypedScope, ...]:
    """Every scope of the scope file at ``path``, typed against the published schemas in ``contracts``.

    Raise ``ScopeFileRefused`` with every finding when the file fails its contract (then no scope is read),
    or when any scope doesn't resolve or isn't structural."""
    schemas = _Schemas(contracts)
    document = _read(path)
    invalid = _contract_findings(document, schemas) or _duplicate_names(document)
    if invalid:
        raise ScopeFileRefused(invalid)
    findings: list[Finding] = []
    typed: list[TypedScope] = []
    walks: list[_Walk] = []
    for index, scope in enumerate(document["scopes"]):
        walk, scope_findings = _type_scope(scope, index, schemas)
        findings += scope_findings
        if walk is not None:
            walks.append(walk)
            if not scope_findings:
                typed.append(walk.typed_scope(scope))
    findings += _name_collisions(walks)
    for scope in typed:
        manifest = f"{PROFILE_DIR}/{scope.name}.profile.json"
        findings += check_declared_types(scope, declared_variables(scope), contracts, manifest)
    if findings:
        raise ScopeFileRefused(findings)
    return tuple(typed)


def declared_variables(scope: TypedScope) -> list[dict[str, str]]:
    """The ``variables`` of ``scope``'s manifest: each name with its CEL type, a primitive or a message's full
    name. A variable whose node types as a list, a map or a nullable scalar gets that type's CEL name, which
    a manifest can't declare, so ``check_declared_types`` refuses it."""
    return [{"name": variable.name, "type": variable.type.cel_name} for variable in scope.variables]


def check_declared_types(
    scope: TypedScope,
    variables: Sequence[Mapping[str, Any]],
    contracts: Sequence[Contract],
    manifest_path: str,
) -> list[Finding]:
    """``cel.profile.unknown_type`` for each of a manifest's ``variables`` whose type is neither a CEL primitive
    nor a message of ``scope``. The profile schema checks only a message name's form (``Cel.Profile``)."""
    terms = _ProfileTerms(_Schemas(contracts))
    known = scope.message_names()
    findings = []
    for index, variable in enumerate(variables):
        declared = variable.get("type")
        if declared in terms.primitive_types or declared in known:
            continue
        findings.append(_unknown_type(index, variable, scope, terms, manifest_path))
    return findings


def _unknown_type(
    index: int, variable: Mapping[str, Any], scope: TypedScope, terms: _ProfileTerms, manifest_path: str
) -> Finding:
    name, declared = variable.get("name"), variable.get("type")
    who = f"variable {name}" if terms.is_variable_name(name) else f"the variable at /variables/{index}"
    what = f"type {declared}" if terms.is_message_name(declared) else "its type"
    return Finding(
        code=UNKNOWN_TYPE,
        severity=Severity.error,
        path=manifest_path,
        pointer=f"/variables/{index}/type",
        message=f"{who}: {what} is neither a CEL primitive nor a message of the {scope.name} descriptor set",
        action=_TYPE_ACTION,
    )


# --- the published schemas --------------------------------------------------------------------------------


_MISSING = object()


class _Schemas:
    """The published schemas by ``$id`` and by path, and node lookup with relative ``$ref``s."""

    def __init__(self, contracts: Sequence[Contract]) -> None:
        self.by_id = {contract.schema_id: contract for contract in contracts}
        self.by_path = {contract.rel_path: contract for contract in contracts}
        self.registry = contract_registry(list(contracts))

    def node(self, location: Location) -> Any:
        """The node at ``location``, or ``_MISSING``."""
        contract = self.by_path.get(location.rel_path)
        if contract is None:
            return _MISSING
        current: Any = contract.schema
        for token in _tokens(location.pointer):
            current = _step(current, token)
            if current is _MISSING:
                return _MISSING
        return current

    def resolve(self, ref: str, base: Location) -> Location:
        target, _, fragment = ref.partition("#")
        rel_path = (
            posixpath.normpath(posixpath.join(posixpath.dirname(base.rel_path), target)) if target else ""
        )
        return Location(rel_path or base.rel_path, unquote(fragment))

    def schema(self, schema_id: str) -> dict[str, Any]:
        return self.by_id[schema_id].schema


def _step(node: Any, token: str) -> Any:
    if isinstance(node, dict):
        return node.get(token, _MISSING)
    if isinstance(node, list) and token.isdigit() and int(token) < len(node):
        return node[int(token)]
    return _MISSING


def _tokens(pointer: str) -> list[str]:
    return [_unescape(token) for token in pointer.split("/")[1:]]


def _escape(token: str) -> str:
    return token.replace("~", "~0").replace("/", "~1")


def _unescape(token: str) -> str:
    return token.replace("~1", "/").replace("~0", "~")


class _ProfileTerms:
    """What ``Cel.Profile`` says about names: the CEL primitive types, the variable-name and message-name
    patterns, and CEL's reserved words (the ``not`` of ``VariableName``)."""

    def __init__(self, schemas: _Schemas) -> None:
        defs = schemas.schema(PROFILE_SCHEMA_ID)["$defs"]
        self.primitive_types = frozenset(defs["PrimitiveType"]["enum"])
        self.reserved_words = frozenset(
            word for clause in defs["VariableName"]["not"]["anyOf"] for word in clause.get("enum", [])
        )
        self._variable = re.compile(defs["VariableName"]["pattern"])
        self._message = re.compile(defs["MessageTypeName"]["pattern"])

    def is_variable_name(self, value: Any) -> bool:
        return (
            isinstance(value, str) and bool(self._variable.match(value)) and value not in self.reserved_words
        )

    def is_message_name(self, value: Any) -> bool:
        return isinstance(value, str) and bool(self._message.match(value))


# --- step 1: the file and its contract ---------------------------------------------------------------------


def _file_finding(pointer: str, message: str, line: int | None = None, column: int | None = None) -> Finding:
    if line is not None and column is not None:
        return Finding(
            code=FILE_INVALID,
            severity=Severity.error,
            path=SCOPE_FILE,
            line=line,
            column=column,
            message=message,
            action=_FILE_ACTION,
        )
    return Finding(
        code=FILE_INVALID,
        severity=Severity.error,
        path=SCOPE_FILE,
        pointer=pointer,
        message=message,
        action=_FILE_ACTION,
    )


def _read(path: Path) -> Any:
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise ScopeFileRefused(
            [_file_finding("", "there is no scope file; every scope is declared in it")]
        ) from None
    except (OSError, UnicodeDecodeError) as error:
        message = f"the scope file can't be read as UTF-8 text ({type(error).__name__})"
        raise ScopeFileRefused([_file_finding("", message)]) from None
    try:
        return yaml.safe_load(text)
    except yaml.YAMLError as error:
        mark = getattr(error, "problem_mark", None)
        line = mark.line + 1 if mark is not None else None
        column = mark.column + 1 if mark is not None else None
        where = f" at line {line} column {column}" if mark is not None else ""
        raise ScopeFileRefused(
            [_file_finding("", f"the scope file isn't valid YAML{where}", line, column)]
        ) from None


def _contract_findings(document: Any, schemas: _Schemas) -> list[Finding]:
    validator = ContractValidator({"$ref": SCOPE_SCHEMA_ID}, registry=schemas.registry)
    errors = sorted(
        validator.iter_errors(document), key=lambda error: (_json_pointer(error), str(error.schema_path))
    )
    return [_file_finding(_json_pointer(error), _contract_message(error)) for error in errors]


def _json_pointer(error: ValidationError) -> str:
    return "".join(f"/{_escape(str(part))}" for part in error.absolute_path)


def _contract_message(error: ValidationError) -> str:
    """Names the broken rule, and for ``required`` the missing property, which the contract declares. The
    validator's own message isn't used: it quotes the value."""
    where = "the scope file" if not error.absolute_path else "this value"
    required = error.validator_value
    if error.validator == "required" and isinstance(required, list) and isinstance(error.instance, dict):
        missing = [name for name in required if name not in error.instance]
        return (
            f"{where} lacks the required property {missing[0]}" if missing else f"{where} breaks `required`"
        )
    return f"{where} breaks the `{error.validator}` rule of Cel.Scope.RuleScopeFile"


def _duplicate_names(document: dict[str, Any]) -> list[Finding]:
    scopes = document["scopes"]
    findings = _duplicates([scope["name"] for scope in scopes], "/scopes", "scope")
    for index, scope in enumerate(scopes):
        base = f"/scopes/{index}/variables"
        findings += _duplicates([variable["name"] for variable in scope["variables"]], base, "variable")
    return findings


def _duplicates(names: list[str], base: str, what: str) -> list[Finding]:
    first: dict[str, int] = {}
    findings = []
    for index, name in enumerate(names):
        if name in first:
            message = f"this {what} repeats the name of {base}/{first[name]}; each {what} name appears once"
            findings.append(_file_finding(f"{base}/{index}/name", message))
        else:
            first[name] = index
    return findings


# --- step 2: variables and omitted fields ------------------------------------------------------------------


def _type_scope(scope: dict[str, Any], index: int, schemas: _Schemas) -> tuple[_Walk | None, list[Finding]]:
    base = f"/scopes/{index}"
    roots, findings = _resolve_variables(scope, base, schemas)
    omitted, omit_findings = _resolve_omissions(scope, base, roots, schemas)
    findings += omit_findings
    if findings:
        return None, findings
    walk = _Walk(schemas, _ProfileTerms(schemas), omitted, base)
    for position, variable in enumerate(scope["variables"]):
        walk.variable(variable["name"], roots[variable["name"]], f"{base}/variables/{position}")
    return walk, walk.findings


def _resolve_variables(
    scope: dict[str, Any], base: str, schemas: _Schemas
) -> tuple[dict[str, Location], list[Finding]]:
    roots: dict[str, Location] = {}
    findings = []
    for position, variable in enumerate(scope["variables"]):
        pointer = f"{base}/variables/{position}"
        contract = schemas.by_id.get(variable["schema"])
        if contract is None:
            findings.append(_file_finding(f"{pointer}/schema", "names no published schema"))
            continue
        location = Location(contract.rel_path, variable["pointer"])
        if schemas.node(location) is _MISSING:
            findings.append(
                _file_finding(f"{pointer}/pointer", f"resolves to nothing in {contract.rel_path}")
            )
            continue
        roots[variable["name"]] = location
    return roots, findings


def _resolve_omissions(
    scope: dict[str, Any], base: str, roots: Mapping[str, Location], schemas: _Schemas
) -> tuple[frozenset[tuple[Location, str]], list[Finding]]:
    """Each omitted field as the location of the object node that holds it and the field's name."""
    omitted: set[tuple[Location, str]] = set()
    findings = []
    names = {variable["name"] for variable in scope["variables"]}
    for position, entry in enumerate(scope["omit"]):
        pointer = f"{base}/omit/{position}"
        if entry["variable"] not in names:
            findings.append(_file_finding(f"{pointer}/variable", "names no variable of the scope"))
            continue
        root = roots.get(entry["variable"])
        if root is None:
            continue  # the variable itself was refused
        target = _field_location(schemas, root, entry["path"].split("."))
        if target is None:
            findings.append(_file_finding(f"{pointer}/path", "names no field below its variable"))
            continue
        omitted.add(target)
    return frozenset(omitted), findings


def _field_location(schemas: _Schemas, root: Location, path: list[str]) -> tuple[Location, str] | None:
    node, location = schemas.node(root), root
    for depth, segment in enumerate(path):
        holder = _object_holding(schemas, node, location)
        if holder is None or segment not in holder[0].get("properties", {}):
            return None
        if depth == len(path) - 1:
            return holder[1], segment
        node, location = holder[0]["properties"][segment], holder[1].child("properties", segment)
    return None


def _object_holding(
    schemas: _Schemas, node: Any, location: Location
) -> tuple[dict[str, Any], Location] | None:
    """The object node with ``properties`` that ``node`` stands for, through ``$ref``s, a list's items, a map's
    values and the one shape-bearing branch of a combinator, at the location the walk types it."""
    for _ in range(MAX_WALK_DEPTH):
        if not isinstance(node, dict):
            return None
        if isinstance(node.get("properties"), dict):
            return node, location
        inward = _inward(schemas, node, location)
        if inward is None:
            return None
        node, location = inward
    return None


def _inward(schemas: _Schemas, node: dict[str, Any], location: Location) -> tuple[Any, Location] | None:
    if isinstance(node.get("$ref"), str):
        target = schemas.resolve(node["$ref"], location)
        return schemas.node(target), target
    for key in ("items", "additionalProperties"):
        if isinstance(node.get(key), dict):
            return node[key], location.child(key)
    branches = [
        (branch, location.child(key, str(position)))
        for key in (*_UNIONS, "allOf")
        for position, branch in enumerate(node.get(key, []))
        if _has_shape(branch) and not _is_null(branch)
    ]
    return branches[0] if len(branches) == 1 else None


# --- step 3: the structural walk ---------------------------------------------------------------------------


class _Refusal(Exception):
    def __init__(self, code: str, location: Location, reason: str) -> None:
        super().__init__(reason)
        self.code = code
        self.location = location
        self.reason = reason


def _not_structural(location: Location, reason: str) -> _Refusal:
    return _Refusal(NOT_STRUCTURAL, location, reason)


def _walk_finding(refusal: _Refusal, pointer: str) -> Finding:
    return Finding(
        code=refusal.code,
        severity=Severity.error,
        path=SCOPE_FILE,
        pointer=pointer,
        message=f"{refusal.location}: {refusal.reason}",
        action=_WALK_ACTION,
    )


@dataclass
class _Draft:
    full_name: str
    source: Location
    fields: list[MessageField] = field(default_factory=list)


class _Walk:
    """Types the variables of one scope, collecting every message they reach and every refusal."""

    def __init__(
        self, schemas: _Schemas, terms: _ProfileTerms, omitted: frozenset[tuple[Location, str]], pointer: str
    ) -> None:
        self.schemas = schemas
        self.terms = terms
        self.omitted = omitted
        self.scope_pointer = pointer
        self.pointer = pointer
        self.drafts: dict[Location, _Draft] = {}
        self.variables: list[TypedVariable] = []
        self.findings: list[Finding] = []
        self._recorded: set[tuple[str, str, str, str]] = set()

    def variable(self, name: str, root: Location, pointer: str) -> None:
        self.pointer = pointer
        try:
            self.variables.append(TypedVariable(name, self.type_of(self.schemas.node(root), root, 0)))
        except _Refusal as refusal:
            self.record(refusal)

    def typed_scope(self, scope: dict[str, Any]) -> TypedScope:
        messages = sorted(self.drafts.values(), key=lambda draft: draft.full_name)
        return TypedScope(
            name=scope["name"],
            variables=tuple(self.variables),
            messages=tuple(
                MessageType(draft.full_name, draft.source, tuple(draft.fields)) for draft in messages
            ),
        )

    def record(self, refusal: _Refusal) -> None:
        key = (self.pointer, refusal.code, str(refusal.location), refusal.reason)
        if key not in self._recorded:
            self._recorded.add(key)
            self.findings.append(_walk_finding(refusal, self.pointer))

    def type_of(self, node: Any, location: Location, depth: int) -> CelType:
        if depth > MAX_WALK_DEPTH:
            raise _Refusal(LIMIT_EXCEEDED, location, f"the walk passes {MAX_WALK_DEPTH} nested schema nodes")
        if not isinstance(node, dict) or not _has_shape(node):
            raise _not_structural(location, "an untyped node (true or {}) would be dyn")
        part, part_location, nullable = _one_shape(node, location)
        if part is node:
            found = self._own_shape(node, location, depth)
        else:
            found = self.type_of(part, part_location, depth + 1)
        return _as_nullable(found, location) if nullable else found

    def _own_shape(self, node: dict[str, Any], location: Location, depth: int) -> CelType:
        if "$ref" in node:
            if _SHAPE_KEYWORDS & (node.keys() - {"$ref"}):
                raise _not_structural(location, "a $ref beside shape keywords merges shapes")
            target = self.schemas.resolve(node["$ref"], location)
            return self.type_of(self.schemas.node(target), target, depth + 1)
        declared = node.get("type")
        types = (
            [declared] if isinstance(declared, str) else list(declared) if isinstance(declared, list) else []
        )
        nullable = "null" in types
        types = [name for name in types if name != "null"]
        if not types:
            return _untyped_values(node, location)
        if len(types) > 1:
            raise _not_structural(location, "a node of more than one JSON type is a union")
        found = self._single(types[0], node, location, depth)
        return _as_nullable(found, location) if nullable else found

    def _single(self, kind: str, node: dict[str, Any], location: Location, depth: int) -> CelType:
        if kind in _SCALARS:
            return CelType("scalar", _SCALARS[kind])
        if kind == "array":
            return self._array(node, location, depth)
        if kind == "object":
            return self._object(node, location, depth)
        raise _not_structural(location, "a JSON type with no CEL type")

    def _array(self, node: dict[str, Any], location: Location, depth: int) -> CelType:
        if "prefixItems" in node:
            raise _not_structural(location, "a tuple (prefixItems) has a shape per position")
        if "items" not in node:
            raise _not_structural(location, "an array without items would be list(dyn)")
        element = self.type_of(node["items"], location.child("items"), depth + 1)
        if element.kind in ("list", "map"):
            raise _not_structural(location, f"a list of {element.kind}s has no proto3 field type")
        return CelType("list", element=element)

    def _object(self, node: dict[str, Any], location: Location, depth: int) -> CelType:
        extra = node.get("additionalProperties", True)
        if "patternProperties" in node:
            raise _not_structural(location, "an object with patternProperties has a shape per pattern")
        if "properties" in node or extra is False:
            if extra is not False:
                raise _not_structural(location, "an object with properties that isn't sealed")
            return CelType("message", self._message(node, location, depth).full_name)
        if not isinstance(extra, dict):
            raise _not_structural(location, "an object without properties or a value schema would be dyn")
        value = self.type_of(extra, location.child("additionalProperties"), depth + 1)
        if value.kind in ("list", "map"):
            raise _not_structural(location, f"a map of {value.kind}s has no proto3 field type")
        return CelType("map", element=value)

    def _message(self, node: dict[str, Any], location: Location, depth: int) -> _Draft:
        draft = self.drafts.get(location)
        if draft is not None:
            return draft
        draft = _Draft(message_name(location), location)
        self.drafts[location] = draft
        required = set(node.get("required", []))
        for name, schema in node.get("properties", {}).items():
            if (location, name) in self.omitted:
                continue
            where = location.child("properties", name)
            try:
                self._check_field_name(name, where)
                draft.fields.append(
                    MessageField(name, self.type_of(schema, where, depth + 1), name in required)
                )
            except _Refusal as refusal:
                self.record(refusal)
        return draft

    def _check_field_name(self, name: str, location: Location) -> None:
        if not _IDENTIFIER.match(name):
            raise _not_structural(location, "a field name that isn't an identifier, which CEL can't select")
        if name in self.terms.reserved_words:
            raise _not_structural(location, "a field named with a CEL reserved word")


def _has_shape(node: Any) -> bool:
    """Whether ``node`` declares a shape, as opposed to only constraining values. ``true`` and ``false`` don't."""
    if not isinstance(node, dict):
        return False
    if _SHAPE_KEYWORDS & node.keys():
        return True
    return any(_has_shape(branch) for key in (*_UNIONS, "allOf") for branch in node.get(key, []))


def _is_null(node: Any) -> bool:
    return (
        isinstance(node, dict)
        and node.get("type") == "null"
        and not (_SHAPE_KEYWORDS & (node.keys() - {"type"}))
    )


def _one_shape(node: dict[str, Any], location: Location) -> tuple[Any, Location, bool]:
    """The one part of ``node`` that carries its shape, its location, and whether a two-branch union with
    ``null`` makes it nullable. A union of shapes, or more than one shape-bearing part, is refused."""
    parts: list[tuple[Any, Location]] = []
    if _SHAPE_KEYWORDS & node.keys():
        parts.append((node, location))
    nullable = False
    for key in _UNIONS:
        branches = node.get(key, [])
        if not any(_has_shape(branch) for branch in branches):
            continue  # a oneOf or anyOf of required clauses only validates
        inner = _nullable_branch(branches)
        if inner is None:
            raise _not_structural(location, f"{_UNION_NAMES[key]} whose branches carry shapes is a union")
        parts.append((branches[inner], location.child(key, str(inner))))
        nullable = True
    parts += [
        (branch, location.child("allOf", str(position)))
        for position, branch in enumerate(node.get("allOf", []))
        if _has_shape(branch)
    ]
    if len(parts) > 1:
        what = (
            "an allOf that merges shapes" if "allOf" in node else "shape keywords beside a union merge shapes"
        )
        raise _not_structural(location, what)
    return parts[0][0], parts[0][1], nullable


def _nullable_branch(branches: list[Any]) -> int | None:
    """The position of the other branch of a two-branch union with ``{"type": "null"}``, or ``None``."""
    if len(branches) != 2:
        return None
    nulls = [position for position, branch in enumerate(branches) if _is_null(branch)]
    return 1 - nulls[0] if len(nulls) == 1 else None


def _as_nullable(found: CelType, location: Location) -> CelType:
    if found.kind != "scalar":
        raise _not_structural(
            location, f"a {found.kind} or null has two readings of absence (null and empty)"
        )
    return replace(found, nullable=True)


def _untyped_values(node: dict[str, Any], location: Location) -> CelType:
    """An ``enum`` or ``const`` without ``type`` has the one JSON type its values share: ``const: 3`` is an
    ``int`` and ``const: true`` a ``bool``, as ``type: string`` with an ``enum`` is a ``string``."""
    values = (
        node["enum"] if isinstance(node.get("enum"), list) else [node["const"]] if "const" in node else []
    )
    kinds = {_value_type(value) for value in values}
    if len(kinds) == 1 and None not in kinds:
        return CelType("scalar", kinds.pop() or "")
    raise _not_structural(location, "an untyped node would be dyn")


def _value_type(value: Any) -> str | None:
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, str):
        return "string"
    return "int" if isinstance(value, int) else None


# --- message names -----------------------------------------------------------------------------------------


def message_name(location: Location) -> str:
    """The full name of the message that types the object node at ``location`` (module docstring)."""
    package = location.rel_path.removesuffix(SCHEMA_SUFFIX).replace("/", ".").replace("-", "_")
    tokens = _tokens(location.pointer)
    if len(tokens) >= 2 and tokens[0] == "$defs":
        name, rest = _pascal(tokens[1]), tokens[2:]
    else:
        name, rest = _pascal(posixpath.basename(location.rel_path).removesuffix(SCHEMA_SUFFIX)), tokens
    return f"{PROTO_ROOT}.{package}.{name}{''.join(_name_parts(rest))}"


def _name_parts(tokens: list[str]) -> Iterator[str]:
    position = 0
    while position < len(tokens):
        token = tokens[position]
        if token in ("properties", "$defs") and position + 1 < len(tokens):
            yield _pascal(tokens[position + 1])
            position += 2
        elif token in (*_UNIONS, "allOf"):
            position += 2
        else:
            yield {"items": "Item", "additionalProperties": "Value"}.get(token, _pascal(token))
            position += 1


def _pascal(name: str) -> str:
    return "".join(part[:1].upper() + part[1:] for part in re.split(r"[_\-.]", name) if part)


def _name_collisions(walks: Sequence[_Walk]) -> list[Finding]:
    """A refusal for each message full name that two schema nodes get, in any scopes of the file."""
    seen: dict[str, Location] = {}
    findings = []
    for walk in walks:
        for location, draft in walk.drafts.items():
            first = seen.setdefault(draft.full_name, location)
            if first != location:
                reason = f"it and {first} both type as the message {draft.full_name}"
                findings.append(_walk_finding(_not_structural(location, reason), walk.scope_pointer))
    return findings
