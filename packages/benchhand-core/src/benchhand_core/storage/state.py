# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The state database: one SQLite file of disposable rows (spec 003, FR-039 to FR-043, research R11).

No table holds the only copy of anything (FR-040). So a file with positive evidence of damage, a corrupt or
not-a-database error, a failed `quick_check` or another schema version, is deleted and started afresh
(FR-041). A file that is locked, read-only, can't be opened or checks too slowly leaves the work running
without it, and is kept. Either way the open returns a state and findings, never an exception.

stdlib `sqlite3` opens by path, so the boundary is the one FR-063 can enforce. The walk reaches the
database's folder without following a link and keeps its handle. It checks the `project` marker,
`state.sqlite` and each sidecar by `fstatat(AT_SYMLINK_NOFOLLOW)` relative to that handle: a regular file,
with one link, owned by this user, and private. Then SQLite opens the anchored path, and the device and
inode of the folder and the file, and `PRAGMA database_list`, are checked again.
"""

from __future__ import annotations

import errno
import fcntl
import hashlib
import json
import os
import re
import sqlite3
import stat
import time
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field, replace
from enum import StrEnum
from pathlib import Path
from urllib.parse import quote

import platformdirs
from benchhand_contracts import Finding
from benchhand_contracts.models.common.finding_schema import Severity

from benchhand_core.storage import _entries, ancestry
from benchhand_core.storage._entries import Entry, EntryRefused, Kind, Need, Trust
from benchhand_core.storage.layout import ProjectLayout
from benchhand_core.storage.limits import ENTRIES
from benchhand_core.storage.paths import PathRefusal, ProjectAnchor, RootName, SafeRoot, StateAnchor
from benchhand_core.storage.paths import refusal as path_refusal

__all__ = [
    "STORAGE_TABLES",
    "StateDatabase",
    "StateLimits",
    "StateOpening",
    "StateUnavailable",
    "StateUnavailableReason",
    "TableRegistry",
    "TableSchema",
    "UserFolders",
    "storage_registry",
    "user_folders",
]

_SUBJECT = "state database"
# SQLite's own sidecars of a database file; with the file they are the only names its folder may hold.
_SIDECAR_SUFFIXES = ("-wal", "-shm", "-journal")
_INTENT_SUFFIX = ".reset"  # the reset intent (C8): only this module names it, never a public SafeRoot route
_GROUP_OR_OTHER = 0o077
_GROUP_OR_OTHER_WRITE = 0o022
_PRIVATE_FOLDER = 0o700
_PRIVATE_FILE = 0o600
_TABLE_NAME = re.compile(r"[a-z_][a-z0-9_]*")
_NO_FOLLOW = os.O_NOFOLLOW | os.O_CLOEXEC
# SQLite's primary result codes (https://sqlite.org/rescode.html). `sqlite_errorcode` is the extended code;
# its low byte is the primary one, so SQLITE_IOERR_CORRUPTFS (an I/O error) never counts as damage.
_BUSY_CODES = frozenset({5, 6})  # SQLITE_BUSY, SQLITE_LOCKED
_READ_ONLY_CODES = frozenset({3, 8, 23})  # SQLITE_PERM, SQLITE_READONLY, SQLITE_AUTH
_DAMAGED_CODES = frozenset({11, 26})  # SQLITE_CORRUPT, SQLITE_NOTADB: the only codes that allow a reset
_INTERRUPTED = 9  # SQLITE_INTERRUPT, from the integrity check's deadline
# The virtual machine steps between two looks at the integrity check's deadline.
_PROGRESS_STEPS = 100
# How often a wait for the folder lock looks again; not a limit, the busy timeout bounds the wait.
_LOCK_POLL_S = 0.01
_READ_CHUNK = 1 << 20
# `_check_rows`' answer for an integrity check that returned after its deadline.
_TIMED_OUT: list[tuple[str]] = [("timed out",)]
_READ_ONLY_ERRNOS = frozenset({errno.EACCES, errno.EPERM, errno.EROFS})
_LINK_ERRNOS = frozenset({errno.ELOOP, errno.ENOTDIR, errno.EMLINK})


@dataclass(frozen=True)
class StateLimits:
    """The state database's limits. Each is an estimate that a project and the CLI can tune (ADR-0024)."""

    # STUB(bhn-05iz): spec 009's limit registry gives the value; SQLite's busy_timeout has no entry yet
    # (research R18).
    busy_timeout_s: float = 5.0
    max_path_bytes: int = ENTRIES["storage.max_path_bytes"].default
    """The registry's entry ``storage.max_path_bytes`` (research R18), which bounds the read of a state
    subfolder's `project` file."""
    # STUB(bhn-05iz): spec 009's limit registry gives the value; the integrity check's deadline has no entry
    # yet. A check past it leaves the database unavailable, never reset.
    quick_check_s: float = 10.0
    # STUB(bhn-05iz): spec 009's limit registry gives the value; no entry yet. 16 times 4,096 pages (16 MiB
    # at SQLite's 4 KiB default page), an estimate. A larger file skips the integrity check, with a note.
    quick_check_max_pages: int = 65_536


class StateUnavailableReason(StrEnum):
    """Why no database is open; the work runs without it (FR-040, FR-042, FR-063)."""

    locked = "locked"
    read_only = "read_only"
    io_error = "io_error"
    check_timeout = "check_timeout"
    foreign_project = "foreign_project"
    inside_project = "inside_project"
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
        tables = _Tables(self.names, self.schema_version, tuple(self._statements()))
        try:
            location = _location(layout, state_dir)
        except _Refusal as refusal:
            opening = StateOpening(StateUnavailable(refusal.reason), (refusal.finding,))
        else:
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


# The user folders.

_APP_NAME = "benchhand"


@dataclass(frozen=True)
class UserFolders:
    """The user state folder and the user cache folder (FR-042). Naming them creates nothing."""

    state: Path  # the project subfolders (hex names) and spec 011's `logs/audit/`
    cache: Path  # spec 010's provider environments and CLI output folders


def user_folders(state_dir: Path | None = None, cache_dir: Path | None = None) -> UserFolders:
    """Name the user state and cache folders: each is the folder the edge passes, else its platform default.

    The edge reads the state and cache directory variables and passes them here; the core reads no
    environment variable of its own. The two folders are independent: neither is derived from the other.
    """
    return UserFolders(
        state=platformdirs.user_state_path(_APP_NAME) if state_dir is None else state_dir,
        cache=platformdirs.user_cache_path(_APP_NAME) if cache_dir is None else cache_dir,
    )


# Where the database lies.


@dataclass(frozen=True)
class _Location:
    anchor: (
        Path  # the project, or the state directory resolved: only for containment and the subfolder's name
    )
    folder: tuple[str, ...]  # the parts walked from the anchor to the database's folder, no link followed
    name: str  # the database file in that folder
    project_file: str | None  # in a state subfolder, the file that records the project path
    project: bytes  # the resolved project path, as the project file holds it
    # every folder from `/` down to the database's folder, once walked, for `ancestry.mutating`
    held: ancestry.Held | None = field(default=None, compare=False)
    # the path the walk starts from: the state directory as the user gave it, made absolute but never resolved,
    # so a link in a shared folder on the way is met, and refused, by the walk (FR-063)
    opened: Path | None = None

    @property
    def chain(self) -> ancestry.Held:
        if self.held is None:
            raise RuntimeError("the database's folder hasn't been walked")
        return self.held

    @property
    def physical(self) -> Path:
        """The database's folder by the names of the checked chain from `/`: no link on it, every folder on it
        protected, so the path SQLite opens is the folder the walk held."""
        return Path("/", *self.chain.names)

    @property
    def in_project(self) -> bool:
        """Findings name a project path; outside the project only the state subfolder's hex name."""
        return self.project_file is None

    def shown(self, *names: str) -> str:
        return "/".join((*self.folder, *names))


def _location(layout: ProjectLayout, state_dir: Path | None) -> _Location:
    if state_dir is None:
        root = Path(os.path.abspath(layout.root))
        database = replace(layout, root=root).state_database
        folder = database.parent.relative_to(root).parts
        return _Location(root, folder, database.name, None, b"")
    try:
        root = layout.root.resolve()
        # One resolved path for the containment check and the open, so a link followed by `..` can't pass
        # the check as one folder and open as another.
        anchor = state_dir.resolve()
    except (OSError, RuntimeError):
        # The error names host paths, so the finding doesn't carry it (FR-065).
        message = "The project path or the state directory can't be resolved, so no database was opened."
        raise _bare_refusal(StateUnavailableReason.path_refused, "storage.path_refused", message) from None
    if anchor.is_relative_to(root):
        message = "The state directory lies inside the project, so no database was opened there (FR-042)."
        raise _bare_refusal(StateUnavailableReason.inside_project, "storage.path_refused", message)
    resolved = replace(layout, root=root)
    database = resolved.moved_state_database(anchor)
    folder = database.parent.relative_to(anchor).parts
    project_file = resolved.state_project_file(anchor).name
    opened = Path(os.path.join(os.getcwd(), os.fspath(state_dir)))
    return _Location(anchor, folder, database.name, project_file, os.fsencode(root) + b"\n", opened=opened)


@dataclass(frozen=True)
class _Tables:
    names: tuple[str, ...]
    version: int
    statements: tuple[str, ...]


@dataclass(frozen=True)
class _Checked:
    """What the walk checked before the open: the folder's handle, and the identities of folder and file."""

    folder_fd: int
    folder: Path
    folder_id: tuple[int, int]
    database_id: tuple[int, int]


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
    interrupted = "an earlier reset of it was interrupted"


class _Reset(Exception):
    """Positive evidence of damage, with the identity of the file it was found in, if known."""

    def __init__(self, reason: _ResetReason, file_id: tuple[int, int] | None = None) -> None:
        super().__init__(reason.value)
        self.reason = reason
        self.file_id = file_id


_UNAVAILABLE_MESSAGES = {
    StateUnavailableReason.locked: "is locked by another process",
    StateUnavailableReason.read_only: "can't be written",
    StateUnavailableReason.io_error: "can't be opened",
    StateUnavailableReason.check_timeout: "took longer than its integrity check's deadline",
}
_LINKED = "is a link or not a regular file or folder"
_HARD_LINKED = "has another hard link"
_NOT_OWNED = "isn't owned by this user"
_CHANGED = "changed between its check and its use"
_SHARED_FILE = "may be read or written by group or others"
_ACL_FILE = "carries an access-control entry that grants another user or a group access, or can't be checked"
_SHARED_FOLDER = "may be written by group or others, or carries an access-control entry that grants that"
_OPEN_FOLDER = "may be used by group or others, or carries an access-control entry that grants that"
# The fix each refusal names (b1, lead rulings): by location, offending files only in the project.
_FIX_IN_PROJECT = (
    "Remove these files from .benchhand/: {names}. benchhand rebuilds them; keep the rest of .benchhand/."
)
_FIX_IN_PROJECT_FOLDER = (
    "Remove group and other write access, and any access-control entry that grants write, from .benchhand/."
)
_FIX_MACHINE = "Remove the benchhand state folder ({kind}); benchhand rebuilds it."


def _finding(location: _Location, severity: Severity, code: str, shown: str, message: str) -> Finding:
    fields = {"code": code, "severity": severity, "subject": _SUBJECT, "message": message}
    if location.in_project:
        fields["path"] = shown
    return Finding.model_validate(fields)


def _bare_refusal(reason: StateUnavailableReason, code: str, message: str) -> _Refusal:
    """A refusal before any location is known; it names no path at all."""
    finding = Finding.model_validate(
        {"code": code, "severity": Severity.error, "subject": _SUBJECT, "message": message}
    )
    return _Refusal(reason, finding)


def _unavailable(location: _Location, reason: StateUnavailableReason, shown: str) -> _Refusal:
    message = (
        f"{_where(location, shown)} {_UNAVAILABLE_MESSAGES[reason]}; the work runs without the database."
    )
    return _Refusal(reason, _finding(location, Severity.info, "state.unavailable", shown, message))


def _path_refused(location: _Location, shown: str, why: str = _LINKED) -> _Refusal:
    message = f"{_where(location, shown)} {why}, so it wasn't used."
    finding = _finding(location, Severity.error, "storage.path_refused", shown, message)
    return _Refusal(StateUnavailableReason.path_refused, finding)


def _state_unsafe(location: _Location, shown: str, why: str = _LINKED) -> _Refusal:
    message = f"{_where(location, shown)} {why}, so the database wasn't opened."
    finding = _finding(location, Severity.error, "storage.state_unsafe", shown, message)
    return _Refusal(StateUnavailableReason.state_unsafe, finding)


def _fixed(location: _Location, shown: str, why: str, fix: str) -> _Refusal:
    """`storage.state_unsafe` with the fix for its location (b1). Nothing was narrowed or stripped, so the same
    refusal repeats on every open until the fix is made (C3, Q12)."""
    message = f"{_where(location, shown)} {why}, so the database wasn't opened. {fix}"
    finding = _finding(location, Severity.error, "storage.state_unsafe", shown, message)
    return _Refusal(StateUnavailableReason.state_unsafe, finding)


def _machine_fix(location: _Location) -> str:
    return _FIX_MACHINE.format(kind=f"state subfolder {'/'.join(location.folder)}")


def _unsafe_file(location: _Location, folder_fd: int, name: str, why: str) -> _Refusal:
    """The refusal of the state file `name`: in the project it lists every offending state file that exists, by
    its name in `.benchhand/`, and nothing else; outside it, it names the state subfolder."""
    if not location.in_project:
        return _fixed(location, location.shown(name), why, _machine_fix(location))
    names = ", ".join(_offending(location, folder_fd)) or name
    return _fixed(location, location.shown(name), why, _FIX_IN_PROJECT.format(names=names))


def _state_names(location: _Location) -> tuple[str, ...]:
    base = location.name
    return (base, *(base + suffix for suffix in _SIDECAR_SUFFIXES), base + _INTENT_SUFFIX)


def _offending(location: _Location, folder_fd: int) -> list[str]:
    """The state files that exist and fail their check, in order; an absent name is never listed (b1)."""
    offending: list[str] = []
    for name in _state_names(location):
        try:
            found = os.stat(name, dir_fd=folder_fd, follow_symlinks=False)
        except FileNotFoundError:
            continue
        except OSError:
            offending.append(name)  # it exists but can't be checked
            continue
        try:
            refused = _file_reason(location, folder_fd, name, found) is not None
        except OSError:
            refused = True
        if refused:
            offending.append(name)
    return offending


def _file_reason(location: _Location, folder_fd: int, name: str, found: os.stat_result) -> str | None:
    """Why the state file `name`, `found` by a no-follow `fstatat`, is refused, None if it passes: regular, one
    link, this user's, no group or other bit, and no ACL entry granting anyone else any access (FR-065, Q4), and
    then the primitive's own `STATE` leaf check through `Folder.entry(STATE)`'s route (`_entries.acquire`: kind,
    owner, mode, links, ACL, mount, identity; ruling 2), whose reason it gives. An `OSError` of the check's own
    open propagates to the caller's guard: unchecked is never passed."""
    if not stat.S_ISREG(found.st_mode):
        return _LINKED
    if found.st_nlink > 1:
        return _HARD_LINKED
    if found.st_uid != os.geteuid():
        return _NOT_OWNED
    if found.st_mode & _GROUP_OR_OTHER:
        return _SHARED_FILE
    fd = os.open(name, os.O_RDONLY | os.O_NONBLOCK | _NO_FOLLOW, dir_fd=folder_fd)
    try:
        if _identity(os.fstat(fd)) != _identity(found):
            return _CHANGED
        if ancestry._leaf_acl(fd, found, True) is not None:
            return _ACL_FILE
    finally:
        os.close(fd)
    return _primitive_reason(location, folder_fd, name, found)


def _primitive_reason(location: _Location, folder_fd: int, name: str, found: os.stat_result) -> str | None:
    """The primitive's `STATE` refusal of `name` in the walked folder, None when it passes the same file."""
    chain = location.chain
    if _identity(os.fstat(chain.fd)) != _identity(os.fstat(folder_fd)):
        return _CHANGED  # the walked chain must hold the very folder checked here
    try:
        got = _entries.acquire(_entries.Place(chain), name, Kind.FILE, Need.STATE, Trust.WRITER)
    except EntryRefused as refused:
        return refused.why
    if not isinstance(got, Entry):
        return _CHANGED  # gone between the two checks
    with got:
        return None if _identity(got.found) == _identity(found) else _CHANGED


def _foreign_project(location: _Location, why: str) -> _Refusal:
    shown = location.shown()
    message = f"{_where(location, shown)} {why}, so it was left unread."
    finding = _finding(location, Severity.info, "state.foreign_project", shown, message)
    return _Refusal(StateUnavailableReason.foreign_project, finding)


def _check_skipped(location: _Location) -> Finding:
    shown = location.shown(location.name)
    message = (
        f"{_where(location, shown)} is past its integrity check's page budget, so the check was skipped."
    )
    return _finding(location, Severity.info, "state.check_skipped", shown, message)


def _database_reset(location: _Location, reason: _ResetReason) -> Finding:
    shown = location.shown(location.name)
    message = f"{_where(location, shown)} was replaced by a fresh database, because {reason.value}."
    return _finding(location, Severity.info, "state.database_reset", shown, message)


def _where(location: _Location, shown: str) -> str:
    """How a message names `shown`: the project path, or a name in the state subfolder named by its hex."""
    if location.in_project:
        return shown
    subfolder = "/".join(location.folder)
    name = shown[len(subfolder) + 1 :]
    return f"{name} in state subfolder {subfolder}" if name else f"State subfolder {subfolder}"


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
    """Only a corrupt or not-a-database code is evidence for a reset; every other code leaves the file be."""
    extended = getattr(exc, "sqlite_errorcode", None)
    primary = extended & 0xFF if isinstance(extended, int) else None
    shown = location.shown(location.name)
    if primary in _DAMAGED_CODES:
        return _Reset(_ResetReason.unreadable)
    if primary in _BUSY_CODES:
        return _unavailable(location, StateUnavailableReason.locked, shown)
    if primary in _READ_ONLY_CODES:
        return _unavailable(location, StateUnavailableReason.read_only, shown)
    if primary == _INTERRUPTED:
        return _unavailable(location, StateUnavailableReason.check_timeout, shown)
    # SQLITE_CANTOPEN, SQLITE_IOERR and the rest say nothing about the file's bytes.
    return _unavailable(location, StateUnavailableReason.io_error, shown)


# Opening.


def _open(location: _Location, tables: _Tables, limits: StateLimits) -> StateOpening:
    """Walk to the database's folder once, and keep its handle, and the folders above it, for every check, the
    open and a reset. Every change in the folder runs under `ancestry.mutating`: a folder another local user could
    change gives `storage.ancestry_unprotected`, and nothing is opened."""
    findings: list[Finding] = []
    try:
        root = _walk(location)
    except _Refusal as refusal:
        return StateOpening(StateUnavailable(refusal.reason), (refusal.finding,))
    except ancestry.Breach as breach:
        return _unprotected(location, breach, findings)
    try:
        return _open_in(replace(location, held=root.held), root.fd, tables, limits, findings)
    except _Refusal as refusal:
        return StateOpening(StateUnavailable(refusal.reason), (*findings, refusal.finding))
    except ancestry.Breach as breach:
        return _unprotected(location, breach, findings)
    finally:
        root.close()


def _unprotected(location: _Location, breach: ancestry.Breach, findings: list[Finding]) -> StateOpening:
    finding = path_refusal(breach, in_project=location.in_project).finding
    return StateOpening(StateUnavailable(StateUnavailableReason.path_refused), (*findings, finding))


def _open_in(
    location: _Location, folder_fd: int, tables: _Tables, limits: StateLimits, findings: list[Finding]
) -> StateOpening:
    """One attempt, and after a reset one more on the fresh file (FR-041)."""
    for attempt in range(2):
        try:
            connection, notes = _attempt(location, folder_fd, tables, limits)
        except _Reset as reset:
            if attempt:
                raise _unavailable(
                    location, StateUnavailableReason.io_error, location.shown(location.name)
                ) from None
            _reset(location, folder_fd, reset.file_id, limits)
            findings.append(_database_reset(location, reset.reason))
            continue
        path = location.anchor.joinpath(*location.folder, location.name)
        return StateOpening(StateDatabase(connection, path, tables.names), (*findings, *notes))
    raise AssertionError("unreachable: the second attempt returns or raises")


def _attempt(
    location: _Location, folder_fd: int, tables: _Tables, limits: StateLimits
) -> tuple[sqlite3.Connection, tuple[Finding, ...]]:
    """A checked open, then its preparation; it raises `_Reset` only on affirmative damage (FR-041)."""
    connection, file_id = _shared_open(location, folder_fd, limits)
    try:
        # WAL, the version stamp and the schema write change the file and make its sidecars: a mutation like any
        # other, so the chain is checked again before it (FR-063).
        with ancestry.mutating(location.chain):
            notes = _prepared(location, connection, tables, limits)
    except _Reset as reset:
        if reset.reason is _ResetReason.integrity:
            _confirm_damage(location, folder_fd, file_id, limits)
        raise _Reset(reset.reason, file_id) from None
    except ancestry.Breach:  # refused before `_prepared` took the connection: close it here
        connection.close()
        raise
    return connection, notes


def _shared_open(
    location: _Location, folder_fd: int, limits: StateLimits
) -> tuple[sqlite3.Connection, tuple[int, int]]:
    """Every check, the write probe, the open and the second check, under the folder's shared lock.

    A reset holds the lock exclusively from its check to the fresh file's create, so no opener checks or
    opens a name while a reset is deleting or making it.
    """
    with _folder_lock(location, folder_fd, fcntl.LOCK_SH, limits), ancestry.mutating(location.chain):
        if location.project_file is not None:
            _claim_subfolder(location, folder_fd, location.project_file, limits)
        if _intent_present(location, folder_fd):
            raise _Reset(_ResetReason.interrupted)  # completed under the exclusive lock, never reopened (C8)
        file_id = _database_file(location, folder_fd)
        _check_sidecars(location, folder_fd)
        _prove_writable(location, folder_fd, file_id)
        folder = location.physical  # the checked chain's own names, never the path as given (FR-063)
        checked = _Checked(folder_fd, folder, _identity(os.fstat(folder_fd)), file_id)
        try:
            connection = _connect(location, checked, limits)
        except sqlite3.Error as exc:
            outcome = _sqlite_outcome(location, exc)
            raise (_Reset(outcome.reason, file_id) if isinstance(outcome, _Reset) else outcome) from None
    return connection, file_id


@contextmanager
def _folder_lock(location: _Location, folder_fd: int, operation: int, limits: StateLimits) -> Iterator[None]:
    """`fcntl.flock` on the walked folder's handle, waited for up to the busy timeout, then released."""
    shown = location.shown(location.name)
    deadline = time.monotonic() + limits.busy_timeout_s
    while True:
        try:
            fcntl.flock(folder_fd, operation | fcntl.LOCK_NB)
            break
        except BlockingIOError:
            if time.monotonic() >= deadline:
                raise _unavailable(location, StateUnavailableReason.locked, shown) from None
            time.sleep(_LOCK_POLL_S)
        except OSError:
            raise _unavailable(location, StateUnavailableReason.io_error, shown) from None
    try:
        yield
    finally:
        fcntl.flock(folder_fd, fcntl.LOCK_UN)


def _prove_writable(location: _Location, folder_fd: int, file_id: tuple[int, int]) -> None:
    """Open `state.sqlite` read-write through the handle and close it, before SQLite can decide a reset.

    SQLite's `mode=rw` falls back to read-only on a write-protected file, and a WAL file then still reads
    as WAL, so a read-only database with another version would otherwise be reset. Here it is unavailable.
    """
    shown = location.shown(location.name)
    with _guard(location, shown):
        fd = os.open(location.name, os.O_RDWR | os.O_NONBLOCK | _NO_FOLLOW, dir_fd=folder_fd)
        try:
            same = _identity(os.fstat(fd)) == file_id
        finally:
            os.close(fd)
    if not same:
        raise _path_refused(location, shown, _CHANGED)


def _prepared(
    location: _Location, connection: sqlite3.Connection, tables: _Tables, limits: StateLimits
) -> tuple[Finding, ...]:
    """`_prepare`, with the connection closed on any failure and an SQLite error mapped to its outcome."""
    try:
        return _prepare(location, connection, tables, limits)
    except BaseException as exc:
        connection.close()
        if isinstance(exc, sqlite3.Error):
            raise _sqlite_outcome(location, exc) from None
        raise


def _confirm_damage(
    location: _Location, folder_fd: int, file_id: tuple[int, int], limits: StateLimits
) -> None:
    """A failed `quick_check` is damage only if it fails again on a fresh connection and the whole file
    reads back through the handle. SQLite reports some read failures as diagnostic rows, so a row alone
    could turn an I/O error into a reset; such a file is unavailable instead.
    """
    shown = location.shown(location.name)
    connection, again = _shared_open(location, folder_fd, limits)
    try:
        if again != file_id:
            raise _path_refused(location, shown, _CHANGED)
        with ancestry.mutating(location.chain):
            rows = _check_rows(connection, limits)
    except sqlite3.Error as exc:
        outcome = _sqlite_outcome(location, exc)
        if isinstance(outcome, _Reset):
            return
        raise outcome from None
    finally:
        connection.close()
    if rows is None or rows == [("ok",)]:
        raise _unavailable(location, StateUnavailableReason.io_error, shown)
    _read_whole(location, folder_fd, file_id)


def _read_whole(location: _Location, folder_fd: int, file_id: tuple[int, int]) -> None:
    """Read `state.sqlite` end to end through the handle; an OSError leaves the database unavailable."""
    shown = location.shown(location.name)
    with _guard(location, shown):
        fd = os.open(location.name, os.O_RDONLY | os.O_NONBLOCK | _NO_FOLLOW, dir_fd=folder_fd)
        try:
            if _identity(os.fstat(fd)) != file_id:
                raise _path_refused(location, shown, _CHANGED)
            while os.read(fd, _READ_CHUNK):
                pass
        finally:
            os.close(fd)


def _reset(location: _Location, folder_fd: int, file_id: tuple[int, int] | None, limits: StateLimits) -> None:
    """Under the folder's exclusive lock (C8): plan again, persist the intent first, unlink the database and then
    its sidecars, create the fresh file, then remove the intent. A stop anywhere leaves the intent, and the next
    open completes the reset instead of reopening what is left."""
    with _folder_lock(location, folder_fd, fcntl.LOCK_EX, limits), ancestry.mutating(location.chain):
        _remove_database(location, folder_fd, file_id)
        _database_file(location, folder_fd)
        _synced(location, folder_fd)
        intent = location.name + _INTENT_SUFFIX
        with _guard(location, location.shown(intent)):
            try:
                os.unlink(intent, dir_fd=folder_fd)
            except FileNotFoundError:
                pass  # a stop after the unlink and before the sync: nothing left to remove
        _synced(location, folder_fd)


def _synced(location: _Location, folder_fd: int) -> None:
    with _guard(location, location.shown()):
        os.fsync(folder_fd)


def _intent_present(location: _Location, folder_fd: int) -> bool:
    """Whether an interrupted reset left its intent; one that fails the state file rules refuses (C8)."""
    intent = location.name + _INTENT_SUFFIX
    with _guard(location, location.shown(intent)):
        try:
            _existing_file(location, folder_fd, intent, _state_unsafe)
        except FileNotFoundError:
            return False
    return True


def _write_intent(location: _Location, folder_fd: int) -> None:
    """The reset intent, created `O_EXCL` at exactly 0600 and synced with its folder before any deletion."""
    intent = location.name + _INTENT_SUFFIX
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NO_FOLLOW
    with _guard(location, location.shown(intent)):
        fd = os.open(intent, flags, _PRIVATE_FILE, dir_fd=folder_fd)
        try:
            os.fchmod(fd, _PRIVATE_FILE)
            os.fsync(fd)
        finally:
            os.close(fd)
    _synced(location, folder_fd)


def _connect(location: _Location, checked: _Checked, limits: StateLimits) -> sqlite3.Connection:
    path = checked.folder / location.name
    connection = sqlite3.connect(
        f"file:{quote(os.fsdecode(path))}?mode=rw",
        uri=True,
        timeout=limits.busy_timeout_s,
        isolation_level=None,
    )
    try:
        _confirm(location, checked, connection)
    except BaseException:
        connection.close()
        raise
    return connection


def _confirm(location: _Location, checked: _Checked, connection: sqlite3.Connection) -> None:
    """FR-063's second check, after the open: the same folder and file, and SQLite names the checked path.

    The file is looked up again without following a link, both relative to the walked folder's handle and
    by its path, and the folder by its path; each device and inode must be the one recorded before the
    open. FR-063 (spec.md:751) leaves out exactly one thing: a swap by another process of the same user
    after this second check, SQLite's own later opens of the sidecars by path included. That is outside
    the constitution's single-user threat model, and nothing here guards against it.
    """
    shown = location.shown(location.name)
    path = checked.folder / location.name
    listed = os.path.join(os.path.realpath(checked.folder), location.name)
    try:
        by_handle = _identity(os.stat(location.name, dir_fd=checked.folder_fd, follow_symlinks=False))
        by_path = _identity(os.lstat(path))
        folder = _identity(os.lstat(checked.folder))
    except OSError:
        raise _path_refused(location, shown, _CHANGED) from None
    same_file = by_handle == checked.database_id and by_path == checked.database_id
    if not same_file or folder != checked.folder_id or _main_file(connection) != listed:
        raise _path_refused(location, shown, _CHANGED)


def _walk(location: _Location) -> SafeRoot:
    """The database's folder, reached by `storage.paths`' no-follow walk: from the project anchor to its `state`
    root, or from the state anchor to this project's subfolder, each absent folder made on the way (FR-063).
    The root, which holds every folder from `/` down, is the caller's to close."""
    with _guard(location, location.shown()):
        root = _state_root(location)
    if isinstance(root, PathRefusal):
        if root.finding.code == ancestry.ANCESTRY_UNPROTECTED:
            raise _Refusal(StateUnavailableReason.path_refused, root.finding)
        raise _path_refused(location, "/".join(root.parts) or location.shown())
    try:
        _own_folder(location, root)
    except BaseException:
        root.close()
        raise
    return root


def _state_root(location: _Location) -> SafeRoot | PathRefusal:
    if location.in_project:
        with ProjectAnchor.open(ProjectLayout(location.anchor)) as project:
            return project.root(RootName.state, create=True)
    anchor = StateAnchor.open(location.opened or location.anchor)
    if isinstance(anchor, PathRefusal):
        return anchor
    with anchor:
        (subfolder,) = location.folder
        return anchor.subfolder(subfolder, create=True)


def _own_folder(location: _Location, root: SafeRoot) -> None:
    """The database's folder is this user's and passes its location's rule, never repaired (C3, Q15): the
    in-project `.benchhand/` refuses group or other write and an ACL write grant, and allows read and search; the
    state subfolder outside the project refuses any group or other bit and any ACL grant (FR-065)."""
    shown = location.shown()
    found = os.fstat(root.fd)
    ancestry.check(root.held)  # an unprotected chain gives its own ancestry finding first
    fix = _FIX_IN_PROJECT_FOLDER if location.in_project else _machine_fix(location)
    if found.st_uid != os.geteuid():
        raise _fixed(location, shown, _NOT_OWNED, fix)
    if location.in_project:
        why, bits, any_grant = _SHARED_FOLDER, _GROUP_OR_OTHER_WRITE, False
    else:
        why, bits, any_grant = _OPEN_FOLDER, _GROUP_OR_OTHER, True
    if found.st_mode & bits or ancestry._leaf_acl(root.fd, found, any_grant) is not None:
        raise _fixed(location, shown, why, fix)


def _existing_file(
    location: _Location, folder_fd: int, name: str, not_regular: Callable[[_Location, str], _Refusal]
) -> os.stat_result:
    """The file `name` in the folder, by fstatat(AT_SYMLINK_NOFOLLOW): regular, one link, this user's, no group
    or other bit and no ACL grant (FR-063, FR-065). A file that fails is refused with its location's fix and never
    narrowed (C3). Raises FileNotFoundError if absent.
    """
    shown = location.shown(name)
    found = os.stat(name, dir_fd=folder_fd, follow_symlinks=False)
    if not stat.S_ISREG(found.st_mode):
        raise not_regular(location, shown)
    why = _file_reason(location, folder_fd, name, found)
    if why is not None:
        raise _unsafe_file(location, folder_fd, name, why)
    return found


def _claim_subfolder(location: _Location, folder_fd: int, project_file: str, limits: StateLimits) -> None:
    """Record the project path in a new, empty subfolder, or refuse one that isn't this project's (FR-042).

    A subfolder whose marker is absent or empty is claimed only if it holds nothing else: state with no
    record of its project is never adopted.
    """
    shown = location.shown(project_file)
    with _guard(location, shown):
        entries = set(os.listdir(folder_fd))
        exists = project_file in entries
        if exists:
            _existing_file(location, folder_fd, project_file, _path_refused)
            recorded = _read_marker(location, folder_fd, project_file, limits.max_path_bytes + 1)
            if recorded == location.project:
                return
            if recorded:
                raise _foreign_project(location, "records another project's path")
        if entries - {project_file}:
            raise _foreign_project(location, "holds state but no record of its project")
        _write_marker(location, folder_fd, project_file, exists)


def _read_marker(location: _Location, folder_fd: int, name: str, limit: int) -> bytes:
    fd = os.open(name, os.O_RDONLY | os.O_NONBLOCK | _NO_FOLLOW, dir_fd=folder_fd)
    with os.fdopen(fd, "rb") as file:
        _one_regular_file(location, os.fstat(fd), name)
        return file.read(limit)


def _write_marker(location: _Location, folder_fd: int, name: str, exists: bool) -> None:
    """Create the marker with O_EXCL, or fill the empty one a stopped create left."""
    flags = os.O_WRONLY | os.O_NONBLOCK | _NO_FOLLOW | (0 if exists else os.O_CREAT | os.O_EXCL)
    fd = os.open(name, flags, _PRIVATE_FILE, dir_fd=folder_fd)
    with os.fdopen(fd, "wb") as file:
        _one_regular_file(location, os.fstat(fd), name)
        if not exists:
            os.fchmod(fd, _PRIVATE_FILE)  # exactly 0600: the create's mode passes through the umask (FR-065)
        file.write(location.project)


def _one_regular_file(location: _Location, found: os.stat_result, name: str) -> None:
    """The check of an opened handle: still a regular file with one link."""
    if not stat.S_ISREG(found.st_mode) or found.st_nlink > 1:
        raise _state_unsafe(location, location.shown(name), _HARD_LINKED)


def _database_file(location: _Location, folder_fd: int) -> tuple[int, int]:
    """Create `state.sqlite` with O_EXCL through the folder handle, or check the one there; its identity.

    A file this create made is this process's by construction; any name already there, whatever put it
    there, goes through every check of an existing file.
    """
    shown = location.shown(location.name)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NO_FOLLOW
    with _guard(location, shown):
        try:
            fd = os.open(location.name, flags, _PRIVATE_FILE, dir_fd=folder_fd)
        except FileExistsError:
            return _identity(_existing_file(location, folder_fd, location.name, _path_refused))
        try:
            os.fchmod(fd, _PRIVATE_FILE)  # exactly 0600: the create's mode passes through the umask (FR-065)
            return _identity(os.fstat(fd))
        finally:
            os.close(fd)


def _check_sidecars(location: _Location, folder_fd: int) -> None:
    for suffix in _SIDECAR_SUFFIXES:
        name = location.name + suffix
        with _guard(location, location.shown(name)):
            try:
                _existing_file(location, folder_fd, name, _state_unsafe)
            except FileNotFoundError:
                continue


def _main_file(connection: sqlite3.Connection) -> str:
    return next(str(file) for _, name, file in connection.execute("PRAGMA database_list") if name == "main")


def _identity(found: os.stat_result) -> tuple[int, int]:
    return (found.st_dev, found.st_ino)


def _prepare(
    location: _Location, connection: sqlite3.Connection, tables: _Tables, limits: StateLimits
) -> tuple[Finding, ...]:
    """WAL, the version, the integrity check, then the schema in one write that also proves the file writable."""
    if connection.execute("PRAGMA journal_mode=WAL").fetchone()[0] != "wal":
        raise sqlite3.OperationalError("the database can't use WAL")
    # The version first: a file this benchhand can't read is replaced without a full scan.
    if connection.execute("PRAGMA user_version").fetchone()[0] not in (0, tables.version):
        raise _Reset(_ResetReason.version)
    notes = _quick_check(location, connection, limits)
    connection.execute("BEGIN IMMEDIATE")
    try:
        _settle_schema(connection, tables)
        connection.execute("COMMIT")
    finally:
        if connection.in_transaction:
            connection.execute("ROLLBACK")
    return notes


def _quick_check(
    location: _Location, connection: sqlite3.Connection, limits: StateLimits
) -> tuple[Finding, ...]:
    """The integrity check, or a note that the file is past its page budget; a failed check is `_Reset`."""
    rows = _check_rows(connection, limits)
    if rows is None:
        return (_check_skipped(location),)
    if rows == _TIMED_OUT:
        raise _unavailable(location, StateUnavailableReason.check_timeout, location.shown(location.name))
    if rows != [("ok",)]:
        raise _Reset(_ResetReason.integrity)
    return ()


def _check_rows(connection: sqlite3.Connection, limits: StateLimits) -> list[tuple[str]] | None:
    """`PRAGMA quick_check`'s rows, None past the page budget, or `_TIMED_OUT` past the deadline.

    The deadline is cooperative: SQLite's progress handler stops the scan with SQLITE_INTERRUPT, and the
    elapsed time is looked at again when the PRAGMA returns. The page budget bounds the scan's size first.
    """
    if connection.execute("PRAGMA page_count").fetchone()[0] > limits.quick_check_max_pages:
        return None
    deadline = time.monotonic() + limits.quick_check_s
    connection.set_progress_handler(lambda: time.monotonic() > deadline, _PROGRESS_STEPS)
    try:
        rows = connection.execute("PRAGMA quick_check").fetchall()
    finally:
        connection.set_progress_handler(None, 0)
    return _TIMED_OUT if time.monotonic() > deadline else rows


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


def _remove_database(location: _Location, folder_fd: int, file_id: tuple[int, int] | None) -> None:
    """Plan again, persist the intent, then delete the inspected database and then its sidecars, by unlinkat
    through the walked handle (C8).

    The file under the name must still be the one the open inspected: another file there, such as a fresh
    database another opener made after its own reset, is refused and nothing is deleted. With an intent already
    present (`file_id` None), an interrupted reset is completed: what is left is reset work, never an input. The
    caller holds the folder's exclusive lock, so no opener uses a name between this check and the fresh create.
    """
    shown = location.shown(location.name)
    resuming = _intent_present(location, folder_fd)
    with _guard(location, shown):
        try:
            found = _identity(os.stat(location.name, dir_fd=folder_fd, follow_symlinks=False))
        except FileNotFoundError:
            found = None
    if not resuming and (file_id is None or found != file_id):
        raise _path_refused(location, shown, _CHANGED)
    _check_sidecars(location, folder_fd)
    if not resuming:
        _write_intent(location, folder_fd)
    for name in (location.name, *(location.name + suffix for suffix in _SIDECAR_SUFFIXES)):
        with _guard(location, location.shown(name)), suppress(FileNotFoundError):
            os.unlink(name, dir_fd=folder_fd)
    _synced(location, folder_fd)
