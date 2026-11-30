# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""ProjectLayout names every zone path of spec 003's layout, and none outside its zones."""

from __future__ import annotations

import inspect
from collections.abc import Iterator
from pathlib import Path

import pytest
from benchhand_core.storage import BundleKind, ProjectLayout

# One value per parameter name of a ProjectLayout method. A new method with a parameter missing
# here fails `_every_path`, so the zone checks below cover every path the layout can return.
_SAMPLE_ARGUMENTS: dict[str, object] = {
    "rev": "B",
    "job_id": "job-1",
    "pid": 4242,
    "identity": "start-77",
    "unit": "bracket",
    "decision_id": "DR-007",
}


def _members() -> Iterator[tuple[str, object]]:
    for name, member in inspect.getmembers(ProjectLayout):
        if not name.startswith("_") and (isinstance(member, property) or inspect.isfunction(member)):
            yield name, member


def _flatten(value: object) -> Iterator[Path]:
    if value is None:
        return
    if isinstance(value, tuple):
        for item in value:
            yield from _flatten(item)
        return
    assert isinstance(value, Path), value
    yield value


def _calls(layout: ProjectLayout, name: str) -> Iterator[object]:
    method = getattr(layout, name)
    parameters = list(inspect.signature(method).parameters)
    if parameters == ["kind"]:
        for kind in BundleKind:
            yield method(kind)
        return
    missing = [parameter for parameter in parameters if parameter not in _SAMPLE_ARGUMENTS]
    assert not missing, f"ProjectLayout.{name} takes {missing}; add a sample to _SAMPLE_ARGUMENTS"
    yield method(*(_SAMPLE_ARGUMENTS[parameter] for parameter in parameters))


def _every_path(layout: ProjectLayout) -> dict[str, list[Path]]:
    paths: dict[str, list[Path]] = {}
    for name, member in _members():
        if isinstance(member, property):
            paths[name] = list(_flatten(getattr(layout, name)))
        else:
            paths[name] = [path for value in _calls(layout, name) for path in _flatten(value)]
    return paths


@pytest.fixture(params=[False, True], ids=["current", "legacy"])
def layout(request: pytest.FixtureRequest, tmp_path: Path) -> ProjectLayout:
    return ProjectLayout(tmp_path / "project", legacy_record=request.param)


def test_every_path_lies_in_its_zone(layout: ProjectLayout) -> None:
    """FR-001, FR-003: the record is design/, and every other path is machine data or a release."""
    assert layout.design == layout.root / "design"
    for name, paths in _every_path(layout).items():
        for path in paths:
            if name in {"design", "legacy_root"}:
                continue
            assert path.is_relative_to(layout.machine) or path.is_relative_to(layout.releases), (name, path)
            assert not path.is_relative_to(layout.design), (name, path)


def test_the_layout_matches_spec_003(tmp_path: Path) -> None:
    """The paths of data-model.md, The layout on disk, that this layout names, one row per member."""
    layout = ProjectLayout(tmp_path)
    rows: dict[str, tuple[list[Path], list[str]]] = {
        "design": ([layout.design], ["design"]),
        "releases": ([layout.releases], ["releases"]),
        "release": ([layout.release("B")], ["releases/B"]),
        "legacy_root": (list(_flatten(layout.legacy_root)), []),
        "machine": ([layout.machine], [".benchhand"]),
        "managed_gitignore": ([layout.managed_gitignore], [".benchhand/.gitignore"]),
        "managed_gitattributes": ([layout.managed_gitattributes], [".benchhand/.gitattributes"]),
        "managed_files": (list(layout.managed_files), [".benchhand/.gitignore", ".benchhand/.gitattributes"]),
        "state_database": ([layout.state_database], [".benchhand/state.sqlite"]),
        "sealed_root": ([layout.sealed_root], [".benchhand/sealed"]),
        "sealed": (
            [layout.sealed(kind) for kind in BundleKind],
            [f".benchhand/sealed/{kind}" for kind in BundleKind.__members__],
        ),
        "objects": ([layout.objects], [".benchhand/objects"]),
        "object_files": ([layout.object_files], [".benchhand/objects/sha256"]),
        "object_pins": ([layout.object_pins], [".benchhand/objects/pins"]),
        "staging": ([layout.staging], [".benchhand/staging"]),
        "staged_build": ([layout.staged_build("job-1")], [".benchhand/staging/job-1"]),
        "staged_results": ([layout.staged_results("job-1")], [".benchhand/staging/job-1/results"]),
        "taken_results": ([layout.taken_results("job-1")], [".benchhand/staging/job-1/results.taken"]),
        "seal_assembly": (
            [layout.seal_assembly(4242, "start-77")],
            [".benchhand/staging/.seal-4242-start-77"],
        ),
        "work": ([layout.work("bracket")], [".benchhand/work/bracket"]),
        "logs": ([layout.logs], [".benchhand/logs"]),
        "audit_logs": ([layout.audit_logs], [".benchhand/logs/audit"]),
        "job_logs": ([layout.job_logs], [".benchhand/logs/jobs"]),
        "rules": ([layout.rules], [".benchhand/rules"]),
        "flow": ([layout.flow], [".benchhand/flow"]),
        "flow_commit": ([layout.flow_commit("DR-007")], [".benchhand/flow/commits/DR-007"]),
        "flow_lock": ([layout.flow_lock], [".benchhand/flow/.lock"]),
        "jobs": ([layout.jobs], [".benchhand/jobs"]),
        "job_fence": ([layout.job_fence("job-1")], [".benchhand/jobs/job-1.fence"]),
    }
    assert set(rows) == set(_every_path(layout)), "a ProjectLayout member has no row here"
    for name, (paths, expected) in rows.items():
        assert [path.relative_to(tmp_path).as_posix() for path in paths] == expected, name


def test_sealed_has_one_folder_per_bundle_kind(tmp_path: Path) -> None:
    """FR-006: the nine kinds, each its own folder under .benchhand/sealed/."""
    layout = ProjectLayout(tmp_path)
    folders = {layout.sealed(kind) for kind in BundleKind}
    assert {folder.name for folder in folders} == {
        "versions",
        "checks",
        "analysis",
        "motion",
        "drawings",
        "renders",
        "captures",
        "concept",
        "docsets",
    }
    assert {folder.parent for folder in folders} == {layout.machine / "sealed"}


def test_no_hw_path_unless_legacy_record(tmp_path: Path) -> None:
    """FR-002, FR-005: with the flag off nothing names hw/; with it on, only the legacy root does."""
    current = ProjectLayout(tmp_path)
    assert current.legacy_root is None
    assert all("hw" not in path.parts for paths in _every_path(current).values() for path in paths)

    legacy = ProjectLayout(tmp_path, legacy_record=True)
    assert legacy.legacy_root == tmp_path / "hw"
    under_hw = {
        name
        for name, paths in _every_path(legacy).items()
        for path in paths
        if path.is_relative_to(tmp_path / "hw")
    }
    assert under_hw == {"legacy_root"}


def test_no_migrate_backups_path(layout: ProjectLayout) -> None:
    """Owner answer 003-Q4: migrate's apply refuses, so nothing names .benchhand/migrate-backups/."""
    for paths in _every_path(layout).values():
        assert all("migrate-backups" not in path.parts for path in paths)


@pytest.mark.parametrize("owner", ["flow", "jobs"])
def test_storage_paths_stay_out_of_flow_and_jobs(layout: ProjectLayout, owner: str) -> None:
    """FR-063, FR-070: flow/ and jobs/ are other specs' folders; no staging, sealed or objects path is in them."""
    every = _every_path(layout)
    owned = getattr(layout, owner)
    storage = ("staging", "staged_build", "staged_results", "taken_results", "seal_assembly")
    storage += ("sealed_root", "sealed", "objects", "object_files", "object_pins")
    for name in storage:
        assert all(not path.is_relative_to(owned) for path in every[name]), name


@pytest.mark.parametrize("value", ["", ".", "..", "a/b", "../escape", "a\\b", "nul\0"])
def test_a_name_that_is_not_one_component_is_refused(tmp_path: Path, value: str) -> None:
    """A job id, unit, revision or decision id that would leave its zone raises instead of joining."""
    layout = ProjectLayout(tmp_path)
    for method in (layout.staged_build, layout.job_fence, layout.work, layout.release, layout.flow_commit):
        with pytest.raises(ValueError, match="one path component"):
            method(value)


def test_a_seal_assembly_identity_cannot_leave_staging(tmp_path: Path) -> None:
    layout = ProjectLayout(tmp_path)
    with pytest.raises(ValueError, match="one path component"):
        layout.seal_assembly(1, "x/../../escape")
