# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The legacy flow-state settler (security cut S12; ADR-0026 decision 4). S13 runs it before every flow read and
write, under the project lock; S26 deletes it one release after that.

The previous release kept each flow write as a commit under `.benchhand/flow/commits/<DR-NNN>/`: a bundle manifest
(`record/bundle-manifest`) whose `files` name the decision file first, then each effect's new text, each effect's
bytes at the read under `prior/`, and `parent`; its `inputs` hold each effect's base sha256. A `.done` or
`.superseded` marker, holding `<DR-NNN> <state>\\n`, settled it, and any other entry at a marker name left it
conflicted. Its readers didn't take the record files as they stand: they ignored the decision of a commit that
wasn't in force, and walked each effect target back past what such a commit proposed. This release reads the
record files as they stand, so `settle_legacy_flow` puts in place, once, the text the old readers showed:

- a commit is in force when it is done, or unsettled with every target holding its text;
- a commit in force keeps the bytes its targets hold;
- a commit not in force gives each effect target its prior bytes where the target holds the commit's text, or is
  absent with the commit's `.flow-prev-*` or `.flow-new-*` file beside it; bytes no commit proposed are a save,
  and stand;
- the decision file of a commit not in force is removed where it holds the commit's text; other bytes there are a
  save, and stand, named in `SettleResult.kept_saves`.

It applies nothing that wasn't in effect: it is recovery, not a transition. Every file is a plain read within the
record text cap (`read_regular`). It first recovers an interrupted record transaction (`settle_journal`), so it
plans from the record as it stands, never from a transaction's partial writes. Every change, with the marker
`.benchhand/flow/legacy-settled` (`FLOW_SETTLED_MARKER`), a JSON object holding the UTC stamp, the commit ids,
the set-aside files and the kept saves, is one `RecordTransaction`, so a crash during it is rolled back; only then
is `.benchhand/flow/` renamed to `.benchhand/flow.retired-<UTC stamp>/`. A run that finds the marker only
retires, and returns the commits, set-aside files and kept saves from it, so a stop between the two never plans a
second time from the settled texts. Before either retire it syncs `.benchhand/record-txn/` itself, as the
transaction's own sync of it ignores a failure, and a failed sync raises without retiring. A crash, then a failed
sync, then a power loss is a double fault: the retired folder keeps the old state.

A commit it can't decide, one whose manifest or files are damaged, whose prior bytes don't match its `inputs`, or
that is conflicted, refuses with `flow.legacy_state_unresolved`, naming the commit and its paths, and changes
nothing beyond completing or rolling back the record's own open journal. So does a commit not in force that read
an effect target present that is now absent with no set-aside file beside it: a lost set-aside and a deletion look
the same. A process of the previous release that holds
`.benchhand/flow/.lock` refuses it with `storage.busy`.

Accepted gaps:
- The swap's set-aside files, `<target>.flow-prev-<DR-NNN>` and `<target>.flow-new-<DR-NNN>`, stay where they are.
  They hold the user's bytes, and the old design never removed one; `SettleResult.set_asides` names each one
  found so the caller can tell the user.
- An editor save that lands between the plan and the transaction's write of that file is overwritten:
  `RecordTransaction` has no compare-and-swap form. The settle runs once per project, under the project lock, in
  milliseconds.
- A decision file of a commit not in force that was renamed to another slug stays, though the old readers ignored
  it by id.
"""

from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import os
import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path

from benchhand_contracts import Finding
from benchhand_contracts.models.record.bundle_manifest_schema import (
    BenchhandSealedBundleManifestManifestJson as BundleManifest,
)

from benchhand_core.flow.findings import LEGACY_UNRESOLVED
from benchhand_core.record import documents
from benchhand_core.record.errors import RecordError
from benchhand_core.record.finding import error
from benchhand_core.record.store import (
    DECISION_FILE,
    FLOW_EFFECT_DOCUMENTS,
    FLOW_SETTLED_MARKER,
    MAX_DOCUMENT_BYTES,
    TXN_FOLDER,
    RecordTransaction,
    settle_journal,
)
from benchhand_core.storage.atomic import sync_folder
from benchhand_core.storage.inside import FileOverCapError, NotRegularFileError, read_regular
from benchhand_core.storage.layout import ProjectLayout
from benchhand_core.storage.lock import BUSY, ProjectLock

_FLOW = ".benchhand/flow"
_OLD_LOCK = f"{_FLOW}/.lock"
_MANIFEST = "manifest.json"
_PARENT = "parent"
_PRIOR = "prior/"
_CAP = MAX_DOCUMENT_BYTES.value
_COMMIT = re.compile(r"DR-[0-9]{3}")
_STAMP = re.compile(r"[0-9]{8}T[0-9]{6}Z")
_UNRESOLVED = (
    "an earlier release's flow write left this undecided, so nothing was settled; restore the named files by hand, "
    "from git or the set-aside file beside each, then delete the commit's folder"
)
_OLD_LOCK_HELD = "a process of the previous release holds the old flow lock; stop it, then try again"
_UNREADABLE_LAYOUT = (
    "an earlier release's flow folder isn't laid out as that release left it, so nothing was settled; restore it "
    "from a backup, or restore the record by hand from git and then move the folder out of the project"
)


class _State(StrEnum):
    done = "done"
    superseded = "superseded"
    unsettled = "unsettled"


@dataclass(frozen=True)
class _Commit:
    """One commit of the previous release: its id, its state, each target's new bytes (the decision file first,
    then each effect) and each effect's bytes at the read (None: absent)."""

    decision_id: str
    state: _State
    texts: dict[str, bytes]
    prior: dict[str, bytes | None]

    @property
    def decision(self) -> str:
        return next(iter(self.texts))


@dataclass(frozen=True)
class SettleResult:
    """What a settle did: the commits it read, the record paths it wrote or removed, the set-aside files it found
    and left in place, the decision files it left because they hold a save, and the project-relative path
    `.benchhand/flow/` was retired to (None: nothing to settle). A run that only retires an earlier settle names
    its commits and the retired path."""

    commits: tuple[str, ...] = ()
    changed: tuple[str, ...] = ()
    set_asides: tuple[str, ...] = ()
    kept_saves: tuple[str, ...] = ()
    retired: str | None = None


class LegacyFlowRefusedError(RecordError):
    """The settle refused and changed nothing beyond completing or rolling back the record's own open journal:
    `flow.legacy_state_unresolved`, one finding per path it names, or `storage.busy`."""

    def __init__(self, code: str, refusals: tuple[Finding, ...]) -> None:
        super().__init__(refusals[0].path or _FLOW, refusals[0].message, code=code)
        self.refusals = refusals

    def findings(self) -> list[Finding]:
        return list(self.refusals)


@dataclass(frozen=True)
class _Marker:
    """What `.benchhand/flow/legacy-settled` holds."""

    stamp: str
    commits: tuple[str, ...]
    set_asides: tuple[str, ...]
    kept_saves: tuple[str, ...]

    def text(self) -> str:
        fields = {
            "stamp": self.stamp,
            "commits": self.commits,
            "set_asides": self.set_asides,
            "kept_saves": self.kept_saves,
        }
        return json.dumps(fields) + "\n"


class _UnreadableLayoutError(Exception):
    """Reading the previous release's `.benchhand/flow/` raised an OSError before the settle wrote anything."""


class _UndecidedError(Exception):
    def __init__(self, paths: tuple[str, ...]) -> None:
        super().__init__("a legacy flow commit can't be decided")
        self.paths = paths


def has_legacy_flow_state(project_root: Path) -> bool:
    """Whether the previous release's `.benchhand/flow/commits` is there in the project at `project_root`. A probe
    that can't tell, such as on an unsearchable `.benchhand/flow/`, refuses as an unreadable layout does, with
    `flow.legacy_state_unresolved`."""
    try:
        return (ProjectLayout(project_root).flow / "commits").exists()
    except OSError:
        refusal = error(LEGACY_UNRESOLVED, _FLOW, _UNREADABLE_LAYOUT)
        raise LegacyFlowRefusedError(LEGACY_UNRESOLVED, (refusal,)) from None


def settle_legacy_flow(project_root: Path, *, lock: ProjectLock) -> SettleResult:
    """Settle the previous release's flow state of the project at `project_root`, whose project lock the caller
    holds as `lock`; a project without `.benchhand/flow/commits/` is left as it is."""
    layout = ProjectLayout(project_root)
    if not has_legacy_flow_state(project_root):
        return SettleResult()
    lock.check(project_root)
    try:
        with _old_flow_lock(layout.flow):
            settle_journal(project_root, lock)
            return _settle(project_root, layout, lock)
    except _UndecidedError as undecided:
        refusals = tuple(error(LEGACY_UNRESOLVED, path, _UNRESOLVED) for path in undecided.paths)
        raise LegacyFlowRefusedError(LEGACY_UNRESOLVED, refusals) from None
    except _UnreadableLayoutError:
        refusal = error(LEGACY_UNRESOLVED, _FLOW, _UNREADABLE_LAYOUT)
        raise LegacyFlowRefusedError(LEGACY_UNRESOLVED, (refusal,)) from None


def _settle(root: Path, layout: ProjectLayout, lock: ProjectLock) -> SettleResult:
    """Retire a settle the marker records, or plan one, write it with the marker, then retire."""
    marker = _settled_marker(root)
    if marker is not None:
        _sync_journal_folder(root)
        retired = _retire(layout, marker.stamp)
        return SettleResult(
            marker.commits, set_asides=marker.set_asides, kept_saves=marker.kept_saves, retired=retired
        )
    try:
        commits = _read_commits(layout.flow / "commits")
        changes, kept_saves = _changes(root, commits)
        set_asides = _set_asides(root, commits)
    except OSError:  # the legacy layout can't be read, such as a file at `.benchhand/flow/commits`
        raise _UnreadableLayoutError from None
    commit_ids = tuple(commit.decision_id for commit in commits)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    with RecordTransaction(root, lock=lock) as transaction:
        for path, data in changes.items():
            if data is None:
                transaction.remove(path)
            else:
                transaction.write(path, data.decode("utf-8"))
        transaction.write(FLOW_SETTLED_MARKER, _Marker(stamp, commit_ids, set_asides, kept_saves).text())
    _sync_journal_folder(root)
    return SettleResult(commit_ids, tuple(changes), set_asides, kept_saves, _retire(layout, stamp))


def _sync_journal_folder(root: Path) -> None:
    """Flush `.benchhand/record-txn/`, so the journal's rename away is on disk before `.benchhand/flow/` is retired;
    the transaction's own sync of it ignores a failure, and this one raises."""
    fd = os.open(root / TXN_FOLDER, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _settled_marker(root: Path) -> _Marker | None:
    """The marker `.benchhand/flow/legacy-settled` holds, None when it is absent."""
    try:
        data = read_regular(root / FLOW_SETTLED_MARKER, _CAP)
    except FileNotFoundError:
        return None
    except OSError:
        raise _UndecidedError((FLOW_SETTLED_MARKER,)) from None
    try:
        fields = json.loads(data)
        marker = _Marker(
            fields["stamp"],
            tuple(fields["commits"]),
            tuple(fields["set_asides"]),
            tuple(fields["kept_saves"]),
        )
        valid = _STAMP.fullmatch(marker.stamp) and all(map(_COMMIT.fullmatch, marker.commits))
        valid = valid and all(type(name) is str for name in marker.set_asides + marker.kept_saves)
        valid = valid and data == marker.text().encode()  # nothing else held
    except (ValueError, KeyError, TypeError, RecursionError):
        raise _UndecidedError((FLOW_SETTLED_MARKER,)) from None
    if not valid:
        raise _UndecidedError((FLOW_SETTLED_MARKER,))
    return marker


@contextlib.contextmanager
def _old_flow_lock(flow: Path) -> Iterator[None]:
    """Hold the previous release's `.benchhand/flow/.lock` exclusively, without waiting, when it is there."""
    if not (flow / ".lock").exists():
        yield
        return
    try:
        fd = os.open(flow / ".lock", os.O_RDWR | os.O_CLOEXEC)
    except OSError:  # a `.lock` that isn't the file the previous release made, such as a folder
        raise _UnreadableLayoutError from None
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise LegacyFlowRefusedError(BUSY, (error(BUSY, _OLD_LOCK, _OLD_LOCK_HELD),)) from None
        yield
    finally:
        os.close(fd)


# --- reading ------------------------------------------------------------------------------------------------


def _read_commits(commits: Path) -> list[_Commit]:
    """Every published commit, in id order; an assembly folder, never published, holds nothing in force."""
    names = sorted(name for name in os.listdir(commits) if _COMMIT.fullmatch(name))
    return [_read_commit(commits / name, name) for name in names]


def _read_commit(folder: Path, commit_id: str) -> _Commit:
    shown = f"{_FLOW}/commits/{commit_id}"
    try:
        texts, prior = _commit_files(folder, commit_id)
    except (OSError, ValueError):  # pydantic.ValidationError and UnicodeDecodeError are ValueErrors
        raise _UndecidedError((shown,)) from None
    state = _state(folder, commit_id)
    if state is None:
        raise _UndecidedError((shown, *texts))
    return _Commit(commit_id, state, texts, prior)


def _commit_files(folder: Path, commit_id: str) -> tuple[dict[str, bytes], dict[str, bytes | None]]:
    """Each target's new bytes and each effect's prior bytes, checked against the manifest; a damaged commit, or one
    whose prior bytes don't match its `inputs`, gives ValueError."""
    manifest = BundleManifest.model_validate_json(read_regular(folder / _MANIFEST, _CAP))
    targets = [key for key in manifest.files if key != _PARENT and not key.startswith(_PRIOR)]
    if (
        not targets
        or not _is_decision(targets[0], commit_id)
        or not FLOW_EFFECT_DOCUMENTS.issuperset(targets[1:])
    ):
        raise ValueError("a commit names a target the flow never wrote")
    held: dict[str, bytes] = {}
    for key, digest in manifest.files.items():
        if key not in (_PARENT, *targets, *(f"{_PRIOR}{path}" for path in targets[1:])):
            raise ValueError("a commit holds a file the flow never wrote")
        held[key] = read_regular(folder / key, _CAP)
        if hashlib.sha256(held[key]).hexdigest() != digest:
            raise ValueError("a commit's file doesn't match its manifest")
    inputs = manifest.inputs or {}
    prior = {path: held.get(f"{_PRIOR}{path}") for path in targets[1:]}
    for path, data in prior.items():
        if (None if data is None else hashlib.sha256(data).hexdigest()) != inputs.get(path):
            raise ValueError("a commit's prior bytes don't match its inputs")
        if data is not None:
            data.decode("utf-8")
    return {path: held[path] for path in targets}, prior


def _is_decision(path: str, commit_id: str) -> bool:
    folder, _, name = path.rpartition("/")
    match = DECISION_FILE.fullmatch(name)
    return folder == documents.DECISIONS_DIR and match is not None and match["id"] == commit_id


def _state(folder: Path, commit_id: str) -> _State | None:
    """The commit's state by its markers; None when a marker name holds anything but its marker (conflicted)."""
    found = {state: _marker(folder, commit_id, state) for state in (_State.done, _State.superseded)}
    if None in found.values():
        return None
    if found[_State.done]:
        return _State.done
    return _State.superseded if found[_State.superseded] else _State.unsettled


def _marker(folder: Path, commit_id: str, state: _State) -> bool | None:
    """Whether the marker of `state` is there; None when its name holds anything else."""
    path = folder / f".{state.value}"
    if not os.path.lexists(path):
        return False
    if path.is_symlink():
        return None
    try:
        data = read_regular(path, _CAP)
    except OSError:
        return None
    return True if data == f"{commit_id} {state.value}\n".encode() else None


def _current(root: Path, path: str) -> bytes | None:
    """The bytes of the record file `path` now, None when absent; one that isn't a regular file, or is past the
    cap, can't be decided."""
    try:
        return read_regular(root / path, _CAP)
    except FileNotFoundError:
        return None
    except (NotRegularFileError, FileOverCapError):
        raise _UndecidedError((path,)) from None


def _beside(root: Path, commit: _Commit, path: str) -> list[str]:
    """The commit's set-aside files beside the target `path` that are there."""
    names = (f"{path}.flow-prev-{commit.decision_id}", f"{path}.flow-new-{commit.decision_id}")
    return [name for name in names if os.path.lexists(root / name)]


# --- what the old readers showed ----------------------------------------------------------------------------


def _in_force(root: Path, commit: _Commit) -> bool:
    if commit.state is not _State.unsettled:
        return commit.state is _State.done
    return all(_current(root, path) == text for path, text in commit.texts.items())


def _shown(root: Path, path: str, newest_first: list[tuple[_Commit, bool]]) -> bytes | None:
    """The bytes the old readers showed for the effect target `path`: the walk back from its own bytes through
    each commit with an effect at `path`, newest first. A target absent with nothing beside it, that a commit not
    in force read present, can't be decided: its set-aside may have been lost."""
    current = _current(root, path)
    live = True  # `current` is still the file's own bytes
    for commit, in_force in newest_first:
        if path not in commit.prior:
            continue
        if in_force:
            return current
        if current is not None:
            proposed = current == commit.texts[path]
        else:
            proposed = live and bool(_beside(root, commit, path))
        if proposed:
            current, live = commit.prior[path], False
        elif current is None and commit.prior[path] is not None:
            if live:
                raise _UndecidedError((f"{_FLOW}/commits/{commit.decision_id}", path))
            return current  # a newer commit read it absent: a deletion since
    return current


def _changes(root: Path, commits: list[_Commit]) -> tuple[dict[str, bytes | None], tuple[str, ...]]:
    """Each record path whose bytes aren't what the old readers showed, with those bytes (None: absent), and each
    decision file of a commit not in force left because it holds a save."""
    newest_first = [(commit, _in_force(root, commit)) for commit in reversed(commits)]
    shown: dict[str, bytes | None] = {}
    kept_saves: list[str] = []
    for commit, in_force in reversed(newest_first):
        if not in_force:
            current = _current(root, commit.decision)
            if current == commit.texts[commit.decision]:
                shown[commit.decision] = None
            elif current is not None:
                kept_saves.append(commit.decision)
        for path in commit.prior:
            shown.setdefault(path, _shown(root, path, newest_first))
    changes = {path: data for path, data in shown.items() if _current(root, path) != data}
    return changes, tuple(kept_saves)


def _set_asides(root: Path, commits: list[_Commit]) -> tuple[str, ...]:
    return tuple(
        sorted({name for commit in commits for path in commit.texts for name in _beside(root, commit, path)})
    )


# --- retiring -----------------------------------------------------------------------------------------------


def _retire(layout: ProjectLayout, stamp: str) -> str:
    """Rename `.benchhand/flow/` to `.benchhand/flow.retired-<stamp>/`, `stamp` the settle's UTC stamp, and sync
    `.benchhand/`."""
    name = f"flow.retired-{stamp}"
    os.rename(layout.flow, layout.machine / name)
    sync_folder(layout.machine)
    return f"{layout.machine.name}/{name}"


__all__ = ["LegacyFlowRefusedError", "SettleResult", "has_legacy_flow_state", "settle_legacy_flow"]
