# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The storage setup entry point against real git and real files: it records the current branch as
`storage.main_line` once, restores the managed files, and refuses a project whose `design/` leads out (spec 003,
FR-063, FR-066; plan-review C5; analyze check S1)."""

from __future__ import annotations

import json
import os
import subprocess
from importlib.resources import files
from pathlib import Path
from typing import Any

import pytest
import yaml
from benchhand_contracts import validate
from benchhand_contracts.models.record.product_schema import SealedBinaries
from benchhand_core.storage import ProjectLayout
from benchhand_core.storage.ignores import (
    GITATTRIBUTES,
    GITIGNORE,
    IGNORES_RESTORED,
    PATH_REFUSED,
    render_gitattributes,
    render_gitignore,
)
from benchhand_core.storage.setup import SetupRefused, SetupResult, setup

_PRODUCT_SCHEMA = "https://benchhand.github.io/benchhand/contracts/record/product.schema.json"
_IDENTITY = ("-c", "user.name=Test", "-c", "user.email=test@example.invalid", "-c", "commit.gpgsign=false")


@pytest.fixture(autouse=True)
def _plain_git_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Git reads its repository from the environment first; a developer's own settings must not leak in."""
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE"):
        monkeypatch.delenv(name, raising=False)


def _git(folder: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(folder), *_IDENTITY, *args], capture_output=True, check=True)


def _example_product(storage: dict[str, Any] | None) -> dict[str, Any]:
    """The contract's first valid product example, with `storage` as given (none when `storage` is None)."""
    text = (files("benchhand_contracts") / "examples/record/product.examples.json").read_text()
    product: dict[str, Any] = json.loads(text)["cases"][0]["valid"][0]
    product.pop("storage", None)
    if storage is not None:
        product["storage"] = storage
    return product


def _project(folder: Path, *, storage: dict[str, Any] | None = None, branch: str | None = None) -> Path:
    """A project at `folder` with a valid `design/product.yaml`, in a new repository on `branch` when given."""
    (folder / "design").mkdir(parents=True)
    (folder / "design/product.yaml").write_text(yaml.safe_dump(_example_product(storage), sort_keys=False))
    if branch is not None:
        _git(folder, "init", "-q", "-b", branch)
        _git(folder, "commit", "-q", "--allow-empty", "-m", "first")
    return folder


def _stored(folder: Path) -> dict[str, Any]:
    stored: dict[str, Any] = yaml.safe_load((folder / "design/product.yaml").read_text())
    return stored


def _bytes_of(folder: Path) -> dict[str, bytes]:
    """Every file of the project outside `.git`, by relative path."""
    return {
        str(path.relative_to(folder)): path.read_bytes()
        for path in sorted(folder.rglob("*"))
        if path.is_file() and ".git" not in path.relative_to(folder).parts
    }


def _result(outcome: SetupResult | SetupRefused) -> SetupResult:
    assert isinstance(outcome, SetupResult), outcome
    return outcome


def _refusal(outcome: SetupResult | SetupRefused) -> SetupRefused:
    assert isinstance(outcome, SetupRefused), outcome
    return outcome


def test_a_fresh_git_project_gets_its_branch_recorded_and_both_managed_files(tmp_path: Path) -> None:
    project = _project(tmp_path / "project", branch="trunk")

    result = _result(setup(ProjectLayout(project)))

    assert result.main_line == "trunk"
    assert result.restored == (GITIGNORE, GITATTRIBUTES)
    assert [(finding.code, finding.path) for finding in result.findings] == [
        (IGNORES_RESTORED, ".benchhand/.gitignore"),
        (IGNORES_RESTORED, ".benchhand/.gitattributes"),
    ]
    assert (project / ".benchhand/.gitignore").read_bytes() == render_gitignore(None)
    assert (project / ".benchhand/.gitattributes").read_bytes() == render_gitattributes(None)
    assert _stored(project)["storage"] == {"main_line": "trunk"}


def test_the_edited_product_record_validates_against_the_product_contract(tmp_path: Path) -> None:
    project = _project(tmp_path / "project", storage={"sealed_binaries": "git"}, branch="trunk")

    setup(ProjectLayout(project))

    stored = _stored(project)
    validate(_PRODUCT_SCHEMA, stored)
    assert stored == _example_product({"sealed_binaries": "git", "main_line": "trunk"})


def test_a_second_call_changes_no_byte(tmp_path: Path) -> None:
    project = _project(tmp_path / "project", branch="trunk")
    setup(ProjectLayout(project))
    first = _bytes_of(project)

    second = _result(setup(ProjectLayout(project)))

    assert _bytes_of(project) == first
    assert second.main_line is None
    assert second.restored == ()
    assert second.findings == ()


def test_a_project_outside_git_records_no_branch_and_still_gets_the_managed_files(tmp_path: Path) -> None:
    project = _project(tmp_path / "project")

    result = _result(setup(ProjectLayout(project)))

    assert result.main_line is None
    assert result.restored == (GITIGNORE, GITATTRIBUTES)
    assert "storage" not in _stored(project)


def test_a_recorded_main_line_is_never_overwritten(tmp_path: Path) -> None:
    project = _project(tmp_path / "project", storage={"main_line": "release"}, branch="trunk")
    before = (project / "design/product.yaml").read_bytes()

    result = _result(setup(ProjectLayout(project)))

    assert result.main_line is None
    assert (project / "design/product.yaml").read_bytes() == before


def test_a_detached_head_records_no_branch(tmp_path: Path) -> None:
    project = _project(tmp_path / "project", branch="trunk")
    _git(project, "checkout", "-q", "--detach")

    result = _result(setup(ProjectLayout(project)))

    assert result.main_line is None
    assert "storage" not in _stored(project)


def test_the_managed_files_follow_the_recorded_storage_choice(tmp_path: Path) -> None:
    project = _project(tmp_path / "project", storage={"sealed_binaries": "lfs"})

    setup(ProjectLayout(project))

    assert (project / ".benchhand/.gitignore").read_bytes() == render_gitignore(SealedBinaries.lfs)
    assert (project / ".benchhand/.gitattributes").read_bytes() == render_gitattributes(SealedBinaries.lfs)


def test_an_edited_managed_file_is_restored_and_reported(tmp_path: Path) -> None:
    project = _project(tmp_path / "project", storage={"main_line": "trunk"})
    setup(ProjectLayout(project))
    (project / ".benchhand/.gitignore").write_text("# edited\n")

    result = _result(setup(ProjectLayout(project)))

    assert result.restored == (GITIGNORE,)
    assert (project / ".benchhand/.gitignore").read_bytes() == render_gitignore(None)


def test_with_design_replaced_by_a_link_setup_refuses_and_writes_no_product_outside_the_project(
    tmp_path: Path,
) -> None:
    elsewhere = _project(tmp_path / "elsewhere", branch="trunk")
    outside_before = _bytes_of(elsewhere)
    project = tmp_path / "project"
    project.mkdir()
    _git(project, "init", "-q", "-b", "trunk")
    os.symlink(elsewhere / "design", project / "design")

    refusal = _refusal(setup(ProjectLayout(project)))

    assert [(finding.code, finding.path) for finding in refusal.findings] == [
        (PATH_REFUSED, "design/product.yaml")
    ]
    assert _bytes_of(elsewhere) == outside_before
    assert not (project / ".benchhand").exists()


def test_with_the_machine_folder_replaced_by_a_link_setup_refuses_and_writes_nothing_outside(
    tmp_path: Path,
) -> None:
    project = _project(tmp_path / "project", branch="trunk")
    outside = tmp_path / "outside"
    outside.mkdir()
    os.symlink(outside, project / ".benchhand")
    product_before = (project / "design/product.yaml").read_bytes()

    refusal = _refusal(setup(ProjectLayout(project)))

    assert [finding.code for finding in refusal.findings] == [PATH_REFUSED]
    assert list(outside.iterdir()) == []
    assert (project / "design/product.yaml").read_bytes() == product_before


def test_a_project_with_no_product_record_is_refused_and_writes_nothing(tmp_path: Path) -> None:
    project = tmp_path / "project"
    project.mkdir()

    refusal = _refusal(setup(ProjectLayout(project)))

    assert [(finding.code, finding.path) for finding in refusal.findings] == [
        ("record.missing", "design/product.yaml")
    ]
    assert not (project / ".benchhand/.gitignore").exists()
    assert not (project / ".benchhand/.gitattributes").exists()


def test_a_branch_the_product_contract_refuses_is_refused_before_any_managed_file_is_written(
    tmp_path: Path,
) -> None:
    project = _project(tmp_path / "project", branch="trunk")
    _git(project, "symbolic-ref", "HEAD", "refs/heads/-odd")
    product_before = (project / "design/product.yaml").read_bytes()

    refusal = _refusal(setup(ProjectLayout(project)))

    assert [finding.code for finding in refusal.findings] == ["record.schema"]
    assert (project / "design/product.yaml").read_bytes() == product_before
    assert not (project / ".benchhand/.gitignore").exists()


def test_a_git_that_cannot_run_refuses_setup_and_is_not_taken_for_no_repository(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = _project(tmp_path / "project", branch="trunk")
    product_before = (project / "design/product.yaml").read_bytes()
    monkeypatch.setenv("PATH", str(tmp_path / "no-bin"))

    refusal = _refusal(setup(ProjectLayout(project)))

    assert [finding.code for finding in refusal.findings] == ["version.git_unavailable"]
    assert (project / "design/product.yaml").read_bytes() == product_before
    assert not (project / ".benchhand/.gitignore").exists()
