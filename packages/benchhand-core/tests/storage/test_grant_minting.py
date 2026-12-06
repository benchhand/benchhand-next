# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Ruling 1 (p2a′): `storage/paths.py` is the only minter of a `Grant` (C9).

The mint key lives in `storage/_entries.py` and is referenced only there and in `storage/paths.py`; a `Grant` built
without it refuses at construction.
"""

from __future__ import annotations

import ast
from pathlib import Path

import benchhand_core
import pytest
from benchhand_core.storage import _entries, ancestry
from benchhand_core.storage._entries import Need, Place

_PACKAGE = Path(benchhand_core.__file__).parent
_MINTERS = frozenset({"storage/_entries.py", "storage/paths.py"})


def _mint_sites(tree: ast.AST, own: bool) -> list[int]:
    """Lines that name the storage mint key or construct a `Grant`. `own` is `storage/_entries.py` itself, where a
    bare `_MINT` is the key; elsewhere a bare `_MINT` is another module's own token (`cel/host.py`)."""
    lines: list[int] = []
    for node in ast.walk(tree):
        if (isinstance(node, ast.Name) and node.id == "_MINT" and own) or (
            isinstance(node, ast.Attribute) and node.attr == "_MINT"
        ):
            lines.append(node.lineno)
        elif isinstance(node, ast.ImportFrom) and (node.module or "").endswith("_entries"):
            lines.extend(node.lineno for alias in node.names if alias.name in {"_MINT", "*"})
        elif isinstance(node, ast.Call) and _calls_grant(node.func) and not own:
            lines.append(node.lineno)
    return lines


def _calls_grant(func: ast.expr) -> bool:
    return (isinstance(func, ast.Name) and func.id == "Grant") or (
        isinstance(func, ast.Attribute) and func.attr == "Grant"
    )


def test_only_entries_and_paths_name_the_mint_key() -> None:
    found: dict[str, list[int]] = {}
    for source in sorted(_PACKAGE.rglob("*.py")):
        where = source.relative_to(_PACKAGE).as_posix()
        sites = _mint_sites(ast.parse(source.read_text(encoding="utf-8")), where == "storage/_entries.py")
        if sites:
            found[where] = sites
    assert set(found) == _MINTERS, sorted(found)


def test_paths_mints_in_one_place() -> None:
    tree = ast.parse((_PACKAGE / "storage" / "paths.py").read_text(encoding="utf-8"))
    assert len(set(_mint_sites(tree, False))) == 1


@pytest.mark.parametrize("key", [None, object(), "_MINT"])
def test_a_grant_without_the_mint_key_refuses(tmp_path: Path, key: object) -> None:
    chain = ancestry.open_folder(tmp_path)
    try:
        with pytest.raises(TypeError, match="minted only by storage.paths"):
            _entries.Grant(Place(chain), "b", Need.MOVE, key=key)
        with pytest.raises(TypeError):
            _entries.Grant(Place(chain), "b", Need.MOVE)  # type: ignore[call-arg]
    finally:
        chain.close()
