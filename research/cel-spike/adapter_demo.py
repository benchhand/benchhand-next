#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = [
#   "cel-expr-python==0.1.4",
#   "common-expression-language==0.10.0",
#   "cel-python==0.5.0",
#   "protobuf==7.36.2",
#   "pyyaml==6.0.3",
# ]
# ///
"""The adapter in use: one load gate on the primary, then execution on the primary and on Rust."""

# pyright: reportMissingImports=false
from adapter import Gate, PrimaryExecutor, RustExecutor
from errors import CompileError
from suite_loader import load_activations, load_scopes

gate = Gate()
scopes = load_scopes(gate)
scopes.pop("__refused__")
acts = load_activations()
primary, rust = PrimaryExecutor(gate), RustExecutor()

rules = [
    ("gate", "gate_ok", 'version.fast_checks.all(c, c.status == "pass")'),
    ("gate", "gate_ok", 'full_check.status == "pass" && prev_human_gate.approved && (policy.mode == "auto" || answer.present)'),
    ("gate", "gate_ok", 'version.fast_check.all(c, c.status == "pass")'),
    ("decision_gate", "decision_gate_approved", 'decision.approval.channel == "chat"'),
    ("decision_gate", "decision_gate_approved", 'has(decision.approval) && decision.approval.channel == "chat"'),
    ("part", "part_buy", 'part.intent.material_profile.bogus == "x"'),
]  # fmt: skip
print(f"gate: {gate.name} {gate.version}; executors: {primary.name}, {rust.name} {rust.version}")
for scope_name, act, expr in rules:
    scope = scopes[scope_name]
    try:
        admitted = gate.admit(expr, scope, returns="bool")
    except CompileError as exc:
        print(f"  refused at load [{scope_name}] {exc.code}: {exc.message[:60]}   {expr[:50]}")
        continue
    values = [ex.run(ex.load(admitted), acts[act]) for ex in (primary, rust)]
    print(f"  admitted [{scope_name}] primary={values[0]!r} rust={values[1]!r}   {expr[:50]}")
