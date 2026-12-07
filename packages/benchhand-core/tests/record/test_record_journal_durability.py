# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The record transaction's crash ordering, swept (spec 005, FR-006, FR-081, SC-017; PR #184 review r4, sweep (a)).

Every namespace change of the journal lifecycle is flushed into its folder before the step that depends on it: the
journal's staging, naming and retirement, the generation's bump, each target's replacement, creation and removal,
each folder made on the way, and the removal of what a killed writer left. Each test notes every `os.fsync` or
`F_FULLFSYNC`, rename, unlink, rmdir and mkdir, by the device and inode of the folder it acts in, and checks three orders (`unflushed`):

- a change in `.benchhand/record-txn/` is flushed there before any change in another folder, so the journal is on
  disk before the first target changes, and its retirement before anything inside the discard is removed;
- every change in a target's folder is flushed there before the journal is retired, so no power loss keeps a target
  change and loses the journal that undoes it;
- a folder made is flushed into its parent before anything changes inside it that a later step depends on.

A writer is killed at each change, before its flush, by a fault injected at that exact call (`os._exit` in a child
process), never by timing, and the next writer is checked the same way, starting from the change the killed one
left unflushed. Every test runs on a copy of the migrated lamp-arm record in tmp_path."""

from __future__ import annotations

import errno
import fcntl
import json
import os
import subprocess
import sys
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from benchhand_core.record import documents, store
from benchhand_core.record.errors import RecordError

from .test_record_transaction import PRODUCT, REQUIREMENTS, WAIT, changed_pair, record_files, tree

Ident = tuple[int, int]  # a folder by its device and inode
CRASHED = 17  # the exit status of a writer killed at its crash point
_LEFTOVER = (store._DISCARD_PREFIX, store._STAGING_PREFIX)

_CRASHER = r"""
import json, os, sys
from pathlib import Path

from benchhand_core.record import store

root, plan = Path(sys.argv[1]), json.loads(sys.argv[2])
kind, name, when = plan["crash"]
kinds = ["rename", "replace"] if kind == "rename" else [kind]  # write_atomic renames by os.replace

def hit(args):
    shown = os.path.basename(str(args[1] if kind == "rename" else args[0]))
    return shown.startswith(name) if name.endswith("-") else shown == name

def crashing(real):
    def crashed(*args, **kwargs):
        if hit(args) and when == "before":
            os._exit(17)
        found = real(*args, **kwargs)
        if hit(args) and when == "after":
            os._exit(17)
        return found
    return crashed

for each in kinds:
    setattr(os, each, crashing(getattr(os, each)))
with store.RecordTransaction(root) as transaction:
    for path, text in plan["writes"].items():
        transaction.write(path, text)
"""
"""A writer of `plan["writes"]`, killed by `os._exit` right before or right after its first `os.<kind>` call on the
name `plan["crash"]` gives (a name ending in `-` is a prefix), so before that change's own flush. A `rename` is
`os.rename` or `os.replace`."""


def _folder_of(dir_fd: int | None, path: Any) -> Ident:
    """The folder a call of `path`, relative to `dir_fd` when given, acts in."""
    found = os.fstat(dir_fd) if dir_fd is not None else os.stat(os.path.dirname(os.path.abspath(path)))
    return found.st_dev, found.st_ino


def _entry(dir_fd: int | None, path: Any) -> Ident:
    """The entry `path` itself, relative to `dir_fd` when given, by a status that follows no link."""
    found = os.stat(path, dir_fd=dir_fd, follow_symlinks=False)
    return found.st_dev, found.st_ino


def _ident(path: Path) -> Ident:
    found = path.stat()
    return found.st_dev, found.st_ino


@dataclass
class NamespaceLog:
    """Every flush, `("fsync", what)`, and every namespace change, `(kind, folder, name, exempt, made, entry)`, in
    order. A flush names the folder or file it flushed. A change is `exempt` when no later step depends on it: a
    writer's own temporary, the making of a staging folder, or a file or folder of a staging folder or a discard.
    `made` is the folder an mkdir made. `entry` is the file or folder a rename named, or a removal removed, by its
    device and inode. `transient` are the staging folders and discards."""

    events: list[tuple[Any, ...]] = field(default_factory=list)
    transient: set[Ident] = field(default_factory=set)


def _logged_rename(log: NamespaceLog, real: Callable[..., None]) -> Callable[..., None]:
    """`real`, `os.rename` or `os.replace`, noting each rename in `log`."""

    def rename(
        source: Any, target: Any, *, src_dir_fd: int | None = None, dst_dir_fd: int | None = None
    ) -> None:
        folder = _folder_of(dst_dir_fd, target)
        real(source, target, src_dir_fd=src_dir_fd, dst_dir_fd=dst_dir_fd)
        name, entry = os.path.basename(str(target)), _entry(dst_dir_fd, target)
        if name.startswith(_LEFTOVER):
            log.transient.add(entry)
        log.events.append(("rename", folder, name, False, None, entry))

    return rename


def namespace_log(monkeypatch: pytest.MonkeyPatch, transient: Iterable[Ident] = ()) -> NamespaceLog:
    """Note every `os.fsync`, `F_FULLFSYNC`, `os.rename` or `os.replace`, `os.unlink`, `os.rmdir` and `os.mkdir` of
    this process from now on. `transient` are the leftovers of a killed writer, staging folders or discards, known before the log
    starts."""
    log = NamespaceLog(transient=set(transient))
    real = {kind: getattr(os, kind) for kind in ("fsync", "rename", "replace", "unlink", "rmdir", "mkdir")}
    real_fcntl = fcntl.fcntl

    def fsync(fd: int) -> None:
        log.events.append(("fsync", _folder_of(fd, None)))
        real["fsync"](fd)

    def full_fsync(fd: int, command: int, *args: Any) -> Any:
        result = real_fcntl(fd, command, *args)
        if command == getattr(fcntl, "F_FULLFSYNC", None):  # macOS: the storage primitives' flush
            log.events.append(("fsync", _folder_of(fd, None)))
        return result

    def removal(kind: str) -> Any:
        def removed(path: Any, *, dir_fd: int | None = None) -> None:
            folder = _folder_of(dir_fd, path)
            name = os.path.basename(str(path))
            exempt = folder in log.transient or name.endswith(".tmp") or name.startswith(_LEFTOVER)
            entry = _entry(dir_fd, path)
            real[kind](path, dir_fd=dir_fd)
            log.events.append((kind, folder, name, exempt, None, entry))

        return removed

    def mkdir(path: Any, mode: int = 0o777, *, dir_fd: int | None = None) -> None:
        folder = _folder_of(dir_fd, path)
        real["mkdir"](path, mode, dir_fd=dir_fd)
        name, made = os.path.basename(str(path)), _entry(dir_fd, path)
        staging = name.startswith(
            store._STAGING_PREFIX
        )  # named only by the rename to `journal`, which is flushed
        if staging:
            log.transient.add(made)
        log.events.append(("mkdir", folder, name, staging, made, made))

    monkeypatch.setattr(os, "fsync", fsync)
    monkeypatch.setattr(fcntl, "fcntl", full_fsync)
    monkeypatch.setattr(os, "rename", _logged_rename(log, real["rename"]))
    monkeypatch.setattr(os, "replace", _logged_rename(log, real["replace"]))
    monkeypatch.setattr(os, "unlink", removal("unlink"))
    monkeypatch.setattr(os, "rmdir", removal("rmdir"))
    monkeypatch.setattr(os, "mkdir", mkdir)
    return log


def unflushed(log: NamespaceLog, txn: Ident, pending: Iterable[Ident] = ()) -> list[str]:
    """Each change made before a change it depends on was flushed into its folder, by the three orders of the
    module docstring. `txn` is `.benchhand/record-txn/`. `pending` are folders a killed writer changed and never
    flushed, which the log starts with."""
    waiting = set(pending)
    made: dict[Ident, Ident] = {}  # a folder an unflushed mkdir made, to the folder it was made in
    found = []
    for event in log.events:
        if event[0] == "fsync":
            waiting.discard(event[1])
            made = {new: parent for new, parent in made.items() if parent != event[1]}
            continue
        kind, folder, name, exempt, new, _ = event
        if txn in waiting and folder != txn:
            found.append(f"{kind} of {name} before the flush of record-txn/")
        if folder in made and not exempt:
            found.append(f"{kind} of {name} before its folder's flush into its parent")
        if kind == "rename" and name.startswith(store._DISCARD_PREFIX) and waiting - {txn}:
            found.append(f"the journal retired before the flush of {len(waiting - {txn})} target folder(s)")
        if not exempt:
            waiting.add(folder)
        if new is not None:
            made[new] = folder
    return found


def _new_part(root: Path) -> tuple[str, str]:
    """A part file absent before the transaction, in a part folder the transaction creates."""
    part = documents.part("LMP-0099").path
    return part, (root / documents.part("LMP-0001").path).read_text(encoding="utf-8")


def _writes(root: Path) -> dict[str, str]:
    """product.yaml and requirements.yaml replaced, and a new part created in a new part folder."""
    part, text = _new_part(root)
    return changed_pair(root) | {part: text}


def _txn(root: Path) -> Path:
    return root / store.TXN_FOLDER


def _write(root: Path, writes: dict[str, str]) -> None:
    with store.RecordTransaction(root) as transaction:
        for path, text in writes.items():
            transaction.write(path, text)


def crash(root: Path, writes: dict[str, str], point: tuple[str, str, str]) -> None:
    """Run a writer of `writes` in a child process that dies at `point`, and check that it did."""
    plan = {"writes": writes, "crash": list(point)}
    command = [sys.executable, "-c", _CRASHER, str(root), json.dumps(plan)]
    done = subprocess.run(command, capture_output=True, text=True, timeout=WAIT, check=False)
    assert done.returncode == CRASHED, done.stderr[-2000:]


def leftovers(root: Path) -> list[str]:
    return sorted(name for name in os.listdir(_txn(root)) if name.startswith(_LEFTOVER))


def renamed(log: NamespaceLog) -> list[str]:
    return [event[2] for event in log.events if event[0] == "rename"]


def data_unflushed(log: NamespaceLog, names: Iterable[str]) -> list[str]:
    """Sweep (a) a2: each rename onto one of `names` whose file's own data wasn't flushed, by an `os.fsync` of that
    file, before the rename named it (`write_atomic`), so no power loss names a file whose bytes were lost."""
    wanted = set(names)
    return [
        f"{event[2]} renamed before its data was flushed"
        for index, event in enumerate(log.events)
        if event[0] == "rename" and event[2] in wanted and ("fsync", event[5]) not in log.events[:index]
    ]


def journal_flush_order(log: NamespaceLog) -> list[int]:
    """Sweep (a) a6: the positions in the log of the first flush of each file of the journal, then of the staging
    folder's flush, then of the rename that names it `journal` (`_fill_journal`, `_write_new`). The files are those
    removed from the journal's own folder once it was retired."""
    named = next(i for i, event in enumerate(log.events) if event[0] == "rename" and event[2] == "journal")
    journal = log.events[named][5]
    files = [event[5] for event in log.events if event[0] == "unlink" and event[1] == journal]
    assert files, "the journal's files were removed with it"
    flushes = [
        log.events.index(("fsync", entry)) if ("fsync", entry) in log.events else -1 for entry in files
    ]
    folder = log.events.index(("fsync", journal)) if ("fsync", journal) in log.events else -1
    return [*sorted(flushes), folder, named]


# --- a writer that isn't killed -------------------------------------------------------------------------------


def test_a_commit_flushes_each_namespace_change_before_the_step_that_depends_on_it(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A transaction that replaces product.yaml and requirements.yaml and creates a part in a new part folder, on a
    project with no .benchhand/: every folder it makes, the journal, the generation, each target and the discard
    is flushed into its folder before the step that depends on it, and the journal is named before the first
    target is replaced and retired after the last."""
    before = record_files(lamp_arm)
    writes = _writes(lamp_arm)
    log = namespace_log(monkeypatch)

    _write(lamp_arm, writes)

    assert unflushed(log, _ident(_txn(lamp_arm))) == []
    names = renamed(log)
    targets = [Path(path).name for path in writes]
    assert data_unflushed(log, [*targets, "generation"]) == []
    order = journal_flush_order(log)
    assert -1 not in order and order == sorted(order), "each journal file, then staging, then the rename"
    # three files (two targets' earlier bytes and the manifest), then staging's flush, then the rename
    assert len(order) == 3 + 2
    assert names[0] == "journal" and names[-1].startswith(store._DISCARD_PREFIX)
    assert [name for name in names if name in targets] == targets
    assert record_files(lamp_arm) == before | {path: text.encode() for path, text in writes.items()}
    assert leftovers(lamp_arm) == []


def test_a_roll_back_flushes_each_restore_before_the_journal_is_retired(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A transaction whose third write, the new part, fails at its rename after product.yaml and requirements.yaml
    were replaced rolls back: each of the two by a rename of its earlier bytes, and the part, which never landed,
    by a flush of its folder chain. Each restore is flushed into its folder before the journal is retired; the
    failed write's own temporary, which nothing depends on, is removed unflushed."""
    writes = _writes(lamp_arm)
    before = record_files(lamp_arm)
    part_name = Path(_new_part(lamp_arm)[0]).name
    real_replace = os.replace

    def failing(source: Any, target: Any, **folders: Any) -> None:
        if os.path.basename(str(target)) == part_name:
            raise OSError(errno.EIO, "the rename failed")
        real_replace(source, target, **folders)

    monkeypatch.setattr(os, "replace", failing)
    log = namespace_log(monkeypatch)

    with pytest.raises(RecordError):
        _write(lamp_arm, writes)

    assert unflushed(log, _ident(_txn(lamp_arm))) == []
    names = renamed(log)
    assert data_unflushed(log, [Path(PRODUCT).name, Path(REQUIREMENTS).name, "generation"]) == []
    assert names.count(Path(PRODUCT).name) == 2 and names.count(Path(REQUIREMENTS).name) == 2
    assert any(event[0] == "unlink" and event[2].endswith(".tmp") for event in log.events)
    assert record_files(lamp_arm) == before
    assert leftovers(lamp_arm) == [] and not (lamp_arm / store.TXN_JOURNAL).exists()


# --- the next writer, after a writer killed at each namespace change ------------------------------------------

# Each crash point: the change the writer is killed at, before or after it; the folder it left unflushed; and
# what the next writer finds: a journal it restores, a write that never reached a target, or a commit that stands.
RESTORED, UNTOUCHED, COMMITTED = "restored", "untouched", "committed"
CRASH_POINTS: dict[str, tuple[tuple[str, str, str], str | None, str]] = {
    "staging-left-before-the-journal-is-named": (
        ("rename", "journal", "before"),
        store.TXN_FOLDER,
        UNTOUCHED,
    ),
    "journal-named-before-its-flush": (("rename", "journal", "after"), store.TXN_FOLDER, RESTORED),
    "generation-bumped-before-its-flush": (("rename", "generation", "after"), store.TXN_FOLDER, RESTORED),
    "target-replaced-before-its-flush": (("rename", Path(PRODUCT).name, "after"), documents.DESIGN, RESTORED),
    "folder-made-before-its-parent-flush": (("mkdir", "LMP-0099", "after"), documents.PARTS_DIR, RESTORED),
    "journal-retired-before-its-flush": (
        ("rename", store._DISCARD_PREFIX, "after"),
        store.TXN_FOLDER,
        COMMITTED,
    ),
    "discard-half-removed": (("unlink", store._MANIFEST_NAME, "after"), None, COMMITTED),
}


@pytest.mark.parametrize("point", CRASH_POINTS.values(), ids=CRASH_POINTS.keys())
def test_the_next_writer_after_a_crash_flushes_what_the_killed_one_left_before_it_acts_on_it(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch, point: tuple[tuple[str, str, str], str | None, str]
) -> None:
    """FR-081's durability (PR #184 review r4, P1 and sweep (a)): a writer of product.yaml, requirements.yaml and a
    new part is killed at a namespace change, before that change's own flush. The next store open flushes the
    folder that change left unflushed before the step that depends on it, a removal inside a leftover staging
    folder or discard included, so no power loss can undo the killed writer's change under the next one's work.
    It then leaves one committed state: every target as it was, from the journal it restores, or every target
    new, when the killed writer had retired its journal; and no staging folder or discard."""
    change, left_unflushed, found = point
    before = record_files(lamp_arm)
    writes = _writes(lamp_arm)
    crash(lamp_arm, writes, change)
    transient = [_ident(_txn(lamp_arm) / name) for name in leftovers(lamp_arm)]
    pending = [] if left_unflushed is None else [_ident(lamp_arm / left_unflushed)]
    log = namespace_log(monkeypatch, transient)

    recovered = store.recover(lamp_arm)

    assert unflushed(log, _ident(_txn(lamp_arm)), pending) == []
    assert [finding.code for finding in recovered] == (
        ["record.transaction_recovered"] if found == RESTORED else []
    )
    after = before | {path: text.encode() for path, text in writes.items()}
    assert record_files(lamp_arm) == (after if found == COMMITTED else before)
    assert leftovers(lamp_arm) == [] and not (lamp_arm / store.TXN_JOURNAL).exists()


def test_a_journal_write_that_fails_removes_its_staging_folder_and_touches_no_target(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Sweep (a), the staging folder's removal on a failed journal write (`_write_journal`): the manifest can't be
    written, after the entries were. The staging folder, never named `journal`, is removed with the files in it,
    which nothing depends on, and no target, generation or journal is written."""
    _write(lamp_arm, {PRODUCT: (lamp_arm / PRODUCT).read_text() + "\n"})
    before = tree(lamp_arm, documents.DESIGN) | tree(lamp_arm, store.TXN_FOLDER)
    writes = changed_pair(lamp_arm)
    real_write_new = store._write_new

    def failing(folder: Path, name: str, data: bytes) -> None:
        if name == store._MANIFEST_NAME:
            raise OSError(errno.EIO, "the write failed")
        real_write_new(folder, name, data)

    monkeypatch.setattr(store, "_write_new", failing)
    log = namespace_log(monkeypatch)

    with pytest.raises(RecordError):
        _write(lamp_arm, writes)

    assert unflushed(log, _ident(_txn(lamp_arm))) == []
    assert [event[0] for event in log.events if event[0] != "fsync"] == ["mkdir", "unlink", "unlink", "rmdir"]
    assert leftovers(lamp_arm) == [] and not (lamp_arm / store.TXN_JOURNAL).exists()
    assert tree(lamp_arm, documents.DESIGN) | tree(lamp_arm, store.TXN_FOLDER) == before


def test_a_restore_whose_folder_was_removed_flushes_the_chain_that_is_left_before_the_journal_is_retired(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Sweep (a), `_flush_present_chain`: a writer is killed once it has created a new part in a new part folder,
    and the part folder is then removed by hand, unflushed. The restore of that part, absent before, finds its
    folder gone and flushes the chain that is left, design/parts/ included, before the journal is retired, so no
    power loss brings the part back with no journal left to undo it."""
    before = record_files(lamp_arm)
    writes = _writes(lamp_arm)
    part = _new_part(lamp_arm)[0]
    crash(lamp_arm, writes, ("rename", Path(part).name, "after"))
    folder = (lamp_arm / part).parent
    for name in os.listdir(folder):
        os.unlink(folder / name)
    os.rmdir(folder)
    log = namespace_log(monkeypatch)

    recovered = store.recover(lamp_arm)

    assert unflushed(log, _ident(_txn(lamp_arm)), [_ident(lamp_arm / documents.PARTS_DIR)]) == []
    assert [finding.code for finding in recovered] == ["record.transaction_recovered"]
    assert record_files(lamp_arm) == before


def test_a_discard_a_killed_writer_left_unflushed_is_flushed_before_its_first_file_is_removed(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """PR #184 review r4, P1 (FR-081): a writer renames its settled journal to a discard and is killed before it
    flushes that rename. The next writer flushes .benchhand/record-txn/ before it removes the first file of the
    discard, so a power loss can never leave `journal` naming a folder it half emptied."""
    crash(lamp_arm, _writes(lamp_arm), ("rename", store._DISCARD_PREFIX, "after"))
    [discard] = leftovers(lamp_arm)
    assert discard.startswith(store._DISCARD_PREFIX) and not (lamp_arm / store.TXN_JOURNAL).exists()
    inside = _ident(_txn(lamp_arm) / discard)
    log = namespace_log(monkeypatch, [inside])

    assert store.recover(lamp_arm) == []

    first_removal = next(index for index, event in enumerate(log.events) if event[0] == "unlink")
    assert log.events[first_removal][1] == inside
    assert ("fsync", _ident(_txn(lamp_arm))) in log.events[:first_removal]
    assert sorted(tree(lamp_arm, store.TXN_FOLDER)) == [store.TXN_GENERATION]


@pytest.mark.parametrize("prefix", _LEFTOVER)
def test_a_leftover_that_links_to_a_folder_outside_is_unlinked_and_the_folder_is_left_alone(
    lamp_arm: Path, tmp_path: Path, prefix: str
) -> None:
    """PR #242 review r1, P1 (FR-080): the clean-up of what a killed writer left in record-txn/ descends only into a
    real folder. A discard or staging name that is a link to a folder outside the project is unlinked itself, never
    followed, so the folder it leads to and its files stay as they were."""
    store.recover(lamp_arm)  # makes .benchhand/record-txn/
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "0").write_bytes(b"a file outside the project\n")
    (outside / "manifest.json").write_bytes(b"{}")
    link = _txn(lamp_arm) / f"{prefix}{'0' * 16}"
    link.symlink_to(outside, target_is_directory=True)

    assert store.recover(lamp_arm) == []

    assert tree(outside) == {"0": b"a file outside the project\n", "manifest.json": b"{}"}
    assert not os.path.lexists(link) and leftovers(lamp_arm) == []


def test_a_restore_flushes_the_journals_folder_chain_before_its_first_rename_when_the_journal_was_never_flushed(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """PR #184 review r5, P1 (FR-081, sweep (a) a7): a writer names its journal and is killed before it flushes
    that rename, by a fault at that exact call, so no target was replaced. product.yaml is then edited by hand, so
    the next writer's recovery really restores it: it renames the journalled bytes onto it. Before that first
    restore rename, the recovery flushes the journal's whole folder chain, the project folder, .benchhand/ and
    record-txn/, so a second power loss can never keep a part of the roll-back and lose the journal that finishes
    it."""
    before = record_files(lamp_arm)
    crash(lamp_arm, _writes(lamp_arm), ("rename", "journal", "after"))
    assert (lamp_arm / store.TXN_JOURNAL).is_dir() and record_files(lamp_arm) == before
    (lamp_arm / PRODUCT).write_text("# edited by hand\n", encoding="utf-8")
    txn = _ident(_txn(lamp_arm))
    chain = {_ident(lamp_arm), _ident(_txn(lamp_arm).parent), txn}
    log = namespace_log(monkeypatch)

    recovered = store.recover(lamp_arm)

    restores = [
        index for index, event in enumerate(log.events) if event[:1] == ("rename",) and event[1] != txn
    ]
    assert restores and log.events[restores[0]][2] == Path(PRODUCT).name, "the recovery restored product.yaml"
    flushed = {event[1] for event in log.events[: restores[0]] if event[0] == "fsync"}
    assert chain <= flushed, "the journal's folder chain is flushed before the first restore"
    assert unflushed(log, txn, [txn]) == []
    assert [finding.code for finding in recovered] == ["record.transaction_recovered"]
    assert record_files(lamp_arm) == before
    assert leftovers(lamp_arm) == [] and not (lamp_arm / store.TXN_JOURNAL).exists()


# --- sweep (a), a16: a save that makes the project folder itself ---------------------------------------------


def _new_root_saves(source: Path) -> dict[str, Callable[[Path], object]]:
    """Each save that makes its project folder when it is missing, of the lamp-arm record at `source`."""
    record = store.load_record(source)
    product = store.read_document(source, documents.PRODUCT)
    decision = store.read_decision(source, sorted(os.listdir(source / documents.DECISIONS_DIR))[0])
    return {
        "save_record": lambda root: store.save_record(root, record),
        "save_document": lambda root: store.save_document(root, documents.PRODUCT, product),
        "save_decision": lambda root: store.save_decision(root, decision),
    }


@pytest.mark.parametrize("save", ["save_record", "save_document", "save_decision"])
def test_a_save_that_makes_its_project_folder_flushes_each_new_folder_into_its_parent_before_it_is_used(
    lamp_arm: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, save: str
) -> None:
    """PR #184 review r5, sweep (a) a16: a save whose project folder, and the folder above it, don't exist makes
    them. Each new folder is flushed into the folder it was made in before anything is made inside it, so no power
    loss keeps the record or the journal written there and loses the project folder's own entry."""
    saves = _new_root_saves(lamp_arm)
    root = tmp_path / "new" / "project"
    log = namespace_log(monkeypatch)

    saves[save](root)

    made = [event[2] for event in log.events if event[0] == "mkdir" and event[2] in ("new", "project")]
    assert made == ["new", "project"]
    assert unflushed(log, _ident(_txn(root))) == []
    assert (root / documents.DESIGN).is_dir() and not (root / store.TXN_JOURNAL).exists()


@pytest.mark.parametrize("save", ["save_record", "save_document", "save_decision"])
def test_a_save_whose_new_project_folder_cant_be_flushed_into_its_parent_is_refused_and_makes_nothing_inside_it(
    lamp_arm: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, save: str
) -> None:
    """Sweep (a) a16, by a fault between the mkdir and its flush: the flush of the folder the new project folder was
    made in fails. The save is refused with a fixed message and the errno's name, and nothing is made inside the
    project folder: no record folder, no journal and no lock."""
    saves = _new_root_saves(lamp_arm)
    root = tmp_path / "project"
    parent = _ident(tmp_path)
    real_fsync = os.fsync

    def fsync(fd: int) -> None:
        if _folder_of(fd, None) == parent:
            raise OSError(errno.EIO, "the flush failed")
        real_fsync(fd)

    monkeypatch.delattr(
        fcntl, "F_FULLFSYNC", raising=False
    )  # macOS: the storage primitives flush by os.fsync
    monkeypatch.setattr(os, "fsync", fsync)

    with pytest.raises(RecordError) as caught:
        saves[save](root)

    assert "(EIO)" in str(caught.value) and str(tmp_path) not in str(caught.value)
    assert os.listdir(root) == []


def _parent_flushed_before_first_publish(log: NamespaceLog, parent: Ident, root: Path) -> bool:
    """Whether `parent`, the folder that holds the project folder `root`, was flushed before the transaction's
    first publish: the first rename outside `.benchhand/record-txn/`, of which there is one."""
    txn = _ident(_txn(root))
    first = next(index for index, event in enumerate(log.events) if event[0] == "rename" and event[1] != txn)
    return ("fsync", parent) in log.events[:first]


@pytest.mark.parametrize("save", ["save_record", "save_document", "save_decision"])
def test_a_save_retried_after_its_project_folder_s_flush_failed_flushes_that_folder_into_its_parent_first(
    lamp_arm: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, save: str
) -> None:
    """PR #242 review r1, P1 (ported from PR #184 review r6, F3): the first save makes the project folder and the
    flush of the folder it is made in fails, so the save is refused and the folder stays, its entry not on disk.
    The retry finds it there and makes nothing at its level, yet it flushes the folder above it before its first
    publish."""
    saves = _new_root_saves(lamp_arm)
    root = tmp_path / "project"
    parent = _ident(tmp_path)
    real_fsync = os.fsync

    def fsync(fd: int) -> None:
        if _folder_of(fd, None) == parent:
            raise OSError(errno.EIO, "the flush failed")
        real_fsync(fd)

    with monkeypatch.context() as patched:
        patched.delattr(
            fcntl, "F_FULLFSYNC", raising=False
        )  # macOS: the storage primitives flush by os.fsync
        patched.setattr(os, "fsync", fsync)
        with pytest.raises(RecordError):
            saves[save](root)
    assert os.listdir(root) == []
    log = namespace_log(monkeypatch)

    saves[save](root)

    assert _parent_flushed_before_first_publish(log, parent, root)
    assert (root / documents.DESIGN).is_dir() and not (root / store.TXN_JOURNAL).exists()


@pytest.mark.parametrize("save", ["save_record", "save_document", "save_decision"])
def test_a_save_that_finds_a_project_folder_another_writer_made_and_hasnt_flushed_flushes_it_into_its_parent_first(
    lamp_arm: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, save: str
) -> None:
    """PR #242 review r1, P1 (ported from PR #184 review r6, F3): another writer has made the project folder and
    not yet flushed the folder above it (an mkdir with no flush). The save finds the folder there, yet it flushes
    the folder above it before its first publish."""
    saves = _new_root_saves(lamp_arm)
    root = tmp_path / "project"
    os.mkdir(root)
    log = namespace_log(monkeypatch)

    saves[save](root)

    assert _parent_flushed_before_first_publish(log, _ident(tmp_path), root)
    assert (root / documents.DESIGN).is_dir() and not (root / store.TXN_JOURNAL).exists()


# --- PR #242 review r2, P1: only a parent that can't be opened skips its flush -------------------------------


def test_a_save_whose_project_parent_cant_be_opened_skips_that_flush_and_commits(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The folder that holds the project folder can be searched but not read, so its open is refused with EACCES.
    That flush is best effort: it is skipped, and the save commits."""
    parent = lamp_arm.resolve().parent
    real_open = os.open
    denied: list[Path] = []

    def open_(path: Any, flags: int, *args: Any, **kwargs: Any) -> int:
        if kwargs.get("dir_fd") is None and Path(path) == parent:
            denied.append(parent)
            raise PermissionError(errno.EACCES, "the open was refused")
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", open_)
    texts = changed_pair(lamp_arm)

    with store.RecordTransaction(lamp_arm) as transaction:
        for path, text in texts.items():
            transaction.write(path, text)

    assert denied
    assert {path: (lamp_arm / path).read_text(encoding="utf-8") for path in texts} == texts
    assert not (lamp_arm / store.TXN_JOURNAL).exists()


def test_a_save_whose_project_parent_flush_is_refused_with_eperm_is_refused_and_keeps_the_old_targets(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The folder that holds the project folder opens, but its flush fails with EPERM. That isn't a parent the user
    can't open, so the save is refused before its first publish and every target keeps its old bytes."""
    parent = _ident(lamp_arm.resolve().parent)
    real_fsync = os.fsync

    def fsync(fd: int) -> None:
        if _folder_of(fd, None) == parent:
            raise PermissionError(errno.EPERM, "the flush was refused")
        real_fsync(fd)

    texts = changed_pair(lamp_arm)
    before = record_files(lamp_arm)
    monkeypatch.delattr(
        fcntl, "F_FULLFSYNC", raising=False
    )  # macOS: the storage primitives flush by os.fsync
    monkeypatch.setattr(os, "fsync", fsync)

    with pytest.raises(RecordError) as caught, store.RecordTransaction(lamp_arm) as transaction:
        for path, text in texts.items():
            transaction.write(path, text)

    assert "(EPERM)" in str(caught.value)
    assert record_files(lamp_arm) == before
    assert not (lamp_arm / store.TXN_JOURNAL).exists()
