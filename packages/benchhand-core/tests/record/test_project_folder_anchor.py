# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The project folder's durable anchor (spec 005, FR-006; bead bhn-9qao; PR #184 review r7, rulings A and D).

Every save puts each folder from the durable anchor, the root of the file system that holds the project, down to
the project folder on disk before it makes or writes anything inside the project. A folder a save makes is built
under a temporary name with its marker (`store._LINKING`) and moved into place. The marker stays until the folder
that holds it is flushed, so a retry that can't flush that folder is refused, in any thread or process. Faults are
injected at exact calls (an `os.fsync` that raises, or that kills a child process with `os._exit`), threads meet
at events, and nothing waits on time. Every test runs on a copy of the migrated lamp-arm record in tmp_path."""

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
from benchhand_core.storage.bundles import PublishUnsupportedError

from .test_record_journal_durability import (
    CRASHED,
    Ident,
    NamespaceLog,
    _folder_of,
    _ident,
    _new_root_saves,
    _not_as_root,
    _refused_unwritable,
    holds_only_its_marker,
    inside,
    namespace_log,
    search_only,
)
from .test_record_transaction import WAIT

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


def die_at_flush(source: Path, root: Path, folder: Path) -> None:
    """Run a save into `root` in a child process that dies right before it flushes `folder`, and check it did."""
    command = [sys.executable, "-c", _DIES_AT_FLUSH, str(source), str(root), str(folder)]
    done = subprocess.run(command, capture_output=True, text=True, timeout=WAIT, check=False)
    assert done.returncode == CRASHED, done.stderr[-2000:]


def anchored(folder: Path) -> list[Ident]:
    """The folders above `folder` that this user can read, from the root of its file system down: the flushes the
    anchor rule asks for before anything is made in `folder`. The oracle, worked out apart from the store's walk."""
    device, found = folder.stat().st_dev, []
    above = folder.parent
    while above.stat().st_dev == device:
        found.append(above)
        if above.parent == above:
            break
        above = above.parent
    return [_ident(path) for path in reversed(found) if os.access(path, os.R_OK)]


def flushed_first(log: NamespaceLog, root: Path, chain: list[Ident]) -> list[Ident]:
    """The folders of `chain` in the order the log first flushed them, before the first change inside `root`."""
    below, order = inside(root), []
    for event in log.events:
        if event[0] != "fsync" and event[1] in below:
            break
        if event[0] == "fsync" and event[1] in chain and event[1] not in order:
            order.append(event[1])
    return order


def markers(top: Path) -> list[Path]:
    """Each folder below `top` that carries the marker of a folder whose entry may not be on disk."""
    return sorted(
        Path(at) for at, _, _ in os.walk(top) if (Path(at) / store._MACHINE / store._LINKING).exists()
    )


def leftovers(folder: Path) -> list[str]:
    """What a save left in `folder` under the temporary name it builds new folders with."""
    return [name for name in os.listdir(folder) if name.startswith(store._MAKING_PREFIX)]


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


# --- item 1: the anchor gap ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("save", ["save_record", "save_document", "save_decision"])
def test_a_retry_after_two_writers_died_making_the_chain_flushes_every_folder_from_the_anchor_down_first(
    lamp_arm: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, save: str
) -> None:
    """The bead's case. Writer A makes a higher folder, `high`, and dies right before it flushes `holder`, the
    folder that holds it. Writer B finds `high`, goes on to the project folder and dies right before its own flush
    of `holder`. The retry, by each save that makes its folder, flushes every folder from the anchor down, `holder`
    included, before it makes or writes anything inside the project folder."""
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
    assert (root / documents.DESIGN).is_dir() and markers(holder) == [] and leftovers(holder) == []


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


@pytest.mark.parametrize("where", ["anchor", "above-the-holder", "holder", "project"])
def test_an_eio_from_any_flush_of_the_chain_refuses_the_save_with_the_fixed_text(
    lamp_arm: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, where: str
) -> None:
    """No flush is skipped but by ruling D's EACCES or EPERM from the open: EIO from the flush of the anchor, of a
    folder above the one that holds the project folder, of that one, or of the project folder itself refuses the
    save with the fixed message and `EIO`, and no record folder is made."""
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
    assert not (root / documents.DESIGN).exists()


# --- ruling D: a folder a save made and couldn't flush, under a folder the user can search but not read -----------


@_not_as_root
@pytest.mark.parametrize("refused", ["another-process", "unreachable"])
def test_a_project_folder_a_save_made_and_couldnt_flush_refuses_its_retry_under_a_search_only_parent(
    lamp_arm: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, refused: str
) -> None:
    """r7 g1 and g2. The first save makes the project folder in `parent` and never flushes `parent`: it dies in a
    child process right before that flush (`another-process`), or the flush fails after `parent` lost its search
    permission, so the refused save can reach nothing in it (`unreachable`). With `parent` then search-only, a
    retry in this process is refused with EACCES and makes nothing inside. Once `parent` can be read again, the
    retry flushes it, saves, and leaves no marker."""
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

    with search_only(parent), pytest.raises(RecordError) as caught:
        saves["save_record"](root)

    assert _refused_unwritable(caught, "EACCES")
    assert holds_only_its_marker(root)
    saves["save_record"](root)
    assert store.load_record(root) == store.load_record(lamp_arm) and markers(parent) == []


@_not_as_root
def test_a_second_thread_that_finds_a_new_project_folder_while_its_maker_is_refused_is_refused_too(
    lamp_arm: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """r7 F1. The maker's flush of `parent` fails with EIO, and the maker is held right there, before it can do
    anything about the failure. `parent` is then search-only. A second thread that finds the new project folder
    now can't flush `parent`: it is refused with EACCES, never let through as a project whose entry is on disk,
    and it writes nothing inside. The maker is then refused with EIO."""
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

    assert _refused_unwritable(caught, "EACCES")
    assert holds_only_its_marker(root)
    assert [str(refusal).count("(EIO)") for refusal in outcome] == [1]


# --- F2: markers cleared per folder, bounded, and never a proof ----------------------------------------------------


@_not_as_root
def test_a_project_folder_flushed_into_its_parent_saves_under_a_search_only_parent_though_its_own_flush_failed(
    lamp_arm: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """r7 F2, cleared per folder. The first save makes the project folder and flushes it into `parent`; then the
    flush of the project folder itself fails. Its marker went once `parent` was flushed, so with `parent` then
    search-only the retry saves: the folder's entry is on disk, and only what the failed flush left is redone."""
    saves = _new_root_saves(lamp_arm)
    parent = tmp_path / "parent"
    parent.mkdir()
    root = parent / "project"
    refused_once(monkeypatch, lambda: saves["save_record"](root), root)
    assert markers(parent) == []

    with search_only(parent):
        saves["save_record"](root)

    assert store.load_record(root) == store.load_record(lamp_arm)


def test_a_refused_make_leaves_one_marker_on_the_folder_it_couldnt_link_and_a_flushing_retry_none(
    lamp_arm: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """r7 F2, bounded. A save makes `high/middle/project` and the flush of `middle` fails. `high` and `middle`
    were flushed into the folders that hold them, so only `project` keeps its marker. A retry that fails the same
    way leaves that one marker and adds none. A retry that flushes `middle` saves and leaves none."""
    saves = _new_root_saves(lamp_arm)
    root = tmp_path / "high" / "middle" / "project"

    refused_once(monkeypatch, lambda: saves["save_record"](root), root.parent)
    assert markers(tmp_path) == [root]
    refused_once(monkeypatch, lambda: saves["save_record"](root), root.parent)
    assert markers(tmp_path) == [root]

    saves["save_record"](root)

    assert markers(tmp_path) == [] and store.load_record(root) == store.load_record(lamp_arm)
    assert os.listdir(tmp_path / "high") == ["middle"] and leftovers(tmp_path) == []


@_not_as_root
def test_a_copied_marker_is_never_taken_for_a_flush_of_the_copy_s_parent(
    lamp_arm: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """r7 F2: only a marker's absence lets a flush be skipped, so a copy can't pass for a proof. A folder copied
    with a refused make's project folder (`cp -r`) carries its marker: a save into the copy under a search-only
    parent is refused with EACCES. Once that parent can be read, the save flushes it and the marker goes."""
    saves = _new_root_saves(lamp_arm)
    parent = tmp_path / "parent"
    parent.mkdir()
    refused_once(monkeypatch, lambda: saves["save_record"](parent / "project"), parent)
    copy = tmp_path / "copy"
    shutil.copytree(parent, copy, symlinks=True)

    with search_only(copy), pytest.raises(RecordError) as caught:
        saves["save_record"](copy / "project")

    assert _refused_unwritable(caught, "EACCES")
    saves["save_record"](copy / "project")
    assert markers(copy) == [] and markers(parent) == [parent / "project"]


@_not_as_root
def test_a_folder_made_by_hand_where_a_refused_make_was_saves_under_a_search_only_parent(
    lamp_arm: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """r7 F2, a reused inode: nothing is known of a folder by its inode. A refused make leaves its project folder
    and marker; the user removes that folder and makes a new, empty one by hand at the same name, which may get the
    same inode back. The marker went with the old folder, so the new one is an existing project (ruling D) and,
    under a search-only parent, it saves."""
    saves = _new_root_saves(lamp_arm)
    parent = tmp_path / "parent"
    parent.mkdir()
    root = parent / "project"
    refused_once(monkeypatch, lambda: saves["save_record"](root), parent)
    shutil.rmtree(root)
    root.mkdir()

    with search_only(parent):
        saves["save_record"](root)

    assert store.load_record(root) == store.load_record(lamp_arm)


# --- the no-replace rename that shows a made folder ----------------------------------------------------------------


def test_a_save_that_loses_the_race_to_make_its_project_folder_saves_into_the_winner_s_and_leaves_nothing(
    lamp_arm: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Another writer makes the project folder between this save's check and its rename. The rename never replaces
    it: the save removes what it built, starts over, finds the folder there, flushes its parent and saves into it."""
    saves = _new_root_saves(lamp_arm)
    root = tmp_path / "project"
    real, raced = store.rename_noreplace, []

    def racing(src_dir_fd: int, source: str, dst_dir_fd: int, target: str) -> None:
        if not raced:
            raced.append(target)
            os.mkdir(target, dir_fd=dst_dir_fd)
        real(src_dir_fd, source, dst_dir_fd, target)

    monkeypatch.setattr(store, "rename_noreplace", racing)

    saves["save_record"](root)

    assert raced == ["project"]
    assert store.load_record(root) == store.load_record(lamp_arm)
    assert leftovers(tmp_path) == [] and markers(tmp_path) == []


def test_a_file_system_with_no_no_replace_rename_refuses_a_new_project_folder_and_leaves_nothing(
    lamp_arm: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Where the file system can't rename without replacing, a new folder can't be shown with its marker. The save
    is refused with the fixed message and the errno's name, and nothing it built is left."""
    saves = _new_root_saves(lamp_arm)
    root = tmp_path / "high" / "project"

    def unsupported(src_dir_fd: int, source: str, dst_dir_fd: int, target: str) -> None:
        raise PublishUnsupportedError(errno.EINVAL, "the file system has no no-replace rename")

    monkeypatch.setattr(store, "rename_noreplace", unsupported)

    with pytest.raises(RecordError) as caught:
        saves["save_record"](root)

    assert _refused_unwritable(caught, "EINVAL")
    assert not root.parent.exists() and leftovers(tmp_path) == []
