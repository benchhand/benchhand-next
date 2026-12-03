# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""``LIMIT_OWNERS`` names every module that registers limits, and only those (ADR-0024; spec 009, FR-071). The
registry imports the listed modules before its first read, so an owner left off the list would leave its limits
unchecked until something else happened to import it."""

from __future__ import annotations

import ast
from collections.abc import Iterator
from pathlib import Path

from benchhand_core.config.limit_owners import LIMIT_OWNERS

REPO_ROOT = Path(__file__).resolve().parents[1]
REGISTRY_MODULES = {"benchhand_core.config", "benchhand_core.config.limits"}
"""Where ``register`` and ``REGISTRY`` are imported from."""
DEFINING_MODULE = "benchhand_core.config.limits"


def _modules() -> Iterator[tuple[str, ast.Module]]:
    for src in sorted(REPO_ROOT.glob("packages/*/src")):
        for path in sorted(src.rglob("*.py")):
            parts = path.relative_to(src).with_suffix("").parts
            name = ".".join(parts[:-1] if parts[-1] == "__init__" else parts)
            yield name, ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def _calls_register(tree: ast.Module) -> bool:
    """Whether the module calls the limits registry's ``register``: ``register(...)`` or ``REGISTRY.register(...)``
    imported from the config package, or ``<alias>.register(...)`` / ``<alias>.REGISTRY.register(...)`` on the
    imported module."""
    functions: set[str] = set()
    registries: set[str] = set()
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module in REGISTRY_MODULES:
            for alias in node.names:
                bound = alias.asname or alias.name
                {"register": functions, "REGISTRY": registries, "limits": modules}.get(alias.name, set()).add(
                    bound
                )
        elif isinstance(node, ast.Import):
            modules.update(
                alias.asname for alias in node.names if alias.name in REGISTRY_MODULES and alias.asname
            )
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Name) and func.id in functions:
            return True
        if (
            isinstance(func, ast.Attribute)
            and func.attr == "register"
            and _is_registry(func.value, registries, modules)
        ):
            return True
    return False


def _is_registry(node: ast.expr, registries: set[str], modules: set[str]) -> bool:
    if isinstance(node, ast.Name):
        return node.id in registries or node.id in modules
    return (
        isinstance(node, ast.Attribute)
        and node.attr == "REGISTRY"
        and isinstance(node.value, ast.Name)
        and (node.value.id in modules)
    )


def test_limit_owners_is_every_module_that_registers_limits() -> None:
    registering = {name for name, tree in _modules() if name != DEFINING_MODULE and _calls_register(tree)}

    assert registering == set(LIMIT_OWNERS)
    assert len(LIMIT_OWNERS) == len(set(LIMIT_OWNERS))


def test_the_scan_finds_each_form_of_the_call() -> None:
    forms = [
        "from benchhand_core.config import register\nregister(x)\n",
        "from benchhand_core.config.limits import register as add\nadd(x)\n",
        "from benchhand_core.config import REGISTRY\nREGISTRY.register(x)\n",
        "from benchhand_core.config import limits\nlimits.register(x)\n",
        "from benchhand_core.config import limits\nlimits.REGISTRY.register(x)\n",
        "import benchhand_core.config.limits as lim\nlim.register(x)\n",
    ]
    others = [
        "def register(x): ...\nregister(x)\n",
        "from benchhand_core.storage.state import register\nregister(x)\n",
        "self.register(schema)\n",
        "from benchhand_core.config import register\n",
    ]

    assert [_calls_register(ast.parse(source)) for source in forms] == [True] * len(forms)
    assert [_calls_register(ast.parse(source)) for source in others] == [False] * len(others)
