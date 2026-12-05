# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The flow commits on disk, under `.benchhand/flow/` (spec 001, FR-061, research R17; spec 003, FR-070).

`commits/<DR-NNN>/` is one commit, published by the no-replace rename of an assembly folder
`commits/.assembly-<token>/`. It holds, in spec 003's bundle manifest (`record/bundle-manifest`):

- `files`, the sha256 of each file it holds by its path in the commit: `parent`; each target's new text at the
  target's own project-relative path, the decision file's first; and under `prior/` the bytes each effect
  target held when the call read it, which a reader takes while the commit isn't effective;
- `inputs`, each target's base sha256 as the caller read it; a target that was absent has none.

`parent` holds the id of the last settled commit the caller read, or nothing before the first commit.
`commits/<DR-NNN>/.done` and `commits/<DR-NNN>/.superseded` settle a commit. They can only be made after the
publish, inside the commit, and each counts only as a regular file, found without following a link, that holds
its commit's id and state: any other entry at either name makes the commit `conflicted`, never settled. After
`.done`, the files a swap set aside move to `settled/<DR-NNN>/`, at their own paths.

Every folder this module makes is mode 0700 and every file 0600: `.benchhand/flow/` is machine data of this
user only. Each write syncs its file and then every folder from its own up to the project folder, so the new
entries and the folders that link them are on disk before the publish and before `.done`. Every file a later
call reads back is checked against the record store's work bound before the commit is assembled.
"""

from __future__ import annotations

import contextlib
import os
import re
import secrets
import stat
import time
from collections.abc import Iterator
from dataclasses import dataclass
from enum import Enum, StrEnum, auto

import pydantic
from benchhand_contracts.models.record.bundle_manifest_schema import (
    BenchhandSealedBundleManifestManifestJson as BundleManifest,
)

from benchhand_core.flow.files import (
    FlowFileError,
    Root,
    confined_walk,
    read_confined,
    read_in,
    root_path,
    sha256_hex,
    sync_chain,
)
from benchhand_core.flow.limits import ENTRIES
from benchhand_core.record import documents
from benchhand_core.record.errors import RecordTooLargeError
from benchhand_core.record.store import DECISION_FILE, FolderWalk, byte_limit
from benchhand_core.storage import ancestry
from benchhand_core.storage.bounds import Budgets
from benchhand_core.storage.bundles import rename_noreplace
from benchhand_core.storage.layout import ProjectLayout

FOLDER_MODE = 0o700
FILE_MODE = 0o600
SETTLED_RETENTION_DAYS = ENTRIES["flow.settled_retention_days"].default
"""How many days a settled commit is kept: the default of the registry's entry `flow.settled_retention_days`."""
ASSEMBLY_AGE_SECONDS = 60  # an assembly folder older than this was left by a crash
MANIFEST = "manifest.json"
PARENT = "parent"
PRIOR = "prior"

_ASSEMBLY = ".assembly-"
_MARKING = ".marking-"  # a marker's temporary file, published at the marker's name by the no-replace rename
_COMMIT = re.compile(r"DR-[0-9]{3}")
_NEW_FILE = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC
_SECONDS_PER_DAY = 86_400


class CommitState(StrEnum):
    unsettled = "unsettled"
    done = "done"
    superseded = "superseded"
    conflicted = "conflicted"  # a marker name holds something other than its marker


SETTLED = frozenset({CommitState.done, CommitState.superseded})


@dataclass(frozen=True)
class Commit:
    """One commit: its decision id, its parent, each target's new text, and the bytes each target held when the
    call read it (None when it was absent). `texts` holds the decision file first, then each effect in write
    order."""

    decision_id: str
    parent: str | None
    texts: dict[str, str]
    prior: dict[str, bytes | None]

    @property
    def targets(self) -> tuple[str, ...]:
        return tuple(self.texts)

    @property
    def effects(self) -> tuple[str, ...]:
        return self.targets[1:]

    @property
    def base(self) -> dict[str, str | None]:
        """The base sha256 of each target, None when it was absent."""
        return {path: None if data is None else sha256_hex(data) for path, data in self.prior.items()}

    def new_sha256(self, path: str) -> str:
        return sha256_hex(self.texts[path].encode("utf-8"))


class CommitDamagedError(Exception):
    """A published commit whose files don't match its manifest; machine data nobody edits by hand."""


class MarkerConflictError(Exception):
    """A marker's name already holds something other than the marker."""

    def __init__(self, path: str) -> None:
        super().__init__("a flow commit's marker name holds something else")
        self.path = path


def number(decision_id: str) -> int:
    return int(decision_id.removeprefix("DR-"))


def decision_id(value: int) -> str:
    if not 1 <= value <= 999:
        raise ValueError("a decision id is DR-001 to DR-999")
    return f"DR-{value:03d}"


def flow_path(root: Root, *parts: str) -> str:
    """The project-relative path of `parts` under `.benchhand/flow/`."""
    return "/".join((_flow(root), *parts))


def _flow(root: Root) -> str:
    path = root_path(root)
    return ProjectLayout(path).flow.relative_to(path).as_posix()


def _own_folders(root: Root, walk: FolderWalk) -> None:
    """Make `.benchhand/flow/` and every folder `walk` holds below it private, under the choke point."""
    with ancestry.mutating(walk.held):
        for fd in walk.fds[_flow(root).count("/") + 1 :]:
            os.fchmod(fd, FOLDER_MODE)


@contextlib.contextmanager
def _folder(root: Root, *parts: str, create: bool = True) -> Iterator[FolderWalk]:
    """The folder `.benchhand/flow/<parts>`, reached without following a link; a folder it makes is private."""
    with confined_walk(root, flow_path(root, *parts, "entry"), create=create) as walk:
        if create:
            _own_folders(root, walk)
        yield walk


def _listing(root: Root, *parts: str) -> list[str]:
    return _names(root, flow_path(root, *parts))


# --- markers ------------------------------------------------------------------------------------------------


class _Marker(Enum):
    absent = auto()
    valid = auto()
    invalid = auto()


def _marker_name(state: CommitState) -> str:
    return f".{state.value}"


def _marker_bytes(commit_id: str, state: CommitState) -> bytes:
    return f"{commit_id} {state.value}\n".encode()


def _marker(walk: FolderWalk, commit_id: str, state: CommitState) -> _Marker:
    """What the marker name of `state` in the commit folder `walk` holds, found without following a link."""
    name = _marker_name(state)
    try:
        status = os.stat(name, dir_fd=walk.folder, follow_symlinks=False)
    except FileNotFoundError:
        return _Marker.absent
    if not stat.S_ISREG(status.st_mode):
        return _Marker.invalid
    try:
        data = read_in(walk.folder, name, "/".join((*walk.folders, name)))
    except (FlowFileError, RecordTooLargeError):
        return _Marker.invalid
    return _Marker.valid if data == _marker_bytes(commit_id, state) else _Marker.invalid


def marker_conflicts(root: Root, commit_id: str) -> tuple[str, ...]:
    """The paths of the marker names of `commit_id` that hold something other than their marker, or the
    commit's own path when it no longer reaches a folder; none for a commit whose markers are sound."""
    commit = flow_path(root, "commits", commit_id)
    try:
        with confined_walk(root, f"{commit}/{MANIFEST}", create=False) as walk:
            found = {state: _marker(walk, commit_id, state) for state in SETTLED}
    except (FlowFileError, FileNotFoundError):  # the commit's name holds a link, a file, or nothing now
        return (commit,)
    return tuple(
        f"{commit}/{_marker_name(state)}" for state in sorted(found) if found[state] is _Marker.invalid
    )


def _commit_state(root: Root, commit_id: str) -> CommitState:
    if marker_conflicts(root, commit_id):
        return CommitState.conflicted
    with confined_walk(root, flow_path(root, "commits", commit_id, MANIFEST), create=False) as walk:
        if _marker(walk, commit_id, CommitState.done) is _Marker.valid:
            return CommitState.done
        if _marker(walk, commit_id, CommitState.superseded) is _Marker.valid:
            return CommitState.superseded
    return CommitState.unsettled


def commit_states(root: Root) -> dict[str, CommitState]:
    """Every published commit's state, by decision id, in id order."""
    names = sorted((name for name in _listing(root, "commits") if _COMMIT.fullmatch(name)), key=number)
    return {name: _commit_state(root, name) for name in names}


def last_settled(states: dict[str, CommitState]) -> str | None:
    settled = [key for key, state in states.items() if state in SETTLED]
    return settled[-1] if settled else None


def mark(root: Root, commit_id: str, state: CommitState) -> None:
    """Settle the published `commit_id` as done or superseded, by a marker inside it; marking it again is a
    no-op. The marker's bytes go into a private temporary file in the commit folder, flushed to disk, which
    the no-replace rename then publishes at the marker's name, so a stop at any point leaves either no marker
    or a whole one. A marker name that holds anything else gives MarkerConflictError."""
    name = _marker_name(state)
    with confined_walk(root, flow_path(root, "commits", commit_id, name), create=False) as walk:
        temporary = f"{_MARKING}{secrets.token_hex(8)}"
        write_new_file(walk.held, temporary, _marker_bytes(commit_id, state))
        try:
            rename_noreplace(walk.held, temporary, walk.held, name)
        except FileExistsError:
            with ancestry.mutating(walk.held):  # benchhand's own temporary marker, never a record file
                os.unlink(temporary, dir_fd=walk.folder)
            if _marker(walk, commit_id, state) is not _Marker.valid:
                raise MarkerConflictError(flow_path(root, "commits", commit_id, name)) from None
        sync_chain(walk)


# --- writing ------------------------------------------------------------------------------------------------


def write_new_file(folder: ancestry.Held, name: str, data: bytes, mode: int = FILE_MODE) -> None:
    """Create `name` in the last folder of `folder` with `data` and exactly `mode`, whatever the umask, flushed
    to disk, under the choke point (spec 003, FR-063). An existing name, a link included, gives FileExistsError
    and is left as it was; a failed write removes the file it made."""
    with ancestry.mutating(folder):
        fd = os.open(name, _NEW_FILE, FILE_MODE, dir_fd=folder.fd)
        try:
            os.fchmod(fd, FILE_MODE)
            view = memoryview(data)
            while view:
                view = view[os.write(fd, view) :]
            os.fchmod(fd, mode)
            os.fsync(fd)
        except BaseException:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(name, dir_fd=folder.fd)
            raise
        finally:
            os.close(fd)


def _write_in(root: Root, folder: tuple[str, ...], path: str, data: bytes) -> None:
    """Write the file at `path` inside `.benchhand/flow/<folder>/`, making its folders private, and sync it
    and every folder up to the project folder."""
    with confined_walk(root, flow_path(root, *folder, path)) as walk:
        _own_folders(root, walk)
        write_new_file(walk.held, walk.name, data)
        sync_chain(walk)


def _manifest(commit: Commit, parent: bytes) -> BundleManifest:
    files = {path: commit.new_sha256(path) for path in commit.targets}
    files |= {f"{PRIOR}/{path}": sha256_hex(data) for path, data in commit.prior.items() if data is not None}
    files[PARENT] = sha256_hex(parent)
    inputs = {path: base for path, base in commit.base.items() if base is not None}
    return BundleManifest.model_validate({"files": files, "inputs": inputs})


def _manifest_bytes(commit: Commit) -> bytes:
    parent = (commit.parent or "").encode("utf-8")
    manifest = _manifest(commit, parent).model_dump_json(by_alias=True, exclude_none=True, indent=2)
    return f"{manifest}\n".encode()


def _within(path: str, data: bytes, *read_as: str) -> None:
    """Refuse `data`, shown as `path`, when it is past the work bound of any path it will be read back as."""
    for read_path in read_as:
        limit = byte_limit(read_path)
        if limit is not None and len(data) > limit.value:
            raise RecordTooLargeError(path, limit)


def check_sizes(root: Root, commit: Commit) -> None:
    """Refuse, with RecordTooLargeError, a commit holding a file a later call couldn't read back under the
    record store's work bounds: a new text at its target or in the commit, a prior copy, or the manifest."""
    stored = flow_path(root, "commits", commit.decision_id)
    for path, text in commit.texts.items():
        _within(path, text.encode("utf-8"), path, f"{stored}/{path}")
    for path, data in commit.prior.items():
        if data is not None:
            _within(path, data, f"{stored}/{PRIOR}/{path}")
    manifest = f"{stored}/{MANIFEST}"
    _within(manifest, _manifest_bytes(commit), manifest)


def assemble(root: Root, commit: Commit) -> str:
    """Write `commit` into a fresh assembly folder beside the commits, every file and folder synced; give the
    folder's name. `check_sizes` comes first."""
    name = f"{_ASSEMBLY}{secrets.token_hex(8)}"
    for path in commit.targets:
        _write_in(root, ("commits", name), path, commit.texts[path].encode("utf-8"))
    for path, data in commit.prior.items():
        if data is not None:
            _write_in(root, ("commits", name, PRIOR), path, data)
    _write_in(root, ("commits", name), PARENT, (commit.parent or "").encode("utf-8"))
    _write_in(root, ("commits", name), MANIFEST, _manifest_bytes(commit))
    return name


def publish(root: Root, assembly: str, commit_id: str) -> None:
    """Publish the assembly folder as `commits/<commit_id>/` by the no-replace rename, the commit point. A
    taken id gives FileExistsError; the assembly, which holds nothing in force, is then removed."""
    with _folder(root, "commits") as walk:
        try:
            rename_noreplace(walk.held, assembly, walk.held, commit_id)
        except FileExistsError:
            remove_tree(walk.held, assembly)
            raise
        os.fsync(walk.folder)


def discard_assembly(root: Root, assembly: str) -> None:
    """Remove an assembly folder that wasn't published; it holds nothing in force."""
    with _folder(root, "commits") as walk:
        remove_tree(walk.held, assembly)


def sync_published(root: Root, commit_id: str) -> None:
    """Sync the published commit folder `commit_id` and every folder up to the project folder, `commits/`
    among them, so its publication and any marker in it are durable before recovery replays the commit or
    accepts the marker; syncing again is harmless."""
    with confined_walk(root, flow_path(root, "commits", commit_id, MANIFEST), create=False) as walk:
        sync_chain(walk)


def read_commit(root: Root, commit_id: str) -> Commit:
    """The published commit `commit_id`, checked against its manifest."""
    base = flow_path(root, "commits", commit_id)
    raw = read_confined(root, f"{base}/{MANIFEST}")
    if raw is None:
        raise CommitDamagedError("a flow commit has no manifest")
    try:
        manifest = BundleManifest.model_validate_json(raw)
    except pydantic.ValidationError:
        raise CommitDamagedError("a flow commit's manifest doesn't meet its contract") from None
    held: dict[str, bytes] = {}
    for path, digest in manifest.files.items():
        data = read_confined(root, f"{base}/{path}")
        if data is None or sha256_hex(data) != digest:
            raise CommitDamagedError("a flow commit's file doesn't match its manifest")
        held[path] = data
    parent = held.pop(PARENT, b"")
    prior = {
        path.removeprefix(f"{PRIOR}/"): data for path, data in held.items() if path.startswith(f"{PRIOR}/")
    }
    try:
        texts = {
            path: data.decode("utf-8") for path, data in held.items() if not path.startswith(f"{PRIOR}/")
        }
        parent_id = parent.decode("utf-8") or None
    except UnicodeDecodeError:
        raise CommitDamagedError("a flow commit's file isn't UTF-8 text") from None
    return Commit(commit_id, parent_id, texts, {path: prior.get(path) for path in texts})


def keep_settled(root: Root, walk: FolderWalk, names: list[str], commit_id: str) -> None:
    """Move each set-aside file `names` beside `walk`'s target into `settled/<commit_id>/`, at its own path, by
    the no-replace rename, so it keeps its bytes and an open writer's later bytes, then sync both folders.
    Never unlinks one."""
    for name in names:
        at = "/".join((*walk.folders, name))
        try:
            with confined_walk(root, flow_path(root, "settled", commit_id, at)) as kept:
                _own_folders(root, kept)
                walk.check_still_placed()
                rename_noreplace(walk.held, name, kept.held, name)
                sync_chain(kept)
                os.fsync(walk.folder)
        except FileNotFoundError:  # moved already
            continue


# --- pruning ------------------------------------------------------------------------------------------------

_HELD_FOLDER = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC


def _remove_depth() -> int:
    """The most folders below a removed folder's own that `remove_tree` descends: the registry's
    `storage.max_walk_depth` (research R17, R18), read on each call. Past it the rest is kept, never removed
    unchecked."""
    return Budgets.from_registry().max_walk_depth


class _TooDeep(Exception):
    """A tree deeper than `_remove_depth`: the removal stops and keeps what is left."""


def remove_tree(chain: ancestry.Held, name: str) -> bool:
    """Remove the folder `name` in `chain`'s last folder and what it holds, descriptor by descriptor, never
    following a link, every unlink and `rmdir` under the choke point with the chain of the folder it changes, so
    nothing is removed from a folder below that another local user could change (spec 003, FR-063). A breach
    raises and keeps what is left; past `_remove_depth` the rest is kept and this gives False. An entry already
    gone counts as removed; any other `OSError` raises, as `shutil.rmtree` did."""
    try:
        _empty(chain, name, 0, _remove_depth())
    except _TooDeep:
        return False
    with ancestry.mutating(chain):
        try:
            os.rmdir(name, dir_fd=chain.fd)
        except FileNotFoundError:
            pass  # gone already: removed
    return True


def _empty(chain: ancestry.Held, name: str, depth: int, deepest: int) -> None:
    """Remove everything in the folder `name` of `chain`'s last folder, which is opened without following a link
    and must be the entry its no-follow `stat` found; a folder already gone holds nothing to remove."""
    if depth > deepest:
        raise _TooDeep
    try:
        found = os.stat(name, dir_fd=chain.fd, follow_symlinks=False)
        fd = os.open(name, _HELD_FOLDER, dir_fd=chain.fd)
    except FileNotFoundError:
        return
    try:
        opened = os.fstat(fd)
        if (opened.st_dev, opened.st_ino) != (found.st_dev, found.st_ino):
            raise ancestry.Breach(chain.names[chain.anchor :] + (name,), ancestry.MOVED)
        held = chain.below((fd,), (name,))
        for entry in os.listdir(fd):
            _remove_entry(held, entry, depth, deepest)
    finally:
        os.close(fd)


def _remove_entry(held: ancestry.Held, entry: str, depth: int, deepest: int) -> None:
    """Remove `entry` of the folder `held`, a folder by `_empty` then `rmdir`; one already gone is left gone."""
    try:
        status = os.stat(entry, dir_fd=held.fd, follow_symlinks=False)
        if stat.S_ISDIR(status.st_mode):
            _empty(held, entry, depth + 1, deepest)
            with ancestry.mutating(held):
                os.rmdir(entry, dir_fd=held.fd)
            return
        with ancestry.mutating(held):
            os.unlink(entry, dir_fd=held.fd)
    except FileNotFoundError:
        return


def _old_folders(folder_fd: int, names: list[str], before: float) -> Iterator[str]:
    for name in names:
        with contextlib.suppress(FileNotFoundError):
            status = os.stat(name, dir_fd=folder_fd, follow_symlinks=False)
            if stat.S_ISDIR(status.st_mode) and status.st_mtime < before:
                yield name


def prune(root: Root, now: float | None = None) -> tuple[str, ...]:
    """Remove each `settled/<DR-NNN>/` older than the retention period, and each assembly folder a crash
    left, only while the flow is idle: the caller holds the flock, and every commit is settled. Gives the
    settled folders it removed."""
    if not SETTLED.issuperset(commit_states(root).values()):
        return ()
    now = time.time() if now is None else now
    removed: list[str] = []
    settled = [name for name in _listing(root, "settled") if _COMMIT.fullmatch(name)]
    if settled:
        with _folder(root, "settled") as walk:
            for name in _old_folders(walk.folder, settled, now - SETTLED_RETENTION_DAYS * _SECONDS_PER_DAY):
                if remove_tree(walk.held, name):
                    removed.append(name)
    assemblies = [name for name in _listing(root, "commits") if name.startswith(_ASSEMBLY)]
    if assemblies:
        with _folder(root, "commits") as walk:
            for name in _old_folders(walk.folder, assemblies, now - ASSEMBLY_AGE_SECONDS):
                remove_tree(walk.held, name)
    return tuple(removed)


# --- decision ids -------------------------------------------------------------------------------------------


def decision_at(root: Root, commit_id: str) -> str | None:
    """The path of a decision file named with the id `commit_id`, or None, from the confined listing."""
    for name in sorted(_names(root, documents.DECISIONS_DIR)):
        match = DECISION_FILE.fullmatch(name)
        if match and match["id"] == commit_id:
            return documents.decision_path(name)
    return None


def decision_files(root: Root) -> tuple[str, ...]:
    """The project path of each decision file, named DR-###-<slug>.md, from the confined listing, in name order."""
    names = sorted(name for name in _names(root, documents.DECISIONS_DIR) if DECISION_FILE.fullmatch(name))
    return tuple(documents.decision_path(name) for name in names)


def highest_decision(root: Root) -> int:
    """The highest decision id a decision file is named with, 0 when there is none."""
    found = (DECISION_FILE.fullmatch(name) for name in _names(root, documents.DECISIONS_DIR))
    return max((number(match["id"]) for match in found if match), default=0)


def _names(root: Root, folder: str) -> list[str]:
    """The entries of the project folder `folder`, reached without following a link; none when it's absent."""
    try:
        with confined_walk(root, f"{folder}/entry", create=False) as walk:
            return os.listdir(walk.folder)
    except FileNotFoundError:
        return []
