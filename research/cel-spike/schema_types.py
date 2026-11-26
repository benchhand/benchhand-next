"""Contracts -> CEL types.

Reads the published JSON Schema (ADR-0017) and builds, for one scope:
  * a TypeSet: message types, and the types of the activation variables;
  * a protobuf FileDescriptorProto, which the primary checker (cel-expr-python) type-checks against;
  * an activation normaliser, so both runtimes see the same values.

A scope is declared in suite/scopes.yaml. Each variable comes from a contract file and names one
variant of a root union (`variant`), or lists several to merge (`variants`). A root union with
neither is refused: reading only its root properties would expose no variables, or the wrong ones.
"""

# pyright: reportMissingImports=false
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from errors import ActivationError, ScopeError

JSON_SCALARS = {"string": "string", "integer": "int", "number": "double", "boolean": "bool"}
SCALARS = {"string", "int", "double", "bool", "bytes"}


@dataclass(frozen=True)
class Ty:
    """A CEL-side type: a scalar, 'dyn', 'msg', 'list' or 'map' (string keys).

    `lossy` says why the contract's shape cannot be projected exactly (merged union, open object,
    mixed union). The profile refuses to select through a lossy type. `ascii` marks a string that the
    contract limits to ASCII (an enum or const), which makes size() portable."""

    kind: str
    name: str = ""
    elem: Ty | None = None
    lossy: str = ""
    ascii: bool = False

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
    required: set[str] = field(default_factory=set)  # guaranteed present and non-null
    nullable: set[str] = field(default_factory=set)  # JSON null is allowed; the adapter reads it as absent


@dataclass
class TypeSet:
    name: str
    messages: dict[str, Msg]
    variables: dict[str, Ty]


def proto_name(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_]", "_", name)


class SchemaLoader:
    """Walks JSON Schema documents and registers one Msg per object type."""

    def __init__(self) -> None:
        self.docs: dict[Path, Any] = {}
        self.messages: dict[str, Msg] = {}

    def doc(self, path: Path) -> Any:
        path = path.resolve()
        if path not in self.docs:
            self.docs[path] = json.loads(path.read_text())
        return self.docs[path]

    def resolve(self, ref: str, here: Path) -> tuple[Any, Path, str]:
        file_part, _, frag = ref.partition("#")
        target = (here.parent / file_part) if file_part else here
        node = self.doc(target)
        name = target.name.removesuffix(".json").removesuffix(".schema").replace("-", "_")
        for part in frag.lstrip("/").split("/") if frag else []:
            node = node[part]
            name = f"{name}_{part}" if part != "$defs" else name
        return node, target.resolve(), name

    def deref(self, schema: Any, here: Path) -> tuple[Any, Path]:
        while isinstance(schema, dict) and "$ref" in schema:
            schema, here, _ = self.resolve(schema["$ref"], here)
        return schema, here

    def is_nullable(self, schema: Any, here: Path) -> bool:
        schema, here = self.deref(schema, here)
        if not isinstance(schema, dict):
            return False
        declared = schema.get("type")
        if isinstance(declared, list) and "null" in declared:
            return True
        return any(
            self.deref(b, here)[0] == {"type": "null"} for b in schema.get("oneOf", schema.get("anyOf", []))
        )

    def ty(self, schema: Any, here: Path, hint: str) -> Ty:
        if schema is True or schema == {}:
            return Ty("dyn", lossy="unconstrained value")
        if "$ref" in schema:
            node, target, name = self.resolve(schema["$ref"], here)
            return self.ty(node, target, name)
        if "allOf" in schema:
            return self.all_of(schema, here, hint)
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
        return Ty("dyn", lossy="schema without a type")

    def const_ty(self, values: list[Any]) -> Ty:
        kinds = {type(v) for v in values}
        if kinds == {str}:
            return Ty("string", ascii=all(v.isascii() for v in values))
        if kinds == {int}:
            return Ty("int")
        if kinds <= {int, float}:
            return Ty("double")
        if kinds == {bool}:
            return Ty("bool")
        return Ty("dyn", lossy="mixed enum")

    def fill(self, msg: Msg, props: dict, required: list, here: Path) -> None:
        for fname, fschema in props.items():
            msg.fields[fname] = self.ty(fschema, here, f"{msg.name}_{fname}")
            if self.is_nullable(fschema, here):
                msg.nullable.add(fname)
        msg.required |= {r for r in required if r not in msg.nullable}

    def obj(self, schema: dict, here: Path, hint: str) -> Ty:
        props = schema.get("properties")
        extra = schema.get("additionalProperties", schema.get("unevaluatedProperties"))
        if not props:
            if isinstance(extra, dict) and extra and extra != {"not": {}}:
                return Ty("map", elem=self.ty(extra, here, hint + "_value"))
            return Ty("dyn", lossy="open object")
        if hint in self.messages:
            return Ty("msg", name=hint)
        msg = Msg(name=hint)
        self.messages[hint] = msg  # register first: a type may refer to itself
        self.fill(msg, props, schema.get("required", []), here)
        return Ty("msg", name=hint)

    def all_of(self, schema: dict, here: Path, hint: str) -> Ty:
        """The schema's own properties, plus the properties of every allOf part (each part's refs resolve
        against the file it came from). if/then/else requirements are not projected: those fields stay
        optional."""
        if hint in self.messages:
            return Ty("msg", name=hint)
        msg = Msg(name=hint)
        self.messages[hint] = msg
        self.fill(msg, schema.get("properties", {}), schema.get("required", []), here)
        for part in schema["allOf"]:
            sub, sub_here = self.deref(part, here)
            self.fill(msg, sub.get("properties", {}), sub.get("required", []), sub_here)
        return Ty("msg", name=hint)

    def union(self, branches: list[Any], here: Path, hint: str) -> Ty:
        live = [b for b in branches if self.deref(b, here)[0] != {"type": "null"}]
        if len(live) == 1:
            return self.ty(live[0], here, hint)
        tys = [self.ty(b, here, f"{hint}_{i}") for i, b in enumerate(live)]
        if all(t.kind == "string" for t in tys):
            return Ty("string", ascii=all(t.ascii for t in tys))
        if all(t.kind == "msg" for t in tys):
            merged = self.merge([self.messages[t.name] for t in tys], hint)
            return Ty("msg", name=merged.name, lossy="merged union")
        return Ty("dyn", lossy="mixed union")

    def merge(self, msgs: list[Msg], hint: str) -> Msg:
        """One message with every variant's fields. A field not on all variants, or typed differently,
        cannot be required; a type conflict becomes lossy dyn."""
        out = Msg(name=hint)
        for m in msgs:
            for fname, fty in m.fields.items():
                old = out.fields.get(fname)
                if old is None or old == fty:
                    out.fields[fname] = fty
                else:
                    out.fields[fname] = Ty("dyn", lossy="field typed differently across variants")
            out.nullable |= m.nullable
        out.required = set.intersection(*(m.required for m in msgs)) if msgs else set()
        self.messages[hint] = out
        return out

    def variant(self, file: Path, name: str | None, names: list[str] | None, hint: str) -> Ty:
        root = self.doc(file)
        if name is None and not names:
            if "oneOf" in root or "anyOf" in root:
                raise ScopeError(
                    "root_union",
                    f"{file.name} has a root union: name a variant or list variants to merge",
                )
            return self.ty(root, file.resolve(), hint)
        picks = names or [name or ""]
        tys = [self.ty({"$ref": f"#/$defs/{n}"}, file.resolve(), f"{hint}_{n}") for n in picks]
        if len(tys) == 1:
            return tys[0]
        merged = self.merge([self.messages[t.name] for t in tys], hint)
        return Ty("msg", name=merged.name)  # a deliberate merge: partial fields need a presence guard


def build_scope(name: str, spec: dict, spike_dir: Path, schema_dir: Path) -> TypeSet:
    """spec is one entry of suite/scopes.yaml: either `root:` (a spike schema whose properties are the
    variables) or `variables:` (contract file plus variant for each variable)."""
    loader = SchemaLoader()
    variables: dict[str, Ty] = {}
    if "root" in spec:
        file = (spike_dir / spec["root"]).resolve()
        for var, sub in loader.doc(file).get("properties", {}).items():
            variables[var] = loader.ty(sub, file, f"{name}_{var}")
    for var, v in spec.get("variables", {}).items():
        file = (schema_dir / v["file"]).resolve()
        variables[var] = loader.variant(file, v.get("variant"), v.get("variants"), f"{name}_{var}")
    return TypeSet(name, loader.messages, variables)


def lossy_fields(types: TypeSet) -> list[tuple[str, str, str]]:
    """(message, field, reason) for every field the projection cannot express exactly."""
    return [(m.name, f, t.lossy) for m in types.messages.values() for f, t in m.fields.items() if t.lossy]


# --- activation normalisation -------------------------------------------------------------------


def normalise(types: TypeSet, activation: dict[str, Any]) -> dict[str, Any]:
    """The one place an activation is checked against its scope, before either runtime sees it.

    - every field the contract guarantees (`required`) must be present and non-null;
    - JSON null on an optional or nullable field means absent, so the key is dropped (the primary reads
      null as unset, the Rust binding reads it as a present null, so they would disagree);
    - an absent optional list or map becomes empty: has() on a collection differs between the runtimes
      (the primary reads empty as absent), so a collection is never guarded, it is read with size();
    - a field the scope does not declare is refused;
    - a number field takes an int and becomes a float, an integer field takes only an int.
    An explicit false, 0, "" or [] stays: it is present."""
    out = {}
    for var, value in activation.items():
        if var not in types.variables:
            raise ActivationError("unknown_variable", f"'{var}' is not a variable of scope {types.name}")
        out[var] = _norm(types, types.variables[var], value, var)
    return out


def _norm(types: TypeSet, ty: Ty, value: Any, path: str) -> Any:
    if ty.lossy and ty.kind != "msg":
        return value
    if ty.kind == "msg":
        return _norm_msg(types, types.messages[ty.name], value, path)
    if ty.kind == "list":
        _expect(isinstance(value, list), path, "a list")
        return [_norm(types, ty.elem or DYN, v, f"{path}[{i}]") for i, v in enumerate(value)]
    if ty.kind == "map":
        _expect(isinstance(value, dict), path, "an object")
        return {k: _norm(types, ty.elem or DYN, v, f"{path}.{k}") for k, v in value.items()}
    return _norm_scalar(ty, value, path)


def _norm_msg(types: TypeSet, msg: Msg, value: Any, path: str) -> dict:
    _expect(isinstance(value, dict), path, "an object")
    out = {}
    for key, v in value.items():
        if key not in msg.fields:
            raise ActivationError("unknown_field", f"{path}.{key}")
        if v is None:
            if key in msg.required:
                raise ActivationError("null_required", f"{path}.{key}")
            continue
        out[key] = _norm(types, msg.fields[key], v, f"{path}.{key}")
    for key in msg.required:
        if key not in out:
            raise ActivationError("missing_required", f"{path}.{key}")
    for key, fty in msg.fields.items():
        if key not in out and fty.kind in ("list", "map"):
            out[key] = [] if fty.kind == "list" else {}  # an absent optional collection is an empty one
    return out


def _norm_scalar(ty: Ty, value: Any, path: str) -> Any:
    if ty.kind == "bool":
        _expect(isinstance(value, bool), path, "a boolean")
    elif ty.kind == "int":
        _expect(isinstance(value, int) and not isinstance(value, bool), path, "an integer")
    elif ty.kind == "double":
        _expect(isinstance(value, int | float) and not isinstance(value, bool), path, "a number")
        return float(value)
    elif ty.kind == "string":
        _expect(isinstance(value, str), path, "a string")
    return value


def _expect(ok: bool, path: str, what: str) -> None:
    if not ok:
        raise ActivationError("bad_type", f"{path} must be {what}")


# --- protobuf descriptors -------------------------------------------------------------------------

PACKAGE = "bh.act"


def build_file_descriptor(types: TypeSet, file_name: str = "scope.proto"):
    """A FileDescriptorProto for the TypeSet. Every scalar field is `optional`, so has() reports whether
    the JSON key was present (a bare proto3 scalar would report false for 0, "" and false)."""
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
        for number, (fname, ty) in enumerate(msg.fields.items(), start=1):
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
