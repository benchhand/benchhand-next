# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The flow engine's finding-code catalogue (spec 001; the lead ruling of bead `bhn-mol-g7o.9`).

`flow/findings.py` defines each `flow.*` code once, with one fixed summary, and every module that raises a code
imports its constant. These tests read the source with `ast`, so none imports a module to learn what it holds:

- every `flow.<area>.<name>` string literal under `benchhand_core/` is a catalogue code, none is written outside
  the catalogue, and every catalogue entry is imported and used;
- every summary is a plain string literal;
- an f-string message at a place that raises a catalogued code interpolates only an allowlisted expression.

Limits of the f-string check. It is a lint, not a proof. It reads source text, so it sees an f-string only (a
message built with `%`, `.format()`, `+` or `str.join` goes unseen), and it judges an interpolated expression by
its text: `kind` passes wherever it appears, so a `kind` that held a record name would pass too. The allowlist below
names, for each expression, why its value is a position or comes from a closed set, and a new expression has to be
argued into it. The unit it checks is a top-level function, class or statement that names a catalogued constant,
plus the helpers in `MESSAGE_HELPERS` that such a unit calls for its text.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Iterator
from pathlib import Path

import benchhand_core
import pytest

SOURCE = Path(benchhand_core.__file__).parent
CATALOGUE = SOURCE / "flow" / "findings.py"
CATALOGUE_MODULE = "benchhand_core.flow.findings"
CODE = re.compile(r"flow\.[a-z_]+\.[a-z_]+")

# Interpolated expressions a message may hold, each with why its value is no record value, host path, CEL literal,
# engine text or raw OS error text.
ALLOWED: dict[str, str] = {
    # positions and counts
    "line": "a line number",
    "rest": "a count of issues",
    "max_depth": "a count, the depth bound",
    "max_entries": "a count, the activation bound",
    "limits.max_file_bytes": "a count, the byte bound",
    "limits.max_issues": "a count, the issue bound",
    # values of a closed set the code defines
    "kind": "a commitment kind of COMMITMENT_GATES or COMMITMENT_BINDINGS, or a rule-list kind",
    "kind.value": "a RuleListKind member",
    "slot.value": "a ScopeSlot member",
    "stage.value": "a Stage member",
    "binding.stage.value": "a Stage member of COMMITMENT_BINDINGS",
    "binding.gate_kind": "a gate kind of COMMITMENT_BINDINGS",
    "expected": "a gate id of COMMITMENT_GATES, which the code fixes",
    "value": "the no-match text of a rule-list kind, from _NO_MATCH_TEXT",
    "domain": "the fidelities F0 to F3 joined, from FIDELITIES",
    "PROVIDER_ROOT": "the fixed name of the provider root",
    "_list_name(kind, origin)": "a message helper of MESSAGE_HELPERS, which this test checks too",
    # OPEN (PR body): contract-derived, not an enum this code defines. `rule` is the contract schema location of a
    # violation and `violation.missing` the name of a property the contract requires; neither is instance data.
    "rule": "OPEN: the contract's schema location",
    "lacks": "OPEN: built from the contract's required property name",
    "violation.missing": "OPEN: a property name the contract requires",
}
MESSAGE_HELPERS = frozenset({"_list_name"})


def _parse(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def _catalogue_constants(tree: ast.Module) -> dict[str, str]:
    """Each module-level `NAME = "flow.…"` of the catalogue, by name."""
    return {
        node.targets[0].id: node.value.value
        for node in tree.body
        if isinstance(node, ast.Assign)
        and isinstance(node.targets[0], ast.Name)
        and isinstance(node.value, ast.Constant)
        and isinstance(node.value.value, str)
        and CODE.fullmatch(node.value.value)
    }


def _summary_entries(tree: ast.Module) -> list[tuple[ast.expr | None, ast.expr]]:
    """The key and value expressions of the catalogue's `SUMMARIES` dict, in source order."""
    for node in tree.body:
        if (
            isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Name)
            and node.target.id == "SUMMARIES"
        ):
            assert isinstance(node.value, ast.Dict)
            return list(zip(node.value.keys, node.value.values, strict=True))
    raise AssertionError("the catalogue has no SUMMARIES")


def _sources() -> list[Path]:
    return sorted(path for path in SOURCE.rglob("*.py") if "__pycache__" not in path.parts)


def _code_literals(tree: ast.Module) -> list[str]:
    return [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and CODE.fullmatch(node.value)
    ]


def _imports(tree: ast.Module) -> dict[str, str]:
    """The catalogue names a module imports, by the name it uses for each."""
    return {
        alias.asname or alias.name: alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module == CATALOGUE_MODULE
        for alias in node.names
    }


def _loaded(tree: ast.Module, names: set[str]) -> set[str]:
    return {node.id for node in ast.walk(tree) if isinstance(node, ast.Name) and node.id in names}


# --- the catalogue ---------------------------------------------------------------------------------------------


def missing_codes(trees: dict[str, ast.Module], catalogue: ast.Module) -> list[str]:
    """Code literals outside `catalogue`, and literals the catalogue lacks."""
    codes = set(_catalogue_constants(catalogue).values())
    found = [f"{name}: {code}" for name, tree in trees.items() for code in _code_literals(tree)]
    return [*found, *(f"catalogue: {code}" for code in _code_literals(catalogue) if code not in codes)]


def unused_entries(trees: dict[str, ast.Module], catalogue: ast.Module) -> list[str]:
    """Catalogue constants no other module imports and loads."""
    used: set[str] = set()
    for tree in trees.values():
        local = _imports(tree)
        used |= {local[name] for name in _loaded(tree, set(local))}
    return sorted(set(_catalogue_constants(catalogue)) - used)


def unknown_imports(trees: dict[str, ast.Module], catalogue: ast.Module) -> list[str]:
    """Names a module imports from the catalogue that it doesn't define."""
    known = set(_catalogue_constants(catalogue)) | {"SUMMARIES", "summary"}
    return sorted(
        f"{name}: {imported}"
        for name, tree in trees.items()
        for imported in _imports(tree).values()
        if imported not in known
    )


def summary_faults(catalogue: ast.Module) -> list[str]:
    """Every summary a plain one-line string literal, one for each constant, and none twice."""
    constants = set(_catalogue_constants(catalogue))
    faults = []
    keys = []
    for key, value in _summary_entries(catalogue):
        label = ast.unparse(key) if key is not None else "**"
        if not (isinstance(key, ast.Name) and key.id in constants):
            faults.append(f"{label}: the key is no catalogue constant")
            continue
        keys.append(key.id)
        if not (isinstance(value, ast.Constant) and isinstance(value.value, str)):
            faults.append(f"{label}: the summary is {type(value).__name__}, not a plain string literal")
        elif not value.value or "\n" in value.value or value.value != value.value.strip():
            faults.append(f"{label}: the summary isn't one trimmed line")
    faults.extend(f"{name}: no summary" for name in sorted(constants - set(keys)))
    faults.extend(
        f"{name}: a second summary" for name in sorted({key for key in keys if keys.count(key) > 1})
    )
    return faults


def _trees() -> dict[str, ast.Module]:
    return {path.relative_to(SOURCE).as_posix(): _parse(path) for path in _sources() if path != CATALOGUE}


def test_the_catalogue_holds_every_flow_code_and_nothing_defines_one_elsewhere() -> None:
    catalogue = _parse(CATALOGUE)
    assert len(_catalogue_constants(catalogue)) > 60
    assert missing_codes(_trees(), catalogue) == []


def test_every_catalogue_entry_is_used() -> None:
    assert unused_entries(_trees(), _parse(CATALOGUE)) == []


def test_every_import_from_the_catalogue_names_an_entry() -> None:
    assert unknown_imports(_trees(), _parse(CATALOGUE)) == []


def test_every_summary_is_a_plain_literal() -> None:
    assert summary_faults(_parse(CATALOGUE)) == []


def test_the_code_strings_are_distinct_and_the_summaries_cover_them() -> None:
    from benchhand_core.flow import findings  # noqa: PLC0415 (the runtime view of what the scans read)

    constants = _catalogue_constants(_parse(CATALOGUE))
    assert len(set(constants.values())) == len(constants)
    assert set(findings.SUMMARIES) == set(constants.values())
    assert findings.summary(findings.NOT_YAML) == findings.SUMMARIES[findings.NOT_YAML]


# --- the call-site messages ------------------------------------------------------------------------------------


def _constant_names(tree: ast.Module) -> set[str]:
    """The names a module uses for a catalogued constant: those it imports, and any attribute of the module."""
    return set(_imports(tree))


def _units(tree: ast.Module) -> Iterator[ast.stmt]:
    """The top-level statements that name a catalogued constant, and the message helpers they use."""
    names = _constant_names(tree)
    for node in tree.body:
        if isinstance(node, ast.Import | ast.ImportFrom):
            continue
        named = any(isinstance(inner, ast.Name) and inner.id in names for inner in ast.walk(node))
        helper = isinstance(node, ast.FunctionDef) and node.name in MESSAGE_HELPERS
        if named or helper:
            yield node


def interpolations(tree: ast.Module, allowed: set[str]) -> list[str]:
    """Each f-string expression, in a unit that names a catalogued constant, that isn't in `allowed`."""
    return [
        f"line {inner.lineno}: {{{ast.unparse(inner.value)}}}"
        for unit in _units(tree)
        for inner in ast.walk(unit)
        if isinstance(inner, ast.FormattedValue) and ast.unparse(inner.value) not in allowed
    ]


def test_an_f_string_message_interpolates_only_allowlisted_values() -> None:
    faults = [
        f"{name}:{fault}" for name, tree in _trees().items() for fault in interpolations(tree, set(ALLOWED))
    ]
    assert faults == []


def test_every_allowlisted_expression_is_in_use() -> None:
    # An allowlist entry no message uses is a stale argument; each one stays only while a message needs it.
    used = {
        ast.unparse(inner.value)
        for tree in _trees().values()
        for unit in _units(tree)
        for inner in ast.walk(unit)
        if isinstance(inner, ast.FormattedValue)
    }
    assert sorted(set(ALLOWED) - used) == []


_SITE = """
from benchhand_core.flow.findings import NOT_BOOLEAN

def check(result, line):
    return issue(NOT_BOOLEAN, f"this expression doesn't give bool at {line}: {result.output_type}")

def elsewhere(result):
    return f"{result.output_type}"
"""


def test_the_f_string_check_flags_engine_text_at_a_raise_site_only() -> None:
    found = interpolations(ast.parse(_SITE), set(ALLOWED))
    assert found == ["line 5: {result.output_type}"]


def test_the_catalogue_checks_fail_on_a_broken_catalogue() -> None:
    text = 'A = "flow.load.a"\nB = "flow.load.b"\nSUMMARIES: dict[str, str] = {A: "one", B: f"{A}", C: "x"}\n'
    catalogue = ast.parse(text)
    assert summary_faults(catalogue) == [
        "B: the summary is JoinedStr, not a plain string literal",
        "C: the key is no catalogue constant",
    ]
    use = ast.parse(f"from {CATALOGUE_MODULE} import A, Z\nA\n")
    assert unused_entries({"m.py": use}, catalogue) == ["B"]
    assert unknown_imports({"m.py": use}, catalogue) == ["m.py: Z"]
    assert missing_codes({"m.py": ast.parse('x = "flow.load.c"')}, catalogue) == ["m.py: flow.load.c"]


@pytest.mark.parametrize("code", ["flow.yaml", "flow.guide", "flow.migrate"])
def test_a_tool_or_file_name_is_no_finding_code(code: str) -> None:
    assert not CODE.fullmatch(code)
