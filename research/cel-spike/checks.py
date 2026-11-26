"""Adapter checks that are not expression cases: startup, scopes, activations, concurrency, large ints.

Each check returns (ok, detail). They back the claims in REPORT.md about the adapter, not the CEL engines.
"""

# pyright: reportMissingImports=false
from __future__ import annotations

import json
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from adapter import Gate
from errors import ActivationError, CelError, EvalError, PrimaryUnavailable
from schema_types import build_scope


def startup_fails_without_primary(world: Any) -> tuple[bool, str]:
    saved = sys.modules.get("cel_expr_python")
    sys.modules["cel_expr_python"] = None  # type: ignore[assignment]  # makes `import` raise ImportError
    try:
        Gate()
    except PrimaryUnavailable as exc:
        return True, exc.code
    finally:
        if saved is not None:
            sys.modules["cel_expr_python"] = saved
        else:
            del sys.modules["cel_expr_python"]
    return False, "Gate() started without the primary"


def root_union_needs_a_variant(world: Any) -> tuple[bool, str]:
    code = world.refused_scopes.get("job_root_union_unnamed")
    return code == "root_union", f"scope job_root_union_unnamed refused with {code}"


def activation_error(world: Any, scope: str, act: dict, code: str) -> tuple[bool, str]:
    try:
        world.primary.bind(world.scopes[scope], act)
    except ActivationError as exc:
        return exc.code == code, f"{exc.code}: {exc.message}"
    return False, "accepted"


def activation_cases(world: Any) -> list[tuple[str, tuple[bool, str]]]:
    base = world.acts["part_buy"]["part"]
    rows = []
    for label, mutate, code in [
        ("a required field missing", lambda p: p.pop("PN"), "missing_required"),
        ("a required field null", lambda p: p.update(PN=None), "null_required"),
        ("a field the contract does not have", lambda p: p.update(nonsense=1), "unknown_field"),
        ("a string where an integer is declared", lambda p: p.update(PN=3), "bad_type"),
    ]:
        part = json.loads(json.dumps(base))
        mutate(part)
        rows.append((f"activation: {label}", activation_error(world, "part", {"part": part}, code)))
    rows.append(
        ("activation: an undeclared variable", activation_error(world, "part", {"x": 1}, "unknown_variable"))
    )
    return rows


def null_means_absent(world: Any) -> tuple[bool, str]:
    admitted = world.gate.admit("has(part.supplier)", world.scopes["part"], "bool")
    got = {
        ex.name: ex.run(ex.load(admitted), world.acts["part_supplier_null"])
        for ex in (world.primary, world.rust)
    }
    return set(got.values()) == {False}, str(got)


def omitted_variable_after_populated(world: Any) -> tuple[bool, str]:
    """A Rust context reused across evaluations would keep `n` from the first activation."""
    scope = world.scopes["scratch"]
    uses_n = world.gate.admit("n > 0", scope, "bool")
    got = {}
    for ex in (world.primary, world.rust):
        prog = ex.load(uses_n)
        ex.run(prog, {"n": 5})
        try:
            ex.run(prog, {"k": 1})
            got[ex.name] = "evaluated with a stale value"
        except EvalError as exc:
            got[ex.name] = exc.code
    return all(not v.startswith("evaluated") for v in got.values()), str(got)


def threads_do_not_cross(world: Any) -> tuple[bool, str]:
    """200 activations, 8 threads, each program sees only its own activation. Not a proof of thread safety."""
    scope = world.scopes["scratch"]
    admitted = world.gate.admit("n * 2 + k", scope, "int")
    out = {}
    for ex in (world.primary, world.rust):
        prog = ex.load(admitted)

        def one(i: int, ex: Any = ex, prog: Any = prog) -> bool:
            return ex.run(prog, {"n": i, "k": 1}) == i * 2 + 1

        with ThreadPoolExecutor(8) as pool:
            out[ex.name] = sum(pool.map(one, range(200)))
    return all(v == 200 for v in out.values()), str(out)


def big_ints(world: Any) -> tuple[bool, str]:
    """2**53 + 1 cannot be a double. A typed int64 field keeps it exactly (the neighbour 2**53 is not equal
    to it). A free-form field goes through protobuf Value, which stores a double: measured, not asserted."""
    big = 9007199254740993
    schema = {"type": "object", "required": ["n"], "properties": {"n": {"type": "integer"}, "free": {}}}
    with tempfile.TemporaryDirectory() as tmp:
        f = Path(tmp) / "big.json"
        f.write_text(json.dumps({"type": "object", "properties": {"x": schema}}))
        scope = world.gate.scope(build_scope("big", {"root": str(f)}, Path("/"), Path("/")))
    bound = world.primary.bind(scope, {"x": {"n": big, "free": big}}, raw=True)
    out = {}
    for label, expr in (
        ("typed == 2**53+1", f"x.n == {big}"),
        ("typed == 2**53", f"x.n == {big - 1}"),
        ("dyn == 2**53+1", f"x.free == {big}"),
        ("dyn == 2**53", f"x.free == {big - 1}"),
    ):
        prog = world.primary.load(world.gate.unchecked(expr, scope))
        try:
            out[label] = world.primary.eval(prog, bound)
        except CelError as exc:
            out[label] = exc.code
    exact = out["typed == 2**53+1"] is True and out["typed == 2**53"] is False
    return exact, f"primary: {out}"


def run(world: Any) -> str:
    checks: list[tuple[str, tuple[bool, str]]] = [
        ("startup fails when the primary cannot be imported", startup_fails_without_primary(world)),
        ("a root union without a named variant is refused", root_union_needs_a_variant(world)),
        *activation_cases(world),
        ("a JSON null on an optional field reads as absent on both runtimes", null_means_absent(world)),
        (
            "an omitted root variable after a populated activation errors, no stale value",
            omitted_variable_after_populated(world),
        ),
        ("8 threads, 200 activations: no cross-talk on either runtime", threads_do_not_cross(world)),
        (
            "2**53+1 is exact in a typed int64 field (the dyn-field result is reported, not asserted)",
            big_ints(world),
        ),
    ]
    lines = ["| check | result | detail |", "|---|---|---|"]
    lines += [f"| {name} | {'pass' if ok else 'FAIL'} | {detail[:110]} |" for name, (ok, detail) in checks]
    lines.append(f"\n{sum(ok for _, (ok, _) in checks)}/{len(checks)} adapter checks pass.")
    return "\n".join(lines)
