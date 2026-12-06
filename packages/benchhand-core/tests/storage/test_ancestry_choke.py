# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""No mutation bypasses the choke point (spec 003, FR-063; ADR-0025; bhn-mol-9jv.11).

Every call in `storage/` and `record/store.py` that creates, writes, replaces, removes, renames or links a name,
or sets a mode, is lexically inside a `with ancestry.mutating(...)` block, or inside a function on the short
list of helpers whose every call is itself inside one. The proof is over the source, so a new mutation that
skips the choke point fails here before any behaviour test has to find it."""

from __future__ import annotations

import ast
from dataclasses import dataclass, field
from pathlib import Path

import benchhand_core

_PACKAGE = Path(benchhand_core.__file__).parent
_MODULES = (
    *sorted((_PACKAGE / "storage").glob("*.py")),
    _PACKAGE / "record" / "store.py",
    # the flow commit's writes, and the job journal's stand-in for spec 003's state open, go through the choke
    # point too
    _PACKAGE / "flow" / "commits.py",
    _PACKAGE / "flow" / "swap.py",
    _PACKAGE / "jobs" / "journal.py",
)

# `os` calls that change a name, a file's bytes or a mode. `os.open` counts only with a creating or writing
# flag; a read-only open changes nothing.
_OS_MUTATIONS = frozenset(
    {
        "mkdir",
        "makedirs",
        "rename",
        "renames",
        "replace",
        "link",
        "symlink",
        "unlink",
        "remove",
        "rmdir",
        "removedirs",
        "chmod",
        "fchmod",
        "lchmod",
        "chown",
        "fchown",
        "lchown",
        "truncate",
        "mkfifo",
        "mknod",
        "utime",
        "write",
        "pwrite",
        "writev",
        "pwritev",
        "ftruncate",
        "posix_fallocate",
    }
)
_OPEN_WRITES = frozenset({"O_CREAT", "O_WRONLY", "O_RDWR", "O_TRUNC", "O_APPEND"})
# A by-path mutation through any other module, or a `Path` method: storage reaches nothing by path.
_MODULE_MUTATIONS = {
    "shutil": frozenset(
        {"rmtree", "copy", "copy2", "copyfile", "copytree", "copymode", "copystat", "move", "chown"}
    ),
    "tempfile": frozenset({"mkstemp", "mkdtemp", "NamedTemporaryFile", "TemporaryDirectory"}),
    "sqlite3": frozenset({"connect"}),
}
_PATH_MUTATIONS = frozenset(
    {"mkdir", "write_text", "write_bytes", "touch", "unlink", "rmdir", "chmod", "symlink_to", "hardlink_to"}
)
# `Path.rename(target)` and `Path.replace(target)`: one positional argument and no keyword, which tells them from
# `str.replace(old, new)` and storage's own `SafeRoot.rename(name, new, into=...)`.
_PATH_MOVES = frozenset({"rename", "replace"})
# The SQL a state open runs (WAL, the version stamp, the schema write, the integrity check) changes the file and
# makes its sidecars: in these functions of these modules, a statement counts as a mutation. `None` is the whole
# module. The journal's own row writes run later on the connection the checked open gave.
_SQL_SCANNED: dict[str, frozenset[str] | None] = {
    "state.py": None,
    "journal.py": frozenset({"_prepare", "_jobs_statements"}),
}
_SQL_CALLS = frozenset({"execute", "executemany", "executescript"})

# The helpers that mutate and are only ever called under `ancestry.mutating`: the second half of the proof
# checks each call of each of them.
_GUARDED_HELPERS = {
    "paths.py": frozenset(
        {
            "_enter",
            "_enter_exact",
            "_make_private_child",
            "_replace_in",
            "_hold_made",
            "_set_mode",
            "_unset",
            "_remove_made",
        }
    ),
    "bounds.py": frozenset({"_remove"}),
    "store.py": frozenset(
        {
            "_enter_folder",
            "_replace_through",
            "_create_temporary",
            "_write_private",
            "_renamed",
            "_fill_journal",
            "_write_new",
            "_remove_flat_folder",
        }
    ),
    "journal.py": frozenset({"_prepare", "_jobs_statements"}),
    "state.py": frozenset(
        {
            "_prove_writable",
            "_connect",
            "_confirm",
            "_main_file",
            "_existing_file",
            "_write_marker",
            "_database_file",
            "_remove_database",
            "_write_intent",
            "_intent_present",
            "_claim_subfolder",
            "_check_sidecars",
            "_prepared",
            "_prepare",
            "_quick_check",
            "_check_rows",
            "_settle_schema",
        }
    ),
}


@dataclass
class _Scan(ast.NodeVisitor):
    """The mutating calls of one module, and the calls of its guarded helpers, that no `with
    ancestry.mutating(...)` encloses and no guarded helper contains. `constants` are the module's own
    `NAME = expression` assignments, so an `os.open` flag held in one is read through it."""

    helpers: frozenset[str]
    sql: frozenset[str] | None = frozenset()  # the functions whose SQL counts; None for every one
    constants: dict[str, ast.expr] = field(default_factory=dict)
    found: list[str] = field(default_factory=list)
    defined: set[str] = field(default_factory=set)
    every: bool = False  # count every mutation, guarded or not
    _guarded: int = 0
    _function: list[str] = field(default_factory=list)

    def visit_Module(self, node: ast.Module) -> None:
        for statement in node.body:
            if isinstance(statement, ast.Assign) and len(statement.targets) == 1:
                target = statement.targets[0]
                if isinstance(target, ast.Name):
                    self.constants[target.id] = statement.value
        self.generic_visit(node)

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self.defined.add(node.name)
        self._function.append(node.name)
        self.generic_visit(node)
        self._function.pop()

    visit_AsyncFunctionDef = visit_FunctionDef  # type: ignore[assignment]

    def visit_With(self, node: ast.With) -> None:
        guards = any(_is_mutating(item.context_expr) for item in node.items)
        for item in node.items:
            self.visit(item)
        self._guarded += guards
        for statement in node.body:
            self.visit(statement)
        self._guarded -= guards

    def visit_Call(self, node: ast.Call) -> None:
        inside = self._function[-1] if self._function else "<module>"
        what = (
            _mutation(node, self.constants)
            or self._sql(node, inside)
            or (_name(node.func) if _name(node.func) in self.helpers else None)
        )
        unguarded = self.every or not self._guarded
        if what is not None and unguarded and inside not in self.helpers:
            self.found.append(f"{inside}:{node.lineno} {what}")
        self.generic_visit(node)

    def _sql(self, node: ast.Call, inside: str) -> str | None:
        func = node.func
        if not isinstance(func, ast.Attribute) or func.attr not in _SQL_CALLS:
            return None
        return f".{func.attr} (SQL)" if self.sql is None or inside in self.sql else None

    def found_in(self, path: Path) -> bool:
        """Whether `path` holds any mutating call at all, guarded or not."""
        self.every = True
        self.visit(ast.parse(path.read_text(encoding="utf-8")))
        return bool(self.found)


def _name(func: ast.expr) -> str | None:
    return func.id if isinstance(func, ast.Name) else None


def _is_mutating(expr: ast.expr) -> bool:
    if not isinstance(expr, ast.Call):
        return False
    func = expr.func
    if isinstance(func, ast.Name):  # inside `storage/ancestry.py` itself
        return func.id == "mutating"
    if isinstance(func, ast.Attribute):
        return func.attr == "mutating" and isinstance(func.value, ast.Name) and func.value.id == "ancestry"
    return False


def _mutation(node: ast.Call, constants: dict[str, ast.expr]) -> str | None:
    func = node.func
    if isinstance(func, ast.Name):
        return _bare(func.id, node)
    if not isinstance(func, ast.Attribute):
        return None
    owner = func.value.id if isinstance(func.value, ast.Name) else None
    if owner == "os":
        if func.attr in _OS_MUTATIONS:
            return f"os.{func.attr}"
        if func.attr == "open" and _writes(node, constants):
            return "os.open"
        return None
    if owner in _MODULE_MUTATIONS:
        return f"{owner}.{func.attr}" if func.attr in _MODULE_MUTATIONS[owner] else None
    if func.attr in _PATH_MOVES and len(node.args) == 1 and not node.keywords:
        return f".{func.attr}"
    return f".{func.attr}" if func.attr in _PATH_MUTATIONS else None


def _bare(name: str, node: ast.Call) -> str | None:
    """A builtin `open` for writing, or the no-replace `rename` function `bundles` loads through ctypes."""
    if name == "open":
        mode = node.args[1] if len(node.args) > 1 else None
        if isinstance(mode, ast.Constant) and isinstance(mode.value, str) and set(mode.value) & set("wax+"):
            return "open"
        return None
    return "rename (ctypes)" if name == "rename" else None


def _writes(node: ast.Call, constants: dict[str, ast.expr]) -> bool:
    """An `os.open` whose flags, positional or `flags=`, read through the module's constants, create or write.
    Flags the scan can't read (a parameter, `*args`, `**kwargs`, none found at all) count as writing."""
    flags = node.args[1] if len(node.args) > 1 and not isinstance(node.args[1], ast.Starred) else None
    for keyword in node.keywords:
        if keyword.arg == "flags":
            flags = keyword.value
    if flags is None:
        return True
    return _flag_writes(flags, constants, 0)


def _flag_writes(expr: ast.expr, constants: dict[str, ast.expr], depth: int) -> bool:
    if depth > 8:
        return True
    for node in ast.walk(expr):
        if isinstance(node, ast.Call) and _name(node.func) == "getattr":
            flag = _os_flag(node)
            if flag is None or flag in _OPEN_WRITES:
                return True
        if isinstance(node, ast.Attribute) and node.attr in _OPEN_WRITES:
            return True
        if isinstance(node, ast.Name) and node.id not in ("os", "getattr"):
            value = constants.get(node.id)
            if value is None or _flag_writes(value, constants, depth + 1):
                return True
    return False


def _os_flag(node: ast.Call) -> str | None:
    """The flag `getattr(os, "O_...", default)` reads, a platform's optional flag; None for any other `getattr`."""
    if len(node.args) < 2 or node.keywords:
        return None
    owner, name = node.args[0], node.args[1]
    if not (isinstance(owner, ast.Name) and owner.id == "os"):
        return None
    if not (isinstance(name, ast.Constant) and isinstance(name.value, str)):
        return None
    if any(not isinstance(default, ast.Constant) for default in node.args[2:]):
        return None
    return name.value


def _scan(path: Path) -> _Scan:
    scan = _Scan(_GUARDED_HELPERS.get(path.name, frozenset()), _SQL_SCANNED.get(path.name, frozenset()))
    scan.visit(ast.parse(path.read_text(encoding="utf-8")))
    return scan


def _unguarded(path: Path) -> list[str]:
    return [f"{path.name}:{line}" for line in _scan(path).found]


def test_every_guarded_helper_is_a_function_of_its_module() -> None:
    """A helper renamed away would let its old name stand for a check that no longer runs."""
    for path in _MODULES:
        helpers = _GUARDED_HELPERS.get(path.name, frozenset())
        assert helpers <= _scan(path).defined, (path.name, helpers - _scan(path).defined)
    assert set(_GUARDED_HELPERS) <= {path.name for path in _MODULES}


def test_every_mutating_call_in_storage_and_the_record_store_is_under_the_choke_point() -> None:
    unguarded = [line for path in _MODULES for line in _unguarded(path)]
    assert unguarded == [], "\n".join(unguarded)


# Modules outside spec 003's storage layer that still write by their own means, each owned by another bead
# (bhn-mol-9jv.11's PR body lists them for the lead). A module that starts to write, or one dropped from
# `_MODULES`, fails the test below, so the scan's coverage can only shrink by an edit to this list.
_OUTSIDE_THE_SCAN = frozenset(
    {
        "jobs/service.py",
        "jobs/store.py",
        "jobs/supervisor.py",  # `os.write` to the status pipe it is handed, no name
        "middleware/audit.py",
        "middleware/chain_log.py",  # `os.write` to the log descriptor it is handed
        "middleware/containment.py",
        "middleware/logs_zone.py",
        "record/migrate/inventory.py",
        "record/migrate/service.py",
    }
)


def test_every_module_that_writes_is_scanned_or_listed_outside_the_scan() -> None:
    """Dropping `record/store.py` (or any storage module) from the scan fails here: it writes, and it isn't on
    the list of writers outside the scan."""
    scanned = {path.relative_to(_PACKAGE).as_posix() for path in _MODULES}
    writers = {
        path.relative_to(_PACKAGE).as_posix()
        for path in _PACKAGE.rglob("*.py")
        if _Scan(frozenset()).found_in(path)
    }
    assert writers - scanned == _OUTSIDE_THE_SCAN
    assert "record/store.py" in writers and "storage/paths.py" in writers


def test_the_scan_finds_a_mutation_outside_the_choke_point() -> None:
    """The scan's own check: each kind of mutation it knows, written outside a `with ancestry.mutating(...)`,
    is found, and the same call inside one is not."""
    calls = (
        "os.mkdir('a', dir_fd=fd)",
        "os.rename('a', 'b', src_dir_fd=fd, dst_dir_fd=fd)",
        "os.unlink('a', dir_fd=fd)",
        "os.fchmod(fd, 0o700)",
        "os.link('a', 'b', src_dir_fd=fd, dst_dir_fd=fd)",
        "os.open('a', os.O_WRONLY | os.O_CREAT, dir_fd=fd)",
        "rename(fd, b'a', fd, b'b')",
        "sqlite3.connect('x')",
        "Path('x').write_text('y')",
        "_enter(fd, 'a', (), create)",
        "os.write(fd, b'x')",
        "os.ftruncate(fd, 0)",
        "os.open('a', flags=os.O_WRONLY, dir_fd=fd)",
        "os.open('a', getattr(os, 'O_WRONLY', 0), dir_fd=fd)",
        "os.open('a', getattr(os, name, 0), dir_fd=fd)",
        "os.open('a', *spec)",
        "Path('x').rename('y')",
        "Path('x').replace('y')",
        "connection.execute('PRAGMA journal_mode=WAL')",
    )
    for call in calls:
        outside = f"def f():\n    {call}\n"
        inside = f"def f():\n    with ancestry.mutating(chain):\n        {call}\n"
        assert _found(outside) != [], call
        assert _found(inside) == [], call
    assert _found("def f():\n    os.open('a', os.O_RDONLY, dir_fd=fd)\n") == []
    assert _found("def f():\n    os.open('a', flags=os.O_RDONLY, dir_fd=fd)\n") == []
    assert _found("def f():\n    os.open('a', getattr(os, 'O_PATH', 0) | os.O_DIRECTORY, dir_fd=fd)\n") == []
    assert _found("def f():\n    name.replace('a', 'b')\n") == []


def _found(source: str) -> list[str]:
    scan = _Scan(frozenset({"_enter"}), None)
    scan.visit(ast.parse(source))
    return scan.found
