# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The path-safety primitive on real folders: the project anchor, the allowed roots of FR-063 with their access,
the git and state anchors, and the walk that follows no link (spec 003, FR-063, FR-070; research R16; CWE-22,
CWE-59, CWE-367)."""

from __future__ import annotations

import ast
import errno
import os
import stat
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
from benchhand_core.storage import ProjectLayout
from benchhand_core.storage import paths as storage_paths
from benchhand_core.storage.paths import (
    Folder,
    GitFile,
    PathRefusal,
    ProjectAnchor,
    RootName,
    SafeRoot,
    StateAnchor,
    open_git_target,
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


@pytest.mark.parametrize("umask", [0o022, 0o077], ids=["umask-022", "umask-077"])
@pytest.mark.parametrize("through", ["machine", "staging"])
def test_the_staging_folder_is_made_private_whatever_the_umask(
    project: Path, umask: int, through: str
) -> None:
    """`storage.bounds` assembles only in a staging folder that is exactly 0700 (FR-064): it is made so through
    the staging root and through the machine handle alike, and `.benchhand/` itself takes the umask."""
    (project / ".benchhand").mkdir()
    previous = os.umask(umask)
    try:
        with ProjectAnchor.open(ProjectLayout(project)) as anchor:
            if through == "machine":
                with _root(anchor, RootName.machine) as machine, _folder(machine) as held:
                    assert held.make_folder("staging") is None
            else:
                _root(anchor, RootName.staging).close()
    finally:
        os.umask(previous)
    assert stat.S_IMODE((project / ".benchhand" / "staging").stat().st_mode) == 0o700


def test_an_existing_staging_folder_keeps_its_mode(anchor: ProjectAnchor, project: Path) -> None:
    (project / ".benchhand" / "staging").mkdir(parents=True)
    os.chmod(project / ".benchhand" / "staging", 0o750)
    _root(anchor, RootName.staging).close()
    assert stat.S_IMODE((project / ".benchhand" / "staging").stat().st_mode) == 0o750


def test_an_existing_logs_folder_keeps_its_mode(anchor: ProjectAnchor, project: Path) -> None:
    (project / ".benchhand" / "logs").mkdir(parents=True)
    os.chmod(project / ".benchhand" / "logs", 0o750)
    _root(anchor, RootName.logs).close()
    assert stat.S_IMODE((project / ".benchhand" / "logs").stat().st_mode) == 0o750


def _make_private(anchor: ProjectAnchor, through: str, name: str) -> object:
    """`.benchhand/<name>`, `logs` or `staging`, made exactly 0700 through the machine handle or through its own
    root; what that gives."""
    if through == "machine":
        with _root(anchor, RootName.machine, create=False) as machine, _folder(machine) as held:
            return held.make_folder(name)
    made = anchor.root(RootName(name), create=True)
    if isinstance(made, SafeRoot):
        made.close()
    return made


_PRIVATE_ROUTES = [
    pytest.param(("machine", "logs"), id="logs-by-machine"),
    pytest.param(("logs", "logs"), id="logs-by-root"),
    pytest.param(("machine", "staging"), id="staging-by-machine"),
    pytest.param(("staging", "staging"), id="staging-by-root"),
]


_ALL_PRIVATE_ROUTES = [
    "logs-by-machine",
    "logs-by-root",
    "staging-by-machine",
    "staging-by-root",
    "state-anchor",
    "state-subfolder",
    "assembly",
]


def _private_route(tmp_path: Path, route: str) -> tuple[Path, str, str | None]:
    """The folder a route makes its private folder in, made here empty, the folder's name, and the path a refusal
    names: a state folder lies outside the project, so its refusal names none. The assembly route's parent is the
    staging folder, made here this user's and exactly 0700."""
    if route == "assembly":
        parent = tmp_path / "project" / ".benchhand" / "staging"
        parent.mkdir(parents=True)
        parent.chmod(0o700)
        return parent, "child", ".benchhand/staging/child"
    if route.startswith("state-"):
        parent = tmp_path / "state"
        parent.mkdir()
        return parent, "benchhand" if route == "state-anchor" else "0" * 32, None
    name = route.split("-by-")[0]
    parent = tmp_path / "project" / ".benchhand"
    parent.mkdir()
    return parent, name, f".benchhand/{name}"


def _make_by_route(anchor: ProjectAnchor, tmp_path: Path, route: str) -> object:
    """The private folder of `route` made: `logs/` or `staging/` through the machine handle or its own root, the
    state folder `state/benchhand` by `StateAnchor.open`, a project's subfolder in `state/`, or the assembly child
    `staging/child` by `Folder.make_private_child`; what that gives."""
    if route == "assembly":
        return _make_assembly_child(anchor)
    if route == "state-anchor":
        made = StateAnchor.open(tmp_path / "state" / "benchhand")
        if isinstance(made, StateAnchor):
            made.close()
        return made
    if route == "state-subfolder":
        state = StateAnchor.open(tmp_path / "state")
        assert isinstance(state, StateAnchor), state
        with state:
            made = state.subfolder("0" * 32)
        if isinstance(made, SafeRoot):
            made.close()
        return made
    name, through = route.split("-by-")
    return _make_private(anchor, "machine" if through == "machine" else name, name)


_UMASK_KEPT = [0o077, 0o277, 0o022, 0o177, 0o000]
_UMASK_UNOPENABLE = [0o700, 0o777]
_REPLACED = "was replaced by another folder after it was made"
_LEFT = "its private mode couldn't be set through its handle, and the folder was left in place"
_REMOVED = "its private mode couldn't be set through its handle, so the empty folder was removed"


def _never_umask(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """Every `os.umask` call storage makes from here on, recorded and passed through; the test reads its own umask
    with the saved function."""
    calls: list[int] = []
    real = os.umask

    def recorded(mask: int) -> int:
        calls.append(mask)
        return real(mask)

    monkeypatch.setattr(os, "umask", recorded)
    return calls


@pytest.mark.parametrize("umask", _UMASK_KEPT, ids=[f"{mask:03o}" for mask in _UMASK_KEPT])
@pytest.mark.parametrize("route", _ALL_PRIVATE_ROUTES)
def test_each_private_folder_is_made_exactly_0700_and_the_umask_is_never_touched(
    anchor: ProjectAnchor, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, umask: int, route: str
) -> None:
    """FR-065 (lead ruling B, round 8): each route makes its folder by `mkdir` 0700 and sets exactly 0700 through the
    handle of the folder made, whatever the umask, including ones that take an owner bit (277, 177). Storage never
    calls `os.umask`, so the umask the test set is the one in force afterwards."""
    parent, name, _shown = _private_route(tmp_path, route)
    real_umask = os.umask
    previous = real_umask(umask)
    try:
        calls = _never_umask(monkeypatch)
        made = _make_by_route(anchor, tmp_path, route)
        monkeypatch.undo()
    finally:
        left = real_umask(previous)
    assert not isinstance(made, PathRefusal), made
    assert calls == []
    assert left == umask
    assert os.listdir(parent) == [name]
    found = (parent / name).stat()
    assert stat.S_IMODE(found.st_mode) == 0o700
    assert found.st_uid == os.geteuid()


@pytest.mark.skipif(os.geteuid() == 0, reason="root opens a 0000 folder")
@pytest.mark.parametrize("umask", _UMASK_UNOPENABLE, ids=[f"{mask:03o}" for mask in _UMASK_UNOPENABLE])
@pytest.mark.parametrize("route", _ALL_PRIVATE_ROUTES)
def test_a_folder_the_umask_leaves_unopenable_is_refused_and_left(
    anchor: ProjectAnchor, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, umask: int, route: str
) -> None:
    """A umask that takes the owner's read bit leaves the folder made 0000, which this process can't open, so its mode
    can't be set through a handle: the call is refused, never raised, and, as the folder couldn't be checked through
    a handle, it is left on every route, the assembly child included, and the finding says so. The umask is never
    read or changed."""
    parent, name, shown = _private_route(tmp_path, route)
    real_umask = os.umask
    previous = real_umask(umask)
    try:
        calls = _never_umask(monkeypatch)
        made = _make_by_route(anchor, tmp_path, route)
        monkeypatch.undo()
    finally:
        left = real_umask(previous)
    try:
        refused = _refused(made, tmp_path, shown)
        assert _LEFT in refused.finding.message and "(EACCES)" in refused.finding.message
        assert calls == []
        assert left == umask
        assert os.listdir(parent) == [name]
    finally:
        (parent / name).chmod(0o700)


_RECOVERY = "If it is an empty folder that a refused or interrupted creation left, remove that empty folder, then retry."


@pytest.mark.skipif(os.geteuid() == 0, reason="root opens a 0000 folder")
@pytest.mark.parametrize("route", _ALL_PRIVATE_ROUTES)
def test_a_retry_over_a_folder_a_refused_creation_left_is_refused_naming_it_and_its_recovery(
    anchor: ProjectAnchor, tmp_path: Path, route: str
) -> None:
    """Round 8, medium (durability, `paths.py:351,425,1120`): the 0000 folder a umask of 700 leaves is kept, so a retry
    under a usable umask meets it: a private folder it can't open on the logs/, staging and state subfolder routes, an
    anchor it can't open on the state anchor, and an existing name for the fixed-name assembly child. Each retry is
    refused, never raised: the finding names the folder, by its project path or as the state directory's, and the
    operator's recovery. Once that empty folder is removed, as the finding says, the next retry makes it 0700."""
    parent, name, shown = _private_route(tmp_path, route)
    previous = os.umask(0o700)
    try:
        _refused(_make_by_route(anchor, tmp_path, route), tmp_path, shown)
    finally:
        os.umask(previous)
    previous = os.umask(0o077)
    try:
        retried = _refused(_make_by_route(anchor, tmp_path, route), tmp_path, shown)
        assert retried.finding.message.endswith(_RECOVERY)
        assert ("of the state directory" in retried.finding.message) is route.startswith("state-")
        if shown is not None:
            assert f"The folder is `{shown}`." in retried.finding.message
        else:
            assert " The folder is the state directory" in retried.finding.message
        if shown is not None:
            assert f"The folder is `{shown}`." in retried.finding.message
        else:
            assert " The folder is the state directory" in retried.finding.message
        assert os.listdir(parent) == [name]
        (parent / name).rmdir()  # the recovery the finding gives: the empty folder left is removed
        made = _make_by_route(anchor, tmp_path, route)
    finally:
        os.umask(previous)
        if (parent / name).exists():
            (parent / name).chmod(0o700)
    assert not isinstance(made, PathRefusal), made
    assert stat.S_IMODE((parent / name).stat().st_mode) == 0o700


def test_a_retry_names_a_folder_with_a_newline_in_its_name_escaped_and_without_the_host_path(
    anchor: ProjectAnchor, tmp_path: Path
) -> None:
    """Round 11 (FR-065): the existing name that blocks a retry is named by its root-relative component, a newline in
    it written `%0A`, so the message holds no raw control character and no host path."""
    with _root(anchor, RootName.staging) as staging, _folder(staging) as held:
        first = held.make_private_child("a\nb")
        assert isinstance(first, Folder), first
        first.close()
        retried = held.make_private_child("a\nb")
    assert isinstance(retried, PathRefusal), retried
    message = retried.finding.message
    assert "The folder is `.benchhand/staging/a%0Ab`." in message
    assert "\n" not in message
    assert message.endswith(_RECOVERY)
    assert str(tmp_path) not in message


def _swap(parent: Path, name: str) -> os.stat_result:
    """The folder at `parent / name` moved to `<name>.old` and an empty folder of this user's, mode 0500, put in its
    place: within 0700, so only its device and inode tell it from the folder made. Its `stat`."""
    (parent / name).rename(parent / f"{name}.old")
    (parent / name).mkdir()
    (parent / name).chmod(0o500)
    return (parent / name).stat()


def _closed(fd: int) -> None:
    """The descriptor `fd` is closed: `fstat` on it fails with `EBADF`."""
    with pytest.raises(OSError) as raised:
        os.fstat(fd)
    assert raised.value.errno == errno.EBADF


@pytest.mark.parametrize("when", ["before-the-open", "after-the-open"])
@pytest.mark.parametrize("route", _ALL_PRIVATE_ROUTES)
def test_a_folder_swapped_in_after_the_mkdir_is_refused_closed_and_never_touched(
    anchor: ProjectAnchor, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, route: str, when: str
) -> None:
    """CWE-367 (round 7, high): after the `stat` that takes the new folder's identity, another empty folder of this
    user's is put at its name, before the no-follow open or between the open and the identity check. The handle is
    closed and the call refused: the replacement is never adopted, chmodded or removed, and the folder made stays
    where it was moved."""
    parent, name, shown = _private_route(tmp_path, route)
    real_open = os.open
    opened: list[int] = []
    swapped: list[os.stat_result] = []

    def hooked_open(path: str, flags: int, mode: int = 0o777, *, dir_fd: int | None = None) -> int:
        if path != name or swapped:
            return real_open(path, flags, mode, dir_fd=dir_fd)
        if when == "before-the-open":
            swapped.append(_swap(parent, name))
        fd = real_open(path, flags, mode, dir_fd=dir_fd)
        opened.append(fd)
        if when == "after-the-open":
            swapped.append(_swap(parent, name))
        return fd

    monkeypatch.setattr(os, "open", hooked_open)
    made = _make_by_route(anchor, tmp_path, route)
    monkeypatch.undo()
    refused = _refused(made, tmp_path, shown)
    assert _REPLACED in refused.finding.message
    assert len(opened) == 1
    _closed(opened[0])
    now = (parent / name).stat()
    assert (now.st_dev, now.st_ino) == (swapped[0].st_dev, swapped[0].st_ino)
    assert stat.S_IMODE(now.st_mode) == 0o500
    assert os.listdir(parent / name) == []
    assert sorted(os.listdir(parent)) == sorted([name, f"{name}.old"])


@pytest.mark.skipif(os.geteuid() == 0, reason="root opens a 0000 folder")
@pytest.mark.parametrize("route", _ALL_PRIVATE_ROUTES)
def test_a_folder_swapped_in_before_the_first_stat_is_never_removed(
    anchor: ProjectAnchor, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, route: str
) -> None:
    """CWE-367 (round 6, high): right after the `mkdir`, before the no-follow `stat` that takes the new folder's
    identity, the folder made is renamed aside and another empty folder of this user's, mode 0000, put at its name.
    It can't be opened, so it is never checked through a handle: it is refused and left on every route, the assembly
    child included, and so is the folder made."""
    parent, name, shown = _private_route(tmp_path, route)
    real_mkdir = os.mkdir
    removed: list[object] = []

    def mkdir_then_swap(path: str, mode: int = 0o777, *, dir_fd: int | None = None) -> None:
        real_mkdir(path, mode, dir_fd=dir_fd)
        if path == name:
            (parent / name).rename(parent / f"{name}.old")
            (parent / name).mkdir(mode=0o000)

    monkeypatch.setattr(os, "mkdir", mkdir_then_swap)
    monkeypatch.setattr(os, "rmdir", lambda *args, **kwargs: removed.append(args))
    made = _make_by_route(anchor, tmp_path, route)
    monkeypatch.undo()
    try:
        refused = _refused(made, tmp_path, shown)
        assert _LEFT in refused.finding.message and "(EACCES)" in refused.finding.message
        assert removed == []
        assert sorted(os.listdir(parent)) == sorted([name, f"{name}.old"])
    finally:
        (parent / name).chmod(0o700)


@pytest.mark.parametrize("route", _ALL_PRIVATE_ROUTES)
def test_a_folder_holding_an_entry_swapped_in_before_the_first_stat_is_refused_untouched(
    anchor: ProjectAnchor, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, route: str
) -> None:
    """CWE-367: before the `stat` that takes the new folder's identity, a folder of this user's, mode 0500 and holding
    a file, is put at its name. A folder this call just made is empty, so it is refused as a replacement: it isn't
    chmodded, its file is kept, nothing is removed, and the folder made stays where it was moved."""
    parent, name, shown = _private_route(tmp_path, route)
    parent.chmod(0o700)
    real_mkdir = os.mkdir

    def mkdir_then_swap(path: str, mode: int = 0o777, *, dir_fd: int | None = None) -> None:
        real_mkdir(path, mode, dir_fd=dir_fd)
        if path == name:
            (parent / name).rename(parent / f"{name}.old")
            (parent / name).mkdir()
            (parent / name / "theirs").write_bytes(b"theirs")
            (parent / name).chmod(0o500)

    monkeypatch.setattr(os, "mkdir", mkdir_then_swap)
    made = _make_by_route(anchor, tmp_path, route)
    monkeypatch.undo()
    try:
        assert _REPLACED in _refused(made, tmp_path, shown).finding.message
        assert stat.S_IMODE((parent / name).stat().st_mode) == 0o500
        assert (parent / name / "theirs").read_bytes() == b"theirs"
        assert sorted(os.listdir(parent)) == sorted([name, f"{name}.old"])
    finally:
        (parent / name).chmod(0o700)


def _failing_fchmod(monkeypatch: pytest.MonkeyPatch, name: str, code: int | None) -> list[int]:
    """`os.open` records each descriptor opened at `name`; `os.fchmod` on one of them fails with `code`, or, with
    None, returns without changing the mode. The recorded descriptors."""
    real_open, real_fchmod = os.open, os.fchmod
    opened: list[int] = []

    def recorded_open(path: str, flags: int, mode: int = 0o777, *, dir_fd: int | None = None) -> int:
        fd = real_open(path, flags, mode, dir_fd=dir_fd)
        if path == name:
            opened.append(fd)
        return fd

    def fchmod(fd: int, mode: int) -> None:
        if fd not in opened:
            real_fchmod(fd, mode)
        elif code is not None:
            raise OSError(code, "fchmod failed")

    monkeypatch.setattr(os, "open", recorded_open)
    monkeypatch.setattr(os, "fchmod", fchmod)
    return opened


@pytest.mark.parametrize("code", [errno.EPERM, None], ids=["fchmod-fails", "mode-not-set"])
@pytest.mark.parametrize("route", _ALL_PRIVATE_ROUTES)
def test_a_mode_that_cant_be_set_is_refused_and_only_the_assembly_child_is_removed(
    anchor: ProjectAnchor, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, route: str, code: int | None
) -> None:
    """FR-065: an `fchmod` that fails, or one after which the last `fstat` doesn't show 0700 (under umask 277 the
    folder made is 0500), refuses the call. The assembly child, checked through its handle, is removed again from
    this user's 0700 staging folder and the finding says so; on the staging, logs/ and state routes nothing is
    removed and the finding says the folder was left, even in a parent that is this user's and exactly 0700. The
    handle is closed either way."""
    parent, name, shown = _private_route(tmp_path, route)
    parent.chmod(0o700)
    previous = os.umask(0o277)
    try:
        opened = _failing_fchmod(monkeypatch, name, code)
        made = _make_by_route(anchor, tmp_path, route)
        monkeypatch.undo()
    finally:
        os.umask(previous)
    refused = _refused(made, tmp_path, shown)
    assert len(opened) == 1
    _closed(opened[0])
    if code is not None:
        assert "(EPERM)" in refused.finding.message
    if route == "assembly":
        assert _REMOVED in refused.finding.message
        assert refused.cleanup is None
        assert os.listdir(parent) == []
    else:
        assert _LEFT in refused.finding.message
        assert os.listdir(parent) == [name]
        assert stat.S_IMODE((parent / name).stat().st_mode) == 0o500


def test_an_assembly_child_in_a_staging_folder_that_is_not_0700_is_left(
    anchor: ProjectAnchor, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The removal runs only in a parent that is this user's and exactly 0700: in a staging folder of 0750 an assembly
    child whose mode can't be set is left, and the finding says so."""
    parent, name, shown = _private_route(tmp_path, "assembly")
    parent.chmod(0o750)
    opened = _failing_fchmod(monkeypatch, name, errno.EPERM)
    made = _make_by_route(anchor, tmp_path, "assembly")
    monkeypatch.undo()
    refused = _refused(made, tmp_path, shown)
    assert _LEFT in refused.finding.message and "(EPERM)" in refused.finding.message
    _closed(opened[0])
    assert os.listdir(parent) == [name]


def test_a_cleanup_error_after_a_mode_refusal_is_kept_beside_it_by_its_errno_name_only(
    anchor: ProjectAnchor, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Round 8, medium (`paths.py:412`): the assembly child whose mode can't be set is removed again, and that `rmdir`
    fails with `EIO`. The mode refusal stays the finding and says the folder was left, and the cleanup's error is
    attached beside it as `storage.cleanup_failed`, a warning that names the errno only: no path and no OS text."""
    parent, name, shown = _private_route(tmp_path, "assembly")
    _failing_fchmod(monkeypatch, name, errno.EPERM)
    real_rmdir = os.rmdir

    def rmdir(path: str, *, dir_fd: int | None = None) -> None:
        if path == name:
            raise OSError(errno.EIO, "rmdir failed on the disk")
        real_rmdir(path, dir_fd=dir_fd)

    monkeypatch.setattr(os, "rmdir", rmdir)
    made = _make_by_route(anchor, tmp_path, "assembly")
    monkeypatch.undo()
    refused = _refused(made, tmp_path, shown)
    assert _LEFT in refused.finding.message and "(EPERM)" in refused.finding.message
    cleanup = refused.cleanup
    assert cleanup is not None
    assert (cleanup.code, cleanup.severity.value, cleanup.path) == ("storage.cleanup_failed", "warning", None)
    assert cleanup.message.endswith("(EIO).")
    shown_json = cleanup.model_dump_json()
    assert "rmdir failed" not in shown_json and os.strerror(errno.EIO) not in shown_json
    assert str(tmp_path) not in shown_json and name not in shown_json
    assert os.listdir(parent) == [name]


@pytest.mark.parametrize("route", ["logs-by-machine", "logs-by-root", "staging-by-root", "state-subfolder"])
def test_an_existing_private_folder_is_kept_with_its_contents_and_its_mode(
    anchor: ProjectAnchor, tmp_path: Path, route: str
) -> None:
    """A folder this call didn't make is never removed or replaced: it keeps its inode, its entries and its mode."""
    parent, name, _shown = _private_route(tmp_path, route)
    (parent / name).mkdir()
    (parent / name / "kept").write_bytes(b"kept")
    (parent / name).chmod(0o750)
    before = (parent / name).stat()
    made = _make_by_route(anchor, tmp_path, route)
    assert not isinstance(made, PathRefusal), made
    after = (parent / name).stat()
    assert (after.st_dev, after.st_ino, stat.S_IMODE(after.st_mode)) == (before.st_dev, before.st_ino, 0o750)
    assert os.listdir(parent / name) == ["kept"]


@pytest.mark.parametrize("route", _PRIVATE_ROUTES)
def test_a_link_swapped_in_after_a_private_folder_is_made_is_refused_and_its_target_keeps_its_mode(
    anchor: ProjectAnchor, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, route: tuple[str, str]
) -> None:
    """CWE-59, CWE-732: right after its `mkdir`, the folder made exactly 0700 is replaced by a link to a folder of
    this test's, mode 0750. Its mode is set only through the handle of the folder opened without following a
    link, so the link is refused, and its target keeps its mode and stays empty."""
    through, name = route
    benchhand = tmp_path / "project" / ".benchhand"
    benchhand.mkdir()
    target = tmp_path / "target"
    target.mkdir()
    target.chmod(0o750)
    real_mkdir = os.mkdir

    def mkdir_then_swap(path: str, mode: int = 0o777, *, dir_fd: int | None = None) -> None:
        real_mkdir(path, mode, dir_fd=dir_fd)
        if path == name:
            _swap_for_link(benchhand / name, target)

    monkeypatch.setattr(os, "mkdir", mkdir_then_swap)
    made = _make_private(anchor, through, name)
    monkeypatch.undo()
    refused = _refused(made, tmp_path, f".benchhand/{name}")
    assert "is a symbolic link or not a folder" in refused.finding.message
    assert stat.S_IMODE(target.stat().st_mode) == 0o750
    assert (benchhand / name).is_symlink()
    assert list(target.iterdir()) == []
    assert list((benchhand / f"{name}.old").iterdir()) == []


@pytest.mark.parametrize("route", _PRIVATE_ROUTES)
def test_a_folder_swapped_in_before_a_private_folder_opens_is_refused_and_nothing_is_chmodded(
    anchor: ProjectAnchor, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, route: tuple[str, str]
) -> None:
    """CWE-367: between the no-follow `stat` that takes the new folder's identity and its open, another folder of
    this user's, mode 0750, is put at its name. The handle opened isn't the folder made, by device and inode,
    so it is refused before any `fchmod`: the folder swapped in keeps its mode and nothing is written into it."""
    through, name = route
    benchhand = tmp_path / "project" / ".benchhand"
    benchhand.mkdir()
    real_open = os.open
    swapped: list[str] = []

    def swap_then_open(path: str, flags: int, mode: int = 0o777, *, dir_fd: int | None = None) -> int:
        if path == name and not swapped:
            swapped.append(path)
            (benchhand / name).rename(benchhand / f"{name}.old")
            (benchhand / name).mkdir()
            (benchhand / name).chmod(0o750)
        return real_open(path, flags, mode, dir_fd=dir_fd)

    monkeypatch.setattr(os, "open", swap_then_open)
    made = _make_private(anchor, through, name)
    monkeypatch.undo()
    refused = _refused(made, tmp_path, f".benchhand/{name}")
    assert _REPLACED in refused.finding.message
    assert swapped == [name]
    assert stat.S_IMODE((benchhand / name).stat().st_mode) == 0o750
    assert list((benchhand / name).iterdir()) == []
    assert list((benchhand / f"{name}.old").iterdir()) == []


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


@pytest.mark.parametrize("parent", [None, "commits"])
def test_a_private_child_the_roots_access_refuses_is_refused_before_it_is_made(
    anchor: ProjectAnchor, project: Path, tmp_path: Path, parent: str | None
) -> None:
    """`Folder.make_private_child` checks the root's access before its `mkdir`: the flow root makes only
    `commits/<DR-NNN>/`, so a child of another name in it, or in `commits/`, is refused and nothing is made."""
    with _root(anchor, RootName.flow) as flow:
        assert flow.make_folders("commits") is None
        with _folder(flow, parent) as held:
            shown = "/".join((".benchhand", "flow", *((parent,) if parent else ()), "child"))
            _refused(held.make_private_child("child"), tmp_path, shown)
    assert os.listdir(project / ".benchhand" / "flow") == ["commits"]
    assert os.listdir(project / ".benchhand" / "flow" / "commits") == []


def test_a_private_child_is_made_0700_and_held(anchor: ProjectAnchor, project: Path) -> None:
    with _root(anchor, RootName.staging) as staging, _folder(staging) as held:
        child = held.make_private_child("child")
        assert isinstance(child, Folder), child
        with child:
            found = os.fstat(child.fd)
            assert child.parts == ("child",)
    assert stat.S_IMODE(found.st_mode) == 0o700
    assert (found.st_dev, found.st_ino) == (
        os.stat(project / ".benchhand" / "staging" / "child").st_dev,
        os.stat(project / ".benchhand" / "staging" / "child").st_ino,
    )


def test_a_private_child_is_made_only_below_the_staging_root(
    anchor: ProjectAnchor, project: Path, tmp_path: Path
) -> None:
    """The assembly child's cleanup runs only in this user's 0700 staging root (FR-063): in another root, even at a
    name its access allows, `commits/DR-007` in the flow root, it is refused and nothing is made."""
    with _root(anchor, RootName.flow) as flow:
        assert flow.make_folders("commits") is None
        with _folder(flow, "commits") as held:
            _refused(held.make_private_child("DR-007"), tmp_path, ".benchhand/flow/commits/DR-007")
    assert os.listdir(project / ".benchhand" / "flow" / "commits") == []


def _make_assembly_child(anchor: ProjectAnchor) -> object:
    """The assembly child `staging/child`, made by `Folder.make_private_child` and closed again; what that gives."""
    with _root(anchor, RootName.staging) as staging, _folder(staging) as held:
        made = held.make_private_child("child")
        if isinstance(made, Folder):
            made.close()
        return made


@pytest.mark.parametrize("route", _ALL_PRIVATE_ROUTES)
def test_a_failing_fstat_after_a_private_folder_opens_closes_its_descriptor(
    anchor: ProjectAnchor, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, route: str
) -> None:
    """CWE-775 (round 7, medium): the `fstat` of a private folder just opened fails. The descriptor opened, recorded
    at the open, is closed before the error goes on: `fstat` on it afterwards fails with `EBADF`."""
    _parent, name, _shown = _private_route(tmp_path, route)
    real_open, real_fstat = os.open, os.fstat
    opened: list[int] = []

    def recorded_open(path: str, flags: int, mode: int = 0o777, *, dir_fd: int | None = None) -> int:
        fd = real_open(path, flags, mode, dir_fd=dir_fd)
        if path == name:
            opened.append(fd)
        return fd

    def failing_fstat(fd: int) -> os.stat_result:
        if fd in opened:
            raise OSError(errno.EIO, "fstat failed")
        return real_fstat(fd)

    monkeypatch.setattr(os, "open", recorded_open)
    monkeypatch.setattr(os, "fstat", failing_fstat)
    try:
        with pytest.raises(OSError) as raised:
            _make_by_route(anchor, tmp_path, route)
    finally:
        monkeypatch.undo()
    assert raised.value.errno == errno.EIO
    assert len(opened) == 1
    _closed(opened[0])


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


def test_a_git_folder_is_a_read_only_root(anchor: ProjectAnchor, project: Path, tmp_path: Path) -> None:
    (project / ".git" / "refs").mkdir(parents=True)
    (project / ".git" / "HEAD").write_bytes(b"ref: refs/heads/main\n")
    entry = anchor.git_entry()
    assert isinstance(entry, SafeRoot)
    with entry:
        fd = entry.open_file("HEAD")
        assert isinstance(fd, int) and _read(fd) == b"ref: refs/heads/main\n"
        _refused(entry.replace("HEAD", b"x"), tmp_path, ".git/HEAD")
        _refused(entry.make_folders("refs/x"), tmp_path, ".git/refs")


def test_a_git_file_is_opened_for_reading(anchor: ProjectAnchor, project: Path) -> None:
    (project / ".git").write_bytes(b"gitdir: /somewhere\n")
    entry = anchor.git_entry()
    assert isinstance(entry, GitFile)
    assert _read(entry.fd) == b"gitdir: /somewhere\n"


@pytest.mark.parametrize("target", ["folder", "file"])
def test_a_linked_git_entry_is_refused(
    anchor: ProjectAnchor, project: Path, outside: Path, tmp_path: Path, target: str
) -> None:
    (project / ".git").symlink_to(outside if target == "folder" else outside / "f")
    _refused(anchor.git_entry(), tmp_path, ".git")


def test_a_gitdir_target_walks_the_same_way(outside: Path, tmp_path: Path) -> None:
    """The target is opened by its own path; below it no link is followed, and nothing is written."""
    target = tmp_path / "common" / "worktrees" / "one"
    target.mkdir(parents=True)
    (target / "HEAD").write_bytes(b"ref: refs/heads/one\n")
    (target / "commondir").symlink_to(outside / "f")
    root = open_git_target(target)
    assert isinstance(root, SafeRoot)
    with root:
        fd = root.open_file("HEAD")
        assert isinstance(fd, int) and _read(fd) == b"ref: refs/heads/one\n"
        _refused(root.open_file("commondir"), tmp_path)  # outside the project: no path is named
        _refused(root.replace("HEAD", b"x"), tmp_path)
    _unchanged(outside)


def test_a_state_anchor_makes_its_folders_private_under_a_narrow_umask(
    tmp_path: Path,
) -> None:
    state_dir = tmp_path / "state" / "benchhand"
    previous = os.umask(0o077)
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


def test_a_project_root_gives_its_folder_names_below_the_project(anchor: ProjectAnchor) -> None:
    with _root(anchor, RootName.staging) as root:
        assert root.parts == (".benchhand", "staging")
        assert isinstance(root.parts, tuple)


def test_a_root_outside_the_project_gives_its_names_below_its_own_anchor(tmp_path: Path) -> None:
    """A state subfolder's parts start below the state folder, which is not the project."""
    state = StateAnchor.open(tmp_path / "state")
    assert isinstance(state, StateAnchor)
    with state:
        root = state.subfolder("0" * 32)
        assert isinstance(root, SafeRoot)
        with root:
            assert root.parts == ("0" * 32,)


# Modes only through descriptors, and never the umask (FR-065; lead rulings 2026-12-04 and B, round 8, bhn-fn9s).

_BY_NAME = frozenset({"chmod", "lchmod", "chown", "lchown", "copymode", "copystat"})
_NEVER = _BY_NAME | {"umask"}  # reached in any form, called or not, is a finding
_GUARDED = _NEVER | {"utime"}  # a literal `getattr` of one is a finding too


@dataclass
class _Bindings:
    """What the names of one module are bound to: `functions` maps a local name to the guarded function it holds,
    by `from os import chmod as x` or `x = os.chmod`, and `getattrs` holds each local name of the builtin `getattr`,
    by `from builtins import getattr as g`, `g = getattr`, `g: T = getattr` or `g = builtins.getattr`, chained
    assignments included."""

    functions: dict[str, str]
    getattrs: set[str]


def _bindings(tree: ast.AST) -> _Bindings:
    bound = _Bindings({}, {"getattr"})
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            for alias in node.names:
                _bind(bound, alias.asname or alias.name, alias.name)
    assigned = _assigned(tree)
    for _ in assigned:  # each pass resolves one more link of a chain `h = g`, `g = getattr`
        for name, value in assigned:
            source = _reached(value, bound)
            if source is not None:
                _bind(bound, name, source)
    return bound


def _assigned(tree: ast.AST) -> list[tuple[str, ast.expr]]:
    """Each local name bound by `name = value` or, annotated, by `name: T = value` (round 8, low), with its value."""
    pairs: list[tuple[str, ast.expr]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target, value = node.targets[0], node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            target, value = node.target, node.value
        else:
            continue
        if isinstance(target, ast.Name):
            pairs.append((target.id, value))
    return pairs


def _bind(bound: _Bindings, name: str, source: str) -> None:
    if source == "getattr":
        bound.getattrs.add(name)
    elif source in _GUARDED or source == "touch":
        bound.functions[name] = source


def _reached(node: ast.AST, bound: _Bindings) -> str | None:
    """The function a name or an attribute reaches, by its last name or through what a local name is bound to."""
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Name):
        return "getattr" if node.id in bound.getattrs else bound.functions.get(node.id, node.id)
    return None


def _is_getattr(call: ast.Call, bound: _Bindings) -> bool:
    """Whether a call is the builtin `getattr(obj, name)`: by a name bound to it, or as any attribute of that name,
    `builtins.getattr(obj, name)` or `b.getattr(obj, name)`."""
    return _reached(call.func, bound) == "getattr" and len(call.args) >= 2


def _literal(call: ast.Call) -> str | None:
    name = call.args[1]
    return name.value if isinstance(name, ast.Constant) and isinstance(name.value, str) else None


def _called(call: ast.Call, bound: _Bindings) -> str | None:
    """The function a call reaches: by attribute, by a name or what it is bound to, or through the call form
    `getattr(obj, "<name>")(...)`, whose name is the literal."""
    func = call.func
    if isinstance(func, ast.Call) and _is_getattr(func, bound):
        return _literal(func)
    return _reached(func, bound)


def _on_a_descriptor(call: ast.Call) -> bool:
    """Whether a call's first argument is a held descriptor by its name, `fd`, `<x>_fd` or `<x>.fd`."""
    first = call.args[0] if call.args else None
    if isinstance(first, ast.Name):
        name = first.id
    elif isinstance(first, ast.Attribute):
        name = first.attr
    else:
        return False
    return name == "fd" or name.endswith("_fd")


def _reaches_never(node: ast.AST, bound: _Bindings) -> bool:
    """Whether `node` names a function that is never reached in `storage/`: any attribute of that name, any loaded
    name bound to one, or a `from` import of one."""
    if isinstance(node, ast.Attribute):
        return node.attr in _NEVER
    if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
        return bound.functions.get(node.id, node.id) in _NEVER
    if isinstance(node, ast.ImportFrom):
        return any(alias.name in _NEVER for alias in node.names)
    return False


def _flagged_call(call: ast.Call, bound: _Bindings) -> bool:
    """A literal `getattr` of a guarded name, `touch` with a mode, or `utime` on anything but a descriptor."""
    if _is_getattr(call, bound) and _literal(call) in _GUARDED:
        return True
    called = _called(call, bound)
    if called == "touch":
        return bool(call.args) or any(word.arg == "mode" for word in call.keywords)
    return called == "utime" and not _on_a_descriptor(call)


def _by_name_calls(source: str) -> list[int]:
    """The lines in `source` that change a mode, an owner or a time by name, or touch the umask: `chmod`, `lchmod`,
    `chown`, `lchown`, `copymode`, `copystat` and `umask` reached in any form, under an import or assignment alias
    too, `touch` with a mode, `utime` on anything but a descriptor, and a literal `getattr(obj, "<name>")` of any of
    them through any name of `getattr`, its call form `getattr(obj, "<name>")(...)` included."""
    tree = ast.parse(source)
    bound = _bindings(tree)
    lines = {
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, (ast.expr, ast.stmt))
        and (_reaches_never(node, bound) or (isinstance(node, ast.Call) and _flagged_call(node, bound)))
    }
    return sorted(lines)


_BY_NAME_CASES = [
    ("os.chmod(name, mode, dir_fd=parent)", True),
    ("Path(p).chmod(0o700)", True),
    ("chmod(p, 0o700)", True),
    ("os.lchown(p, 1, 1)", True),
    ("shutil.copystat(a, b)", True),
    ("shutil.copymode(a, b)", True),
    ("p.touch(mode=0o600)", True),
    ("os.utime(path)", True),
    ("os.fchmod(fd, 0o700)", False),
    ("os.fchown(fd, 1, 1)", False),
    ("os.utime(fd)", False),
    ("os.utime(self.fd)", False),
    ("p.touch()", False),
    ("from os import chmod as x\nx(p, 0o700)", True),
    ("from os import utime as u\nu(p)", True),
    ("from os import utime as u\nu(fd)", False),
    ("from shutil import copystat as c\nc(a, b)", True),
    ("import os.path as p\np.join(a, b)", False),
    ("from os import path as p\np.join(a, b)", False),
    ("getattr(os, 'chmod')", True),
    ("getattr(os, 'utime')(p)", True),
    ("getattr(os, 'name')", False),
    ("builtins.getattr(os, 'chmod')", True),
    ("builtins.getattr(os, 'lchown')(p, 1, 1)", True),
    ("builtins.getattr(shutil, 'copystat')", True),
    ("builtins.getattr(os, 'name')", False),
    ("getattr(p, 'touch')(mode=0o600)", True),
    ("getattr(p, 'touch')(0o600)", True),
    ("builtins.getattr(p, 'touch')(mode=0o600)", True),
    ("getattr(p, 'touch')()", False),
    ("getattr(os, 'fchmod')(fd, 0o700)", False),
    ("getattr(os, 'utime')(fd)", True),  # the literal `getattr` of a guarded name is itself the reach
    # round 7, medium: `getattr` by a from-import, an alias or an assignment (bhn-fn9s, round 8)
    ("from builtins import getattr\ngetattr(os, 'chmod')(p, 0o700)", True),
    ("from builtins import getattr as g\ng(os, 'chmod')(p, 0o700)", True),
    ("from builtins import getattr as g\ng(os, 'lchown')", True),
    ("from builtins import getattr as g\ng(p, 'touch')(mode=0o600)", True),
    ("from builtins import getattr as g\ng(os, 'name')", False),
    ("import builtins as b\nb.getattr(os, 'chmod')", True),
    ("g = getattr\ng(os, 'chmod')", True),
    ("import builtins\ng = builtins.getattr\ng(os, 'copystat')", True),
    ("from builtins import getattr as g\nh = g\nk = h\nk(os, 'chmod')", True),
    ("c = os.chmod\nc(p, 0o700)", True),
    ("u = os.utime\nu(p)", True),
    ("u = os.utime\nu(fd)", False),
    # round 8, low: an annotated alias of `getattr` (bhn-fn9s, round 9)
    ("from typing import Any, Callable\ng: Callable[..., Any] = getattr\ng(p, 'chmod')", True),
    ("import builtins\ng: object = builtins.getattr\ng(os, 'lchown')(p, 1, 1)", True),
    ("g: object = getattr\nh: object = g\nh(p, 'touch')(mode=0o600)", True),
    ("c: object = os.chmod\nc(p, 0o700)", True),
    ("g: object = getattr\ng(os, 'name')", False),
    ("g: object\ng(os, 'chmod')", False),
    # lead ruling B: storage never reads or changes the umask, in any form
    ("os.umask(0o077)", True),
    ("previous = os.umask(0)\nos.umask(previous)", True),
    ("from os import umask\numask(0)", True),
    ("from os import umask as u\nu(0o022)", True),
    ("mask = os.umask", True),
    ("getattr(os, 'umask')(0)", True),
    ("from builtins import getattr as g\ng(os, 'umask')(0)", True),
]


@pytest.mark.parametrize(("source", "flagged"), _BY_NAME_CASES)
def test_the_by_name_check_finds_each_by_name_call(source: str, flagged: bool) -> None:
    assert bool(_by_name_calls(source)) is flagged


def _scan(package: Path) -> list[str]:
    """Each `file:line` in the Python files under `package` that `_by_name_calls` flags."""
    return [
        f"{file.relative_to(package)}:{line}"
        for file in sorted(package.rglob("*.py"))
        for line in _by_name_calls(file.read_text(encoding="utf-8"))
    ]


@pytest.mark.parametrize(
    "planted",
    [
        "import os\n\n\ndef f() -> None:\n    os.umask(0o077)\n",
        "import os\nfrom builtins import getattr as g\n\n\ndef f() -> None:\n    g(os, 'chmod')('p', 0o700)\n",
        "import os\nfrom collections.abc import Callable\nfrom typing import Any\n\ng: Callable[..., Any] = getattr\n\n\n"
        "def f() -> None:\n    g(os, 'chmod')('p', 0o700)\n",
    ],
    ids=["umask", "getattr-alias", "annotated-getattr-alias"],
)
def test_the_storage_scan_finds_a_planted_call(tmp_path: Path, planted: str) -> None:
    """The scan the next test runs on `storage/` finds a planted `os.umask` call and a `getattr` alias's reach."""
    (tmp_path / "clean.py").write_text("import os\n\n\ndef f(fd: int) -> None:\n    os.fchmod(fd, 0o700)\n")
    (tmp_path / "planted.py").write_text(planted)
    assert [found.split(":")[0] for found in _scan(tmp_path)] == ["planted.py"]


def test_no_storage_module_changes_a_mode_an_owner_or_a_time_by_name_or_touches_the_umask() -> None:
    """A by-name `chmod` follows a link swapped in at the name (CWE-59), and a umask read sets it, process-wide
    (round 7, high): nowhere in `storage/` may either run, only `fchmod`, `fchown` and `utime` on a held descriptor."""
    package = Path(storage_paths.__file__).parent
    assert Path(storage_paths.__file__) in sorted(package.rglob("*.py"))
    assert _scan(package) == []
