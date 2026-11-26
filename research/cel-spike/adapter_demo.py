#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = [
#   "cel-expr-python==0.1.4",
#   "common-expression-language==0.10.0",
#   "cel-python==0.5.0",
#   "protobuf==7.36.2",
# ]
# ///
"""The adapter in use: one load step, one evaluation step, on both finalists."""

# pyright: reportMissingImports=false
from pathlib import Path

from adapter import CelExprRuntime, CompileError, RustRuntime
from schema_types import load_scope

HERE = Path(__file__).parent
types = load_scope(HERE / "typespec/out/json-schema/GateActivation.json")
activation = {
    "version": {
        "id": "v3",
        "fast_checks": [{"id": "form_check", "status": "pass"}],
        "created_at": "2026-03-01T12:00:00Z",
        "tags": [],
        "mass_g": 1.0,
        "revision": 3,
    },
    "full_check": {"id": "full", "status": "pass"},
    "prev_human_gate": {"approved": True},
    "policy": {"mode": "ask"},
    "answer": {"present": True},
}
requires = [
    'version.fast_checks.all(c, c.status == "pass")',
    'full_check.status == "pass" && prev_human_gate.approved && (policy.mode == "auto" || answer.present)',
    'version.fast_check.all(c, c.status == "pass")',  # the typo
]
for runtime in (CelExprRuntime(), RustRuntime()):
    print(f"{runtime.name} {runtime.version} (compile() proves: {runtime.checks_types})")
    for expr in requires:
        try:
            program = runtime.compile(expr, types, returns="bool")
        except CompileError as exc:
            print(f"  load  FAIL  {exc.code}: {exc.message[:70]}")
            continue
        print(f"  load  ok    eval -> {runtime.eval(program, activation)!r}   {expr[:50]}")
