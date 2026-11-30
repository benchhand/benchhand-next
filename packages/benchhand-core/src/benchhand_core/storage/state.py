# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The state database: one SQLite file of disposable rows (spec 003, FR-039 to FR-043, research R11).

No table holds the only copy of anything (FR-040). So a file that won't open, fails `quick_check` or has
another schema version is deleted and started afresh (FR-041). A locked or read-only file leaves the work
running without it. Either way the open returns a state and findings, never an exception.

stdlib `sqlite3` opens by path, so the boundary is the one FR-063 can enforce. The walk reaches the
database's folder without following a link, and checks `state.sqlite` and each sidecar by
`fstatat(AT_SYMLINK_NOFOLLOW)`. Then SQLite opens the anchored path, and device, inode and
`PRAGMA database_list` are checked again.
"""

from __future__ import annotations

import errno
import hashlib
import json
import os
import re
import sqlite3
import stat
from collections.abc import Iterable, Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass, replace
from enum import StrEnum
from pathlib import Path
from urllib.parse import quote

from benchhand_contracts import Finding
from benchhand_contracts.models.common.finding_schema import Severity

from benchhand_core.storage.layout import ProjectLayout

__all__ = [
    "STORAGE_TABLES",
    "StateDatabase",
    "StateLimits",
    "StateOpening",
    "StateUnavailable",
    "StateUnavailableReason",
    "TableRegistry",
    "TableSchema",
    "storage_registry",
]

_SUBJECT = "state database"
# SQLite's own sidecars of a database file; with the file they are the only names its folder may hold.
_SIDECAR_SUFFIXES = ("-wal", "-shm", "-journal")
_PRIVATE_FOLDER = 0o700
_PRIVATE_FILE = 0o600
_FOLDER = 0o777
_TABLE_NAME = re.compile(r"[a-z_][a-z0-9_]*")
_NO_FOLLOW = os.O_NOFOLLOW | os.O_CLOEXEC
# SQLite's primary result codes (https://sqlite.org/rescode.html).
_BUSY_CODES = frozenset({5, 6})  # SQLITE_BUSY, SQLITE_LOCKED
_READ_ONLY_CODES = frozenset({3, 8, 23})  # SQLITE_PERM, SQLITE_READONLY, SQLITE_AUTH
_UNREADABLE_CODES = frozenset({11, 14, 26})  # SQLITE_CORRUPT, SQLITE_CANTOPEN, SQLITE_NOTADB
_READ_ONLY_ERRNOS = frozenset({errno.EACCES, errno.EPERM, errno.EROFS})
_LINK_ERRNOS = frozenset({errno.ELOOP, errno.ENOTDIR, errno.EMLINK})


@dataclass(frozen=True)
class StateLimits:
    """The state database's limits. Each is an estimate that a project and the CLI can tune (ADR-0024)."""

    # STUB(bhn-ektj): spec 009's limit registry gives the value; SQLite's busy_timeout has no entry yet
    # (research R18).
    busy_timeout_s: float = 5.0
    # STUB(bhn-ektj): spec 009's limit registry gives `storage.max_path_bytes` (research R18), which bounds
    # the read of a state subfolder's `project` file.
    max_path_bytes: int = 4096


class StateUnavailableReason(StrEnum):
    """Why no database is open; the work runs without it (FR-040, FR-042, FR-063)."""

    locked = "locked"
    read_only = "read_only"
    io_error = "io_error"
    foreign_project = "foreign_project"
    path_refused = "path_refused"
    state_unsafe = "state_unsafe"


@dataclass(frozen=True)
class StateUnavailable:
    """No database: the reason none could be opened."""

    reason: StateUnavailableReason

    @property
    def available(self) -> bool:
        return False


@dataclass(frozen=True, eq=False)
class StateDatabase:
    """An open connection, in WAL mode and in autocommit, so an owner begins its own transactions."""

    connection: sqlite3.Connection
    path: Path
    tables: tuple[str, ...]

    @property
    def available(self) -> bool:
        return True

    def close(self) -> None:
        self.connection.close()


@dataclass(frozen=True)
class StateOpening:
    """The outcome of one open: the state, and the findings that report a reset, a refusal or no database."""

    state: StateDatabase | StateUnavailable
    findings: tuple[Finding, ...]


@dataclass(frozen=True)
class TableSchema:
    """A table's name and the statements that create it, registered by the table's owner (FR-043)."""

    name: str
    statements: tuple[str, ...]

    def __post_init__(self) -> None:
        if not _TABLE_NAME.fullmatch(self.name):
            raise ValueError(f"a table name must match {_TABLE_NAME.pattern}, got {self.name!r}")
        if "audit" in self.name:
            raise ValueError("the state database holds no audit table (FR-043); the audit is spec 011's log")
        if not self.statements:
            raise ValueError(f"table {self.name} has no statements")
        object.__setattr__(self, "statements", tuple(self.statements))
        for statement in self.statements:
            if not _ddl_of(self.name).fullmatch(statement):
                raise ValueError(f"table {self.name}: each statement is one CREATE TABLE or INDEX on it")


def _ddl_of(table: str) -> re.Pattern[str]:
    """The allowlist of a TableSchema statement: one CREATE TABLE or CREATE INDEX on `table`, no `;`."""
    name = re.escape(table)
    return re.compile(rf"CREATE (TABLE {name} \(|(UNIQUE )?INDEX [a-z_][a-z0-9_]* ON {name} ?\()[^;]*")


class TableRegistry:
    """The one registry of the state database's tables (FR-043, ledger 004-M7).

    Each owner registers its table before the open, and learns from `available` whether the database is
    open, or the reason it isn't. The file's `user_version` is the schema version of all registered tables,
    so changing any table's statements changes it, and the next open starts a fresh file (FR-041).
    """

    def __init__(self, schemas: Iterable[TableSchema] = ()) -> None:
        self._schemas: dict[str, TableSchema] = {}
        self._state: StateDatabase | StateUnavailable | None = None
        for schema in schemas:
            self.register(schema)

    def register(self, schema: TableSchema) -> None:
        if self._state is not None:
            raise RuntimeError(f"table {schema.name} registered after the state database was opened")
        if schema.name in self._schemas:
            raise ValueError(f"table {schema.name} is already registered")
        self._schemas[schema.name] = schema

    @property
    def names(self) -> tuple[str, ...]:
        return tuple(self._schemas)

    @property
    def schema_version(self) -> int:
        """A positive 31-bit digest of every registered table's name and statements."""
        tables = sorted((schema.name, list(schema.statements)) for schema in self._schemas.values())
        digest = hashlib.sha256(json.dumps(tables).encode()).digest()
        return int.from_bytes(digest[:4], "big") & 0x7FFFFFFF or 1

    def open(
        self, layout: ProjectLayout, state_dir: Path | None = None, limits: StateLimits | None = None
    ) -> StateOpening:
        """Open the database of `layout`'s project, in `.benchhand/` or in the state directory `state_dir`."""
        location = _location(layout, state_dir)
        tables = _Tables(self.names, self.schema_version, tuple(self._statements()))
        opening = _open(location, tables, limits or StateLimits())
        self._state = opening.state
        return opening

    def available(self, table: str) -> StateDatabase | StateUnavailable:
        """The open database that holds `table`, or the reason there is none."""
        if table not in self._schemas:
            raise KeyError(f"table {table} is not registered")
        if self._state is None:
            raise RuntimeError("the state database has not been opened")
        return self._state

    def _statements(self) -> Iterator[str]:
        for schema in self._schemas.values():
            yield from schema.statements


# Spec 003's own tables (data-model.md, The state database's tables). Spec 004 registers `jobs` through
# the same registry when its journal lands.
STORAGE_TABLES = (
    TableSchema(
        "objects_index",
        (
            "CREATE TABLE objects_index (sha256 TEXT PRIMARY KEY, size INTEGER NOT NULL,"
            " media_type TEXT, last_use REAL NOT NULL) STRICT",
        ),
    ),
    TableSchema(
        "object_uses",
        (
            "CREATE TABLE object_uses (sha256 TEXT NOT NULL, path TEXT NOT NULL,"
            " PRIMARY KEY (sha256, path)) STRICT",
        ),
    ),
    TableSchema(
        "leases",
        (
            "CREATE TABLE leases (subject TEXT PRIMARY KEY, token TEXT NOT NULL, pid INTEGER NOT NULL,"
            " start_identity TEXT NOT NULL, host TEXT NOT NULL, started_at REAL NOT NULL,"
            " heartbeat_at REAL NOT NULL) STRICT",
        ),
    ),
    TableSchema(
        "staged_results",
        (
            "CREATE TABLE staged_results (build_digest TEXT NOT NULL, kind TEXT NOT NULL,"
            " subject TEXT NOT NULL, manifest_sha256 TEXT NOT NULL, job_id TEXT NOT NULL,"
            " published_at REAL NOT NULL, PRIMARY KEY (build_digest, kind, subject)) STRICT",
        ),
    ),
)


def storage_registry() -> TableRegistry:
    """A registry that holds spec 003's tables, for the edge to open after the other owners register."""
    return TableRegistry(STORAGE_TABLES)


# Where the database lies.


@dataclass(frozen=True)
class _Location:
    anchor: Path  # the folder opened by its path: the project, or the state directory; the user's choice
    folder: tuple[str, ...]  # the parts walked from the anchor to the database's folder, no link followed
    name: str  # the database file in that folder
    folder_mode: int
    project_file: str | None  # in a state subfolder, the file that records the project path
    project: bytes  # the resolved project path, as the project file holds it
    in_project: bool  # findings name a project path; outside the project, only the state subfolder's name

    def shown(self, *names: str) -> str:
        return "/".join((*self.folder, *names))


def _location(layout: ProjectLayout, state_dir: Path | None) -> _Location:
    if state_dir is None:
        root = Path(os.path.abspath(layout.root))
        database = replace(layout, root=root).state_database
        folder = database.parent.relative_to(root).parts
        return _Location(root, folder, database.name, _FOLDER, None, b"", True)
    resolved = replace(layout, root=layout.root.resolve())
    anchor = Path(os.path.abspath(state_dir))
    database = resolved.moved_state_database(anchor)
    folder = database.parent.relative_to(anchor).parts
    project_file = resolved.state_project_file(anchor).name
    recorded = os.fsencode(resolved.root) + b"\n"
    return _Location(anchor, folder, database.name, _PRIVATE_FOLDER, project_file, recorded, False)


@dataclass(frozen=True)
class _Tables:
    names: tuple[str, ...]
    version: int
    statements: tuple[str, ...]


# The outcomes that end an open attempt.


class _Refusal(Exception):
    """No database: the reason and the finding that reports it."""

    def __init__(self, reason: StateUnavailableReason, finding: Finding) -> None:
        super().__init__(reason.value)
        self.reason = reason
        self.finding = finding


class _ResetReason(StrEnum):
    unreadable = "it couldn't be read as a database"
    integrity = "it failed its integrity check"
    version = "it has a schema version this benchhand doesn't know"


class _Reset(Exception):
    def __init__(self, reason: _ResetReason) -> None:
        super().__init__(reason.value)
        self.reason = reason


_UNAVAILABLE_MESSAGES = {
    StateUnavailableReason.locked: "is locked by another process",
    StateUnavailableReason.read_only: "can't be written",
    StateUnavailableReason.io_error: "can't be opened",
}


def _finding(location: _Location, severity: Severity, code: str, shown: str, message: str) -> Finding:
    fields = {"code": code, "severity": severity, "subject": _SUBJECT, "message": message}
    if location.in_project:
        fields["path"] = shown
    return Finding.model_validate(fields)


def _unavailable(location: _Location, reason: StateUnavailableReason, shown: str) -> _Refusal:
    message = (
        f"{_where(location, shown)} {_UNAVAILABLE_MESSAGES[reason]}; the work runs without the database."
    )
    return _Refusal(reason, _finding(location, Severity.info, "state.unavailable", shown, message))


def _path_refused(location: _Location, shown: str) -> _Refusal:
    message = f"{_where(location, shown)} is a link or not a regular file or folder, so it wasn't opened."
    finding = _finding(location, Severity.error, "storage.path_refused", shown, message)
    return _Refusal(StateUnavailableReason.path_refused, finding)


def _state_unsafe(location: _Location, shown: str) -> _Refusal:
    message = f"{_where(location, shown)} is a link or not a regular file, so the database wasn't opened."
    finding = _finding(location, Severity.error, "storage.state_unsafe", shown, message)
    return _Refusal(StateUnavailableReason.state_unsafe, finding)


def _foreign_project(location: _Location) -> _Refusal:
    shown = location.shown()
    message = f"State subfolder {shown} records another project's path, so it was left unread."
    finding = _finding(location, Severity.info, "state.foreign_project", shown, message)
    return _Refusal(StateUnavailableReason.foreign_project, finding)


def _database_reset(location: _Location, reason: _ResetReason) -> Finding:
    shown = location.shown(location.name)
    message = f"{_where(location, shown)} was replaced by a fresh database, because {reason.value}."
    return _finding(location, Severity.info, "state.database_reset", shown, message)


def _where(location: _Location, shown: str) -> str:
    return shown if location.in_project else f"{shown} in the state directory"


@contextmanager
def _guard(location: _Location, shown: str) -> Iterator[None]:
    """Turn an OS error on `shown` into a refusal: a link refused, a write refused, or none possible."""
    try:
        yield
    except OSError as exc:
        if exc.errno in _LINK_ERRNOS:
            raise _path_refused(location, shown) from None
        reason = (
            StateUnavailableReason.read_only
            if exc.errno in _READ_ONLY_ERRNOS
            else StateUnavailableReason.io_error
        )
        raise _unavailable(location, reason, shown) from None


def _sqlite_outcome(location: _Location, exc: sqlite3.Error) -> _Refusal | _Reset:
    code = (getattr(exc, "sqlite_errorcode", None) or 0) & 0xFF
    shown = location.shown(location.name)
    if code in _BUSY_CODES:
        return _unavailable(location, StateUnavailableReason.locked, shown)
    if code in _READ_ONLY_CODES:
        return _unavailable(location, StateUnavailableReason.read_only, shown)
    if code in _UNREADABLE_CODES:
        return _Reset(_ResetReason.unreadable)
    return _unavailable(location, StateUnavailableReason.io_error, shown)


# Opening.


def _open(location: _Location, tables: _Tables, limits: StateLimits) -> StateOpening:
    """One attempt, and after a reset one more on the fresh file (FR-041)."""
    findings: list[Finding] = []
    for attempt in range(2):
        try:
            connection, path = _open_once(location, tables, limits)
        except _Refusal as refusal:
            return StateOpening(StateUnavailable(refusal.reason), (*findings, refusal.finding))
        except _Reset as reset:
            refusal = _after_reset(location, reset, attempt)
            if refusal is not None:
                return StateOpening(StateUnavailable(refusal.reason), (*findings, refusal.finding))
            findings.append(_database_reset(location, reset.reason))
            continue
        return StateOpening(StateDatabase(connection, path, tables.names), tuple(findings))
    raise AssertionError("unreachable: the second attempt returns")


def _after_reset(location: _Location, reset: _Reset, attempt: int) -> _Refusal | None:
    """Delete the file and its sidecars, or say why the database stays unavailable."""
    if attempt:
        return _unavailable(location, StateUnavailableReason.io_error, location.shown(location.name))
    try:
        _remove_database(location)
    except _Refusal as refusal:
        return refusal
    return None


def _open_once(location: _Location, tables: _Tables, limits: StateLimits) -> tuple[sqlite3.Connection, Path]:
    try:
        connection, path = _checked_connection(location, limits)
    except sqlite3.Error as exc:
        raise _sqlite_outcome(location, exc) from None
    try:
        _prepare(connection, tables)
    except BaseException as exc:
        connection.close()
        if isinstance(exc, sqlite3.Error):
            raise _sqlite_outcome(location, exc) from None
        raise
    return connection, path


def _checked_connection(location: _Location, limits: StateLimits) -> tuple[sqlite3.Connection, Path]:
    """FR-063's boundary: check every name by the folder handle, open by path, then check the path again."""
    folder_fd = _walk(location)
    try:
        if location.project_file is not None:
            _claim_subfolder(location, folder_fd, location.project_file, limits)
        file_id = _database_file(location, folder_fd)
        _check_sidecars(location, folder_fd)
        folder_id = _identity(os.fstat(folder_fd))
    finally:
        os.close(folder_fd)
    folder = location.anchor.joinpath(*location.folder)
    path = folder / location.name
    listed = os.path.join(os.path.realpath(folder), location.name)
    connection = sqlite3.connect(
        f"file:{quote(os.fsdecode(path))}?mode=rw",
        uri=True,
        timeout=limits.busy_timeout_s,
        isolation_level=None,
    )
    try:
        _confirm(location, connection, (folder, folder_id), (path, file_id), listed)
    except BaseException:
        connection.close()
        raise
    return connection, path


def _walk(location: _Location) -> int:
    """Open the database's folder from the anchor one part at a time, creating each, following no link.

    STUB(bhn-kumu): storage/paths.py's `SafeRoot`, with its project and state anchors, replaces this walk;
    the tests in tests/storage/test_state.py that refuse a link at each part stay.
    """
    _make_anchor(location)
    with _guard(location, location.shown()):
        fd = os.open(location.anchor, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    for index, part in enumerate(location.folder):
        try:
            child = _open_folder(location, fd, part, "/".join(location.folder[: index + 1]))
        finally:
            os.close(fd)
        fd = child
    return fd


def _make_anchor(location: _Location) -> None:
    """A state directory that doesn't exist yet is created; the project folder must exist."""
    if location.in_project:
        return
    with _guard(location, location.shown()):
        os.makedirs(location.anchor, _PRIVATE_FOLDER, exist_ok=True)


def _open_folder(location: _Location, parent_fd: int, name: str, shown: str) -> int:
    with _guard(location, shown):
        with suppress(FileExistsError):
            os.mkdir(name, location.folder_mode, dir_fd=parent_fd)
        before = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
        if not stat.S_ISDIR(before.st_mode):
            raise _path_refused(location, shown)
        fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | _NO_FOLLOW, dir_fd=parent_fd)
    if _identity(os.fstat(fd)) != _identity(before):
        os.close(fd)
        raise _path_refused(location, shown)
    return fd


def _claim_subfolder(location: _Location, folder_fd: int, project_file: str, limits: StateLimits) -> None:
    """Record the project path in a new subfolder, or refuse one that records another (FR-042)."""
    shown = location.shown(project_file)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NO_FOLLOW
    with _guard(location, shown):
        try:
            fd = os.open(project_file, flags, _PRIVATE_FILE, dir_fd=folder_fd)
        except FileExistsError:
            recorded = _read_regular(location, folder_fd, project_file, limits.max_path_bytes + 1)
            if recorded == location.project:
                return
            if recorded:
                raise _foreign_project(location) from None
            # An empty file is a create that stopped before its write.
            fd = os.open(project_file, os.O_WRONLY | _NO_FOLLOW, dir_fd=folder_fd)
        with os.fdopen(fd, "wb") as file:
            file.write(location.project)


def _read_regular(location: _Location, folder_fd: int, name: str, limit: int) -> bytes:
    fd = os.open(name, os.O_RDONLY | os.O_NONBLOCK | _NO_FOLLOW, dir_fd=folder_fd)
    with os.fdopen(fd, "rb") as file:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise _path_refused(location, location.shown(name))
        return file.read(limit)


def _database_file(location: _Location, folder_fd: int) -> tuple[int, int]:
    """Create `state.sqlite` with O_EXCL, or find the one there a regular file; its device and inode."""
    shown = location.shown(location.name)
    with _guard(location, shown):
        try:
            fd = os.open(
                location.name,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NO_FOLLOW,
                _PRIVATE_FILE,
                dir_fd=folder_fd,
            )
        except FileExistsError:
            found = os.stat(location.name, dir_fd=folder_fd, follow_symlinks=False)
        else:
            found = os.fstat(fd)
            os.close(fd)
    if not stat.S_ISREG(found.st_mode):
        raise _path_refused(location, shown)
    return _identity(found)


def _check_sidecars(location: _Location, folder_fd: int) -> None:
    for suffix in _SIDECAR_SUFFIXES:
        name = location.name + suffix
        with _guard(location, location.shown(name)):
            try:
                found = os.stat(name, dir_fd=folder_fd, follow_symlinks=False)
            except FileNotFoundError:
                continue
        if not stat.S_ISREG(found.st_mode):
            raise _state_unsafe(location, location.shown(name))


def _confirm(
    location: _Location,
    connection: sqlite3.Connection,
    folder: tuple[Path, tuple[int, int]],
    database: tuple[Path, tuple[int, int]],
    listed: str,
) -> None:
    """The second check: the same folder and file by path, and SQLite names the path it was given."""
    shown = location.shown(location.name)
    with _guard(location, shown):
        same = all(_identity(os.stat(path)) == identity for path, identity in (folder, database))
    if not same or _main_file(connection) != listed:
        raise _path_refused(location, shown)


def _main_file(connection: sqlite3.Connection) -> str:
    return next(str(file) for _, name, file in connection.execute("PRAGMA database_list") if name == "main")


def _identity(found: os.stat_result) -> tuple[int, int]:
    return (found.st_dev, found.st_ino)


def _prepare(connection: sqlite3.Connection, tables: _Tables) -> None:
    """WAL, the integrity check, then the schema in one write that also proves the file writable."""
    if connection.execute("PRAGMA journal_mode=WAL").fetchone()[0] != "wal":
        raise sqlite3.OperationalError("the database can't use WAL")
    if connection.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
        raise _Reset(_ResetReason.integrity)
    connection.execute("BEGIN IMMEDIATE")
    try:
        _settle_schema(connection, tables)
        connection.execute("COMMIT")
    finally:
        if connection.in_transaction:
            connection.execute("ROLLBACK")


def _settle_schema(connection: sqlite3.Connection, tables: _Tables) -> None:
    """Inside the write: create the tables in a fresh file, refuse another version, and stamp this one."""
    found = connection.execute("PRAGMA user_version").fetchone()[0]
    if found == 0 and connection.execute("SELECT count(*) FROM sqlite_schema").fetchone()[0] == 0:
        for statement in tables.statements:
            # The owners' own DDL from their TableSchema constants; no value from outside reaches it.
            connection.execute(statement)
    elif found != tables.version:
        raise _Reset(_ResetReason.version)
    # A write even when nothing changes, so a read-only file is found here and not by the first owner.
    connection.execute(_stamp(tables.version))


def _stamp(version: int) -> str:
    """`PRAGMA user_version`, which takes no parameter, set to the registry's own 31-bit number."""
    if not 0 < version < 2**31:
        raise ValueError(f"a schema version is a positive 31-bit number, got {version!r}")
    return f"PRAGMA user_version = {version:d}"


def _remove_database(location: _Location) -> None:
    """Delete the database and its sidecars through the folder handle; the project file stays."""
    folder_fd = _walk(location)
    try:
        for name in (location.name, *(location.name + suffix for suffix in _SIDECAR_SUFFIXES)):
            with _guard(location, location.shown(name)), suppress(FileNotFoundError):
                os.unlink(name, dir_fd=folder_fd)
    finally:
        os.close(folder_fd)
