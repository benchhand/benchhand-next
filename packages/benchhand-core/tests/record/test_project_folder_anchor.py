# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The project folder's chain, proven on disk (spec 005, FR-006; bead bhn-9qao; PR #184 review r7, rulings A, B, D).

Every save flushes each folder from the top of the project's file system down to the project folder before it
makes or writes anything inside it, and makes a missing folder in place. Only after all of that, from a top it can
prove, does it write the proof `.benchhand/anchored` into the project folder. A folder the user can search but not
read is skipped only when that proof is there. Faults are injected at exact calls (an `os.fsync` that raises, or
that kills a child process with `os._exit`), threads meet at events, and nothing waits on time. The mount table is
faked through one seam, `store._MOUNTINFO`, since a real bind mount needs privileges, and macOS through another,
`store._PLATFORM` with `store._FIRMLINKS` and `store._DATA_ROOT`, so its branch runs anywhere. Every test runs on
a copy of the migrated lamp-arm record in tmp_path."""

from __future__ import annotations

import errno
import os
import shutil
import subprocess
import sys
import threading
from collections.abc import Callable
from pathlib import Path

import pytest
from benchhand_core.record import documents, store
from benchhand_core.record.errors import RecordError

from .test_record_journal_durability import (
    CRASHED,
    Ident,
    NamespaceLog,
    _folder_of,
    _ident,
    _new_root_saves,
    _not_as_root,
    _parent_flushed_before_first_use,
    _refused_unreadable,
    _refused_unwritable,
    holds_its_proof,
    namespace_log,
    search_only,
)
from .test_record_transaction import WAIT, record_files

_DIES_AT_FLUSH = r"""
import os, sys
from pathlib import Path

from benchhand_core.record import store

source, root, folder = Path(sys.argv[1]), Path(sys.argv[2]), os.stat(sys.argv[3])
real = os.fsync

def fsync(fd):
    found = os.fstat(fd)
    if (found.st_dev, found.st_ino) == (folder.st_dev, folder.st_ino):
        os._exit(17)
    real(fd)

os.fsync = fsync
store.save_record(root, store.load_record(source))
"""
"""A save of the record at `source` into `root`, killed by `os._exit` right before its first flush of `folder`."""

_UNPROVEN = (
    "benchhand can't confirm this folder's ancestors are saved; the project is inside a bind mount or an "
    "unreadable mount root"
)
_linux = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the mount table is Linux's")


def die_at_flush(source: Path, root: Path, folder: Path) -> None:
    """Run a save into `root` in a child process that dies right before it flushes `folder`, and check it did."""
    command = [sys.executable, "-c", _DIES_AT_FLUSH, str(source), str(root), str(folder)]
    done = subprocess.run(command, capture_output=True, text=True, timeout=WAIT, check=False)
    assert done.returncode == CRASHED, done.stderr[-2000:]


def anchored(top: Path, folder: Path) -> list[Ident]:
    """The folders from `top`, the mount point the faked mount table gives (`mounted_at`), down to `folder` itself:
    the flushes asked for, top-down, before anything is made in `folder`. The oracle, worked out apart from the
    store's walk."""
    return [_ident(path) for path in [*reversed(folder.parents), folder] if path.is_relative_to(top)]


def mounted_at(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, top: Path) -> None:
    """A controlled mount boundary: the mount that holds `tmp_path` shows its file system from its root at `top`."""
    fake_mounts(monkeypatch, tmp_path, {_ROOT_FIELD: b"/", _POINT_FIELD: os.fsencode(top)})


def inside(root: Path) -> set[Ident]:
    """`root` and every folder below it, by device and inode."""
    return {_ident(Path(folder)) for folder, _, _ in os.walk(root)}


def flushed_first(log: NamespaceLog, root: Path, chain: list[Ident]) -> list[Ident]:
    """The folders of `chain` in the order the log first flushed them, before the first change inside `root`."""
    below, order = inside(root), []
    for event in log.events:
        if event[0] != "fsync" and event[1] in below:
            break
        if event[0] == "fsync" and event[1] in chain and event[1] not in order:
            order.append(event[1])
    return order


def failing_flush(
    monkeypatch: pytest.MonkeyPatch, folder: Path, *, then: Callable[[], None] | None = None
) -> None:
    """Make every `os.fsync` of `folder`, once it exists, fail with EIO, after `then` when given."""
    real_fsync = os.fsync

    def fsync(fd: int) -> None:
        if folder.exists() and _folder_of(fd, None) == _ident(folder):
            if then is not None:
                then()
            raise OSError(errno.EIO, "the flush failed")
        real_fsync(fd)

    monkeypatch.setattr(os, "fsync", fsync)


def refused_once(monkeypatch: pytest.MonkeyPatch, save: Callable[[], object], folder: Path) -> None:
    """Run `save` with every flush of `folder` failing, check it is refused, then let flushes through again."""
    real_fsync = os.fsync
    failing_flush(monkeypatch, folder)
    with pytest.raises(RecordError):
        save()
    monkeypatch.setattr(os, "fsync", real_fsync)


def _refused_unproven(caught: pytest.ExceptionInfo[RecordError], errno_name: str | None) -> bool:
    """Whether the refusal is the fixed finding of a top that can't be proven, with `errno_name` when given."""
    (finding,) = caught.value.findings()
    shown = f"{_UNPROVEN} ({errno_name})" if errno_name else _UNPROVEN
    return (finding.code, finding.path, finding.message) == ("record.error", documents.DESIGN, shown)


def _proof(root: Path) -> tuple[bytes, int]:
    """The bytes and the inode of the project folder `root`'s proof."""
    proof = root / store._MACHINE / store._ANCHORED
    return proof.read_bytes(), proof.stat().st_ino


# --- item 1: the anchor gap ---------------------------------------------------------------------------------------


@_linux
@pytest.mark.parametrize("save", ["save_record", "save_document", "save_decision"])
def test_a_retry_after_two_writers_died_making_the_chain_flushes_every_folder_from_the_anchor_down_first(
    lamp_arm: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, save: str
) -> None:
    """The bead's case. Writer A makes a higher folder, `high`, and dies right before it flushes `holder`, the
    folder that holds it. Writer B finds `high` and dies right before its own flush of `holder`. The retry, by each
    save that makes its folder, flushes every folder from the top of the file system (a mount at `top`) down,
    `holder` and the project folder itself included, before it makes or writes anything inside the project
    folder, and only then writes the proof."""
    saves = _new_root_saves(lamp_arm)
    top = tmp_path / "top"
    holder = top / "holder"
    holder.mkdir(parents=True)
    high = holder / "high"
    root = high / "project"
    die_at_flush(lamp_arm, root, holder)
    assert high.is_dir()
    die_at_flush(lamp_arm, root, holder)
    mounted_at(monkeypatch, tmp_path, top)
    log = namespace_log(monkeypatch)

    saves[save](root)

    chain = anchored(top, root)
    assert chain[0] == _ident(top) and chain[-1] == _ident(root) and _ident(holder) in chain
    assert flushed_first(log, root, chain) == chain
    assert (root / documents.DESIGN).is_dir() and holds_its_proof(root)
    assert os.listdir(holder) == ["high"] and os.listdir(high) == ["project"]


@_linux
@pytest.mark.parametrize("save", ["save_record", "save_document", "save_decision", "save_document_text"])
def test_every_save_flushes_every_folder_from_the_anchor_down_before_its_first_write_in_the_project(
    lamp_arm: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, save: str
) -> None:
    """The anchor rule is one helper every save path goes through: a project folder made, with two folders above
    it, by a writer that never flushed them (`os.makedirs`, as a killed writer or the user leaves it) gets every
    folder from the top (a mount at `top`) down, the project folder itself last, flushed top-down before the first
    change inside it, by each save path."""
    saves: dict[str, Callable[[Path], object]] = _new_root_saves(lamp_arm)
    text = (lamp_arm / documents.PRODUCT.path).read_text(encoding="utf-8")
    saves["save_document_text"] = lambda root: store.save_document_text(root, documents.PRODUCT, text)
    top = tmp_path / "top"
    root = top / "holder" / "high" / "project"
    os.makedirs(root)
    mounted_at(monkeypatch, tmp_path, top)
    log = namespace_log(monkeypatch)

    saves[save](root)

    chain = anchored(top, root)
    assert len(chain) == 4 and flushed_first(log, root, chain) == chain
    assert (root / documents.DESIGN).is_dir() and not (root / store.TXN_JOURNAL).exists()
    assert holds_its_proof(root)


@_linux
@pytest.mark.parametrize("where", ["anchor", "above-the-holder", "holder", "project"])
def test_an_eio_from_any_flush_of_the_chain_refuses_the_save_with_the_fixed_text(
    lamp_arm: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, where: str
) -> None:
    """No flush is skipped but by ruling D's EACCES or EPERM from the open, with the proof: EIO from the flush of
    the top (a mount at `top`), of a folder above the one that holds the project folder, of that one, or of the
    project folder itself refuses the save with the fixed message and `EIO`, and no record folder and no proof is
    made."""
    saves = _new_root_saves(lamp_arm)
    top = tmp_path / "top"
    above = top / "above"
    holder = above / "holder"
    holder.mkdir(parents=True)
    root = holder / "project"
    mounted_at(monkeypatch, tmp_path, top)
    folder = {"anchor": top, "above-the-holder": above, "holder": holder, "project": root}[where]
    failing_flush(monkeypatch, folder)

    with pytest.raises(RecordError) as caught:
        saves["save_record"](root)

    assert _refused_unwritable(caught, "EIO")
    assert not (root / documents.DESIGN).exists() and not holds_its_proof(root)


# --- ruling D with ruling B: a folder no save proved, under a folder the user can search but not read --------------


@_not_as_root
@pytest.mark.parametrize("refused", ["another-process", "unreachable"])
def test_a_project_folder_a_save_made_and_couldnt_flush_refuses_its_retry_under_a_search_only_parent(
    lamp_arm: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, refused: str
) -> None:
    """r7 g1 and g2. The first save makes the project folder in `parent` and never flushes `parent`: it dies in a
    child process right before that flush (`another-process`), or the flush fails after `parent` lost its search
    permission, so the refused save can reach nothing in it (`unreachable`). With `parent` then search-only, a
    retry in this process finds no proof: it is refused with the fix and EACCES and makes nothing inside. Once
    `parent` can be read again, the retry flushes it, saves and writes the proof."""
    saves = _new_root_saves(lamp_arm)
    parent = tmp_path / "parent"
    parent.mkdir()
    root = parent / "project"
    if refused == "another-process":
        die_at_flush(lamp_arm, root, parent)
    else:
        failing_flush(monkeypatch, parent, then=lambda: parent.chmod(0o200))
        try:
            with pytest.raises(RecordError):
                saves["save_record"](root)
        finally:
            parent.chmod(0o755)
        monkeypatch.undo()
    assert root.is_dir()

    with search_only(parent), pytest.raises(RecordError) as caught:
        saves["save_record"](root)

    assert _refused_unreadable(caught, "EACCES")
    assert os.listdir(root) == []
    saves["save_record"](root)
    assert store.load_record(root) == store.load_record(lamp_arm) and holds_its_proof(root)


@_not_as_root
def test_a_second_thread_that_finds_a_new_project_folder_while_its_maker_is_refused_is_refused_too(
    lamp_arm: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """r7 F1. The maker's flush of `parent` fails with EIO, and the maker is held right there, before it can do
    anything about the failure. `parent` is then search-only. A second thread that finds the new project folder
    now finds no proof and can't flush `parent`: it is refused with the fix and EACCES, never let through as a
    project whose entry is on disk, and it writes nothing inside. The maker is then refused with EIO."""
    saves = _new_root_saves(lamp_arm)
    parent = tmp_path / "parent"
    parent.mkdir()
    root = parent / "project"
    held, real_fsync = _ident(parent), os.fsync
    failed, resume = threading.Event(), threading.Event()
    maker: list[threading.Thread] = []
    outcome: list[RecordError] = []

    def fsync(fd: int) -> None:
        if threading.current_thread() is maker[0] and _folder_of(fd, None) == held:
            failed.set()
            resume.wait(WAIT)
            raise OSError(errno.EIO, "the flush failed")
        real_fsync(fd)

    def make() -> None:
        try:
            saves["save_record"](root)
        except RecordError as refusal:
            outcome.append(refusal)

    maker.append(threading.Thread(target=make))
    monkeypatch.setattr(os, "fsync", fsync)
    maker[0].start()
    try:
        assert failed.wait(WAIT)
        with search_only(parent), pytest.raises(RecordError) as caught:
            saves["save_record"](root)
    finally:
        resume.set()
        maker[0].join(WAIT)

    assert _refused_unreadable(caught, "EACCES")
    assert os.listdir(root) == []
    assert [str(refusal).count("(EIO)") for refusal in outcome] == [1]


@_not_as_root
@pytest.mark.parametrize("where", ["holder", "project"])
def test_a_save_refused_before_its_walk_finished_leaves_no_proof_and_its_retry_under_a_search_only_parent_is_refused(
    lamp_arm: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, where: str
) -> None:
    """The proof comes last. A legacy project, one no save has proven, gets a save whose flush of `parent`
    (`holder`) or of the project folder itself (`project`) fails with EIO. That save writes no proof, so with
    `parent` then search-only, the retry is refused with the fix and EACCES, and the record is unchanged."""
    saves = _new_root_saves(lamp_arm)
    parent = tmp_path / "parent"
    parent.mkdir()
    root = parent / "project"
    shutil.copytree(lamp_arm, root)
    before = record_files(root)
    refused_once(monkeypatch, lambda: saves["save_record"](root), parent if where == "holder" else root)
    assert not holds_its_proof(root)

    with search_only(parent), pytest.raises(RecordError) as caught:
        saves["save_record"](root)

    assert _refused_unreadable(caught, "EACCES")
    assert record_files(root) == before


# --- F2: nothing outside the project folder's .benchhand/, one proof, never taken from a copy ----------------------


def test_a_refused_make_leaves_no_machine_data_above_the_project_folder_and_a_saved_project_one_proof_it_keeps(
    lamp_arm: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Spec 003 FR-003 and F2, bounded. A save makes `high/middle/project` in place and the flush of `middle`
    fails. Each folder it made holds only the next one, and the project folder nothing. A retry saves. The proof
    is one file in the project folder's `.benchhand/`, and two more saves keep it as it is, the same file."""
    saves = _new_root_saves(lamp_arm)
    high = tmp_path / "high"
    root = high / "middle" / "project"

    refused_once(monkeypatch, lambda: saves["save_record"](root), root.parent)
    assert (
        os.listdir(high) == ["middle"] and os.listdir(root.parent) == ["project"] and os.listdir(root) == []
    )

    saves["save_record"](root)
    proof = _proof(root)
    saves["save_record"](root)
    saves["save_document"](root)

    assert os.listdir(high) == ["middle"] and os.listdir(root.parent) == ["project"]
    assert _proof(root) == proof and holds_its_proof(root)
    assert [name for name in os.listdir(root / store._MACHINE) if "anchored" in name] == [store._ANCHORED]
    assert store.load_record(root) == store.load_record(lamp_arm)


@_not_as_root
def test_a_copied_proof_is_never_taken_for_a_flush_of_the_copy_s_parent(
    lamp_arm: Path, tmp_path: Path
) -> None:
    """r7 F2: a proof names the folder it was written in and its own inode, so a copy (`cp -r`) is no proof. A copy
    of a proven project under a search-only parent is refused with the fix and EACCES. Once that parent can be read,
    the save flushes it and proves the copy, which from then on saves under the search-only parent."""
    saves = _new_root_saves(lamp_arm)
    parent = tmp_path / "parent"
    parent.mkdir()
    saves["save_record"](parent / "project")
    copy = tmp_path / "copy"
    shutil.copytree(parent, copy, symlinks=True)
    root = copy / "project"
    assert (root / store._MACHINE / store._ANCHORED).is_file() and not holds_its_proof(root)

    with search_only(copy), pytest.raises(RecordError) as caught:
        saves["save_record"](root)

    assert _refused_unreadable(caught, "EACCES")
    saves["save_record"](root)
    assert holds_its_proof(root) and holds_its_proof(parent / "project")
    with search_only(copy):
        saves["save_document"](root)


def test_a_save_that_loses_the_race_to_make_its_project_folder_keeps_the_winner_s_folder_and_saves_into_it(
    lamp_arm: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Another writer makes the project folder between this save's check and its mkdir. The save keeps that folder,
    the same inode, flushes the folder that holds it before anything is made inside, and saves into it."""
    saves = _new_root_saves(lamp_arm)
    root = tmp_path / "project"
    log = namespace_log(monkeypatch)
    logged, winner = os.mkdir, []

    def racing(path: str, mode: int = 0o777, *, dir_fd: int | None = None) -> None:
        if path == "project" and dir_fd is not None and not winner:
            logged(path, mode, dir_fd=dir_fd)
            winner.append(_ident(root))
        logged(path, mode, dir_fd=dir_fd)

    monkeypatch.setattr(os, "mkdir", racing)

    saves["save_record"](root)

    assert winner == [_ident(root)]
    assert _parent_flushed_before_first_use(log, _ident(tmp_path), _ident(root))
    assert store.load_record(root) == store.load_record(lamp_arm) and holds_its_proof(root)


def test_a_proven_project_reads_as_its_record_alone(lamp_arm: Path, tmp_path: Path) -> None:
    """Spec 003 FR-003: the proof is machine data that every reader ignores. A proven project reads as the same
    record, with the same findings, as the one it was saved from."""
    saves = _new_root_saves(lamp_arm)
    root = tmp_path / "project"
    saves["save_record"](root)
    assert holds_its_proof(root)

    found, source = store.read_record(root), store.read_record(lamp_arm)

    assert store.load_record(root) == store.load_record(lamp_arm)
    assert [error.findings() for error in found.errors] == [error.findings() for error in source.errors]


# --- fix 1: a text save never makes its project folder -------------------------------------------------------------


@pytest.mark.parametrize("race", [False, True])
def test_a_text_save_into_a_missing_project_folder_is_refused_even_when_another_writer_makes_it_after_the_check(
    lamp_arm: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, race: bool
) -> None:
    """r1 review, FAIL-OPEN 1. `save_document_text` doesn't make its project folder, so it proves nothing about
    one that is missing. It is refused up front with the fixed finding. With `race`, another writer makes the
    project folder, and never flushes the folder that holds it, right after the save found it missing: the save
    is still refused and writes nothing into it."""
    text = (lamp_arm / documents.PRODUCT.path).read_text(encoding="utf-8")
    root = tmp_path / "project"
    checked, made = threading.Event(), threading.Event()
    real_missing = store._entry_missing

    def entry_missing(path: Path) -> bool:
        found = real_missing(path)
        if race and path == root:
            checked.set()
            assert made.wait(WAIT)
        return found

    def writer() -> None:
        if race and checked.wait(WAIT):
            os.mkdir(root)
        made.set()

    monkeypatch.setattr(store, "_entry_missing", entry_missing)
    other = threading.Thread(target=writer)
    other.start()
    try:
        with pytest.raises(RecordError) as caught:
            store.save_document_text(root, documents.PRODUCT, text)
    finally:
        checked.set()
        other.join(WAIT)

    (finding,) = caught.value.findings()
    assert (finding.code, finding.path, finding.message) == (
        "record.error",
        documents.DESIGN,
        "cannot be written: the project folder is missing, and a text save doesn't make it",
    )
    assert (os.listdir(root) == []) if race else not root.exists()


# --- fix 2(i): the top of the file system, from the mount table ------------------------------------------------------


def _mount_id(folder: Path) -> bytes:
    """The id of the mount `folder` is reached through, from this process's own handle table."""
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
    try:
        with open(f"/proc/self/fdinfo/{fd}", "rb") as info:
            return next(line.split()[1] for line in info if line.startswith(b"mnt_id:"))
    finally:
        os.close(fd)


_ROOT_FIELD, _POINT_FIELD, _DEVICE_FIELD = 3, 4, 2  # of a mountinfo line


def fake_mounts(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, changes: dict[int, bytes]) -> None:
    """Point the store's mount table at a copy of this process's own, in which the line of the mount that holds
    `tmp_path` has the fields `changes` gives, by their index."""
    mount, lines = _mount_id(tmp_path), []
    for line in Path("/proc/self/mountinfo").read_bytes().splitlines(keepends=True):
        fields = line.rstrip(b"\n").split(b" ")
        if fields[0] == mount:
            fields = [changes.get(index, field) for index, field in enumerate(fields)]
            line = b" ".join(fields) + b"\n"
        lines.append(line)
    fake_table(monkeypatch, tmp_path, b"".join(lines))


def fake_table(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, text: bytes) -> None:
    """Point the store's mount table at `text`."""
    fake = tmp_path / "mountinfo"
    fake.write_bytes(text)
    monkeypatch.setattr(store, "_MOUNTINFO", str(fake), raising=False)


@_linux
@pytest.mark.parametrize("project", ["new", "legacy"])
def test_a_save_that_would_write_the_proof_inside_a_bind_mount_of_a_subtree_is_refused_and_changes_nothing(
    lamp_arm: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, project: str
) -> None:
    """The lead's ruling on fix 2(i). The mount that holds the project shows a subtree of its file system (its root
    field isn't `/`), so the walk can't reach the top. A save that would write the proof, of a new project folder
    or of a legacy one, is refused with the fixed finding before it makes anything, and no proof is forged."""
    saves = _new_root_saves(lamp_arm)
    holder = tmp_path / "holder"
    holder.mkdir()
    root = holder / "project"
    if project == "legacy":
        shutil.copytree(lamp_arm, root)
    fake_mounts(monkeypatch, tmp_path, {_ROOT_FIELD: b"/srv/backing"})

    with pytest.raises(RecordError) as caught:
        saves["save_record"](root)

    assert _refused_unproven(caught, None)
    assert os.listdir(holder) == ([] if project == "new" else ["project"])
    assert not (root / store._MACHINE).exists()


@_linux
@_not_as_root
def test_a_proven_project_saved_through_a_bind_mount_of_a_subtree_saves_and_keeps_its_proof_as_it_is(
    lamp_arm: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A bind mount keeps a folder's device and inode, so a project proven by a walk from the real top keeps its
    proof through the alias. A save there, under a search-only parent too, goes on: the proof already covers the
    folders the alias hides. It never rewrites or clears that proof."""
    saves = _new_root_saves(lamp_arm)
    parent = tmp_path / "parent"
    parent.mkdir()
    root = parent / "project"
    saves["save_decision"](root)
    proof = _proof(root)
    fake_mounts(monkeypatch, tmp_path, {_ROOT_FIELD: b"/srv/backing"})

    with search_only(parent):
        saves["save_record"](root)

    assert _proof(root) == proof and holds_its_proof(root)
    assert store.load_record(root) == store.load_record(lamp_arm)


@_linux
@pytest.mark.parametrize("table", ["unreadable", "unparsable", "another-device"])
def test_a_save_that_cant_read_parse_or_match_the_mount_table_and_would_write_the_proof_is_refused(
    lamp_arm: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, table: str
) -> None:
    """Fix 2(i): a mount table that can't be read (ENOENT), that doesn't parse, or whose line for the mount is on
    another device than the project proves no top. A save of a new project folder is refused with the fixed
    finding, the errno's name when there is one, and makes nothing."""
    saves = _new_root_saves(lamp_arm)
    holder = tmp_path / "holder"
    holder.mkdir()
    if table == "unreadable":
        monkeypatch.setattr(store, "_MOUNTINFO", str(tmp_path / "gone"), raising=False)
    elif table == "unparsable":
        fake_table(monkeypatch, tmp_path, b"not a mount table\n")
    else:
        fake_mounts(monkeypatch, tmp_path, {_DEVICE_FIELD: b"0:0"})

    with pytest.raises(RecordError) as caught:
        saves["save_record"](holder / "project")

    assert _refused_unproven(caught, "ENOENT" if table == "unreadable" else None)
    assert os.listdir(holder) == []


@_linux
@_not_as_root
def test_a_mount_root_the_walk_cant_open_refuses_a_save_with_no_proof_and_makes_nothing(
    lamp_arm: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The mount that holds the project is mounted at `top`, which the user can search but not read: the walk can't
    flush the top, so a save that would write the proof is refused with the fixed finding and EACCES, and makes
    nothing."""
    saves = _new_root_saves(lamp_arm)
    top = tmp_path / "top"
    holder = top / "holder"
    holder.mkdir(parents=True)
    fake_mounts(monkeypatch, tmp_path, {_POINT_FIELD: os.fsencode(top)})

    with search_only(top), pytest.raises(RecordError) as caught:
        saves["save_record"](holder / "project")

    assert _refused_unproven(caught, "EACCES")
    assert os.listdir(holder) == []


@_linux
def test_the_walk_starts_at_the_mount_point_and_never_flushes_the_folders_above_it(
    lamp_arm: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """r1 review, FAIL-OPEN 2. The top is the mount point from the mount table, not the last folder on the same
    device: with the mount at `top`, the save flushes `top` and the folders below it before its first change in the
    project folder, and never a folder above `top`, which another mount of the same device would show."""
    saves = _new_root_saves(lamp_arm)
    top = tmp_path / "top"
    top.mkdir()
    root = top / "holder" / "project"
    fake_mounts(monkeypatch, tmp_path, {_POINT_FIELD: os.fsencode(top)})
    log = namespace_log(monkeypatch)

    saves["save_record"](root)

    flushed = {event[1] for event in log.events if event[0] == "fsync"}
    assert (
        _ident(top) in flushed and _ident(tmp_path) not in flushed and _ident(tmp_path.parent) not in flushed
    )
    assert flushed_first(log, root, [_ident(top), _ident(top / "holder")]) == [
        _ident(top),
        _ident(top / "holder"),
    ]
    assert holds_its_proof(root)


@pytest.mark.parametrize("platform", ["darwin", "freebsd14"])
def test_off_linux_the_top_is_the_highest_folder_on_the_device_on_macos_and_unproven_elsewhere(
    lamp_arm: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, platform: str
) -> None:
    """Fix 2(i) off Linux: on macOS, with no bind mounts and FUSE on its own device, the walk up while the device
    holds proves the top, and a new project saves with its proof. Any other platform proves nothing, so a save that
    would write the proof is refused with the fixed finding and makes nothing."""
    saves = _new_root_saves(lamp_arm)
    root = tmp_path / "holder" / "project"
    monkeypatch.setattr(store, "_PLATFORM", platform, raising=False)
    firmlinks(monkeypatch, tmp_path, f"{tmp_path / 'elsewhere'}\tUsers\n")

    if platform == "darwin":
        saves["save_record"](root)
        assert holds_its_proof(root)
        return
    with pytest.raises(RecordError) as caught:
        saves["save_record"](root)
    assert _refused_unproven(caught, None) and not root.parent.exists()


# --- r2 review, F1: the project folder replaced between the walk and the transaction ---------------------------------


def firmlinks(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, text: str | None) -> None:
    """Point the store's macOS firmlinks file at `text`, or at a missing file when None."""
    fake = tmp_path / ("firmlinks" if text is not None else "no-firmlinks")
    if text is not None:
        fake.write_text(text, encoding="utf-8")
    monkeypatch.setattr(store, "_FIRMLINKS", str(fake), raising=False)


_REPLACED = (
    "cannot be written: the project folder was moved or replaced while the save started; retry the save"
)


def _text_saves(lamp_arm: Path) -> dict[str, Callable[[Path], object]]:
    saves: dict[str, Callable[[Path], object]] = _new_root_saves(lamp_arm)
    text = (lamp_arm / documents.PRODUCT.path).read_text(encoding="utf-8")
    saves["save_document_text"] = lambda root: store.save_document_text(root, documents.PRODUCT, text)
    return saves


@pytest.mark.parametrize("save", ["save_record", "save_document", "save_decision", "save_document_text"])
@pytest.mark.parametrize("when", ["before-the-locks", "under-the-locks"])
def test_a_project_folder_replaced_after_the_walk_proved_it_refuses_the_save_and_gets_no_record_file(
    lamp_arm: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, save: str, when: str
) -> None:
    """r2 review, F1. Another thread renames the proven project folder away and puts a new, unproven folder in its
    place, after the save's walk and before its transaction takes its locks, or while it takes them. The save is
    refused with the fixed text and writes no record file into the replacement, and before the locks not even a
    lock file. The project it proved is unchanged."""
    saves = _text_saves(lamp_arm)
    root = tmp_path / "project"
    shutil.copytree(lamp_arm, root)
    moved = tmp_path / "moved"
    before = record_files(root)
    reached, swapped = threading.Event(), threading.Event()

    def swap() -> None:
        if reached.wait(WAIT):
            os.rename(root, moved)
            os.mkdir(root)
        swapped.set()

    def pause() -> None:
        reached.set()
        assert swapped.wait(WAIT)

    real_anchor, real_locks = store._anchor_project, store._writer_locks
    if when == "before-the-locks":
        monkeypatch.setattr(store, "_anchor_project", lambda *a, **k: (real_anchor(*a, **k), pause())[0])
    else:

        def locks(*args: object) -> object:
            pause()
            return real_locks(*args)  # type: ignore[arg-type]

        monkeypatch.setattr(store, "_writer_locks", locks)
    other = threading.Thread(target=swap)
    other.start()
    try:
        with pytest.raises(RecordError) as caught:
            saves[save](root)
    finally:
        reached.set()
        other.join(WAIT)

    (finding,) = caught.value.findings()
    assert (finding.code, finding.path, finding.message) == ("record.error", documents.DESIGN, _REPLACED)
    left = {str(path.relative_to(root)) for path in root.rglob("*") if path.is_file()}
    assert left == set() if when == "before-the-locks" else left <= {store.FLOW_LOCK_PATH, store.TXN_LOCK}
    assert record_files(moved) == before


# --- r2 review, F2: the proof records the proven ancestry ------------------------------------------------------------


@_not_as_root
@pytest.mark.parametrize("what", ["project", "ancestor", "renamed"])
def test_a_proven_project_moved_under_a_search_only_parent_is_refused_and_under_a_readable_one_is_proven_again(
    lamp_arm: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, what: str
) -> None:
    """r2 review, F2. A `mv` keeps the project folder's inode, so a proof that named it alone stayed valid. The
    proof records the proven ancestry, so after the project folder, or a folder above it, is moved into another
    parent, or the project folder is renamed in its own, the ancestry no longer matches. Under a parent the user
    can search but not read, the save is refused with the fix and EACCES, and changes nothing. Once it can be
    read, the save proves the chain again with no skip, flushes that parent, rewrites the proof and saves."""
    saves = _new_root_saves(lamp_arm)
    a, b = tmp_path / "a", tmp_path / "b"
    old = a / "g" / "project"
    b.mkdir()
    saves["save_record"](old)
    proof = _proof(old)
    if what == "project":
        os.rename(old, b / "project")
        root, parent = b / "project", b
    elif what == "ancestor":
        os.rename(a / "g", b / "g")
        root, parent = b / "g" / "project", b
    else:
        os.rename(old, old.parent / "renamed")
        root, parent = old.parent / "renamed", old.parent
    before = record_files(root)

    with search_only(parent), pytest.raises(RecordError) as caught:
        saves["save_document"](root)

    assert _refused_unreadable(caught, "EACCES")
    assert record_files(root) == before and _proof(root) == proof
    log = namespace_log(monkeypatch)
    saves["save_document"](root)
    assert ("fsync", _ident(parent)) in log.events
    assert _proof(root) != proof and holds_its_proof(root)
    with search_only(parent):
        saves["save_document"](root)
    assert store.load_record(root) == store.load_record(lamp_arm)


# --- r2 review, F3: macOS firmlinks, through one seam ---------------------------------------------------------------


def _mac(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> tuple[Path, Path]:
    """A faked macOS: a system volume folder `system` with the firmlink `system/Users`, whose target is `Users`
    below the faked Data volume's root `data`. Gives the firmlink's `alice` and the Data volume's root."""
    system, data = tmp_path / "system", tmp_path / "data"
    (system / "Users" / "alice").mkdir(parents=True)
    (data / "Users" / "alice").mkdir(parents=True)
    monkeypatch.setattr(store, "_PLATFORM", "darwin", raising=False)
    monkeypatch.setattr(store, "_DATA_ROOT", str(data), raising=False)
    firmlinks(
        monkeypatch, tmp_path, f"{system / 'Users'}\tUsers\n{system / 'Library' / 'Caches'}\tLibrary/Caches\n"
    )
    return system / "Users" / "alice", data


def test_on_macos_a_folder_a_firmlink_leads_to_is_walked_from_the_data_volume_s_root(
    lamp_arm: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """r2 review, F3. `/`, `/Users` and the Data volume's root share one device, so a walk up while the device
    holds ends at the sealed system volume. A project below a firmlink is walked on its Data volume path: the Data
    volume's root, then each folder down, is flushed before the first change in the project folder, and no folder
    above the Data volume's root, nor the system volume's, is flushed. The proof's ancestry starts at the Data
    volume's root."""
    saves = _new_root_saves(lamp_arm)
    alice, data = _mac(monkeypatch, tmp_path)
    root = alice / "project"
    log = namespace_log(monkeypatch)

    saves["save_record"](root)

    chain = [_ident(data), _ident(data / "Users"), _ident(alice), _ident(root)]
    assert flushed_first(log, root, chain) == chain
    flushed = {event[1] for event in log.events if event[0] == "fsync"}
    assert not flushed & {_ident(tmp_path), _ident(tmp_path / "system"), _ident(alice.parent)}
    first = (root / store._MACHINE / store._ANCHORED).read_text(encoding="ascii").splitlines()[1]
    assert first.startswith(f"{data.stat().st_dev} {data.stat().st_ino} ")


@pytest.mark.parametrize("table", ["unreadable", "unparsable", "empty"])
def test_on_macos_a_firmlinks_file_that_can_t_be_read_or_parsed_refuses_and_makes_nothing(
    lamp_arm: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, table: str
) -> None:
    """r2 review, F3: with no firmlinks to follow, no top is proven. A missing (ENOENT), unparsable or empty
    firmlinks file refuses the save with the fixed finding, and nothing is made."""
    saves = _new_root_saves(lamp_arm)
    alice, _ = _mac(monkeypatch, tmp_path)
    firmlinks(monkeypatch, tmp_path, {"unreadable": None, "unparsable": "/Users Users\n", "empty": ""}[table])

    with pytest.raises(RecordError) as caught:
        saves["save_record"](alice / "project")

    assert _refused_unproven(caught, "ENOENT" if table == "unreadable" else None)
    assert os.listdir(alice) == []


# --- btrfs, and the whole mountinfo row ------------------------------------------------------------------------------


def fake_mount(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, **fields: bytes) -> None:
    """Point the store's mount table at a copy of this process's own, in which the line of the mount that holds
    `tmp_path` has the `root`, `point`, `kind` and `options` given, or is `line` whole."""
    mount, lines = _mount_id(tmp_path), []
    for line in Path("/proc/self/mountinfo").read_bytes().splitlines(keepends=True):
        parts = line.rstrip(b"\n").split(b" ")
        if parts[0] == mount:
            dash = parts.index(b"-", 6)
            parts[3], parts[4] = fields.get("root", parts[3]), fields.get("point", parts[4])
            parts[dash + 1] = fields.get("kind", parts[dash + 1])
            parts[dash + 3] = fields.get("options", parts[dash + 3])
            line = fields.get("line", b" ".join(parts) + b"\n")
        lines.append(line)
    fake_table(monkeypatch, tmp_path, b"".join(lines))


@_linux
@pytest.mark.parametrize(
    "case",
    [
        (b"/vol", b"rw,ssd,subvolid=257,subvol=/vol", True),
        (b"/my\\040vol", b"rw,subvolid=258,subvol=/my\\040vol", True),
        (b"/vol/sub", b"rw,ssd,subvolid=257,subvol=/vol", False),
        (b"/vol", b"rw,ssd,subvolid=257", False),
    ],
    ids=["subvolume", "escaped-subvolume", "bind-of-a-subfolder", "no-subvol"],
)
def test_a_btrfs_subvolume_s_own_root_is_a_top_and_a_bind_of_its_subfolder_is_not(
    lamp_arm: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: tuple[bytes, bytes, bool]
) -> None:
    """The lead's btrfs ruling. A mounted btrfs subvolume (Fedora's `/home`) shows its root field as the
    subvolume's path, which equals its `subvol=` super option, decoded: it is a top, and a new project saves with
    its proof. A bind of a subfolder of it (its root isn't `subvol=`), or one with no `subvol=`, refuses with the
    fixed finding and makes nothing."""
    root, options, saves = case
    save = _new_root_saves(lamp_arm)["save_record"]
    holder = tmp_path / "holder"
    holder.mkdir()
    fake_mount(monkeypatch, tmp_path, root=root, kind=b"btrfs", options=options)

    if saves:
        save(holder / "project")
        assert holds_its_proof(holder / "project")
        return
    with pytest.raises(RecordError) as caught:
        save(holder / "project")
    assert _refused_unproven(caught, None) and os.listdir(holder) == []


@_linux
def test_a_mount_point_with_an_escaped_space_is_decoded_and_is_the_top(
    lamp_arm: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The kernel writes a space in a mount point as `\\040`: the decoded folder is the top, flushed first."""
    top = tmp_path / "my top"
    root = top / "project"
    top.mkdir()
    fake_mount(monkeypatch, tmp_path, root=b"/", point=os.fsencode(top).replace(b" ", b"\\040"))
    log = namespace_log(monkeypatch)

    _new_root_saves(lamp_arm)["save_record"](root)

    assert flushed_first(log, root, [_ident(top), _ident(root)]) == [_ident(top), _ident(root)]
    assert _ident(tmp_path) not in {event[1] for event in log.events if event[0] == "fsync"}


@_linux
@pytest.mark.parametrize("row", ["no-separator", "truncated", "no-newline", "bad-escape", "extra-field"])
def test_a_malformed_or_truncated_matching_mountinfo_row_refuses_with_the_fixed_text(
    lamp_arm: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, row: str
) -> None:
    """r2 review, medium (a). The whole matching row is checked: a row with no `-` separator, one cut short after
    its mount point, one with no closing newline, one with a backslash that isn't the kernel's four escapes
    (`\\777`), and one with a field too many after the separator prove no top. A new project's save is refused
    with the fixed finding, never a raw ValueError, and nothing is made."""
    holder = tmp_path / "holder"
    holder.mkdir()
    mount = _mount_id(tmp_path)
    line = next(
        line
        for line in Path("/proc/self/mountinfo").read_bytes().splitlines(keepends=True)
        if line.split(b" ")[0] == mount
    )
    parts = line.rstrip(b"\n").split(b" ")
    dash = parts.index(b"-", 6)
    parts[3] = b"/"
    broken = {
        "no-separator": parts[:dash] + parts[dash + 1 :],
        "truncated": parts[:5],
        "no-newline": parts,
        "bad-escape": [*parts[:3], b"/\\777", *parts[4:]],
        "extra-field": [*parts, b"more"],
    }[row]
    fake_mount(monkeypatch, tmp_path, line=b" ".join(broken) + (b"" if row == "no-newline" else b"\n"))

    with pytest.raises(RecordError) as caught:
        _new_root_saves(lamp_arm)["save_record"](holder / "project")

    assert _refused_unproven(caught, None) and os.listdir(holder) == []


# --- r2 review, medium (b): a dead writer's proof temporaries are reclaimed under the lock --------------------------

_DIES_IN_PROOF = r"""
import os, sys
from pathlib import Path

from benchhand_core.record import store

source, root, where = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
real_fsync, real_rename, renamed = os.fsync, os.rename, []

def fsync(fd):
    name = os.path.basename(os.readlink(f"/proc/self/fd/{fd}"))
    if where == "file" and name.startswith(".anchored."):
        os._exit(17)
    if where == "folder" and renamed and name == ".benchhand":
        os._exit(17)
    real_fsync(fd)

def rename(source, target, **folders):
    if target == "anchored" and where == "rename":
        os._exit(17)
    real_rename(source, target, **folders)
    if target == "anchored":
        renamed.append(target)

os.fsync, os.rename = fsync, rename
store.save_record(root, store.load_record(source))
"""
"""A save of the record at `source` into `root`, killed by `os._exit` in its proof's write: at the flush of the
temporary file (`file`), at its rename (`rename`), or at the flush of `.benchhand/` after it (`folder`)."""


@_linux
@pytest.mark.parametrize("where", ["file", "rename", "folder"])
def test_a_writer_that_died_writing_the_proof_leaves_temporaries_the_next_save_reclaims_and_proves(
    lamp_arm: Path, tmp_path: Path, where: str
) -> None:
    """r2 review, medium (b). A writer dies at the flush of the proof's temporary file, at its rename or at the
    flush of `.benchhand/` after it. The second such death has already removed the first one's temporary: it held
    the record transaction lock, the only place a proof is written. The next save removes what is left and still
    proves the chain. A death after the rename leaves the proof itself, which the next save keeps."""
    root = tmp_path / "project"
    command = [sys.executable, "-c", _DIES_IN_PROOF, str(lamp_arm), str(root), where]
    machine = root / store._MACHINE
    found: list[list[str]] = []
    for _ in range(1 if where == "folder" else 2):
        done = subprocess.run(command, capture_output=True, text=True, timeout=WAIT, check=False)
        assert done.returncode == CRASHED, done.stderr[-2000:]
        found.append([name for name in os.listdir(machine) if name.startswith(".anchored.")])
    if where != "folder":  # the second writer, which held the lock, reclaimed the first one's
        assert len(found[0]) == len(found[1]) == 1 and found[0] != found[1]
    else:
        assert found == [[]] and (machine / store._ANCHORED).is_file()

    _new_root_saves(lamp_arm)["save_record"](root)

    assert [name for name in os.listdir(machine) if "anchored" in name] == [store._ANCHORED]
    assert holds_its_proof(root) and store.load_record(root) == store.load_record(lamp_arm)
