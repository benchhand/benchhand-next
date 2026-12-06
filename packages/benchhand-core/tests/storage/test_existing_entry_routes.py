# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Route tests for the existing-entry findings p2a covers (bhn-gqey.5; design note section 5): finding 1, the
bounded cleanup; the `storage/paths.py` half of finding 6, `Folder.remove` and `Folder.rename`; finding 4, a
state file with an ACL grant. Each uses only the public route, so it runs on the base `e3755fef` too, where it
fails, and passes at the p2a head."""

from __future__ import annotations

import os
import shutil
import sqlite3
import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest
from benchhand_core.storage import ProjectLayout, ancestry, bounds, state
from benchhand_core.storage.bounds import Budgets, remove_folder
from benchhand_core.storage.paths import Folder, PathRefusal, ProjectAnchor, RootName
from benchhand_core.storage.state import StateDatabase, StateUnavailable, storage_registry


@pytest.fixture
def project(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    root.mkdir(mode=0o755)
    os.chmod(root, 0o755)
    return root


@pytest.fixture
def sealed(project: Path) -> Iterator[Folder]:
    with ProjectAnchor.open(ProjectLayout(project)) as anchor:
        root = anchor.root(RootName.sealed, create=True)
        assert not isinstance(root, PathRefusal), root
        with root:
            folder = root.folder()
            assert not isinstance(folder, PathRefusal), folder
            with folder:
                yield folder


def _plant(path: Path, hostile: str) -> None:
    """`hostile` at `path`: a file others can write, a FIFO or a link to a file outside."""
    if hostile == "writable":
        path.write_bytes(b"theirs")
        path.chmod(0o666)
    elif hostile == "fifo":
        os.mkfifo(path)
    else:
        outside = path.parent.parent / f"outside-{path.name}"
        outside.write_bytes(b"outside")
        path.symlink_to(outside)


_HOSTILE = ["writable", "fifo", "link"]


# --- finding 1: the bounded cleanup -------------------------------------------------------------------------


@pytest.mark.parametrize("hostile", _HOSTILE)
def test_the_cleanup_refuses_a_hostile_leaf_and_keeps_the_whole_tree(tmp_path: Path, hostile: str) -> None:
    """T1, T1m: a leftover whose second leaf is hostile; the cleanup refuses and the clean first leaf is kept (the
    plan pass checks every leaf before anything is removed). At `e3755fef` both were unlinked."""
    parent = tmp_path / "parent"
    leftover = parent / "leftover"
    leftover.mkdir(parents=True, mode=0o700)
    os.chmod(parent, 0o755)
    (leftover / "a").write_bytes(b"ours")
    _plant(leftover / "b", hostile)
    chain = ancestry.open_folder(parent)
    try:
        with pytest.raises(ancestry.Breach):
            remove_folder(chain, "leftover", Budgets.from_registry())
    finally:
        chain.close()
    assert sorted(os.listdir(leftover)) == ["a", "b"]
    assert (leftover / "a").read_bytes() == b"ours"


def test_the_cleanup_removes_a_clean_leftover(tmp_path: Path) -> None:
    """T1r: after the fix, the leftover is removed whole."""
    parent = tmp_path / "parent"
    (parent / "leftover" / "sub").mkdir(parents=True, mode=0o700)
    os.chmod(parent, 0o755)
    (parent / "leftover" / "sub" / "a").write_bytes(b"ours")
    chain = ancestry.open_folder(parent)
    try:
        remove_folder(chain, "leftover", Budgets.from_registry())
    finally:
        chain.close()
    assert os.listdir(parent) == []


# --- finding 6, the `paths.py` half: remove and rename check the leaf --------------------------------------


def test_a_batch_removal_plans_every_tree_before_it_removes_any(sealed: Folder, project: Path) -> None:
    """`remove_folders` (Q13): the plan pass covers every tree first, so a hostile leaf in the second tree keeps
    the first one whole; once fixed, both go."""
    folder = project / ".benchhand" / "sealed"
    for name in ("one", "two"):
        (folder / name).mkdir()
        (folder / name / "a").write_bytes(b"ours")
    (folder / "two" / "a").chmod(0o666)
    with pytest.raises(ancestry.Breach):
        bounds.remove_folders(sealed, ("one", "two"), Budgets.from_registry())
    assert sorted(os.listdir(folder)) == ["one", "two"]
    (folder / "two" / "a").chmod(0o644)
    bounds.remove_folders(sealed, ("one", "two"), Budgets.from_registry())
    assert os.listdir(folder) == []


@pytest.mark.parametrize("hostile", _HOSTILE)
def test_remove_refuses_a_hostile_leaf_and_keeps_it(sealed: Folder, project: Path, hostile: str) -> None:
    """T8: at `e3755fef` a file others could write, or a link, was unlinked."""
    path = project / ".benchhand" / "sealed" / "x"
    _plant(path, hostile)
    result = sealed.remove("x")
    assert isinstance(result, PathRefusal)
    assert os.path.lexists(path)
    assert str(project) not in result.finding.model_dump_json()


def test_remove_refuses_a_folder_others_can_write(sealed: Folder, project: Path) -> None:
    path = project / ".benchhand" / "sealed" / "open"
    path.mkdir()
    path.chmod(0o777)
    assert isinstance(sealed.remove("open"), PathRefusal)
    assert path.is_dir()


def test_rename_refuses_a_source_others_can_write_and_both_names_stay(sealed: Folder, project: Path) -> None:
    """T9: at `e3755fef` the shared file was moved."""
    folder = project / ".benchhand" / "sealed"
    _plant(folder / "a", "writable")
    assert isinstance(sealed.rename("a", sealed, "b"), PathRefusal)
    assert sorted(os.listdir(folder)) == ["a"]


def test_rename_refuses_a_destination_others_can_write_and_both_names_stay(
    sealed: Folder, project: Path
) -> None:
    """T9: at `e3755fef` the shared destination was replaced."""
    folder = project / ".benchhand" / "sealed"
    (folder / "a").write_bytes(b"ours")
    _plant(folder / "b", "writable")
    assert isinstance(sealed.rename("a", sealed, "b"), PathRefusal)
    assert (folder / "a").read_bytes() == b"ours"
    assert (folder / "b").read_bytes() == b"theirs"


def test_rename_of_clean_entries_still_moves(sealed: Folder, project: Path) -> None:
    folder = project / ".benchhand" / "sealed"
    (folder / "a").write_bytes(b"ours")
    os.chmod(folder / "a", 0o644)
    assert sealed.rename("a", sealed, "b") is None
    assert sorted(os.listdir(folder)) == ["b"]


# --- finding 4: a state file with an ACL grant -------------------------------------------------------------


def _setfacl(path: Path, spec: str) -> None:
    if shutil.which("setfacl") is None:
        pytest.skip("setfacl is not installed")
    done = subprocess.run(["setfacl", "-m", spec, str(path)], capture_output=True, check=False)  # noqa: S603
    if done.returncode != 0:
        pytest.skip("ACLs are off on this file system")


@pytest.mark.parametrize("grant", ["r", "rw"])
def test_a_private_state_file_with_an_acl_grant_never_reaches_sqlite(
    project: Path, monkeypatch: pytest.MonkeyPatch, grant: str
) -> None:
    """T5: a user-owned 0600 `state.sqlite` with `u:nobody:<grant>` is refused before SQLite; its mode and bytes
    are unchanged. At `e3755fef` it was opened."""
    limits = state.StateLimits(busy_timeout_s=0.2)
    first = storage_registry().open(ProjectLayout(project), None, limits)
    assert isinstance(first.state, StateDatabase)
    path = first.state.path
    first.state.close()
    path.chmod(0o600)
    _setfacl(path, f"u:nobody:{grant}")
    path.chmod(0o600)  # the mode alone passes; only the named ACL entry is left to refuse it
    before = (path.read_bytes(), path.stat().st_mode)
    calls: list[str] = []
    real = sqlite3.connect

    def recording(database: str, *args: object, **kwargs: object) -> sqlite3.Connection:
        calls.append(database)
        return real(database, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(state.sqlite3, "connect", recording)
    opening = storage_registry().open(ProjectLayout(project), None, limits)
    if isinstance(opening.state, StateDatabase):
        opening.state.close()
    assert isinstance(opening.state, StateUnavailable)
    assert calls == []
    assert (path.read_bytes(), path.stat().st_mode) == before
