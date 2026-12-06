# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The state database on real SQLite: location, WAL, the reset rule, the unavailable state, the table registry
and FR-063's boundary (spec 003, FR-039 to FR-043, FR-063; quickstart.md scenario 7)."""

from __future__ import annotations

import errno
import fcntl
import os
import shutil
import sqlite3
import stat
import subprocess
import threading
from collections.abc import Callable, Iterator
from pathlib import Path

import platformdirs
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


@pytest.fixture(autouse=True)
def private_umask() -> Iterator[None]:
    """Files and folders a test plants stand in for the ones benchhand made, 0600 and 0700: under b1 a state file
    open to group or others is refused, never narrowed, so a test that wants one sets its mode itself."""
    before = os.umask(0o077)
    try:
        yield
    finally:
        os.umask(before)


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
    limits: state.StateLimits | None = None,
) -> StateOpening:
    limits = limits or state.StateLimits(busy_timeout_s=0.2)
    opening = (registry or storage_registry()).open(ProjectLayout(root), state_dir, limits)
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


def _bad_freelist(path: Path) -> None:
    """A header freelist count that the pages don't match: quick_check reports rows rather than raising."""
    connection = sqlite3.connect(path)
    connection.execute("CREATE TABLE filler (x)")
    connection.executemany("INSERT INTO filler VALUES (?)", [("x" * 500,) for _ in range(400)])
    connection.execute(f"PRAGMA user_version = {storage_registry().schema_version}")
    connection.commit()
    connection.close()
    data = bytearray(path.read_bytes())
    data[36:40] = (5).to_bytes(4, "big")  # the header's total freelist pages
    path.write_bytes(bytes(data))


@pytest.mark.parametrize(
    "damage",
    [_torn, _unknown_version, _corrupt_pages, _bad_freelist],
    ids=["torn", "version", "pages", "freelist"],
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


@pytest.fixture
def narrow_umask(project: Path) -> Iterator[None]:
    """A umask that strips every group and other bit.

    It follows `project`, so the project folder is made before it applies."""
    previous = os.umask(0o077)
    yield
    os.umask(previous)


def _mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def test_a_umask_that_takes_an_owner_bit_still_makes_each_state_folder_exactly_0700(
    project: Path, opened: list[StateOpening]
) -> None:
    """FR-065 (lead ruling B, round 8): under a umask of 277 each state folder made is 0500 until its exact mode is set
    through its handle, so the open works and each folder is exactly 0700; the umask is left as the test set it."""
    outer = project.parent / "outer"
    previous = os.umask(0o277)
    try:
        _database(_open(opened, project, outer / "state"))
    finally:
        left = os.umask(previous)
    assert left == 0o277
    assert _mode(outer) == 0o700
    assert _mode(outer / "state") == 0o700
    assert _mode(ProjectLayout(project.resolve()).state_subfolder(outer / "state")) == 0o700


@pytest.mark.skipif(os.geteuid() == 0, reason="root opens a 0000 folder")
def test_a_umask_that_leaves_a_state_folder_unopenable_is_refused_and_the_folder_left(
    project: Path, opened: list[StateOpening]
) -> None:
    """Under a umask of 700 the first state folder made is 0000 and can't be opened, so its mode can't be set
    through a handle: the open is refused with the path refusal, and the folder is left, never removed."""
    outer = project.parent / "outer"
    previous = os.umask(0o700)
    try:
        opening = _open(opened, project, outer / "state")
    finally:
        os.umask(previous)
    try:
        _refusal(opening, StateUnavailableReason.path_refused)
        assert _codes(opening) == [("storage.path_refused", "error")]
        assert outer.is_dir()
    finally:
        outer.chmod(0o700)
    assert os.listdir(outer) == []


@pytest.mark.skipif(os.geteuid() == 0, reason="root opens a 0000 folder")
def test_a_retry_over_a_state_folder_a_refused_creation_left_is_refused_and_removing_it_recovers(
    project: Path, opened: list[StateOpening]
) -> None:
    """Round 8, medium (durability, `paths.py:1120`): the 0000 state folder a umask of 700 left is kept, so a retry
    under a usable umask can't look below it. The retry is the path refusal, never a raised `PermissionError` or an
    unavailable database; once that empty folder is removed, the next retry opens the database."""
    outer = project.parent / "outer"
    previous = os.umask(0o700)
    try:
        _open(opened, project, outer / "state")
    finally:
        os.umask(previous)
    try:
        retried = _open(opened, project, outer / "state")
        _refusal(retried, StateUnavailableReason.path_refused)
        assert _codes(retried) == [("storage.path_refused", "error")]
        outer.rmdir()  # the recovery the finding gives: the empty folder left is removed
    finally:
        if outer.exists():
            outer.chmod(0o700)
    _database(_open(opened, project, outer / "state"))
    assert _mode(outer) == 0o700


@pytest.mark.usefixtures("narrow_umask")
def test_the_state_directory_and_its_marker_are_exact_under_a_narrow_umask(
    project: Path, opened: list[StateOpening]
) -> None:
    """FR-065: each folder the open creates is 0700 and the project file 0600, whatever the umask."""
    state_dir = project.parent / "outer" / "state"
    database = _database(_open(opened, project, state_dir))
    layout = ProjectLayout(project.resolve())
    assert _mode(state_dir.parent) == 0o700
    assert _mode(state_dir) == 0o700
    assert _mode(layout.state_subfolder(state_dir)) == 0o700
    assert _mode(layout.state_project_file(state_dir)) == 0o600
    assert _mode(database.path) == 0o600


@pytest.mark.usefixtures("narrow_umask")
def test_a_state_directory_that_exists_keeps_its_mode(project: Path, opened: list[StateOpening]) -> None:
    state_dir = project.parent / "state"
    state_dir.mkdir()
    state_dir.chmod(0o755)
    _database(_open(opened, project, state_dir))
    assert _mode(state_dir) == 0o755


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


# The review of PR #42: identity after the open, hard links, the reset's evidence, ownership and budgets.


def _on_wal(monkeypatch: pytest.MonkeyPatch, hook: Callable[[], None]) -> None:
    """Run `hook` as the open's first statement on the file, after FR-063's second check has passed."""
    real = sqlite3.connect

    class Hooked(sqlite3.Connection):
        def execute(self, sql: str, *args: object) -> sqlite3.Cursor:  # type: ignore[override]
            if sql.startswith("PRAGMA journal_mode=WAL"):
                hook()
            return super().execute(sql, *args)  # type: ignore[arg-type]

    def hooked(database: str, *args: object, **kwargs: object) -> sqlite3.Connection:
        return real(database, *args, factory=Hooked, **kwargs)  # type: ignore[arg-type, misc]

    monkeypatch.setattr(state.sqlite3, "connect", hooked)


def test_a_database_swapped_for_a_link_to_itself_is_refused(
    project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, opened: list[StateOpening]
) -> None:
    """The second check follows no link: a link to the same inode is another entry, so it's refused."""
    path = ProjectLayout(project).state_database
    _database(_open(opened, project)).close()
    before = path.read_bytes()
    moved = tmp_path / "moved.sqlite"
    real = sqlite3.connect

    def swapping(database: str, *args: object, **kwargs: object) -> sqlite3.Connection:
        path.rename(moved)
        path.symlink_to(moved)
        return real(database, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(state.sqlite3, "connect", swapping)
    _refusal(_open(opened, project), StateUnavailableReason.path_refused)
    assert moved.read_bytes() == before


def _hard_link(project: Path, tmp_path: Path, name: str) -> tuple[Path, bytes]:
    outside = tmp_path / "outside"
    outside.write_bytes(b"another file's bytes")
    os.link(outside, ProjectLayout(project).machine / name)
    return outside, outside.read_bytes()


@pytest.mark.parametrize("name", ["state.sqlite", *_SIDECARS])
def test_a_hard_linked_database_or_sidecar_is_state_unsafe(
    project: Path, tmp_path: Path, opened: list[StateOpening], connects: list[str], name: str
) -> None:
    """An inode shared with another path is refused before SQLite opens anything; the other file is kept."""
    (project / ".benchhand").mkdir()
    outside, before = _hard_link(project, tmp_path, name)
    opening = _open(opened, project)
    _refusal(opening, StateUnavailableReason.state_unsafe)
    assert _codes(opening) == [("storage.state_unsafe", "error")]
    assert opening.findings[0].path == f".benchhand/{name}"
    assert connects == [] and outside.read_bytes() == before


def test_a_hard_linked_project_marker_is_state_unsafe(
    project: Path, tmp_path: Path, opened: list[StateOpening], connects: list[str]
) -> None:
    """An empty marker that is a hard link isn't written through, so the other file keeps its bytes."""
    state_dir = tmp_path / "state"
    layout = ProjectLayout(project.resolve())
    layout.state_subfolder(state_dir).mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.write_bytes(b"")
    os.link(outside, layout.state_project_file(state_dir))
    opening = _open(opened, project, state_dir)
    _refusal(opening, StateUnavailableReason.state_unsafe)
    assert connects == [] and outside.read_bytes() == b""


def test_a_create_that_meets_an_inserted_file_checks_it(
    project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, opened: list[StateOpening]
) -> None:
    """O_EXCL: a file put under the name at the create is never taken as the one the create made."""
    (project / ".benchhand").mkdir()
    outside = tmp_path / "outside"
    outside.write_bytes(b"another file's bytes")
    real_open = os.open
    excl: list[int] = []

    def inserting(path: str, flags: int, *args: object, **kwargs: object) -> int:
        if path == "state.sqlite" and flags & os.O_EXCL:
            excl.append(flags)
            os.link(outside, ProjectLayout(project).state_database)
        return real_open(path, flags, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(state.os, "open", inserting)
    opening = _open(opened, project)
    monkeypatch.undo()
    assert excl, "the database wasn't created with O_EXCL"
    _refusal(opening, StateUnavailableReason.state_unsafe)
    assert outside.read_bytes() == b"another file's bytes"


def test_a_reset_deletes_nothing_it_did_not_inspect(
    project: Path, monkeypatch: pytest.MonkeyPatch, opened: list[StateOpening]
) -> None:
    """Another opener's fresh file under the name after this one inspected a torn file: refused, kept."""
    path = ProjectLayout(project).state_database
    path.parent.mkdir()
    _torn(path)
    fresh = path.with_name("fresh")

    def replace_with_fresh() -> None:
        fresh.write_bytes(b"another opener's fresh database")
        fresh.replace(path)

    _on_wal(monkeypatch, replace_with_fresh)
    opening = _open(opened, project)
    _refusal(opening, StateUnavailableReason.path_refused)
    assert path.read_bytes() == b"another opener's fresh database"


@pytest.mark.skipif(os.geteuid() == 0, reason="root opens an unreadable file")
def test_a_file_this_user_cant_open_is_unavailable_and_kept(
    project: Path, opened: list[StateOpening]
) -> None:
    """No reset without write access proved through the handle, even for a torn file in a writable folder."""
    path = ProjectLayout(project).state_database
    path.parent.mkdir()
    _torn(path)
    path.chmod(0o000)
    try:
        opening = _open(opened, project)
    finally:
        path.chmod(0o600)
    _refusal(opening, StateUnavailableReason.read_only)
    assert _codes(opening) == [("state.unavailable", "info")]
    assert path.read_bytes() == b"not a database, torn mid-write " * 64


_SQLITE_CANTOPEN, _SQLITE_IOERR, _SQLITE_IOERR_READ, _SQLITE_IOERR_CORRUPTFS = 14, 10, 266, 8458
_SQLITE_PERM, _SQLITE_READONLY, _SQLITE_READONLY_DBMOVED = 3, 8, 1032


@pytest.mark.parametrize(
    ("code", "reason"),
    [
        (_SQLITE_CANTOPEN, StateUnavailableReason.io_error),
        (_SQLITE_IOERR, StateUnavailableReason.io_error),
        (_SQLITE_IOERR_READ, StateUnavailableReason.io_error),
        (_SQLITE_IOERR_CORRUPTFS, StateUnavailableReason.io_error),
        (_SQLITE_PERM, StateUnavailableReason.read_only),
        (_SQLITE_READONLY, StateUnavailableReason.read_only),
        (_SQLITE_READONLY_DBMOVED, StateUnavailableReason.read_only),
    ],
    ids=["cantopen", "ioerr", "ioerr_read", "ioerr_corruptfs", "perm", "readonly", "readonly_dbmoved"],
)
def test_an_error_that_is_no_evidence_of_damage_never_resets(
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    opened: list[StateOpening],
    code: int,
    reason: StateUnavailableReason,
) -> None:
    """FR-041's reset needs SQLITE_CORRUPT or SQLITE_NOTADB; these extended codes leave the file as it was."""
    path = ProjectLayout(project).state_database
    _database(_open(opened, project)).close()
    before = (path.stat().st_ino, path.read_bytes())

    def failing() -> None:
        error = sqlite3.OperationalError("injected")
        error.sqlite_errorcode = code  # type: ignore[attr-defined]
        raise error

    _on_wal(monkeypatch, failing)
    opening = _open(opened, project)
    _refusal(opening, reason)
    assert _codes(opening) == [("state.unavailable", "info")]
    assert (path.stat().st_ino, path.read_bytes()) == before


def test_a_slow_integrity_check_is_unavailable_not_reset(project: Path, opened: list[StateOpening]) -> None:
    """quick_check_s is the check's deadline; past it the file and its rows are kept."""
    database = _database(_open(opened, project))
    rows = [(f"{index:064x}", f"design/part-{index}.step") for index in range(2000)]
    database.connection.executemany("INSERT INTO object_uses VALUES (?, ?)", rows)
    database.close()
    opening = _open(opened, project, limits=state.StateLimits(busy_timeout_s=0.2, quick_check_s=0.0))
    _refusal(opening, StateUnavailableReason.check_timeout)
    assert _codes(opening) == [("state.unavailable", "info")]
    kept = _database(_open(opened, project))
    assert kept.connection.execute("SELECT count(*) FROM object_uses").fetchone() == (2000,)


@pytest.mark.parametrize("held", [("state.sqlite",), ("state.sqlite-wal",), ("project", "state.sqlite")])
def test_an_unclaimed_subfolder_with_state_is_never_adopted(
    project: Path, opened: list[StateOpening], connects: list[str], held: tuple[str, ...]
) -> None:
    """FR-042: a subfolder with no project path recorded, absent or empty, that holds state is left unread."""
    state_dir = project.parent / "state"
    subfolder = ProjectLayout(project.resolve()).state_subfolder(state_dir)
    subfolder.mkdir(parents=True)
    for name in held:
        (subfolder / name).write_bytes(b"" if name == "project" else b"someone's state")
    before = {entry.name: entry.read_bytes() for entry in subfolder.iterdir()}
    opening = _open(opened, project, state_dir)
    _refusal(opening, StateUnavailableReason.foreign_project)
    assert _codes(opening) == [("state.foreign_project", "info")]
    assert connects == []
    assert {entry.name: entry.read_bytes() for entry in subfolder.iterdir()} == before


@pytest.mark.parametrize("which", ["subfolder", "marker", "database", "wal"])
def test_a_state_entry_open_to_others_is_refused_every_run_and_never_narrowed(
    project: Path, opened: list[StateOpening], connects: list[str], which: str
) -> None:
    """T-C3, T-C3f (b1): a state subfolder, marker, database or sidecar of this user that group or others may use
    is refused before SQLite, on this open and the next, its mode never narrowed; the finding names the machine
    fix. Removing the state folder rebuilds it."""
    state_dir = project.parent / "state"
    database = _database(_open(opened, project, state_dir))
    database.close()
    layout = ProjectLayout(project.resolve())
    subfolder, marker = layout.state_subfolder(state_dir), layout.state_project_file(state_dir)
    wal = database.path.with_name("state.sqlite-wal")
    wal.touch()
    entry, mode = {
        "subfolder": (subfolder, 0o755),
        "marker": (marker, 0o644),
        "database": (database.path, 0o644),
        "wal": (wal, 0o666),
    }[which]
    entry.chmod(mode)
    connects.clear()
    opening = _open(opened, project, state_dir)
    for _run in range(2):
        _refusal(opening, StateUnavailableReason.state_unsafe)
        assert stat.S_IMODE(entry.stat().st_mode) == mode
        opening = _open(opened, project, state_dir)
    assert connects == []
    fix = f"Remove the benchhand state folder (state subfolder {subfolder.name}); benchhand rebuilds it."
    assert opening.findings[-1].message.endswith(fix)
    assert str(project.parent) not in opening.findings[-1].model_dump_json()


def test_in_project_the_fix_lists_only_the_offending_files_that_exist(
    project: Path, opened: list[StateOpening], connects: list[str]
) -> None:
    """T-b1b and the delta check's change 3: a group-writable WAL next to a healthy database lists only the WAL;
    with the database at 0660 too, exactly `state.sqlite, state.sqlite-wal`, never an absent name and never the
    whole `.benchhand/`."""
    path = _database(_open(opened, project)).path
    wal = path.with_name("state.sqlite-wal")
    wal.write_bytes(b"")
    wal.chmod(0o660)
    (project / ".benchhand" / "flow").mkdir()
    (project / ".benchhand" / "flow" / "unrelated").write_bytes(b"")
    connects.clear()
    listed = "Remove these files from .benchhand/: {}. benchhand rebuilds them; keep the rest of .benchhand/."
    opening = _open(opened, project)
    _refusal(opening, StateUnavailableReason.state_unsafe)
    assert opening.findings[-1].message.endswith(listed.format("state.sqlite-wal"))
    path.chmod(0o660)
    opening = _open(opened, project)
    _refusal(opening, StateUnavailableReason.state_unsafe)
    assert opening.findings[-1].message.endswith(listed.format("state.sqlite, state.sqlite-wal"))
    assert connects == []


def test_in_project_the_folder_fix_names_the_folder_and_every_file_is_still_checked(
    project: Path, opened: list[StateOpening], connects: list[str]
) -> None:
    """T-Q15: `.benchhand/` at 0775 refuses before SQLite (the ancestry walk refuses a group-writable storage
    folder first); at 0755 it opens with 0600 sidecars; fixing the folder never lets an unsafe file through."""
    path = _database(_open(opened, project)).path
    folder = project / ".benchhand"
    folder.chmod(0o775)
    connects.clear()
    opening = _open(opened, project)
    assert isinstance(opening.state, StateUnavailable)
    assert connects == []
    folder.chmod(0o755)
    _database(_open(opened, project)).close()
    for sidecar in ("-wal", "-shm"):
        assert stat.S_IMODE(path.with_name(f"state.sqlite{sidecar}").stat().st_mode) == 0o600
    shm = path.with_name("state.sqlite-shm")
    shm.chmod(0o620)
    connects.clear()
    _refusal(_open(opened, project), StateUnavailableReason.state_unsafe)
    assert connects == []


class _AncestryPasses:
    """`storage.ancestry` as `state.py` sees it, with the chain check passing: the seam that puts the case past the
    ancestry walk, so `.benchhand/`'s own check is what refuses (ruling 4)."""

    def __init__(self, real: object) -> None:
        self._real = real

    def __getattr__(self, name: str) -> object:
        return getattr(self._real, name)

    @staticmethod
    def check(chain: object) -> None:
        del chain


def test_in_project_the_folder_only_refusal_gives_the_folder_fix_by_value(
    project: Path, opened: list[StateOpening], connects: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ruling 4: past the ancestry walk, a 0775 `.benchhand/` with only safe files refuses with the in-project
    folder fix, by value, before SQLite; a retry once the folder is fixed opens."""
    _database(_open(opened, project)).close()
    folder = project / ".benchhand"
    folder.chmod(0o775)
    monkeypatch.setattr(state, "ancestry", _AncestryPasses(state.ancestry))
    connects.clear()
    opening = _open(opened, project)
    _refusal(opening, StateUnavailableReason.state_unsafe)
    assert opening.findings[-1].message.endswith(
        "Remove group and other write access, and any access-control entry that grants write, from .benchhand/."
    )
    assert "Remove these files" not in opening.findings[-1].message
    assert connects == []
    monkeypatch.undo()
    folder.chmod(0o755)
    _database(_open(opened, project)).close()


def test_in_project_an_acl_write_grant_on_the_folder_refuses_past_the_ancestry_walk(
    project: Path, opened: list[StateOpening], connects: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """ML74: past the ancestry walk, an ACL write grant on `.benchhand/` (the mask hides it, so the mode stays
    0755) refuses with the in-project folder fix before SQLite."""
    _database(_open(opened, project)).close()
    folder = project / ".benchhand"
    if shutil.which("setfacl") is None:
        pytest.skip("setfacl is not installed")
    done = subprocess.run(
        ["setfacl", "-m", "u:nobody:rwx,m::r-x", str(folder)], capture_output=True, check=False
    )
    if done.returncode != 0:
        pytest.skip("ACLs are off on this file system")
    assert stat.S_IMODE(folder.stat().st_mode) & 0o022 == 0
    monkeypatch.setattr(state, "ancestry", _AncestryPasses(state.ancestry))
    connects.clear()
    opening = _open(opened, project)
    _refusal(opening, StateUnavailableReason.state_unsafe)
    assert opening.findings[-1].message.endswith(
        "Remove group and other write access, and any access-control entry that grants write, from .benchhand/."
    )
    assert connects == []


def test_state_another_user_owns_is_state_unsafe(
    project: Path, monkeypatch: pytest.MonkeyPatch, opened: list[StateOpening], connects: list[str]
) -> None:
    """A database folder or file not owned by this user is refused before any open: with every folder this user
    owns shown as another user's, the choke point refuses first (FR-063; ADR-0025)."""
    _database(_open(opened, project)).close()
    connects.clear()
    owner = os.geteuid()
    monkeypatch.setattr(state.os, "geteuid", lambda: owner + 1)
    opening = _open(opened, project)
    monkeypatch.undo()
    _refusal(opening, StateUnavailableReason.path_refused)
    assert _codes(opening) == [("storage.ancestry_unprotected", "error")]
    assert connects == []


@pytest.mark.parametrize("through_link", [False, True], ids=["direct", "link"])
def test_a_state_directory_inside_the_project_is_refused(
    project: Path, tmp_path: Path, opened: list[StateOpening], connects: list[str], through_link: bool
) -> None:
    """FR-042: with the override set no database is written inside the project, however the path reaches it."""
    state_dir = project / "nested" / "state"
    if through_link:
        (tmp_path / "alias").symlink_to(project)
        state_dir = tmp_path / "alias" / "nested" / "state"
    opening = _open(opened, project, state_dir)
    _refusal(opening, StateUnavailableReason.inside_project)
    assert _codes(opening) == [("storage.path_refused", "error")]
    assert connects == [] and sorted(project.iterdir()) == []
    assert str(tmp_path) not in opening.findings[0].model_dump_json()


def test_a_state_directory_that_cant_be_resolved_names_no_host_path(
    project: Path, tmp_path: Path, opened: list[StateOpening]
) -> None:
    """FR-065: a link loop's resolution error, which names host paths, becomes a finding without them."""
    loop = tmp_path / "loop"
    loop.symlink_to(loop)
    opening = _open(opened, project, loop / "state")
    _refusal(opening, StateUnavailableReason.path_refused)
    text = opening.findings[0].model_dump_json()
    assert str(tmp_path.resolve()) not in text and str(tmp_path) not in text


def test_a_marker_swapped_for_a_hard_link_at_its_open_is_not_written_through(
    project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, opened: list[StateOpening]
) -> None:
    """The opened marker's handle is checked again, so a hard link put there after the first check is refused."""
    state_dir = tmp_path / "state"
    layout = ProjectLayout(project.resolve())
    layout.state_subfolder(state_dir).mkdir(parents=True)
    marker = layout.state_project_file(state_dir)
    marker.write_bytes(b"")
    marker.chmod(0o600)
    outside = tmp_path / "outside"
    outside.write_bytes(b"")
    outside.chmod(0o600)
    real_open = os.open

    def swapping(path: str, flags: int, *args: object, **kwargs: object) -> int:
        if path == "project" and not outside.stat().st_nlink > 1:
            marker.unlink()
            os.link(outside, marker)
        return real_open(path, flags, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(state.os, "open", swapping)
    opening = _open(opened, project, state_dir)
    monkeypatch.undo()
    _refusal(opening, StateUnavailableReason.state_unsafe)
    assert outside.read_bytes() == b""


@pytest.mark.parametrize("name", ["state.sqlite", "state.sqlite-wal"])
def test_a_state_file_another_user_owns_is_state_unsafe(
    project: Path, monkeypatch: pytest.MonkeyPatch, opened: list[StateOpening], connects: list[str], name: str
) -> None:
    """Only the file is another user's, as fstatat reports it; the folder is this user's."""
    _database(_open(opened, project)).close()
    (ProjectLayout(project).machine / "state.sqlite-wal").touch()
    connects.clear()
    real_stat = os.stat

    def foreign(path: str, *args: object, **kwargs: object) -> os.stat_result:
        found = real_stat(path, *args, **kwargs)  # type: ignore[arg-type]
        if path != name:
            return found
        fields = list(found)
        fields[4] = found.st_uid + 1  # st_uid
        return os.stat_result(fields)

    monkeypatch.setattr(state.os, "stat", foreign)
    opening = _open(opened, project)
    monkeypatch.undo()
    _refusal(opening, StateUnavailableReason.state_unsafe)
    assert opening.findings[0].path == f".benchhand/{name}"
    assert connects == []


@pytest.mark.parametrize(
    "name", ["state.sqlite", "state.sqlite-wal", "state.sqlite-shm", "state.sqlite-journal", "project"]
)
def test_a_state_file_another_user_owns_is_refused_never_narrowed_and_settles_once_fixed(
    project: Path, monkeypatch: pytest.MonkeyPatch, opened: list[StateOpening], connects: list[str], name: str
) -> None:
    """FR-065: an existing state file another user owns, open to group and other writes, is refused before any
    read, narrowing or unlink: its bytes and its mode stay as they were. Once it is this user's it is still refused
    while open to group and others (C3: never narrowed); the user's own fix settles it."""
    state_dir = project.parent / "state"
    _database(_open(opened, project, state_dir)).close()
    subfolder = ProjectLayout(project.resolve()).state_subfolder(state_dir)
    target = subfolder / name
    target.touch()
    target.chmod(0o666)
    before = {entry.name: (entry.read_bytes(), _mode(entry)) for entry in subfolder.iterdir()}
    connects.clear()
    real_stat = os.stat

    def foreign(path: str, *args: object, **kwargs: object) -> os.stat_result:
        found = real_stat(path, *args, **kwargs)  # type: ignore[arg-type]
        if path != name:
            return found
        fields = list(found)
        fields[4] = found.st_uid + 1  # st_uid
        return os.stat_result(fields)

    monkeypatch.setattr(state.os, "stat", foreign)
    opening = _open(opened, project, state_dir)
    monkeypatch.undo()
    _refusal(opening, StateUnavailableReason.state_unsafe)
    assert connects == []
    assert {entry.name: (entry.read_bytes(), _mode(entry)) for entry in subfolder.iterdir()} == before
    _refusal(_open(opened, project, state_dir), StateUnavailableReason.state_unsafe)
    assert _mode(target) == 0o666
    target.chmod(0o600)  # the user's fix
    _database(_open(opened, project, state_dir))
    assert _mode(target) == 0o600


def test_a_machine_folder_swapped_for_a_link_to_itself_is_refused(
    project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, opened: list[StateOpening]
) -> None:
    """The folder is looked up again without following a link: the same folder behind a link is refused."""
    machine = ProjectLayout(project).machine
    _database(_open(opened, project)).close()
    real = sqlite3.connect

    def swapping(database: str, *args: object, **kwargs: object) -> sqlite3.Connection:
        machine.rename(tmp_path / "moved")
        machine.symlink_to(tmp_path / "moved")
        return real(database, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(state.sqlite3, "connect", swapping)
    _refusal(_open(opened, project), StateUnavailableReason.path_refused)


def test_an_unknown_version_is_reset_without_a_full_scan(project: Path, opened: list[StateOpening]) -> None:
    """The version is read before quick_check, so a deadline that a scan would miss still resets the file."""
    path = ProjectLayout(project).state_database
    path.parent.mkdir()
    connection = sqlite3.connect(path)
    connection.execute("CREATE TABLE leftover (x)")
    connection.executemany("INSERT INTO leftover VALUES (?)", [("x" * 200,) for _ in range(2000)])
    connection.execute("PRAGMA user_version = 7")
    connection.commit()
    connection.close()
    opening = _open(opened, project, limits=state.StateLimits(busy_timeout_s=0.2, quick_check_s=0.0))
    assert _codes(opening)[0] == ("state.database_reset", "info")


def test_a_database_folder_another_user_owns_is_state_unsafe(
    project: Path, monkeypatch: pytest.MonkeyPatch, opened: list[StateOpening], connects: list[str]
) -> None:
    """Only the folder is another user's, root, as fstat of its handle reports it; the files are this user's.
    Root passes the choke point, so the state's own owner check refuses it."""
    _database(_open(opened, project)).close()
    connects.clear()
    real_fstat = os.fstat
    machine = project / ".benchhand"
    folder = (machine.stat().st_dev, machine.stat().st_ino)

    def foreign(fd: int) -> os.stat_result:
        found = real_fstat(fd)
        if (found.st_dev, found.st_ino) != folder:
            return found
        fields = list(found)
        fields[4] = 0  # st_uid: root
        return os.stat_result(fields)

    monkeypatch.setattr(state.os, "fstat", foreign)
    opening = _open(opened, project)
    monkeypatch.undo()
    _refusal(opening, StateUnavailableReason.state_unsafe)
    assert opening.findings[0].path == ".benchhand"
    assert connects == []


# The second review of PR #42: the folder lock, write access before a reset, affirmative damage only,
# one resolved override path, the page budget, and the second check's no-follow lookups.


def _folder_handle(project: Path) -> int:
    """A handle of its own on `.benchhand/`, whose flock conflicts with the open's."""
    return os.open(ProjectLayout(project).machine, os.O_RDONLY | os.O_DIRECTORY)


@pytest.mark.parametrize("intent", ["fifo", "0666"])
def test_an_unsafe_reset_intent_refuses_and_deletes_nothing(
    project: Path, opened: list[StateOpening], connects: list[str], intent: str
) -> None:
    """T-C8c: an intent that is a FIFO, or at 0666, is refused by the `STATE` rules; nothing is deleted, not
    even the torn database the reset would remove, and nothing is opened."""
    path = ProjectLayout(project).state_database
    path.parent.mkdir()
    _torn(path)
    for name in _SIDECARS:
        path.with_name(name).write_bytes(b"stale sidecar")
    marker = path.with_name("state.sqlite.reset")
    if intent == "fifo":
        os.mkfifo(marker, 0o600)
    else:
        marker.write_bytes(b"")
        marker.chmod(0o666)
    before = {entry.name: entry.read_bytes() for entry in path.parent.iterdir() if entry.is_file()}
    connects.clear()
    _refusal(_open(opened, project), StateUnavailableReason.state_unsafe)
    assert connects == []
    after = {entry.name: entry.read_bytes() for entry in path.parent.iterdir() if entry.is_file()}
    assert after == before
    assert marker.exists()


def test_a_database_swapped_before_the_exclusive_lock_is_refused_and_nothing_is_deleted(
    project: Path, monkeypatch: pytest.MonkeyPatch, opened: list[StateOpening]
) -> None:
    """T-C8e: a seam swaps the database between the shared-lock plan and the exclusive lock; the second plan
    under that lock refuses it as changed, and nothing is deleted, the intent included."""
    path = ProjectLayout(project).state_database
    path.parent.mkdir()
    _torn(path)
    for name in _SIDECARS:
        path.with_name(name).write_bytes(b"stale sidecar")
    real_lock = state._folder_lock
    at_swap: dict[str, bytes] = {}

    def swapping(location: object, folder_fd: int, operation: int, limits: object) -> object:
        if operation == fcntl.LOCK_EX:
            swapped = path.with_name("swapped")
            swapped.write_bytes(b"swapped in")
            swapped.replace(path)
            at_swap.update(
                {entry.name: entry.read_bytes() for entry in path.parent.iterdir() if entry.is_file()}
            )
        return real_lock(location, folder_fd, operation, limits)  # type: ignore[arg-type]

    monkeypatch.setattr(state, "_folder_lock", swapping)
    unlinked: list[object] = []
    real_unlink = os.unlink
    monkeypatch.setattr(
        state.os, "unlink", lambda name, *a, **k: unlinked.append(name) or real_unlink(name, *a, **k)
    )
    opening = _open(opened, project)
    _refusal(opening, StateUnavailableReason.path_refused)
    assert unlinked == []
    assert at_swap, "the reset never took the exclusive lock"
    assert {entry.name: entry.read_bytes() for entry in path.parent.iterdir() if entry.is_file()} == at_swap
    assert path.read_bytes() == b"swapped in"
    assert not path.with_name("state.sqlite.reset").exists()


def test_a_state_file_on_another_mount_is_refused_through_the_primitive(
    project: Path, monkeypatch: pytest.MonkeyPatch, opened: list[StateOpening], connects: list[str]
) -> None:
    """Ruling 2: state files are checked through the primitive's `STATE` route, so a hazard only the primitive
    checks (a database on another mount than its folder) refuses the open before SQLite, and the file is kept."""
    path = _database(_open(opened, project)).path
    _database(_open(opened, project)).close()
    database = (path.stat().st_dev, path.stat().st_ino)
    before = path.read_bytes()
    real_mount = state.ancestry.mount_of

    def elsewhere(fd: int) -> object:
        found = os.fstat(fd)
        return "another mount" if (found.st_dev, found.st_ino) == database else real_mount(fd)

    monkeypatch.setattr(state.ancestry, "mount_of", elsewhere)
    connects.clear()
    opening = _open(opened, project)
    monkeypatch.undo()
    _refusal(opening, StateUnavailableReason.state_unsafe)
    assert connects == []
    assert path.read_bytes() == before
    _database(_open(opened, project)).close()


def test_a_reset_holds_the_folder_lock_exclusively(
    project: Path, monkeypatch: pytest.MonkeyPatch, opened: list[StateOpening]
) -> None:
    """While a reset unlinks names, no other opener can take even the shared lock."""
    path = ProjectLayout(project).state_database
    path.parent.mkdir()
    _torn(path)
    for name in _SIDECARS:
        path.with_name(name).write_bytes(b"stale sidecar")
    shared_refused: list[bool] = []
    unlinked: list[str] = []
    real_unlink = os.unlink

    def unlinking(name: str, *args: object, **kwargs: object) -> None:
        unlinked.append(name)
        probe = _folder_handle(project)
        try:
            fcntl.flock(probe, fcntl.LOCK_SH | fcntl.LOCK_NB)
            shared_refused.append(False)
        except BlockingIOError:
            shared_refused.append(True)
        finally:
            os.close(probe)
        real_unlink(name, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(state.os, "unlink", unlinking)
    opening = _open(opened, project)
    monkeypatch.undo()
    assert _codes(opening) == [("state.database_reset", "info")]
    assert len(shared_refused) == 5 and all(shared_refused)
    # C8: the intent is persisted first, then the database goes before its sidecars, and the intent last; a stop
    # anywhere leaves the intent, and the next open completes the reset.
    assert unlinked == ["state.sqlite", *_SIDECARS, "state.sqlite.reset"]


def test_a_check_that_fails_once_and_passes_on_a_fresh_connection_is_unavailable(
    project: Path, monkeypatch: pytest.MonkeyPatch, opened: list[StateOpening]
) -> None:
    """A diagnostic row that doesn't repeat, as a read failure SQLite reports as a row, is no evidence."""
    path = ProjectLayout(project).state_database
    _database(_open(opened, project)).close()
    before = path.stat().st_ino
    real = sqlite3.connect
    checks: list[str] = []

    class TransientRow(sqlite3.Connection):
        def execute(self, sql: str, *args: object) -> sqlite3.Cursor:  # type: ignore[override]
            if sql == "PRAGMA quick_check":
                checks.append(sql)
                if len(checks) == 1:
                    return super().execute("SELECT 'Page 2: read failure'")
            return super().execute(sql, *args)  # type: ignore[arg-type]

    def connecting(database: str, *args: object, **kwargs: object) -> sqlite3.Connection:
        return real(database, *args, factory=TransientRow, **kwargs)  # type: ignore[arg-type, misc]

    monkeypatch.setattr(state.sqlite3, "connect", connecting)
    opening = _open(opened, project)
    monkeypatch.undo()
    _refusal(opening, StateUnavailableReason.io_error)
    assert len(checks) == 2 and path.stat().st_ino == before


def test_an_opener_waits_while_a_reset_holds_the_folder_lock(
    project: Path, opened: list[StateOpening]
) -> None:
    """A second opener blocks on the exclusive lock, then opens once the reset lets go."""
    _database(_open(opened, project)).close()
    held = _folder_handle(project)
    fcntl.flock(held, fcntl.LOCK_EX)
    outcome: list[object] = []

    def opening_in_a_thread() -> None:
        opening = storage_registry().open(ProjectLayout(project), None, state.StateLimits(busy_timeout_s=5.0))
        outcome.append(type(opening.state))
        if isinstance(opening.state, StateDatabase):
            opening.state.close()

    thread = threading.Thread(target=opening_in_a_thread)
    try:
        thread.start()
        thread.join(0.3)
        assert thread.is_alive() and outcome == []
    finally:
        fcntl.flock(held, fcntl.LOCK_UN)
        os.close(held)
    thread.join(5.0)
    assert outcome == [StateDatabase]


def test_a_folder_lock_held_past_the_busy_timeout_is_unavailable(
    project: Path, opened: list[StateOpening]
) -> None:
    _database(_open(opened, project)).close()
    held = _folder_handle(project)
    fcntl.flock(held, fcntl.LOCK_EX)
    try:
        opening = _open(opened, project)
    finally:
        os.close(held)
    _refusal(opening, StateUnavailableReason.locked)


@pytest.mark.skipif(os.geteuid() == 0, reason="root writes a read-only file")
def test_a_read_only_wal_database_with_another_version_is_kept(
    project: Path, opened: list[StateOpening]
) -> None:
    """SQLite falls back to read-only and still reads WAL; the write probe stops the reset first."""
    path = ProjectLayout(project).state_database
    path.parent.mkdir()
    connection = sqlite3.connect(path)
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("CREATE TABLE leftover (x)")
    connection.execute("PRAGMA user_version = 7")
    connection.commit()
    connection.close()
    before = path.read_bytes()
    path.chmod(0o400)
    try:
        opening = _open(opened, project)
    finally:
        path.chmod(0o600)
    _refusal(opening, StateUnavailableReason.read_only)
    assert _codes(opening) == [("state.unavailable", "info")]
    assert path.read_bytes() == before and _user_version(path) == 7


def test_a_read_failure_behind_a_failed_check_is_unavailable_not_reset(
    project: Path, monkeypatch: pytest.MonkeyPatch, opened: list[StateOpening]
) -> None:
    """quick_check's rows alone aren't evidence: the file must also read back whole through the handle."""
    path = ProjectLayout(project).state_database
    path.parent.mkdir()
    _bad_freelist(path)
    before = path.stat().st_ino

    def failing(fd: int, size: int) -> bytes:
        raise OSError(errno.EIO, "injected read failure")

    monkeypatch.setattr(state.os, "read", failing)
    opening = _open(opened, project)
    monkeypatch.undo()
    _refusal(opening, StateUnavailableReason.io_error)
    assert _codes(opening) == [("state.unavailable", "info")]
    # The same file with its rows; only the open's switch to WAL touched its header.
    assert path.stat().st_ino == before
    connection = sqlite3.connect(path)
    try:
        assert connection.execute("SELECT count(*) FROM filler").fetchone() == (400,)
    finally:
        connection.close()


def test_a_state_directory_through_a_link_then_dotdot_opens_where_it_resolves(
    project: Path, tmp_path: Path, opened: list[StateOpening]
) -> None:
    """FR-042: the path that passed the containment check is the path opened, so `link/..` can't land inside."""
    elsewhere = tmp_path / "elsewhere" / "a"
    elsewhere.mkdir(parents=True)
    (project / "jump").symlink_to(elsewhere)
    database = _database(_open(opened, project, project / "jump" / ".."))
    assert database.path.is_relative_to((tmp_path / "elsewhere").resolve())
    assert [entry.name for entry in project.iterdir()] == ["jump"]


def test_a_file_past_the_page_budget_skips_the_check_with_a_note(
    project: Path, opened: list[StateOpening]
) -> None:
    _database(_open(opened, project)).close()
    limits = state.StateLimits(busy_timeout_s=0.2, quick_check_max_pages=1)
    opening = _open(opened, project, limits=limits)
    _database(opening)
    assert _codes(opening) == [("state.check_skipped", "info")]


def test_a_check_that_returns_past_its_deadline_is_unavailable(
    project: Path, monkeypatch: pytest.MonkeyPatch, opened: list[StateOpening]
) -> None:
    """The elapsed time is looked at again after the PRAGMA, for a scan the progress handler never stopped."""
    _database(_open(opened, project)).close()
    monkeypatch.setattr(state, "_PROGRESS_STEPS", 10**9)
    opening = _open(opened, project, limits=state.StateLimits(busy_timeout_s=0.2, quick_check_s=0.0))
    _refusal(opening, StateUnavailableReason.check_timeout)


def test_a_database_swapped_after_the_open_and_before_the_second_check_is_refused(
    project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, opened: list[StateOpening]
) -> None:
    """SQLite opened the checked file, so database_list still names its path; only the no-follow lookups
    see that the name is now a link."""
    path = ProjectLayout(project).state_database
    _database(_open(opened, project)).close()
    moved = tmp_path / "moved.sqlite"
    real = sqlite3.connect

    def swapping(database: str, *args: object, **kwargs: object) -> sqlite3.Connection:
        connection = real(database, *args, **kwargs)  # type: ignore[arg-type]
        path.rename(moved)
        path.symlink_to(moved)
        return connection

    monkeypatch.setattr(state.sqlite3, "connect", swapping)
    _refusal(_open(opened, project), StateUnavailableReason.path_refused)


# The user folders (FR-042; ledger 003-M11, 010-M5).


@pytest.fixture
def user_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A home and XDG folders under tmp_path, so no platform default can name the real home."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_STATE_HOME", str(home / "xdg-state"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(home / "xdg-cache"))
    for name in ("BENCHHAND_STATE_DIR", "BENCHHAND_CACHE_DIR"):
        monkeypatch.delenv(name, raising=False)
    return home


def test_user_folders_default_to_the_platform_folders(user_home: Path) -> None:
    folders = state.user_folders()

    assert folders.state == platformdirs.user_state_path("benchhand")
    assert folders.cache == platformdirs.user_cache_path("benchhand")
    assert folders.state.is_relative_to(user_home)
    assert folders.cache.is_relative_to(user_home)
    assert folders.state != folders.cache


def test_user_folders_take_the_folders_the_edge_passes(user_home: Path, tmp_path: Path) -> None:
    state_dir = tmp_path / "chosen-state"
    cache_dir = tmp_path / "chosen-cache"

    assert state.user_folders(state_dir, cache_dir) == state.UserFolders(state=state_dir, cache=cache_dir)


def test_user_folders_pass_each_folder_alone(user_home: Path, tmp_path: Path) -> None:
    chosen = tmp_path / "chosen"

    only_state = state.user_folders(state_dir=chosen)
    only_cache = state.user_folders(cache_dir=chosen)

    assert only_state.state == chosen
    assert only_state.cache == platformdirs.user_cache_path("benchhand")
    assert only_cache.state == platformdirs.user_state_path("benchhand")
    assert only_cache.cache == chosen


def test_user_folders_read_no_environment_variable_of_their_own(
    user_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("BENCHHAND_STATE_DIR", str(tmp_path / "from-env-state"))
    monkeypatch.setenv("BENCHHAND_CACHE_DIR", str(tmp_path / "from-env-cache"))

    folders = state.user_folders()

    assert folders.state == platformdirs.user_state_path("benchhand")
    assert folders.cache == platformdirs.user_cache_path("benchhand")


def test_user_folders_name_the_folders_without_creating_them(user_home: Path) -> None:
    state.user_folders()

    assert list(user_home.iterdir()) == []
