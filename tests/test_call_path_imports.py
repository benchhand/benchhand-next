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
from collections.abc import Iterator, Mapping
from pathlib import Path
from types import MappingProxyType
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


DYNAMIC_IMPORTS = frozenset({"import_module", "__import__"})


def _parsed(path: Path) -> ast.AST:
    return ast.parse(path.read_text(encoding="utf-8"))


def _literal_dynamic_import(node: ast.Call) -> str | None:
    """The module named by a literal ``importlib.import_module("x")`` or ``__import__("x")`` call, if any."""
    func = node.func
    called = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)
    if called in DYNAMIC_IMPORTS and node.args:
        first = node.args[0]
        if isinstance(first, ast.Constant) and isinstance(first.value, str):
            return first.value
    return None


def imported_names(name: str, path: Path) -> set[str]:
    """The dotted modules ``path`` imports, relative imports resolved against ``name``, and the literal
    ``import_module`` and ``__import__`` calls. ``from a import b`` yields ``a`` and ``a.b``, since ``b`` may be a
    submodule."""
    package = name.split(".") if path.name == "__init__.py" else name.split(".")[:-1]
    found: set[str] = set()
    for node in ast.walk(_parsed(path)):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = package[: len(package) - (node.level - 1)] if node.level else []
            target = ".".join([*base, *(node.module.split(".") if node.module else [])])
            found.add(target)
            found.update(f"{target}.{alias.name}" for alias in node.names)
        elif isinstance(node, ast.Call) and (dynamic := _literal_dynamic_import(node)):
            found.add(dynamic)
    return found


def _registry_names(tree: ast.AST) -> set[str]:
    """The local names bound to ``ToolRegistry``, ``from x import ToolRegistry as R`` aliases included."""
    names = {"ToolRegistry"}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            names.update(a.asname for a in node.names if a.name == "ToolRegistry" and a.asname)
    return names


def supplies_bodies(path: Path) -> bool:
    """Whether the module calls ``ToolRegistry.load``, by any name the class is bound to or through a qualified
    name such as ``registry.ToolRegistry.load``: it supplies the ``bodies`` mapping."""
    tree = _parsed(path)
    names = _registry_names(tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "load":
            owner = node.func.value
            if (isinstance(owner, ast.Name) and owner.id in names) or (
                isinstance(owner, ast.Attribute) and owner.attr == "ToolRegistry"
            ):
                return True
    return False


def _in(name: str, package: str) -> bool:
    return name == package or name.startswith(package + ".")


def tool_body_modules(modules: dict[str, Path]) -> set[str]:
    return {
        name
        for name, path in modules.items()
        if not _in(name, GATE) and (_in(name, BODIES_PREFIX) or supplies_bodies(path))
    }


def _import_path(target: str) -> list[str]:
    """``a.b.c`` as ``a``, ``a.b``, ``a.b.c``: Python runs each package initializer on the way to the leaf. The
    gate stops the path."""
    parts = target.split(".")
    return [dotted for n in range(1, len(parts) + 1) if not _in(dotted := ".".join(parts[:n]), GATE)]


def _bodies_reached(
    current: str, modules: dict[str, Path], bodies: set[str], seen: set[str]
) -> tuple[list[str], list[str]]:
    """The tool-body modules ``current`` imports (a package root only when no module inside it is imported too) and the in-tree modules to walk."""
    hit: list[str] = []
    walk: list[str] = []
    for target in sorted(imported_names(current, modules[current])):
        if (current, target) in EXCEPTIONS:
            continue
        fresh = [step for step in _import_path(target) if step not in seen]
        seen.update(fresh)
        hit.extend(step for step in fresh if step in bodies)
        walk.extend(step for step in fresh if step in modules and step not in bodies)
    return [h for h in hit if not any(o.startswith(h + ".") for o in hit)], walk


def call_path_violations(all_modules: dict[str, Path], edge_modules: dict[str, Path]) -> list[str]:
    """``edge reaches body (via module)`` for each module an edge module reaches, the edge module itself
    included, that supplies or imports a tool-body module without going through the gate, minus
    ``EXCEPTIONS``."""
    bodies = tool_body_modules(all_modules)
    violations: set[str] = set()
    for edge in sorted(edge_modules):
        if edge in bodies:
            violations.add(f"{edge} reaches {edge} (via {edge})")
        seen = {edge}
        queue = deque([edge])
        while queue:
            current = queue.popleft()
            hit, walk = _bodies_reached(current, all_modules, bodies, seen)
            violations.update(f"{edge} reaches {body} (via {current})" for body in hit)
            queue.extend(walk)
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
    """A scratch tree under ``tmp_path``: a core package with a gate (a body import behind it), a body package, a
    wiring module and a bridge package whose initializer imports a body, and an edge package."""
    core = "core/src/benchhand_core"
    _write(tmp_path, f"{core}/__init__.py")
    _write(tmp_path, f"{core}/middleware/__init__.py")
    _write(tmp_path, f"{core}/middleware/registry.py", "class ToolRegistry: ...\n")
    _write(tmp_path, f"{core}/middleware/behind.py", "from benchhand_core.tools import search\n")
    _write(tmp_path, f"{core}/tools/__init__.py")
    _write(tmp_path, f"{core}/tools/search.py", "def body(call): ...\n")
    _write(tmp_path, f"{core}/wiring.py", WIRING)
    _write(tmp_path, f"{core}/bridge/__init__.py", "from benchhand_core.tools import search\n")
    _write(tmp_path, f"{core}/bridge/child.py")
    _write(tmp_path, "edge/src/edge/__init__.py")
    return tmp_path


WIRING = (
    "from benchhand_core.middleware.registry import ToolRegistry\n"
    "REGISTRY = ToolRegistry.load({'a': 1}, defined_flags=(), enabled_flags=())\n"
)


def scan(root: Path) -> list[str]:
    return call_path_violations(modules_under(root), modules_under(root, ("edge",)))


def test_the_scratch_edge_that_goes_through_the_gate_is_clean(scratch: Path) -> None:
    _write(scratch, "edge/src/edge/app.py", "from benchhand_core.middleware import registry, behind\n")

    assert scan(scratch) == []


@pytest.mark.parametrize(
    ("source", "target"),
    [
        ("import benchhand_core.tools.search\n", "benchhand_core.tools.search"),
        ("from benchhand_core.tools import search\n", "benchhand_core.tools.search"),
        ("from benchhand_core import wiring\n", "benchhand_core.wiring"),
        ("import benchhand_core.tools\n", "benchhand_core.tools"),
        (
            "import importlib\nimportlib.import_module('benchhand_core.tools.search')\n",
            "benchhand_core.tools.search",
        ),
        (
            "from importlib import import_module\nimport_module('benchhand_core.wiring')\n",
            "benchhand_core.wiring",
        ),
        ("__import__('benchhand_core.tools.search')\n", "benchhand_core.tools.search"),
        ("import benchhand_core.bridge.child\n", "benchhand_core.bridge.child"),
    ],
    ids=[
        "import",
        "from-import",
        "wiring",
        "package-root",
        "import_module",
        "bare-import_module",
        "__import__",
        "package-initializer",
    ],
)
def test_a_scratch_edge_that_imports_a_tool_body_directly_fails(
    scratch: Path, source: str, target: str
) -> None:
    _write(scratch, "edge/src/edge/app.py", source)

    found = scan(scratch)

    if target.endswith("bridge.child"):  # the initializer Python runs first holds the body import
        assert found == ["edge.app reaches benchhand_core.tools.search (via benchhand_core.bridge)"]
    else:
        assert found == [f"edge.app reaches {target} (via edge.app)"]


@pytest.mark.parametrize(
    "load",
    [
        "from benchhand_core.middleware.registry import ToolRegistry as R\nR.load({})\n",
        "from benchhand_core.middleware import registry\nregistry.ToolRegistry.load({})\n",
        "from benchhand_core.middleware.registry import ToolRegistry\nToolRegistry.load({})\n",
    ],
    ids=["aliased", "qualified", "plain"],
)
def test_an_edge_module_that_supplies_bodies_is_itself_a_tool_body_module(scratch: Path, load: str) -> None:
    _write(scratch, "edge/src/edge/app.py", load)

    assert scan(scratch) == ["edge.app reaches edge.app (via edge.app)"]


def test_a_tool_body_module_is_also_found_when_the_package_root_defines_it(scratch: Path) -> None:
    _write(scratch, "core/src/benchhand_core/tools/__init__.py", "def body(call): ...\n")
    _write(scratch, "edge/src/edge/app.py", "from benchhand_core import tools\n")

    assert scan(scratch) == ["edge.app reaches benchhand_core.tools (via edge.app)"]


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
    _write(scratch, "edge/src/edge/app.py", "import benchhand_core.tools.search\n")
    monkeypatch.setattr(f"{__name__}.EXCEPTIONS", frozenset({("edge.app", "benchhand_core.tools.search")}))

    assert scan(scratch) == []


def _children(value: object) -> list[Any]:
    if isinstance(value, Mapping):  # dicts and mapping proxies
        return [*value.keys(), *value.values()]
    if isinstance(value, (list, tuple, set, frozenset)):
        return list(value)
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return [getattr(value, f.name) for f in dataclasses.fields(value)]
    if hasattr(value, "__dict__") and not isinstance(value, type):
        return list(vars(value).values())
    return []


def _bodies_in(value: object, body: object, seen: set[int] | None = None) -> Iterator[object]:
    """Every reachable object that is ``body``, through mappings, containers, dataclasses and attributes."""
    seen = set() if seen is None else seen
    if id(value) in seen:
        return
    seen.add(id(value))
    if value is body:
        yield value
    for child in _children(value):
        yield from _bodies_in(child, body, seen)


def demo_registry() -> tuple[ToolRegistry, object]:
    def body(call: object) -> None: ...

    descriptor = ToolDescriptor.model_construct(name="demo.tool", access=Access.read)
    return ToolRegistry({"demo.tool": BoundTool(descriptor, body)}, {}), body  # type: ignore[arg-type]


def test_the_scan_finds_a_body_a_getter_would_return() -> None:
    registry, body = demo_registry()

    assert list(_bodies_in(registry._tools_for_chain(), body))  # noqa: SLF001
    assert list(_bodies_in(MappingProxyType({"demo.tool": [body]}), body))


HANDOFF = frozenset({"chain", "load"})
"""`chain` is the one handoff: the chain holds the bodies (FR-060). `load` builds a registry."""


def _calls(attribute: Any) -> list[object]:
    """What a public method returns for each argument shape it accepts."""
    results: list[object] = []
    for arguments in ((), (Surface.mcp,), (Surface.cli,), ("demo.tool",)):
        try:
            results.append(attribute(*arguments))
        except (KeyError, TypeError):
            continue
    return results


def _protocol_results(registry: object) -> list[object]:
    """What iterating over the registry and indexing it return, when its type supports either."""
    results: list[object] = []
    if hasattr(type(registry), "__iter__"):
        results.append(list(iter(registry)))  # type: ignore[call-overload]
    if hasattr(type(registry), "__getitem__"):
        results.extend(registry[key] for key in ("demo.tool", 0))  # type: ignore[index]
    return results


def registry_leaks(registry: object, body: object) -> list[str]:
    """The public attributes, methods' results and protocols of ``registry`` that hand out ``body``. The
    attribute's identity is checked before it is called."""
    leaks: list[str] = []
    for name in sorted(n for n in dir(registry) if not n.startswith("_") and n not in HANDOFF):
        attribute = getattr(registry, name)
        if list(_bodies_in(attribute, body)):  # before any call: the attribute may be the body itself
            leaks.append(name)
        elif callable(attribute) and any(list(_bodies_in(r, body)) for r in _calls(attribute)):
            leaks.append(name)
    if any(list(_bodies_in(result, body)) for result in _protocol_results(registry)):
        leaks.append("__iter__/__getitem__")
    return leaks


def test_no_public_registry_attribute_returns_a_body() -> None:
    registry, body = demo_registry()

    assert {"view", "schemas", "chain", "load"} <= {n for n in dir(registry) if not n.startswith("_")}
    assert registry_leaks(registry, body) == []


class _Iterable:
    def __init__(self, body: object) -> None:
        self._body = body

    def __iter__(self) -> Iterator[object]:
        return iter([self._body])


class _Indexable:
    def __init__(self, body: object) -> None:
        self._body = body

    def __getitem__(self, key: object) -> object:
        return self._body


class _Attribute:
    def __init__(self, body: object) -> None:
        self.runner = body  # a callable body: calling it must not be what finds it


class _Proxy:
    def __init__(self, body: object) -> None:
        self.bodies = MappingProxyType({"demo.tool": body})


class _Getter:
    def __init__(self, body: object) -> None:
        self._body = body

    def tools(self) -> dict[str, object]:
        return {"demo.tool": self._body}


@pytest.mark.parametrize(
    ("fake", "leak"),
    [
        (_Attribute, "runner"),
        (_Proxy, "bodies"),
        (_Getter, "tools"),
        (_Iterable, "__iter__/__getitem__"),
        (_Indexable, "__iter__/__getitem__"),
    ],
)
def test_the_check_finds_each_way_a_registry_could_hand_out_a_body(fake: type, leak: str) -> None:
    def body(call: object) -> None:
        raise AssertionError("the check must not call a body")

    assert registry_leaks(fake(body), body) == [leak]
