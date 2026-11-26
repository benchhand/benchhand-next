"""Contracts -> CEL types, the shared half of the spike.

Reads JSON Schema (the published form of the TypeSpec contracts, ADR-0017) and builds
  * a TypeSet: message types and the variable types of one activation scope;
  * a protobuf FileDescriptorProto, for runtimes that type-check against descriptors
    (cel-expr-python);
  * a field-path checker over a CEL parse tree, for runtimes with no type checker.

One scope is one JSON Schema object whose properties are the activation variables.
"""

# pyright: reportMissingImports=false
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SCALARS = {"string", "int", "double", "bool", "bytes"}
JSON_SCALARS = {"string": "string", "integer": "int", "number": "double", "boolean": "bool"}


@dataclass(frozen=True)
class Ty:
    """A CEL-side type. kind is one of SCALARS, 'dyn', 'msg', 'list', 'map' (string keys)."""

    kind: str
    name: str = ""  # message name for kind 'msg'
    elem: Ty | None = None  # element type for 'list', value type for 'map'

    def __str__(self) -> str:
        if self.kind == "msg":
            return self.name
        if self.kind == "list":
            return f"list({self.elem})"
        if self.kind == "map":
            return f"map(string, {self.elem})"
        return self.kind


DYN = Ty("dyn")


@dataclass
class Msg:
    name: str
    fields: dict[str, Ty] = field(default_factory=dict)
    required: set[str] = field(default_factory=set)


@dataclass
class TypeSet:
    """Message types plus the variables of one scope."""

    messages: dict[str, Msg]
    variables: dict[str, Ty]
    notes: list[str] = field(default_factory=list)  # lossy conversions, for the report


class SchemaLoader:
    """Walks JSON Schema documents under one directory and registers a Msg per object type."""

    def __init__(self, base: Path) -> None:
        self.base = base
        self.docs: dict[Path, Any] = {}
        self.messages: dict[str, Msg] = {}
        self.notes: list[str] = []

    def doc(self, path: Path) -> Any:
        path = path.resolve()
        if path not in self.docs:
            self.docs[path] = json.loads(path.read_text())
        return self.docs[path]

    def resolve(self, ref: str, here: Path) -> tuple[Any, Path, str]:
        """Return (schema, file, suggested name) for a $ref relative to `here`."""
        file_part, _, frag = ref.partition("#")
        target = (here.parent / file_part) if file_part else here
        node = self.doc(target)
        name = re.sub(r"\.schema$|\.json$", "", target.name.removesuffix(".json"))
        name = name.removesuffix(".schema").replace("-", "_")
        if frag:
            for part in frag.lstrip("/").split("/"):
                node = node[part]
                name = f"{name}_{part}" if part != "$defs" else name
        return node, target.resolve(), name

    def ty(self, schema: Any, here: Path, hint: str) -> Ty:
        if schema is True or schema == {}:
            return DYN
        if "$ref" in schema:
            node, target, name = self.resolve(schema["$ref"], here)
            return self.ty(node, target, name)
        if "allOf" in schema:
            return self.all_of(schema["allOf"], here, hint)
        for key in ("oneOf", "anyOf"):
            if key in schema:
                return self.union(schema[key], here, hint)
        if "enum" in schema:
            return self.const_ty(schema["enum"])
        if "const" in schema:
            return self.const_ty([schema["const"]])
        return self.typed(schema, here, hint)

    def typed(self, schema: dict, here: Path, hint: str) -> Ty:
        kind = schema.get("type")
        if isinstance(kind, list):
            kind = next((k for k in kind if k != "null"), None)
        if kind in JSON_SCALARS:
            return Ty(JSON_SCALARS[kind])
        if kind == "array":
            return Ty("list", elem=self.ty(schema.get("items", {}), here, hint + "_item"))
        if kind == "object" or "properties" in schema:
            return self.obj(schema, here, hint)
        return DYN

    def all_of(self, parts: list[Any], here: Path, hint: str) -> Ty:
        """Merge the properties of every part; each part's refs resolve against the file it came from."""
        if hint in self.messages:
            return Ty("msg", name=hint)
        msg = Msg(name=hint)
        self.messages[hint] = msg
        for part in parts:
            sub, sub_here = self.deref(part, here)
            msg.required |= set(sub.get("required", []))
            for fname, fschema in sub.get("properties", {}).items():
                msg.fields[fname] = self.ty(fschema, sub_here, f"{hint}_{fname}")
        return Ty("msg", name=hint)

    def deref(self, schema: Any, here: Path) -> tuple[Any, Path]:
        while isinstance(schema, dict) and "$ref" in schema:
            schema, here, _ = self.resolve(schema["$ref"], here)
        return schema, here

    def const_ty(self, values: list[Any]) -> Ty:
        kinds = {type(v) for v in values}
        if kinds == {str}:
            return Ty("string")  # an enum is a string: `status == "pass"` is the plan's style
        if kinds <= {int}:
            return Ty("int")
        if kinds <= {int, float}:
            return Ty("double")
        if kinds == {bool}:
            return Ty("bool")
        return DYN

    def obj(self, schema: dict, here: Path, hint: str) -> Ty:
        props = schema.get("properties")
        extra = schema.get("additionalProperties", schema.get("unevaluatedProperties"))
        if not props:
            if isinstance(extra, dict) and extra and extra != {"not": {}}:
                return Ty("map", elem=self.ty(extra, here, hint + "_value"))
            return DYN
        name = hint
        if name in self.messages:
            return Ty("msg", name=name)
        msg = Msg(name=name, required=set(schema.get("required", [])))
        self.messages[name] = msg  # register first: types may refer to themselves
        for fname, fschema in props.items():
            msg.fields[fname] = self.ty(fschema, here, f"{name}_{fname}")
        return Ty("msg", name=name)

    def union(self, branches: list[Any], here: Path, hint: str) -> Ty:
        live = [b for b in branches if self.deref(b, here)[0] != {"type": "null"}]
        if len(live) == 1:
            return self.ty(live[0], here, hint)
        tys = [self.ty(b, here, f"{hint}_{i}") for i, b in enumerate(live)]
        if all(t.kind == "string" for t in tys):
            return Ty("string")
        if all(t.kind == "msg" for t in tys):
            # protobuf has no tagged union (ADR-0017 records the same limit for its JSON mapping);
            # merge the variants into one message with every field optional.
            merged = Msg(name=hint)
            for t in tys:
                for fname, fty in self.messages[t.name].fields.items():
                    old = merged.fields.get(fname)
                    merged.fields[fname] = fty if old in (None, fty) else DYN
            self.messages[hint] = merged
            self.notes.append(f"{hint}: {len(tys)}-way object union merged into one message")
            return Ty("msg", name=hint)
        self.notes.append(f"{hint}: mixed union read as dyn")
        return DYN


def load_scope(scope_file: Path) -> TypeSet:
    """Load one scope: a schema file whose top-level properties are the activation variables."""
    loader = SchemaLoader(scope_file.parent)
    root = loader.doc(scope_file)
    variables = {
        name: loader.ty(
            sub,
            scope_file.resolve(),
            re.sub(r"(\.schema)?\.json$", "", scope_file.name).replace("-", "_") + "_" + name,
        )
        for name, sub in root.get("properties", {}).items()
    }
    return TypeSet(loader.messages, variables, loader.notes)


# --- protobuf descriptors ---------------------------------------------------------------------

PACKAGE = "bh.act"


def proto_name(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_]", "_", name)


def build_file_descriptor(types: TypeSet, file_name: str = "scope.proto"):
    """A FileDescriptorProto for the TypeSet. All scalar fields are `optional`, so `has()` reports
    whether the JSON key was present, as it does in JSON; a bare proto3 scalar would report false for 0."""
    from google.protobuf import descriptor_pb2 as pb

    fd = pb.FileDescriptorProto(name=file_name, package=PACKAGE, syntax="proto3")
    fd.dependency.append("google/protobuf/struct.proto")
    f = pb.FieldDescriptorProto
    scalar = {
        "string": f.TYPE_STRING,
        "int": f.TYPE_INT64,
        "double": f.TYPE_DOUBLE,
        "bool": f.TYPE_BOOL,
        "bytes": f.TYPE_BYTES,
    }

    def set_type(fld, ty: Ty) -> None:
        if ty.kind in scalar:
            fld.type = scalar[ty.kind]
        elif ty.kind == "msg":
            fld.type, fld.type_name = f.TYPE_MESSAGE, f".{PACKAGE}.{proto_name(ty.name)}"
        else:  # dyn
            fld.type, fld.type_name = f.TYPE_MESSAGE, ".google.protobuf.Value"

    for msg in types.messages.values():
        m = fd.message_type.add(name=proto_name(msg.name))
        number = 0
        for fname, ty in msg.fields.items():
            number += 1
            fld = m.field.add(name=proto_name(fname), number=number)
            if ty.kind == "list":
                fld.label = f.LABEL_REPEATED
                set_type(fld, ty.elem or DYN)
            elif ty.kind == "map":
                entry = m.nested_type.add(name=f"{proto_name(fname).title().replace('_', '')}Entry")
                entry.options.map_entry = True
                entry.field.add(name="key", number=1, label=f.LABEL_OPTIONAL, type=f.TYPE_STRING)
                value = entry.field.add(name="value", number=2, label=f.LABEL_OPTIONAL)
                set_type(value, ty.elem or DYN)
                fld.label, fld.type = f.LABEL_REPEATED, f.TYPE_MESSAGE
                fld.type_name = f".{PACKAGE}.{proto_name(msg.name)}.{entry.name}"
            else:
                fld.label = f.LABEL_OPTIONAL
                set_type(fld, ty)
                if ty.kind in scalar:
                    fld.proto3_optional = True
                    m.oneof_decl.add(name=f"_{proto_name(fname)}")
                    fld.oneof_index = len(m.oneof_decl) - 1
    return fd


def descriptor_pool(types: TypeSet):
    from google.protobuf import descriptor_pool as dp
    from google.protobuf import struct_pb2

    pool = dp.DescriptorPool()
    pool.AddSerializedFile(struct_pb2.DESCRIPTOR.serialized_pb)
    pool.Add(build_file_descriptor(types))
    return pool


# --- field-path check for runtimes that have no checker ---------------------------------------

MACROS = {"all", "exists", "exists_one", "map", "filter"}
TYPE_NAMES = {
    "int",
    "uint",
    "double",
    "bool",
    "string",
    "bytes",
    "list",
    "map",
    "null_type",
    "type",
    "timestamp",
    "duration",
    "dyn",
    # namespaces of the extension libraries: math.greatest(...), strings.quote(...)
    "math",
    "strings",
    "lists",
    "sets",
    "base64",
    "optional",
}


class ShapeError(Exception):
    """An undeclared variable or an undefined field, found at compile time."""


def _is_tree(node: Any) -> bool:
    return hasattr(node, "data") and hasattr(node, "children")


def _args(node: Any, skip: int) -> list[Any]:
    """The expressions of the exprlist among a call node's children."""
    trees = [c for c in node.children[skip:] if _is_tree(c)]
    return list(trees[0].children) if trees and trees[0].data == "exprlist" else []


def _macro_var(tree: Any) -> str:
    """The loop variable of a macro call: the first argument is a bare identifier."""
    node = tree
    while _is_tree(node) and len(node.children) == 1 and node.data != "ident":
        node = node.children[0]
    return str(node.children[0])


class ShapeChecker:
    """Walks a cel-python (lark) parse tree. Types are followed through select, index, list macros and
    ternary; anything else is dyn and ends the check there (no operand type checking, unlike a checker)."""

    def __init__(self, types: TypeSet) -> None:
        self.types = types

    def walk(self, node: Any, scope: dict[str, Ty]) -> Ty:
        if not _is_tree(node):
            return DYN
        handler = getattr(self, "on_" + node.data, None)
        if handler is not None:
            return handler(node, scope)
        result = DYN
        for child in node.children:
            result = self.walk(child, scope)
        return result if len(node.children) == 1 else DYN

    def on_ident(self, node: Any, scope: dict[str, Ty]) -> Ty:
        name = str(node.children[0])
        if name in TYPE_NAMES:
            return DYN
        if name not in scope:
            raise ShapeError(f"undeclared reference to '{name}'")
        return scope[name]

    def on_member_dot(self, node: Any, scope: dict[str, Ty]) -> Ty:
        base, name = self.walk(node.children[0], scope), str(node.children[1])
        if base.kind == "msg":
            msg = self.types.messages[base.name]
            if name not in msg.fields:
                raise ShapeError(f"undefined field '{name}' not found in struct '{base.name}'")
            return msg.fields[name]
        return base.elem or DYN if base.kind == "map" else DYN

    def on_member_dot_arg(self, node: Any, scope: dict[str, Ty]) -> Ty:
        base, method = self.walk(node.children[0], scope), str(node.children[1])
        exprs = _args(node, 2)
        if method in MACROS and exprs:
            elem = base.elem if base.kind == "list" else Ty("string") if base.kind == "map" else DYN
            inner = {**scope, _macro_var(exprs[0]): elem or DYN}
            for e in exprs[1:]:
                self.walk(e, inner)
            return base if method == "filter" else DYN
        for e in exprs:
            self.walk(e, scope)
        return DYN

    def on_ident_arg(self, node: Any, scope: dict[str, Ty]) -> Ty:
        for e in _args(node, 1):
            self.walk(e, scope)  # has(a.b) walks a.b, so a missing field is still caught
        return {"has": Ty("bool"), "size": Ty("int")}.get(str(node.children[0]), DYN)

    def on_member_index(self, node: Any, scope: dict[str, Ty]) -> Ty:
        base = self.walk(node.children[0], scope)
        self.walk(node.children[1], scope)
        return base.elem or DYN if base.kind in ("list", "map") else DYN

    def on_relation(self, node: Any, scope: dict[str, Ty]) -> Ty:
        return self._binary(node, scope, Ty("bool"))

    on_conditionalor = on_relation
    on_conditionaland = on_relation

    def _binary(self, node: Any, scope: dict[str, Ty], result: Ty) -> Ty:
        for child in node.children:
            self.walk(child, scope)
        return result if len(node.children) > 1 else self.walk(node.children[0], scope)

    def on_expr(self, node: Any, scope: dict[str, Ty]) -> Ty:
        if len(node.children) != 3:  # not a ternary
            return self.walk(node.children[0], scope)
        self.walk(node.children[0], scope)
        taken = self.walk(node.children[1], scope)
        self.walk(node.children[2], scope)
        return taken


def check_shape(expr: str, types: TypeSet, parse: Any) -> Ty:
    """Reject undeclared variables and undefined message fields; return the inferred result type
    (dyn when unknown). `parse(expr)` returns a lark tree."""
    return ShapeChecker(types).walk(parse(expr), dict(types.variables))
