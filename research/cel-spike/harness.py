#!/usr/bin/env -S uv run --script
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
"""CEL runtime spike harness.

uv run harness.py conformance   run suite/cases.yaml on every runtime, write results/conformance.json
uv run harness.py bench         time compile and eval: 50 first-match rules against 200 parts
uv run harness.py types         contracts -> CEL types: both routes, and the real policy schema
uv run harness.py all
"""

# pyright: reportMissingImports=false
from __future__ import annotations

import datetime as dt
import json
import math
import platform
import sys
import time
from pathlib import Path
from typing import Any

import yaml

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))

from adapter import CelError, CompileError, EvalError, Runtime, runtimes  # noqa: E402
from schema_types import load_scope  # noqa: E402

SCHEMAS = HERE / "typespec" / "out" / "json-schema"
SCOPE_FILES = {
    "gate": "GateActivation.json",
    "void": "VoidActivation.json",
    "rule": "RuleActivation.json",
    "scratch": "ScratchActivation.json",
}
RESULTS = HERE / "results"


def scopes() -> dict[str, Any]:
    return {name: load_scope(SCHEMAS / f) for name, f in SCOPE_FILES.items()}


# --- value comparison ----------------------------------------------------------------------------


def decode(expected: Any) -> Any:
    if isinstance(expected, dict) and "timestamp" in expected:
        return dt.datetime.fromisoformat(expected["timestamp"].replace("Z", "+00:00"))
    if isinstance(expected, dict) and "duration_s" in expected:
        return dt.timedelta(seconds=expected["duration_s"])
    if isinstance(expected, dict) and "double" in expected:
        return {"inf": math.inf, "-inf": -math.inf, "nan": math.nan}[expected["double"]]
    if isinstance(expected, list):
        return [decode(v) for v in expected]
    return expected


def same(got: Any, want: Any) -> bool:
    """Equality that tells bool, int and float apart."""
    if type(got) is not type(want):
        return False
    if isinstance(want, list):
        return len(got) == len(want) and all(same(g, w) for g, w in zip(got, want, strict=True))
    if isinstance(want, float) and math.isnan(want):
        return math.isnan(got)
    return got == want


def show(value: Any) -> str:
    return f"{type(value).__name__}:{value!r}"[:80]


# --- running one case ----------------------------------------------------------------------------


def run_expr(rt: Runtime, case: dict, types: Any, activation: dict) -> tuple[str, str]:
    """Return (status, detail). status: pass | fail-value | fail-error | late-error | no-error."""
    expect = case["expect"]
    try:
        program = rt.compile(case["expr"], types, returns=case.get("returns"))
    except CompileError as exc:
        if "compile_error" in expect:
            want = expect["compile_error"]
            return (
                "pass" if want in ("any", exc.code) else "pass-wrong-code"
            ), f"{exc.code}: {exc.message[:90]}"
        return "fail-error", f"compile error where a value was expected: {exc.code}: {exc.message[:90]}"
    try:
        got = rt.eval(program, activation)
    except EvalError as exc:
        if "compile_error" in expect:
            return "late-error", f"failed only at eval: {exc.code}: {exc.message[:80]}"
        if "eval_error" in expect:
            want = expect["eval_error"]
            return (
                "pass" if want in ("any", exc.code) else "pass-wrong-code"
            ), f"{exc.code}: {exc.message[:90]}"
        return "fail-error", f"eval error where a value was expected: {exc.code}: {exc.message[:90]}"
    if "compile_error" in expect:
        return "no-error", f"compiled and evaluated to {show(got)}"
    if "eval_error" in expect:
        return "no-error", f"no error; got {show(got)}"
    return (
        ("pass", "")
        if same(got, decode(expect["value"]))
        else ("fail-value", f"got {show(got)}, want {show(decode(expect['value']))}")
    )


def run_rules(rt: Runtime, case: dict, types: Any, activation: dict) -> tuple[str, str]:
    expect = case["expect"]
    programs = []
    try:
        for rule in case["rules"]:
            programs.append((rt.compile(rule["when"], types, returns="bool"), rule["then"]))
    except CompileError as exc:
        if "compile_error" in expect:
            return (
                "pass" if expect["compile_error"] in ("any", exc.code) else "pass-wrong-code"
            ), f"{exc.code}: {exc.message[:90]}"
        return "fail-error", f"compile error: {exc.code}: {exc.message[:90]}"
    if "compile_error" in expect:
        return "late-error", "the bad rule compiled; it would fail on a part that reaches it"
    try:
        then = next((t for p, t in programs if rt.eval(p, activation) is True), None)
    except EvalError as exc:
        return "fail-error", f"eval error: {exc.code}: {exc.message[:90]}"
    return ("pass", "") if then == expect["then"] else ("fail-value", f"got {then}, want {expect['then']}")


def conformance(rts: list[Runtime]) -> dict:
    cases = yaml.safe_load((HERE / "suite" / "cases.yaml").read_text())
    acts = yaml.safe_load((HERE / "suite" / "activations.yaml").read_text())
    scope_types = scopes()
    results: dict[str, dict[str, dict]] = {rt.name: {} for rt in rts}
    for rt in rts:
        for case in cases:
            run = run_rules if case.get("kind") == "rules" else run_expr
            try:
                status, detail = run(rt, case, scope_types[case["scope"]], acts[case["act"]])
            except CelError as exc:  # an adapter bug would surface here, not in the table
                status, detail = "harness-error", str(exc)
            except Exception as exc:  # noqa: BLE001 - record a binding crash as a result
                status, detail = "fail-error", f"{type(exc).__name__}: {str(exc)[:90]}"
            results[rt.name][case["id"]] = {"status": status, "detail": detail, "group": case["group"]}
    return {"cases": [{k: c[k] for k in ("id", "group", "expect")} for c in cases], "results": results}


def summarize(report: dict, rts: list[Runtime]) -> str:
    groups: dict[str, list[str]] = {}
    for c in report["cases"]:
        groups.setdefault(c["group"], []).append(c["id"])
    names = [rt.name for rt in rts]
    lines = ["| group (cases) | " + " | ".join(names) + " |", "|---|" + "---|" * len(names)]
    for g, ids in groups.items():
        row = [f"{g} ({len(ids)})"]
        for n in names:
            ok = sum(report["results"][n][i]["status"] == "pass" for i in ids)
            row.append(f"{ok}/{len(ids)}")
        lines.append("| " + " | ".join(row) + " |")
    total = len(report["cases"])
    row = [f"**all ({total})**"] + [
        f"**{sum(r['status'] == 'pass' for r in report['results'][n].values())}/{total}**" for n in names
    ]
    lines.append("| " + " | ".join(row) + " |")
    return "\n".join(lines)


def differences(report: dict, rts: list[Runtime]) -> str:
    names = [rt.name for rt in rts]
    lines = ["| case | " + " | ".join(names) + " |", "|---|" + "---|" * len(names)]
    for c in report["cases"]:
        cells = [report["results"][n][c["id"]] for n in names]
        if len({x["status"] for x in cells}) > 1 or any(x["status"] != "pass" for x in cells):
            lines.append(
                f"| `{c['id']}` | "
                + " | ".join(f"{x['status']}: {x['detail']}".replace("|", "/") for x in cells)
                + " |"
            )
    return "\n".join(lines)


# --- bench ---------------------------------------------------------------------------------------

PROCESSES = ["cnc", "fdm", "laser", "sla", "sheet"]
MATERIALS = ["al6061", "al7075", "petg", "steel", "pla", "abs"]
STAGES = ["parts", "detail", "layout", "specify"]


def make_rules(n: int) -> list[dict]:
    """n rules; every rule reads several fields, as the dispatch and checks tables would."""
    rules = []
    for i in range(n):
        p, m, s = PROCESSES[i % 5], MATERIALS[i % 6], STAGES[i % 4]
        rules.append(
            {
                "when": f'part.process == "{p}" && part.material in ["{m}", "{MATERIALS[(i + 1) % 6]}"] '
                f'&& stage == "{s}" && iteration == "commit" && part.mass_g < {50 + 10 * i}.0 '
                f'&& part.tags.exists(t, t == "tag{i}")',
                "then": [f"check_{i}"],
            }
        )
    rules[-1]["when"] = "part.count >= 0"  # the last rule always matches, so every part walks the whole list
    return rules


def make_parts(n: int) -> list[dict]:
    return [
        {
            "id": f"p{i}",
            "process": PROCESSES[i % 5],
            "operation": "mill",
            "material": MATERIALS[i % 6],
            "mass_g": 10.0 + i,
            "count": 1 + i % 7,
            "tags": [f"tag{i % 50}", "x"],
        }
        for i in range(n)
    ]


def bench(rts: list[Runtime], n_rules: int = 50, n_parts: int = 200, repeats: int = 5) -> list[dict]:
    """Per runtime: compile 50 rules, then for each of 200 parts walk the list to the first match.
    `bind_ms` is the activation conversion for the 200 parts, counted inside `eval_ms_total`."""
    types = load_scope(SCHEMAS / "RuleActivation.json")
    rules, parts = make_rules(n_rules), make_parts(n_parts)
    version = {
        "id": "v",
        "fast_checks": [],
        "created_at": "2026-03-01T12:00:00Z",
        "tags": [],
        "mass_g": 0.0,
        "revision": 1,
    }
    out = []
    for rt in rts:
        compile_t, eval_t, bind_t, evals = [], [], [], 0
        for _ in range(repeats):
            t0 = time.perf_counter()
            programs = [rt.compile(r["when"], types, returns="bool") for r in rules]
            compile_t.append(time.perf_counter() - t0)
            t0 = time.perf_counter()
            evals, bind = 0, 0.0
            for part in parts:
                raw = {
                    "stage": "parts",
                    "iteration": "commit",
                    "part": part,
                    "parts": [],
                    "version": version,
                    "policy": {"mode": "ask"},
                }
                b0 = time.perf_counter()
                act = rt.bind(types, raw)
                bind += time.perf_counter() - b0
                for prog in programs:
                    evals += 1
                    if rt.eval(prog, act) is True:
                        break
            eval_t.append(time.perf_counter() - t0)
            bind_t.append(bind)
        c, e = min(compile_t), min(eval_t)
        out.append(
            {
                "runtime": rt.name,
                "rules": n_rules,
                "parts": n_parts,
                "evals": evals,
                "compile_ms_total": round(c * 1000, 1),
                "compile_ms_per_rule": round(c * 1000 / n_rules, 2),
                "eval_ms_total": round(e * 1000, 1),
                "eval_us_per_eval": round(e * 1e6 / evals, 1),
                "bind_ms": round(min(bind_t) * 1000, 1),
            }
        )
    return out


def bench_table(rows: list[dict]) -> str:
    lines = [
        "| runtime | compile 50 rules | per rule | 200 parts, first match (evals) | per eval | of which bind (200) |",
        "|---|---|---|---|---|---|",
    ]
    for r in rows:
        lines.append(
            f"| {r['runtime']} | {r['compile_ms_total']} ms | {r['compile_ms_per_rule']} ms | "
            f"{r['eval_ms_total']} ms ({r['evals']}) | {r['eval_us_per_eval']} µs | {r['bind_ms']} ms |"
        )
    return "\n".join(lines)


# --- types ---------------------------------------------------------------------------------------


def types_report() -> str:
    import types_check

    return types_check.run(SCHEMAS, HERE)


def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 else "all"
    RESULTS.mkdir(exist_ok=True)
    rts = runtimes()
    env = f"python {platform.python_version()} {platform.system()} {platform.machine()}; " + ", ".join(
        f"{r.name} {r.version}" for r in rts
    )
    print(f"# {env}\n")
    if cmd in ("conformance", "all"):
        report = conformance(rts)
        (RESULTS / "conformance.json").write_text(json.dumps({"env": env, **report}, indent=1))
        print(
            "## conformance\n\n"
            + summarize(report, rts)
            + "\n\n## not passing, per case\n\n"
            + differences(report, rts)
            + "\n"
        )
    if cmd in ("bench", "all"):
        rows = bench(rts)
        (RESULTS / "bench.json").write_text(json.dumps({"env": env, "rows": rows}, indent=1))
        print("## bench\n\n" + bench_table(rows) + "\n")
    if cmd in ("types", "all"):
        print("## types\n\n" + types_report() + "\n")


if __name__ == "__main__":
    main()
