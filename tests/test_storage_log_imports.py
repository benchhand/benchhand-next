# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""No production code constructs a storage log yet (spec 003, FR-065; bead bhn-mol-9jv.10).

`benchhand_core.storage.logs` (`StorageLog`, `create_log`) has no import site outside `benchhand_core/storage/`
and the tests. The log writer's scrub is the rules of a finding, and the first caller lands with its own review:
it adds itself to `ALLOWED` here, with the bead that reviewed it.

An import site is any `import` of the module, any `from` import of it or of its names through
`benchhand_core.storage`, a relative import that resolves to either, or a string that names the module, as
`importlib.import_module` takes it or as a path to its file. A name that a storage module binds to the log writer,
its names or its module, through any chain of storage modules, aliases and assignments (`storage_bindings`, a
fixed point), counts as the log's name: taking it from that module is an import site too, and so is any attribute
or string that names `StorageLog` or `create_log` (`storage.StorageLog`, `getattr(state, "create_log")`). A dynamic import, `__import__`,
`importlib.import_module`, `importlib.util.find_spec` or `importlib.util.resolve_name`, is one too when its literal
arguments resolve to the module or to its names through the package, or when any argument that decides the module
is no literal, unless `COMPUTED` lists that call as reviewed; so is any other use of one of those functions, bound
to a new name, passed on, or named by a string (`getattr(importlib, "import_module")`), which hides its calls. A
relative `__import__` resolves against the package its `globals` names, as Python's own resolution does: the
calling module's for none or `globals()`, a literal dict's `__package__` or `__name__`; any other `globals`, or a
`locals` that is no literal, is a site. The walk reads every Python file of the repository with `ast`, but the
prototype in `reference/`, the tests and the installed environments.
"""

from __future__ import annotations

import ast
import os
from collections.abc import Iterator, Mapping
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
MODULE = "benchhand_core.storage.logs"
PACKAGE = "benchhand_core.storage"
NAMES = frozenset({"StorageLog", "create_log", "logs", "*"})
"""What a `from benchhand_core.storage import ...` may not take: the log's names, the module, or everything."""
WRITER = frozenset({"StorageLog", "create_log"})
"""The log writer's own names: an attribute or a string that names one is a site wherever it is read, since a
module import followed by an attribute (`storage.StorageLog`) or a `getattr` reaches the writer too."""
SKIPPED = frozenset({".git", ".venv", "node_modules", "__pycache__", "reference", "tests", ".beads"})
"""Folders the walk doesn't enter: version control, installed environments, the prototype and every test folder."""
ALLOWED: frozenset[str] = frozenset()
"""Files outside `benchhand_core/storage/` allowed to import the log writer, relative to the repository."""
DYNAMIC = frozenset({"__import__", "import_module", "find_spec", "resolve_name"})
"""The functions that import a module, or find or name one to import, by a name given at run time."""
MODULE_PATH = MODULE.replace(".", "/")
"""The module's file, as a path names it (`spec_from_file_location`)."""
COMPUTED: dict[tuple[str, str], str] = {
    ("packages/benchhand-core/src/benchhand_core/config/limits.py", "owner"): (
        "each owner `LIMIT_OWNERS` lists, a tuple of string literals, which the string check reads"
    ),
    ("packages/benchhand-core/src/benchhand_core/middleware/validation.py", "module_name"): (
        "a generated contract model's module, always below `benchhand_contracts.models`"
    ),
    ("tools/gen/contracts_gen/tools.py", "f'{package}.{DESCRIPTOR_MODULE}'"): (
        "the descriptor module of a generated models package the generator loads from its own folder"
    ),
    ("tools/probe/probe.py", "name"): "each of a literal tuple of the MCP SDK's modules",
}
"""Reviewed dynamic imports whose module name is computed, by file and the argument's source, with why none can
be the log writer. Another computed call, in these files too, is an import site."""


def python_files(root: Path) -> Iterator[Path]:
    """Each Python file below `root`, but in a skipped folder or in `benchhand_core/storage/` itself."""
    for folder, folders, files in os.walk(root):
        folders[:] = sorted(name for name in folders if name not in SKIPPED)
        here = Path(folder)
        if here.parts[-2:] == ("benchhand_core", "storage"):
            folders[:] = []
            continue
        yield from (here / name for name in sorted(files) if name.endswith(".py"))


def _package(root: Path, path: Path) -> list[str]:
    """The dotted package `path` lies in, from the `src` folder above it (or `root`)."""
    parts = path.relative_to(root).parent.parts
    return list(parts[parts.index("src") + 1 :] if "src" in parts else parts)


def _absolute(node: ast.ImportFrom, package: list[str]) -> str:
    if node.level == 0:
        return node.module or ""
    base = package[: len(package) - node.level + 1] if node.level <= len(package) else []
    return ".".join([*base, *([node.module] if node.module else [])])


def _imports_log(node: ast.AST, package: list[str], bindings: Bindings) -> bool:
    if isinstance(node, ast.Import):
        return any(_is_log(alias.name) for alias in node.names)
    if isinstance(node, ast.ImportFrom):
        module = _absolute(node, package)
        if module == "importlib" and any(alias.name in DYNAMIC and alias.asname for alias in node.names):
            return True  # a dynamic importer bound to another name hides its calls
        return _logs_module(module, {alias.name for alias in node.names}, bindings)
    if isinstance(node, ast.Attribute):
        return node.attr in WRITER  # `storage.StorageLog` after `import benchhand_core.storage as storage`
    if not (isinstance(node, ast.Constant) and isinstance(node.value, str)):
        return False
    return MODULE in node.value or MODULE_PATH in node.value or node.value in DYNAMIC | WRITER


def _logs_module(module: str, names: set[str] | None, bindings: Bindings) -> bool:
    """Whether importing `module`, taking `names` from it (None: names no literal gives), imports the log: the
    module itself, a name `module` binds to the log writer (`bindings`), or the log module as a submodule."""
    if _is_log(module):
        return True
    held = bindings.get(module, frozenset()) | (NAMES if module == PACKAGE else frozenset())
    if names is None:
        return bool(held)
    return bool(names & held) or ("*" in names and bool(held)) or any(_is_log(f"{module}.{n}") for n in names)


def _is_log(module: str) -> bool:
    return module == MODULE or module.startswith(f"{MODULE}.")


Bindings = Mapping[str, frozenset[str]]
"""For each storage module, the names it binds to the log writer, its names or its module."""
_Edge = tuple[str, str, str, str]
"""A binding in a storage module: (module, local name, source module, source name). The source name is `""` for
the source module itself and `*` for a star import."""


def _in_storage(path: Path) -> bool:
    parts = path.parts
    return any(parts[index : index + 2] == ("benchhand_core", "storage") for index in range(len(parts) - 1))


def storage_files(root: Path) -> Iterator[Path]:
    """Each Python file below a `benchhand_core/storage/` folder of `root`, outside the skipped folders."""
    for folder, folders, files in os.walk(root):
        folders[:] = sorted(name for name in folders if name not in SKIPPED)
        if _in_storage(Path(folder)):
            yield from (Path(folder) / name for name in sorted(files) if name.endswith(".py"))


def _base_name(node: ast.expr) -> str | None:
    """The name an expression reads, through attributes: `logs` for `logs.StorageLog`; None for anything else."""
    while isinstance(node, ast.Attribute):
        node = node.value
    return node.id if isinstance(node, ast.Name) else None


def _node_edges(node: ast.AST, module: str, package: list[str]) -> Iterator[_Edge]:
    if isinstance(node, ast.Import):
        yield from ((module, alias.asname, alias.name, "") for alias in node.names if alias.asname)
    elif isinstance(node, ast.ImportFrom):
        source = _absolute(node, package)
        for alias in node.names:
            yield module, alias.asname or alias.name, source, alias.name
    elif isinstance(node, ast.Assign | ast.AnnAssign) and node.value is not None:
        name = _base_name(node.value)
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        if name is not None:
            yield from (
                (module, target.id, module, name) for target in targets if isinstance(target, ast.Name)
            )


def _edges(root: Path, path: Path) -> Iterator[_Edge]:
    package = _package(root, path)
    module = ".".join(package if path.stem == "__init__" else [*package, path.stem])
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"), filename=str(path))):
        yield from _node_edges(node, module, package)


def _bound(edge: _Edge, bound: dict[str, set[str]]) -> set[str]:
    """The names `edge` binds to the log writer, given what each module binds so far."""
    _, local, source, name = edge
    held = bound.get(source, set())
    if name == "*":
        # Every name, a private one too: a private `__all__` can re-export it (bhn-gqey.3 P2), so over-count.
        return set(held) | (set(NAMES) if _is_log(source) else set())
    if _is_log(source) or (name and _is_log(f"{source}.{name}")) or name in held:
        return {local}
    return set()


def storage_bindings(root: Path) -> Bindings:
    """What each storage module below `root` binds to the log writer, followed through every chain of
    re-exports, aliases and assignments to a fixed point. A name a module takes from the log module is bound."""
    edges = [edge for path in storage_files(root) for edge in _edges(root, path)]
    bound: dict[str, set[str]] = {}
    changed = True
    while changed:
        changed = False
        for edge in edges:
            names = _bound(edge, bound) - bound.setdefault(edge[0], set())
            if names:
                bound[edge[0]] |= names
                changed = True
    return {module: frozenset(names) for module, names in bound.items() if names}


def _literal(node: ast.expr | None) -> str | None:
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def _literal_names(node: ast.expr | None) -> set[str] | None:
    """The names a `fromlist` literal holds; an empty set for none; None when it is no literal."""
    if node is None or (isinstance(node, ast.Constant) and node.value is None):
        return set()
    if isinstance(node, ast.List | ast.Tuple | ast.Set):
        names = [_literal(item) for item in node.elts]
        return None if None in names else {name for name in names if name is not None}
    return None


def _argument(call: ast.Call, index: int, keyword: str) -> ast.expr | None:
    if len(call.args) > index:
        return call.args[index]
    return next((item.value for item in call.keywords if item.arg == keyword), None)


def _relative(name: str, level: int, package: list[str]) -> str:
    base = package[: len(package) - level + 1] if level <= len(package) else []
    return ".".join([*base, *([name] if name else [])])


def _scope_call(node: ast.expr, scope: str) -> bool:
    """Whether `node` is a bare `globals()` or `locals()` call, which names the calling module's own scope."""
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == scope
        and not node.args
        and not node.keywords
    )


def _literal_dict(node: ast.expr) -> dict[str, str] | None:
    """A dict literal whose keys and values are all string literals; None for any other node."""
    if not isinstance(node, ast.Dict):
        return None
    keys = [_literal(key) for key in node.keys]
    values = [_literal(value) for value in node.values]
    if None in keys or None in values:
        return None
    return {
        key: value for key, value in zip(keys, values, strict=True) if key is not None and value is not None
    }


def _globals_package(node: ast.expr | None, package: list[str]) -> list[str] | None:
    """The package a relative `__import__` resolves against, as Python works it out from its `globals`: the calling
    module's own for none, `None` or `globals()`; a literal dict's `__package__`, else its `__name__` (itself when
    the dict has a `__path__`, else its parent). None, an import site, for any other `globals`."""
    if (
        node is None
        or (isinstance(node, ast.Constant) and node.value is None)
        or _scope_call(node, "globals")
    ):
        return package
    scope = _literal_dict(node)
    if scope is None:
        return None
    if "__package__" in scope:
        return scope["__package__"].split(".")
    if "__name__" in scope:
        parts = scope["__name__"].split(".")
        return parts if "__path__" in scope else parts[:-1]
    return None


def _literal_locals(node: ast.expr | None) -> bool:
    """Whether an `__import__` call's `locals` is none, `None`, `locals()` or a literal dict, so every argument
    that could decide the module is known."""
    if node is None or (isinstance(node, ast.Constant) and node.value is None) or _scope_call(node, "locals"):
        return True
    return _literal_dict(node) is not None


def _dunder_import(call: ast.Call, package: list[str], bindings: Bindings) -> bool:
    """`__import__(name, globals, locals, fromlist, level)`: an import site unless its literals resolve elsewhere.
    A relative one resolves against the package its `globals` names, as Python's own resolution does."""
    name, level = _literal(_argument(call, 0, "name")), _argument(call, 4, "level")
    if name is None or (level is not None and not isinstance(level, ast.Constant)):
        return True
    depth = 0 if level is None else level.value
    if not isinstance(depth, int) or isinstance(depth, bool):
        return True
    if depth == 0:
        module = name
    else:
        anchor = _globals_package(_argument(call, 1, "globals"), package)
        if anchor is None or not _literal_locals(_argument(call, 2, "locals")):
            return True
        module = _relative(name, depth, anchor)
    return _logs_module(module, _literal_names(_argument(call, 3, "fromlist")), bindings)


def _import_module(call: ast.Call, bindings: Bindings) -> bool:
    """`importlib.import_module(name, package)`: an import site unless its literals resolve elsewhere."""
    name, anchor = _literal(_argument(call, 0, "name")), _argument(call, 1, "package")
    if name is None or (anchor is not None and _literal(anchor) is None):
        return True
    dots = len(name) - len(name.lstrip("."))
    if dots:
        base = (_literal(anchor) or "").split(".")
        name = ".".join([*base[: len(base) - dots + 1], name[dots:]])
    return _logs_module(name, set(), bindings)


def _dynamic(node: ast.AST) -> str | None:
    """The dynamic importer `node` names, as a bare name or an attribute; None for any other node."""
    if isinstance(node, ast.Name) and node.id in DYNAMIC:
        return node.id
    if isinstance(node, ast.Attribute) and node.attr in DYNAMIC:
        return node.attr
    return None


def _dynamic_sites(tree: ast.AST, rel: str, package: list[str], bindings: Bindings) -> Iterator[ast.AST]:
    """Each dynamic import in `tree` that is an import site, and each use of a dynamic importer but a call."""
    called: set[int] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or (kind := _dynamic(node.func)) is None:
            continue
        called.add(id(node.func))
        argument = _argument(node, 0, "name")
        if argument is not None and (rel, ast.unparse(argument)) in COMPUTED:
            continue
        if (
            _dunder_import(node, package, bindings)
            if kind == "__import__"
            else _import_module(node, bindings)
        ):
            yield node
    yield from (node for node in ast.walk(tree) if _dynamic(node) is not None and id(node) not in called)


def _storage_module(module: str) -> bool:
    return module == PACKAGE or module.startswith(f"{PACKAGE}.")


def _dotted(node: ast.expr) -> str | None:
    """`a.b.c` for a chain of attributes on a name; None for anything else."""
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    return ".".join([node.id, *reversed(parts)]) if isinstance(node, ast.Name) else None


def _import_aliases(node: ast.AST, package: list[str]) -> Iterator[tuple[str, str]]:
    if isinstance(node, ast.Import):
        yield from ((a.asname, a.name) for a in node.names if a.asname and _storage_module(a.name))
    elif isinstance(node, ast.ImportFrom):
        source = _absolute(node, package)
        for alias in node.names:
            if _storage_module(f"{source}.{alias.name}"):
                yield alias.asname or alias.name, f"{source}.{alias.name}"
    elif isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
        name = _literal(_argument(node.value, 0, "name"))
        if _dynamic(node.value.func) == "import_module" and name is not None and _storage_module(name):
            yield from ((target.id, name) for target in node.targets if isinstance(target, ast.Name))


def _module_aliases(tree: ast.AST, package: list[str]) -> dict[str, str]:
    """Each local name a file binds to a storage module: `import ... as`, a submodule taken by `from`, or a
    literal `import_module` assigned to a name."""
    return dict(pair for node in ast.walk(tree) for pair in _import_aliases(node, package))


def _storage_target(node: ast.expr, aliases: Mapping[str, str]) -> str | None:
    """The storage module an expression names, through the file's aliases; None for anything else."""
    dotted = _dotted(node)
    if dotted is None:
        return None
    head, _, rest = dotted.partition(".")
    module = ".".join(part for part in (aliases.get(head, head), rest) if part)
    return module if _storage_module(module) else None


def _resolved_sites(tree: ast.AST, package: list[str], bindings: Bindings) -> Iterator[ast.AST]:
    """Each attribute, `getattr`, `vars` or `__dict__` access on a storage module that reaches the log writer,
    resolved against the binding map; one the guard can't resolve (a computed `getattr` name, `vars`, any
    `__dict__`) is a site too (bhn-gqey.3 P2)."""
    aliases = _module_aliases(tree, package)
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and _attribute_site(node, aliases, bindings):
            yield node
        elif isinstance(node, ast.Call) and _call_site(node, aliases, bindings):
            yield node


def _attribute_site(node: ast.Attribute, aliases: Mapping[str, str], bindings: Bindings) -> bool:
    module = _storage_target(node.value, aliases)
    return module is not None and (node.attr == "__dict__" or _logs_module(module, {node.attr}, bindings))


def _call_site(node: ast.Call, aliases: Mapping[str, str], bindings: Bindings) -> bool:
    """`getattr(<storage module>, ...)` that reaches the log or takes a computed name, and any `vars(...)` of one."""
    if not (isinstance(node.func, ast.Name) and node.func.id in ("getattr", "vars") and node.args):
        return False
    module = _storage_target(node.args[0], aliases)
    attr = _literal(node.args[1]) if node.func.id == "getattr" and len(node.args) > 1 else None
    return module is not None and (attr is None or _logs_module(module, {attr}, bindings))


def import_sites(root: Path) -> list[str]:
    """Each `path:line` below `root` that imports the log writer, outside `benchhand_core/storage/`, directly or
    through a name a storage module re-exports (`storage_bindings`)."""
    sites: list[str] = []
    bindings = storage_bindings(root)
    for path in python_files(root):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        package = _package(root, path)
        rel = path.relative_to(root).as_posix()
        lines = [node for node in ast.walk(tree) if _imports_log(node, package, bindings)]
        lines.extend(_dynamic_sites(tree, rel, package, bindings))
        lines.extend(_resolved_sites(tree, package, bindings))
        sites.extend(f"{rel}:{getattr(node, 'lineno', 0)}" for node in lines if rel not in ALLOWED)
    return sorted(set(sites))


def test_no_production_code_imports_the_storage_log_writer() -> None:
    assert import_sites(REPO_ROOT) == []


def _tree(root: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root


@pytest.mark.parametrize(
    "source",
    [
        "from benchhand_core.storage.logs import StorageLog\n",
        "from benchhand_core.storage.logs import create_log as made\n",
        "import benchhand_core.storage.logs\n",
        "import benchhand_core.storage.logs as written\n",
        "from benchhand_core.storage import logs\n",
        "from benchhand_core.storage import StorageLog\n",
        "from benchhand_core.storage import *\n",
        "from ..storage.logs import StorageLog\n",
        "from ..storage import logs\n",
        "import importlib\nlog = importlib.import_module('benchhand_core.storage.logs')\n",
        "logs = __import__('benchhand_core.storage', fromlist=['logs'])\n",
        "log = __import__('benchhand_core.storage', globals(), locals(), ('StorageLog',), 0)\n",
        "log = __import__('storage.logs', globals(), locals(), ['create_log'], 2)\n",
        "names = ['logs']\nlog = __import__('benchhand_core.storage', fromlist=names)\n",
        "import importlib\nname = 'benchhand_core.storage' + '.logs'\nlog = importlib.import_module(name)\n",
        "import importlib\nlog = importlib.import_module(f'{__package__}.logs')\n",
        "from importlib import import_module\nlog = import_module('.logs', 'benchhand_core.storage')\n",
        "import importlib\nload = importlib.import_module\n",
        "from importlib import import_module as load\n",
        "log = __import__('logs', {'__package__': 'benchhand_core.storage'}, None, ['StorageLog'], 1)\n",
        "log = __import__('logs', {'__name__': 'benchhand_core.storage.state'}, None, ['create_log'], 1)\n",
        "log = __import__(name='logs', globals={'__package__': 'benchhand_core.storage'}, level=1)\n",
        "log = __import__('', {'__package__': 'benchhand_core.storage'}, None, ['logs'], 1)\n",
        "log = __import__('storage.logs', {'__package__': 'benchhand_core'}, None, ['StorageLog'], 1)\n",
        "scope = {'__package__': 'benchhand_core.storage'}\nlog = __import__('logs', scope, None, ['StorageLog'], 1)\n",
        "log = __import__('paths', globals(), vars(), ['Folder'], 1)\n",
        "import importlib\nlog = importlib.import_module('.logs', package='benchhand_core.storage')\n",
        "import importlib\nlog = importlib.import_module('..storage.logs', package='benchhand_core.flow')\n",
        "import importlib\nlog = importlib.import_module('.logs', package=__package__)\n",
        "log = __import__('storage.logs', globals=globals(), fromlist=['StorageLog'], level=2)\n",
        "import importlib.util\nspec = importlib.util.find_spec('.logs', package='benchhand_core.storage')\n",
        "from importlib.util import resolve_name\nname = resolve_name('.logs', 'benchhand_core.storage')\n",
        "import importlib\nload = getattr(importlib, 'import_module')\n",
        "import benchhand_core.storage as storage\nlog = storage.StorageLog\n",
        "import benchhand_core.storage.state as state\nlog = getattr(state, 'create_log')\n",
        "import importlib.util\nspec = importlib.util.spec_from_file_location('x', 'src/benchhand_core/storage/logs.py')\n",
    ],
)
def test_a_planted_import_is_found(tmp_path: Path, source: str) -> None:
    """Planted in a module of `benchhand_core`, beside `storage/`, each form is an import site."""
    root = _tree(tmp_path, {"packages/core/src/benchhand_core/flow/edge.py": source})
    assert import_sites(root) == ["packages/core/src/benchhand_core/flow/edge.py:" + str(source.count("\n"))]


def test_the_storage_package_and_the_tests_may_import_it(tmp_path: Path) -> None:
    planted = "from benchhand_core.storage.logs import StorageLog\n"
    root = _tree(
        tmp_path,
        {
            "packages/core/src/benchhand_core/storage/state.py": planted,
            "packages/core/tests/storage/test_logs.py": planted,
            "tests/test_logs.py": planted,
            "packages/core/src/benchhand_core/flow/edge.py": "from benchhand_core.storage.paths import Folder\n",
        },
    )
    assert import_sites(root) == []


def test_a_literal_dynamic_import_of_another_module_is_no_site(tmp_path: Path) -> None:
    source = (
        "import importlib\n"
        "importlib.import_module('benchhand_core.storage.paths')\n"
        "importlib.import_module('.paths', 'benchhand_core.storage')\n"
        "importlib.import_module('benchhand_core.storage')\n"
        "__import__('json')\n"
        "__import__('benchhand_core.storage', fromlist=['paths'])\n"
        "__import__('storage.state', globals(), locals(), ['StateDatabase'], 2)\n"
    )
    root = _tree(tmp_path, {"packages/core/src/benchhand_core/flow/edge.py": source})
    assert import_sites(root) == []


_STORE = "packages/core/src/benchhand_core/storage"
_EDGE = "packages/core/src/benchhand_core/flow/edge.py"


@pytest.mark.parametrize(
    ("chain", "source"),
    [
        (
            {"state.py": "from benchhand_core.storage.logs import StorageLog\n"},
            "from ..storage.state import StorageLog\n",
        ),
        (
            {
                "state.py": "from .logs import create_log as made\n",
                "paths.py": "from .state import made as opened\n",
            },
            "from benchhand_core.storage.paths import opened\n",
        ),
        (
            {
                "state.py": "from . import logs\n",
                "paths.py": "from benchhand_core.storage.state import logs as text\n",
            },
            "from benchhand_core.storage.paths import text\n",
        ),
        (
            {"state.py": "import benchhand_core.storage.logs as text\nWriter = text.StorageLog\n"},
            "from benchhand_core.storage.state import Writer\n",
        ),
        (
            {"state.py": "from .logs import StorageLog\n", "paths.py": "from .state import *\n"},
            "from benchhand_core.storage.paths import StorageLog\n",
        ),
        ({"state.py": "from .logs import *\n"}, "from benchhand_core.storage.state import create_log\n"),
        (
            {
                "state.py": "from .logs import StorageLog\n",
                "__init__.py": "from .state import StorageLog as Log\n",
            },
            "from benchhand_core.storage import Log\n",
        ),
        (
            {"state.py": "from .logs import StorageLog\n", "paths.py": "from .state import StorageLog\n"},
            "from benchhand_core.storage.paths import *\n",
        ),
        (
            {"state.py": "from .logs import StorageLog\n"},
            "log = __import__('benchhand_core.storage.state', fromlist=['StorageLog'])\n",
        ),
        (
            {"state.py": "from .logs import StorageLog\n"},
            "names = ['x']\nlog = __import__('benchhand_core.storage.state', fromlist=names)\n",
        ),
        # P2 (FULL review at fcd74165): each chain escaped the guard there.
        (
            {"state.py": "from .logs import StorageLog as Log\n"},
            "import benchhand_core.storage.state as s\nlog = s.Log\n",
        ),
        (
            {"state.py": "from .logs import StorageLog as Log\n"},
            "import benchhand_core.storage.state as s\nlog = getattr(s, 'Log')\n",
        ),
        (
            {"state.py": "from .logs import StorageLog as Log\n"},
            "import benchhand_core.storage.state as s\nlog = s.__dict__['Log']\n",
        ),
        (
            {"state.py": "from .logs import StorageLog as Log\n"},
            "import importlib\ns = importlib.import_module('benchhand_core.storage.state')\nlog = s.Log\n",
        ),
        (
            {
                "state.py": "from .logs import StorageLog as _Log\n__all__ = ['_Log']\n",
                "paths.py": "from .state import *\n",
            },
            "from benchhand_core.storage.paths import _Log\n",
        ),
    ],
)
def test_a_reexport_through_a_storage_module_is_a_site(
    tmp_path: Path, chain: dict[str, str], source: str
) -> None:
    """A name a storage module binds to the log writer, through any chain of storage modules, aliases and
    assignments, is followed to its definition: taking it from outside storage is an import site."""
    files = {f"{_STORE}/{name}": text for name, text in chain.items()}
    root = _tree(tmp_path, {**files, _EDGE: source})
    assert import_sites(root) == [f"{_EDGE}:{source.count(chr(10))}"]


def test_a_storage_module_that_reexports_another_name_is_no_site(tmp_path: Path) -> None:
    files = {
        f"{_STORE}/logs.py": "from .privacy import Name\n",
        f"{_STORE}/state.py": "from .logs import StorageLog\nfrom .paths import Folder\nError = OSError\n",
        f"{_STORE}/paths.py": "class Folder: ...\n",
        _EDGE: "from benchhand_core.storage.state import Folder, Error\nfrom benchhand_core.storage.paths import Folder\n",
    }
    assert import_sites(_tree(tmp_path, files)) == []


def test_only_the_reviewed_computed_import_of_a_file_is_allowed(tmp_path: Path) -> None:
    reviewed = next(path for path, argument in COMPUTED if argument == "owner")
    source = "import importlib\nimportlib.import_module(owner)\nimportlib.import_module(other)\n"
    root = _tree(tmp_path, {reviewed: source})
    assert import_sites(root) == [f"{reviewed}:3"]
