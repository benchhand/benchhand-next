# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The state database on real SQLite: location, WAL, the reset rule, the unavailable state, the table registry
and FR-063's boundary (spec 003, FR-039 to FR-043, FR-063; quickstart.md scenario 7)."""

from __future__ import annotations

import os
import sqlite3
import stat
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from benchhand_core.storage import ProjectLayout, state
from benchhand_core.storage.state import (
    STORAGE_TABLES,
    StateDatabase,
    StateOpening,
    StateUnavailable,
    StateUnavailableReason,
    TableRegistry,
    TableSchema,
    storage_registry,
)

_SIDECARS = ("state.sqlite-wal", "state.sqlite-shm", "state.sqlite-journal")


@pytest.fixture
def project(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    root.mkdir()
    return root


@pytest.fixture
def connects(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every path SQLite was asked to open, so a test can show that a refusal came before any open."""
    calls: list[str] = []
    real = sqlite3.connect

    def recording(database: str, *args: object, **kwargs: object) -> sqlite3.Connection:
        calls.append(database)
        return real(database, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(state.sqlite3, "connect", recording)
    return calls


@pytest.fixture
def opened() -> Iterator[list[StateOpening]]:
    """The openings a test made, closed at its end."""
    openings: list[StateOpening] = []
    yield openings
    for opening in openings:
        if isinstance(opening.state, StateDatabase):
            opening.state.close()


def _open(
    opened: list[StateOpening],
    root: Path,
    state_dir: Path | None = None,
    registry: TableRegistry | None = None,
) -> StateOpening:
    opening = (registry or storage_registry()).open(ProjectLayout(root), state_dir, state.StateLimits(0.2))
    opened.append(opening)
    return opening


def _database(opening: StateOpening) -> StateDatabase:
    assert isinstance(opening.state, StateDatabase), opening
    return opening.state


def _refusal(opening: StateOpening, reason: StateUnavailableReason) -> StateUnavailable:
    assert isinstance(opening.state, StateUnavailable), opening
    assert opening.state.reason == reason, opening
    return opening.state


def _codes(opening: StateOpening) -> list[tuple[str, str]]:
    return [(finding.code, finding.severity.value) for finding in opening.findings]


def _tables(database: StateDatabase) -> set[str]:
    rows = database.connection.execute("SELECT name FROM sqlite_schema WHERE type = 'table'")
    return {name for (name,) in rows}


def _user_version(path: Path) -> int:
    connection = sqlite3.connect(path)
    try:
        return connection.execute("PRAGMA user_version").fetchone()[0]
    finally:
        connection.close()


# The open and the registry.


def test_a_fresh_database_is_wal_with_the_registered_tables(
    project: Path, opened: list[StateOpening]
) -> None:
    """FR-039, FR-043: .benchhand/state.sqlite in WAL mode, the four storage tables, no audit table."""
    opening = _open(opened, project)
    database = _database(opening)
    assert opening.findings == ()
    assert database.path == ProjectLayout(project).state_database
    assert database.connection.execute("PRAGMA journal_mode").fetchone() == ("wal",)
    # STUB(bhn-fz5a): spec 004's journal registers `jobs`, which joins this set at its swap.
    assert _tables(database) == {"objects_index", "object_uses", "leases", "staged_results"}
    assert database.tables == tuple(schema.name for schema in STORAGE_TABLES)
    assert not any("audit" in name for name in _tables(database))
    assert _user_version(database.path) == storage_registry().schema_version


def test_a_good_open_lists_the_anchored_path(project: Path, opened: list[StateOpening]) -> None:
    """FR-063: after the open, PRAGMA database_list names the path the walk checked."""
    database = _database(_open(opened, project))
    listed = [file for _, name, file in database.connection.execute("PRAGMA database_list") if name == "main"]
    assert listed == [os.path.realpath(ProjectLayout(project).state_database)]


def test_a_second_open_keeps_the_rows(project: Path, opened: list[StateOpening]) -> None:
    """The reset rule spares a good file: the same version opens without a finding and keeps its rows."""
    first = _database(_open(opened, project))
    first.connection.execute("INSERT INTO object_uses VALUES ('a', 'b')")
    first.close()
    second = _open(opened, project)
    assert second.findings == ()
    assert _database(second).connection.execute("SELECT * FROM object_uses").fetchall() == [("a", "b")]


def test_an_owner_learns_from_the_registry_whether_the_database_is_available(
    project: Path, opened: list[StateOpening]
) -> None:
    """FR-043: a registered table is created, and its owner asks the registry for the database or the reason."""
    jobs = TableSchema("jobs_standin", ("CREATE TABLE jobs_standin (job_id TEXT PRIMARY KEY) STRICT",))
    registry = storage_registry()
    registry.register(jobs)
    database = _database(_open(opened, project, registry=registry))
    assert "jobs_standin" in _tables(database)
    assert registry.available("jobs_standin") is database
    database.close()

    held = _locked(ProjectLayout(project).state_database)
    try:
        other = storage_registry()
        other.register(jobs)
        _open(opened, project, registry=other)
        assert other.available("jobs_standin") == StateUnavailable(StateUnavailableReason.locked)
    finally:
        held.close()
    with pytest.raises(KeyError):
        registry.available("unregistered")
    with pytest.raises(RuntimeError):
        registry.register(TableSchema("late", ("CREATE TABLE late (x TEXT) STRICT",)))


def test_changing_a_table_changes_the_schema_version() -> None:
    """R11: the user_version covers every registered table, so a changed table means a fresh file."""
    changed = TableSchema("leases", ("CREATE TABLE leases (subject TEXT PRIMARY KEY) STRICT",))
    others = [schema for schema in STORAGE_TABLES if schema.name != "leases"]
    assert TableRegistry([*others, changed]).schema_version != storage_registry().schema_version
    assert TableRegistry(reversed(STORAGE_TABLES)).schema_version == storage_registry().schema_version


@pytest.mark.parametrize(
    ("name", "statements"),
    [
        ("audit_log", ("CREATE TABLE audit_log (x TEXT)",)),
        ("Bad-Name", ("CREATE TABLE x (y TEXT)",)),
        ("empty", ()),
        ("other", ("CREATE TABLE not_other (x TEXT)",)),
        ("two", ("CREATE TABLE two (x TEXT); DROP TABLE leases",)),
    ],
)
def test_a_table_schema_outside_the_rules_is_refused(name: str, statements: tuple[str, ...]) -> None:
    """FR-043: no audit table; each statement creates only its own table."""
    with pytest.raises(ValueError):
        TableSchema(name, statements)


def test_a_table_is_registered_once() -> None:
    with pytest.raises(ValueError, match="already registered"):
        TableRegistry([*STORAGE_TABLES, STORAGE_TABLES[0]])


# The reset rule.


def _torn(path: Path) -> None:
    path.write_bytes(b"not a database, torn mid-write " * 64)


def _unknown_version(path: Path) -> None:
    connection = sqlite3.connect(path)
    connection.execute("CREATE TABLE leftover (x)")
    connection.execute("PRAGMA user_version = 7")
    connection.commit()
    connection.close()


def _corrupt_pages(path: Path) -> None:
    connection = sqlite3.connect(path)
    connection.execute("CREATE TABLE filler (x)")
    connection.executemany("INSERT INTO filler VALUES (?)", [("x" * 500,) for _ in range(400)])
    connection.execute(f"PRAGMA user_version = {storage_registry().schema_version}")
    connection.commit()
    connection.close()
    data = bytearray(path.read_bytes())
    data[4096 * 2 : 4096 * 6] = b"\xff" * (4096 * 4)
    path.write_bytes(bytes(data))


@pytest.mark.parametrize(
    "damage", [_torn, _unknown_version, _corrupt_pages], ids=["torn", "version", "pages"]
)
def test_a_bad_file_is_replaced_and_reported_as_info(
    project: Path, monkeypatch: pytest.MonkeyPatch, opened: list[StateOpening], damage: Callable[[Path], None]
) -> None:
    """FR-041: the file is deleted with its sidecars and started afresh; info, no exception."""
    path = ProjectLayout(project).state_database
    path.parent.mkdir()
    damage(path)
    for name in _SIDECARS:
        path.with_name(name).write_bytes(b"stale sidecar " * 64)
    seen: list[list[str]] = []
    real = sqlite3.connect

    def looking(database: str, *args: object, **kwargs: object) -> sqlite3.Connection:
        seen.append(sorted(entry.name for entry in path.parent.iterdir()))
        return real(database, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(state.sqlite3, "connect", looking)
    opening = _open(opened, project)
    database = _database(opening)
    assert _codes(opening) == [("state.database_reset", "info")]
    assert opening.findings[0].path == ".benchhand/state.sqlite"
    assert "leftover" not in _tables(database) and "filler" not in _tables(database)
    assert database.connection.execute("PRAGMA journal_mode").fetchone() == ("wal",)
    # The fresh open found the new file alone: the stale sidecars went with the old one.
    assert seen[-1] == ["state.sqlite"]


def test_a_deleted_database_costs_nothing_but_a_fresh_file(project: Path, opened: list[StateOpening]) -> None:
    """FR-040, SC-006 (database half): delete the file and its sidecars mid-session; the next open succeeds."""
    layout = ProjectLayout(project)
    first = _database(_open(opened, project))
    first.connection.execute("INSERT INTO object_uses VALUES ('a', 'b')")
    for name in ("state.sqlite", "state.sqlite-wal", "state.sqlite-shm"):
        (layout.machine / name).unlink(missing_ok=True)
    second = _open(opened, project)
    assert second.findings == ()
    assert _database(second).connection.execute("SELECT count(*) FROM object_uses").fetchone() == (0,)


# The unavailable state.


def _locked(path: Path) -> sqlite3.Connection:
    holder = sqlite3.connect(path, isolation_level=None)
    holder.execute("PRAGMA locking_mode = EXCLUSIVE")
    holder.execute("BEGIN EXCLUSIVE")
    return holder


def test_a_locked_database_is_unavailable(project: Path, opened: list[StateOpening]) -> None:
    """R11: locked past busy_timeout gives StateUnavailable and state.unavailable (info), never an exception."""
    path = ProjectLayout(project).state_database
    _database(_open(opened, project)).close()
    held = _locked(path)
    try:
        opening = _open(opened, project)
    finally:
        held.close()
    _refusal(opening, StateUnavailableReason.locked)
    assert _codes(opening) == [("state.unavailable", "info")]
    assert path.exists()


def test_a_write_held_database_is_unavailable(project: Path, opened: list[StateOpening]) -> None:
    """In WAL mode readers pass a writer, so the open's own write finds the lock."""
    path = ProjectLayout(project).state_database
    _database(_open(opened, project)).close()
    writer = sqlite3.connect(path, isolation_level=None)
    writer.execute("BEGIN IMMEDIATE")
    try:
        opening = _open(opened, project)
    finally:
        writer.close()
    _refusal(opening, StateUnavailableReason.locked)


@pytest.mark.skipif(os.geteuid() == 0, reason="root writes a read-only file")
def test_a_read_only_database_is_unavailable_and_kept(project: Path, opened: list[StateOpening]) -> None:
    """R11: a read-only file isn't reset: it gives StateUnavailable with its reason."""
    path = ProjectLayout(project).state_database
    _database(_open(opened, project)).close()
    before = path.read_bytes()
    path.chmod(0o400)
    try:
        opening = _open(opened, project)
    finally:
        path.chmod(0o600)
    _refusal(opening, StateUnavailableReason.read_only)
    assert _codes(opening) == [("state.unavailable", "info")]
    assert path.read_bytes() == before


@pytest.mark.skipif(os.geteuid() == 0, reason="root writes a read-only folder")
def test_a_read_only_machine_folder_is_unavailable(project: Path, opened: list[StateOpening]) -> None:
    machine = ProjectLayout(project).machine
    machine.mkdir(mode=0o500)
    try:
        opening = _open(opened, project)
    finally:
        machine.chmod(0o700)
    _refusal(opening, StateUnavailableReason.read_only)
    assert not (machine / "state.sqlite").exists()


# The state directory (FR-042).


def test_two_projects_share_a_state_directory(tmp_path: Path, opened: list[StateOpening]) -> None:
    """Two 32-hex subfolders, each with its project file; no database inside either project."""
    state_dir = tmp_path / "state"
    roots = [tmp_path / "one", tmp_path / "two"]
    for root in roots:
        root.mkdir()
        database = _database(_open(opened, root, state_dir))
        assert database.path == ProjectLayout(root.resolve()).moved_state_database(state_dir)
        assert database.connection.execute("PRAGMA journal_mode").fetchone() == ("wal",)
    subfolders = sorted(state_dir.iterdir())
    assert len(subfolders) == 2 and all(len(sub.name) == 32 and int(sub.name, 16) >= 0 for sub in subfolders)
    recorded = sorted((sub / "project").read_text() for sub in subfolders)
    assert recorded == sorted(f"{root.resolve()}\n" for root in roots)
    for root in roots:
        assert not (root / ".benchhand").exists()


def test_a_state_subfolder_and_its_files_are_private(project: Path, opened: list[StateOpening]) -> None:
    """FR-065: the subfolder 0700, its project file and the database 0600, made so at their create."""
    state_dir = project.parent / "state"
    database = _database(_open(opened, project, state_dir))
    layout = ProjectLayout(project.resolve())
    assert stat.S_IMODE(layout.state_subfolder(state_dir).stat().st_mode) == 0o700
    assert stat.S_IMODE(layout.state_project_file(state_dir).stat().st_mode) == 0o600
    assert stat.S_IMODE(database.path.stat().st_mode) == 0o600


def _foreign(project: Path) -> tuple[Path, Path, bytes]:
    state_dir = project.parent / "state"
    layout = ProjectLayout(project.resolve())
    layout.state_subfolder(state_dir).mkdir(parents=True)
    elsewhere = f"{project.parent.resolve()}/someone-else\n"
    layout.state_project_file(state_dir).write_text(elsewhere)
    database = layout.moved_state_database(state_dir)
    _unknown_version(database)
    return state_dir, database, database.read_bytes()


def test_a_foreign_subfolder_is_left_unread(
    project: Path, opened: list[StateOpening], connects: list[str]
) -> None:
    """FR-042: a subfolder whose project file names another path is never opened, and is reported."""
    state_dir, database, before = _foreign(project)
    connects.clear()
    opening = _open(opened, project, state_dir)
    _refusal(opening, StateUnavailableReason.foreign_project)
    assert _codes(opening) == [("state.foreign_project", "info")]
    assert connects == []
    assert database.read_bytes() == before
    assert sorted(path.name for path in database.parent.iterdir()) == ["project", "state.sqlite"]


def test_a_foreign_finding_quotes_no_host_path(project: Path, opened: list[StateOpening]) -> None:
    """FR-065: neither the state directory's absolute path nor the recorded project path is in the finding."""
    state_dir, _, _ = _foreign(project)
    (finding,) = _open(opened, project, state_dir).findings
    text = finding.model_dump_json()
    for host_path in (
        str(state_dir),
        str(state_dir.resolve()),
        str(project.parent.resolve()),
        "someone-else",
    ):
        assert host_path not in text
    assert finding.path is None
    assert ProjectLayout(project.resolve()).state_subfolder(state_dir).name in finding.message


def test_an_empty_project_file_is_a_create_that_stopped(project: Path, opened: list[StateOpening]) -> None:
    state_dir = project.parent / "state"
    layout = ProjectLayout(project.resolve())
    layout.state_subfolder(state_dir).mkdir(parents=True)
    layout.state_project_file(state_dir).write_bytes(b"")
    _database(_open(opened, project, state_dir))
    assert layout.state_project_file(state_dir).read_text() == f"{project.resolve()}\n"


# FR-063's boundary.


def _target(tmp_path: Path) -> tuple[Path, bytes]:
    target = tmp_path / "target"
    target.write_bytes(b"the link's target")
    return target, target.read_bytes()


def _link_machine(project: Path, tmp_path: Path) -> Path:
    outside = tmp_path / "outside"
    outside.mkdir()
    (project / ".benchhand").symlink_to(outside)
    return outside


def test_a_linked_machine_folder_is_refused_before_any_open(
    project: Path, tmp_path: Path, opened: list[StateOpening], connects: list[str]
) -> None:
    outside = _link_machine(project, tmp_path)
    opening = _open(opened, project)
    _refusal(opening, StateUnavailableReason.path_refused)
    assert _codes(opening) == [("storage.path_refused", "error")]
    assert opening.findings[0].path == ".benchhand"
    assert connects == [] and list(outside.iterdir()) == []


def test_a_linked_database_is_refused_and_its_target_kept(
    project: Path, tmp_path: Path, opened: list[StateOpening], connects: list[str]
) -> None:
    """An existing name fails the O_EXCL create, and the no-follow check refuses the link."""
    target, before = _target(tmp_path)
    (project / ".benchhand").mkdir()
    (project / ".benchhand" / "state.sqlite").symlink_to(target)
    opening = _open(opened, project)
    _refusal(opening, StateUnavailableReason.path_refused)
    assert opening.findings[0].path == ".benchhand/state.sqlite"
    assert connects == [] and target.read_bytes() == before


def test_a_database_that_is_not_a_regular_file_is_refused(
    project: Path, opened: list[StateOpening], connects: list[str]
) -> None:
    (project / ".benchhand" / "state.sqlite").mkdir(parents=True)
    _refusal(_open(opened, project), StateUnavailableReason.path_refused)
    assert connects == []


@pytest.mark.parametrize("which", ["subfolder", "project"])
def test_a_linked_state_subfolder_or_project_file_is_refused(
    project: Path, tmp_path: Path, opened: list[StateOpening], connects: list[str], which: str
) -> None:
    state_dir = tmp_path / "state"
    layout = ProjectLayout(project.resolve())
    target, before = _target(tmp_path)
    if which == "subfolder":
        state_dir.mkdir()
        elsewhere = tmp_path / "elsewhere"
        elsewhere.mkdir()
        layout.state_subfolder(state_dir).symlink_to(elsewhere)
    else:
        layout.state_subfolder(state_dir).mkdir(parents=True)
        layout.state_project_file(state_dir).symlink_to(target)
    opening = _open(opened, project, state_dir)
    _refusal(opening, StateUnavailableReason.path_refused)
    assert _codes(opening) == [("storage.path_refused", "error")]
    assert connects == [] and target.read_bytes() == before
    assert str(tmp_path) not in opening.findings[0].model_dump_json()


@pytest.mark.parametrize("sidecar", _SIDECARS)
def test_a_linked_sidecar_is_state_unsafe(
    project: Path, tmp_path: Path, opened: list[StateOpening], connects: list[str], sidecar: str
) -> None:
    """FR-063: each sidecar is checked no-follow by the folder handle; the database isn't opened."""
    target, before = _target(tmp_path)
    (project / ".benchhand").mkdir()
    (project / ".benchhand" / sidecar).symlink_to(target)
    opening = _open(opened, project)
    _refusal(opening, StateUnavailableReason.state_unsafe)
    assert _codes(opening) == [("storage.state_unsafe", "error")]
    assert opening.findings[0].path == f".benchhand/{sidecar}"
    assert connects == [] and target.read_bytes() == before


def test_a_fifo_sidecar_is_state_unsafe(
    project: Path, opened: list[StateOpening], connects: list[str]
) -> None:
    (project / ".benchhand").mkdir()
    os.mkfifo(project / ".benchhand" / "state.sqlite-wal")
    opening = _open(opened, project)
    _refusal(opening, StateUnavailableReason.state_unsafe)
    assert connects == []


def test_regular_sidecars_pass(project: Path, opened: list[StateOpening]) -> None:
    _database(_open(opened, project)).close()
    machine = ProjectLayout(project).machine
    for sidecar in _SIDECARS:
        (machine / sidecar).touch()
    assert _open(opened, project).findings == ()


def test_a_database_swapped_between_check_and_open_is_refused_and_closed(
    project: Path, monkeypatch: pytest.MonkeyPatch, opened: list[StateOpening]
) -> None:
    """FR-063: the second stat finds another inode, so the open is refused and the connection closed."""
    path = ProjectLayout(project).state_database
    _database(_open(opened, project)).close()
    connections: list[sqlite3.Connection] = []
    real = sqlite3.connect

    def swapping(database: str, *args: object, **kwargs: object) -> sqlite3.Connection:
        other = path.with_name("other")
        other.write_bytes(path.read_bytes())
        other.replace(path)
        connections.append(real(database, *args, **kwargs))  # type: ignore[arg-type]
        return connections[-1]

    monkeypatch.setattr(state.sqlite3, "connect", swapping)
    opening = _open(opened, project)
    _refusal(opening, StateUnavailableReason.path_refused)
    assert _codes(opening) == [("storage.path_refused", "error")]
    with pytest.raises(sqlite3.ProgrammingError):
        connections[0].execute("SELECT 1")


def test_a_machine_folder_swapped_between_check_and_open_is_refused(
    project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, opened: list[StateOpening]
) -> None:
    """The folder's own device and inode are checked again by path after the open."""
    machine = ProjectLayout(project).machine
    _database(_open(opened, project)).close()
    real = sqlite3.connect

    def swapping(database: str, *args: object, **kwargs: object) -> sqlite3.Connection:
        machine.rename(tmp_path / "moved")
        (tmp_path / "copy").mkdir()
        (tmp_path / "copy" / "state.sqlite").write_bytes((tmp_path / "moved" / "state.sqlite").read_bytes())
        (tmp_path / "copy").rename(machine)
        return real(database, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(state.sqlite3, "connect", swapping)
    _refusal(_open(opened, project), StateUnavailableReason.path_refused)
