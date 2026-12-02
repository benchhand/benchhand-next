# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The call-path rule (spec 011, FR-022, FR-060; research R20; analyze C1): the chain is the only path to a tool.

Two checks make FR-022 more than a statement:

1. An import rule. Walk the imports of the edge packages (the command line in ``packages/benchhand`` and any
   server package) with ``ast``. It fails when an edge module reaches a tool-body module other than through
   ``benchhand_core.middleware``.
2. The registry hands a body only to the chain: no public attribute of ``ToolRegistry`` returns a body.

**Definition of a tool-body module** (FR-060 and R20 leave it open, so the lead ruled on it under bead
bhn-aeb9): a module that supplies the ``bodies`` mapping to ``ToolRegistry.load``, that is, one that contains a
call ``ToolRegistry.load(<bodies>, ...)``, or any module inside the ``benchhand_core.tools`` package, where tool bodies
live. ``benchhand_core.middleware`` is the gate and is never a tool-body module; the walk does not enter it.
The walk is transitive through the in-tree modules, so an edge module that imports a helper which imports a
body module fails too.
"""

from __future__ import annotations

import ast
import dataclasses
from collections import deque
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from benchhand_contracts.models.tool.descriptor_schema import Access
from benchhand_core.middleware import Surface, ToolRegistry
from benchhand_core.middleware.chain import BoundTool
from benchhand_core.middleware.descriptors import ToolDescriptor

REPO_ROOT = Path(__file__).resolve().parent.parent
PACKAGES = REPO_ROOT / "packages"
EDGE_PACKAGES = ("benchhand", "benchhand-server")
"""The edge packages: the command line, and the MCP server once spec 24 adds it. A missing one is skipped."""
GATE = "benchhand_core.middleware"
BODIES_PREFIX = "benchhand_core.tools"

EXCEPTIONS: frozenset[tuple[str, str]] = frozenset(
    {
        # `record migrate` (spec 009, FR-018) stays as it is on main, outside the chain. Spec 46's epic, bhn-m2vc,
        # gives migration a descriptor and a chain route, and removes this entry. No such code imports a tool-body
        # module yet, so the entry is unused today; it stays so the list holds only this one exception.
        ("benchhand.cli", "benchhand_core.record.migrate"),
    }
)


def module_name(root: Path, path: Path) -> str:
    parts = list(path.relative_to(root).with_suffix("").parts)
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def modules_under(packages: Path, only: tuple[str, ...] | None = None) -> dict[str, Path]:
    """Every module in ``<package>/src`` of the packages (or just ``only``), by dotted name."""
    found: dict[str, Path] = {}
    for src in sorted(packages.glob("*/src")):
        if only is not None and src.parent.name not in only:
            continue
        for path in sorted(src.rglob("*.py")):
            found[module_name(src, path)] = path
    return found


def imported_names(name: str, path: Path) -> set[str]:
    """The dotted modules ``path`` imports, relative imports resolved against ``name``. ``from a import b``
    yields ``a`` and ``a.b``, since ``b`` may be a submodule."""
    package = name.split(".") if path.name == "__init__.py" else name.split(".")[:-1]
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = package[: len(package) - (node.level - 1)] if node.level else []
            target = ".".join([*base, *(node.module.split(".") if node.module else [])])
            found.add(target)
            found.update(f"{target}.{alias.name}" for alias in node.names)
    return found


def supplies_bodies(path: Path) -> bool:
    """Whether the module calls ``ToolRegistry.load``: it supplies the ``bodies`` mapping."""
    return any(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "load"
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "ToolRegistry"
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
    )


def _in(name: str, package: str) -> bool:
    return name == package or name.startswith(package + ".")


def tool_body_modules(modules: dict[str, Path]) -> set[str]:
    return {
        name
        for name, path in modules.items()
        if not _in(name, GATE) and (name.startswith(BODIES_PREFIX + ".") or supplies_bodies(path))
    }


def call_path_violations(all_modules: dict[str, Path], edge_modules: dict[str, Path]) -> list[str]:
    """``module -> body module (via ...)`` for each module an edge module reaches that imports a tool-body
    module without going through the gate, minus ``EXCEPTIONS``."""
    bodies = tool_body_modules(all_modules)
    violations: set[str] = set()
    for edge in sorted(edge_modules):
        seen = {edge}
        queue: deque[tuple[str, tuple[str, ...]]] = deque([(edge, ())])
        while queue:
            current, via = queue.popleft()
            for target in sorted(imported_names(current, all_modules[current])):
                if (current, target) in EXCEPTIONS or target in seen or _in(target, GATE):
                    continue
                seen.add(target)
                if target in bodies:
                    violations.add(f"{edge} reaches {target} (via {current})")
                elif target in all_modules:
                    queue.append((target, (*via, target)))
    return sorted(violations)


def test_no_edge_module_reaches_a_tool_body_outside_the_chain() -> None:
    all_modules = modules_under(PACKAGES)
    edge_modules = modules_under(PACKAGES, EDGE_PACKAGES)

    assert "benchhand.cli" in edge_modules  # the walk covers something
    assert call_path_violations(all_modules, edge_modules) == []


def test_the_exception_list_holds_only_record_migrate() -> None:
    assert EXCEPTIONS == {("benchhand.cli", "benchhand_core.record.migrate")}


def _write(root: Path, relative: str, text: str = "") -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


@pytest.fixture
def scratch(tmp_path: Path) -> Path:
    """A scratch tree under ``tmp_path``: a core package with a gate, a body module and a wiring module, and an
    edge package."""
    _write(tmp_path, "core/src/benchhand_core/__init__.py")
    _write(tmp_path, "core/src/benchhand_core/middleware/__init__.py")
    _write(tmp_path, "core/src/benchhand_core/middleware/registry.py", "class ToolRegistry: ...\n")
    _write(tmp_path, "core/src/benchhand_core/tools/__init__.py")
    _write(tmp_path, "core/src/benchhand_core/tools/search.py", "def body(call): ...\n")
    _write(
        tmp_path,
        "core/src/benchhand_core/wiring.py",
        "from benchhand_core.middleware.registry import ToolRegistry\n"
        "REGISTRY = ToolRegistry.load({'a': 1}, defined_flags=(), enabled_flags=())\n",
    )
    _write(tmp_path, "edge/src/edge/__init__.py")
    return tmp_path


def scan(root: Path) -> list[str]:
    return call_path_violations(modules_under(root), modules_under(root, ("edge",)))


def test_the_scratch_edge_that_goes_through_the_gate_is_clean(scratch: Path) -> None:
    _write(scratch, "edge/src/edge/app.py", "from benchhand_core.middleware import registry\n")

    assert scan(scratch) == []


@pytest.mark.parametrize(
    ("source", "target"),
    [
        ("import benchhand_core.tools.search\n", "benchhand_core.tools.search"),
        ("from benchhand_core.tools import search\n", "benchhand_core.tools.search"),
        ("from benchhand_core import wiring\n", "benchhand_core.wiring"),
    ],
)
def test_a_scratch_edge_that_imports_a_tool_body_directly_fails(
    scratch: Path, source: str, target: str
) -> None:
    _write(scratch, "edge/src/edge/app.py", source)

    assert scan(scratch) == [f"edge.app reaches {target} (via edge.app)"]


def test_a_scratch_edge_that_reaches_a_tool_body_through_a_helper_fails(scratch: Path) -> None:
    _write(scratch, "edge/src/edge/app.py", "from . import helper\n")
    _write(scratch, "edge/src/edge/helper.py", "from benchhand_core.tools import search\n")

    assert scan(scratch) == [
        "edge.app reaches benchhand_core.tools.search (via edge.helper)",
        "edge.helper reaches benchhand_core.tools.search (via edge.helper)",
    ]


def test_an_exception_entry_lets_exactly_its_pair_through(
    scratch: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write(scratch, "edge/src/edge/app.py", "from benchhand_core.tools import search\n")
    monkeypatch.setattr(f"{__name__}.EXCEPTIONS", frozenset({("edge.app", "benchhand_core.tools.search")}))

    assert scan(scratch) == []


def _bodies_in(value: object, body: object, seen: set[int] | None = None) -> Iterator[object]:
    """Every reachable object that is ``body``, through containers, dataclasses and object attributes."""
    seen = set() if seen is None else seen
    if id(value) in seen:
        return
    seen.add(id(value))
    if value is body:
        yield value
    children: list[Any] = []
    if isinstance(value, dict):
        children = [*value.keys(), *value.values()]
    elif isinstance(value, (list, tuple, set, frozenset)):
        children = list(value)
    elif dataclasses.is_dataclass(value) and not isinstance(value, type):
        children = [getattr(value, f.name) for f in dataclasses.fields(value)]
    elif hasattr(value, "__dict__") and not isinstance(value, type):
        children = list(vars(value).values())
    for child in children:
        yield from _bodies_in(child, body, seen)


def demo_registry() -> tuple[ToolRegistry, object]:
    def body(call: object) -> None: ...

    descriptor = ToolDescriptor.model_construct(name="demo.tool", access=Access.read)
    return ToolRegistry({"demo.tool": BoundTool(descriptor, body)}, {}), body  # type: ignore[arg-type]


def test_the_scan_finds_a_body_a_getter_would_return() -> None:
    registry, body = demo_registry()

    assert list(_bodies_in(registry._tools_for_chain(), body))  # noqa: SLF001


def _results(registry: ToolRegistry, name: str) -> list[object]:
    """What the public attribute ``name`` returns for each argument it accepts."""
    attribute = getattr(registry, name)
    if not callable(attribute):
        return [attribute]
    results: list[object] = []
    for arguments in ((), (Surface.mcp,), (Surface.cli,), ("demo.tool",)):
        try:
            results.append(attribute(*arguments))
        except (KeyError, TypeError):
            continue
    return results


def test_no_public_registry_attribute_returns_a_body() -> None:
    registry, body = demo_registry()
    public = {name for name in dir(registry) if not name.startswith("_")}

    assert {"view", "schemas", "chain", "load"} <= public
    for name in sorted(public - {"chain", "load"}):  # `chain` is the one handoff: the chain holds the bodies
        for result in _results(registry, name):
            assert not list(_bodies_in(result, body)), f"ToolRegistry.{name} returns a tool body"
