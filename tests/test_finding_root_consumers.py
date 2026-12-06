# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""No consumer reads a ``provider/<name>/`` prefix of ``Finding.path`` as a provider's file (common/finding 1.3.0,
spec 001 FR-064). A provider's file is named by ``root``, so a project file in a top-level ``provider`` folder is a
project file to every consumer, and no source builds a path with that prefix or splits one on it."""

from __future__ import annotations

import ast
from collections.abc import Iterator

from benchhand.cli.edge import _whose
from benchhand_contracts import Finding
from benchhand_core.env.checks import check_from_findings
from benchhand_core.middleware import RegistryRefused
from benchhand_core.record.finding import root_label, shown_path
from contracts_gen.sources import REPO_ROOT

PREFIXED = Finding.model_validate(
    {
        "code": "flow.load.contract",
        "severity": "error",
        "path": "provider/acme/rules/dispatch.yaml",
        "pointer": "/rules/0",
        "message": "this value breaks its contract",
    }
)
_SPLITS = frozenset(("split", "rsplit", "partition", "rpartition"))
_PREFIX_TESTS = frozenset(("startswith", "removeprefix"))


def test_every_consumer_reads_a_path_in_a_top_level_provider_folder_as_a_project_path() -> None:
    assert (root_label(PREFIXED), shown_path(PREFIXED)) == (None, PREFIXED.path)
    check = check_from_findings([PREFIXED], id="flow", title="Flow", owner="flow", required=True)
    assert [(fact.name, fact.value) for fact in check.facts or []] == [
        ("code", PREFIXED.code),
        ("message", PREFIXED.message),
        ("path", PREFIXED.path),
        ("pointer", PREFIXED.pointer),
    ]
    assert f"  {PREFIXED.code} {PREFIXED.path}: {PREFIXED.message}" in str(RegistryRefused([PREFIXED]))
    assert _whose(PREFIXED) == "project's"


def _docstrings(tree: ast.Module) -> set[int]:
    owners = [
        tree,
        *(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef)),
    ]
    return {id(owner.body[0].value) for owner in owners if owner.body and isinstance(owner.body[0], ast.Expr)}


def _provider_names(tree: ast.Module) -> set[str]:
    """Module-level names bound to the bare string ``provider``, such as a ``PROVIDER_ROOT`` constant."""
    return {
        target.id
        for node in tree.body
        if isinstance(node, ast.Assign)
        and isinstance(node.value, ast.Constant)
        and node.value.value == "provider"
        for target in node.targets
        if isinstance(target, ast.Name)
    }


def _is_provider(node: ast.expr, names: set[str]) -> bool:
    if isinstance(node, ast.Constant):
        return isinstance(node.value, str) and node.value.startswith("provider")
    return isinstance(node, ast.Name) and node.id in names


def _is_split(node: ast.expr) -> bool:
    call = node.value if isinstance(node, ast.Subscript) else None
    return isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and call.func.attr in _SPLITS


def _prefix_reads(tree: ast.Module) -> Iterator[int]:
    """The line of each string that starts ``provider/``, each comparison of a split path's segment with
    ``provider``, and each ``startswith`` or ``removeprefix`` of a ``provider`` prefix."""
    docstrings, names = _docstrings(tree), _provider_names(tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and id(node) not in docstrings:
            if isinstance(node.value, str) and node.value.startswith("provider/"):
                yield node.lineno
        elif isinstance(node, ast.Compare):
            sides = [node.left, *node.comparators]
            if any(_is_split(side) for side in sides) and any(_is_provider(side, names) for side in sides):
                yield node.lineno
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in _PREFIX_TESTS
        ):
            if any(_is_provider(arg, names) for arg in node.args):
                yield node.lineno


def test_no_source_builds_or_reads_a_provider_prefix_of_a_path() -> None:
    sources = sorted(REPO_ROOT.glob("packages/*/src/**/*.py"))
    assert sources
    found = [
        f"{source.relative_to(REPO_ROOT)}:{line}"
        for source in sources
        for line in _prefix_reads(ast.parse(source.read_text(encoding="utf-8")))
    ]
    assert found == []


def test_the_scan_finds_the_reads_it_looks_for() -> None:
    reads = [
        'ROOT = "provider"\nif path.split("/", 1)[0] == ROOT:\n    pass\n',
        'shown = f"provider/{name}/{rel}"\n',
        'if path.startswith("provider"):\n    pass\n',
        'rel = path.removeprefix("provider")\n',
    ]
    assert [list(_prefix_reads(ast.parse(text))) for text in reads] == [[2], [1], [1], [1]]
    assert list(_prefix_reads(ast.parse('"""See provider/settings."""\nKIND = "provider"\n'))) == []
