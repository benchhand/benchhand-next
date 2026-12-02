# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The flow commits on disk, under `.benchhand/flow/` (spec 001, FR-061, research R17; spec 003, FR-070).

`commits/<DR-NNN>/` is one commit, published by the no-replace rename of an assembly folder
`commits/.assembly-<token>/`. It holds, in spec 003's bundle manifest (`record/bundle-manifest`):

- `files`, the sha256 of each file it holds by its path in the commit: `parent`, and each target's new text at
  the target's own project-relative path, the decision file's first;
- `inputs`, each target's base sha256 as the caller read it; a target that was absent has none.

`parent` holds the id of the last settled commit the caller read, or nothing before the first commit.
`commits/<DR-NNN>.done` and `commits/<DR-NNN>.superseded` settle a commit. After `.done`, the files a swap set
aside move to `settled/<DR-NNN>/`, at their own paths. Every folder this module makes is mode 0700 and every
file 0600: `.benchhand/flow/` is machine data of this user only.
"""

from __future__ import annotations

import contextlib
import os
import re
import secrets
import shutil
import stat
import time
from collections.abc import Iterator
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

import pydantic
from benchhand_contracts.models.record.bundle_manifest_schema import (
    BenchhandSealedBundleManifestManifestJson as BundleManifest,
)

from benchhand_core.flow.files import confined_walk, read_confined, sha256_hex
from benchhand_core.record import documents
from benchhand_core.record.store import DECISION_FILE, FolderWalk
from benchhand_core.storage.bundles import rename_noreplace
from benchhand_core.storage.layout import ProjectLayout

FOLDER_MODE = 0o700
FILE_MODE = 0o600
SETTLED_RETENTION_DAYS = 14  # STUB(bhn-5gsb): flow.settled_retention_days, the registry's entry (ADR-0024)
ASSEMBLY_AGE_SECONDS = 60  # an assembly folder older than this was left by a crash
MANIFEST = "manifest.json"
PARENT = "parent"

_ASSEMBLY = ".assembly-"
_COMMIT = re.compile(r"DR-[0-9]{3}")
_MARKER = re.compile(r"(?P<id>DR-[0-9]{3})\.(?P<state>done|superseded)")
_NEW_FILE = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC
_SECONDS_PER_DAY = 86_400


class CommitState(StrEnum):
    unsettled = "unsettled"
    done = "done"
    superseded = "superseded"


@dataclass(frozen=True)
class Commit:
    """One commit: its decision id, its parent, and each target's new text and base sha256 (None when the
    target was absent). `texts` holds the decision file first, then each effect in write order."""

    decision_id: str
    parent: str | None
    texts: dict[str, str]
    base: dict[str, str | None]

    @property
    def targets(self) -> tuple[str, ...]:
        return tuple(self.texts)

    @property
    def decision_path(self) -> str:
        return self.targets[0]

    def new_sha256(self, path: str) -> str:
        return sha256_hex(self.texts[path].encode("utf-8"))


class CommitDamagedError(Exception):
    """A published commit whose files don't match its manifest; machine data nobody edits by hand."""


def number(decision_id: str) -> int:
    return int(decision_id.removeprefix("DR-"))


def decision_id(value: int) -> str:
    if not 1 <= value <= 999:
        raise ValueError("a decision id is DR-001 to DR-999")
    return f"DR-{value:03d}"


def flow_path(root: Path, *parts: str) -> str:
    """The project-relative path of `parts` under `.benchhand/flow/`."""
    return "/".join((_flow(root), *parts))


def _flow(root: Path) -> str:
    return ProjectLayout(root).flow.relative_to(root).as_posix()


def _own_folders(root: Path, walk: FolderWalk) -> None:
    """Make `.benchhand/flow/` and every folder `walk` holds below it private."""
    for fd in walk.fds[_flow(root).count("/") + 1 :]:
        os.fchmod(fd, FOLDER_MODE)


@contextlib.contextmanager
def _folder(root: Path, *parts: str, create: bool = True) -> Iterator[int]:
    """The folder `.benchhand/flow/<parts>`, reached without following a link; a folder it makes is private."""
    with confined_walk(root, flow_path(root, *parts, "entry"), create=create) as walk:
        if create:
            _own_folders(root, walk)
        yield walk.folder


def _listing(root: Path, *parts: str) -> list[str]:
    return _names(root, flow_path(root, *parts))


def commit_states(root: Path) -> dict[str, CommitState]:
    """Every published commit's state, by decision id, in id order."""
    names = _listing(root, "commits")
    states = {name: CommitState.unsettled for name in names if _COMMIT.fullmatch(name)}
    for name in names:
        marker = _MARKER.fullmatch(name)
        if marker and marker["id"] in states and states[marker["id"]] is not CommitState.done:
            states[marker["id"]] = CommitState(marker["state"])
    return dict(sorted(states.items(), key=lambda item: number(item[0])))


def last_settled(states: dict[str, CommitState]) -> str | None:
    settled = [key for key, state in states.items() if state is not CommitState.unsettled]
    return settled[-1] if settled else None


def write_new_file(folder_fd: int, name: str, data: bytes, mode: int = FILE_MODE) -> None:
    """Create `name` in `folder_fd` with `data` and exactly `mode`, whatever the umask, flushed to disk. An
    existing name, a link included, gives FileExistsError and is left as it was; a failed write removes the
    file it made."""
    fd = os.open(name, _NEW_FILE, FILE_MODE, dir_fd=folder_fd)
    try:
        os.fchmod(fd, FILE_MODE)
        view = memoryview(data)
        while view:
            view = view[os.write(fd, view) :]
        os.fchmod(fd, mode)
        os.fsync(fd)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(name, dir_fd=folder_fd)
        raise
    finally:
        os.close(fd)


def _write_in(root: Path, folder: tuple[str, ...], path: str, data: bytes) -> None:
    """Write the file at `path` inside `.benchhand/flow/<folder>/`, making its folders private."""
    with confined_walk(root, flow_path(root, *folder, path)) as walk:
        _own_folders(root, walk)
        write_new_file(walk.folder, walk.name, data)
        os.fsync(walk.folder)


def _manifest(commit: Commit, parent: bytes) -> BundleManifest:
    files = {path: commit.new_sha256(path) for path in commit.targets} | {PARENT: sha256_hex(parent)}
    inputs = {path: base for path, base in commit.base.items() if base is not None}
    return BundleManifest.model_validate({"files": files, "inputs": inputs})


def assemble(root: Path, commit: Commit) -> str:
    """Write `commit` into a fresh assembly folder beside the commits, synced; give the folder's name."""
    name = f"{_ASSEMBLY}{secrets.token_hex(8)}"
    parent = (commit.parent or "").encode("utf-8")
    for path in commit.targets:
        _write_in(root, ("commits", name), path, commit.texts[path].encode("utf-8"))
    _write_in(root, ("commits", name), PARENT, parent)
    manifest = _manifest(commit, parent).model_dump_json(by_alias=True, exclude_none=True, indent=2)
    _write_in(root, ("commits", name), MANIFEST, f"{manifest}\n".encode())
    return name


def publish(root: Path, assembly: str, commit_id: str) -> None:
    """Publish the assembly folder as `commits/<commit_id>/` by the no-replace rename, the commit point. A
    taken id gives FileExistsError; the assembly, which holds nothing in force, is then removed."""
    with _folder(root, "commits") as commits:
        try:
            rename_noreplace(commits, assembly, commits, commit_id)
        except FileExistsError:
            _remove_tree(commits, assembly)
            raise
        os.fsync(commits)


def discard_assembly(root: Path, assembly: str) -> None:
    """Remove an assembly folder that wasn't published; it holds nothing in force."""
    with _folder(root, "commits") as commits:
        _remove_tree(commits, assembly)


def mark(root: Path, commit_id: str, state: CommitState) -> None:
    """Settle `commit_id` as done or superseded; marking it again is a no-op."""
    with contextlib.suppress(FileExistsError):
        _write_in(root, ("commits",), f"{commit_id}.{state.value}", b"")


def read_commit(root: Path, commit_id: str) -> Commit:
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
    try:
        parent = held.pop(PARENT, b"").decode("utf-8") or None
        texts = {path: data.decode("utf-8") for path, data in held.items()}
    except UnicodeDecodeError:
        raise CommitDamagedError("a flow commit's file isn't UTF-8 text") from None
    inputs = manifest.inputs or {}
    return Commit(commit_id, parent, texts, {path: inputs.get(path) for path in texts})


def keep_settled(root: Path, walk: FolderWalk, names: list[str], commit_id: str) -> None:
    """Move each set-aside file `names` beside `walk`'s target into `settled/<commit_id>/`, at its own path, by
    the no-replace rename, so it keeps its bytes and an open writer's later bytes. Never unlinks one."""
    for name in names:
        at = "/".join((*walk.folders, name))
        try:
            with confined_walk(root, flow_path(root, "settled", commit_id, at)) as kept:
                _own_folders(root, kept)
                walk.check_still_placed()
                rename_noreplace(walk.folder, name, kept.folder, name)
                os.fsync(kept.folder)
        except FileNotFoundError:  # moved already
            continue


def _remove_tree(folder_fd: int, name: str) -> bool:
    """Remove the folder `name` and what it holds, without following a link; where the platform can't remove
    a tree through folder handles, keep it."""
    if not shutil.rmtree.avoids_symlink_attacks:
        return False
    shutil.rmtree(name, dir_fd=folder_fd)
    return True


def _old_folders(folder_fd: int, names: list[str], before: float) -> Iterator[str]:
    for name in names:
        with contextlib.suppress(FileNotFoundError):
            status = os.stat(name, dir_fd=folder_fd, follow_symlinks=False)
            if stat.S_ISDIR(status.st_mode) and status.st_mtime < before:
                yield name


def prune(root: Path, now: float | None = None) -> tuple[str, ...]:
    """Remove each `settled/<DR-NNN>/` older than the retention period, and each assembly folder a crash
    left, only while the flow is idle: the caller holds the flock, and no commit is unsettled. Gives the
    settled folders it removed."""
    if CommitState.unsettled in commit_states(root).values():
        return ()
    now = time.time() if now is None else now
    removed: list[str] = []
    settled = [name for name in _listing(root, "settled") if _COMMIT.fullmatch(name)]
    if settled:
        with _folder(root, "settled") as folder:
            for name in _old_folders(folder, settled, now - SETTLED_RETENTION_DAYS * _SECONDS_PER_DAY):
                if _remove_tree(folder, name):
                    removed.append(name)
    assemblies = [name for name in _listing(root, "commits") if name.startswith(_ASSEMBLY)]
    if assemblies:
        with _folder(root, "commits") as folder:
            for name in _old_folders(folder, assemblies, now - ASSEMBLY_AGE_SECONDS):
                _remove_tree(folder, name)
    return tuple(removed)


def decision_at(root: Path, commit_id: str) -> str | None:
    """The path of a decision file named with the id `commit_id`, or None."""
    for name in sorted(_names(root, documents.DECISIONS_DIR)):
        match = DECISION_FILE.fullmatch(name)
        if match and match["id"] == commit_id:
            return documents.decision_path(name)
    return None


def highest_decision(root: Path) -> int:
    """The highest decision id a decision file is named with, 0 when there is none."""
    found = (DECISION_FILE.fullmatch(name) for name in _names(root, documents.DECISIONS_DIR))
    return max((number(match["id"]) for match in found if match), default=0)


def _names(root: Path, folder: str) -> list[str]:
    """The entries of the project folder `folder`, reached without following a link; none when it's absent."""
    try:
        with confined_walk(root, f"{folder}/entry", create=False) as walk:
            return os.listdir(walk.folder)
    except FileNotFoundError:
        return []
