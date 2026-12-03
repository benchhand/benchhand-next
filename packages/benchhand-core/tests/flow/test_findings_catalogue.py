# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The flow engine's finding-code catalogue (spec 001; the lead ruling of bead `bhn-mol-g7o.9`).

`flow/findings.py` defines each `flow.*` code once, with one fixed summary, and every module that raises a code
imports its constant. These tests read the source with `ast`, so none imports a module to learn what it holds:

- every string literal in `packages/*/src/` that fits the contract's `FindingCode` grammar (read from the generated
  schema) and starts with `flow.` is a catalogue code, none is written outside the catalogue, a `flow.` code isn't
  assembled at run time (`f"flow.{area}.x"`, `"flow." + area`, `"flow.%s" % area`, `"flow.{}".format(area)`), and
  every catalogue entry is imported and used;
- every summary is a plain string literal;
- at an emitter, `code=` is a catalogue constant, never a string literal, and the message that reaches each finding
  is a string constant, a name bound in the same function only to permitted forms, a permitted f-string or a
  conditional of those. Anything else is refused: `.format()`, `%`, `+`, `str(...)`, an attribute, a call, a name
  bound elsewhere, an unchecked parameter, and a message another function returns.

An emitter is a call of a sink: `Finding`, `LoadIssue`, the record helpers `error`, `warning` and `info`, and every
function that passes one of its parameters on as the message or the code of a sink, found by following the calls
until no function is added. A function that passes a parameter on is checked at each of its call sites, so its own
use of the parameter is allowed.

Two forms go beyond the rule above, because the engine holds its fixed messages in module-level tables: a name
bound once at module level to a string literal, and a lookup (`TABLE[key]`, `TABLE.get(key, default)`) in a
module-level dict whose values are all string literals. Each is as fixed as a literal at the call site.

Limits. It is a lint, not a proof. It resolves a call by name: in the module that defines the function, then in the
module a `from benchhand_core.flow.<module> import` names. It judges an interpolated expression by its text: `kind`
passes at a site that allows it, so a `kind` that held a record name would pass too. `SITE_ALLOWED` names, per
`module:function`, each expression a message there may interpolate and why its value is a position or comes from
a closed set, and `SITE_CODES` names each code there that is no catalogue constant and why; a new expression has to
be argued into the site that needs it.
"""

from __future__ import annotations

import ast
import json
import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, replace
from pathlib import Path

import benchhand_contracts
import benchhand_core
import pytest

SOURCE = Path(benchhand_core.__file__).parent
PACKAGES = SOURCE.parents[2]
CATALOGUE = SOURCE / "flow" / "findings.py"
CATALOGUE_MODULE = "benchhand_core.flow.findings"
FLOW_MODULES = "benchhand_core.flow"
FINDING_SCHEMA = Path(benchhand_contracts.__file__).parent / "schemas" / "common" / "finding.schema.json"

# The contract's FindingCode grammar, as `contracts/common/finding.tsp` declares it and the generated schema holds
# it. The flow engine's codes are the ones that start with `flow.`.
CODE_PATTERN = json.loads(FINDING_SCHEMA.read_text(encoding="utf-8"))["$defs"]["FindingCode"]["pattern"]
CODE = re.compile(CODE_PATTERN)
FLOW_PREFIX = "flow."
# What the literal parts of a string that builds a `flow.` code are made of: code characters and the placeholders of
# `%` and `.format`. A message with a space in it, such as one that names the file `flow.yaml`, isn't one.
BUILT = re.compile(r"flow\.[a-z0-9_.{}%]*")

# Strings that fit the grammar and start with `flow.`, and are no finding code. Each is listed by name.
NOT_CODES: dict[str, str] = {
    "flow.yaml": "the name of the flow file",
    "flow.guide": "the name of a tool",
    "flow.migrate": "the name of a tool",
}

# Sources the scans skip, each by path under `packages/` and with why. Nothing else is skipped.
EXCLUDED: dict[str, str] = {
    "benchhand-contracts/src/benchhand_contracts/models/tool/audit_schema.py": (
        "generated from the audit tool's contract, which quotes a flow code in its own text; spec 001 doesn't own it"
    ),
}

EMITTERS = (SOURCE / "flow", SOURCE / "tools" / "flow_migrate.py")

# Interpolated expressions a message may hold, per `module:function`, each with why its value is no record value,
# host path, CEL literal, engine text or raw OS error text. A module is its path under `benchhand_core/`.
_LIST = "a message helper of this module, whose every return this test checks at its own site"
_KIND = "a commitment kind of COMMITMENT_GATES or COMMITMENT_BINDINGS, or a rule-list kind"
_RULE_LIST_KIND = "a RuleListKind member"
SITE_ALLOWED: dict[str, dict[str, str]] = {
    "flow/limits.py:_depth_issue": {"max_depth": "a count, the depth bound"},
    "flow/limits.py:capped": {"rest": "a count of issues", "limits.max_issues": "a count, the issue bound"},
    "flow/limits.py:file_bound": {"limits.max_file_bytes": "a count, the byte bound"},
    "flow/loader.py:_Expressions._check": {"slot.value": "a ScopeSlot member"},
    "flow/loader.py:_commitment_gates": {
        "kind": _KIND,
        "expected": "a gate id of COMMITMENT_GATES, which the code fixes",
    },
    # OPEN (PR body): contract-derived, not an enum this code defines. `rule` is the contract schema location of a
    # violation and `lacks` is built from the name of a property the contract requires; neither is instance data.
    "flow/loader.py:_contract_issues": {
        "rule": "OPEN: the contract's schema location",
        "lacks": "OPEN: built from the contract's required property name",
    },
    "flow/loader.py:_contributed_list": {"kind.value": _RULE_LIST_KIND},
    "flow/loader.py:_contributed_lists": {"kind.value": _RULE_LIST_KIND},
    "flow/loader.py:_edge_binding_issues": {"kind": _KIND, "stage.value": "a Stage member"},
    "flow/loader.py:_gate_binding_issues": {
        "kind": _KIND,
        "binding.gate_kind": "a gate kind of COMMITMENT_BINDINGS",
        "binding.stage.value": "a Stage member of COMMITMENT_BINDINGS",
    },
    "flow/loader.py:_gate_ids": {"line": "a line number"},
    "flow/loader.py:_last_choice": {
        "kind.value": _RULE_LIST_KIND,
        "value": "the no-match text of a rule-list kind, from _NO_MATCH_TEXT",
    },
    "flow/loader.py:_off_edge_issues": {"kind": _KIND},
    "flow/loader.py:_phases": {"line": "a line number"},
    "flow/loader.py:_reserved_root": {
        "kind.value": _RULE_LIST_KIND,
        "PROVIDER_ROOT": "the fixed name of the provider root",
    },
    "flow/loader.py:_rule_lists": {"kind.value": _RULE_LIST_KIND},
    "flow/merge.py:_dispatch": {"_list_name(kind, origin)": _LIST},
    "flow/merge.py:_failed": {"_list_name(kind, origin)": _LIST},
    "flow/merge.py:_fidelity": {
        "_list_name(kind, origin)": _LIST,
        "domain": "the fidelities F0 to F3 joined, from FIDELITIES",
    },
    "flow/merge.py:_list_name": {"kind.value": _RULE_LIST_KIND},
    "flow/merge.py:_wrong_type": {"_list_name(kind, origin)": _LIST},
    "flow/records.py:<module>": {
        "RECORD_VERSION": "the record format version this release reads, a constant of the record store"
    },
    "flow/records.py:error_findings": {
        "shown_location(violation.schema_path) or 'its contract'": (
            "the contract's schema location of a violation, or the fixed text 'its contract'"
        )
    },
}

# Codes at a site that are no catalogue constant, per `module:function`, each with why.
SITE_CODES: dict[str, dict[str, str]] = {
    "flow/files.py:FlowFileError.finding": {
        "self.code": "the code its constructor was given, OUTSIDE_ROOT or NOT_REGULAR, the keys of `_MESSAGES`"
    },
    "flow/invariant.py:_check_refusals": {
        "code": "the first item of each pair of `faults`, each a catalogue constant"
    },
    "flow/records.py:error_findings": {
        "record_error.code": "a record-layer code (`record.*`) that the record store gives its error; no flow code"
    },
}


def is_flow_code(text: str) -> bool:
    """Whether `text` is a `flow.` finding code: it fits the contract's grammar, and is no listed name."""
    return text.startswith(FLOW_PREFIX) and CODE.fullmatch(text) is not None and text not in NOT_CODES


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
        and is_flow_code(node.value.value)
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
    return sorted(
        path
        for path in PACKAGES.glob("*/src/**/*.py")
        if "__pycache__" not in path.parts
        and path != CATALOGUE
        and path.relative_to(PACKAGES).as_posix() not in EXCLUDED
    )


def _code_literals(tree: ast.Module) -> list[str]:
    return [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and is_flow_code(node.value)
    ]


def _text(node: ast.expr) -> str | None:
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def _built_text(node: ast.AST) -> str | None:
    """The literal text of a string built at run time: an f-string's constant parts, the left side of `+` or `%`,
    the template of `.format`. None for any other node."""
    if isinstance(node, ast.JoinedStr):
        return "".join(
            part.value
            for part in node.values
            if isinstance(part, ast.Constant) and isinstance(part.value, str)
        )
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add | ast.Mod):
        return _text(node.left)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "format":
        return _text(node.func.value)
    return None


def built_codes(tree: ast.Module) -> list[str]:
    """Each place a `flow.` code is assembled at run time, by line."""
    found = []
    for node in ast.walk(tree):
        text = _built_text(node)
        if text is not None and BUILT.fullmatch(text):
            found.append(f"line {getattr(node, 'lineno', 0)}: {ast.unparse(node)}")
    return found


def _imports(tree: ast.Module) -> dict[str, str]:
    """The catalogue names a module imports, by the name it uses for each."""
    return {
        alias.asname or alias.name: alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module == CATALOGUE_MODULE
        for alias in node.names
    }


def _module_aliases(tree: ast.Module) -> set[str]:
    """The names a module uses for the catalogue module itself."""
    package, _, leaf = CATALOGUE_MODULE.rpartition(".")
    names = {
        alias.asname or alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module == package
        for alias in node.names
        if alias.name == leaf
    }
    return names | {
        alias.asname
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
        if alias.name == CATALOGUE_MODULE and alias.asname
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
    return {path.relative_to(PACKAGES).as_posix(): _parse(path) for path in _sources()}


def test_the_code_grammar_is_the_contracts() -> None:
    assert CODE_PATTERN == r"^[a-z][a-z0-9]*(\.[a-z0-9_]+)+$"  # contracts/common/finding.tsp, FindingCode
    assert CODE.fullmatch("flow.load.invalid_v2")
    assert is_flow_code("flow.load.invalid_v2")


def test_the_scans_read_every_package_source() -> None:
    names = set(_trees())
    assert "benchhand-core/src/benchhand_core/flow/loader.py" in names
    assert "benchhand-contracts/src/benchhand_contracts/__init__.py" in names
    assert {name for name in EXCLUDED if (PACKAGES / name).is_file()} == set(EXCLUDED)


def test_the_catalogue_holds_every_flow_code_and_nothing_defines_one_elsewhere() -> None:
    catalogue = _parse(CATALOGUE)
    assert len(_catalogue_constants(catalogue)) > 60
    assert missing_codes(_trees(), catalogue) == []


def test_no_flow_code_is_assembled_at_run_time() -> None:
    faults = [f"{name}: {fault}" for name, tree in _trees().items() for fault in built_codes(tree)]
    assert faults == []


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


@pytest.mark.parametrize("code", ["flow.load.invalid_v2", "flow.load.x", "flow.a.b.c"])
def test_a_code_that_fits_the_grammar_is_caught(code: str) -> None:
    assert missing_codes({"m.py": ast.parse(f"x = {code!r}")}, ast.parse("")) == [f"m.py: {code}"]


@pytest.mark.parametrize("code", [*NOT_CODES, "flow", "flow.", "Flow.load.x", "flow.load.X", "load.flow.x"])
def test_a_tool_or_file_name_is_no_finding_code(code: str) -> None:
    assert not is_flow_code(code)


@pytest.mark.parametrize(
    "line",
    [
        'x = f"flow.{area}.x"',
        'x = "flow." + area',
        'x = "flow.load." + area',
        'x = "flow.%s.x" % area',
        'x = "flow.{}.x".format(area)',
        'x = f"flow.load.{name}"',
    ],
)
def test_a_flow_code_built_at_run_time_is_caught(line: str) -> None:
    assert len(built_codes(ast.parse(line))) == 1


@pytest.mark.parametrize(
    "line",
    [
        'x = f"flow.yaml has {n} lines"',
        'x = f"flow.{name} must be from 1 to {ceiling}"',
        'x = "flow.yaml is " + why',
        'x = "a" + "b"',
        'x = f"{a}.flow.b"',
    ],
)
def test_a_message_that_names_a_file_or_a_setting_is_no_built_code(line: str) -> None:
    assert built_codes(ast.parse(line)) == []


# --- the emitters ----------------------------------------------------------------------------------------------

type Spec = tuple[int | None, str]
type Sinks = dict[str, dict[tuple[str, str], set[Spec]]]
type Scope = ast.Module | ast.FunctionDef | ast.AsyncFunctionDef

ANY = ""  # the module of a seed sink: the name alone
_RECORD_HELPERS = ("error", "warning", "info")


def _seeds(finding: Spec, load_issue: Spec, helper: Spec) -> dict[tuple[str, str], set[Spec]]:
    seeds = {(ANY, "Finding"): {finding}, (ANY, "LoadIssue"): {load_issue}}
    return seeds | {(ANY, name): {helper} for name in _RECORD_HELPERS}


_SEEDS: Sinks = {
    "code": _seeds((None, "code"), (0, "code"), (0, "code")),
    "message": _seeds((None, "message"), (7, "message"), (2, "message")),
}


@dataclass(frozen=True)
class Use:
    """A call, the module it is in, the innermost function (or the module) around it and that unit's dotted name."""

    module: str
    node: ast.Call
    scope: Scope
    qualname: str


def _uses(module: str, tree: ast.Module) -> list[Use]:
    found: list[Use] = []

    def visit(node: ast.AST, scope: Scope, qualname: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
                inner = scope if isinstance(child, ast.ClassDef) else child
                visit(child, inner, f"{qualname}.{child.name}" if qualname else child.name)
                continue
            if isinstance(child, ast.Call):
                found.append(Use(module, child, scope, qualname or "<module>"))
            visit(child, scope, qualname)

    visit(tree, tree, "")
    return found


def _callee(call: ast.Call) -> str:
    if isinstance(call.func, ast.Name):
        return call.func.id
    return call.func.attr if isinstance(call.func, ast.Attribute) else ""


def _params(scope: Scope) -> list[Spec]:
    """The parameters a caller can pass, by position and name, without `self` or `cls`."""
    if isinstance(scope, ast.Module):
        return []
    positional = [*scope.args.posonlyargs, *scope.args.args]
    if positional and positional[0].arg in ("self", "cls"):
        positional = positional[1:]
    named: list[Spec] = [(index, arg.arg) for index, arg in enumerate(positional)]
    return [*named, *((None, arg.arg) for arg in scope.args.kwonlyargs)]


def _argument(call: ast.Call, spec: Spec) -> ast.expr | None:
    """The expression a call passes for `spec`, or None when it isn't visible."""
    index, name = spec
    for keyword in call.keywords:
        if keyword.arg == name:
            return keyword.value
    if (
        index is not None
        and index < len(call.args)
        and not any(isinstance(a, ast.Starred) for a in call.args)
    ):
        return call.args[index]
    return None


def _module_key(name: str) -> str:
    """The module `from benchhand_core.flow.<module> import` names, as a path under `benchhand_core/`."""
    return name.removeprefix("benchhand_core.").replace(".", "/") + ".py"


def _origins(module: str, tree: ast.Module) -> dict[str, str]:
    """The module each name a flow module imports from another flow module comes from."""
    return {
        alias.asname or alias.name: _module_key(node.module)
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
        and node.module is not None
        and node.module.startswith(f"{FLOW_MODULES}.")
        for alias in node.names
    }


def _resolve(
    known: Mapping[tuple[str, str], set[Spec]], use: Use, origins: Mapping[str, str]
) -> tuple[str, str] | None:
    """The sink a call names: the function its own module defines, then the one the module imports it from, then a
    seed."""
    name = _callee(use.node)
    for module in (use.module, origins.get(name, ANY), ANY):
        if (module, name) in known:
            return (module, name)
    return None


def _lookup(known: Mapping[tuple[str, str], set[Spec]], use: Use, origins: Mapping[str, str]) -> set[Spec]:
    """The sink specs of the function a call names, empty for a call of no sink."""
    key = _resolve(known, use, origins)
    return set() if key is None else known[key]


def derive_sinks(trees: Mapping[str, ast.Module]) -> Sinks:
    """The seeds, and every function that passes a parameter on as a sink's code or message, until none is added."""
    sinks: Sinks = {role: {key: set(specs) for key, specs in seeds.items()} for role, seeds in _SEEDS.items()}
    origins = {module: _origins(module, tree) for module, tree in trees.items()}
    uses = [use for module, tree in trees.items() for use in _uses(module, tree)]
    changed = True
    while changed:
        changed = False
        for known in sinks.values():
            for use in uses:
                if isinstance(use.scope, ast.Module):
                    continue
                for spec in tuple(_lookup(known, use, origins[use.module])):
                    arg = _argument(use.node, spec)
                    passed = {p for p in _params(use.scope) if isinstance(arg, ast.Name) and p[1] == arg.id}
                    if not passed:
                        continue
                    specs = known.setdefault((use.module, use.scope.name), set())
                    changed |= not specs.issuperset(passed)
                    specs.update(passed)
    return sinks


def _own(scope: Scope) -> Iterator[ast.AST]:
    """The nodes of `scope`, not those of a function nested in it."""
    stack: list[ast.AST] = list(scope.body)
    while stack:
        node = stack.pop()
        yield node
        stack.extend(
            child
            for child in ast.iter_child_nodes(node)
            if not isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda)
        )


def _assigned(node: ast.AST, name: str) -> list[ast.expr | None]:
    """The values `node` assigns to `name` by a plain assignment."""
    if isinstance(node, ast.Assign):
        targets, value = node.targets, node.value
    elif isinstance(node, ast.AnnAssign):
        targets, value = [node.target], node.value
    else:
        return []
    return [value for target in targets if isinstance(target, ast.Name) and target.id == name]


def _bindings(scope: Scope, name: str) -> list[ast.expr | None]:
    """What `name` is bound to in `scope`: each assigned value, and None for any other binding or a parameter."""
    plain: list[ast.expr | None] = []
    stores = 0
    for node in _own(scope):
        stores += isinstance(node, ast.Name) and node.id == name and isinstance(node.ctx, ast.Store)
        plain.extend(_assigned(node, name))
    if stores != len(plain) or any(p[1] == name for p in _params(scope)):
        plain.append(None)
    return plain


def _module_value(tree: ast.Module, name: str) -> ast.expr | None:
    """The value a module binds `name` to at top level, when it binds it exactly once and in no other way."""
    values = [value for node in tree.body for value in _assigned(node, name)]
    stores = sum(
        isinstance(n, ast.Name) and n.id == name and isinstance(n.ctx, ast.Store) for n in ast.walk(tree)
    )
    return values[0] if len(values) == 1 and stores == 1 else None


@dataclass(frozen=True)
class Context:
    """What judging one message needs: the module, where the message is, the parameters that pass it on, the rules,
    and the helpers being read (so a helper that calls itself is read once)."""

    module: str
    tree: ast.Module
    qualname: str
    scope: Scope
    passed: frozenset[str]
    rules: Rules
    helpers: frozenset[str] = frozenset()

    @property
    def site(self) -> str:
        return f"{self.module}:{self.qualname}"

    @property
    def allowed(self) -> Mapping[str, str]:
        return self.rules.allowed.get(self.site, {})

    def at(self, qualname: str, scope: Scope) -> Context:
        """The context of another unit of the same module, with no parameter passed on."""
        return replace(self, qualname=qualname, scope=scope, passed=frozenset())


def _lookup_faults(table: ast.expr, ctx: Context) -> list[str]:
    """Why `table` isn't a module-level dict whose values are all permitted message forms, judged at the module's
    own site (`<module>`)."""
    value = _module_value(ctx.tree, table.id) if isinstance(table, ast.Name) else None
    if not isinstance(value, ast.Dict):
        return [f"`{ast.unparse(table)}` is no module-level table of messages"]
    inner = ctx.at("<module>", ctx.tree)
    return [f"in {inner.site}: {fault}" for item in value.values for fault in _why_not(item, inner)]


def _why_not(expr: ast.expr | None, ctx: Context, seen: frozenset[str] = frozenset()) -> list[str]:
    """Why `expr` isn't a permitted message: nothing when it is a constant, an f-string of allowed expressions, a
    name bound here only to permitted forms, a parameter that call sites check, a lookup in a table of constants,
    or a conditional of those."""
    if expr is None:
        return ["a binding that isn't a plain assignment"]
    if _text(expr) is not None:
        return []
    if isinstance(expr, ast.JoinedStr):
        return _interpolations(expr, ctx)
    if isinstance(expr, ast.IfExp):
        return [*_why_not(expr.body, ctx, seen), *_why_not(expr.orelse, ctx, seen)]
    if isinstance(expr, ast.Name):
        return _name_faults(expr.id, ctx, seen)
    if isinstance(expr, ast.Subscript):
        return _lookup_faults(expr.value, ctx)
    if isinstance(expr, ast.Call) and (table := _get_table(expr)) is not None:
        return [*_lookup_faults(table, ctx), *_why_not(expr.args[1], ctx, seen)]
    return [f"`{ast.unparse(expr)}` is a {type(expr).__name__}, not a permitted message form"]


def _get_table(call: ast.Call) -> ast.expr | None:
    """The table of a `TABLE.get(key, default)` call, or None for any other call."""
    if (
        isinstance(call.func, ast.Attribute)
        and call.func.attr == "get"
        and len(call.args) == 2
        and not call.keywords
    ):
        return call.func.value
    return None


def _helper_faults(call: ast.Call, ctx: Context) -> list[str]:
    """Why a call interpolated into a message isn't a function of this module whose every return is a permitted
    message form, judged at the helper's own site."""
    name = call.func.id if isinstance(call.func, ast.Name) else ""
    found = [n for n in ctx.tree.body if isinstance(n, ast.FunctionDef) and n.name == name]
    if not found or name in ctx.helpers:
        return [] if found else [f"`{ast.unparse(call)}` is no function of this module"]
    inner = replace(ctx.at(name, found[0]), helpers=ctx.helpers | {name})
    returns = [node.value for node in _own(found[0]) if isinstance(node, ast.Return)]
    return [f"in {inner.site}: {fault}" for value in returns for fault in _why_not(value, inner)]


def _interpolations(expr: ast.JoinedStr, ctx: Context) -> list[str]:
    values = [part.value for part in expr.values if isinstance(part, ast.FormattedValue)]
    texts = [ast.unparse(value) for value in values]
    ctx.rules.used.update((ctx.site, text) for text in texts if text in ctx.allowed)
    faults = [f"interpolates {{{text}}}" for text in texts if text not in ctx.allowed]
    calls = [
        value
        for value, text in zip(values, texts, strict=True)
        if isinstance(value, ast.Call) and text in ctx.allowed
    ]
    return [*faults, *(fault for call in calls for fault in _helper_faults(call, ctx))]


def _name_faults(name: str, ctx: Context, seen: frozenset[str]) -> list[str]:
    if name in ctx.passed:
        return []
    if name in seen:
        return [f"`{name}` is bound to itself"]
    values = _bindings(ctx.scope, name)
    if values:
        return [fault for value in values for fault in _why_not(value, ctx, seen | {name})]
    fixed = _module_value(ctx.tree, name)
    if fixed is not None and _text(fixed) is not None:
        return []
    return [f"`{name}` is bound elsewhere"]


@dataclass
class Rules:
    """What the emitter checks allow: the interpolations per site, the codes that are no catalogue constant per site,
    the names the catalogue defines. `used` collects the allowlist entries the checks needed."""

    allowed: Mapping[str, Mapping[str, str]]
    codes: Mapping[str, Mapping[str, str]]
    names: set[str]
    used: set[tuple[str, str]]


@dataclass(frozen=True)
class Unit:
    """A module under check: its name, tree, and the module each flow name it imports comes from."""

    module: str
    tree: ast.Module
    origins: Mapping[str, str]


def message_faults(unit: Unit, sinks: Sinks, rules: Rules) -> list[str]:
    """Each message that reaches a finding in `unit` and isn't a permitted form."""
    faults = []
    for use in _uses(unit.module, unit.tree):
        specs = _lookup(sinks["message"], use, unit.origins)
        if not specs:
            continue
        own = sinks["message"].get((unit.module, getattr(use.scope, "name", "")), set())
        site = f"{unit.module}:{use.qualname}"
        ctx = Context(
            unit.module, unit.tree, use.qualname, use.scope, frozenset(name for _, name in own), rules
        )
        args = [_argument(use.node, spec) for spec in sorted(specs, key=str)]
        shown = [arg for arg in args if arg is not None]
        why = (
            [fault for arg in shown for fault in _why_not(arg, ctx)]
            if shown
            else ["the message isn't visible"]
        )
        faults.extend(f"{site}:{use.node.lineno}: {fault}" for fault in why)
    return faults


def _is_catalogue_ref(arg: ast.expr, tree: ast.Module, passed: set[str], names: set[str]) -> bool:
    """A code that is a catalogue constant: a name the module imports, which the catalogue defines (another flow
    module may re-export it), an attribute of the catalogue module, or a parameter that call sites check."""
    if isinstance(arg, ast.Name):
        imported = {
            alias.asname or alias.name
            for n in ast.walk(tree)
            if isinstance(n, ast.ImportFrom)
            for alias in n.names
        }
        return arg.id in passed or (arg.id in names and arg.id in imported)
    return (
        isinstance(arg, ast.Attribute)
        and isinstance(arg.value, ast.Name)
        and arg.value.id in _module_aliases(tree)
        and arg.attr in names
    )


def code_faults(unit: Unit, sinks: Sinks, rules: Rules) -> list[str]:
    """Each code that reaches a finding in `unit` and isn't a catalogue constant or a listed expression."""
    faults = []
    for use in _uses(unit.module, unit.tree):
        own = sinks["code"].get((unit.module, getattr(use.scope, "name", "")), set())
        passed = {name for _, name in own}
        site = f"{unit.module}:{use.qualname}"
        for spec in sorted(_lookup(sinks["code"], use, unit.origins), key=str):
            arg = _argument(use.node, spec)
            if arg is None or _is_catalogue_ref(arg, unit.tree, passed, rules.names):
                continue
            if ast.unparse(arg) in rules.codes.get(site, {}):
                rules.used.add((site, ast.unparse(arg)))
                continue
            faults.append(f"{site}:{use.node.lineno}: code is `{ast.unparse(arg)}`, no catalogue constant")
    return faults


def _emitter_trees() -> dict[str, ast.Module]:
    paths = [path for root in EMITTERS for path in ([root] if root.is_file() else sorted(root.rglob("*.py")))]
    return {
        path.relative_to(SOURCE).as_posix(): _parse(path)
        for path in paths
        if path != CATALOGUE and "__pycache__" not in path.parts
    }


def unchecked_helpers(trees: Mapping[str, ast.Module], sinks: Sinks) -> list[str]:
    """Each function that passes a parameter on to a finding and that no scanned call site calls: its parameter
    reaches a finding unchecked."""
    origins = {module: _origins(module, tree) for module, tree in trees.items()}
    uses = [use for module, tree in trees.items() for use in _uses(module, tree)]
    called = {_resolve(known, use, origins[use.module]) for known in sinks.values() for use in uses}
    return [
        f"{module}:{name}: passes a parameter on to a finding, and no call site is checked"
        for known in sinks.values()
        for module, name in sorted(known)
        if module != ANY and (module, name) not in called
    ]


def emitter_faults(trees: dict[str, ast.Module], rules: Rules) -> list[str]:
    """Every message and code at an emitter of `trees` that isn't a permitted form."""
    sinks = derive_sinks(trees)
    faults = unchecked_helpers(trees, sinks)
    for module, tree in trees.items():
        unit = Unit(module, tree, _origins(module, tree))
        faults += message_faults(unit, sinks, rules)
        faults += code_faults(unit, sinks, rules)
    return faults


def _names() -> set[str]:
    return set(_catalogue_constants(_parse(CATALOGUE)))


def test_every_message_and_code_that_reaches_a_finding_is_permitted() -> None:
    rules = Rules(SITE_ALLOWED, SITE_CODES, _names(), set())
    assert emitter_faults(_emitter_trees(), rules) == []


def test_every_allowlisted_expression_is_in_use() -> None:
    # An allowlist entry no message or code at its site uses is a stale argument; each stays only while one needs it.
    rules = Rules(SITE_ALLOWED, SITE_CODES, _names(), set())
    emitter_faults(_emitter_trees(), rules)
    listed = {
        (site, text)
        for table in (SITE_ALLOWED, SITE_CODES)
        for site, texts in table.items()
        for text in texts
    }
    assert sorted(listed - rules.used) == []


def test_every_allowlisted_expression_has_a_reason() -> None:
    entries = [
        (site, text, why)
        for table in (SITE_ALLOWED, SITE_CODES)
        for site, t in table.items()
        for text, why in t.items()
    ]
    assert [(site, text) for site, text, why in entries if not why] == []


_HEAD = """
from benchhand_contracts import Finding
from benchhand_core.flow.findings import NOT_BOOLEAN, NOT_YAML
from benchhand_core.flow import findings
"""
_NAMES = {"NOT_BOOLEAN", "NOT_YAML"}


def _faults(
    body: str,
    allowed: Mapping[str, Mapping[str, str]] | None = None,
    codes: Mapping[str, Mapping[str, str]] | None = None,
) -> list[str]:
    """The faults of a module made of `body`, as module `m.py`."""
    return emitter_faults({"m.py": ast.parse(_HEAD + body)}, Rules(allowed or {}, codes or {}, _NAMES, set()))


def _sites(faults: list[str]) -> list[str]:
    return [fault.split(":")[1] for fault in faults]


@pytest.mark.parametrize(
    "body",
    [
        'def f():\n    return Finding(code=NOT_YAML, message="a fixed message")',
        'def f(line):\n    return Finding(code=NOT_YAML, message=f"at {line}")',
        'def f(a):\n    message = "one" if a else f"at {a}"\n    return Finding(code=NOT_YAML, message=message)',
        'def f(a):\n    message = "one"\n    if a:\n        message = f"at {a}"\n    return Finding(code=findings.NOT_YAML, message=message)',
        'def f(a):\n    return Finding(code=NOT_YAML, message="x" if a else "y")',
        'def h(message):\n    return Finding(code=NOT_YAML, message=message)\ndef f():\n    return h("fixed")',
        'def h(code, message):\n    return Finding(code=code, message=message)\ndef f():\n    return h(NOT_YAML, "fixed")',
        'FIXED = "fixed"\ndef f():\n    return Finding(code=NOT_YAML, message=FIXED)',
        'TABLE = {1: "a", 2: "b"}\ndef f(k):\n    return Finding(code=NOT_YAML, message=TABLE[k])',
        'TABLE = {1: "a", 2: "b"}\ndef f(k):\n    return Finding(code=NOT_YAML, message=TABLE.get(k, "c"))',
    ],
)
def test_a_constant_name_or_listed_f_string_message_is_permitted(body: str) -> None:
    allowed = {"m.py:f": {"line": "a line number", "a": "a count"}}
    assert _faults(body, allowed) == []


@pytest.mark.parametrize(
    ("message", "fragment"),
    [
        ('"at {}".format(text)', "Call"),
        ('"at %s" % text', "BinOp"),
        ('"at " + text', "BinOp"),
        ("str(text)", "Call"),
        ("text.message", "Attribute"),
        ("other()", "Call"),
        ("OTHER_NAME", "bound elsewhere"),
        ('f"at {text}"', "interpolates {text}"),
        ('f"at {text}" if text else "x"', "interpolates {text}"),
        ("OPEN[text]", "bound elsewhere"),
        ("TABLE.get(text, text)", "isn't a plain assignment"),
    ],
)
def test_a_message_built_from_text_the_checker_cannot_vouch_for_is_refused(
    message: str, fragment: str
) -> None:
    faults = _faults(
        f'TABLE = {{1: "a"}}\nOPEN = {{1: other}}\ndef f(text):\n    return Finding(code=NOT_YAML, message={message})'
    )
    assert len(faults) == 1
    assert fragment in faults[0]


@pytest.mark.parametrize(
    "body",
    [
        "def f(text):\n    message = text\n    return Finding(code=NOT_YAML, message=message)",
        'def f(text):\n    message = "x"\n    message += text\n    return Finding(code=NOT_YAML, message=message)',
        'def f(text):\n    message = "x"\n    message = str(text)\n    return Finding(code=NOT_YAML, message=message)',
        "def f(text):\n    for message in text:\n        return Finding(code=NOT_YAML, message=message)",
        "def f(text):\n    return Finding(code=NOT_YAML, message=text)",
        'def g():\n    return "x"\ndef f():\n    return Finding(code=NOT_YAML, message=g())',
        'FIXED = "a"\nFIXED = "b"\ndef f():\n    return Finding(code=NOT_YAML, message=FIXED)',
        'def f():\n    return Finding(code=NOT_YAML, message=Z)\nZ = f"{y}"',
    ],
)
def test_a_name_bound_to_anything_but_a_permitted_form_is_refused(body: str) -> None:
    assert _faults(body) != []


def test_a_parameter_passed_on_is_checked_at_its_call_sites() -> None:
    body = (
        "def h(message):\n    return Finding(code=NOT_YAML, message=message)\ndef f():\n    return h(missing)"
    )
    faults = _faults(body)
    assert len(faults) == 1
    assert faults[0].startswith("m.py:f:")


def test_a_parameter_passed_on_that_no_call_site_checks_is_refused() -> None:
    faults = _faults("def h(message):\n    return Finding(code=NOT_YAML, message=message)")
    assert faults == ["m.py:h: passes a parameter on to a finding, and no call site is checked"]


def test_a_message_through_a_helper_of_a_helper_is_checked_at_the_outer_call_site() -> None:
    body = (
        "def h(message):\n    return Finding(code=NOT_YAML, message=message)\n"
        "def g(text):\n    return h(text)\n"
        'def f():\n    return g(f"at {nope}")'
    )
    assert _sites(_faults(body)) == ["f"]


def test_a_helper_is_resolved_in_its_own_module() -> None:
    # `_refusal` of m.py passes its parameter on as a message; `_refusal` of n.py doesn't, so n.py is no emitter.
    first = ast.parse(
        _HEAD
        + "def _refusal(message):\n    return Finding(code=NOT_YAML, message=message)\n"
        + 'def g():\n    return _refusal("fixed")'
    )
    second = ast.parse("def _refusal(state):\n    return state\ndef f(text):\n    return _refusal(text)")
    assert emitter_faults({"m.py": first, "n.py": second}, Rules({}, {}, _NAMES, set())) == []


def test_an_interpolation_is_allowed_only_at_the_site_that_lists_it() -> None:
    body = (
        'def f(line):\n    return Finding(code=NOT_YAML, message=f"at {line}")\n'
        'def g(line):\n    return Finding(code=NOT_YAML, message=f"at {line}")'
    )
    assert _sites(_faults(body, {"m.py:f": {"line": "a line number"}})) == ["g"]


@pytest.mark.parametrize(
    "code",
    [
        '"flow.load.not_yaml"',
        "other()",
        "f'flow.{a}.x'",
        "findings_other.NOT_YAML",
        "OTHER",
        "text.code",
    ],
)
def test_a_code_that_is_no_catalogue_constant_is_refused(code: str) -> None:
    faults = _faults(f'def f(text, a):\n    return Finding(code={code}, message="x")')
    assert len(faults) == 1
    assert "no catalogue constant" in faults[0]


def test_a_listed_code_expression_is_allowed_at_its_site_only() -> None:
    body = 'def f(text):\n    return Finding(code=text.code, message="x")\ndef g(text):\n    return Finding(code=text.code, message="x")'
    assert _sites(_faults(body, codes={"m.py:f": {"text.code": "a record-layer code"}})) == ["g"]


def test_a_helper_that_emits_a_finding_is_checked_for_its_code_at_each_call_site() -> None:
    body = (
        "def h(code, message):\n    return Finding(code=code, message=message)\n"
        'def f():\n    return h("flow.load.x", "fixed")'
    )
    assert _sites(_faults(body)) == ["f"]
