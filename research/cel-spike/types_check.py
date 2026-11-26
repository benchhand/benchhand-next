"""Contracts to CEL types: route A against route B, and an inventory of the published contracts.

Route A: TypeSpec -> .proto (@typespec/protobuf 0.88.0) -> protoc -> FileDescriptorSet -> descriptor pool.
Route B: TypeSpec -> JSON Schema (@typespec/json-schema 1.18.0, the ADR-0017 source) -> schema_types -> pool.
Route B is chosen because ADR-0017 makes the published JSON Schema the only source. The routes are not
equivalent: route A has implicit-presence scalars (see the has() probe) and refuses string unions.
"""

# pyright: reportMissingImports=false
from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any

import suite_loader as suite
from schema_types import SchemaLoader, Ty

CHECKS = [
    ("right field", 'version.fast_checks.all(c, c.status == "pass")'),
    ("`version.fast_check` (the plan's typo)", 'version.fast_checks.all(c, c.status == "pass")'.replace("checks", "check")),
    ("`c.statuz` inside a macro", 'version.fast_checks.all(c, c.statuz == "pass")'),
    ("`c.status == 1` (string vs int)", "version.fast_checks.all(c, c.status == 1)"),
]  # fmt: skip


def try_compile(env: Any, expr: str) -> str:
    try:
        env.compile(expr)
        return "compiles"
    except RuntimeError as exc:
        return "refused: " + str(exc).splitlines()[0].split("ERROR: <input>:")[-1][:60]


def route_a(here: Path) -> tuple[Any, Any, Any]:
    from cel_expr_python import cel
    from google.protobuf import descriptor_pb2, message_factory
    from google.protobuf import descriptor_pool as dpool
    from grpc_tools import protoc

    proto = here / "typespec" / "out" / "protobuf" / "act.proto"
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "act.desc"
        args = ["protoc", f"-I{proto.parent}", f"--descriptor_set_out={out}", "--include_imports", str(proto)]
        if protoc.main(args) != 0:
            raise RuntimeError("protoc failed")
        fds = descriptor_pb2.FileDescriptorSet.FromString(out.read_bytes())
    pool = dpool.DescriptorPool()
    for f in fds.file:
        pool.Add(f)
    scope = pool.FindMessageTypeByName("bh.act.GateActivation")
    variables = {f.name: cel.Type(f.message_type.full_name) for f in scope.fields if f.message_type}
    env = cel.NewEnv(descriptor_pool=pool, variables=variables)
    return pool, env, message_factory


def has_probe(world: Any, here: Path) -> list[str]:
    """`has(answer.present)` with an explicit false: route B tracks presence, route A (implicit) does not."""
    from google.protobuf import json_format

    pool, env_a, factory = route_a(here)
    answer = factory.GetMessageClass(pool.FindMessageTypeByName("bh.act.Answer"))
    gate_msg = factory.GetMessageClass(pool.FindMessageTypeByName("bh.act.GateActivation"))
    a_msg = json_format.ParseDict({"present": False}, answer())
    del gate_msg
    prog_a = env_a.compile("has(answer.present)")
    got_a = prog_a.eval(data={"answer": a_msg}).plain_value()
    scope = world.scopes["gate"]
    admitted = world.gate.admit("has(answer.present)", scope, "bool")
    got_b = world.primary.run(world.primary.load(admitted), {"answer": {"present": False}})
    return [
        "| `has(answer.present)`, `present: false` | result |",
        "|---|---|",
        f"| route A (protobuf from TypeSpec, implicit presence) | {got_a} |",
        f"| route B (JSON Schema, presence-tracked) | {got_b} |",
    ]


def inventory() -> tuple[list[str], dict[str, int]]:
    """Every published contract, every root variant: how many fields, how many cannot be projected."""
    loader_files = sorted(suite.SCHEMA_DIR.rglob("*.schema.json"))
    rows = ["| contract | root variants | fields | lossy fields |", "|---|---|---|---|"]
    totals = {"fields": 0, "lossy": 0, "files": 0}
    for f in loader_files:
        loader = SchemaLoader()
        root = loader.doc(f)
        names = [b["$ref"].rsplit("/", 1)[-1] for b in root.get("oneOf", []) if "$ref" in b]
        hint = f.name.removesuffix(".schema.json").replace("-", "_")
        if "properties" in root:
            loader.ty({k: v for k, v in root.items() if k not in ("oneOf", "anyOf")}, f.resolve(), hint)
        for n in names:
            loader.ty({"$ref": f"#/$defs/{n}"}, f.resolve(), f"{hint}_{n}")
        for d in root.get("$defs", {}):
            if isinstance(root["$defs"][d], dict) and "properties" in root["$defs"][d]:
                loader.ty({"$ref": f"#/$defs/{d}"}, f.resolve(), f"{hint}_{d}")
        fields = sum(len(m.fields) for m in loader.messages.values())
        lossy = sum(1 for m in loader.messages.values() for t in m.fields.values() if t.lossy)
        rows.append(f"| {f.relative_to(suite.SCHEMA_DIR)} | {len(names) or 1} | {fields} | {lossy} |")
        totals["fields"] += fields
        totals["lossy"] += lossy
        totals["files"] += 1
    rows.append(f"| **{totals['files']} contracts** | | **{totals['fields']}** | **{totals['lossy']}** |")
    return rows, totals


def real_scope_rows(world: Any) -> list[str]:
    rows = ["| scope | variables | messages | lossy fields |", "|---|---|---|---|"]
    for name, sc in world.scopes.items():
        lossy = sum(1 for m in sc.types.messages.values() for t in m.fields.values() if t.lossy)
        rows.append(
            f"| {name} | {', '.join(f'{k}: {_short(v)}' for k, v in sc.types.variables.items())[:60]} | {len(sc.types.messages)} | {lossy} |"
        )
    return rows


def _short(t: Ty) -> str:
    return str(t)[:24]


def run(world: Any) -> str:
    here = suite.HERE
    pool_a, env_a, _ = route_a(here)
    env_b = world.scopes["gate"].env
    out = [
        "| check | route B: JSON Schema to descriptors | route A: TypeSpec to protobuf to protoc |",
        "|---|---|---|",
    ]
    out += [f"| {label} | {try_compile(env_b, e)} | {try_compile(env_a, e)} |" for label, e in CHECKS]
    out += [
        "",
        *has_probe(world, here),
        "",
        "### Contract inventory (all published contracts, every root variant)",
        "",
    ]
    rows, totals = inventory()
    out += [*rows, "", "### The scopes the suite uses", "", *real_scope_rows(world)]
    del pool_a, totals
    return "\n".join(out)
