"""Loads the suite: scopes, activations, cases. Shared by the harness and the adapter checks."""

# pyright: reportMissingImports=false
from __future__ import annotations

import copy
import datetime as dt
import json
import math
from pathlib import Path
from typing import Any

import yaml
from adapter import Gate, Scope
from schema_types import build_scope

HERE = Path(__file__).parent
SCHEMA_DIR = HERE.parents[1] / "packages/benchhand-contracts/src/benchhand_contracts/schemas"
EXAMPLE_DIR = HERE.parents[1] / "packages/benchhand-contracts/src/benchhand_contracts/examples"


def load_scopes(gate: Gate) -> dict[str, Scope]:
    """Every scope that builds. A scope that must be refused is in `refused_scopes`."""
    from errors import ScopeError

    specs = yaml.safe_load((HERE / "suite/scopes.yaml").read_text())
    scopes, refused = {}, {}
    for name, spec in specs.items():
        try:
            scopes[name] = gate.scope(build_scope(name, spec, HERE, SCHEMA_DIR))
        except ScopeError as exc:
            refused[name] = exc.code
    scopes["__refused__"] = refused  # type: ignore[assignment]
    return scopes


def _example(contract: str, where: dict[str, Any]) -> dict[str, Any]:
    cases = json.loads((EXAMPLE_DIR / f"{contract}.examples.json").read_text())["cases"]
    for case in cases:
        for inst in case.get("valid", []):
            if all(inst.get(k) == v for k, v in where.items()):
                return copy.deepcopy(inst)
    raise KeyError(f"no valid example of {contract} with {where}")


def _resolve(value: Any) -> Any:
    """{$example: contract, $where: {...}, $set: {...}} reads a published example and overrides keys.
    A $set value of $drop removes the key."""
    if isinstance(value, dict) and "$example" in value:
        inst = _example(value["$example"], value.get("$where", {}))
        for key, new in value.get("$set", {}).items():
            if new == "$drop":
                inst.pop(key, None)
            else:
                inst[key] = new
        return inst
    if isinstance(value, dict):
        return {k: _resolve(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_resolve(v) for v in value]
    return value


def load_activations() -> dict[str, dict[str, Any]]:
    raw = yaml.safe_load((HERE / "suite/activations.yaml").read_text())
    return {name: _resolve(act) for name, act in raw.items()}


def load_cases() -> list[dict[str, Any]]:
    return yaml.safe_load((HERE / "suite/cases.yaml").read_text())


# --- expected values ---------------------------------------------------------------------------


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
