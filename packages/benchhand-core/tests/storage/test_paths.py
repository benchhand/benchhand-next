# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The path-safety primitive on real folders: the project anchor, the allowed roots of FR-063 with their access,
the git and state anchors, and the walk that follows no link (spec 003, FR-063, FR-070; research R16; CWE-22,
CWE-59, CWE-367)."""

from __future__ import annotations

import os
import stat
from collections.abc import Iterator
from pathlib import Path

import pytest
from benchhand_core.storage import ProjectLayout
from benchhand_core.storage.paths import (
    EntryKind,
    Folder,
    GitChain,
    GitEntry,
    GitFile,
    PathRefusal,
    ProjectAnchor,
    RootName,
    SafeRoot,
    StateAnchor,
    relative_parts,
)

_OUTSIDE_BYTES = b"outside the project"


@pytest.fixture
def project(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    root.mkdir()
    return root


@pytest.fixture
def outside(tmp_path: Path) -> Path:
    """A folder outside the project, holding the names a followed link would reach."""
    folder = tmp_path / "outside"
    (folder / "a" / "b").mkdir(parents=True)
    for file in (folder / "f", folder / "a" / "f", folder / "a" / "b" / "f"):
        file.write_bytes(_OUTSIDE_BYTES)
    return folder


@pytest.fixture
def anchor(project: Path) -> Iterator[ProjectAnchor]:
    with ProjectAnchor.open(ProjectLayout(project)) as opened:
        yield opened


def _root(anchor: ProjectAnchor, name: RootName, *, create: bool = True) -> SafeRoot:
    root = anchor.root(name, create=create)
    assert isinstance(root, SafeRoot), root
    return root


def _folder(root: SafeRoot, path: str | None = None, *, create: bool = False) -> Folder:
    held = root.folder(path, create=create)
    assert isinstance(held, Folder), held
    return held


def _refused(result: object, tmp_path: Path, path: str | None = None) -> PathRefusal:
    """`result` is a `storage.path_refused` refusal that names `path`, quoting no host path."""
    assert isinstance(result, PathRefusal), result
    assert result.finding.code == "storage.path_refused"
    assert result.finding.path == path
    assert str(tmp_path) not in result.finding.model_dump_json()
    return result


def _read(fd: int) -> bytes:
    with os.fdopen(fd, "rb") as stream:
        return stream.read()


def _unchanged(outside: Path) -> None:
    """Nothing outside the project was written: only the fixture's own files are there."""
    found = sorted(str(path.relative_to(outside)) for path in outside.rglob("*"))
    assert found == ["a", "a/b", "a/b/f", "a/f", "f"]
    assert all(path.read_bytes() == _OUTSIDE_BYTES for path in outside.rglob("f"))


def _swap_for_link(folder: Path, target: Path) -> Path:
    """`folder` renamed aside, and a link to `target` in its place; the folder's new path."""
    aside = folder.with_name(f"{folder.name}.old")
    folder.rename(aside)
    folder.symlink_to(target)
    return aside


# The walk inside a root.


def test_a_file_is_created_replaced_and_read_inside_its_root(anchor: ProjectAnchor, project: Path) -> None:
    with _root(anchor, RootName.staging) as staging:
        assert staging.make_folders("job/results") is None
        assert staging.replace("job/results/r.json", b"one") is None
        assert staging.replace("job/results/r.json", b"two") is None
        fd = staging.open_file("job/results/r.json")
        assert isinstance(fd, int) and _read(fd) == b"two"
        found = staging.stat("job/results")
        assert isinstance(found, os.stat_result) and stat.S_ISDIR(found.st_mode)
    assert sorted(os.listdir(project / ".benchhand" / "staging" / "job" / "results")) == ["r.json"]


@pytest.mark.parametrize(
    "part", [".benchhand", ".benchhand/sealed", ".benchhand/sealed/a", ".benchhand/sealed/a/b"]
)
def test_a_link_at_any_folder_part_is_refused(project: Path, tmp_path: Path, part: str) -> None:
    """Each folder from the anchor to `.benchhand/sealed/a/b/f` in turn is a link to a folder outside that holds
    the rest of the path, so a followed link would find the file."""
    (project / ".benchhand" / "sealed" / "a" / "b").mkdir(parents=True)
    rest = Path(".benchhand/sealed/a/b/f").relative_to(part)
    mirror = tmp_path / "mirror"
    (mirror / rest).parent.mkdir(parents=True)
    (mirror / rest).write_bytes(_OUTSIDE_BYTES)
    _swap_for_link(project / part, mirror)
    with ProjectAnchor.open(ProjectLayout(project)) as anchor:
        root = anchor.root(RootName.sealed, create=True)
        if part in {".benchhand", ".benchhand/sealed"}:
            _refused(root, tmp_path, part)
        else:
            assert isinstance(root, SafeRoot)
            with root:
                _refused(root.open_file("a/b/f"), tmp_path, part)
                _refused(root.create_file("a/b/new"), tmp_path, part)
                _refused(root.make_folders("a/b/c"), tmp_path, part)
    assert sorted(str(path.relative_to(mirror)) for path in mirror.rglob("*")) == _prefixes(rest)


def _prefixes(rest: Path) -> list[str]:
    return sorted(str(Path(*rest.parts[: index + 1])) for index in range(len(rest.parts)))


def test_a_link_at_the_file_is_refused_and_its_target_unread(
    anchor: ProjectAnchor, project: Path, outside: Path, tmp_path: Path
) -> None:
    with _root(anchor, RootName.sealed) as sealed:
        (project / ".benchhand" / "sealed" / "f").symlink_to(outside / "f")
        _refused(sealed.open_file("f"), tmp_path, ".benchhand/sealed/f")
        _refused(sealed.stat("f"), tmp_path, ".benchhand/sealed/f")
        _refused(sealed.replace("f", b"over"), tmp_path, ".benchhand/sealed/f")
        _refused(sealed.remove("f"), tmp_path, ".benchhand/sealed/f")
        with pytest.raises(FileExistsError):  # O_EXCL never writes through a link
            sealed.create_file("f")
    assert (project / ".benchhand" / "sealed" / "f").is_symlink()
    _unchanged(outside)


@pytest.mark.parametrize("path", ["../x", "/etc/x", "a//b", "a\0b", "", ".", "a/./b", "a/..", "a/"])
def test_a_path_that_is_not_plain_and_relative_is_refused(
    anchor: ProjectAnchor, project: Path, tmp_path: Path, path: str
) -> None:
    (project / ".benchhand" / "sealed" / "a").mkdir(parents=True)
    (project / ".benchhand" / "x").write_bytes(b"beside the root")
    with _root(anchor, RootName.sealed) as sealed:
        _refused(sealed.open_file(path), tmp_path)
        _refused(sealed.create_file(path), tmp_path)
        _refused(sealed.make_folders(path), tmp_path)
        _refused(sealed.folder(path), tmp_path)
        with _folder(sealed, "a") as held:
            _refused(held.open(path), tmp_path)
    _refused(relative_parts(path), tmp_path)
    assert sorted(os.listdir(project / ".benchhand" / "sealed")) == ["a"]


def test_a_manifest_key_that_is_plain_gives_its_parts() -> None:
    assert relative_parts("parts/PN-1/rev.yaml") == ("parts", "PN-1", "rev.yaml")


def test_a_refused_path_has_its_control_characters_escaped(
    anchor: ProjectAnchor, project: Path, outside: Path, tmp_path: Path
) -> None:
    """FR-065: an escape sequence, a newline or a bidirectional override in a name never reaches the finding's
    path as itself; `%` is escaped too, so the escaped path names one part only."""
    name = "a\x1b[31m\nb\u202e%c"
    (project / ".benchhand" / "sealed").mkdir(parents=True)
    (project / ".benchhand" / "sealed" / name).symlink_to(outside / "f")
    with _root(anchor, RootName.sealed) as sealed:
        _refused(sealed.open_file(name), tmp_path, ".benchhand/sealed/a%1B[31m%0Ab%E2%80%AE%25c")
    _unchanged(outside)


def test_a_fifo_is_refused_without_blocking(anchor: ProjectAnchor, project: Path, tmp_path: Path) -> None:
    folder = project / ".benchhand" / "objects"
    folder.mkdir(parents=True)
    os.mkfifo(folder / "pipe")
    with _root(anchor, RootName.objects) as objects:
        _refused(objects.open_file("pipe"), tmp_path, ".benchhand/objects/pipe")
        _refused(objects.stat("pipe"), tmp_path, ".benchhand/objects/pipe")
        _refused(objects.replace("pipe", b"x"), tmp_path, ".benchhand/objects/pipe")
        _refused(objects.remove("pipe"), tmp_path, ".benchhand/objects/pipe")
        _refused(objects.open_file("pipe/f"), tmp_path, ".benchhand/objects/pipe")
    assert stat.S_ISFIFO(os.stat(folder / "pipe").st_mode)


def test_a_folder_is_not_opened_as_a_file(anchor: ProjectAnchor, tmp_path: Path) -> None:
    with _root(anchor, RootName.objects) as objects:
        assert objects.make_folders("sha256") is None
        _refused(objects.open_file("sha256"), tmp_path, ".benchhand/objects/sha256")


# Swaps between two calls (CWE-367).


def test_a_part_replaced_by_a_link_after_an_earlier_open_is_refused(
    anchor: ProjectAnchor, project: Path, outside: Path, tmp_path: Path
) -> None:
    with _root(anchor, RootName.sealed) as sealed:
        assert sealed.make_folders("a") is None
        assert sealed.replace("a/f", b"inside") is None
        fd = sealed.open_file("a/f")
        assert isinstance(fd, int) and _read(fd) == b"inside"
        _swap_for_link(project / ".benchhand" / "sealed" / "a", outside / "a")
        _refused(sealed.open_file("a/f"), tmp_path, ".benchhand/sealed/a")
        _refused(sealed.replace("a/f", b"over"), tmp_path, ".benchhand/sealed/a")
    _unchanged(outside)


def test_a_held_part_replaced_by_a_link_before_the_open_is_refused(
    anchor: ProjectAnchor, project: Path, outside: Path, tmp_path: Path
) -> None:
    """The walk holds `a`; `a` becomes a link before the open, which is refused, and the open of the swapped
    part never reaches the link's target."""
    with _root(anchor, RootName.sealed) as sealed:
        assert sealed.make_folders("a") is None
        assert sealed.replace("a/f", b"inside") is None
        with _folder(sealed, "a") as held:
            aside = _swap_for_link(project / ".benchhand" / "sealed" / "a", outside / "a")
            _refused(held.open("f"), tmp_path, ".benchhand/sealed/a")
            _refused(held.create("new"), tmp_path, ".benchhand/sealed/a")
            _refused(held.replace("f", b"over"), tmp_path, ".benchhand/sealed/a")
            _refused(held.remove("f"), tmp_path, ".benchhand/sealed/a")
    assert sorted(os.listdir(aside)) == ["f"] and (aside / "f").read_bytes() == b"inside"
    _unchanged(outside)


# Listing a held folder and holding its child (bhn-xbm5).


def test_a_held_folder_lists_each_entry_with_its_kind_and_lists_again_the_same(
    anchor: ProjectAnchor, project: Path, outside: Path
) -> None:
    with _root(anchor, RootName.sealed) as sealed:
        assert sealed.make_folders("a/sub") is None
        assert sealed.replace("a/f", b"inside") is None
        (project / ".benchhand" / "sealed" / "a" / "link").symlink_to(outside / "f")
        with _folder(sealed, "a") as held:
            first = held.entries()
            second = held.entries()
    assert first == {"f": EntryKind.file, "sub": EntryKind.folder, "link": EntryKind.other}
    assert second == first


def test_a_child_folder_is_held_below_its_parent_and_a_link_is_refused(
    anchor: ProjectAnchor, project: Path, outside: Path, tmp_path: Path
) -> None:
    with _root(anchor, RootName.sealed) as sealed:
        assert sealed.make_folders("a/sub") is None
        assert sealed.replace("a/sub/f", b"inside") is None
        (project / ".benchhand" / "sealed" / "a" / "link").symlink_to(outside / "a")
        with _folder(sealed, "a") as held:
            child = held.folder("sub")
            assert isinstance(child, Folder)
            with child:
                assert child.entries() == {"f": EntryKind.file}
                fd = child.open("f")
                assert isinstance(fd, int) and _read(fd) == b"inside"
            _refused(held.folder("link"), tmp_path, ".benchhand/sealed/a/link")
            listed = held.entries()
            assert (
                isinstance(listed, dict) and listed["sub"] is EntryKind.folder
            )  # the parent outlives its child
    _unchanged(outside)


def test_a_held_folder_moved_before_its_listing_or_its_child_open_is_refused(
    anchor: ProjectAnchor, project: Path, outside: Path, tmp_path: Path
) -> None:
    with _root(anchor, RootName.sealed) as sealed:
        assert sealed.make_folders("a/b") is None
        with _folder(sealed, "a") as held:
            _swap_for_link(project / ".benchhand" / "sealed" / "a", outside / "a")
            _refused(held.entries(), tmp_path, ".benchhand/sealed/a")
            _refused(held.folder("b"), tmp_path, ".benchhand/sealed/a")
    _unchanged(outside)


def _open_fds() -> int:
    return len(os.listdir("/proc/self/fd"))


@pytest.mark.skipif(not Path("/proc/self/fd").is_dir(), reason="counts open handles through /proc")
def test_a_child_whose_parent_moves_during_its_open_is_refused_and_closed(
    anchor: ProjectAnchor, project: Path, outside: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The parent is swapped for a link right after the child's open: the check after the open refuses it, and
    the child's handle does not outlive the refusal."""
    with _root(anchor, RootName.sealed) as sealed:
        assert sealed.make_folders("a/b") is None
        with _folder(sealed, "a") as held:
            real_open = os.open

            def swap_after(name: object, *args: object, **kwargs: object) -> int:
                fd = real_open(name, *args, **kwargs)  # type: ignore[arg-type]
                if name == "b":
                    _swap_for_link(project / ".benchhand" / "sealed" / "a", outside / "a")
                return fd

            before = _open_fds()
            monkeypatch.setattr(os, "open", swap_after)
            _refused(held.folder("b"), tmp_path, ".benchhand/sealed/a")
            monkeypatch.undo()
            assert _open_fds() == before
    _unchanged(outside)


@pytest.mark.parametrize("part", [".benchhand", ".benchhand/sealed"])
def test_a_root_or_its_parent_replaced_by_a_link_after_the_root_opened_is_refused(
    anchor: ProjectAnchor, project: Path, outside: Path, tmp_path: Path, part: str
) -> None:
    """Every root is held from the project anchor down, so a swap above the root is caught too (analyze S1)."""
    with _root(anchor, RootName.sealed) as sealed:
        assert sealed.replace("f", b"inside") is None
        _swap_for_link(project / part, outside)
        _refused(sealed.open_file("f"), tmp_path, part)
        _refused(sealed.create_file("g"), tmp_path, part)
    _unchanged(outside)


def test_a_held_root_moved_away_before_make_folders_is_refused_and_nothing_made_there(
    anchor: ProjectAnchor, project: Path, tmp_path: Path
) -> None:
    """The root is held; another process moves it out of the project before `make_folders` starts. The held
    handle still reaches the moved folder, so a create without a placement check would land there."""
    with _root(anchor, RootName.sealed) as sealed:
        moved = tmp_path / "moved"
        (project / ".benchhand" / "sealed").rename(moved)
        _refused(sealed.make_folders("a/b"), tmp_path, ".benchhand/sealed")
        _refused(sealed.folder("c", create=True), tmp_path, ".benchhand/sealed")
    assert os.listdir(moved) == []
    assert os.listdir(project / ".benchhand") == []


def test_a_target_folder_replaced_between_the_walk_and_the_rename_is_refused(
    anchor: ProjectAnchor, project: Path, outside: Path, tmp_path: Path
) -> None:
    """Both folders are held; the target becomes a link; the rename is refused and nothing moves."""
    staging = project / ".benchhand" / "staging"
    with _root(anchor, RootName.staging) as root:
        assert root.make_folders("from") is None
        assert root.make_folders("to") is None
        assert root.replace("from/r.json", b"result") is None
        with _folder(root, "from") as source, _folder(root, "to") as target:
            aside = _swap_for_link(staging / "to", outside / "a")
            _refused(source.rename("r.json", target, "r.json"), tmp_path, ".benchhand/staging/to")
            _refused(source.link("r.json", target, "r.json"), tmp_path, ".benchhand/staging/to")
    assert (staging / "from" / "r.json").read_bytes() == b"result"
    assert os.listdir(aside) == []
    _unchanged(outside)


def test_a_rename_and_a_link_land_inside_the_roots(anchor: ProjectAnchor, project: Path) -> None:
    machine = project / ".benchhand"
    with _root(anchor, RootName.staging) as staging, _root(anchor, RootName.sealed) as sealed:
        assert staging.replace("built.json", b"bytes") is None
        assert staging.replace("again.json", b"more") is None
        assert staging.rename("built.json", "versions.json", into=sealed) is None
        with _folder(staging) as source, _folder(sealed) as target:
            assert source.link("again.json", target, "linked.json") is None
            with pytest.raises(FileExistsError):  # a link never replaces a file
                source.link("again.json", target, "linked.json")
        assert sealed.remove("linked.json") is None
    assert os.listdir(machine / "staging") == ["again.json"]
    assert sorted(os.listdir(machine / "sealed")) == ["versions.json"]


def test_a_link_is_never_removed_through(
    anchor: ProjectAnchor, project: Path, outside: Path, tmp_path: Path
) -> None:
    with _root(anchor, RootName.staging) as staging:
        assert staging.make_folders("gone") is None
        (project / ".benchhand" / "staging" / "away").symlink_to(outside / "a")
        _refused(staging.remove("away"), tmp_path, ".benchhand/staging/away")
        _refused(staging.rename("away", "moved"), tmp_path, ".benchhand/staging/away")
        assert staging.remove("gone") is None
    assert sorted(os.listdir(project / ".benchhand" / "staging")) == ["away"]
    _unchanged(outside)


@pytest.mark.parametrize("kind", ["link", "fifo"])
def test_a_rename_onto_a_link_or_a_fifo_is_refused_and_both_names_kept(
    anchor: ProjectAnchor, project: Path, outside: Path, tmp_path: Path, kind: str
) -> None:
    """A rename of a regular file would replace the link or the FIFO at its new name; it is refused instead."""
    folder = project / ".benchhand" / "staging"
    with _root(anchor, RootName.staging) as staging:
        assert staging.replace("r.json", b"result") is None
        if kind == "link":
            (folder / "to").symlink_to(outside / "f")
        else:
            os.mkfifo(folder / "to")
        _refused(staging.rename("r.json", "to"), tmp_path, ".benchhand/staging/to")
    assert (folder / "r.json").read_bytes() == b"result"
    found = os.stat(folder / "to", follow_symlinks=False)
    assert stat.S_ISLNK(found.st_mode) if kind == "link" else stat.S_ISFIFO(found.st_mode)
    if kind == "link":
        assert os.readlink(folder / "to") == str(outside / "f")
    _unchanged(outside)


# Every root from the one project anchor, with its access (FR-063, FR-070).

_PROJECT_ROOTS = {
    RootName.design: "design",
    RootName.design_flow: "design",
    RootName.sealed: ".benchhand/sealed",
    RootName.staging: ".benchhand/staging",
    RootName.objects: ".benchhand/objects",
    RootName.flow: ".benchhand/flow",
    RootName.jobs: ".benchhand/jobs",
    RootName.logs: ".benchhand/logs",
    RootName.managed: ".benchhand",
    RootName.machine: ".benchhand",
    RootName.state: ".benchhand",
}


@pytest.mark.parametrize(("name", "where"), _PROJECT_ROOTS.items())
def test_each_root_is_made_where_the_layout_names_it(
    anchor: ProjectAnchor, project: Path, name: RootName, where: str
) -> None:
    with _root(anchor, name) as root:
        assert os.path.samestat(os.fstat(root.fd), os.stat(project / where))
    assert not (project / where).is_symlink()


@pytest.mark.parametrize(("name", "where"), _PROJECT_ROOTS.items())
def test_a_link_at_a_root_is_refused(
    project: Path, outside: Path, tmp_path: Path, name: RootName, where: str
) -> None:
    (project / where).parent.mkdir(parents=True, exist_ok=True)
    (project / where).symlink_to(outside)
    with ProjectAnchor.open(ProjectLayout(project)) as anchor:
        _refused(anchor.root(name, create=True), tmp_path, where)
    _unchanged(outside)


@pytest.mark.parametrize(
    "name", [name for name, where in _PROJECT_ROOTS.items() if where.startswith(".benchhand/")]
)
def test_a_link_at_the_machine_folder_is_refused_for_each_root_below_it(
    project: Path, outside: Path, tmp_path: Path, name: RootName
) -> None:
    (project / ".benchhand").symlink_to(outside)
    with ProjectAnchor.open(ProjectLayout(project)) as anchor:
        _refused(anchor.root(name, create=True), tmp_path, ".benchhand")
    _unchanged(outside)


def test_a_root_that_is_absent_is_not_made_without_create(anchor: ProjectAnchor, project: Path) -> None:
    with pytest.raises(FileNotFoundError):
        anchor.root(RootName.sealed)
    assert not (project / ".benchhand").exists()


def test_the_setup_design_handle_writes_only_the_product_file(
    anchor: ProjectAnchor, project: Path, tmp_path: Path
) -> None:
    with _root(anchor, RootName.design) as design:
        assert design.replace("product.yaml", b"name: x\n") is None
        _refused(design.replace("policy.yaml", b"x"), tmp_path, "design/policy.yaml")
        _refused(design.create_file("requirements.yaml"), tmp_path, "design/requirements.yaml")
        _refused(design.make_folders("decisions"), tmp_path, "design/decisions")
        _refused(design.rename("product.yaml", "renamed.yaml"), tmp_path, "design/product.yaml")
        _refused(design.remove("product.yaml"), tmp_path, "design/product.yaml")
        fd = design.open_file("product.yaml")
        assert isinstance(fd, int) and _read(fd) == b"name: x\n"
    assert os.listdir(project / "design") == ["product.yaml"]


def test_the_flow_design_handle_writes_only_the_effect_targets(
    anchor: ProjectAnchor, project: Path, tmp_path: Path
) -> None:
    """FR-070: product.yaml, policy.yaml, decisions/ and the set-aside of a target by its decision id."""
    with _root(anchor, RootName.design_flow) as design:
        assert design.replace("product.yaml", b"p") is None
        assert design.replace("policy.yaml", b"q") is None
        assert design.make_folders("decisions") is None
        assert design.replace("decisions/DR-001-first.md", b"d") is None
        assert design.rename("product.yaml", "product.yaml.flow-prev-DR-001") is None
        _refused(design.replace("requirements.yaml", b"x"), tmp_path, "design/requirements.yaml")
        _refused(
            design.rename("policy.yaml", "policy.yaml.flow-prev-later"),
            tmp_path,
            "design/policy.yaml.flow-prev-later",
        )
        _refused(design.make_folders("parts"), tmp_path, "design/parts")
    found = sorted(os.listdir(project / "design"))
    assert found == ["decisions", "policy.yaml", "product.yaml.flow-prev-DR-001"]


def test_the_machine_handle_only_creates_the_listed_folders(
    anchor: ProjectAnchor, project: Path, tmp_path: Path
) -> None:
    listed = ["flow", "jobs", "logs", "objects", "sealed", "staging"]
    with _root(anchor, RootName.machine) as machine, _folder(machine) as held:
        for name in listed:
            assert held.make_folder(name) is None
        assert held.make_folder("sealed") is None  # an existing folder is kept
        _refused(held.make_folder("rules"), tmp_path, ".benchhand/rules")
        _refused(held.create("state.sqlite"), tmp_path, ".benchhand/state.sqlite")
        _refused(held.replace(".gitignore", b"*"), tmp_path, ".benchhand/.gitignore")
        _refused(held.open("sealed"), tmp_path, ".benchhand/sealed")
    assert sorted(os.listdir(project / ".benchhand")) == listed


@pytest.mark.parametrize("umask", [0o022, 0o007], ids=["umask-022", "umask-007"])
@pytest.mark.parametrize("through", ["machine", "logs"])
def test_the_logs_folder_is_made_private_whatever_the_umask(project: Path, umask: int, through: str) -> None:
    """FR-065: `.benchhand/logs/` is made 0700, through the machine handle and through the logs root alike;
    `.benchhand/` itself and its other folders take the umask."""
    previous = os.umask(umask)
    try:
        with ProjectAnchor.open(ProjectLayout(project)) as anchor:
            if through == "machine":
                with _root(anchor, RootName.machine) as machine, _folder(machine) as held:
                    assert held.make_folder("logs") is None
                    assert held.make_folder("sealed") is None
            else:
                _root(anchor, RootName.logs).close()
                _root(anchor, RootName.sealed).close()
    finally:
        os.umask(previous)
    machine_folder = project / ".benchhand"
    assert stat.S_IMODE((machine_folder / "logs").stat().st_mode) == 0o700
    assert stat.S_IMODE((machine_folder / "sealed").stat().st_mode) == 0o777 & ~umask
    assert stat.S_IMODE(machine_folder.stat().st_mode) == 0o777 & ~umask


def test_an_existing_logs_folder_keeps_its_mode(anchor: ProjectAnchor, project: Path) -> None:
    (project / ".benchhand" / "logs").mkdir(parents=True)
    os.chmod(project / ".benchhand" / "logs", 0o750)
    _root(anchor, RootName.logs).close()
    assert stat.S_IMODE((project / ".benchhand" / "logs").stat().st_mode) == 0o750


def _make_logs(anchor: ProjectAnchor, through: str) -> None:
    if through == "machine":
        with _root(anchor, RootName.machine) as machine, _folder(machine) as held:
            assert held.make_folder("logs") is None
    else:
        _root(anchor, RootName.logs).close()


@pytest.mark.parametrize("through", ["machine", "logs"])
def test_the_logs_folder_is_made_private_and_usable_under_a_umask_of_0700(
    anchor: ProjectAnchor, project: Path, through: str
) -> None:
    """FR-065: with `.benchhand/` already there, a umask that strips the owner's bits still leaves `logs/` exactly
    0700, set before it is opened, so storage logs can be written in it once the umask is back."""
    (project / ".benchhand").mkdir()
    previous = os.umask(0o700)
    try:
        _make_logs(anchor, through)
    finally:
        os.umask(previous)
    assert stat.S_IMODE((project / ".benchhand" / "logs").stat().st_mode) == 0o700
    with _root(anchor, RootName.logs, create=False) as logs:
        fd = logs.create_file("chain.log")
        assert isinstance(fd, int), fd
        os.write(fd, b"line\n")
        os.close(fd)
    assert (project / ".benchhand" / "logs" / "chain.log").read_bytes() == b"line\n"


@pytest.mark.parametrize("swap", ["folder", "link"])
def test_a_folder_or_link_swapped_in_before_the_logs_folder_opens_is_refused(
    anchor: ProjectAnchor, outside: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, swap: str
) -> None:
    """FR-063/FR-065: the folder `logs/` was made as is replaced between its chmod and its open, by another
    folder of exactly 0700 or by a link out of the project. The open must find the folder it made, so a folder
    is refused as moved and a link as a link; nothing is written into either."""
    benchhand = tmp_path / "project" / ".benchhand"
    benchhand.mkdir()
    logs = benchhand / "logs"
    real_chmod = os.chmod

    def chmod_then_swap(path: str, mode: int, **kwargs: object) -> None:
        real_chmod(path, mode, **kwargs)  # type: ignore[arg-type]
        if path != "logs":
            return
        logs.rename(benchhand / "logs.old")
        if swap == "folder":
            logs.mkdir()
            real_chmod(logs, 0o700)
        else:
            logs.symlink_to(outside)

    monkeypatch.setattr(os, "chmod", chmod_then_swap)
    refused = _refused(anchor.root(RootName.logs, create=True), tmp_path, ".benchhand/logs")
    monkeypatch.undo()
    if swap == "folder":
        assert "was moved or replaced while it was held" in refused.finding.message
        assert not logs.is_symlink() and list(logs.iterdir()) == []
    else:
        assert "is a symbolic link or not a folder" in refused.finding.message
        assert logs.is_symlink()
        _unchanged(outside)
    assert list((benchhand / "logs.old").iterdir()) == []


@pytest.mark.skipif(os.geteuid() == 0, reason="root opens a 0000 folder")
@pytest.mark.parametrize("through", ["machine", "logs"])
def test_an_existing_logs_folder_that_cant_be_opened_is_refused_and_left_alone(
    anchor: ProjectAnchor, project: Path, tmp_path: Path, through: str
) -> None:
    """A `logs/` an earlier run left 0000 is refused, not raised, and keeps its mode: this call didn't make it."""
    logs = project / ".benchhand" / "logs"
    logs.mkdir(parents=True)
    logs.chmod(0o000)
    try:
        if through == "machine":
            with _root(anchor, RootName.machine) as machine, _folder(machine) as held:
                refused = _refused(held.make_folder("logs"), tmp_path, ".benchhand/logs")
        else:
            refused = _refused(anchor.root(RootName.logs, create=True), tmp_path, ".benchhand/logs")
        assert "EACCES" in refused.finding.message
        assert stat.S_IMODE(logs.stat().st_mode) == 0o000
    finally:
        logs.chmod(0o700)


def test_the_managed_handle_writes_only_the_two_managed_files(
    anchor: ProjectAnchor, project: Path, tmp_path: Path
) -> None:
    with _root(anchor, RootName.managed) as managed:
        assert managed.replace(".gitignore", b"*\n") is None
        assert managed.replace(".gitattributes", b"* -text\n") is None
        _refused(managed.replace(".gitmodules", b"x"), tmp_path, ".benchhand/.gitmodules")
        _refused(managed.make_folders("sealed"), tmp_path, ".benchhand/sealed")
    assert sorted(os.listdir(project / ".benchhand")) == [".gitattributes", ".gitignore"]


def test_the_flow_root_holds_only_its_commits_and_its_lock(
    anchor: ProjectAnchor, project: Path, tmp_path: Path
) -> None:
    with _root(anchor, RootName.flow) as flow:
        fd = flow.create_file(".lock")
        assert isinstance(fd, int)
        os.close(fd)
        assert flow.make_folders("commits/DR-007") is None
        assert flow.replace("commits/DR-007/commit.json", b"{}") is None
        _refused(flow.make_folders("commits/later"), tmp_path, ".benchhand/flow/commits/later")
        _refused(flow.replace("notes.txt", b"x"), tmp_path, ".benchhand/flow/notes.txt")
        _refused(flow.make_folders(".lock"), tmp_path, ".benchhand/flow/.lock")
    assert sorted(os.listdir(project / ".benchhand" / "flow")) == [".lock", "commits"]


def test_the_flow_lock_is_never_removed_replaced_or_renamed_onto(
    anchor: ProjectAnchor, project: Path, tmp_path: Path
) -> None:
    """A holder keeps its lock on the `.lock` it opened, so a new file at that name would let a later caller
    take a second lock: only an open and an `O_EXCL` create are allowed there."""
    lock = project / ".benchhand" / "flow" / ".lock"
    with _root(anchor, RootName.flow) as flow:
        fd = flow.create_file(".lock")
        assert isinstance(fd, int)
        os.close(fd)
        held = os.stat(lock)
        assert flow.make_folders("commits/DR-007") is None
        assert flow.replace("commits/DR-007/commit.json", b"{}") is None
        _refused(flow.remove(".lock"), tmp_path, ".benchhand/flow/.lock")
        _refused(flow.replace(".lock", b"x"), tmp_path, ".benchhand/flow/.lock")
        _refused(flow.rename("commits/DR-007/commit.json", ".lock"), tmp_path, ".benchhand/flow/.lock")
        _refused(flow.rename(".lock", "commits/DR-007/lock"), tmp_path, ".benchhand/flow/.lock")
        with _folder(flow, "commits/DR-007") as commit, _folder(flow) as root:
            _refused(commit.link("commit.json", root, ".lock"), tmp_path, ".benchhand/flow/.lock")
        fd = flow.open_file(".lock")
        assert isinstance(fd, int)
        os.close(fd)
    assert os.path.samestat(os.stat(lock), held) and lock.read_bytes() == b""
    assert os.listdir(project / ".benchhand" / "flow" / "commits" / "DR-007") == ["commit.json"]


def test_the_jobs_root_holds_only_job_fences(
    anchor: ProjectAnchor, project: Path, outside: Path, tmp_path: Path
) -> None:
    with _root(anchor, RootName.jobs) as jobs:
        fd = jobs.create_file("job-1.fence")
        assert isinstance(fd, int)
        os.close(fd)
        fd = jobs.open_file("job-1.fence")
        assert isinstance(fd, int)
        os.close(fd)
        _refused(jobs.create_file("job-1.lock"), tmp_path, ".benchhand/jobs/job-1.lock")
        _refused(jobs.create_file(".hidden.fence"), tmp_path, ".benchhand/jobs/.hidden.fence")
        _refused(jobs.make_folders("job-2"), tmp_path, ".benchhand/jobs/job-2")
        (project / ".benchhand" / "jobs" / "job-3.fence").symlink_to(outside / "f")
        _refused(jobs.open_file("job-3.fence"), tmp_path, ".benchhand/jobs/job-3.fence")
    _unchanged(outside)


def test_the_state_root_allows_the_database_files_by_name_only(
    anchor: ProjectAnchor, project: Path, tmp_path: Path
) -> None:
    names = ["state.sqlite", "state.sqlite-journal", "state.sqlite-shm", "state.sqlite-wal"]
    with _root(anchor, RootName.state) as state:
        for name in names:
            fd = state.create_file(name)
            assert isinstance(fd, int)
            os.close(fd)
            assert isinstance(state.stat(name), os.stat_result)
        _refused(state.create_file("state.sqlite-other"), tmp_path, ".benchhand/state.sqlite-other")
        _refused(state.create_file("project"), tmp_path, ".benchhand/project")
    assert sorted(os.listdir(project / ".benchhand")) == names


@pytest.mark.parametrize("legacy_record", [False, True])
def test_the_legacy_record_is_a_read_only_root_only_with_the_flag(
    project: Path, tmp_path: Path, legacy_record: bool
) -> None:
    (project / "hw").mkdir()
    (project / "hw" / "product.yaml").write_bytes(b"old")
    with ProjectAnchor.open(ProjectLayout(project, legacy_record=legacy_record)) as anchor:
        root = anchor.root(RootName.legacy, create=True)
        if not legacy_record:
            _refused(root, tmp_path, "hw")
            return
        assert isinstance(root, SafeRoot)
        with root:
            fd = root.open_file("product.yaml")
            assert isinstance(fd, int) and _read(fd) == b"old"
            _refused(root.replace("product.yaml", b"new"), tmp_path, "hw/product.yaml")
            _refused(root.make_folders("decisions"), tmp_path, "hw/decisions")
    assert (project / "hw" / "product.yaml").read_bytes() == b"old"


# The git anchor (FR-023) and the state anchor (FR-042).


def _git_entry(anchor: ProjectAnchor) -> GitChain | GitFile | PathRefusal:
    entry = anchor.find_git()
    assert isinstance(entry, GitEntry)
    with entry:
        return entry.open()


def test_a_git_folder_is_a_read_only_root(anchor: ProjectAnchor, project: Path, tmp_path: Path) -> None:
    (project / ".git" / "refs").mkdir(parents=True)
    (project / ".git" / "HEAD").write_bytes(b"ref: refs/heads/main\n")
    entry = _git_entry(anchor)
    assert isinstance(entry, GitChain)
    with entry, entry.root(in_project=True) as root:
        fd = root.open_file("HEAD")
        assert isinstance(fd, int) and _read(fd) == b"ref: refs/heads/main\n"
        _refused(root.replace("HEAD", b"x"), tmp_path, ".git/HEAD")
        _refused(root.make_folders("refs/x"), tmp_path, ".git/refs")


def test_a_git_file_is_opened_for_reading(anchor: ProjectAnchor, project: Path) -> None:
    (project / ".git").write_bytes(b"gitdir: /somewhere\n")
    entry = _git_entry(anchor)
    assert isinstance(entry, GitFile)
    assert _read(entry.fd) == b"gitdir: /somewhere\n"


@pytest.mark.parametrize("target", ["folder", "file"])
def test_a_linked_git_entry_is_refused(
    anchor: ProjectAnchor, project: Path, outside: Path, tmp_path: Path, target: str
) -> None:
    (project / ".git").symlink_to(outside if target == "folder" else outside / "f")
    _refused(_git_entry(anchor), tmp_path, ".git")


def test_the_nearest_git_entry_above_the_project_is_found(tmp_path: Path) -> None:
    """A project below a repository's top level finds the repository's `.git`, two levels up."""
    inner = tmp_path / "repo" / "a" / "b"
    inner.mkdir(parents=True)
    (tmp_path / "repo" / ".git").mkdir()
    with ProjectAnchor.open(ProjectLayout(inner)) as anchor:
        entry = anchor.find_git()
        assert isinstance(entry, GitEntry)
        with entry:
            assert (entry.holder.ups, entry.in_project) == (2, False)
            assert entry.holder.identity() == _identity(tmp_path / "repo")


def test_a_gitdir_pointer_is_walked_part_by_part(outside: Path, tmp_path: Path) -> None:
    """Each part is opened from the folder before it with no link followed; below the target nothing is
    followed or written either."""
    target = tmp_path / "common" / "worktrees" / "one"
    target.mkdir(parents=True)
    (target / "HEAD").write_bytes(b"ref: refs/heads/one\n")
    (target / "commondir").symlink_to(outside / "f")
    (tmp_path / "alias").symlink_to(tmp_path / "common")
    with ProjectAnchor.open(ProjectLayout(tmp_path)) as anchor:
        holder = GitChain([os.dup(anchor.fd)], [], absolute=False, ups=0)
        with holder:
            _refused(holder.walk("alias/worktrees/one"), tmp_path)
            _refused(holder.walk("common/../alias/worktrees/one"), tmp_path)
            walked = holder.walk(f"{tmp_path}/common//worktrees/./one/../one")
            assert isinstance(walked, GitChain)
            with walked, walked.root() as root:
                assert walked.names[-3:] == ["common", "worktrees", "one"]
                assert walked.identity() == _identity(target)
                fd = root.open_file("HEAD")
                assert isinstance(fd, int) and _read(fd) == b"ref: refs/heads/one\n"
                _refused(root.open_file("commondir"), tmp_path)  # outside the project: no path is named
                _refused(root.replace("HEAD", b"x"), tmp_path)
    _unchanged(outside)


def _identity(path: Path) -> tuple[int, int]:
    found = path.stat()
    return (found.st_dev, found.st_ino)


def test_a_state_anchor_makes_its_folders_private_whatever_the_umask(tmp_path: Path) -> None:
    state_dir = tmp_path / "state" / "benchhand"
    previous = os.umask(0o277)  # a umask that leaves a new folder 0500, which nothing could be made in
    try:
        anchor = StateAnchor.open(state_dir)
        assert isinstance(anchor, StateAnchor)
        with anchor:
            root = anchor.subfolder("0" * 32)
            assert isinstance(root, SafeRoot)
            with root:
                fd = root.create_file("project")
                assert isinstance(fd, int)
                os.close(fd)
                _refused(root.create_file("other"), tmp_path)
    finally:
        os.umask(previous)
    for folder in (tmp_path / "state", state_dir, state_dir / ("0" * 32)):
        assert stat.S_IMODE(folder.stat().st_mode) == 0o700


def test_a_linked_state_subfolder_is_refused(outside: Path, tmp_path: Path) -> None:
    state_dir = tmp_path / "state"
    state_dir.mkdir()
    (state_dir / ("0" * 32)).symlink_to(outside)
    anchor = StateAnchor.open(state_dir)
    assert isinstance(anchor, StateAnchor)
    with anchor:
        _refused(anchor.subfolder("0" * 32), tmp_path)
        _refused(anchor.subfolder("../x"), tmp_path)
    _unchanged(outside)
