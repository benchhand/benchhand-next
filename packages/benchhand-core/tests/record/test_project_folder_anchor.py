# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The project folder's chain, proven on disk (spec 005, FR-006; bead bhn-9qao; PR #184 review r7, rulings A, B, D).

Every save flushes each folder from the top of the project's file system down to the project folder before it
makes or writes anything inside it, and makes a missing folder in place. Only after all of that, from a top it can
prove, does it write the proof `.benchhand/anchored` into the project folder. A folder the user can search but not
read is skipped only when that proof is there. Faults are injected at exact calls (an `os.fsync` that raises, or
that kills a child process with `os._exit`), threads meet at events, and nothing waits on time. The mount table is
faked through one seam, `store._MOUNTINFO`, since a real bind mount needs privileges. Every test runs on a copy of
the migrated lamp-arm record in tmp_path."""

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


def anchored(folder: Path) -> list[Ident]:
    """The folders above `folder`, from the root of its file system down: the flushes asked for before anything is
    made in `folder`. The oracle, worked out apart from the store's walk; it needs every one readable."""
    device, found = folder.stat().st_dev, []
    above = folder.parent
    while above.stat().st_dev == device:
        found.append(above)
        if above.parent == above:
            break
        above = above.parent
    if not all(os.access(path, os.R_OK) for path in found):
        pytest.skip("tmp_path needs every folder above it readable")
    return [_ident(path) for path in reversed(found)]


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


@pytest.mark.parametrize("save", ["save_record", "save_document", "save_decision"])
def test_a_retry_after_two_writers_died_making_the_chain_flushes_every_folder_from_the_anchor_down_first(
    lamp_arm: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, save: str
) -> None:
    """The bead's case. Writer A makes a higher folder, `high`, and dies right before it flushes `holder`, the
    folder that holds it. Writer B finds `high` and dies right before its own flush of `holder`. The retry, by each
    save that makes its folder, flushes every folder from the top of the file system down, `holder` included,
    before it makes or writes anything inside the project folder, and only then writes the proof."""
    saves = _new_root_saves(lamp_arm)
    holder = tmp_path / "holder"
    holder.mkdir()
    high = holder / "high"
    root = high / "project"
    die_at_flush(lamp_arm, root, holder)
    assert high.is_dir()
    die_at_flush(lamp_arm, root, holder)
    log = namespace_log(monkeypatch)

    saves[save](root)

    chain = anchored(root)
    assert _ident(holder) in chain
    assert flushed_first(log, root, chain) == chain
    assert (root / documents.DESIGN).is_dir() and holds_its_proof(root)
    assert os.listdir(holder) == ["high"] and os.listdir(high) == ["project"]


@pytest.mark.parametrize("save", ["save_record", "save_document", "save_decision", "save_document_text"])
def test_every_save_flushes_every_folder_from_the_anchor_down_before_its_first_write_in_the_project(
    lamp_arm: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, save: str
) -> None:
    """The anchor rule is one helper every save path goes through: a project folder made, with two folders above
    it, by a writer that never flushed them (`os.makedirs`, as a killed writer or the user leaves it) gets every
    folder from the anchor down flushed, top-down, before the first change inside it, by each save path."""
    saves: dict[str, Callable[[Path], object]] = _new_root_saves(lamp_arm)
    text = (lamp_arm / documents.PRODUCT.path).read_text(encoding="utf-8")
    saves["save_document_text"] = lambda root: store.save_document_text(root, documents.PRODUCT, text)
    root = tmp_path / "holder" / "high" / "project"
    os.makedirs(root)
    log = namespace_log(monkeypatch)

    saves[save](root)

    chain = anchored(root)
    assert flushed_first(log, root, chain) == chain
    assert (root / documents.DESIGN).is_dir() and not (root / store.TXN_JOURNAL).exists()
    assert holds_its_proof(root)


@pytest.mark.parametrize("where", ["anchor", "above-the-holder", "holder", "project"])
def test_an_eio_from_any_flush_of_the_chain_refuses_the_save_with_the_fixed_text(
    lamp_arm: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, where: str
) -> None:
    """No flush is skipped but by ruling D's EACCES or EPERM from the open, with the proof: EIO from the flush of
    the anchor, of a folder above the one that holds the project folder, of that one, or of the project folder
    itself refuses the save with the fixed message and `EIO`, and no record folder and no proof is made."""
    saves = _new_root_saves(lamp_arm)
    root = tmp_path / "project"
    anchor = tmp_path
    while anchor.parent != anchor and anchor.parent.stat().st_dev == tmp_path.stat().st_dev:
        anchor = anchor.parent
    above = tmp_path.parent.parent
    if not (os.access(anchor, os.R_OK) and above.is_relative_to(anchor) and above != anchor):
        pytest.skip("tmp_path needs a readable anchor and a folder between it and tmp_path's parent")
    folder = {"anchor": anchor, "above-the-holder": above, "holder": tmp_path, "project": root}[where]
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

    if platform == "darwin":
        saves["save_record"](root)
        assert holds_its_proof(root)
        return
    with pytest.raises(RecordError) as caught:
        saves["save_record"](root)
    assert _refused_unproven(caught, None) and not root.parent.exists()
