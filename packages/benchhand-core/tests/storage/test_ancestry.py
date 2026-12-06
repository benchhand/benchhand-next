# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Protected ancestry: storage changes nothing below a folder that another local user could change (spec 003,
FR-063; research R16; ADR-0025; lead rulings 2026-12-05, bhn-mol-9jv.11).

Real folders with real modes on the test's own file system (ext4 in CI, XFS on the dev host), and real POSIX ACLs
written with `os.setxattr` where the file system takes them. What a test can't make for real is monkeypatched,
and each such test says so: an owner other than this user (`os.fstat`), the file-system type (`_linux_fs_type`),
a failing `getxattr`, and the macOS libSystem calls (`ancestry._darwin`, the module's ctypes seam)."""

from __future__ import annotations

import contextlib
import ctypes
import errno
import os
import struct
import subprocess
import sys
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from benchhand_core.storage import ProjectLayout, ancestry
from benchhand_core.storage import paths as storage_paths
from benchhand_core.storage import state as state_module
from benchhand_core.storage.bounds import Assembly, BoundsRefusal, Budgets, assemble
from benchhand_core.storage.paths import Folder, PathRefusal, ProjectAnchor, RootName, SafeRoot, StateAnchor
from benchhand_core.storage.state import StateUnavailable, StateUnavailableReason, storage_registry

UNPROTECTED = "storage.ancestry_unprotected"
_FIX = "remove group and other write from the project folder and its parents"


@pytest.fixture
def project(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    root.mkdir(mode=0o755)
    root.chmod(0o755)
    return root


def _anchor(project: Path) -> ProjectAnchor:
    return ProjectAnchor.open(ProjectLayout(project))


def _root(anchor: ProjectAnchor, name: RootName) -> SafeRoot:
    root = anchor.root(name, create=True)
    assert isinstance(root, SafeRoot), root
    return root


def _tree(top: Path) -> list[tuple[str, int, bytes]]:
    """Every entry below `top` with its mode and, for a file, its bytes: what "nothing changed" compares."""
    entries = []
    for path in sorted(top.rglob("*")):
        data = path.read_bytes() if path.is_file() and not path.is_symlink() else b""
        entries.append((path.relative_to(top).as_posix(), path.lstat().st_mode, data))
    return entries


def _unprotected(result: object, tmp_path: Path, why: str, path: str | None = None) -> PathRefusal:
    """`result` is a `storage.ancestry_unprotected` refusal for the reason `why`, naming `path`, quoting no host
    path."""
    assert isinstance(result, PathRefusal), result
    assert result.finding.code == UNPROTECTED, result.finding
    assert why in result.finding.message, result.finding.message
    assert result.finding.path == path
    assert str(tmp_path) not in result.finding.model_dump_json()
    return result


def _write(project: Path) -> object:
    """A create in the staging root of a fresh anchor: the result, a handle closed here or a refusal."""
    with _anchor(project) as anchor:
        root = anchor.root(RootName.sealed, create=True)
        if isinstance(root, PathRefusal):
            return root
        with root:
            made = root.create_file("file")
            if isinstance(made, int):
                os.close(made)
            return made


def _shared(tmp_path: Path, mode: int) -> Path:
    """A folder of this user's with `mode`, holding the project folder, 0755."""
    folder = tmp_path / "shared"
    folder.mkdir()
    (folder / "project").mkdir()
    (folder / "project").chmod(0o755)
    folder.chmod(mode)
    return folder / "project"


def _foreign(monkeypatch: pytest.MonkeyPatch, folder: Path, uid: int) -> None:
    """Monkeypatched: `fstat` of the held `folder` shows it owned by `uid`, as no test can chown for real."""
    real = os.fstat
    identity = (folder.stat().st_dev, folder.stat().st_ino)

    def fstat(fd: int) -> os.stat_result:
        found = real(fd)
        if (found.st_dev, found.st_ino) != identity:
            return found
        fields = list(found)
        fields[4] = uid
        return os.stat_result(fields)

    monkeypatch.setattr(ancestry.os, "fstat", fstat)


# --- the pass cases -----------------------------------------------------------------------------------------


@pytest.mark.parametrize("mode", [0o755, 0o700])
def test_a_stock_home_chain_of_0755_or_0700_folders_is_written(project: Path, mode: int) -> None:
    project.chmod(mode)
    assert isinstance(_write(project), int)
    assert (project / ".benchhand" / "sealed" / "file").is_file()


def test_a_sticky_ancestor_whose_next_folder_is_this_users_is_written(tmp_path: Path) -> None:
    project = _shared(tmp_path, 0o1777)  # a /tmp-like folder
    assert isinstance(_write(project), int)


def test_under_umask_002_storage_makes_its_own_folders_0755_and_writes_through_them(project: Path) -> None:
    """Lead ruling 3's other half: storage's own folders are 0755 before the umask, so umask 002 doesn't make it
    refuse what it made."""
    previous = os.umask(0o002)
    try:
        assert isinstance(_write(project), int)
    finally:
        os.umask(previous)
    assert (project / ".benchhand").stat().st_mode & 0o777 == 0o755
    assert (project / ".benchhand" / "sealed").stat().st_mode & 0o777 == 0o755


# --- the mode and owner refusals ----------------------------------------------------------------------------


def test_a_group_writable_ancestor_without_the_sticky_bit_refuses(tmp_path: Path) -> None:
    project = _shared(tmp_path, 0o775)
    _unprotected(_write(project), tmp_path, ancestry.SHARED)
    assert list(project.iterdir()) == []


def test_a_0775_project_folder_as_umask_002_checks_it_out_refuses_with_the_fix(tmp_path: Path) -> None:
    """Lead ruling 3: umask 002 and user-private groups give 0775 project folders; group membership can't be
    established, so they are refused, the fix named in words and no host path."""
    previous = os.umask(0o002)
    try:
        project = tmp_path / "checkout"
        project.mkdir()
        assert project.stat().st_mode & 0o777 == 0o775
        refused = _unprotected(_write(project), tmp_path, _FIX)
    finally:
        os.umask(previous)
    assert refused.finding.message.startswith("The project folder ")
    assert list(project.iterdir()) == []


def test_a_group_writable_folder_in_the_project_refuses_and_names_it(project: Path, tmp_path: Path) -> None:
    (project / ".benchhand").mkdir(mode=0o755)
    (project / ".benchhand").chmod(0o775)
    _unprotected(_write(project), tmp_path, ancestry.SHARED, ".benchhand")
    assert list((project / ".benchhand").iterdir()) == []


def test_a_sticky_folder_written_in_gets_no_sticky_exception(project: Path, tmp_path: Path) -> None:
    sealed = project / ".benchhand" / "sealed"
    sealed.mkdir(parents=True)
    (project / ".benchhand").chmod(0o755)
    sealed.chmod(0o1777)
    _unprotected(_write(project), tmp_path, ancestry.WRITTEN_SHARED, ".benchhand/sealed")
    assert list(sealed.iterdir()) == []


def test_an_ancestor_owned_by_another_user_refuses(
    project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _foreign(monkeypatch, tmp_path, os.geteuid() + 1)
    _unprotected(_write(project), tmp_path, ancestry.OWNED)
    monkeypatch.undo()
    assert list(project.iterdir()) == []


def test_an_ancestor_owned_by_root_is_trusted(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _foreign(monkeypatch, project.parent, 0)
    assert isinstance(_write(project), int)


def test_a_sticky_ancestor_whose_next_folder_is_another_users_refuses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = _shared(tmp_path, 0o1777)
    _foreign(monkeypatch, project, os.geteuid() + 1)
    _unprotected(_write(project), tmp_path, ancestry.STICKY)
    monkeypatch.undo()
    assert list(project.iterdir()) == []


# --- finding 2: mutations through a held root after a folder above it was opened up -----------------------


@contextlib.contextmanager
def _staging(project: Path) -> Iterator[SafeRoot]:
    """The staging root, held, with a file `kept` and a folder `folder` in it."""
    with _anchor(project) as anchor, _root(anchor, RootName.staging) as staging:
        (project / ".benchhand" / "staging" / "kept").write_bytes(b"kept\n")
        (project / ".benchhand" / "staging" / "folder").mkdir()
        yield staging


def _make_private_child(root: SafeRoot) -> object:
    with _held(root) as folder:
        made = folder.make_private_child("child")
        if isinstance(made, Folder):
            made.close()
        return made


def _link(root: SafeRoot) -> object:
    with _held(root) as source, _held(root) as target:
        return source.link("kept", target, "linked")


_STAGING_OPS: dict[str, Callable[[SafeRoot], object]] = {
    "create_file": lambda root: root.create_file("new"),
    "replace": lambda root: root.replace("kept", b"other\n"),
    "remove": lambda root: root.remove("kept"),
    "make_folders": lambda root: root.make_folders("a/b"),
    "folder-create": lambda root: root.folder("c", create=True),
    "rename": lambda root: root.rename("kept", "renamed"),
    "make_private_child": _make_private_child,
    "link": _link,
    "assemble": lambda root: assemble(root, Budgets.from_registry(), lambda _a, _b: None),
}


def _held(root: SafeRoot) -> Folder:
    held = root.folder()
    assert isinstance(held, Folder)
    return held


@pytest.mark.parametrize("op", sorted(_STAGING_OPS))
def test_each_staging_mutation_refuses_once_a_folder_above_the_held_root_is_opened_up(
    project: Path, tmp_path: Path, op: str
) -> None:
    """Finding 2 of #194's review: the staging root is held, then `.benchhand/` turns group-writable. Every
    mutation through the held root refuses and the tree is byte-identical."""
    with _staging(project) as staging:
        (project / ".benchhand").chmod(0o775)
        before = _tree(project)
        _unprotected(_STAGING_OPS[op](staging), tmp_path, ancestry.SHARED, ".benchhand")
        assert _tree(project) == before


@pytest.mark.parametrize("side", ["source", "target"])
def test_a_rename_refuses_when_only_one_side_is_opened_up(project: Path, tmp_path: Path, side: str) -> None:
    """Both folders of a rename go through the choke point: a loosened source or target alone refuses."""
    with _anchor(project) as anchor, _root(anchor, RootName.staging) as staging:
        with _root(anchor, RootName.sealed) as sealed:
            (project / ".benchhand" / "staging" / "kept").write_bytes(b"kept\n")
            opened = ".benchhand/staging" if side == "source" else ".benchhand/sealed"
            (project / opened).chmod(0o770)
            before = _tree(project)
            result = staging.rename("kept", "moved", into=sealed)
            _unprotected(result, tmp_path, ancestry.SHARED, opened)
            assert _tree(project) == before


@pytest.mark.parametrize("side", ["source", "target"])
def test_a_link_refuses_when_only_one_side_is_opened_up(project: Path, tmp_path: Path, side: str) -> None:
    with _anchor(project) as anchor, _root(anchor, RootName.staging) as staging:
        with _root(anchor, RootName.sealed) as sealed, _held(staging) as source, _held(sealed) as target:
            (project / ".benchhand" / "staging" / "kept").write_bytes(b"kept\n")
            opened = ".benchhand/staging" if side == "source" else ".benchhand/sealed"
            (project / opened).chmod(0o770)
            before = _tree(project)
            _unprotected(source.link("kept", target, "linked"), tmp_path, ancestry.SHARED, opened)
            assert _tree(project) == before


@pytest.mark.parametrize("mode", [0o666, 0o646], ids=["0666", "0646"])
def test_a_link_from_a_file_others_can_write_is_refused_and_links_nothing(
    project: Path, tmp_path: Path, mode: int
) -> None:
    """PR #207 round 5: a hard link shares the inode with what it installs, so the existing source file passes
    the guarded walk of an existing child; one open to others is refused with nothing linked (on the round-5 base it was
    linked into `sealed/`). Once it is private, the retry links it."""
    with _anchor(project) as anchor, _root(anchor, RootName.staging) as staging:
        with _root(anchor, RootName.sealed) as sealed, _held(staging) as source, _held(sealed) as target:
            kept = project / ".benchhand" / "staging" / "kept"
            kept.write_bytes(b"kept\n")
            kept.chmod(mode)
            before = _tree(project)
            refused = source.link("kept", target, "linked")
            assert _tree(project) == before
            _unprotected(refused, tmp_path, ancestry.LEAF_SHARED, ".benchhand/staging/kept")
            kept.chmod(0o600)  # the operator's fix
            assert source.link("kept", target, "linked") is None
            assert (project / ".benchhand" / "sealed" / "linked").read_bytes() == b"kept\n"


def test_an_assembly_cleanup_below_a_folder_opened_up_stops_and_leaves_the_folder(project: Path) -> None:
    """The cleanup's removals go through the choke point too (`_Owned.remove`): the build's refusal is kept first
    and the cleanup's `storage.ancestry_unprotected` beside it."""
    stopped = PathRefusal(storage_paths.refusal(ancestry.Breach((), "stopped"), in_project=True).finding, ())

    def build(assembly: Assembly, _budgets: Budgets) -> PathRefusal:
        (project / ".benchhand" / "staging" / assembly.path.rsplit("/", 1)[-1] / "made").write_bytes(b"x")
        (project / ".benchhand").chmod(0o775)
        return stopped

    with _anchor(project) as anchor, _root(anchor, RootName.staging) as staging:
        result = assemble(staging, Budgets.from_registry(), build)
    assert isinstance(result, BoundsRefusal) and result.finding == stopped.finding
    assert result.cleanup is not None and result.cleanup.code == UNPROTECTED
    [left] = list((project / ".benchhand" / "staging").iterdir())
    assert left.name.startswith(".assembly-") and (left / "made").read_bytes() == b"x"


def test_a_held_project_moved_under_a_shared_folder_by_this_user_is_refused(
    project: Path, tmp_path: Path
) -> None:
    shared = tmp_path / "shared"
    shared.mkdir(mode=0o775)
    shared.chmod(0o775)
    with _anchor(project) as anchor, _root(anchor, RootName.sealed) as sealed:
        project.rename(shared / "project")
        result = sealed.create_file("file")
    assert isinstance(result, PathRefusal) and result.finding.code == "storage.path_refused"
    assert list((shared / "project" / ".benchhand" / "sealed").iterdir()) == []


# --- finding 3: the identity taken before a lookup another user could change; the logs and state routes -----


def test_a_project_path_through_a_link_in_a_shared_folder_refuses_but_still_reads(tmp_path: Path) -> None:
    real = tmp_path / "real" / "project"
    (real / "design").mkdir(parents=True)
    (real / "design" / "product.yaml").write_bytes(b"read me\n")
    shared = tmp_path / "shared"
    shared.mkdir()
    (shared / "link").symlink_to(real)
    shared.chmod(0o775)
    _unprotected(_write(shared / "link"), tmp_path, ancestry.SHARED)
    assert sorted(path.name for path in real.iterdir()) == ["design"]
    with _anchor(shared / "link") as anchor:
        design = anchor.root(RootName.design)
        assert isinstance(design, SafeRoot)
        with design:
            fd = design.open_file("product.yaml")
            if sys.platform == "darwin":
                # C6 / Q8 narrowed: macOS has no open that refuses a FIFO below a folder another user could change.
                assert isinstance(fd, PathRefusal), fd
                assert fd.finding.code == UNPROTECTED, fd.finding
                assert ancestry.UNSAFE_OPEN_DARWIN in fd.finding.message, fd.finding.message
                assert str(tmp_path) not in fd.finding.model_dump_json()
                return
            assert isinstance(fd, int)
            assert os.read(fd, 100) == b"read me\n"
            os.close(fd)


def test_a_folder_swapped_in_after_the_walk_is_refused(
    project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The anchor's identity is the walk's own `fstat`, never a later lookup by name: a folder put at the
    project's path once the walk holds it is refused, and neither folder changes."""
    walk = ancestry.open_folder
    held = tmp_path / "held"

    def swapped(path: Path) -> ancestry.Held:
        chain = walk(path)
        project.rename(held)
        project.mkdir(mode=0o755)
        project.chmod(0o755)
        return chain

    monkeypatch.setattr(storage_paths.ancestry, "open_folder", swapped)
    result = _write(project)
    monkeypatch.undo()
    assert isinstance(result, PathRefusal) and result.finding.code == "storage.path_refused"
    assert list(project.iterdir()) == [] and list(held.iterdir()) == []


def test_the_logs_route_under_an_opened_up_machine_folder_refuses_and_makes_nothing(
    project: Path, tmp_path: Path
) -> None:
    (project / ".benchhand").mkdir(mode=0o755)
    (project / ".benchhand").chmod(0o775)
    with _anchor(project) as anchor:
        _unprotected(anchor.root(RootName.logs, create=True), tmp_path, ancestry.SHARED, ".benchhand")
    assert not (project / ".benchhand" / "logs").exists()


def test_a_state_directory_below_a_shared_folder_refuses_and_makes_nothing(tmp_path: Path) -> None:
    shared = tmp_path / "shared"
    shared.mkdir()
    shared.chmod(0o775)
    _unprotected(StateAnchor.open(shared / "state" / "benchhand"), tmp_path, ancestry.SHARED)
    assert list(shared.iterdir()) == []


def test_the_state_database_below_a_shared_folder_is_unavailable_and_nothing_is_made(
    project: Path, tmp_path: Path
) -> None:
    shared = tmp_path / "shared"
    shared.mkdir()
    shared.chmod(0o775)
    opening = storage_registry().open(ProjectLayout(project), shared / "state")
    assert isinstance(opening.state, StateUnavailable)
    assert opening.state.reason is StateUnavailableReason.path_refused
    assert [finding.code for finding in opening.findings] == [UNPROTECTED]
    assert list(shared.iterdir()) == []


def test_a_state_directory_through_a_link_in_a_shared_folder_refuses_and_opens_nothing(
    project: Path, tmp_path: Path
) -> None:
    """Round 1, finding 2: the override is walked as given, not resolved first, so the shared folder that holds the
    link is checked and refused; the protected folder the link names gets no database."""
    real = tmp_path / "real-state"
    real.mkdir(mode=0o700)
    shared = tmp_path / "shared"
    shared.mkdir()
    (shared / "state").symlink_to(real)
    shared.chmod(0o775)
    opening = storage_registry().open(ProjectLayout(project), shared / "state")
    assert isinstance(opening.state, StateUnavailable)
    assert opening.state.reason is StateUnavailableReason.path_refused
    assert [finding.code for finding in opening.findings] == [UNPROTECTED]
    assert str(tmp_path) not in opening.findings[0].model_dump_json()
    assert list(real.iterdir()) == []


def test_sqlite_opens_the_checked_chain_s_own_path_not_the_link_given(
    project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Round 1, finding 2's other half: SQLite opens the checked chain's physical path, never the override as
    given. The link is pointed elsewhere after the checks and before SQLite's open (monkeypatched into
    `sqlite3.connect`): the open still reaches the checked folder, and the other folder gets nothing."""
    real = tmp_path / "real-state"
    real.mkdir(mode=0o700)
    other = tmp_path / "other-state"
    other.mkdir(mode=0o700)
    link = tmp_path / "state-link"
    link.symlink_to(real)
    connect = state_module.sqlite3.connect

    def retargeted(*args: object, **kwargs: object) -> object:
        link.unlink()
        link.symlink_to(other)
        return connect(*args, **kwargs)  # type: ignore[call-overload]

    monkeypatch.setattr(state_module.sqlite3, "connect", retargeted)
    opening = storage_registry().open(ProjectLayout(project), link)
    monkeypatch.undo()
    database = opening.state
    assert not isinstance(database, StateUnavailable), opening.findings
    database.connection.close()
    assert list(other.iterdir()) == []
    assert [path.name for path in real.iterdir()]


def test_the_state_database_in_an_opened_up_machine_folder_is_unavailable(project: Path) -> None:
    (project / ".benchhand").mkdir(mode=0o755)
    (project / ".benchhand").chmod(0o775)
    opening = storage_registry().open(ProjectLayout(project))
    assert isinstance(opening.state, StateUnavailable)
    assert [(finding.code, finding.path) for finding in opening.findings] == [(UNPROTECTED, ".benchhand")]
    assert list((project / ".benchhand").iterdir()) == []


def test_a_folder_opened_up_before_the_preparation_stops_wal_and_the_schema(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Round 1, finding 5: WAL, the version stamp and the schema write change the file, so they run under the
    choke point too. `.benchhand/` turns group-writable once the checked open returns (monkeypatched into
    `_shared_open`'s return): the open is refused, and the file is left as the checked create made it, empty,
    with no WAL sidecar."""
    real = state_module._shared_open

    def opened_up(*args: object, **kwargs: object) -> object:
        result = real(*args, **kwargs)  # type: ignore[arg-type]
        (project / ".benchhand").chmod(0o775)
        return result

    monkeypatch.setattr(state_module, "_shared_open", opened_up)
    opening = storage_registry().open(ProjectLayout(project))
    assert isinstance(opening.state, StateUnavailable)
    assert [(finding.code, finding.path) for finding in opening.findings] == [(UNPROTECTED, ".benchhand")]
    database = ProjectLayout(project).state_database
    assert database.read_bytes() == b""
    assert not database.with_name(database.name + "-wal").exists()


# --- an existing child: `check_child` (PR #207 round 5) -------------------------------------------------------


def _child_breach(project: Path, name: str, *, folder: bool = True) -> ancestry.Breach | None:
    """`check_child` of `project/name`, opened without following a link, below the project's chain: its breach,
    None when it passes."""
    chain = ancestry.open_folder(project)
    flags = (os.O_RDONLY | os.O_DIRECTORY) if folder else os.O_RDONLY
    fd = os.open(name, flags | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=chain.fd)
    try:
        ancestry.check_child(chain, fd, name)
    except ancestry.Breach as breach:
        return breach
    finally:
        os.close(fd)
        chain.close()
    return None


@pytest.mark.parametrize(
    ("mode", "why"),
    [
        (0o777, ancestry.SHARED),
        (0o757, ancestry.SHARED),
        (0o775, ancestry.SHARED),
        (0o1777, ancestry.WRITTEN_SHARED),
    ],
    ids=["0777", "0757-no-sticky", "0775", "sticky-but-the-child-itself"],
)
def test_an_existing_child_folder_open_to_group_or_others_fails_the_guarded_walk(
    project: Path, mode: int, why: str
) -> None:
    """Real modes, no double: a child made writable by group or others counts as unprotected, the sticky bit
    included, as it is the folder acted in."""
    (project / "child").mkdir()
    (project / "child").chmod(mode)
    breach = _child_breach(project, "child")
    assert breach is not None and breach.code == UNPROTECTED and breach.why == why
    assert breach.parts == ("child",)


def test_an_existing_child_file_writable_by_others_fails_the_guarded_walk(project: Path) -> None:
    (project / "file").write_bytes(b"x")
    (project / "file").chmod(0o666)
    breach = _child_breach(project, "file", folder=False)
    assert breach is not None and breach.why == ancestry.SHARED
    (project / "file").chmod(0o644)
    assert _child_breach(project, "file", folder=False) is None  # the operator's fix: the retry passes


def test_an_existing_child_another_user_owns_fails_the_guarded_walk(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (project / "child").mkdir(mode=0o700)
    _foreign(monkeypatch, project / "child", os.geteuid() + 1)
    breach = _child_breach(project, "child")
    assert breach is not None and breach.why == ancestry.OWNED


def test_a_protected_existing_child_passes_and_one_replaced_at_its_name_is_refused(project: Path) -> None:
    (project / "child").mkdir(mode=0o700)
    assert _child_breach(project, "child") is None
    chain = ancestry.open_folder(project)
    fd = os.open("child", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=chain.fd)
    try:
        (project / "child").rename(project / "moved")
        (project / "child").mkdir(mode=0o700)
        with pytest.raises(ancestry.Breach) as caught:
            ancestry.check_child(chain, fd, "child")
    finally:
        os.close(fd)
        chain.close()
    assert caught.value.why == ancestry.MOVED and caught.value.code is None


# --- the walk from `/` --------------------------------------------------------------------------------------


def test_a_walk_past_the_link_hop_limit_fails_as_the_kernel_does(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = tmp_path.resolve()  # a link above the test's folder (macOS's /var) would count a hop
    monkeypatch.setattr(ancestry, "MAX_LINK_HOPS", 2)
    (base / "real").mkdir()
    (base / "one").symlink_to(base / "real")
    (base / "two").symlink_to(base / "one")
    (base / "three").symlink_to("two")
    ancestry.open_folder(base / "two").close()
    with pytest.raises(OSError) as caught:
        ancestry.open_folder(base / "three")
    assert caught.value.errno == errno.ELOOP


def test_dot_dot_after_a_link_is_the_physical_parent(tmp_path: Path) -> None:
    base = tmp_path.resolve()
    (base / "a" / "b").mkdir(parents=True)
    (base / "link").symlink_to(base / "a" / "b")
    held = ancestry.open_folder(f"{base}/link/..")
    try:
        found = os.fstat(held.fd)
        assert (found.st_dev, found.st_ino) == ((base / "a").stat().st_dev, (base / "a").stat().st_ino)
    finally:
        held.close()


# --- Linux ACLs, real ---------------------------------------------------------------------------------------

_UNDEFINED = 0xFFFFFFFF
_USER_OBJ, _USER, _GROUP_OBJ, _GROUP, _MASK, _OTHER = 0x01, 0x02, 0x04, 0x08, 0x10, 0x20


def _acl(*entries: tuple[int, int, int]) -> bytes:
    return struct.pack("<I", 2) + b"".join(struct.pack("<HHI", *entry) for entry in entries)


def _set_acl(folder: Path, name: str, value: bytes) -> None:
    try:
        os.setxattr(folder, name, value)
    except OSError as error:
        if error.errno in (errno.ENOTSUP, errno.EOPNOTSUPP):
            pytest.skip("the test's file system takes no POSIX ACL")
        raise


def _grant_other_user(owner_bits: int = 7) -> bytes:
    """A named-user entry granting write to another uid, the mask without write: the mode shows no group
    write, and the mask is never trusted to cancel the grant."""
    other = os.geteuid() + 1
    return _acl(
        (_USER_OBJ, owner_bits, _UNDEFINED),
        (_USER, 7, other),
        (_GROUP_OBJ, 5, _UNDEFINED),
        (_MASK, 5, _UNDEFINED),
        (_OTHER, 5, _UNDEFINED),
    )


linux = pytest.mark.skipif(not os.uname().sysname == "Linux", reason="POSIX ACL xattrs are Linux's")


@linux
def test_a_posix_acl_granting_another_user_write_on_an_ancestor_refuses(
    project: Path, tmp_path: Path
) -> None:
    _set_acl(tmp_path, "system.posix_acl_access", _grant_other_user())
    assert not tmp_path.stat().st_mode & 0o022
    _unprotected(_write(project), tmp_path, ancestry.ACL_GRANTS)
    assert list(project.iterdir()) == []


@linux
def test_a_default_acl_granting_the_group_write_refuses(project: Path, tmp_path: Path) -> None:
    _set_acl(
        project,
        "system.posix_acl_default",
        _acl((_USER_OBJ, 7, _UNDEFINED), (_GROUP_OBJ, 7, _UNDEFINED), (_OTHER, 5, _UNDEFINED)),
    )
    _unprotected(_write(project), tmp_path, ancestry.ACL_GRANTS)
    assert list(project.iterdir()) == []


@linux
def test_an_inherited_acl_entry_counts_as_a_direct_one(tmp_path: Path) -> None:
    parent = tmp_path / "parent"
    parent.mkdir(mode=0o755)
    _set_acl(parent, "system.posix_acl_default", _grant_other_user())
    (parent / "project").mkdir()
    os.removexattr(parent, "system.posix_acl_default")
    assert os.getxattr(parent / "project", "system.posix_acl_access")  # inherited from the default ACL
    _unprotected(_write(parent / "project"), tmp_path, ancestry.ACL_GRANTS)
    assert list((parent / "project").iterdir()) == []


@linux
def test_an_acl_entry_for_the_owner_itself_passes(project: Path) -> None:
    owner = os.geteuid()
    _set_acl(
        project,
        "system.posix_acl_access",
        _acl(
            (_USER_OBJ, 7, _UNDEFINED),
            (_USER, 7, owner),
            (_GROUP_OBJ, 5, _UNDEFINED),
            (_MASK, 5, _UNDEFINED),
            (_OTHER, 5, _UNDEFINED),
        ),
    )
    assert isinstance(_write(project), int)


# --- Linux ACLs and file systems, monkeypatched -------------------------------------------------------------


def _getxattr_on(monkeypatch: pytest.MonkeyPatch, folder: Path, answer: Callable[[str], bytes]) -> None:
    """Monkeypatched: `getxattr` of `folder` gives `answer(name)` (which may raise); every other folder is real."""
    real = os.getxattr
    identity = (folder.stat().st_dev, folder.stat().st_ino)

    def getxattr(target: int, name: str) -> bytes:
        found = os.stat(target)
        if (found.st_dev, found.st_ino) == identity:
            return answer(name)
        return real(target, name)

    monkeypatch.setattr(ancestry.os, "getxattr", getxattr)


@linux
@pytest.mark.parametrize("code", [errno.EIO, errno.EBADF], ids=["EIO", "EBADF"])
def test_a_failed_acl_query_refuses_and_is_never_taken_as_no_acl(
    project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, code: int
) -> None:
    """`EBADF`, what `fgetxattr` gives on a search-only (`O_PATH`) handle, is a failed query like any other errno
    but a proven `ENODATA` (PR #207 round 3, lead ruling). Only the POSIX ACL name fails; the others are absent."""

    def answer(name: str) -> bytes:
        raise OSError(code if name == "system.posix_acl_access" else errno.ENODATA, "failed")

    _getxattr_on(monkeypatch, project, answer)
    refused = _unprotected(_write(project), tmp_path, ancestry.ACL_UNCHECKED)
    assert f"({errno.errorcode[code]})" in refused.finding.message


@linux
@pytest.mark.parametrize(
    "value",
    [
        struct.pack("<I", 3) + struct.pack("<HHI", _USER_OBJ, 7, _UNDEFINED),
        _acl((0x40, 0, 0)),
        b"\x02\x00",
        struct.pack("<I", 2),
        _acl((_USER_OBJ, 7, _UNDEFINED), (_GROUP_OBJ, 5, _UNDEFINED)),
        _acl((_USER_OBJ, 7, _UNDEFINED), (_USER, 5, 0), (_GROUP_OBJ, 5, _UNDEFINED), (_OTHER, 5, _UNDEFINED)),
        _acl(
            (_USER_OBJ, 7, _UNDEFINED),
            (_USER_OBJ, 7, _UNDEFINED),
            (_GROUP_OBJ, 5, _UNDEFINED),
            (_OTHER, 5, _UNDEFINED),
        ),
        _acl((_USER_OBJ, 7, _UNDEFINED), (_GROUP_OBJ, 5, _UNDEFINED), (_OTHER, 0o15, _UNDEFINED)),
        _acl((_USER_OBJ, 0xFFFD, _UNDEFINED), (_GROUP_OBJ, 5, _UNDEFINED), (_OTHER, 5, _UNDEFINED)),
        _acl((_USER_OBJ, 7, _UNDEFINED), (_GROUP_OBJ, 5, _UNDEFINED), (_OTHER, 5, _UNDEFINED))
        + b"\x00\x00\x00",
    ],
    ids=[
        "version-3",
        "unknown-tag",
        "short",
        "header-only",
        "no-other",
        "named-without-mask",
        "owner-twice",
        "other-bits-above-0o7",
        "owner-bits-above-0o7",
        "ragged-size",
    ],
)
def test_an_acl_that_does_not_parse_refuses(
    project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, value: bytes
) -> None:
    """A hand-built `system.posix_acl_access` blob, since the kernel stores none of these: every entry's whole
    shape is checked, so a permission field with bits above `0o7`, an unknown tag or a size that isn't a header
    and whole entries refuses as unreadable (PR #207 round 5, finding 5), with no write bit needed."""

    def answer(name: str) -> bytes:
        if name == "system.posix_acl_access":
            return value
        raise OSError(errno.ENODATA, "no data")

    _getxattr_on(monkeypatch, project, answer)
    _unprotected(_write(project), tmp_path, ancestry.ACL_UNREADABLE)


@linux
@pytest.mark.parametrize("code", [errno.ENOTSUP, errno.EOPNOTSUPP], ids=["ENOTSUP", "EOPNOTSUPP"])
def test_a_posix_acl_query_that_is_unsupported_refuses_and_is_never_taken_as_no_acl(
    project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, code: int
) -> None:
    """Round 1, finding 6: `ENOTSUP` for a POSIX ACL name (ACLs off at mount) is an unavailable query, not
    absence (lead ruling, 2026-12-05)."""

    def answer(name: str) -> bytes:
        if name == "system.posix_acl_access":
            raise OSError(code, os.strerror(code))
        raise OSError(errno.ENODATA, "no data")

    _getxattr_on(monkeypatch, project, answer)
    refused = _unprotected(_write(project), tmp_path, ancestry.ACL_UNCHECKED)
    assert f"({errno.errorcode[code]})" in refused.finding.message
    assert list(project.iterdir()) == []


@linux
def test_an_nfs4_name_unsupported_on_a_listed_file_system_is_proven_absent(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The NFSv4 name has no handler on a listed file system, as the real XFS and tmpfs answer `ENOTSUP`."""

    def answer(name: str) -> bytes:
        code = errno.EOPNOTSUPP if name == "system.nfs4_acl" else errno.ENODATA
        raise OSError(code, os.strerror(code))

    _getxattr_on(monkeypatch, project, answer)
    assert isinstance(_write(project), int)


@linux
def test_an_nfs4_acl_present_refuses_unparsed(
    project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def answer(name: str) -> bytes:
        if name == "system.nfs4_acl":
            return b"\x00\x00\x00\x00"
        raise OSError(errno.ENODATA, "no data")

    _getxattr_on(monkeypatch, project, answer)
    _unprotected(_write(project), tmp_path, ancestry.ACL_UNREADABLE)


@linux
@pytest.mark.parametrize(
    "magic", [0x6969, 0x794C7630, 0x65735546, 0x1234], ids=["nfs", "overlayfs", "fuse", "unknown"]
)
def test_an_unlisted_file_system_refuses_naming_the_cause(
    project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, magic: int
) -> None:
    """Lead ruling 2: overlayfs stays refused; the message names an unlisted file system as the cause."""
    monkeypatch.setattr(ancestry, "_linux_fs_type", lambda _fd: magic)
    _unprotected(_write(project), tmp_path, "file system that isn't listed")
    assert list(project.iterdir()) == []


@linux
def test_a_c_library_without_fstatfs_refuses(
    project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ancestry, "_libc", lambda: None)
    refused = _unprotected(_write(project), tmp_path, ancestry.ACL_UNCHECKED)
    assert "(ENOSYS)" in refused.finding.message


def test_a_platform_with_no_acl_probe_refuses(
    project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ancestry, "_platform", lambda: "freebsd14")
    _unprotected(_write(project), tmp_path, ancestry.ACL_UNCHECKED)
    assert list(project.iterdir()) == []


# --- macOS ACLs, through the ctypes seam (monkeypatched libSystem) ------------------------------------------

_ALLOW, _DENY = 1, 2
_ACL_DELETE, _ACL_WRITE_DATA, _ACL_READ_DATA = 1 << 4, 1 << 2, 1 << 1
_UID, _GID = 0, 1


@dataclass
class _Entry:
    tag: int
    perms: frozenset[int]
    principal: tuple[int, int]
    tag_readable: bool = True
    qualifier_readable: bool = True
    inherited: bool = False  # ACL_ENTRY_INHERITED: the probe reads no flags, so it changes nothing


@dataclass
class _FakeLibSystem:
    """libSystem's ACL calls for one folder that carries `entries`, with C's NULL, errno and out-pointer
    semantics; every other folder has no ACL (`ENOENT`)."""

    folder: tuple[int, int]
    entries: list[_Entry]
    fs_name: bytes = b"apfs"
    fs_flags: int = 0x1000  # MNT_LOCAL
    acl_errno: int | None = None
    freed: list[int] = field(default_factory=list)

    def library(self) -> ancestry._LibSystem:
        return ancestry._LibSystem(
            fstatfs=self.fstatfs,
            acl_get_fd_np=self.acl_get_fd_np,
            acl_get_entry=self.acl_get_entry,
            acl_get_tag_type=self.acl_get_tag_type,
            acl_get_permset=self.acl_get_permset,
            acl_get_perm_np=self.acl_get_perm_np,
            acl_get_qualifier=self.acl_get_qualifier,
            mbr_uuid_to_id=self.mbr_uuid_to_id,
            acl_free=self.acl_free,
        )

    def fstatfs(self, _fd: int, info: ctypes._Pointer[ancestry._DarwinStatfs]) -> int:
        info.contents.f_fstypename = self.fs_name
        info.contents.f_flags = self.fs_flags
        return 0

    def acl_get_fd_np(self, fd: int, _kind: int) -> int | None:
        found = os.fstat(fd)
        if (found.st_dev, found.st_ino) != self.folder:
            ctypes.set_errno(errno.ENOENT)
            return None
        if self.acl_errno is not None:
            ctypes.set_errno(self.acl_errno)
            return None
        return 1000

    def acl_get_entry(self, _acl: int, which: int, out: ctypes._Pointer[ctypes.c_void_p]) -> int:
        index = 0 if which == 0 else (out.contents.value or 0)
        if index >= len(self.entries):
            ctypes.set_errno(errno.EINVAL)
            return -1
        out.contents.value = index + 1  # an entry handle is its index plus one
        return 0

    def _entry(self, handle: ctypes.c_void_p | int) -> _Entry:
        value = handle.value if isinstance(handle, ctypes.c_void_p) else handle
        return self.entries[(value or 0) - 1]

    def acl_get_tag_type(self, entry: ctypes.c_void_p, out: ctypes._Pointer[ctypes.c_int]) -> int:
        if not self._entry(entry).tag_readable:
            return -1
        out.contents.value = self._entry(entry).tag
        return 0

    def acl_get_permset(self, entry: ctypes.c_void_p, out: ctypes._Pointer[ctypes.c_void_p]) -> int:
        out.contents.value = entry.value
        return 0

    def acl_get_perm_np(self, permset: ctypes.c_void_p, permission: int) -> int:
        return int(permission in self._entry(permset).perms)

    def acl_get_qualifier(self, entry: ctypes.c_void_p) -> int | None:
        return None if not self._entry(entry).qualifier_readable else 5000 + (entry.value or 0)

    def mbr_uuid_to_id(
        self, qualifier: int, ident: ctypes._Pointer[ctypes.c_uint32], kind: ctypes._Pointer[ctypes.c_int]
    ) -> int:
        kind.contents.value, ident.contents.value = self.entries[qualifier - 5001].principal
        return 0

    def acl_free(self, handle: int) -> int:
        self.freed.append(handle)
        return 0


@pytest.fixture
def macos(project: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[_FakeLibSystem]:
    """Monkeypatched: the platform is macOS and libSystem is the fake, with the ACL on the project folder."""
    fake = _FakeLibSystem((project.stat().st_dev, project.stat().st_ino), [])
    monkeypatch.setattr(ancestry, "_platform", lambda: "darwin")
    monkeypatch.setattr(ancestry, "_darwin", fake.library)
    yield fake


def test_macos_an_allow_entry_granting_another_user_delete_refuses(
    macos: _FakeLibSystem, project: Path, tmp_path: Path
) -> None:
    """Finding 1: an ACL that lets another user delete or rename, with no write bit, opens the folder."""
    macos.entries.append(_Entry(_ALLOW, frozenset({_ACL_DELETE}), (_UID, os.geteuid() + 1)))
    _unprotected(_write(project), tmp_path, ancestry.ACL_GRANTS)
    assert list(project.iterdir()) == [] and 1000 in macos.freed


def test_macos_a_deny_only_acl_passes(macos: _FakeLibSystem, project: Path) -> None:
    """Lead ruling 1: stock macOS puts `group:everyone deny delete` on the default home folders."""
    macos.entries.append(_Entry(_DENY, frozenset({_ACL_DELETE}), (_GID, 12)))
    assert isinstance(_write(project), int)


def test_macos_an_allow_entry_for_the_owner_passes(macos: _FakeLibSystem, project: Path) -> None:
    macos.entries.append(_Entry(_ALLOW, frozenset({_ACL_WRITE_DATA}), (_UID, os.geteuid())))
    assert isinstance(_write(project), int)


def test_macos_an_allow_read_entry_for_a_group_passes(macos: _FakeLibSystem, project: Path) -> None:
    macos.entries.append(_Entry(_ALLOW, frozenset({_ACL_READ_DATA}), (_GID, 20)))
    assert isinstance(_write(project), int)


def test_macos_an_inherited_allow_write_entry_counts_as_a_direct_one(
    macos: _FakeLibSystem, project: Path, tmp_path: Path
) -> None:
    macos.entries.append(_Entry(_ALLOW, frozenset({_ACL_WRITE_DATA}), (_GID, 20), inherited=True))
    _unprotected(_write(project), tmp_path, ancestry.ACL_GRANTS)


@pytest.mark.parametrize("unreadable", ["tag", "qualifier"])
def test_macos_an_entry_that_cannot_be_read_refuses(
    macos: _FakeLibSystem, project: Path, tmp_path: Path, unreadable: str
) -> None:
    macos.entries.append(
        _Entry(
            _DENY,
            frozenset(),
            (_GID, 12),
            tag_readable=unreadable != "tag",
            qualifier_readable=unreadable != "qualifier",
        )
    )
    _unprotected(_write(project), tmp_path, ancestry.ACL_UNREADABLE)


def test_macos_a_failed_acl_query_refuses_and_is_never_taken_as_no_acl(
    macos: _FakeLibSystem, project: Path, tmp_path: Path
) -> None:
    macos.acl_errno = errno.EIO
    refused = _unprotected(_write(project), tmp_path, ancestry.ACL_UNCHECKED)
    assert "(EIO)" in refused.finding.message


@pytest.mark.parametrize(
    ("name", "flags"), [(b"smbfs", 0), (b"nfs", 0), (b"apfs", 0)], ids=["smb", "nfs", "apfs-not-local"]
)
def test_macos_an_unlisted_or_remote_file_system_refuses(
    macos: _FakeLibSystem, project: Path, tmp_path: Path, name: bytes, flags: int
) -> None:
    macos.fs_name, macos.fs_flags = name, flags
    _unprotected(_write(project), tmp_path, "file system that isn't listed")


def test_macos_a_volume_mounted_noowners_refuses(
    macos: _FakeLibSystem, project: Path, tmp_path: Path
) -> None:
    """Round 1, finding 1: on a local APFS volume mounted `noowners` (`MNT_IGNORE_OWNERSHIP`) every account sees
    itself as the owner, so an owner-only mode keeps no one out."""
    macos.fs_flags = 0x1000 | 0x00200000
    _unprotected(_write(project), tmp_path, ancestry.OWNERS_IGNORED)
    assert list(project.iterdir()) == []


def test_macos_without_libsystem_refuses(
    project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ancestry, "_platform", lambda: "darwin")
    monkeypatch.setattr(ancestry, "_darwin", lambda: None)
    _unprotected(_write(project), tmp_path, ancestry.ACL_UNCHECKED)


# --- a search-only ancestor (PR #207 round 3, lead ruling) -------------------------------------------------
# The walk holds each folder it passes search-only (Linux `O_PATH`, macOS `O_SEARCH`), so a folder the user can
# search but not read, as spec 009's ruling D lets a project's parent be, is reached and checked, never skipped.

_SEARCH_ONLY = 0o311
search_only = pytest.mark.skipif(
    not ancestry._SEARCH_ONLY or os.geteuid() == 0,
    reason="no search-only open on this platform, or root, who reads a folder whatever its mode",
)


@contextlib.contextmanager
def _searchable(folder: Path, mode: int = _SEARCH_ONLY) -> Iterator[None]:
    """`folder` at `mode`, searchable but not readable by this user, while the block runs; 0755 again after."""
    folder.chmod(mode)
    try:
        yield
    finally:
        folder.chmod(0o755)


@search_only
@linux
def test_a_search_only_ancestor_that_is_protected_is_reached_and_written_through(tmp_path: Path) -> None:
    project = _shared(tmp_path, 0o755)
    with _searchable(tmp_path / "shared"):
        assert isinstance(_write(project), int)
    assert (project / ".benchhand" / "sealed" / "file").is_file()


@search_only
@pytest.mark.parametrize(
    ("mode", "owner", "why"),
    [
        (0o333, None, ancestry.SHARED),
        (0o313, None, ancestry.SHARED),
        (0o311, 1, ancestry.OWNED),
    ],
    ids=["group-and-world-write", "world-write", "another-users"],
)
def test_a_search_only_ancestor_another_user_could_change_still_refuses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: int, owner: int | None, why: str
) -> None:
    """The ruling's pin: a folder above the project that the user can search but not read is checked like any
    other, never skipped, so one writable by group or others, or another user's, still refuses and nothing is
    made."""
    project = _shared(tmp_path, 0o755)
    if owner is not None:
        _foreign(monkeypatch, tmp_path / "shared", os.geteuid() + owner)
    with _searchable(tmp_path / "shared", mode):
        refused = _write(project)
    _unprotected(refused, tmp_path, why)
    assert list(project.iterdir()) == []


@search_only
@linux
def test_an_acl_on_a_search_only_ancestor_is_read_through_its_handle_and_refuses(tmp_path: Path) -> None:
    """A search-only (`O_PATH`) handle can't be read with `fgetxattr` (`EBADF`): the ACL is read through its
    `/proc/self/fd` link, so a grant on such a folder is found."""
    project = _shared(tmp_path, 0o755)
    _set_acl(tmp_path / "shared", "system.posix_acl_access", _grant_other_user())
    with _searchable(tmp_path / "shared"):
        refused = _write(project)
    _unprotected(refused, tmp_path, ancestry.ACL_GRANTS)
    assert list(project.iterdir()) == []


@linux
def test_an_acl_query_without_proc_refuses_and_is_never_taken_as_no_acl(
    project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Monkeypatched: `/proc/self/fd` is absent, so no folder's ACL can be read, which refuses."""
    real = os.stat

    def stat_(target: object, *args: object, **kwargs: object) -> os.stat_result:
        if isinstance(target, str) and target.startswith("/proc/self/fd/"):
            raise FileNotFoundError(errno.ENOENT, "no /proc")
        return real(target, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(ancestry.os, "stat", stat_)
    refused = _unprotected(_write(project), tmp_path, ancestry.ACL_UNCHECKED)
    assert "(ENOENT)" in refused.finding.message
    assert list(project.iterdir()) == []


def _macos_search_only_ancestor(macos: _FakeLibSystem, tmp_path: Path) -> Path:
    """A project under a `shared` folder that the fake libSystem gives the ACL; returns the project."""
    project = _shared(tmp_path, 0o755)
    found = (tmp_path / "shared").stat()
    macos.folder = (found.st_dev, found.st_ino)
    return project


@search_only
def test_macos_a_search_only_ancestor_with_no_acl_passes_through_its_own_handle(
    macos: _FakeLibSystem, tmp_path: Path
) -> None:
    """The ACL of a folder the user can search but not read is read through the walk's own search handle, never
    through a handle for reading, which this user can't open: a save under it succeeds."""
    project = _macos_search_only_ancestor(macos, tmp_path)
    macos.entries = []
    macos.acl_errno = errno.ENOENT
    with _searchable(tmp_path / "shared"):
        assert isinstance(_write(project), int)


@search_only
def test_macos_a_search_only_ancestor_with_a_grant_to_another_user_refuses(
    macos: _FakeLibSystem, tmp_path: Path
) -> None:
    project = _macos_search_only_ancestor(macos, tmp_path)
    macos.entries.append(_Entry(_ALLOW, frozenset({_ACL_WRITE_DATA}), (_GID, 12)))
    with _searchable(tmp_path / "shared"):
        refused = _write(project)
    _unprotected(refused, tmp_path, ancestry.ACL_GRANTS)
    assert list(project.iterdir()) == []


@search_only
def test_macos_a_search_only_ancestor_with_only_a_deny_entry_passes(
    macos: _FakeLibSystem, tmp_path: Path
) -> None:
    project = _macos_search_only_ancestor(macos, tmp_path)
    macos.entries.append(_Entry(_DENY, frozenset({_ACL_DELETE}), (_GID, 12)))
    with _searchable(tmp_path / "shared"):
        assert isinstance(_write(project), int)


@search_only
@pytest.mark.parametrize("code", [errno.EBADF, errno.EACCES, errno.EIO])
def test_macos_a_search_only_ancestor_whose_acl_read_fails_refuses_naming_the_errno(
    macos: _FakeLibSystem, tmp_path: Path, code: int
) -> None:
    """Only `ENOENT` is no ACL: `EBADF` and `EACCES` on the search handle refuse like any other errno."""
    project = _macos_search_only_ancestor(macos, tmp_path)
    macos.acl_errno = code
    with _searchable(tmp_path / "shared"):
        refused = _write(project)
    assert (
        f"({errno.errorcode[code]})"
        in _unprotected(refused, tmp_path, ancestry.ACL_UNCHECKED).finding.message
    )
    assert list(project.iterdir()) == []


# --- macOS, for real: `chmod +a` and `acl_get_fd_np` on the walk's `O_SEARCH` handle (run on a Mac) ----------

darwin = pytest.mark.skipif(sys.platform != "darwin", reason="macOS ACLs (acl_get_fd_np) are macOS's")


@contextlib.contextmanager
def _ace(folder: Path, entry: str) -> Iterator[None]:
    """`folder` carries the ACE `entry` (as `chmod +a` takes it) while the block runs, removed after."""
    subprocess.run(["/bin/chmod", "+a", entry, str(folder)], check=True)
    try:
        yield
    finally:
        folder.chmod(0o755)
        subprocess.run(["/bin/chmod", "-N", str(folder)], check=True)


@darwin
@search_only
def test_darwin_a_search_only_ancestor_with_no_acl_passes(tmp_path: Path) -> None:
    """#184 ruling D on macOS: `acl_get_fd_np` on the `O_SEARCH` handle of a 0311 folder says `ENOENT`."""
    project = _shared(tmp_path, 0o755)
    with _searchable(tmp_path / "shared"):
        assert isinstance(_write(project), int)
    assert (project / ".benchhand" / "sealed" / "file").is_file()


@darwin
@search_only
def test_darwin_a_search_only_ancestor_with_an_allow_write_entry_for_everyone_refuses(
    tmp_path: Path,
) -> None:
    project = _shared(tmp_path, 0o755)
    with _ace(tmp_path / "shared", "everyone allow add_file,add_subdirectory,delete_child"):
        with _searchable(tmp_path / "shared"):
            refused = _write(project)
    _unprotected(refused, tmp_path, ancestry.ACL_GRANTS)
    assert list(project.iterdir()) == []


@darwin
@search_only
def test_darwin_a_search_only_ancestor_with_a_deny_entry_passes(tmp_path: Path) -> None:
    """A deny entry only takes rights away, so the existing rules (lead ruling 1) accept it."""
    project = _shared(tmp_path, 0o755)
    with _ace(tmp_path / "shared", "everyone deny delete"):
        with _searchable(tmp_path / "shared"):
            assert isinstance(_write(project), int)
