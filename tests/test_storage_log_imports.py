# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""No production code constructs a storage log yet (spec 003, FR-065; bead bhn-mol-9jv.10).

`benchhand_core.storage.logs` (`StorageLog`, `create_log`) has no import site outside `benchhand_core/storage/`
and the tests. The log writer's scrub is the rules of a finding, and the first caller lands with its own review:
it adds itself to `ALLOWED` here, with the bead that reviewed it.

An import site is any `import` of the module, any `from` import of it or of its names through
`benchhand_core.storage`, a relative import that resolves to either, or a string that names the module, as
`importlib.import_module` takes it. The walk reads every Python file of the repository with `ast`, but the
prototype in `reference/`, the tests and the installed environments.
"""

from __future__ import annotations

import ast
import os
from collections.abc import Iterator
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
MODULE = "benchhand_core.storage.logs"
PACKAGE = "benchhand_core.storage"
NAMES = frozenset({"StorageLog", "create_log", "logs", "*"})
"""What a `from benchhand_core.storage import ...` may not take: the log's names, the module, or everything."""
SKIPPED = frozenset({".git", ".venv", "node_modules", "__pycache__", "reference", "tests", ".beads"})
"""Folders the walk doesn't enter: version control, installed environments, the prototype and every test folder."""
ALLOWED: frozenset[str] = frozenset()
"""Files outside `benchhand_core/storage/` allowed to import the log writer, relative to the repository."""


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


def _imports_log(node: ast.AST, package: list[str]) -> bool:
    if isinstance(node, ast.Import):
        return any(alias.name == MODULE or alias.name.startswith(f"{MODULE}.") for alias in node.names)
    if isinstance(node, ast.ImportFrom):
        module = _absolute(node, package)
        if module == MODULE or module.startswith(f"{MODULE}."):
            return True
        return module == PACKAGE and any(alias.name in NAMES for alias in node.names)
    return isinstance(node, ast.Constant) and isinstance(node.value, str) and MODULE in node.value


def import_sites(root: Path) -> list[str]:
    """Each `path:line` below `root` that imports the log writer, outside `benchhand_core/storage/`."""
    sites: list[str] = []
    for path in python_files(root):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        package = _package(root, path)
        rel = path.relative_to(root).as_posix()
        lines = (node for node in ast.walk(tree) if _imports_log(node, package))
        sites.extend(f"{rel}:{getattr(node, 'lineno', 0)}" for node in lines if rel not in ALLOWED)
    return sorted(sites)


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
