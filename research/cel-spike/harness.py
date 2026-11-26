"""CEL runtime spike harness. Scores three layers apart: the load gate, paired execution, CEL semantics.

uv run harness.py conformance   run suite/cases.yaml, write results/conformance.json
uv run harness.py checks        adapter checks: activations, scopes, concurrency, startup
uv run harness.py bench         50 first-match rules against 200 parts
uv run harness.py types         contracts to CEL types: route A vs route B, contract inventory
uv run harness.py all
"""

# /// script
# requires-python = ">=3.11"
# dependencies = [
#   "cel-expr-python==0.1.4",
#   "common-expression-language==0.10.0",
#   "cel-python==0.5.0",
#   "protobuf==7.36.2",
#   "grpcio-tools==1.85.4",
#   "pyyaml==6.0.3",
# ]
# ///
# pyright: reportMissingImports=false
from __future__ import annotations

import json
import platform
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))

import suite_loader as suite  # noqa: E402
from adapter import Admitted, Executor, Gate, PrimaryExecutor, ReferenceExecutor, RustExecutor, Scope  # noqa: E402
from errors import ActivationError, CelError, CompileError, EvalError  # noqa: E402

RESULTS = suite.HERE / "results"


class World:
    """The gate, the scopes, the activations and the executors the cases run on."""

    def __init__(self) -> None:
        self.gate = Gate()
        self.scopes = suite.load_scopes(self.gate)
        self.refused_scopes: dict[str, str] = self.scopes.pop("__refused__")  # type: ignore[arg-type]
        self.acts = suite.load_activations()
        self.primary = PrimaryExecutor(self.gate)
        self.rust = RustExecutor()
        self.reference = ReferenceExecutor()

    def env(self) -> str:
        py = f"python {platform.python_version()} {platform.system()} {platform.machine()}"
        return f"{py}; cel-expr-python {self.primary.version}, {self.rust.name} {self.rust.version}, cel-python {self.reference.version}"


# --- one expression on one executor ----------------------------------------------------------------


def judge(expect: dict, run: Any) -> tuple[str, str]:
    """run() returns a value or raises EvalError. Returns (status, detail)."""
    try:
        got = run()
    except EvalError as exc:
        if "eval_error" in expect:
            ok = expect["eval_error"] in ("any", exc.code)
            return ("pass" if ok else "wrong-code"), f"{exc.code}: {exc.message[:80]}"
        return "fail", f"eval error where a value was expected: {exc.code}: {exc.message[:80]}"
    if "eval_error" in expect:
        return "fail", f"no error; got {suite.show(got)}"
    want = suite.decode(expect["value"])
    return (
        ("pass", "") if suite.same(got, want) else ("fail", f"got {suite.show(got)}, want {suite.show(want)}")
    )


def exec_expr(ex: Executor, admitted: Admitted, case: dict, world: World) -> tuple[str, str]:
    scope = admitted.scope
    act = world.acts[case["act"]]
    try:
        program = ex.load(admitted)
        bound = ex.bind(scope, act)
    except CelError as exc:
        return "fail", f"{exc.code}: {exc.message[:80]}"
    return judge(case["expect"], lambda: ex.eval(program, bound))


def exec_rules(
    ex: Executor, admitted: list[tuple[Admitted, dict]], case: dict, world: World
) -> tuple[str, str]:
    act = world.acts[case["act"]]
    scope = admitted[0][0].scope
    try:
        programs = [(ex.load(a), r) for a, r in admitted]
        bound = ex.bind(scope, act)
        hit = next(
            ((r["then"], r.get("from")) for p, r in programs if ex.eval(p, bound) is True), (None, None)
        )
    except EvalError as exc:
        return "fail", f"eval error: {exc.code}: {exc.message[:80]}"
    except CelError as exc:
        return "fail", f"{exc.code}: {exc.message[:80]}"
    want = (case["expect"]["then"], case["expect"].get("from"))
    return ("pass", "") if hit == want else ("fail", f"got {hit}, want {want}")


# --- one case -----------------------------------------------------------------------------------------


def refusal(expect: dict, exc: CompileError) -> tuple[str, str]:
    ok = expect["refused"] in ("any", exc.code)
    return ("pass" if ok else "wrong-code"), f"{exc.code}: {exc.message[:90]}"


def rust_alone_refuses(exprs: list[str], world: World) -> bool:
    """Would the Rust binding on its own have refused the case at load? (parse only)"""
    import cel

    for e in exprs:
        try:
            cel.compile(e)
        except ValueError:
            return True
    return False


def items_of(case: dict) -> list[dict]:
    return case["rules"] if case.get("kind") == "rules" else [{"when": case["expr"], "then": None}]


def returns_of(case: dict) -> str | None:
    return "bool" if case.get("kind") == "rules" else case.get("returns")


def run_gate_case(case: dict, world: World) -> dict:
    scope = world.scopes[case["scope"]]
    exprs = [i["when"] if "when" in i else i["expr"] for i in items_of(case)]
    try:
        for e in exprs:
            world.gate.admit(e, scope, returns_of(case))
    except CompileError as exc:
        status, detail = refusal(case["expect"], exc)
    else:
        status, detail = "fail", "admitted"
    return {
        "layer": "gate",
        "gate": status,
        "detail": detail,
        "rust_alone_refuses": rust_alone_refuses(exprs, world),
    }


def run_paired_case(case: dict, world: World) -> dict:
    scope = world.scopes[case["scope"]]
    items = items_of(case)
    try:
        admitted = (
            [(world.gate.admit(i["when"], scope, returns_of(case)), i) for i in items]
            if case.get("kind") == "rules"
            else [(world.gate.admit(case["expr"], scope, returns_of(case)), case)]
        )
    except CompileError as exc:
        return {
            "layer": "paired",
            "gate": "fail",
            "detail": f"gate refused: {exc.code}: {exc.message[:80]}",
            "runs": {},
        }
    runs = {}
    for ex in (world.primary, world.rust):
        if case.get("kind") == "rules":
            runs[ex.name] = exec_rules(ex, admitted, case, world)
        else:
            runs[ex.name] = exec_expr(ex, admitted[0][0], case, world)
    return {
        "layer": "paired",
        "gate": "pass",
        "detail": "",
        "runs": {k: {"status": s, "detail": d} for k, (s, d) in runs.items()},
    }


def run_semantics_case(case: dict, world: World) -> dict:
    scope = world.scopes[case["scope"]]
    runs = {}
    for ex in (world.primary, world.rust, world.reference):
        try:
            admitted = world.gate.unchecked(case["expr"], scope)
            runs[ex.name] = exec_expr(ex, admitted, case, world)
        except CelError as exc:
            runs[ex.name] = ("fail", f"{exc.code}: {exc.message[:80]}")
    return {"layer": "semantics", "runs": {k: {"status": s, "detail": d} for k, (s, d) in runs.items()}}


def run_case(case: dict, world: World) -> dict:
    if "refused" in case["expect"]:
        return run_gate_case(case, world)
    if case.get("semantics"):
        return run_semantics_case(case, world)
    return run_paired_case(case, world)


def conformance(world: World) -> dict:
    cases = suite.load_cases()
    results = {}
    for case in cases:
        try:
            results[case["id"]] = {"group": case["group"], **run_case(case, world)}
        except CelError as exc:  # a harness fault, shown rather than counted
            results[case["id"]] = {"group": case["group"], "layer": "harness-error", "detail": str(exc)}
    return {
        "cases": [{"id": c["id"], "group": c["group"], "expect": c["expect"]} for c in cases],
        "results": results,
    }


# --- tables ---------------------------------------------------------------------------------------------


def tables(report: dict, world: World) -> str:
    res = report["results"]
    gate = {k: v for k, v in res.items() if v["layer"] == "gate"}
    paired = {k: v for k, v in res.items() if v["layer"] == "paired"}
    sem = {k: v for k, v in res.items() if v["layer"] == "semantics"}
    names = [world.primary.name, world.rust.name]
    out = ["### Load gate (primary checker + profile)", ""]
    refuse_ok = sum(v["gate"] == "pass" for v in gate.values())
    admit_ok = sum(v["gate"] == "pass" for v in paired.values())
    alone = sum(v["rust_alone_refuses"] and v["gate"] == "pass" for v in gate.values())
    out += [
        "| check | result |",
        "|---|---|",
        f"| refuses what it must, with the right code | {refuse_ok}/{len(gate)} |",
        f"| admits what it must | {admit_ok}/{len(paired)} |",
        f"| of the {len(gate)} refusals, the Rust binding alone would refuse (syntax only) | {alone}/{len(gate)} |",
        "",
        "### Paired execution of admitted cases",
        "",
    ]
    out += group_table(paired, names, lambda v, n: v["runs"].get(n, {}).get("status") == "pass") + [""]
    both = sum(all(v["runs"].get(n, {}).get("status") == "pass" for n in names) for v in paired.values())
    out += [
        f"Both runtimes agree and are right on {both}/{len(paired)} admitted cases.",
        "",
        "### CEL semantics (no checker, no profile)",
        "",
    ]
    out += group_table(
        sem, names + [world.reference.name], lambda v, n: v["runs"].get(n, {}).get("status") == "pass"
    )
    return "\n".join(out)


def group_table(rows: dict[str, dict], names: list[str], ok: Any) -> list[str]:
    groups: dict[str, list[dict]] = {}
    for v in rows.values():
        groups.setdefault(v["group"], []).append(v)
    lines = ["| group (cases) | " + " | ".join(names) + " |", "|---|" + "---|" * len(names)]
    for g, vs in groups.items():
        lines.append(
            f"| {g} ({len(vs)}) | "
            + " | ".join(f"{sum(ok(v, n) for v in vs)}/{len(vs)}" for n in names)
            + " |"
        )
    lines.append(
        f"| **all ({len(rows)})** | "
        + " | ".join(f"**{sum(ok(v, n) for v in rows.values())}/{len(rows)}**" for n in names)
        + " |"
    )
    return lines


def differences(report: dict) -> str:
    lines = ["| case | layer | result |", "|---|---|---|"]
    for cid, v in report["results"].items():
        if v["layer"] == "gate" and v["gate"] != "pass":
            lines.append(f"| `{cid}` | gate | {v['gate']}: {v['detail']} |")
        elif v["layer"] == "paired" and (
            v["gate"] != "pass" or any(r["status"] != "pass" for r in v["runs"].values())
        ):
            cells = [
                f"{n[:8]} {r['status']}: {r['detail']}" for n, r in v["runs"].items() if r["status"] != "pass"
            ]
            lines.append(f"| `{cid}` | paired | {v['detail'] or '; '.join(cells)} |".replace("|", "/", 0))
        elif v["layer"] == "semantics" and any(r["status"] != "pass" for r in v["runs"].values()):
            cells = [
                f"{n[:8]} {r['status']}: {r['detail']}" for n, r in v["runs"].items() if r["status"] != "pass"
            ]
            lines.append(f"| `{cid}` | semantics | {'; '.join(cells)} |")
        elif v["layer"] == "harness-error":
            lines.append(f"| `{cid}` | harness | {v['detail']} |")
    return "\n".join(lines)


# --- bench -----------------------------------------------------------------------------------------------

PROCESSES = ["cnc", "fdm", "laser", "sla", "sheet"]
MATERIALS = ["al6061", "al7075", "petg", "steel", "pla", "abs"]
STAGES = ["parts", "detail", "layout", "specify"]


def make_rules(n: int) -> list[str]:
    """n rules reading several fields each; the last always matches, so every part walks the whole list."""
    rules = [
        f'part.process == "{PROCESSES[i % 5]}" && part.material in ["{MATERIALS[i % 6]}", "{MATERIALS[(i + 1) % 6]}"] '
        f'&& stage == "{STAGES[i % 4]}" && iteration == "commit" && part.mass_g < {50 + 10 * i}.0 '
        f'&& part.tags.exists(t, t == "tag{i}")'
        for i in range(n)
    ]
    rules[-1] = "part.count >= 0"
    return rules


def make_parts(n: int) -> list[dict]:
    return [
        {"id": f"p{i}", "process": PROCESSES[i % 5], "operation": "mill", "material": MATERIALS[i % 6],
         "mass_g": 10.0 + i, "count": 1 + i % 7, "tags": [f"tag{i % 50}", "x"]}
        for i in range(n)
    ]  # fmt: skip


def bench(world: World, n_rules: int = 50, n_parts: int = 200, repeats: int = 5) -> list[dict]:
    scope = world.scopes["rule"]
    rules, parts = make_rules(n_rules), make_parts(n_parts)
    version = {
        "id": "v",
        "fast_checks": [],
        "created_at": "2026-03-01T12:00:00Z",
        "tags": [],
        "mass_g": 0.0,
        "revision": 1,
    }
    t_gate = min(timed(lambda: [world.gate.admit(r, scope, "bool") for r in rules]) for _ in range(repeats))
    admitted = [world.gate.admit(r, scope, "bool") for r in rules]
    t_primary = min(timed(lambda: [a.scope.env.compile(a.expr) for a in admitted]) for _ in range(repeats))
    rows = [{"stage": "load gate: primary compile + profile, 50 rules", "ms": round(t_gate * 1000, 1)},
            {"stage": "primary compile alone, 50 rules", "ms": round(t_primary * 1000, 1)}]  # fmt: skip
    for ex in (world.primary, world.rust):
        t_load = min(timed(lambda ex=ex: [ex.load(a) for a in admitted]) for _ in range(repeats))
        programs = [ex.load(a) for a in admitted]
        best, evals, bind_t = 1e9, 0, 0.0
        for _ in range(repeats):
            evals, bind_t, t0 = 0, 0.0, time.perf_counter()
            for part in parts:
                raw = {"stage": "parts", "iteration": "commit", "part": part, "parts": [], "version": version,
                       "policy": {"mode": "ask"}, "project": {"rigor": "standard", "name": "x"}}  # fmt: skip
                b0 = time.perf_counter()
                bound = ex.bind(scope, raw)
                bind_t += time.perf_counter() - b0
                for p in programs:
                    evals += 1
                    if ex.eval(p, bound) is True:
                        break
            best = min(best, time.perf_counter() - t0)
        rows.append({"stage": f"{ex.name}: load {n_rules} admitted rules", "ms": round(t_load * 1000, 1)})
        rows.append({"stage": f"{ex.name}: 200 parts, first match ({evals} evals, bind {round(bind_t * 1000, 1)} ms)",
                     "ms": round(best * 1000, 1), "us_per_eval": round(best * 1e6 / evals, 1)})  # fmt: skip
    return rows


def timed(fn: Any) -> float:
    t0 = time.perf_counter()
    fn()
    return time.perf_counter() - t0


def bench_table(rows: list[dict]) -> str:
    lines = ["| step | time | per eval |", "|---|---|---|"]
    lines += [
        f"| {r['stage']} | {r['ms']} ms | {r.get('us_per_eval', '')} {'µs' if 'us_per_eval' in r else ''} |"
        for r in rows
    ]
    return "\n".join(lines)


def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 else "all"
    RESULTS.mkdir(exist_ok=True)
    world = World()
    env = world.env()
    print(f"# {env}\n")
    if cmd in ("conformance", "all"):
        report = conformance(world)
        (RESULTS / "conformance.json").write_text(json.dumps({"env": env, **report}, indent=1))
        print(
            "## conformance\n\n"
            + tables(report, world)
            + "\n\n### Not passing\n\n"
            + differences(report)
            + "\n"
        )
    if cmd in ("checks", "all"):
        import checks

        print("## adapter checks\n\n" + checks.run(world) + "\n")
    if cmd in ("bench", "all"):
        rows = bench(world)
        (RESULTS / "bench.json").write_text(json.dumps({"env": env, "rows": rows}, indent=1))
        print("## bench\n\n" + bench_table(rows) + "\n")
    if cmd in ("types", "all"):
        import types_check

        print("## types\n\n" + types_check.run(world) + "\n")


if __name__ == "__main__":
    main()
    _ = (ActivationError, Scope)
