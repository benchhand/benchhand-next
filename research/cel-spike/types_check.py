"""Contracts -> CEL types: the two routes into cel-expr-python, and a sweep of the real published schemas.

Route A: TypeSpec -> .proto (@typespec/protobuf 0.88.0) -> protoc -> FileDescriptorSet -> descriptor pool.
Route B: TypeSpec -> JSON Schema (@typespec/json-schema 1.18.0) -> schema_types.build_file_descriptor -> pool.
"""

# pyright: reportMissingImports=false
from __future__ import annotations

import tempfile
from pathlib import Path

from schema_types import descriptor_pool, load_scope

CHECKS = [
    ("right field", 'version.fast_checks.all(c, c.status == "pass")'),
    ("`version.fast_check` (the plan's typo)", 'version.fast_check.all(c, c.status == "pass")'),
    ("`c.statuz` inside a macro", 'version.fast_checks.all(c, c.statuz == "pass")'),
    ("`c.status == 1` (string vs int)", "version.fast_checks.all(c, c.status == 1)"),
]
POLICY_SCHEMA = "packages/benchhand-contracts/src/benchhand_contracts/schemas/record/policy.schema.json"
POLICY_EXPRS = [
    'gates["parts"].mode == "auto"',
    'gates.parts.mode == "auto"',
    'gates.parts.modee == "auto"',
    "has(gates.parts.decision)",
    'default == "ask"',
    'defualt == "ask"',
]


def try_compile(env, expr: str) -> str:
    try:
        env.compile(expr)
        return "compiles"
    except RuntimeError as exc:
        return "error: " + str(exc).splitlines()[0][:80]


def route_b_env(schemas: Path):
    from adapter import CelExprRuntime

    types = load_scope(schemas / "GateActivation.json")
    env, _ = CelExprRuntime()._env(types)
    return types, env


def route_a_env(here: Path):
    from cel_expr_python import cel
    from google.protobuf import descriptor_pb2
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
    return pool, cel.NewEnv(descriptor_pool=pool, variables=variables)


def leaf_shape(pool, name: str) -> list[tuple[str, bool]]:
    d = pool.FindMessageTypeByName(f"bh.act.{name}")
    return sorted((f.name, f.is_repeated) for f in d.fields)


def sweep_published(here: Path) -> tuple[int, int, list[str], list[str]]:
    """Every published schema, read as a scope, then built into a descriptor pool."""
    root = here.parents[1] / "packages" / "benchhand-contracts" / "src" / "benchhand_contracts" / "schemas"
    files = sorted(root.rglob("*.schema.json"))
    ok, failures, notes = 0, [], []
    for f in files:
        try:
            types = load_scope(f)
            descriptor_pool(types)
            ok += 1
            notes += list(dict.fromkeys(types.notes))
        except Exception as exc:  # noqa: BLE001 - the sweep reports every failure
            failures.append(f"{f.relative_to(root)}: {type(exc).__name__}: {str(exc)[:80]}")
    return ok, len(files), failures, notes


def policy_rows(here: Path) -> list[str]:
    """The real hw/policy.yaml schema as a scope: its top-level properties are the variables."""
    from adapter import CelExprRuntime

    types = load_scope(here.parents[1] / POLICY_SCHEMA)
    rt = CelExprRuntime()
    rows = []
    for expr in POLICY_EXPRS:
        try:
            rt.compile(expr, types)
            rows.append(f"| `{expr}` | compiles |")
        except Exception as exc:  # noqa: BLE001
            rows.append(
                f"| `{expr}` | {getattr(exc, 'code', 'error')}: {getattr(exc, 'message', str(exc))[:80]} |"
            )
    return ["| expression on the real policy schema | result |", "|---|---|", *rows]


def run(schemas: Path, here: Path) -> str:
    types_b, env_b = route_b_env(schemas)
    pool_a, env_a = route_a_env(here)
    out = [
        "| check | route B: JSON Schema to descriptors | route A: TypeSpec to protobuf to protoc |",
        "|---|---|---|",
    ]
    out += [f"| {label} | {try_compile(env_b, e)} | {try_compile(env_a, e)} |" for label, e in CHECKS]
    pool_b = descriptor_pool(types_b)
    same = all(
        leaf_shape(pool_a, n) == leaf_shape(pool_b, n) for n in ("Check", "HumanGate", "Answer", "Policy")
    )
    out += [
        "",
        f"field names and repeated flags of Check, HumanGate, Answer, Policy equal in both routes: {same}",
    ]
    ok, total, failures, notes = sweep_published(here)
    out += ["", f"published schemas read and built into a descriptor pool: {ok}/{total}"]
    out += [f"- failed: {f}" for f in failures]
    merged = sum("merged into one message" in n for n in notes)
    dyn = sum("read as dyn" in n for n in notes)
    out += [
        f"- lossy conversions: {merged} object unions merged into one message, {dyn} mixed unions read as dyn"
    ]
    return "\n".join([*out, "", *policy_rows(here)])
