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
import resource
import stat
from collections.abc import Iterator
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
]


def _private_route(tmp_path: Path, route: str) -> tuple[Path, str, str | None]:
    """The folder a route makes its private folder in, made here empty, the folder's name, and the path a refusal
    names: a state folder lies outside the project, so its refusal names none."""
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
    state folder `state/benchhand` by `StateAnchor.open`, or a project's subfolder in `state/`; what that gives."""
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


_REFUSED_UMASK = (
    "A storage path can't be made a private folder, as the process umask removes the owner's access to it; "
    "use a umask of 077 or less restrictive, so it wasn't used."
)


@pytest.mark.parametrize("umask", [0o700, 0o177, 0o777, 0o277], ids=["700", "177", "777", "277"])
@pytest.mark.parametrize("route", _ALL_PRIVATE_ROUTES)
def test_a_umask_that_removes_an_owner_bit_is_refused_before_anything_is_made(
    anchor: ProjectAnchor, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, umask: int, route: str
) -> None:
    """FR-065 (lead ruling 2026-12-05, round 7): the staging, logs/ and state routes read the umask before their
    `mkdir` and refuse one that removes any of the owner's bits with the fixed finding that names the fix. No
    `mkdir` runs, so the parent's listing is unchanged and there is nothing to remove; the umask is left as it was
    set, and a retry once it is restored makes the folder exactly 0700."""
    parent, name, shown = _private_route(tmp_path, route)
    calls: list[str] = []
    real_mkdir = os.mkdir

    def recorded_mkdir(path: str, mode: int = 0o777, *, dir_fd: int | None = None) -> None:
        calls.append(str(path))
        real_mkdir(path, mode, dir_fd=dir_fd)

    monkeypatch.setattr(os, "mkdir", recorded_mkdir)
    monkeypatch.setattr(os, "chmod", lambda *args, **kwargs: calls.append("chmod"))
    previous = os.umask(umask)
    try:
        made = _make_by_route(anchor, tmp_path, route)
    finally:
        left = os.umask(previous)
        monkeypatch.undo()
    assert _refused(made, tmp_path, shown).finding.message == _REFUSED_UMASK
    assert calls == []
    assert left == umask
    assert os.listdir(parent) == []
    retried = _make_by_route(anchor, tmp_path, route)
    assert not isinstance(retried, PathRefusal), retried
    assert stat.S_IMODE((parent / name).stat().st_mode) == 0o700


@pytest.mark.parametrize("umask", [0o077, 0o022, 0o000], ids=["077", "022", "000"])
@pytest.mark.parametrize("route", _ALL_PRIVATE_ROUTES)
def test_a_umask_that_keeps_the_owner_bits_makes_each_private_folder_exactly_0700(
    anchor: ProjectAnchor, tmp_path: Path, umask: int, route: str
) -> None:
    parent, name, _shown = _private_route(tmp_path, route)
    previous = os.umask(umask)
    try:
        made = _make_by_route(anchor, tmp_path, route)
    finally:
        left = os.umask(previous)
    assert not isinstance(made, PathRefusal), made
    assert left == umask
    assert os.listdir(parent) == [name]
    assert stat.S_IMODE((parent / name).stat().st_mode) == 0o700


def test_the_umask_is_read_fresh_on_each_call_not_once_at_import(
    anchor: ProjectAnchor, tmp_path: Path
) -> None:
    """A umask changed after `storage.paths` was imported is seen: one route passes under 077, and the next, once the
    umask is 177, is refused."""
    (tmp_path / "project" / ".benchhand").mkdir()
    previous = os.umask(0o077)
    try:
        first = _make_private(anchor, "logs", "logs")
        os.umask(0o177)
        second = _make_private(anchor, "staging", "staging")
    finally:
        os.umask(previous)
    assert not isinstance(first, PathRefusal), first
    assert _refused(second, tmp_path, ".benchhand/staging").finding.message == _REFUSED_UMASK
    assert sorted(os.listdir(tmp_path / "project" / ".benchhand")) == ["logs"]


@pytest.mark.parametrize("name", ["logs", "staging"])
def test_a_root_refused_for_its_umask_makes_not_even_the_machine_folder(
    anchor: ProjectAnchor, project: Path, tmp_path: Path, name: str
) -> None:
    """The umask is checked before the walk makes `.benchhand/`, the first folder on the way to the private one."""
    previous = os.umask(0o700)
    try:
        made = _make_private(anchor, name, name)
    finally:
        os.umask(previous)
    _refused(made, tmp_path, f".benchhand/{name}")
    assert os.listdir(project) == []


@pytest.mark.skipif(os.geteuid() == 0, reason="root opens a 0000 folder")
@pytest.mark.parametrize("route", _ALL_PRIVATE_ROUTES)
def test_a_folder_swapped_in_before_the_first_stat_is_never_removed(
    anchor: ProjectAnchor, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, route: str
) -> None:
    """CWE-367 (round 6, high): right after the `mkdir`, before the no-follow `stat` that takes the new folder's
    identity, the folder made is renamed aside and another empty folder of this user's, mode 0000, put at its name.
    It is refused as one this process can't open and left, and so is the folder made: these routes run no `rmdir`."""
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
        assert "a private folder this process can't open" in refused.finding.message
        assert "EACCES" in refused.finding.message
        assert removed == []
        assert sorted(os.listdir(parent)) == sorted([name, f"{name}.old"])
    finally:
        (parent / name).chmod(0o700)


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
    assert "was moved or replaced while it was held" in refused.finding.message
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


def _staging_held(anchor: ProjectAnchor, project: Path) -> tuple[SafeRoot, Folder, Path]:
    staging = _root(anchor, RootName.staging)
    return staging, _folder(staging), project / ".benchhand" / "staging"


@pytest.mark.skipif(os.geteuid() == 0, reason="root opens a 0000 folder")
@pytest.mark.parametrize("umask", [0o700, 0o277], ids=["700-unopenable", "277-not-0700"])
def test_a_umask_changed_after_the_check_leaves_no_assembly_folder(
    anchor: ProjectAnchor, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, umask: int
) -> None:
    """Another thread sets the umask after the check (`_umask` reads 022): the folder made is not 0700, so it is
    refused, and the empty folder, the one made by device and inode, is removed from this user's 0700 staging root."""
    staging, held, folder = _staging_held(anchor, project)
    monkeypatch.setattr(storage_paths, "_umask", lambda: 0o022)
    previous = os.umask(umask)
    try:
        made = held.make_private_child("child")
    finally:
        os.umask(previous)
        held.close()
        staging.close()
    refused = _refused(made, tmp_path, ".benchhand/staging/child")
    assert "umask of 077 or less restrictive" in refused.finding.message
    assert "left" not in refused.finding.message
    assert os.listdir(folder) == []


@pytest.mark.skipif(os.geteuid() == 0, reason="root opens a 0000 folder")
def test_an_assembly_folder_swapped_before_its_cleanup_is_left(
    anchor: ProjectAnchor, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """After a umask change past the check, the folder made is swapped for another empty one of this user's before
    the open: the identity differs, so it isn't removed, and the finding says the folder was left."""
    staging, held, folder = _staging_held(anchor, project)
    real_open = os.open

    def swap_then_open(path: str, flags: int, mode: int = 0o777, *, dir_fd: int | None = None) -> int:
        if path == "child":
            (folder / "child").rename(folder / "child.old")
            (folder / "child").mkdir(mode=0o000)
        return real_open(path, flags, mode, dir_fd=dir_fd)

    monkeypatch.setattr(storage_paths, "_umask", lambda: 0o022)
    monkeypatch.setattr(os, "open", swap_then_open)
    previous = os.umask(0o700)
    try:
        made = held.make_private_child("child")
    finally:
        os.umask(previous)
        monkeypatch.undo()
        held.close()
        staging.close()
    try:
        refused = _refused(made, tmp_path, ".benchhand/staging/child")
        assert "was left in place" in refused.finding.message and "(EACCES)" in refused.finding.message
        assert sorted(os.listdir(folder)) == ["child", "child.old"]
    finally:
        (folder / "child").chmod(0o700)


@pytest.mark.skipif(os.geteuid() == 0, reason="root opens a 0000 folder")
def test_an_assembly_folder_in_a_staging_folder_that_is_not_0700_is_left(
    anchor: ProjectAnchor, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The cleanup removes a folder only from a parent that is this user's and exactly 0700: in a staging folder of
    0750 the folder made is left, and the finding says so."""
    staging, held, folder = _staging_held(anchor, project)
    folder.chmod(0o750)
    monkeypatch.setattr(storage_paths, "_umask", lambda: 0o022)
    previous = os.umask(0o700)
    try:
        made = held.make_private_child("child")
    finally:
        os.umask(previous)
        held.close()
        staging.close()
    try:
        refused = _refused(made, tmp_path, ".benchhand/staging/child")
        assert "was left in place" in refused.finding.message and "(EACCES)" in refused.finding.message
        assert os.listdir(folder) == ["child"]
    finally:
        (folder / "child").chmod(0o700)


def _open_descriptors() -> int:
    """How many descriptors this process holds: each number below the soft limit that `fstat` accepts, with no
    `/proc`."""
    limit = min(resource.getrlimit(resource.RLIMIT_NOFILE)[0], 4096)
    held = 0
    for fd in range(limit):
        try:
            os.fstat(fd)
        except OSError:
            continue
        held += 1
    return held


def _make_assembly_child(anchor: ProjectAnchor, project: Path) -> object:
    with _root(anchor, RootName.staging) as staging, _folder(staging) as held:
        made = held.make_private_child("child")
        if isinstance(made, Folder):
            made.close()
        return made


@pytest.mark.parametrize("route", [*_ALL_PRIVATE_ROUTES, "assembly"])
def test_a_failing_fstat_after_a_private_folder_opens_closes_its_descriptor(
    anchor: ProjectAnchor, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, route: str
) -> None:
    """CWE-775 (round 6, medium): the `fstat` of a private folder just opened fails; its descriptor is closed
    before the error goes on, so the count of open descriptors doesn't grow."""
    if route == "assembly":
        _root(anchor, RootName.staging).close()
        name = "child"
    else:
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

    before = _open_descriptors()
    monkeypatch.setattr(os, "open", recorded_open)
    monkeypatch.setattr(os, "fstat", failing_fstat)
    try:
        with pytest.raises(OSError) as raised:
            if route == "assembly":
                _make_assembly_child(anchor, project)
            else:
                _make_by_route(anchor, tmp_path, route)
    finally:
        monkeypatch.undo()
    assert raised.value.errno == errno.EIO
    assert len(opened) == 1
    assert _open_descriptors() == before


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


def test_a_state_anchor_makes_its_folders_private_under_a_umask_that_keeps_the_owner_bits(
    tmp_path: Path,
) -> None:
    state_dir = tmp_path / "state" / "benchhand"
    previous = os.umask(0o077)  # a umask that strips an owner's bit is refused before anything is made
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


# Modes only through descriptors (FR-065; lead ruling 2026-12-04, bhn-fn9s).

_BY_NAME = frozenset({"chmod", "lchmod", "chown", "lchown", "copymode", "copystat"})
_GUARDED = _BY_NAME | {"utime"}


def _aliases(tree: ast.AST) -> dict[str, str]:
    """Each guarded function imported under another name, `from os import chmod as x`: `x` maps to `chmod`. A
    module alias, `import os.path as p`, renames no function, so it adds nothing."""
    return {
        alias.asname: alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
        for alias in node.names
        if alias.asname and alias.name in _GUARDED
    }


def _called(call: ast.Call, aliases: dict[str, str]) -> str | None:
    """The guarded name a call reaches: by attribute, by its name or an import alias of it, or through the call form
    `getattr(obj, "<name>")(...)`, whose name is the literal."""
    func = call.func
    if isinstance(func, ast.Call) and _is_getattr(func):
        name = func.args[1]
        return name.value if isinstance(name, ast.Constant) and isinstance(name.value, str) else None
    if isinstance(func, ast.Attribute):
        return func.attr
    if isinstance(func, ast.Name):
        return aliases.get(func.id, func.id)
    return None


def _is_getattr(call: ast.Call) -> bool:
    """Whether a call is `getattr(obj, name)`, by its bare name or by any attribute of that name, as
    `builtins.getattr(obj, name)`."""
    func = call.func
    named = func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else None
    return named == "getattr" and len(call.args) >= 2


def _got_by_name(call: ast.Call) -> bool:
    """Whether a call is `getattr(obj, "<guarded name>")` or `builtins.getattr(...)` with a literal name."""
    if not _is_getattr(call):
        return False
    name = call.args[1]
    return isinstance(name, ast.Constant) and name.value in _GUARDED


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


def _by_name_calls(source: str) -> list[int]:
    """The lines of each call in `source` that changes a mode, an owner or a time by name: `chmod`, `lchmod`,
    `chown`, `lchown`, `copymode` and `copystat` in any form, under an import alias too, `touch` with a mode,
    `utime` on anything but a descriptor, a literal `getattr(obj, "chmod")` or `builtins.getattr(obj, "chmod")` of
    any of them, and the call form `getattr(obj, "<name>")(...)` of each, `touch` with a mode included."""
    lines: list[int] = []
    tree = ast.parse(source)
    aliases = _aliases(tree)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        called = _called(node, aliases)
        touched = called == "touch" and (node.args or any(word.arg == "mode" for word in node.keywords))
        if called in _BY_NAME or touched or _got_by_name(node):
            lines.append(node.lineno)
        elif called == "utime" and not _on_a_descriptor(node):
            lines.append(node.lineno)
    return lines


@pytest.mark.parametrize(
    ("source", "flagged"),
    [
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
    ],
)
def test_the_by_name_check_finds_each_by_name_call(source: str, flagged: bool) -> None:
    assert bool(_by_name_calls(source)) is flagged


def test_no_storage_module_changes_a_mode_an_owner_or_a_time_by_name() -> None:
    """A by-name `chmod` follows a link swapped in at the name (CWE-59): nowhere in `storage/` may one run, only
    `fchmod`, `fchown` and `utime` on a held descriptor."""
    package = Path(storage_paths.__file__).parent
    files = sorted(package.rglob("*.py"))
    assert Path(storage_paths.__file__) in files
    found = [
        f"{file.relative_to(package)}:{line}"
        for file in files
        for line in _by_name_calls(file.read_text(encoding="utf-8"))
    ]
    assert found == []
