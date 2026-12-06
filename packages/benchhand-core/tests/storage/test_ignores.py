# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The managed ignore files against real git: `git check-ignore -v` and `git check-attr` on planted paths, the
restore of a hand-edited file, and the refusal of a link (spec 003, FR-015, FR-026 to FR-031, FR-063, FR-070;
research R10; plan-review C2; analyze check S1)."""

from __future__ import annotations

import ast
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

import pytest
from benchhand_contracts.models.common.finding_schema import Severity
from benchhand_contracts.models.record.product_schema import SealedBinaries
from benchhand_core.storage import ProjectLayout
from benchhand_core.storage import git as git_module
from benchhand_core.storage import ignores as ignores_module
from benchhand_core.storage import oracle as oracle_module
from benchhand_core.storage import repository as repository_module
from benchhand_core.storage.git import GitFailure, git_supported, parse_git_version
from benchhand_core.storage.ignores import (
    BINARY_EXTENSIONS,
    GITATTRIBUTES,
    GITIGNORE,
    IGNORES_CONVERTED,
    IGNORES_RESTORED,
    IGNORES_SHADOWED,
    IgnoresRefused,
    IgnoresResult,
    check_tracking,
    remove_created,
    render_gitattributes,
    render_gitignore,
    restore_managed_files,
)
from benchhand_core.storage.index import read_index
from benchhand_core.storage.paths import PATH_REFUSED, PathRefusal, ProjectAnchor

_CHOICES = list(SealedBinaries)
_GIT_ENV = {
    **os.environ,
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_SYSTEM": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
}
_MACHINE = ".benchhand"
_V1 = f"{_MACHINE}/sealed/versions/v1"
_RECORD = f"{_V1}/record"
_IGNORED_ZONES = [
    f"{_MACHINE}/objects/sha256/ab/abcdef",
    f"{_MACHINE}/staging/J1/out.json",
    f"{_MACHINE}/state.sqlite",
    f"{_MACHINE}/state.sqlite-wal",
    f"{_MACHINE}/rules/rule.yaml",
    f"{_MACHINE}/work/scratch.md",
    f"{_MACHINE}/logs/storage.log",
    f"{_MACHINE}/migrate-backups/b1/hw.tar",
    f"{_MACHINE}/flow/commits/DR-001/commit.json",
    f"{_MACHINE}/flow/.lock",
    f"{_MACHINE}/jobs/J1.fence",
]
_TRACKED_TEXT = [
    f"{_MACHINE}/.gitignore",
    f"{_MACHINE}/.gitattributes",
    f"{_V1}/manifest.json",
    f"{_V1}/notes.md",
    f"{_V1}/table.csv",
    f"{_V1}/config.yaml",
]
_RECORD_FILES = [
    f"{_RECORD}/supplier.step",
    f"{_RECORD}/model.py",
    f"{_RECORD}/mesh.stl",
    f"{_RECORD}/no_extension",
    f"{_RECORD}/deep/er/part.FCStd",
]
# FR-032's binary outputs, listed here from the spec text and not from production, so dropping an extension
# from `BINARY_EXTENSIONS` fails the equality test below and the per-extension tests keep their paths.
_FR032_SUFFIXES = ("step", "stl", "3mf", "glb", "png", "pdf", "svg", "FCStd")
_GENERATED = [f"{_V1}/outputs/part.{extension}" for extension in _FR032_SUFFIXES]
_CONVERSIONS = ("text", "eol", "working-tree-encoding", "ident", "filter")
_HOSTILE_PARENT = b"* working-tree-encoding=UTF-16 ident filter=lfs eol=crlf text\n"


def _git(project: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(project), *args], capture_output=True, text=True, env=_GIT_ENV, check=False
    )


def _plant(project: Path, relative: str, data: bytes = b"x\n") -> None:
    path = project / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


@pytest.fixture
def project(tmp_path: Path) -> Iterator[Path]:
    root = tmp_path / "project"
    root.mkdir()
    assert _git(root, "init", "-q").returncode == 0
    # A top-level rule that would drop a supplier STEP or a mesh from a record snapshot (R10).
    (root / ".gitignore").write_bytes(b"*.step\n*.stl\n*.FCStd\n")
    yield root


def _restore(project: Path, choice: SealedBinaries | None) -> IgnoresResult:
    anchor = ProjectAnchor.open(ProjectLayout(project))
    try:
        result = restore_managed_files(anchor, choice)
    finally:
        anchor.close()
    assert isinstance(result, IgnoresResult), result
    return result


def _set_up(project: Path, choice: SealedBinaries | None) -> None:
    _restore(project, choice)
    for relative in [
        *_IGNORED_ZONES,
        *_TRACKED_TEXT[2:],
        *_RECORD_FILES,
        *_GENERATED,
        "design/product.yaml",
        "design/model.step",
        "releases/R1/part.step",
        "releases/R1/part.png",
    ]:
        _plant(project, relative)


def _is_ignored(project: Path, relative: str) -> bool:
    """Whether `git check-ignore -v` names an ignoring rule: a `!` rule is a match that un-ignores."""
    found = _git(project, "check-ignore", "-v", "--no-index", "--", relative)
    assert found.returncode in (0, 1), found.stderr
    if not found.stdout:
        return False
    return not found.stdout.split("\t")[0].split(":", 2)[2].startswith("!")


def _attr(project: Path, relative: str, name: str) -> str:
    found = _git(project, "check-attr", name, "--", relative)
    assert found.returncode == 0, found.stderr
    return found.stdout.strip().split(": ", 2)[2]


# --- the renderer -----------------------------------------------------------------------------------------


@pytest.mark.parametrize("choice", [*_CHOICES, None])
def test_renderer_is_deterministic_and_none_means_ignored(choice: SealedBinaries | None) -> None:
    assert render_gitignore(choice) == render_gitignore(choice)
    assert render_gitattributes(choice) == render_gitattributes(choice)
    if choice is None:
        assert render_gitignore(None) == render_gitignore(SealedBinaries.ignored)
        assert render_gitattributes(None) == render_gitattributes(SealedBinaries.ignored)


@pytest.mark.parametrize("choice", _CHOICES)
def test_gitignore_lines_follow_the_choice(choice: SealedBinaries) -> None:
    lines = render_gitignore(choice).decode().splitlines()
    assert "/*" in lines
    assert "!/.gitignore" in lines and "!/.gitattributes" in lines
    assert lines[-1] == "!/sealed/versions/*/record/**"  # last, so no earlier rule can win over it
    binary_rules = [f"!/sealed/**/*.{extension}" for extension in _FR032_SUFFIXES]
    assert all((rule in lines) is (choice is not SealedBinaries.ignored) for rule in binary_rules)
    assert not any("rules" in line or "flow" in line or "jobs" in line or "design" in line for line in lines)


def test_the_binary_extensions_are_exactly_fr032s() -> None:
    assert set(BINARY_EXTENSIONS) == set(_FR032_SUFFIXES)
    assert len(BINARY_EXTENSIONS) == len(_FR032_SUFFIXES)


@pytest.mark.parametrize("choice", _CHOICES)
def test_gitattributes_lines_follow_the_choice(choice: SealedBinaries) -> None:
    lines = render_gitattributes(choice).decode().splitlines()
    assert "sealed/** linguist-generated -diff -text -eol -working-tree-encoding -ident -filter" in lines
    lfs = [line for line in lines if "filter=lfs" in line]
    assert bool(lfs) is (choice is SealedBinaries.lfs)
    assert len(lfs) == (len(_FR032_SUFFIXES) if choice is SealedBinaries.lfs else 0)
    assert not any("design" in line or "releases" in line for line in lines)


# --- git check-ignore -------------------------------------------------------------------------------------


@pytest.mark.parametrize("choice", _CHOICES)
def test_machine_zones_are_ignored_under_every_choice(project: Path, choice: SealedBinaries) -> None:
    _set_up(project, choice)
    assert [path for path in _IGNORED_ZONES if not _is_ignored(project, path)] == []


@pytest.mark.parametrize("choice", _CHOICES)
def test_sealed_text_and_managed_files_are_not_ignored(project: Path, choice: SealedBinaries) -> None:
    _set_up(project, choice)
    assert [path for path in _TRACKED_TEXT if _is_ignored(project, path)] == []


@pytest.mark.parametrize("choice", _CHOICES)
def test_every_record_file_is_tracked_despite_a_top_level_rule(project: Path, choice: SealedBinaries) -> None:
    _set_up(project, choice)
    # The top-level rule alone would ignore the STEP: the rule that wins is the managed one (R10).
    assert _git(project, "check-ignore", "-q", "--no-index", "--", "elsewhere/supplier.step").returncode == 0
    assert [path for path in _RECORD_FILES if _is_ignored(project, path)] == []


@pytest.mark.parametrize(
    ("choice", "ignored"),
    [(SealedBinaries.ignored, True), (SealedBinaries.lfs, False), (SealedBinaries.git, False)],
)
def test_generated_binaries_follow_the_choice(project: Path, choice: SealedBinaries, ignored: bool) -> None:
    _set_up(project, choice)
    assert {path: _is_ignored(project, path) for path in _GENERATED} == {path: ignored for path in _GENERATED}


@pytest.mark.parametrize("choice", _CHOICES)
def test_nothing_in_design_or_releases_is_ignored_by_a_managed_file(
    project: Path, choice: SealedBinaries
) -> None:
    (project / ".gitignore").unlink()  # only the managed files are left to decide
    _set_up(project, choice)
    paths = ["design/product.yaml", "design/model.step", "releases/R1/part.step", "releases/R1/part.png"]
    assert [path for path in paths if _is_ignored(project, path)] == []
    for path in paths:
        for name in ("text", "diff", "filter", "linguist-generated"):
            assert _attr(project, path, name) == "unspecified"


# --- git check-attr ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("choice", _CHOICES)
def test_sealed_is_unset_for_text_and_diff_and_generated(project: Path, choice: SealedBinaries) -> None:
    _set_up(project, choice)
    for path in [*_TRACKED_TEXT[2:], *_RECORD_FILES, *_GENERATED]:
        assert _attr(project, path, "text") == "unset"
        assert _attr(project, path, "linguist-generated") == "set"
    for path in [*_TRACKED_TEXT[2:], *_RECORD_FILES]:
        assert _attr(project, path, "diff") == "unset"


@pytest.mark.parametrize("choice", _CHOICES)
def test_lfs_routes_only_generated_binaries_under_lfs(project: Path, choice: SealedBinaries) -> None:
    _set_up(project, choice)
    routed = {
        path
        for path in [*_TRACKED_TEXT[2:], *_RECORD_FILES, *_GENERATED]
        if _attr(project, path, "filter") == "lfs"
    }
    assert routed == (set(_GENERATED) if choice is SealedBinaries.lfs else set())
    for path in _RECORD_FILES:  # never under record/, even for a binary extension
        assert _attr(project, path, "filter") != "lfs"
        assert _attr(project, path, "merge") != "lfs"
        assert _attr(project, path, "diff") == "unset"
    for path in _GENERATED:
        assert _attr(project, path, "text") == "unset"


# --- inherited conversions (round-1 finding 1) ---------------------------------------------------------


def _hostile_project(project: Path, choice: SealedBinaries) -> None:
    (project / ".gitattributes").write_bytes(_HOSTILE_PARENT)
    _set_up(project, choice)


@pytest.mark.parametrize("choice", _CHOICES)
def test_no_checkout_conversion_is_inherited_below_sealed(project: Path, choice: SealedBinaries) -> None:
    _hostile_project(project, choice)
    assert _attr(project, "design/product.yaml", "working-tree-encoding") == "UTF-16"  # the parent rule bites
    for path in [*_TRACKED_TEXT[2:], *_RECORD_FILES, *_GENERATED]:
        routed = choice is SealedBinaries.lfs and path in _GENERATED
        for name in _CONVERSIONS:
            wanted = "lfs" if routed and name == "filter" else "unset"
            assert (path, name, _attr(project, path, name)) == (path, name, wanted)


@pytest.mark.parametrize("choice", _CHOICES)
def test_check_attr_all_shows_no_conversion_set(project: Path, choice: SealedBinaries) -> None:
    _hostile_project(project, choice)
    for path in [*_TRACKED_TEXT[2:], *_RECORD_FILES, *_GENERATED]:
        found = _git(project, "check-attr", "-a", "--", path)
        assert found.returncode == 0, found.stderr
        values = dict(line.split(": ", 2)[1:] for line in found.stdout.splitlines())
        assert values.get("working-tree-encoding") == "unset"
        assert values.get("ident") == "unset"


@pytest.mark.parametrize("choice", _CHOICES)
def test_a_sealed_file_survives_a_checkout_byte_for_byte(project: Path, choice: SealedBinaries) -> None:
    (project / ".gitattributes").write_bytes(b"*.json working-tree-encoding=UTF-16 ident\n* eol=crlf\n")
    _restore(project, choice)
    sealed = project / _V1 / "manifest.json"
    data = b'{"id": "$Id$", "lines": "a\\nb"}\n\xe2\x82\xac\n'
    _plant(project, f"{_V1}/manifest.json", data)
    identity = ["-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    assert _git(project, "add", "--", f"{_V1}/manifest.json").returncode == 0
    assert _git(project, *identity, "commit", "-q", "-m", "seal").returncode == 0
    sealed.unlink()
    assert _git(project, "checkout", "--", f"{_V1}/manifest.json").returncode == 0
    assert sealed.read_bytes() == data


# --- what git would do with the record files (FR-071, bhn-mol-9jv.8) ----------------------------------------

_REAL_GIT = parse_git_version(subprocess.run(["git", "version"], capture_output=True, check=True).stdout)


@pytest.fixture(autouse=True)
def _the_line_stands_in_for_its_floor(monkeypatch: pytest.MonkeyPatch) -> None:
    """Under a git on the 2.34 or 2.35 line below its floor (pace builds 2.34.1, not 2.34.2), that binary stands in
    for the floor release of its line, which adds only the safe.directory ownership check (RelNotes 2.34.2,
    2.35.2), so the suite still proves every other behaviour on the oldest line. The floor's own tests put the real
    `git_supported` back; `test_the_real_git_is_refused_exactly_below_the_floor` proves the real binary refused."""
    if _REAL_GIT is None or git_supported(_REAL_GIT) or _REAL_GIT[:2] not in ((2, 34), (2, 35)):
        return
    monkeypatch.setattr(
        ignores_module, "git_supported", lambda version: version == _REAL_GIT or git_supported(version)
    )


def _real_floor(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ignores_module, "git_supported", git_supported)


@pytest.mark.usefixtures("own_home")
def test_the_real_git_is_refused_exactly_below_the_floor(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Final round, F2, on the real binary: under git 2.34.1 the check refuses before any discovery; at or above
    # the floor it passes.
    _real_floor(monkeypatch)
    _set_up(project, SealedBinaries.git)
    assert _REAL_GIT is not None
    if git_supported(_REAL_GIT):
        assert _track(project) == []
    else:
        assert _only(project, None, "older than 2.34.2 (2.35.2 on the 2.35 line)") == (IGNORES_SHADOWED,)


@pytest.fixture
def own_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A home of the test's own, so the host user's git configuration and ignore file stay out: the runner
    passes `HOME` and `XDG_CONFIG_HOME` through as the user's git would see them."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))
    return home


def _track(project: Path, paths: tuple[str, ...] | None = None) -> list[tuple[str, str]]:
    findings = check_tracking(ProjectLayout(project), paths)
    assert all(finding.severity is Severity.error for finding in findings)
    return [(finding.code, finding.message) for finding in findings]


def _codes(project: Path, paths: tuple[str, ...] | None = None) -> set[str]:
    return {code for code, _ in _track(project, paths)}


def _attributes(project: Path, paths: tuple[str, ...] | None = None) -> set[str]:
    """The attribute each `ignores.converted` finding names."""
    return {message.split("`")[1] for code, message in _track(project, paths) if code == IGNORES_CONVERTED}


@pytest.mark.usefixtures("own_home")
@pytest.mark.parametrize("choice", _CHOICES)
def test_parent_rules_the_managed_files_outrank_are_no_finding(project: Path, choice: SealedBinaries) -> None:
    # The fixture's top-level `*.step` rule, and every conversion a parent `.gitattributes` can set (R10).
    (project / ".gitattributes").write_bytes(_HOSTILE_PARENT + b"* text=auto\n")
    (project / ".git" / "info" / "exclude").write_bytes(b"*.json\nsealed/\nrecord/\n")
    _set_up(project, choice)
    assert _track(project) == []
    assert _track(project, tuple(_RECORD_FILES)) == []


@pytest.mark.usefixtures("own_home")
@pytest.mark.parametrize("name", [GITIGNORE, GITATTRIBUTES])
def test_a_managed_file_without_its_managed_content_is_refused_before_git_is_asked(
    project: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    code = IGNORES_SHADOWED if name == GITIGNORE else IGNORES_CONVERTED
    monkeypatch.setenv("PATH", str(project / "no-such-folder"))  # git isn't asked: it couldn't answer
    assert _codes(project) == {IGNORES_SHADOWED, IGNORES_CONVERTED}  # before setup, neither is in place
    _restore(project, SealedBinaries.lfs)
    managed = project / _MACHINE / name
    managed.write_bytes(managed.read_bytes() + b"# edited\n")
    [(found, message)] = _track(project)
    assert (found, f".benchhand/{name} doesn't hold its managed content" in message) == (code, True)


@pytest.mark.usefixtures("own_home")
def test_a_linked_machine_folder_is_refused_by_the_check(project: Path, tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / GITIGNORE).write_bytes(render_gitignore(SealedBinaries.git))
    (outside / GITATTRIBUTES).write_bytes(render_gitattributes(SealedBinaries.git))
    (project / _MACHINE).symlink_to(outside, target_is_directory=True)
    findings = check_tracking(ProjectLayout(project))
    assert [(finding.code, finding.severity) for finding in findings] == [(PATH_REFUSED, Severity.error)]


@pytest.mark.usefixtures("own_home")
def test_a_parent_rule_ignoring_the_machine_folder_is_refused(project: Path) -> None:
    (project / ".gitignore").write_bytes(b".benchhand/\n")
    _set_up(project, SealedBinaries.git)
    # The failure this prevents: git never reads the managed exceptions, so a sealed file stays ignored.
    assert _is_ignored(project, f"{_V1}/manifest.json")
    assert _track(project) == [
        (
            IGNORES_SHADOWED,
            "A git ignore rule in a parent .gitignore, `.benchhand/`, would ignore record files the version must "
            "track.",
        )
    ]


@pytest.mark.usefixtures("own_home")
@pytest.mark.parametrize(
    ("where", "pattern", "kind"),
    [
        (".gitignore", "*", "a parent .gitignore"),
        (".gitignore", "/.bench*", "a parent .gitignore"),
        (".git/info/exclude", ".benchhand", "info/exclude"),
        ("excludes-file", ".benchhand/", "core.excludesFile"),
    ],
)
def test_the_source_and_pattern_of_a_hiding_rule_are_named(
    project: Path, tmp_path: Path, where: str, pattern: str, kind: str
) -> None:
    (project / ".gitignore").unlink()
    rules = tmp_path / "excludes" if where == "excludes-file" else project / where
    rules.write_text(f"{pattern}\n")
    if where == "excludes-file":
        assert _git(project, "config", "core.excludesFile", str(rules)).returncode == 0
    _set_up(project, SealedBinaries.lfs)
    assert _is_ignored(project, f"{_RECORD}/model.py")
    [(code, message)] = _track(project)
    assert code == IGNORES_SHADOWED
    assert f"in {kind}, `{pattern}`," in message
    assert str(tmp_path) not in message


@pytest.mark.usefixtures("own_home")
def test_a_rule_above_the_project_that_hides_it_is_refused(tmp_path: Path) -> None:
    top = tmp_path / "repo"
    project = top / "hardware" / "arm"
    project.mkdir(parents=True)
    assert _git(top, "init", "-q").returncode == 0
    (top / ".gitignore").write_bytes(b"hardware/\n")
    _restore(project, None)
    [(code, message)] = _track(project)
    assert (code, "in a parent .gitignore, `hardware/`," in message) == (IGNORES_SHADOWED, True)
    (top / ".gitignore").write_bytes(b"/hardware/*.step\n.benchhand/sealed/\n")
    assert _track(project) == []  # rules for what lies below `.benchhand/` are the managed file's to decide


@pytest.mark.usefixtures("own_home")
def test_a_rule_for_the_folders_contents_is_no_finding_once_the_managed_file_is_in_place(
    project: Path,
) -> None:
    (project / ".gitignore").write_bytes(b".benchhand/*\n")
    _set_up(project, SealedBinaries.git)
    assert not _is_ignored(project, f"{_V1}/manifest.json")  # git reads the managed file, which outranks it
    assert _track(project) == []


@pytest.mark.usefixtures("own_home")
def test_a_control_character_in_a_pattern_is_escaped(project: Path) -> None:
    _restore(project, None)
    (project / ".gitignore").write_bytes(b"")
    (project / ".git" / "info" / "exclude").write_bytes(b"[\x1b.]benchhand\n")
    [(_, message)] = _track(project)
    assert "\x1b" not in message
    assert "`[%1B.]benchhand`" in message


@pytest.mark.usefixtures("own_home")
def test_a_long_pattern_is_shown_cut_and_still_refused(project: Path) -> None:
    _restore(project, None)
    pattern = "**/" * 100 + ".benchhand"
    (project / ".git" / "info" / "exclude").write_text(f"{pattern}\n")
    [(code, message)] = _track(project)
    assert code == IGNORES_SHADOWED
    assert f"`{pattern[:200]}`" in message


@pytest.mark.usefixtures("own_home")
@pytest.mark.parametrize(
    ("relative", "code"),
    [
        (f"{_RECORD}/{GITIGNORE}", IGNORES_SHADOWED),
        (f"{_MACHINE}/sealed/{GITIGNORE}", IGNORES_SHADOWED),
        (f"{_RECORD}/deep/{GITATTRIBUTES}", IGNORES_CONVERTED),
        (f"{_MACHINE}/objects/{GITATTRIBUTES}", IGNORES_CONVERTED),
    ],
)
def test_a_rule_file_below_the_machine_folder_is_refused(project: Path, relative: str, code: str) -> None:
    _set_up(project, SealedBinaries.git)
    assert _track(project) == []
    _plant(project, relative, b"# nothing yet\n")  # it outranks the managed file whatever it says
    assert _codes(project) == {code}
    assert _git(project, "add", "-f", "--", relative).returncode == 0
    (project / relative).unlink()  # one in the index alone still counts: check-attr reads it
    assert _codes(project) == {code}


@pytest.mark.usefixtures("own_home")
@pytest.mark.parametrize(
    ("name", "code"), [(GITIGNORE, IGNORES_SHADOWED), (GITATTRIBUTES, IGNORES_CONVERTED)]
)
def test_a_rule_file_the_seal_is_about_to_write_is_refused(project: Path, name: str, code: str) -> None:
    _set_up(project, SealedBinaries.git)
    assert _codes(project, (f"{_RECORD}/design/{name}",)) == {code}


def _stored(project: Path, relative: str) -> bytes:
    found = subprocess.run(
        ["git", "-C", str(project), "cat-file", "blob", f":{relative}"],
        capture_output=True,
        env=_GIT_ENV,
        check=True,
    )
    return found.stdout


@pytest.mark.usefixtures("own_home")
@pytest.mark.parametrize("choice", _CHOICES)
def test_info_attributes_that_convert_a_record_file_are_refused(
    project: Path, choice: SealedBinaries
) -> None:
    _set_up(project, choice)
    record = f"{_RECORD}/model.py"
    (project / ".git" / "info" / "attributes").write_bytes(b".benchhand/sealed/** text eol=lf\n")
    findings = _track(project)
    assert {code for code, _ in findings} == {IGNORES_CONVERTED}
    assert {message.split("`")[1] for _, message in findings} == {"text", "eol"}
    assert all("info/attributes" in message for _, message in findings)
    # The failure this prevents: `git add` stores normalised bytes, so a clone's digest no longer matches.
    _plant(project, record, b"a\r\nb\r\n")
    assert _git(project, "add", "--", record).returncode == 0
    assert _stored(project, record) == b"a\nb\n"


@pytest.mark.usefixtures("own_home")
@pytest.mark.parametrize(
    "line",
    [
        b"*.json working-tree-encoding=UTF-16\n",
        b"*.md ident\n",
        b"*.step filter=lfs\n",
        b"* text=auto\n",
    ],
)
def test_every_conversion_in_info_attributes_is_refused(project: Path, line: bytes) -> None:
    _set_up(project, SealedBinaries.lfs)
    (project / ".git" / "info" / "attributes").write_bytes(line)
    attribute = line.split()[1].split(b"=")[0].decode()
    findings = _track(project)
    assert [message.split("`")[1] for _, message in findings] == [attribute]


@pytest.mark.usefixtures("own_home")
@pytest.mark.parametrize("line", [b"* crlf\n", b"*.csv eol=crlf\n"])
def test_an_attribute_git_ignores_under_the_managed_unset_text_passes(project: Path, line: bytes) -> None:
    # Round 3: git reads `crlf` and `eol` only while `text` isn't unset, and the managed `-text` unsets it. The
    # byte oracle decides, so what git ignores refuses nothing.
    _set_up(project, SealedBinaries.git)
    (project / ".git" / "info" / "attributes").write_bytes(line)
    assert _track(project) == []
    record, data = f"{_RECORD}/table.csv", b"a\r\nb\n"
    _plant(project, record, data)
    assert _track(project) == []
    assert _git(project, "add", "--", record).returncode == 0  # and git indeed keeps the bytes
    assert _stored(project, record) == data


@pytest.mark.usefixtures("own_home")
def test_an_unset_attribute_in_info_attributes_is_no_finding(project: Path) -> None:
    _set_up(project, SealedBinaries.git)
    (project / ".git" / "info" / "attributes").write_bytes(b"* -text -eol -ident -filter binary\n")
    assert _track(project) == []


@pytest.mark.usefixtures("own_home")
def test_a_conversion_the_managed_file_outranks_in_core_attributes_file_is_no_finding(
    project: Path, tmp_path: Path
) -> None:
    attributes = tmp_path / "attributes"
    attributes.write_bytes(b"*.yaml working-tree-encoding=UTF-16\n")
    assert _git(project, "config", "core.attributesFile", str(attributes)).returncode == 0
    _set_up(project, SealedBinaries.git)
    assert _attr(project, f"{_V1}/config.yaml", "working-tree-encoding") == "unset"  # git applies no encoding
    assert _track(project) == []


@pytest.mark.parametrize("where", ["core.attributesFile", "XDG_CONFIG_HOME"])
def test_a_conversion_from_the_users_attributes_file_is_refused(
    project: Path, tmp_path: Path, own_home: Path, where: str
) -> None:
    # Ruling 3: git finds the user's file through `HOME` (core.attributesFile in ~/.gitconfig) or, without the
    # setting, at `$XDG_CONFIG_HOME/git/attributes`. The managed file outranks its plain attributes, so the
    # user's file defines a macro, which `info/attributes` applies.
    if where == "core.attributesFile":
        attributes = tmp_path / "attributes"
        (own_home / ".gitconfig").write_text(f"[core]\n\tattributesFile = {attributes}\n")
    else:
        attributes = own_home / ".config" / "git" / "attributes"
        attributes.parent.mkdir(parents=True)
    attributes.write_bytes(b"[attr]convertme text eol=crlf\n")
    _set_up(project, SealedBinaries.git)
    (project / ".git" / "info" / "attributes").write_bytes(b".benchhand/sealed/** convertme\n")
    findings = _track(project)
    assert {(code, message.split("`")[1]) for code, message in findings} == {
        (IGNORES_CONVERTED, "text"),
        (IGNORES_CONVERTED, "eol"),
    }
    # bhn-gqey.2, invariant 5: the finding names the source whose line git's lookup picked, the info/attributes
    # line that applies the user's macro, not a list of possible sources; no host path appears.
    assert all("info/attributes" in message and str(tmp_path) not in message for _, message in findings)


@pytest.mark.usefixtures("own_home")
def test_a_planned_path_no_probe_matches_is_refused(project: Path) -> None:
    _set_up(project, SealedBinaries.git)
    (project / ".git" / "info" / "attributes").write_bytes(b"*.kicad_sch ident\n")
    assert _track(project) == []  # no probe and no existing file has that extension
    assert _track(project, ()) == []
    assert _codes(project, (f"{_RECORD}/board.kicad_sch",)) == {IGNORES_CONVERTED}


@pytest.mark.parametrize(
    "record",
    ["design/model.py", f"{_MACHINE}/objects/x", f"{_RECORD}/../../../x", f"{_RECORD}//x", f"/{_RECORD}/x"],
)
def test_a_record_path_outside_sealed_is_a_caller_error(project: Path, record: str) -> None:
    with pytest.raises(ValueError, match=r"below \.benchhand/sealed/"):
        check_tracking(ProjectLayout(project), (record,))


@pytest.mark.usefixtures("own_home")
def test_a_project_path_no_shell_could_carry_is_checked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)  # where a shell would run the planted command
    project = tmp_path / "a b; $(touch pwned) `touch pwned` |&"
    project.mkdir()
    assert _git(project, "init", "-q").returncode == 0
    _restore(project, SealedBinaries.git)
    assert _track(project) == []
    (project / ".gitignore").write_bytes(b".benchhand/\n")
    assert _codes(project) == {IGNORES_SHADOWED}
    assert list(tmp_path.rglob("pwned")) == []


def _unanswered(project: Path) -> tuple[str, str]:
    [(code, message)] = _track(project)
    return code, message


def _cause(reason: GitFailure) -> str:
    """The fixed message of a git call that gave no answer for `reason` (bhn-gqey.4, ruling 5)."""
    return ignores_module._unanswered(IGNORES_SHADOWED, reason).message


def test_each_runner_cause_has_its_own_fixed_text_and_a_one_line_fix() -> None:
    # bhn-gqey.4, ruling 5: "Git couldn't say ..." was one text for every cause, so the user couldn't act on it.
    found = [ignores_module._unanswered(IGNORES_SHADOWED, reason) for reason in GitFailure]
    assert (
        len({finding.message for finding in found})
        == len({finding.action for finding in found})
        == len(found)
    )
    for finding in found:
        action = finding.action or ""
        assert "\n" not in action and action.endswith("then try again."), action
        assert finding.message.endswith("Nothing may be tracked until it does.")


@pytest.mark.usefixtures("own_home")
def test_a_folder_git_cant_use_as_a_repository_is_refused(tmp_path: Path) -> None:
    alone = tmp_path / "alone"
    alone.mkdir()
    (alone / ".git").write_text(f"gitdir: {tmp_path / 'nowhere'}\n")  # git stops here and finds no repository
    _restore(alone, None)
    code, message = _unanswered(alone)
    assert code == IGNORES_SHADOWED
    assert message == _cause(GitFailure.exit)
    assert str(tmp_path) not in message


@pytest.mark.usefixtures("own_home")
def test_a_missing_git_is_refused_not_passed(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _restore(project, None)
    monkeypatch.setenv("PATH", str(project / "no-such-folder"))
    assert _unanswered(project) == (
        IGNORES_SHADOWED,
        "Git couldn't be started: no `git` program was found on PATH, or it couldn't run. Nothing may be tracked "
        "until it does.",
    )


@pytest.mark.usefixtures("own_home")
def test_an_input_git_cant_be_given_is_refused_not_passed(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_up(project, SealedBinaries.git)

    def full_disk() -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(git_module.tempfile, "TemporaryFile", full_disk)
    code, message = _unanswered(project)
    assert (code, message) == (IGNORES_SHADOWED, _cause(GitFailure.no_input))


@pytest.mark.usefixtures("own_home")
def test_a_git_that_hangs_is_refused_not_passed(
    project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _restore(project, None)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "git").write_text("#!/bin/sh\nexec sleep 60\n")
    (bin_dir / "git").chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setattr(git_module, "GIT_TIMEOUT_SECONDS", 0.3)
    code, message = _unanswered(project)
    assert (code, message) == (IGNORES_SHADOWED, _cause(GitFailure.timeout))


@pytest.mark.usefixtures("own_home")
def test_too_much_output_is_refused_not_passed(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _set_up(project, SealedBinaries.git)
    monkeypatch.setattr(git_module, "GIT_OUTPUT_LIMIT", 64)
    code, message = _unanswered(project)
    assert (code, message) == (IGNORES_SHADOWED, _cause(GitFailure.too_long))


def _hostile_config(tmp_path: Path) -> Path:
    """A git configuration whose excludes file ignores `.benchhand`, and whose attributes file converts."""
    excludes = tmp_path / "hostile-excludes"
    excludes.write_bytes(b".benchhand\n")
    attributes = tmp_path / "hostile-attributes"
    attributes.write_bytes(b"* text eol=crlf\n")
    config = tmp_path / "hostile.gitconfig"
    config.write_text(f"[core]\n\texcludesFile = {excludes}\n\tattributesFile = {attributes}\n")
    return config


def _hostile_environment(project: Path, tmp_path: Path) -> dict[str, str]:
    """For each removed variable, a value that would have git ignore `.benchhand`, convert a record file or
    answer for another repository."""
    config = _hostile_config(tmp_path)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir(exist_ok=True)
    index = tmp_path / "hostile-index"  # an index that holds a `.gitattributes` below `.benchhand/`
    planted = f"{_MACHINE}/sealed/{GITATTRIBUTES}"
    _plant(project, planted)
    subprocess.run(
        ["git", "-C", str(project), "add", "-f", "--", planted],
        env={**_GIT_ENV, "GIT_INDEX_FILE": str(index)},
        check=True,
    )
    (project / planted).unlink()
    (tmp_path / GITIGNORE).write_bytes(f"{project.name}/\n".encode())
    return {
        "GIT_CONFIG_GLOBAL": str(config),
        "GIT_CONFIG_SYSTEM": str(config),
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "core.excludesFile",
        "GIT_CONFIG_VALUE_0": str(tmp_path / "hostile-excludes"),
        "GIT_CONFIG_PARAMETERS": f"'core.excludesfile'='{tmp_path / 'hostile-excludes'}'",
        "GIT_DIR": str(elsewhere),
        "GIT_COMMON_DIR": str(elsewhere),
        "GIT_WORK_TREE": str(tmp_path),  # its `.gitignore` then holds the project's own folder
        "GIT_INDEX_FILE": str(index),
    }


@pytest.mark.usefixtures("own_home")
@pytest.mark.parametrize(
    "names",
    [
        ("GIT_CONFIG_GLOBAL",),
        ("GIT_CONFIG_SYSTEM",),
        ("GIT_CONFIG_COUNT", "GIT_CONFIG_KEY_0", "GIT_CONFIG_VALUE_0"),
        ("GIT_CONFIG_PARAMETERS",),
        ("GIT_DIR",),
        ("GIT_COMMON_DIR",),
        ("GIT_WORK_TREE",),
        ("GIT_INDEX_FILE",),
    ],
)
def test_the_callers_git_variables_do_not_reach_the_check(
    project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, names: tuple[str, ...]
) -> None:
    _set_up(project, SealedBinaries.git)
    hostile = _hostile_environment(project, tmp_path)
    for name in names:
        monkeypatch.setenv(name, hostile[name])
    assert _track(project) == []


@pytest.mark.usefixtures("own_home")
def test_a_nested_ignore_file_is_refused_under_literal_pathspecs(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Round-1 finding 3: `GIT_LITERAL_PATHSPECS=1` in the parent would turn `_rule_files`' `:(glob)` into a
    # literal name, so `git ls-files` would find nothing (and `git check-ignore` would refuse the literal magic).
    below = (
        IGNORES_SHADOWED,
        "A .gitignore below .benchhand/ outranks the managed one, so it may ignore record files.",
    )
    _set_up(project, SealedBinaries.git)
    nested = f"{_RECORD}/deep/{GITIGNORE}"
    _plant(project, nested, b"*\n")
    assert _git(project, "add", "-f", "--", nested).returncode == 0
    monkeypatch.setenv("GIT_LITERAL_PATHSPECS", "1")
    assert _track(project, (f"{_RECORD}/model.py",)) == [below]  # on disk, and the seal doesn't list it
    (project / nested).unlink()
    assert _track(project) == [below]  # in the index alone, where only git can find it


# --- the real tree: macros and line endings (round-1 finding 1, ruling H1) --------------------------------


def _crlf_record(project: Path) -> tuple[str, bytes]:
    record = f"{_RECORD}/model.py"
    data = b"a\r\nb\r\n"
    _plant(project, record, data)
    return record, data


@pytest.mark.usefixtures("own_home")
def test_a_root_macro_that_info_attributes_applies_is_refused(project: Path) -> None:
    _set_up(project, SealedBinaries.git)
    (project / ".gitattributes").write_bytes(b"[attr]convertme text eol=crlf\n")
    assert _git(project, "add", "--", ".gitattributes").returncode == 0  # so every view holds the macro
    (project / ".git" / "info" / "attributes").write_bytes(b".benchhand/sealed/** convertme\n")
    assert _attributes(project) == {"text", "eol"}
    record, _ = _crlf_record(project)  # the failure this prevents: git stores normalised bytes
    assert _git(project, "add", "--", record).returncode == 0
    assert _stored(project, record) == b"a\nb\n"


@pytest.mark.usefixtures("own_home")
def test_a_reset_text_under_core_autocrlf_is_refused(project: Path) -> None:
    _set_up(project, SealedBinaries.git)
    (project / ".git" / "info" / "attributes").write_bytes(b".benchhand/sealed/** !text\n")
    assert _track(project) == []  # unspecified `text` and no line-ending setting: git keeps the bytes
    assert _git(project, "config", "core.autocrlf", "true").returncode == 0
    messages = {message for code, message in _track(project) if code == IGNORES_CONVERTED}
    assert "leaves `text` unspecified on a record file, so git would change its line endings" in " ".join(
        messages
    )
    record, _ = _crlf_record(project)  # the failure this prevents
    assert _git(project, "add", "--", record).returncode == 0
    assert _stored(project, record) == b"a\nb\n"


@pytest.mark.usefixtures("own_home")
def test_a_text_reset_under_the_default_git_for_windows_autocrlf_is_refused(
    project: Path, own_home: Path
) -> None:
    # Git for Windows' default `core.autocrlf=true`, in the user's .gitconfig: a path whose managed `-text` the
    # `info/attributes` resets has no explicit `text`, so git converts it.
    _set_up(project, SealedBinaries.git)
    (project / ".git" / "info" / "attributes").write_bytes(b".benchhand/sealed/** !text\n")
    (own_home / ".gitconfig").write_text("[core]\n\tautocrlf = true\n")
    assert {code for code, _ in _track(project)} == {IGNORES_CONVERTED}
    record, _ = _crlf_record(project)  # the failure this prevents; _GIT_ENV hides the user's file, so pass it
    assert _git(project, "-c", "core.autocrlf=true", "add", "--", record).returncode == 0
    assert _stored(project, record) == b"a\nb\n"


@pytest.mark.parametrize(
    ("where", "key", "value"),
    [
        ("repo", "core.autocrlf", "input"),
        ("repo", "core.autocrlf", "true"),
        ("repo", "core.eol", "lf"),
        ("repo", "core.eol", "crlf"),
        ("user", "core.autocrlf", "false"),
        ("user", "core.autocrlf", "true"),
    ],
)
def test_a_line_ending_setting_under_the_managed_unset_text_passes(
    project: Path, own_home: Path, where: str, key: str, value: str
) -> None:
    # Lead ruling, 2026-12-04: git doesn't convert a path whose `text` is unset, so no setting refuses it.
    _set_up(project, SealedBinaries.git)
    if where == "repo":
        assert _git(project, "config", key, value).returncode == 0
    else:
        section, name = key.split(".")
        (own_home / ".gitconfig").write_text(f"[{section}]\n\t{name} = {value}\n")
    assert _track(project) == []
    record, data = _crlf_record(project)  # and git indeed keeps the bytes
    assert _git(project, "-c", f"{key}={value}", "add", "--", record).returncode == 0
    assert _stored(project, record) == data


@pytest.mark.usefixtures("own_home")
@pytest.mark.parametrize("choice", _CHOICES)
def test_the_managed_unset_text_wins_and_git_keeps_the_bytes(project: Path, choice: SealedBinaries) -> None:
    (project / ".gitattributes").write_bytes(b"* text eol=crlf\n")
    _set_up(project, choice)
    assert _track(project) == []
    record, data = _crlf_record(project)
    assert _git(project, "add", "--", record).returncode == 0
    assert _stored(project, record) == data


# --- what is asked about: real files, planned files and the managed files (round-1 finding 2, ruling H2) -----


@pytest.mark.usefixtures("own_home")
def test_an_existing_file_no_probe_matches_is_asked_about(project: Path) -> None:
    _set_up(project, SealedBinaries.git)  # plants `.benchhand/sealed/versions/v1/manifest.json`
    (project / ".git" / "info" / "attributes").write_bytes(
        b".benchhand/sealed/**/manifest.json text eol=lf\n"
    )
    assert _track(project, ()) == []  # no probe matches the pattern
    assert _attributes(project) == {"text", "eol"}


@pytest.mark.usefixtures("own_home")
@pytest.mark.parametrize("name", [GITIGNORE, GITATTRIBUTES])
def test_the_managed_files_are_asked_about_attributes(project: Path, name: str) -> None:
    # A managed `.gitattributes` checked out as UTF-16 is one git can't read, so a clone loses every rule.
    _set_up(project, SealedBinaries.git)
    (project / ".git" / "info" / "attributes").write_bytes(
        f".benchhand/{name} working-tree-encoding=UTF-16\n".encode()
    )
    assert _attributes(project) == {"working-tree-encoding"}
    assert _attributes(project, ()) == {"working-tree-encoding"}


@pytest.mark.usefixtures("own_home")
def test_the_managed_lfs_route_is_no_finding_and_another_filter_is(project: Path) -> None:
    _set_up(project, SealedBinaries.lfs)  # plants the generated binaries under `outputs/`
    assert _attr(project, f"{_V1}/outputs/part.step", "filter") == "lfs"
    assert _track(project) == []
    (project / ".git" / "info" / "attributes").write_bytes(b"*.png filter=other\n")
    assert _attributes(project) == {"filter"}


def _entries_below(project: Path) -> int:
    return sum(1 for _ in (project / _MACHINE).rglob("*"))


@pytest.mark.usefixtures("own_home")
def test_a_walk_past_its_limit_is_refused(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _set_up(project, SealedBinaries.git)
    monkeypatch.setattr(ignores_module, "MACHINE_WALK_LIMIT", _entries_below(project))
    assert _track(project) == []
    monkeypatch.setattr(ignores_module, "MACHINE_WALK_LIMIT", _entries_below(project) - 1)
    [(code, message)] = _track(project)
    assert code == IGNORES_SHADOWED
    assert message.startswith("The files below .benchhand/ couldn't be listed: it holds more entries")
    # A seal's planned list is walked too, for a nested repository (round 3), so it is refused as well.
    assert [code for code, _ in _track(project, ())] == [IGNORES_SHADOWED]


@pytest.mark.usefixtures("own_home")
def test_the_walk_never_follows_a_link(
    project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    for index in range(20):
        (outside / f"{index}.json").write_bytes(b"{}\n")
    _set_up(project, SealedBinaries.git)
    (project / _MACHINE / "work" / "linked").symlink_to(outside, target_is_directory=True)
    # The link is one entry; a walk that followed it would count the twenty files beyond it too.
    monkeypatch.setattr(ignores_module, "MACHINE_WALK_LIMIT", _entries_below(project))
    assert _track(project) == []


# --- the byte oracle, the attribute views and repository boundaries (round 3, bhn-mol-9jv.8) ---------------

_LINE_ENDINGS_MESSAGE = (
    "Git's core.autocrlf or core.eol is set, and a rule outside the managed files leaves `text` unspecified on a "
    "record file, so git would change its line endings."
)


def _commit(project: Path, *paths: str) -> None:
    identity = ["-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    assert _git(project, "add", "--", *paths).returncode == 0
    assert _git(project, *identity, "commit", "-q", "-m", "c").returncode == 0


def _only(project: Path, paths: tuple[str, ...] | None, fragment: str) -> tuple[str, ...]:
    """The codes of the findings, after checking that each names `fragment`."""
    found = _track(project, paths)
    assert found and all(fragment in message for _, message in found), found
    return tuple(code for code, _ in found)


@pytest.mark.usefixtures("own_home")
def test_a_string_text_unset_under_core_autocrlf_is_refused(project: Path, own_home: Path) -> None:
    # Round 2, P1 at ignores.py:553: `git check-attr` prints `unset` for `-text` and for `text=unset` alike, and
    # git reads the string as no `text` at all, so core.autocrlf converts.
    _set_up(project, SealedBinaries.git)
    (project / ".git" / "info" / "attributes").write_bytes(b".benchhand/sealed/** text=unset\n")
    assert _attr(project, f"{_RECORD}/model.py", "text") == "unset"
    assert _track(project) == []  # no line-ending setting: git keeps the bytes
    (own_home / ".gitconfig").write_text("[core]\n\tautocrlf = true\n")
    assert _track(project) == [(IGNORES_CONVERTED, _LINE_ENDINGS_MESSAGE)]
    record, _ = _crlf_record(project)  # the failure this prevents; _GIT_ENV hides the user's file, so pass it
    assert _git(project, "-c", "core.autocrlf=true", "add", "--", record).returncode == 0
    assert _stored(project, record) == b"a\nb\n"


@pytest.mark.usefixtures("own_home")
@pytest.mark.parametrize("where", ["index", "commit"])
def test_a_macro_the_index_or_the_commit_defines_otherwise_is_refused(
    project: Path, tmp_path: Path, where: str
) -> None:
    # Round 2, P1 at ignores.py:563: the working tree's macro keeps the bytes while the index's (or the last
    # commit's) converts them, and `info/attributes` applies it. Checkin keeps LF; a checkout of the commit
    # writes CRLF.
    _set_up(project, SealedBinaries.git)
    root_attributes = project / ".gitattributes"
    root_attributes.write_bytes(b"[attr]convertme text eol=crlf\n")
    if where == "commit":
        _commit(project, ".gitattributes")
        root_attributes.write_bytes(b"[attr]convertme -text\n")
        assert _git(project, "add", "--", ".gitattributes").returncode == 0
    else:
        assert _git(project, "add", "--", ".gitattributes").returncode == 0
        root_attributes.write_bytes(b"[attr]convertme -text\n")
    applied = b".benchhand/sealed/** convertme\n"
    (project / ".git" / "info" / "attributes").write_bytes(applied)
    assert _only(project, None, "differ between the working tree, the index and the last commit") == (
        IGNORES_CONVERTED,
    )
    assert _only(project, (f"{_RECORD}/model.py",), "differ between") == (IGNORES_CONVERTED,)
    if where == "index":  # the failure this prevents, in a clone that applies the same macro
        record = f"{_RECORD}/model.py"
        _plant(project, record, b"a\nb\n")
        _commit(project, record, *_TRACKED_TEXT[:2])
        assert _stored(project, record) == b"a\nb\n"
        clone = tmp_path / "clone"
        cloned = subprocess.run(["git", "clone", "-q", str(project), str(clone)], env=_GIT_ENV, check=False)
        assert cloned.returncode == 0
        (clone / ".git" / "info" / "attributes").write_bytes(applied)
        (clone / record).unlink()
        assert _git(clone, "checkout", "--", record).returncode == 0
        assert (clone / record).read_bytes() == b"a\r\nb\r\n"


@pytest.mark.usefixtures("own_home")
def test_attribute_files_the_managed_one_outranks_differing_between_views_pass(project: Path) -> None:
    # The index and commit views hold the managed file at its managed content, as it will be committed, so a
    # fresh setup passes, and a parent rule the managed file outranks may differ between views.
    (project / ".gitattributes").write_bytes(b"* text eol=crlf\n")
    _commit(project, ".gitattributes")
    (project / ".gitattributes").write_bytes(b"* text=auto ident\n")
    _set_up(project, SealedBinaries.git)
    assert _track(project) == []


_BOUNDARY = "A git repository boundary below .benchhand/"


@pytest.mark.usefixtures("own_home")
@pytest.mark.parametrize("kind", ["repository", "git file"])
def test_a_nested_repository_in_a_snapshot_is_refused(project: Path, kind: str) -> None:
    # Round 2, P1 at ignores.py:710: `git add .benchhand` stages a gitlink in place of the snapshot's files.
    _set_up(project, SealedBinaries.git)
    vendor = project / _RECORD / "vendor"
    vendor.mkdir()
    (vendor / "part.json").write_bytes(b"{}\n")
    if kind == "repository":
        assert _git(vendor, "init", "-q").returncode == 0
        _commit(vendor, "part.json")
    else:
        (vendor / ".git").write_text("gitdir: ../../../elsewhere\n")
    assert IGNORES_SHADOWED in _codes(project)
    assert any(_BOUNDARY in message for _, message in _track(project))
    assert any(_BOUNDARY in message for _, message in _track(project, (f"{_RECORD}/vendor/part.json",)))
    if kind == "repository":  # the failure this prevents
        assert _git(project, "add", "--", _MACHINE).returncode == 0
        assert _git(project, "ls-files", "-s", "--", f"{_RECORD}/vendor").stdout.startswith("160000 ")


@pytest.mark.usefixtures("own_home")
def test_a_gitlink_in_the_index_is_refused(project: Path) -> None:
    _set_up(project, SealedBinaries.git)
    gitlink = f"160000,{'1' * 40},{_RECORD}/vendor"
    assert _git(project, "update-index", "--add", "--cacheinfo", gitlink).returncode == 0
    assert _only(project, None, _BOUNDARY) == (IGNORES_SHADOWED,)
    assert _only(project, (f"{_RECORD}/model.py",), _BOUNDARY) == (IGNORES_SHADOWED,)


def _marking_driver(project: Path, tmp_path: Path, name: str) -> Path:
    """A filter driver `name` that leaves a marker file for each direction it runs in."""
    markers = tmp_path / f"markers-{name}"
    markers.mkdir()
    for key in ("clean", "smudge"):
        assert (
            _git(project, "config", f"filter.{name}.{key}", f"touch '{markers}/{key}'; cat").returncode == 0
        )
    return markers


def _runs_both_ways(project: Path, record: str, markers: Path) -> None:
    """Proof that the driver does run under git's own add and checkout."""
    _commit(project, record)
    (project / record).unlink()
    assert _git(project, "checkout", "--", record).returncode == 0
    assert sorted(path.name for path in markers.iterdir()) == ["clean", "smudge"]


@pytest.mark.usefixtures("own_home")
def test_a_set_filter_is_refused_and_never_run(project: Path, tmp_path: Path) -> None:
    _set_up(project, SealedBinaries.git)
    markers = _marking_driver(project, tmp_path, "marker")
    (project / ".git" / "info" / "attributes").write_bytes(b".benchhand/** filter=marker\n")
    assert _attributes(project) == {"filter"}
    assert _attributes(project, (f"{_RECORD}/model.py",)) == {"filter"}
    assert list(markers.iterdir()) == []  # neither oracle ran it
    _runs_both_ways(project, f"{_RECORD}/model.py", markers)


@pytest.mark.usefixtures("own_home")
@pytest.mark.parametrize("kind", ["filter", "diff", "merge"])
@pytest.mark.parametrize("name", ["unset", "unspecified"])
def test_a_driver_named_unset_or_unspecified_is_refused_and_never_run(
    project: Path, tmp_path: Path, kind: str, name: str
) -> None:
    # `filter=unset` prints as `unset`, as `-filter` does, yet git runs the driver of that name (round 4). A
    # `diff` or `merge` driver of that name passes and never runs (bhn-gqey.4, ruling 1).
    _set_up(project, SealedBinaries.git)
    if kind == "filter":
        markers = _marking_driver(project, tmp_path, name)
    else:
        markers = tmp_path / f"markers-{name}"
        markers.mkdir()
        key = "textconv" if kind == "diff" else "driver"
        assert (
            _git(project, "config", f"{kind}.{name}.{key}", f"touch '{markers}/{key}'; cat").returncode == 0
        )
    (project / ".git" / "info" / "attributes").write_bytes(f".benchhand/** {kind}={name}\n".encode())
    assert _attr(project, f"{_RECORD}/model.py", kind) == name
    if kind == "filter":
        assert _only(project, None, "driver named `unset` or `unspecified`") == (IGNORES_CONVERTED,)
    else:  # bhn-gqey.4, ruling 1: no command of the check runs a diff or merge driver, so it passes
        assert _track(project) == []
        assert _track(project, (f"{_RECORD}/model.py",)) == []
    assert list(markers.iterdir()) == []
    if kind == "filter":
        _runs_both_ways(project, f"{_RECORD}/model.py", markers)


@pytest.mark.usefixtures("own_home")
@pytest.mark.parametrize("name", ["unset", "unspecified", "lfs"])
def test_the_byte_oracle_never_runs_a_driver_inside_v2(project: Path, tmp_path: Path, name: str) -> None:
    # bhn-gqey.4 final round, M3 (design-note mutation 3): through `check_tracking` every driver V2 could run is
    # refused first (`state_drivers`, the attribute stage), so this fixture passes every pre-V2 refusal by asking
    # the oracle itself. Each view holds `filter=<name>` and the repository configures a marking driver of that
    # name; V2 (`hash-object -w --path`) and V3 (`cat-file --filters`) must keep the bytes and never run it.
    _set_up(project, SealedBinaries.git)
    record = f"{_RECORD}/model.py"
    _plant(project, record, b"a\nb\n")
    markers = _marking_driver(project, tmp_path, name)
    (project / ".git" / "info" / "attributes").write_bytes(f".benchhand/** filter={name}\n".encode())
    found = repository_module.repository(project)
    managed = (project / _MACHINE / GITATTRIBUTES).read_bytes()
    with oracle_module.Scratch() as scratch:
        isolated = oracle_module.isolation(project, found, scratch, read_index(project / ".git", 20))
        views = oracle_module.attribute_views(isolated, (record,), managed)
        fd = os.open(project / record, os.O_RDONLY)
        try:
            flags = oracle_module.kept(isolated, views, record, fd, {})
        finally:
            os.close(fd)
    assert flags and all(flags)
    assert list(markers.iterdir()) == []  # the failure this prevents: git's own add runs it
    _runs_both_ways(project, record, markers)


@pytest.mark.usefixtures("own_home")
def test_the_managed_lfs_route_passes_without_running_git_lfs(project: Path, tmp_path: Path) -> None:
    _set_up(project, SealedBinaries.lfs)  # plants the generated binaries under `outputs/`
    markers = _marking_driver(project, tmp_path, "lfs")
    assert _git(project, "config", "filter.lfs.required", "true").returncode == 0
    assert _track(project) == []
    assert _track(project, (f"{_V1}/outputs/part.step",)) == []
    assert list(markers.iterdir()) == []
    _runs_both_ways(project, f"{_V1}/outputs/part.step", markers)


@pytest.mark.usefixtures("own_home")
@pytest.mark.parametrize("choice", _CHOICES)
@pytest.mark.parametrize(
    "relative", [f"{_RECORD}/supplier.step", f"{_RECORD}/model.py", f"{_V1}/manifest.json"]
)
def test_lfs_from_info_attributes_outside_the_managed_lfs_lines_is_refused(
    project: Path, choice: SealedBinaries, relative: str
) -> None:
    # Lead ruling, round 3: git's answer `filter=lfs` never shows that the managed file gave it.
    _set_up(project, choice)
    (project / ".git" / "info" / "attributes").write_bytes(f"/{relative} filter=lfs\n".encode())
    assert _attr(project, relative, "filter") == "lfs"
    assert _attributes(project) == {"filter"}


@pytest.mark.usefixtures("own_home")
def test_the_managed_lfs_route_with_text_set_is_refused(project: Path) -> None:
    _set_up(project, SealedBinaries.lfs)
    (project / ".git" / "info" / "attributes").write_bytes(b"*.png text\n")
    assert _attributes(project, (f"{_V1}/outputs/part.png",)) == {"text"}


@pytest.mark.usefixtures("own_home")
def test_text_auto_only_the_checkin_oracle_sees_is_refused(project: Path) -> None:
    # `text=auto` normalises CRLF at checkin, and on checkout leaves a blob that holds CRLF as it is.
    _set_up(project, SealedBinaries.git)
    (project / ".git" / "info" / "attributes").write_bytes(b".benchhand/sealed/** text=auto\n")
    assert _attributes(project) == {"text"}
    record, _ = _crlf_record(project)  # the failure this prevents
    assert _git(project, "add", "--", record).returncode == 0
    assert _stored(project, record) == b"a\nb\n"


@pytest.mark.usefixtures("own_home")
def test_an_encoding_only_the_checkout_oracle_sees_is_refused(project: Path) -> None:
    # `git hash-object` keeps bytes it can't read as UTF-16 (it warns), so only the checkout oracle shows the
    # change: git's checkout writes them as UTF-16. `git add` itself refuses them.
    _set_up(project, SealedBinaries.git)
    (project / ".git" / "info" / "attributes").write_bytes(
        b".benchhand/sealed/** working-tree-encoding=UTF-16\n"
    )
    assert _attributes(project) == {"working-tree-encoding"}
    assert _git(project, "add", "--", f"{_RECORD}/model.py").returncode != 0


def _listing(folder: Path) -> dict[str, tuple[int, int]]:
    return {
        str(path.relative_to(folder)): (path.stat().st_size, path.stat().st_mtime_ns)
        for path in folder.rglob("*")
        if path.is_file()
    }


@pytest.mark.usefixtures("own_home")
def test_the_oracle_writes_nothing_into_the_repository_and_removes_its_folder(
    project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_up(project, SealedBinaries.git)
    _commit(project, _MACHINE)  # so the committed view is read, and the record's blobs are in the repository
    _plant(project, f"{_RECORD}/new.json", b'{"not": "committed"}\n')  # a blob the repository lacks
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    made: list[Path] = []
    real = tempfile.mkdtemp

    def tracked(*args: Any, **kwargs: Any) -> str:
        made.append(Path(real(*args, **kwargs)))
        return str(made[-1])

    monkeypatch.setattr(tempfile, "mkdtemp", tracked)
    before = _listing(project / ".git")
    assert _track(project) == []
    assert _listing(project / ".git") == before
    # One private scratch folder for the check, and one empty hooks folder for each git call (round 4), each
    # below the temporary folder and each gone.
    assert {folder.parent for folder in made} == {scratch}
    assert [folder.name.startswith("benchhand-git-") for folder in made].count(True) == 1
    assert all(folder.name.startswith(("benchhand-git-", "benchhand-hooks-")) for folder in made)
    assert list(scratch.iterdir()) == []


@pytest.mark.usefixtures("own_home")
def test_a_link_at_a_record_path_is_refused(project: Path, tmp_path: Path) -> None:
    target = tmp_path / "target.json"
    target.write_bytes(b"{}\n")
    _set_up(project, SealedBinaries.git)
    (project / _RECORD / "linked.json").symlink_to(target)  # git would store the link, not the bytes
    assert _only(project, None, "is a link or not a regular file") == (IGNORES_CONVERTED,)
    assert _only(project, (f"{_RECORD}/linked.json",), "is a link") == (IGNORES_CONVERTED,)


@pytest.mark.usefixtures("own_home")
def test_more_paths_than_the_oracle_compares_are_refused(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_up(project, SealedBinaries.git)
    paths = (f"{_RECORD}/a.json", f"{_RECORD}/b.json")
    queried = 2 + len(ignores_module._SEALED_PROBES) + len(paths)  # the managed files, the probes, the plan
    monkeypatch.setattr(ignores_module, "ORACLE_PATH_LIMIT", queried)
    assert _track(project, paths) == []
    monkeypatch.setattr(ignores_module, "ORACLE_PATH_LIMIT", queried - 1)
    assert _only(project, paths, "more files than the check compares") == (IGNORES_CONVERTED,)


# --- round 4: no configured code, the overlay, planned ignores, every .git spelling, the LFS route ----------


def _user_git(project: Path, home: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """Git as the user runs it, with `home`'s configuration: the proof that what the check keeps off would run."""
    environment = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
    environment |= {"HOME": str(home), "XDG_CONFIG_HOME": str(home / ".config"), "GIT_CONFIG_NOSYSTEM": "1"}
    identity = ["-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    return subprocess.run(
        ["git", "-C", str(project), *identity, *args],
        capture_output=True,
        text=True,
        env=environment,
        check=False,
    )


def _marking_hooks(folder: Path, markers: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for hook in ("post-index-change", "pre-commit"):
        (folder / hook).write_text(f"#!/bin/sh\ntouch '{markers}/{hook}'\n")
        (folder / hook).chmod(0o755)


@pytest.mark.parametrize("where", ["repository", "core.hooksPath"])
def test_no_hook_runs_while_the_check_builds_its_throwaway_indexes(
    project: Path, tmp_path: Path, own_home: Path, where: str
) -> None:
    # Round 3, P1 at git.py:92: git 2.39's `write_locked_index` runs `post-index-change` for a throwaway index too.
    _set_up(project, SealedBinaries.git)
    _commit(project, *_TRACKED_TEXT[:2])  # so `ls-tree` reads the committed view
    markers = tmp_path / "hook-markers"
    markers.mkdir()
    if where == "repository":
        _marking_hooks(project / ".git" / "hooks", markers)
    else:
        _marking_hooks(tmp_path / "user-hooks", markers)
        (own_home / ".gitconfig").write_text(f"[core]\n\thooksPath = {tmp_path / 'user-hooks'}\n")
    assert _track(project) == []
    assert _track(project, (f"{_RECORD}/model.py",)) == []
    assert list(markers.iterdir()) == []
    assert _user_git(project, own_home, "add", "--", f"{_RECORD}/model.py").returncode == 0  # the proof
    assert [path.name for path in markers.iterdir()] == ["post-index-change"]


def _logged_git(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A `git` first on `PATH` that logs each call, one call a line, then runs the real git; the file it logs to.
    Each line starts with `@G=<GIT_CONFIG_GLOBAL>` and `@A=<set when GIT_ALTERNATE_OBJECT_DIRECTORIES is>`, then
    the arguments. It sees every call the runner makes, whatever configuration that call reads."""
    real = shutil.which("git")
    assert real is not None
    folder = tmp_path / "logged-bin"
    folder.mkdir()
    log = tmp_path / "git-calls"
    (folder / "git").write_text(
        "#!/bin/sh\n"
        f'printf \'%s \' "@G=${{GIT_CONFIG_GLOBAL-}}" "@A=${{GIT_ALTERNATE_OBJECT_DIRECTORIES+set}}" "$@" >> \'{log}\'\n'
        f"echo >> '{log}'\nexec '{real}' \"$@\"\n"
    )
    (folder / "git").chmod(0o755)
    monkeypatch.setenv("PATH", f"{folder}{os.pathsep}{os.environ['PATH']}")
    return log


def _calls(log: Path) -> list[list[str]]:
    return [line.split() for line in log.read_text().splitlines()]


_VIEW_COMMANDS = ("check-attr", "hash-object", "cat-file", "ls-tree")


def _command(call: list[str]) -> str:
    """The git command of a logged runner call: the first word after the runner's own and the forwarded `-c`
    settings, and git's own options before it (`--literal-pathspecs`)."""
    rest = call[call.index("core.fsmonitor=false") + 1 :]
    while rest[:1] == ["-c"] or rest[:1] == ["--literal-pathspecs"]:
        rest = rest[2:] if rest[0] == "-c" else rest[1:]
    return rest[0] if rest else ""


def _arguments(call: list[str]) -> list[str]:
    """The words after a logged call's command."""
    rest = call[call.index("core.fsmonitor=false") + 1 :]
    return rest[rest.index(_command(call)) + 1 :]


# bhn-gqey.4, section 2: every git command the check runs, each proven against git 2.34's source to read no index
# of the repository, convert no byte outside a throwaway view and write nowhere but the check's scratch folder:
# R1 config, R2 and R4 rev-parse, R3 check-ignore --no-index, R5 ls-tree, R6 cat-file blob, R7 and R8 hash-object
# --no-filters, V1 check-attr, V2 hash-object --path, V3 cat-file --filters, and `git version` (reads nothing).
_PROVEN = {
    "version",
    "config",
    "rev-parse",
    "check-ignore",
    "ls-tree",
    "cat-file",
    "hash-object",
    "check-attr",
}
_REV_PARSE = {
    "--show-prefix",
    "--show-toplevel",
    "--absolute-git-dir",
    "--git-common-dir",
    "--show-object-format",
    "--verify",
}


def _proven(call: list[str]) -> bool:
    """Whether one logged call is a row of the proven table, by its command and the options that decide it."""
    command, words = _command(call), _arguments(call)
    options = {word.split("=", 1)[0] for word in words if word.startswith("-")}
    if command == "rev-parse":
        return bool(options & _REV_PARSE) and "--shared-index-path" not in options
    if command == "check-ignore":
        return "--no-index" in options
    if command == "cat-file":
        return words[:1] == ["blob"] or "--filters" in options and "--path" in options
    if command == "hash-object":
        return "--no-filters" in options or ("--path" in options and "-w" in options)
    return command in _PROVEN


def test_the_gate_runs_only_the_proven_commands(
    project: Path, tmp_path: Path, own_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # bhn-gqey.4, invariant 1: `diff-files`, `ls-files` and `read-tree` read or wrote the real index, so the check
    # could run a filter or write the repository. Every stage runs here: a committed view, an LFS route, a record.
    (project / ".gitattributes").write_bytes(b"*.txt text\n")
    _set_up(project, SealedBinaries.lfs)
    _commit(project, ".gitattributes", *_TRACKED_TEXT[:2])
    log = _logged_git(tmp_path, monkeypatch)
    assert _track(project) == []
    assert _track(project, (f"{_RECORD}/model.py", f"{_V1}/outputs/part.step")) == []
    calls = _calls(log)
    assert calls and all("core.fsmonitor=false" in call for call in calls)  # each one through the runner
    assert {_command(call) for call in calls} == _PROVEN
    assert [call for call in calls if not _proven(call)] == []


def test_every_call_in_a_view_reads_neither_the_users_nor_the_system_configuration(
    project: Path, tmp_path: Path, own_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Round 4, ruling 1; round 5, ruling 1: each view's oracle gets the index build's isolated environment. Round
    # 6 switches Trace2 off, which this test used to watch, so the logging `git` reads the variable itself.
    _set_up(project, SealedBinaries.git)
    _commit(project, *_TRACKED_TEXT[:2])
    log = _logged_git(tmp_path, monkeypatch)
    assert _track(project) == []
    calls = [call for call in _calls(log) if "core.fsmonitor=false" in call]
    assert set(_VIEW_COMMANDS) <= {_command(call) for call in calls}  # they all ran
    assert {"check-ignore", "config"} <= {_command(call) for call in calls}
    isolated = [call for call in calls if _command(call) in _VIEW_COMMANDS]
    assert isolated and all(call[0] == f"@G={os.devnull}" for call in isolated)
    real = [call for call in calls if _command(call) in ("check-ignore", "config")]
    assert real and all(
        call[0] == "@G=" for call in real
    )  # these read the user's file, as the user's git does


@pytest.mark.parametrize("target", ["normalTarget", "perfTarget", "eventTarget"])
def test_no_trace2_target_writes_while_the_check_runs(
    project: Path, tmp_path: Path, own_home: Path, target: str
) -> None:
    # Round 6, finding 7 (git.py:328): a global Trace2 target wrote inside the repository during `rev-parse`.
    _set_up(project, SealedBinaries.git)
    _commit(project, *_TRACKED_TEXT[:2])
    trace = project / "trace-output"
    (own_home / ".gitconfig").write_text(f"[trace2]\n\t{target} = {trace}\n")
    assert _track(project) == []
    assert _track(project, (f"{_RECORD}/model.py",)) == []
    assert not trace.exists()
    assert _user_git(project, own_home, "rev-parse", "--show-toplevel").returncode == 0  # the proof
    assert trace.exists()


_MARKING_DRIVERS = {
    "filter": "[filter \"marker\"]\n\tclean = touch '{m}/clean'; cat\n\tsmudge = touch '{m}/smudge'; cat\n",
    "diff": "[diff \"marker\"]\n\ttextconv = touch '{m}/textconv'; cat\n",
    "merge": "[merge \"marker\"]\n\tdriver = touch '{m}/driver'; false\n",
}


@pytest.mark.parametrize("kind", list(_MARKING_DRIVERS))
def test_a_driver_from_the_users_configuration_is_refused_and_never_run(
    project: Path, tmp_path: Path, own_home: Path, kind: str
) -> None:
    # A `filter` driver refuses; a `diff` or `merge` one passes, as no command of the check runs it and neither
    # changes the bytes git stores (bhn-gqey.4, ruling 1). Neither runs.
    markers = tmp_path / "markers"
    markers.mkdir()
    (own_home / ".gitconfig").write_text(_MARKING_DRIVERS[kind].format(m=markers))
    _set_up(project, SealedBinaries.git)
    (project / ".git" / "info" / "attributes").write_bytes(f".benchhand/** {kind}=marker\n".encode())
    wanted = {kind} if kind == "filter" else set()
    assert _attributes(project) == wanted
    assert _attributes(project, (f"{_RECORD}/model.py",)) == wanted
    if kind != "filter":
        assert _track(project) == []
    assert list(markers.iterdir()) == []
    if kind != "merge":  # the proof: the user's own git runs it
        record = f"{_RECORD}/model.py"
        assert _user_git(project, own_home, "add", "--", record).returncode == 0
        (project / record).write_bytes(b"changed\n")
        assert _user_git(project, own_home, "diff", "--", record).returncode == 0
        assert list(markers.iterdir()) != []


def _staged_attributes(project: Path, data: bytes | None) -> None:
    """`.benchhand/.gitattributes` staged as `data`, or as a link when None."""
    managed = project / _MACHINE / GITATTRIBUTES
    managed.unlink()
    if data is None:
        managed.symlink_to("elsewhere")
    else:
        managed.write_bytes(data)
    assert _git(project, "add", "-f", "--", f"{_MACHINE}/{GITATTRIBUTES}").returncode == 0


_MANAGED_GIT = render_gitattributes(SealedBinaries.git)
_VARIANTS = {"a filter": _MANAGED_GIT + b"sealed/** filter=x\n", "a link": None}


@pytest.mark.usefixtures("own_home")
@pytest.mark.parametrize("where", ["index", "commit"])
@pytest.mark.parametrize("variant", list(_VARIANTS))
def test_a_different_managed_attributes_file_in_the_index_or_the_commit_is_judged(
    project: Path, where: str, variant: str
) -> None:
    # Round 3, P1 at oracle.py:227: an unconditional overlay hid what the index or the commit holds there.
    _set_up(project, SealedBinaries.git)
    _staged_attributes(project, _VARIANTS[variant])
    if where == "commit":
        _commit(project, f"{_MACHINE}/{GITATTRIBUTES}")
    (project / _MACHINE / GITATTRIBUTES).unlink()
    _restore(project, SealedBinaries.git)  # the working tree holds the managed content again
    if where == "commit":
        assert _git(project, "add", "--", f"{_MACHINE}/{GITATTRIBUTES}").returncode == 0  # the index does too
    assert IGNORES_CONVERTED in _codes(project)
    assert IGNORES_CONVERTED in _codes(project, (f"{_RECORD}/model.py",))
    if variant == "a filter":
        assert any("`filter`" in message for _, message in _track(project))


@pytest.mark.usefixtures("own_home")
def test_a_different_managed_file_in_the_index_is_judged_without_the_working_trees_files(
    project: Path, tmp_path: Path
) -> None:
    # Round 6, finding 1: the prospective view reads the index's files alone, as a fresh checkout of the commit
    # the seal makes does, with no working-tree fallback. Only the untracked top-level `* -text` keeps the bytes in
    # every view this working tree reads; overlaying the index's own managed file (round 4's mutation) hid that.
    _set_up(project, SealedBinaries.git)
    _staged_attributes(project, b"sealed/** eol=crlf\n")
    (project / _MACHINE / GITATTRIBUTES).unlink()
    _restore(project, SealedBinaries.git)  # the working tree holds the managed content again
    (project / GITATTRIBUTES).write_bytes(b"* -text\n")  # never staged
    record = f"{_RECORD}/model.py"
    assert _only(project, None, "differ between the working tree, the index") == (IGNORES_CONVERTED,)
    assert _only(project, (record,), "differ between the working tree, the index") == (IGNORES_CONVERTED,)
    _plant(project, record, b"a\nb\n")  # the failure this prevents: a clone of that commit writes CRLF
    assert _git(project, "add", "-f", "--", record).returncode == 0
    identity = ["-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    assert _git(project, *identity, "commit", "-q", "-m", "seal").returncode == 0
    assert _stored(project, record) == b"a\nb\n"
    clone = tmp_path / "clone"
    cloned = subprocess.run(["git", "clone", "-q", str(project), str(clone)], env=_GIT_ENV, check=False)
    assert cloned.returncode == 0
    assert (clone / record).read_bytes() == b"a\r\nb\r\n"


@pytest.mark.usefixtures("own_home")
@pytest.mark.parametrize("where", ["index", "commit"])
@pytest.mark.parametrize(
    "data", [_MANAGED_GIT + b"\n", _MANAGED_GIT.replace(b"\n", b"\r\n")], ids=["trailing newline", "CRLF"]
)
def test_a_managed_attributes_file_with_other_bytes_but_the_same_rules_is_judged_as_git_reads_it(
    project: Path, where: str, data: bytes
) -> None:
    # Not byte for byte the managed content, so git's own reading of it is judged; git reads the same rules from
    # it (it drops a line's CR), so it passes. No overlay could tell this case apart: it guards that it passes.
    _set_up(project, SealedBinaries.git)
    _staged_attributes(project, data)
    if where == "commit":
        _commit(project, f"{_MACHINE}/{GITATTRIBUTES}")
    _restore(project, SealedBinaries.git)
    # Final round, F1: the restored managed file isn't the index's bytes, so it is refused until it is added.
    assert _only(project, None, _STALE) == (IGNORES_SHADOWED,)
    assert _git(project, "add", "--", f"{_MACHINE}/{GITATTRIBUTES}").returncode == 0
    assert _track(project) == []


@pytest.mark.usefixtures("own_home")
@pytest.mark.parametrize("choice", _CHOICES)
def test_a_managed_attributes_file_absent_from_or_identical_in_the_index_and_commit_passes(
    project: Path, choice: SealedBinaries
) -> None:
    _set_up(project, choice)
    assert _track(project) == []  # absent from both: added at its managed content
    assert _git(project, "add", "--", *_TRACKED_TEXT[:2]).returncode == 0
    assert _track(project) == []  # identical in the index
    _commit(project, *_TRACKED_TEXT[:2])
    assert _track(project) == []  # identical in both


@pytest.mark.usefixtures("own_home")
@pytest.mark.parametrize(
    ("choice", "planned"),
    [
        (SealedBinaries.ignored, f"{_V1}/outputs/part.step"),
        (None, f"{_V1}/outputs/part.png"),
        (SealedBinaries.git, f"{_V1}/blob.bin"),
        (SealedBinaries.lfs, f"{_V1}/outputs/part.kicad_pcb"),
    ],
)
def test_a_planned_file_the_managed_ignore_file_ignores_is_refused(
    project: Path, choice: SealedBinaries | None, planned: str
) -> None:
    # Round 3, P1 at ignores.py:543: git would leave the planned file out of the commit after the check passed.
    _set_up(project, choice)
    _plant(project, planned)
    assert _track(project) == []  # setup's walk: the managed file ignores it on purpose
    assert _only(project, (planned,), "ignores a file the version must track") == (IGNORES_SHADOWED,)
    assert _git(project, "add", "--", _MACHINE).returncode == 0  # the failure this prevents
    assert planned not in _git(project, "ls-files", "--", _MACHINE).stdout.splitlines()


@pytest.mark.usefixtures("own_home")
@pytest.mark.parametrize("choice", [SealedBinaries.git, SealedBinaries.lfs])
def test_a_planned_file_the_managed_ignore_file_tracks_passes(project: Path, choice: SealedBinaries) -> None:
    _set_up(project, choice)
    assert _track(project, (f"{_V1}/outputs/part.step", f"{_RECORD}/blob.bin", f"{_V1}/manifest.json")) == []


_DOTGIT = [".GIT", ".Git", "git~1", "GIT~1", ".git.", ".git ", ".git. .", ".g\u200cit", "\ufeff.GIT"]


@pytest.mark.usefixtures("own_home")
@pytest.mark.parametrize("name", _DOTGIT)
def test_a_planned_path_through_any_spelling_of_git_is_refused(project: Path, name: str) -> None:
    # Round 3, P1 at ignores.py:712: planned paths skipped the boundary check.
    _set_up(project, SealedBinaries.git)
    assert _only(project, (f"{_RECORD}/{name}/config",), _BOUNDARY) == (IGNORES_SHADOWED,)
    assert _only(project, (f"{_RECORD}/deep/{name}",), _BOUNDARY) == (IGNORES_SHADOWED,)


@pytest.mark.usefixtures("own_home")
@pytest.mark.parametrize("kind", ["folder", "file"])
@pytest.mark.parametrize("name", _DOTGIT)
def test_an_existing_entry_of_any_spelling_of_git_is_refused(project: Path, name: str, kind: str) -> None:
    # Round 3, P1 at ignores.py:772: the walk compared `.git` case for case, unlike git's reserved-name check.
    _set_up(project, SealedBinaries.git)
    entry = project / _RECORD / name
    if kind == "folder":
        entry.mkdir()
        (entry / "config").write_bytes(b"[core]\n")
    else:
        entry.write_text("gitdir: ../../../elsewhere\n")
    assert _only(project, None, _BOUNDARY) == (IGNORES_SHADOWED,)
    assert _only(project, (f"{_RECORD}/model.py",), _BOUNDARY) == (IGNORES_SHADOWED,)
    if (
        name == ".GIT" and kind == "folder"
    ):  # the failure this prevents: git won't stage the path at `git add`
        _git(project, "add", "--", f"{_RECORD}/{name}/config")  # its exit status proves nothing (round 4, P2)
        assert _git(project, "ls-files", "--", f"{_RECORD}/{name}").stdout == ""
        _plant(project, f"{_RECORD}/plain/config", b"[core]\n")  # the same call stages an ordinary path
        assert _git(project, "add", "--", f"{_RECORD}/plain/config").returncode == 0
        assert _git(project, "ls-files", "--", f"{_RECORD}/plain").stdout == f"{_RECORD}/plain/config\n"


@pytest.mark.usefixtures("own_home")
@pytest.mark.parametrize("name", [".github", "git~2", "..git", "git", ".gitx", "x.git"])
def test_a_name_git_doesnt_take_for_git_passes(project: Path, name: str) -> None:
    _set_up(project, SealedBinaries.git)
    _plant(project, f"{_RECORD}/{name}/part.json", b"{}\n")
    assert _track(project) == []
    assert _track(project, (f"{_RECORD}/{name}/part.json",)) == []


_ROUTE = f"{_V1}/outputs/part.step"


def test_the_managed_lfs_route_never_enters_the_oracle_and_runs_no_driver(
    project: Path, tmp_path: Path, own_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Round 3, P2 at ignores.py:678: the exempt route entered the oracle, with its drivers switched off.
    markers = tmp_path / "markers"
    markers.mkdir()
    drivers = f"[filter \"lfs\"]\n\tclean = touch '{markers}/clean'; cat\n\tsmudge = touch '{markers}/smudge'; cat\n"
    (own_home / ".gitconfig").write_text(drivers + "\trequired = true\n")
    _set_up(project, SealedBinaries.lfs)
    log = _logged_git(tmp_path, monkeypatch)
    routed = [f"--path={path}" for path in _GENERATED]
    assert _track(project) == []
    assert _track(project, (_ROUTE, f"{_RECORD}/model.py")) == []
    assert list(markers.iterdir()) == []
    calls = _calls(log)
    assert any(f"--path={_RECORD}/model.py" in call for call in calls)  # the oracle ran on the rest
    assert [call for call in calls if any(path in call for path in routed)] == []
    assert _user_git(project, own_home, "add", "--", _ROUTE).returncode == 0  # the proof: git runs it
    assert [path.name for path in markers.iterdir()] == ["clean"]


@pytest.mark.usefixtures("own_home")
@pytest.mark.parametrize(
    ("line", "named"),
    [
        # bhn-gqey.2, invariant 4: `*.step` also gives a record snapshot's `.step` a driver, which refuses before
        # any route probe view is built, so the route's `text` is never reached. The anchored lines below are.
        # bhn-gqey.4, ruling 1: `diff` and `merge` are never named; a line of them alone passes.
        (b"*.step filter=lfs diff=lfs merge=lfs -text\n", {"filter"}),
        (f"/{_ROUTE} filter=lfs diff=lfs merge=lfs -text\n".encode(), {"filter", "text"}),
        (b"*.step merge=lfs\n", set()),
        (b"*.step diff=lfs\n", set()),
        (b"*.step -text\n", {"text"}),
        (b"*.step text=unset\n", {"text"}),
        (b"*.step lfsy\n", {"filter"}),
        (f"/{_ROUTE} lfsy\n".encode(), {"filter", "text"}),
    ],
)
def test_the_lfs_values_from_any_other_source_on_the_route_are_refused(
    project: Path, line: bytes, named: set[str]
) -> None:
    # Lead clarification, round 4: exempt only where the managed line itself gives them, byte for byte.
    (project / ".gitattributes").write_bytes(b"[attr]lfsy filter=lfs diff=lfs merge=lfs -text\n")
    assert _git(project, "add", "--", ".gitattributes").returncode == 0  # the macro, in every view
    _set_up(project, SealedBinaries.lfs)
    assert _track(project) == []
    (project / ".git" / "info" / "attributes").write_bytes(line)
    assert _attr(project, _ROUTE, "filter") == "lfs"  # git's answer is the managed line's
    assert _attributes(project) == named
    assert _attributes(project, (_ROUTE,)) == named
    if not named:
        assert _track(project) == _track(project, (_ROUTE,)) == []


@pytest.mark.usefixtures("own_home")
@pytest.mark.parametrize("choice", _CHOICES)
@pytest.mark.parametrize(
    "relative", [f"{_RECORD}/mesh.stl", f"{_V1}/manifest.json", f"{_V1}/outputs/part.step"]
)
def test_the_lfs_diff_and_merge_values_pass_on_and_off_the_route(
    project: Path, tmp_path: Path, choice: SealedBinaries, relative: str
) -> None:
    # bhn-gqey.4, ruling 1: a `diff` or `merge` driver changes no stored byte and no command of the check runs one,
    # so neither refuses, off the route or on it; and neither runs (a marking `lfs` driver of each kind).
    _set_up(project, choice)
    markers = tmp_path / "markers"
    markers.mkdir()
    for kind, key in (("diff", "textconv"), ("merge", "driver")):
        assert _git(project, "config", f"{kind}.lfs.{key}", f"touch '{markers}/{kind}'; cat").returncode == 0
    (project / ".git" / "info" / "attributes").write_bytes(f"/{relative} diff=lfs merge=lfs\n".encode())
    assert _attr(project, relative, "merge") == "lfs"
    assert _track(project) == []
    if choice is SealedBinaries.ignored and relative.endswith(".step"):
        # The managed file ignores the planned binary, which refuses for that alone.
        assert _codes(project, (relative,)) == {IGNORES_SHADOWED}
    else:
        assert _track(project, (relative,)) == []
    assert list(markers.iterdir()) == []


@pytest.mark.usefixtures("own_home")
def test_a_link_on_the_managed_lfs_route_is_refused(project: Path, tmp_path: Path) -> None:
    target = tmp_path / "target.png"
    target.write_bytes(b"png\n")
    _set_up(project, SealedBinaries.lfs)
    (project / _V1 / "outputs" / "linked.png").symlink_to(target)  # git would store the link, not the bytes
    assert _only(project, None, "is a link or not a regular file") == (IGNORES_CONVERTED,)
    assert _only(project, (f"{_V1}/outputs/linked.png",), "is a link") == (IGNORES_CONVERTED,)


# --- round 5: each view's own bytes, no fetch, one alias key, LFS provenance in every view, first setup -------


@pytest.mark.parametrize(
    ("worktree", "committed"),
    [(b"-text", b"text=unset"), (b"text=unset", b"-text")],
    ids=["tree-unset", "tree-string"],
)
def test_text_spellings_check_attr_prints_alike_are_judged_by_each_views_bytes(
    project: Path, own_home: Path, worktree: bytes, committed: bytes
) -> None:
    # Round 4, P1 at oracle.py:348 and ignores.py:791: `check-attr` prints `unset` for both, and `cat-file
    # --filters` reads the working tree's attributes first, so a checkout's CRLF conversion went unseen.
    (own_home / ".gitconfig").write_text("[core]\n\tautocrlf = true\n")
    _set_up(project, SealedBinaries.git)
    root_attributes = project / ".gitattributes"
    root_attributes.write_bytes(b"[attr]recordtext " + committed + b"\n")
    _commit(project, ".gitattributes")  # the index and HEAD hold `committed`
    root_attributes.write_bytes(b"[attr]recordtext " + worktree + b"\n")  # the working tree the other
    (project / ".git" / "info" / "attributes").write_bytes(b".benchhand/sealed/** recordtext\n")
    assert _attr(project, f"{_RECORD}/model.py", "text") == "unset"  # git's text can't tell them apart
    fragment = "differ between" if worktree == b"-text" else "leaves `text` unspecified"
    assert _only(project, None, fragment) == (IGNORES_CONVERTED,)
    assert _only(project, (f"{_RECORD}/model.py",), fragment) == (IGNORES_CONVERTED,)
    if worktree == b"-text":  # the failure this prevents: checkin keeps LF, a clone's checkout writes CRLF
        record = f"{_RECORD}/model.py"
        _plant(project, record, b"a\nb\n")
        assert _git(project, "-c", "core.autocrlf=true", "add", "--", record).returncode == 0
        assert _stored(project, record) == b"a\nb\n"
        _commit(project, record, *_TRACKED_TEXT[:2])
        clone = project.parent / "clone"
        cloned = subprocess.run(["git", "clone", "-q", str(project), str(clone)], env=_GIT_ENV, check=False)
        assert cloned.returncode == 0
        (clone / ".git" / "info" / "attributes").write_bytes(b".benchhand/sealed/** recordtext\n")
        (clone / record).unlink()
        assert _git(clone, "-c", "core.autocrlf=true", "checkout", "--", record).returncode == 0
        assert (clone / record).read_bytes() == b"a\r\nb\r\n"


@pytest.mark.parametrize("setting", ["autocrlf = true", "autocrlf"], ids=["true", "no value"])
def test_the_users_line_ending_setting_reaches_every_isolated_call(
    project: Path, tmp_path: Path, own_home: Path, monkeypatch: pytest.MonkeyPatch, setting: str
) -> None:
    # Lead ruling H3, kept under round 5's isolation by passing the user's settings in. A key with no value is
    # true, and is passed as one.
    _set_up(project, SealedBinaries.git)
    (project / ".git" / "info" / "attributes").write_bytes(b".benchhand/sealed/** !text\n")
    assert _track(project) == []  # no line-ending setting yet: git keeps the bytes
    (own_home / ".gitconfig").write_text(f"[core]\n\t{setting}\n")
    log = _logged_git(tmp_path, monkeypatch)
    assert _track(project) == [(IGNORES_CONVERTED, _LINE_ENDINGS_MESSAGE)]
    passed = "core.autocrlf=true" if "=" in setting else "core.autocrlf"
    isolated = [call for call in _calls(log) if {"check-attr", "hash-object", "cat-file"} & set(call)]
    in_views = [
        call for call in isolated if "check-attr" in call or any(arg.startswith("--path=") for arg in call)
    ]
    assert in_views and all(passed in call for call in in_views)
    record, _ = _crlf_record(project)  # the failure this prevents; _GIT_ENV hides the user's file, so pass it
    assert _git(project, "-c", "core.autocrlf=true", "add", "--", record).returncode == 0
    assert _stored(project, record) == b"a\nb\n"


@pytest.mark.usefixtures("own_home")
def test_an_encoding_that_keeps_ascii_is_refused_for_a_planned_file(project: Path) -> None:
    # A planned file isn't on disk yet, so the gate must refuse before the seal writes it (round 6, finding 9): an
    # encoding that keeps ASCII (ISO-8859-1) still changes non-ASCII UTF-8, and no sentinel stands in for the
    # planned bytes (finding 4).
    _set_up(project, SealedBinaries.git)
    (project / ".git" / "info" / "attributes").write_bytes(b"*.txt working-tree-encoding=ISO-8859-1\n")
    planned = f"{_RECORD}/notes.txt"
    assert not (project / planned).exists()
    refused = check_tracking(ProjectLayout(project), (planned,))  # the gate, as the seal calls it
    assert [(finding.code, "`working-tree-encoding`" in finding.message) for finding in refused] == [
        (IGNORES_CONVERTED, True)
    ]
    assert not (project / planned).exists()
    data = "r\u00e9sum\u00e9\n".encode()  # the failure this prevents: git stores other bytes
    _plant(project, planned, data)
    assert _git(project, "add", "--", planned).returncode == 0
    assert _stored(project, planned) != data


@pytest.mark.usefixtures("own_home")
@pytest.mark.parametrize("where", ["index", "commit"])
def test_an_encoding_only_another_views_checkout_applies_is_refused(project: Path, where: str) -> None:
    # The working tree's macro keeps the bytes; the index's (or HEAD's) re-encodes them at checkout only (`git
    # hash-object` keeps bytes it can't read as UTF-16, which needs a BOM), so only that view's checkout oracle
    # sees it.
    _set_up(project, SealedBinaries.git)
    root_attributes = project / ".gitattributes"
    root_attributes.write_bytes(b"[attr]encodeme working-tree-encoding=UTF-16\n")
    if where == "commit":
        _commit(project, ".gitattributes")
    else:
        assert _git(project, "add", "--", ".gitattributes").returncode == 0
    root_attributes.write_bytes(b"[attr]encodeme -text\n")
    if where == "commit":
        assert _git(project, "add", "--", ".gitattributes").returncode == 0  # only HEAD encodes
    (project / ".git" / "info" / "attributes").write_bytes(b".benchhand/sealed/** encodeme\n")
    # Round 6: a planned file isn't on disk, so the encoding that view sets refuses outright (no sentinel stands
    # in for its bytes); before, the other view's checkout oracle refused it as views that differ.
    assert _only(project, (f"{_RECORD}/new.json",), "`working-tree-encoding`") == (IGNORES_CONVERTED,)


def _upload_marker(clone: Path, tmp_path: Path) -> Path:
    """`remote.origin.uploadpack` set to a script that leaves a marker, then serves: any fetch leaves it."""
    fetched = tmp_path / "fetched"
    script = tmp_path / "upload-pack"
    script.write_text(f"#!/bin/sh\ntouch '{fetched}'\nexec git upload-pack \"$@\"\n")
    script.chmod(0o755)
    assert _git(clone, "config", "remote.origin.uploadpack", str(script)).returncode == 0
    return fetched


def _server(tmp_path: Path) -> Path:
    server = tmp_path / "server"
    server.mkdir()
    assert _git(server, "init", "-q").returncode == 0
    (server / ".gitattributes").write_bytes(b"*.txt text\n")
    (server / "a.txt").write_bytes(b"a\n")
    _commit(server, ".gitattributes", "a.txt")
    (server / "a.txt").write_bytes(b"b\n")
    _commit(server, "a.txt")
    assert _git(server, "config", "uploadpack.allowFilter", "true").returncode == 0
    return server


def _cloned(tmp_path: Path, *options: str) -> Path:
    clone = tmp_path / "clone"
    url = f"file://{_server(tmp_path)}"
    found = subprocess.run(["git", "clone", "-q", *options, url, str(clone)], env=_GIT_ENV, check=False)
    assert found.returncode == 0
    return clone


_PARTIAL_KEYS = ("extensions.partialclone", "remote.origin.promisor", "remote.origin.partialclonefilter")
_PARTIAL_MESSAGE = (
    "This repository is a partial clone or names a promisor remote, and this git is older than 2.45, so reading an "
    "object it lacks would start a fetch. The check reads no object here, so nothing may be tracked."
)
_MISSING = "Git couldn't read an object the check must read"
_PARTIAL_ACTION = (
    "Upgrade git to 2.45 or later, with which the check stops git from fetching and judges the clone, or re-clone "
    "the repository without --filter. Then try again."
)


def _index_without_blobs(clone: Path) -> None:
    """HEAD's tree as the index, from the trees alone: git 2.34's `read-tree HEAD` fetches blobs a partial clone
    lacks (2.39 and later don't), so the index is fed from `ls-tree`, which reads no blob."""
    listing = _git(clone, "ls-tree", "-r", "HEAD")
    assert listing.returncode == 0
    fed = subprocess.run(
        ["git", "-C", str(clone), "update-index", "--index-info"],
        input=listing.stdout,
        capture_output=True,
        text=True,
        env=_GIT_ENV,
        check=False,
    )
    assert fed.returncode == 0
    missing = _git(clone, "rev-list", "--objects", "--missing=print", "HEAD")
    assert any(line.startswith("?") for line in missing.stdout.splitlines())  # nothing was fetched


def _only_marker(clone: Path, marker: str) -> None:
    """The partial clone with every promisor marker gone but `marker` (a filtered clone of git 2.39 sets
    `extensions.partialClone`; a later git names the promisor remote alone)."""
    for key in _PARTIAL_KEYS:
        assert _git(clone, "config", "--unset-all", key).returncode in (0, 5)  # 5: it wasn't set
    if marker in _PARTIAL_KEYS:
        value = {"remote.origin.promisor": "true", "remote.origin.partialclonefilter": "blob:none"}
        assert _git(clone, "config", marker, value.get(marker, "origin")).returncode == 0
    packs = clone / ".git" / "objects" / "pack"
    if marker != "pack":
        for pack in packs.glob("*.promisor"):
            pack.unlink()
    assert sorted(path.suffix for path in packs.iterdir()).count(".promisor") == (marker == "pack")
    if marker == "info":
        (clone / ".git" / "objects" / "info" / "promisor").write_bytes(b"")


@pytest.mark.parametrize("marker", [*_PARTIAL_KEYS, "pack", "info"])
def test_a_partial_clone_never_fetches_and_lacking_an_object_is_refused(
    tmp_path: Path, own_home: Path, marker: str
) -> None:
    # Round 4, P1 at oracle.py:198: reading an indexed attributes blob the clone lacks starts a fetch, which runs
    # the configured transport and writes the object store. bhn-gqey.4, ruling 9: git 2.45 and later honour
    # GIT_NO_LAZY_FETCH, which the runner sets, so there the clone is judged, and the blob it lacks refuses; an
    # older git is refused before any object is read.
    clone = _cloned(tmp_path, "--filter=blob:none", "--no-checkout")
    _index_without_blobs(clone)  # the index names blobs the clone lacks
    fetched = _upload_marker(clone, tmp_path)
    _only_marker(clone, marker)
    _restore(clone, SealedBinaries.git)
    if _git_at_least(2, 45):
        assert _only(clone, None, _MISSING) == (IGNORES_SHADOWED,)
        assert _only(clone, (f"{_RECORD}/model.py",), _MISSING) == (IGNORES_SHADOWED,)
    else:
        assert _track(clone) == [(IGNORES_SHADOWED, _PARTIAL_MESSAGE)]
        assert _track(clone, (f"{_RECORD}/model.py",)) == [(IGNORES_SHADOWED, _PARTIAL_MESSAGE)]
    assert not fetched.exists()
    if marker in _PARTIAL_KEYS[:2]:  # the proof: a read of that blob fetches, running the configured command
        assert _user_git(clone, own_home, "cat-file", "-p", "HEAD:.gitattributes").returncode == 0
        assert fetched.exists()


def test_a_checked_out_partial_clone_passes_where_git_cant_fetch(tmp_path: Path, own_home: Path) -> None:
    # Ruling 9: with every blob the check reads present, a partial clone passes under git 2.45 and later.
    clone = _cloned(tmp_path, "--filter=blob:none")
    fetched = _upload_marker(clone, tmp_path)
    _restore(clone, SealedBinaries.git)
    if _git_at_least(2, 45):
        assert _track(clone) == []
        assert _track(clone, (f"{_RECORD}/model.py",)) == []
    else:
        assert _track(clone) == [(IGNORES_SHADOWED, _PARTIAL_MESSAGE)]
    assert not fetched.exists()


def test_a_shallow_clone_passes_and_nothing_is_fetched(tmp_path: Path, own_home: Path) -> None:
    # bhn-gqey.4, ruling 8: the check walks no history, so a depth-1 clone passes.
    clone = _cloned(tmp_path, "--depth", "1")
    fetched = _upload_marker(clone, tmp_path)
    assert (clone / ".git" / "shallow").exists()
    _restore(clone, SealedBinaries.git)
    assert _track(clone) == []
    assert _track(clone, (f"{_RECORD}/model.py",)) == []
    assert not fetched.exists()
    assert (
        _user_git(clone, own_home, "log", "-q", "--format=%H").stdout.count("\n") == 1
    )  # history is missing


def test_a_shallow_clone_that_lacks_an_object_the_check_reads_is_refused(
    tmp_path: Path, own_home: Path
) -> None:
    # Ruling 8: a missing object refuses with a fixed finding. Here the committed `.gitattributes` blob is gone.
    clone = _cloned(tmp_path, "--depth", "1")
    _restore(clone, SealedBinaries.git)
    blob = _git(clone, "rev-parse", "HEAD:.gitattributes").stdout.strip()
    _drop_object(clone, blob)
    assert _git(clone, "cat-file", "-e", blob).returncode != 0
    assert _only(clone, None, _MISSING) == (IGNORES_SHADOWED,)


def _drop_object(repo: Path, blob: str) -> None:
    """Every object of `repo` but `blob`, repacked without it."""
    listed = _git(repo, "cat-file", "--batch-all-objects", "--batch-check=%(objectname)").stdout.split()
    keep = "".join(f"{name}\n" for name in listed if name != blob)
    packs = repo / ".git" / "objects" / "pack"
    old = list(packs.iterdir())
    made = subprocess.run(
        ["git", "-C", str(repo), "pack-objects", "-q", str(packs / "kept")],
        input=keep,
        capture_output=True,
        text=True,
        env=_GIT_ENV,
        check=True,
    )
    assert made.stdout.strip()
    for path in old:
        path.unlink()


_ALIAS = "differ only in letter case or Unicode normalisation"


@pytest.mark.usefixtures("own_home")
@pytest.mark.parametrize(
    "names",
    [
        ("A.txt", "a.txt"),
        ("Stra\u00dfe.json", "STRASSE.json"),
        ("r\u00e9sum\u00e9.md", "re\u0301sume\u0301.md"),
        ("re\u0301sume\u0301.md", "r\u00e9sum\u00e9.md"),
        ("Sub/a.json", "sub/b.json"),
    ],
    ids=["case", "casefold", "nfc-nfd", "nfd-nfc", "folder"],
)
def test_planned_names_that_alias_each_other_are_refused(project: Path, names: tuple[str, str]) -> None:
    # Round 4, P1 at ignores.py:827: on macOS or Windows only one of the two reaches git.
    _set_up(project, SealedBinaries.git)
    planned = tuple(f"{_RECORD}/{name}" for name in names)
    assert _only(project, planned, _ALIAS) == (IGNORES_SHADOWED,)
    assert _track(project, planned[:1]) == []  # either alone passes
    assert _track(project, planned[1:]) == []


@pytest.mark.usefixtures("own_home")
@pytest.mark.parametrize("where", ["index", "disk"])
@pytest.mark.parametrize(
    ("existing", "planned"),
    [
        ("Model.py", "model.py"),
        ("r\u00e9sum\u00e9.md", "re\u0301sume\u0301.md"),
        ("re\u0301sume\u0301.md", "r\u00e9sum\u00e9.md"),
    ],
    ids=["case", "nfc-nfd", "nfd-nfc"],
)
def test_a_planned_name_that_aliases_an_existing_entry_is_refused(
    project: Path, where: str, existing: str, planned: str
) -> None:
    _set_up(project, SealedBinaries.git)
    _plant(project, f"{_RECORD}/other/{existing}")
    if where == "index":
        assert _git(project, "add", "--", f"{_RECORD}/other/{existing}").returncode == 0
        (project / _RECORD / "other" / existing).unlink()
    assert _track(project, (f"{_RECORD}/other/{existing}",)) == []  # the same name is the same file
    assert _only(project, (f"{_RECORD}/other/{planned}",), _ALIAS) == (IGNORES_SHADOWED,)


@pytest.mark.usefixtures("own_home")
@pytest.mark.parametrize(
    ("relative", "code"),
    [
        (f"{_RECORD}/.GITIGNORE", IGNORES_SHADOWED),
        (f"{_MACHINE}/sealed/.GitAttributes", IGNORES_CONVERTED),
        (".BenchHand/sealed/.gitattributes", IGNORES_CONVERTED),
    ],
)
def test_a_rule_file_in_another_case_is_refused(project: Path, relative: str, code: str) -> None:
    # Git on a file system that folds case opens `.GITIGNORE` for `.gitignore`, and `.BenchHand/` is `.benchhand/`.
    _set_up(project, SealedBinaries.git)
    _plant(project, relative, b"# nothing yet\n")
    assert _git(project, "add", "-f", "--", relative).returncode == 0
    (project / relative).unlink()  # in the index alone
    assert code in _codes(project)
    assert code in _codes(project, (f"{_RECORD}/model.py",))


_REWORDED_LFS = render_gitattributes(SealedBinaries.lfs).replace(b" filter=lfs", b"\tfilter=lfs")


@pytest.mark.usefixtures("own_home")
@pytest.mark.parametrize(
    ("where", "source"), [("commit", "another file"), ("commit", "reworded"), ("index", "reworded")]
)
def test_the_lfs_route_needs_the_managed_lfs_lines_in_every_view(
    project: Path, where: str, source: str
) -> None:
    # Round 4, P2 at ignores.py:773: provenance was read from the index alone. Here one view lacks the managed
    # LFS lines byte for byte, yet gives the same values: from a HEAD-only file below `sealed/`, or reworded.
    managed = f"{_MACHINE}/{GITATTRIBUTES}"
    if source == "another file":  # HEAD: the `git` choice's file, and the LFS values from below it
        _set_up(project, SealedBinaries.git)
        below = f"{_MACHINE}/sealed/{GITATTRIBUTES}"
        _plant(project, below, b"versions/*/outputs/*.step filter=lfs diff=lfs merge=lfs -text\n")
        assert _git(project, "add", "-f", "--", below).returncode == 0
        _commit(project, managed)
        assert _git(project, "rm", "-q", "--cached", "--", below).returncode == 0
        (project / below).unlink()
    else:
        _set_up(project, SealedBinaries.lfs)
        if where == "index":
            _commit(project, managed)  # HEAD holds the managed lines
        (project / managed).write_bytes(_REWORDED_LFS)
        assert _git(project, "add", "--", managed).returncode == 0
        if where == "commit":
            _commit(project, managed)
    _restore(project, SealedBinaries.lfs)  # the working tree holds the managed lines
    if where == "commit":
        assert _git(project, "add", "--", managed).returncode == 0  # and so does the index
    assert _attributes(project, (_ROUTE,)) == {"filter"}
    assert _attributes(project) == {"filter"}


@pytest.mark.usefixtures("own_home")
def test_a_linked_attributes_file_above_the_machine_folder_is_refused(project: Path, tmp_path: Path) -> None:
    elsewhere = tmp_path / "elsewhere"
    elsewhere.write_bytes(b"* text eol=crlf\n")
    _set_up(project, SealedBinaries.git)
    (project / ".gitattributes").symlink_to(elsewhere)
    assert _only(project, None, "is a link, in conflict, marked") == (IGNORES_CONVERTED,)


@pytest.mark.usefixtures("own_home")
def test_a_setting_the_views_cant_reproduce_is_refused(project: Path) -> None:
    _set_up(project, SealedBinaries.git)
    assert _git(project, "config", "core.attributesFile", "relative/attributes").returncode == 0
    assert _only(project, None, "names a relative path") == (IGNORES_CONVERTED,)


def _sparse(project: Path, *patterns: str) -> None:
    """A sparse checkout (non-cone) of `patterns`, which marks every other index entry skip-worktree."""
    assert _git(project, "config", "core.sparseCheckout", "true").returncode == 0
    (project / ".git" / "info" / "sparse-checkout").write_text("".join(f"{line}\n" for line in patterns))
    assert _git(project, "read-tree", "-mu", "HEAD").returncode == 0


def _skipped(project: Path) -> set[str]:
    listed = _git(project, "ls-files", "-t").stdout.splitlines()
    return {line[2:] for line in listed if line.startswith("S ")}


@pytest.mark.usefixtures("own_home")
def test_a_sparse_checkout_passes_while_no_path_the_check_needs_is_skipped(project: Path) -> None:
    # bhn-gqey.4, ruling 7: a sparse checkout refused as a whole. Now it refuses only where a skip-worktree entry
    # is a path the check needs: a `.gitattributes` git reads for a record file, or anything below .benchhand/.
    _set_up(project, SealedBinaries.git)
    _plant(project, "docs/.gitattributes", b"* text eol=crlf\n")
    _plant(project, "docs/guide.md", b"guide\n")
    _commit(project, "docs/.gitattributes", "docs/guide.md", *_TRACKED_TEXT[:2])
    _sparse(project, "/*", "!/docs/")
    assert _skipped(project) == {"docs/.gitattributes", "docs/guide.md"}
    assert _track(project) == []
    assert _track(project, (f"{_RECORD}/model.py",)) == []


_FOLDED = "sparse index folds a folder the check needs"


def _sparse_index(project: Path, folder: str) -> list[bytes]:
    """A cone-mode sparse checkout of `folder` with a sparse index; the index's sparse-directory entries."""
    args = ("sparse-checkout", "set", "--cone", "--sparse-index", folder)
    assert _git(project, *args).returncode == 0
    index = read_index(project / ".git", 20)
    assert index.sparse
    return list(index.sparse_directories())


@pytest.mark.usefixtures("own_home")
def test_a_sparse_index_that_folds_only_unrelated_paths_passes(project: Path) -> None:
    # bhn-gqey.4 final round, P2-3: a sparse index is judged per path. A folder it folds that holds no path the
    # check needs, even one with a `.gitattributes`, is no matter.
    if not _git_at_least(2, 37):
        pytest.skip("cone-mode sparse index needs git 2.37's sparse-checkout set --sparse-index")
    _set_up(project, SealedBinaries.git)
    _plant(project, "docs/.gitattributes", b"* text eol=crlf\n")
    _plant(project, "docs/guide.md", b"guide\n")
    _commit(project, "docs/.gitattributes", "docs/guide.md", *_TRACKED_TEXT[:2])
    assert b"docs/" in _sparse_index(project, _MACHINE)
    assert _track(project) == []
    assert _track(project, (f"{_RECORD}/model.py",)) == []


@pytest.mark.usefixtures("own_home")
def test_a_planned_path_under_a_sparse_directory_is_refused(project: Path) -> None:
    # The other side: the project's own folder is folded into a sparse-directory entry above .benchhand/, so git
    # add would leave a planned record file out.
    if not _git_at_least(2, 37):
        pytest.skip("cone-mode sparse index needs git 2.37's sparse-checkout set --sparse-index")
    project = project / "sub"
    project.mkdir()
    _set_up(project, SealedBinaries.git)
    _plant(project.parent, "docs/guide.md", b"guide\n")
    _commit(project.parent, "docs/guide.md", *(f"sub/{path}" for path in _TRACKED_TEXT[:2]))
    assert b"sub/" in _sparse_index(project.parent, "docs")
    _restore(project, SealedBinaries.git)
    record = f"{_RECORD}/model.py"
    found = _track(project, (record,))
    assert (IGNORES_SHADOWED, next(message for _, message in found if _FOLDED in message)) in found
    assert any(_FOLDED in message for _, message in _track(project))


@pytest.mark.usefixtures("own_home")
@pytest.mark.parametrize(
    ("skipped", "fragment", "code"),
    [
        (".gitattributes", "is a link, in conflict, marked", IGNORES_CONVERTED),
        (f"{_MACHINE}/.gitignore", "is marked assume-unchanged or skip-worktree", IGNORES_SHADOWED),
    ],
    ids=["a .gitattributes git reads", ".benchhand"],
)
def test_a_sparse_checkout_that_skips_a_path_the_check_needs_is_refused(
    project: Path, skipped: str, fragment: str, code: str
) -> None:
    _set_up(project, SealedBinaries.git)
    _plant(project, ".gitattributes", b"*.bin -text\n")
    _commit(project, ".gitattributes", *_TRACKED_TEXT[:2])
    # The flag a sparse checkout sets; git 2.37 and later clear it again from a file left on disk unless
    # sparse.expectFilesOutsideOfPatterns is set, so the flag is set directly.
    assert _git(project, "update-index", "--skip-worktree", "--", skipped).returncode == 0
    assert _skipped(project) == {skipped}
    assert _only(project, None, fragment) == (code,)


def _git_at_least(major: int, minor: int) -> bool:
    words = subprocess.run(["git", "--version"], capture_output=True, text=True, check=True).stdout.split()
    found = tuple(int(part) for part in words[2].split(".")[:2])
    return found >= (major, minor)


_ATTRIBUTE_TREE = "attr.tree names a tree git reads attributes from"


def _plumbing(project: Path, *args: str, stdin: str = "", **extra: str) -> str:
    """Real git's answer to a plumbing command, with `stdin` fed to it and `extra` in its environment."""
    found = subprocess.run(
        ["git", "-C", str(project), *args],
        input=stdin,
        capture_output=True,
        text=True,
        env={**_GIT_ENV, **extra},
        check=True,
    )
    return found.stdout.strip()


def _converting_tree(project: Path) -> str:
    """A tree whose only file is a top-level `.gitattributes` holding `* text eol=crlf`, written into the
    repository's objects."""
    blob = _plumbing(project, "hash-object", "-w", "--stdin", stdin="* text eol=crlf\n")
    return _plumbing(project, "mktree", stdin=f"100644 blob {blob}\t.gitattributes\n")


@pytest.mark.parametrize("where", ["user", "repository"])
def test_an_attribute_tree_setting_is_refused(project: Path, own_home: Path, where: str) -> None:
    # Git 2.46 and later read every attribute from the tree `attr.tree` names in place of the working tree's and
    # the index's `.gitattributes`, the managed one included; git 2.39 ignores it. A view holds files, so it can't
    # show that, and the user's setting never reached a view at all: the stricter side refuses it on any git.
    _set_up(project, SealedBinaries.git)
    tree = _converting_tree(project)
    record, _ = _crlf_record(project)
    assert _track(project) == []  # no setting yet: git keeps the bytes
    if where == "user":
        (own_home / ".gitconfig").write_text(f"[attr]\n\ttree = {tree}\n")
    else:
        assert _git(project, "config", "attr.tree", tree).returncode == 0
    assert _only(project, None, _ATTRIBUTE_TREE) == (IGNORES_CONVERTED,)
    assert _only(project, (record,), _ATTRIBUTE_TREE) == (IGNORES_CONVERTED,)
    if _git_at_least(2, 46):  # the failure this prevents: the tree's `* text eol=crlf` normalises the record
        assert _user_git(project, own_home, "add", "--", record).returncode == 0
        assert _stored(project, record) == b"a\nb\n"


@pytest.mark.parametrize("choice", [*_CHOICES, None])
def test_first_setup_then_a_seal_on_a_fresh_repository_passes(
    tmp_path: Path, own_home: Path, choice: SealedBinaries | None
) -> None:
    # Lead ruling 6, round 5: so that no later round breaks first setup unnoticed.
    fresh = tmp_path / "fresh"
    fresh.mkdir()
    assert _git(fresh, "init", "-q").returncode == 0
    restored = _restore(fresh, choice)
    assert restored.created == (GITIGNORE, GITATTRIBUTES)
    assert check_tracking(ProjectLayout(fresh)) == ()  # setup, before it writes anything else
    planned = {
        f"{_V1}/manifest.json": b'{"id": "v1"}\n',
        f"{_RECORD}/model.py": b"a\r\nb\n$Id$\n",
        f"{_RECORD}/supplier.step": b"ISO-10303-21;\r\n",
        **(
            {f"{_V1}/outputs/part.step": b"step\n"}
            if choice in (SealedBinaries.git, SealedBinaries.lfs)
            else {}
        ),
    }
    assert check_tracking(ProjectLayout(fresh), tuple(planned)) == ()  # a seal, before it writes
    for relative, data in planned.items():
        _plant(fresh, relative, data)
    assert check_tracking(ProjectLayout(fresh), tuple(planned)) == ()
    assert check_tracking(ProjectLayout(fresh)) == ()
    _commit(fresh, _MACHINE)  # and git keeps every byte
    assert {relative: _stored(fresh, relative) for relative in planned} == planned
    assert check_tracking(ProjectLayout(fresh), tuple(planned)) == ()  # the next seal, once committed


# --- round 6: git's lookup order per view, replacements, the config home, unproven encodings, masking flags --

_DIVERGENT_VIEWS = "differ between the working tree, the index and the last commit"


@pytest.mark.usefixtures("own_home")
def test_a_checkout_reads_the_index_first_and_the_working_tree_where_the_index_holds_none(
    project: Path,
) -> None:
    # Round 6, finding 1 (oracle.py:483-509): git's checkout reads the index's `.gitattributes` first and, file by
    # file, the working tree's where the index holds none (attr.c `read_attr`, `GIT_ATTR_CHECKOUT`). The index's
    # managed file applies a macro that only the working tree's untracked top-level file defines.
    _set_up(project, SealedBinaries.git)
    _staged_attributes(project, _MANAGED_GIT + b"sealed/** convertme\n")
    _restore(project, SealedBinaries.git)  # the working tree holds the managed content again
    (project / GITATTRIBUTES).write_bytes(b"[attr]convertme text eol=crlf\n")  # never staged
    record = f"{_RECORD}/model.py"
    assert _only(project, None, _DIVERGENT_VIEWS) == (IGNORES_CONVERTED,)
    assert _only(project, (record,), _DIVERGENT_VIEWS) == (IGNORES_CONVERTED,)
    _plant(project, record, b"a\nb\n")  # the failure this prevents: checkin keeps LF, a checkout writes CRLF
    _commit(project, record)
    assert _stored(project, record) == b"a\nb\n"
    (project / record).unlink()
    assert _git(project, "reset", "-q", "--hard").returncode == 0
    assert (project / record).read_bytes() == b"a\r\nb\r\n"


@pytest.mark.usefixtures("own_home")
def test_a_commit_without_the_managed_file_is_judged_as_a_fresh_checkout_of_it_reads_it(
    project: Path, tmp_path: Path
) -> None:
    # Round 6, finding 1: the managed file overlaid on `HEAD` hid what a clone of a commit that lacks it writes.
    # The overlay is now a view of its own, and `HEAD` alone judges the files it holds.
    (project / GITATTRIBUTES).write_bytes(b"* text eol=crlf\n")
    record = f"{_RECORD}/model.py"
    _plant(project, record, b"a\nb\n")
    assert _git(project, "add", "-f", "--", GITATTRIBUTES, record).returncode == 0
    _commit(project, GITATTRIBUTES)
    _restore(project, SealedBinaries.git)  # setup's restore: the managed files, not yet committed
    assert _only(project, None, _DIVERGENT_VIEWS) == (IGNORES_CONVERTED,)
    assert _only(project, (record,), _DIVERGENT_VIEWS) == (IGNORES_CONVERTED,)
    assert _track(project, (f"{_RECORD}/new.json",)) == []  # a checkout of that commit writes no such file
    clone = tmp_path / "clone"  # the failure this prevents
    cloned = subprocess.run(["git", "clone", "-q", str(project), str(clone)], env=_GIT_ENV, check=False)
    assert cloned.returncode == 0
    assert (clone / record).read_bytes() == b"a\r\nb\r\n"


_REPLACED = "Git could replace objects in this repository"


def _replaced_head(project: Path) -> str:
    """`HEAD` committed with a top-level macro that keeps the record's bytes, which `info/attributes` applies, and
    replaced (`git replace`) by a commit whose macro converts them. Returns the record path."""
    _set_up(project, SealedBinaries.git)
    (project / GITATTRIBUTES).write_bytes(b"[attr]convertme -text\n")
    record = f"{_RECORD}/model.py"
    _plant(project, record, b"a\nb\n")
    _commit(project, GITATTRIBUTES, *_TRACKED_TEXT[:2], record)
    (project / ".git" / "info" / "attributes").write_bytes(b".benchhand/sealed/** convertme\n")
    index = str(project.parent / "replacement-index")
    blob = _plumbing(project, "hash-object", "-w", "--stdin", stdin="[attr]convertme text eol=crlf\n")
    _plumbing(project, "read-tree", "HEAD", GIT_INDEX_FILE=index)
    _plumbing(project, "update-index", "--cacheinfo", f"100644,{blob},{GITATTRIBUTES}", GIT_INDEX_FILE=index)
    tree = _plumbing(project, "write-tree", GIT_INDEX_FILE=index)
    other = _plumbing(project, "commit-tree", tree, "-m", "replacement", **_IDENTITY)
    _plumbing(project, "replace", "HEAD", other)
    return record


_IDENTITY = {
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@example.invalid",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@example.invalid",
}


@pytest.mark.usefixtures("own_home")
@pytest.mark.parametrize("where", ["loose", "packed", "linked worktree"])
def test_a_replace_ref_is_refused_before_any_view(project: Path, tmp_path: Path, where: str) -> None:
    # Round 6, finding 2 (git.py:174): the isolated calls honour no replace ref, so a replaced `HEAD`'s macro went
    # unseen, and a real checkout of that `HEAD` in a linked worktree converted the record.
    record = _replaced_head(project)
    linked = tmp_path / "linked"
    assert _git(project, "worktree", "add", "-q", "--detach", str(linked), "HEAD").returncode == 0
    assert (linked / record).read_bytes() == b"a\r\nb\r\n"  # the failure this prevents
    if where == "packed":
        assert _git(project, "pack-refs", "--all").returncode == 0
        assert not list((project / ".git" / "refs" / "replace").rglob("*"))  # in `packed-refs` alone
    checked = linked if where == "linked worktree" else project
    _restore(checked, SealedBinaries.git)
    assert _only(checked, None, _REPLACED) == (IGNORES_CONVERTED,)
    assert _only(checked, (record,), _REPLACED) == (IGNORES_CONVERTED,)


@pytest.mark.usefixtures("own_home")
@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("core.useReplaceRefs", "false"),
        ("GIT_REPLACE_REF_BASE", "refs/other/"),
        ("GIT_NO_REPLACE_OBJECTS", "1"),
    ],
)
def test_a_replace_setting_or_variable_is_refused(
    project: Path, monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    # Round 6, finding 2: each changes which replace refs the user's git honours from what the check reads.
    _set_up(project, SealedBinaries.git)
    assert _track(project) == []
    if name.startswith("GIT_"):
        monkeypatch.setenv(name, value)
    else:
        assert _git(project, "config", name, value).returncode == 0
    assert _only(project, None, _REPLACED) == (IGNORES_CONVERTED,)
    assert _only(project, (f"{_RECORD}/model.py",), _REPLACED) == (IGNORES_CONVERTED,)


@pytest.mark.usefixtures("own_home")
def test_a_reftable_repository_is_refused(tmp_path: Path) -> None:
    # Round 6, finding 2: reftable (git 2.45 and later) keeps refs where no plain read lists a replace ref.
    if not _git_at_least(2, 45):
        pytest.skip("reftable needs git 2.45")
    fresh = tmp_path / "reftable"
    fresh.mkdir()
    assert _git(fresh, "init", "-q", "--ref-format=reftable").returncode == 0
    _restore(fresh, SealedBinaries.git)
    assert _only(fresh, None, _REPLACED) == (IGNORES_CONVERTED,)


_CONFIG_HOME = "HOME or XDG_CONFIG_HOME is a relative path, or set and empty"


@pytest.mark.usefixtures("own_home")
@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("XDG_CONFIG_HOME", "relative-config"),
        ("XDG_CONFIG_HOME", ""),
        ("HOME", "relative-home"),
        ("HOME", ""),
    ],
)
def test_a_relative_or_empty_config_home_is_refused(
    project: Path, monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    _set_up(project, SealedBinaries.git)
    assert _track(project) == []
    monkeypatch.setenv(name, value)
    assert _only(project, None, _CONFIG_HOME) == (IGNORES_CONVERTED,)
    assert _only(project, (f"{_RECORD}/model.py",), _CONFIG_HOME) == (IGNORES_CONVERTED,)


@pytest.mark.usefixtures("own_home")
def test_a_user_macro_under_a_relative_config_home_is_refused(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Round 6, finding 3 (git.py:100, oracle.py:521): git resolves a relative `XDG_CONFIG_HOME` from the folder it
    # runs in, so the scratch views found no user attributes file while the user's `git add` applied its macro.
    _set_up(project, SealedBinaries.git)
    (project / ".git" / "info" / "attributes").write_bytes(b".benchhand/sealed/** usermacro\n")
    user = project / "relative-config" / "git"
    user.mkdir(parents=True)
    (user / "attributes").write_bytes(b"[attr]usermacro text\n")
    monkeypatch.setenv("XDG_CONFIG_HOME", "relative-config")
    assert _only(project, None, _CONFIG_HOME) == (IGNORES_CONVERTED,)
    record, _ = _crlf_record(project)  # the failure this prevents, from the project folder
    environment = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
    added = subprocess.run(
        ["git", "-C", str(project), "add", "--", record],
        env={**environment, "GIT_CONFIG_NOSYSTEM": "1"},
        check=False,
    )
    assert added.returncode == 0
    assert _stored(project, record) == b"a\nb\n"


@pytest.mark.usefixtures("own_home")
def test_an_encoding_is_judged_only_on_the_exact_bytes_git_will_be_given(project: Path) -> None:
    # Round 6, finding 4 (ignores.py:859): the probe, valid UTF-8, passed `working-tree-encoding=UTF-8//IGNORE`,
    # and `git add` then refused the planned file, which isn't UTF-8. No sentinel stands in for planned bytes.
    _set_up(project, SealedBinaries.git)
    (project / ".git" / "info" / "attributes").write_bytes(b"*.txt working-tree-encoding=UTF-8//IGNORE\n")
    planned = f"{_RECORD}/notes.txt"
    assert not (project / planned).exists()
    assert _only(project, (planned,), "`working-tree-encoding`") == (IGNORES_CONVERTED,)  # before it exists
    data = b"na\xefve\n"  # the failure this prevents: Latin-1 bytes, not UTF-8
    _plant(project, planned, data)
    added = _git(project, "add", "--", planned)
    assert added.returncode != 0 or _stored(project, planned) != data
    # A seal never proves its planned bytes, even with a file there; setup judges the file's own bytes.
    assert _only(project, (planned,), "`working-tree-encoding`") == (IGNORES_CONVERTED,)
    assert _only(project, None, "`working-tree-encoding`") == (IGNORES_CONVERTED,)
    (project / planned).write_bytes(b"plain\n")
    assert _track(project) == []  # these bytes round-trip in every view


_MASKED = "is marked assume-unchanged or skip-worktree, or git is set to trust the index"


@pytest.mark.usefixtures("own_home")
@pytest.mark.parametrize("flag", ["--assume-unchanged", "--skip-worktree"])
def test_a_masking_index_flag_is_refused(project: Path, flag: str) -> None:
    # Round 6, finding 5 (ignores.py:709): with the flag set, `git add --all` keeps the index's old bytes.
    _set_up(project, SealedBinaries.git)
    record = f"{_RECORD}/model.py"
    _plant(project, record, b"old\n")
    _commit(project, record, *_TRACKED_TEXT[:2])
    assert _track(project) == []
    assert _git(project, "update-index", flag, "--", record).returncode == 0
    assert _only(project, None, _MASKED) == (IGNORES_SHADOWED,)
    assert _only(project, (record,), _MASKED) == (IGNORES_SHADOWED,)
    (project / record).write_bytes(b"new\n")  # the failure this prevents
    assert _git(project, "add", "--all").returncode == 0
    assert _stored(project, record) == b"old\n"


@pytest.mark.usefixtures("own_home")
@pytest.mark.parametrize("key", ["core.ignoreStat"])
def test_a_setting_that_trusts_the_index_over_the_files_is_refused(project: Path, key: str) -> None:
    _set_up(project, SealedBinaries.git)
    record = f"{_RECORD}/model.py"
    assert _track(project) == []
    assert _git(project, "config", key, "true").returncode == 0
    assert _only(project, None, _MASKED) == (IGNORES_SHADOWED,)
    assert _only(project, (record,), _MASKED) == (IGNORES_SHADOWED,)
    if key == "core.ignoreStat":  # the failure this prevents: git marks what it adds assume-unchanged
        _plant(project, record, b"old\n")
        _commit(project, record, *_TRACKED_TEXT[:2])
        (project / record).write_bytes(b"new\n")
        assert _git(project, "add", "--all").returncode == 0
        assert _stored(project, record) == b"old\n"


@pytest.mark.parametrize("where", ["repository", "user"])
def test_a_hostile_fsmonitor_hook_passes_and_never_runs(
    project: Path, tmp_path: Path, own_home: Path, where: str
) -> None:
    # bhn-gqey.4, ruling 4: no command of the check reads the real index, and the runner turns the monitor off for
    # every other one, so a configured `core.fsmonitor` command no longer refuses, and never runs.
    _set_up(project, SealedBinaries.git)
    _commit(project, *_TRACKED_TEXT[:2])
    marker = tmp_path / "fsmonitor-ran"
    hook = tmp_path / "fsmonitor-hook"
    hook.write_text(f"#!/bin/sh\ntouch '{marker}'\nprintf '/\\0'\n")
    hook.chmod(0o755)
    if where == "repository":
        assert _git(project, "config", "core.fsmonitor", str(hook)).returncode == 0
    else:
        (own_home / ".gitconfig").write_text(f"[core]\n\tfsmonitor = {hook}\n")
    assert _track(project) == []
    assert _track(project, (f"{_RECORD}/model.py",)) == []
    assert not marker.exists()
    assert _user_git(project, own_home, "status", "--porcelain").returncode == 0  # the proof: git runs it
    assert marker.exists()


@pytest.mark.usefixtures("own_home")
def test_a_flagged_attributes_file_in_the_index_is_refused(project: Path) -> None:
    _set_up(project, SealedBinaries.git)
    (project / GITATTRIBUTES).write_bytes(b"# no rules\n")
    _commit(project, GITATTRIBUTES)
    assert _track(project) == []
    assert _git(project, "update-index", "--skip-worktree", "--", GITATTRIBUTES).returncode == 0
    assert _only(project, None, "marked assume-unchanged or skip-worktree") == (IGNORES_CONVERTED,)


_ATTRIBUTE_SOURCE = "GIT_ATTR_SOURCE is set"


@pytest.mark.usefixtures("own_home")
def test_git_attr_source_in_benchhands_environment_is_refused(
    project: Path, own_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Lead ruling, round 6: git 2.41 and later read every attribute from the tree `GIT_ATTR_SOURCE` names, as for
    # `attr.tree`. Only benchhand's own environment is judged; a shell the user runs later is outside the boundary.
    _set_up(project, SealedBinaries.git)
    tree = _converting_tree(project)
    record, _ = _crlf_record(project)
    assert _track(project) == []
    monkeypatch.setenv("GIT_ATTR_SOURCE", tree)
    assert _only(project, None, _ATTRIBUTE_SOURCE) == (IGNORES_CONVERTED,)
    assert _only(project, (record,), _ATTRIBUTE_SOURCE) == (IGNORES_CONVERTED,)
    if _git_at_least(2, 41):  # the failure this prevents: the tree's `* text eol=crlf` normalises the record
        environment = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
        added = subprocess.run(
            ["git", "-C", str(project), "add", "--", record],
            env={**environment, "GIT_CONFIG_NOSYSTEM": "1", "GIT_ATTR_SOURCE": tree},
            check=False,
        )
        assert added.returncode == 0
        assert _stored(project, record) == b"a\nb\n"


_BUDGET = "more, or larger together, than the check reads"


@pytest.mark.usefixtures("own_home")
def test_attribute_files_past_the_byte_budget_are_refused(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Round 6, finding 8 (oracle.py:393; CWE-400): the files are counted and summed before any view is written.
    # bhn-gqey.2, invariant 4: every copy is charged too, so the managed file the prospective view of the index
    # adds (the index holds none) counts once more.
    parent = b"# parent rules\n"
    (project / GITATTRIBUTES).write_bytes(parent)
    _set_up(project, SealedBinaries.git)
    total = len(parent) + 2 * len(
        _MANAGED_GIT
    )  # the checkin view's two copies and the prospective view's one
    monkeypatch.setattr(oracle_module, "ATTRIBUTE_BYTES_LIMIT", total, raising=False)
    assert _track(project) == []
    monkeypatch.setattr(oracle_module, "ATTRIBUTE_BYTES_LIMIT", total - 1, raising=False)
    assert _only(project, None, _BUDGET) == (IGNORES_CONVERTED,)
    assert _only(project, (f"{_RECORD}/model.py",), _BUDGET) == (IGNORES_CONVERTED,)


@pytest.mark.usefixtures("own_home")
def test_more_attribute_files_than_the_budget_are_refused(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (project / GITATTRIBUTES).write_bytes(b"# parent rules\n")
    _set_up(project, SealedBinaries.git)
    _commit(project, GITATTRIBUTES)  # the same blob in the index and `HEAD` is read once
    monkeypatch.setattr(oracle_module, "ATTRIBUTE_FILE_LIMIT", 3, raising=False)  # two on disk, one blob
    assert _track(project) == []
    monkeypatch.setattr(oracle_module, "ATTRIBUTE_FILE_LIMIT", 2, raising=False)
    assert _only(project, None, _BUDGET) == (IGNORES_CONVERTED,)


def test_the_attribute_budget_defaults_are_pinned() -> None:
    # ADR-0024: spec 003's limits table (research R18) names these defaults; the registry swap moves them.
    assert (oracle_module.ATTRIBUTE_FILE_LIMIT, oracle_module.ATTRIBUTE_BYTES_LIMIT) == (
        1000,
        16 * 1024 * 1024,
    )


def test_no_call_names_an_alternate_and_no_alternates_file_is_written(
    project: Path, tmp_path: Path, own_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Round 6, finding 10: the scratch runs used an alternate; each now names its throwaway objects as its only
    # object folder, and nothing is written to the repository's object folder or index.
    _set_up(project, SealedBinaries.git)
    _commit(project, _MACHINE)  # so the committed view is read
    _plant(project, f"{_RECORD}/new.json", b'{"not": "committed"}\n')  # a blob only the scratch folder holds
    log = _logged_git(tmp_path, monkeypatch)
    written: list[Path] = []
    real = shutil.rmtree

    def watched(path: Any, *args: Any, **kwargs: Any) -> None:
        written.extend(Path(path).rglob("alternates"))
        real(path, *args, **kwargs)

    monkeypatch.setattr(shutil, "rmtree", watched)
    assert _track(project) == []
    assert _track(project, (f"{_RECORD}/new.json",)) == []
    calls = [call for call in _calls(log) if "core.fsmonitor=false" in call]
    assert any(_command(call) == "cat-file" and "--filters" in call for call in calls)  # the reads ran
    assert [call for call in calls if call[1] != "@A="] == []
    assert written == []
    assert not (project / ".git" / "objects" / "info" / "alternates").exists()


# --- bhn-gqey.2: the tree git stages from, stat trust, bounded plain reads, every copy charged, the source --

_FOREIGN = "isn't proven to be the project folder"


def _committed_record(project: Path) -> str:
    """The managed files and one record file committed under the `git` choice; returns the record's path."""
    _set_up(project, SealedBinaries.git)
    record = f"{_RECORD}/model.py"
    _plant(project, record, b"project bytes\n")
    _commit(project, *_TRACKED_TEXT[:2], record)
    return record


def _sibling(project: Path, tmp_path: Path, record: str) -> Path:
    """The reviewer's sibling tree: a copy of the project's files beside it, with other bytes at `record`."""
    sibling = tmp_path / "sibling"
    shutil.copytree(project, sibling, ignore=shutil.ignore_patterns(".git"))
    (sibling / record).write_bytes(b"sibling bytes\n")
    return sibling


@pytest.mark.usefixtures("own_home")
def test_a_worktree_set_to_a_sibling_tree_is_refused(project: Path, tmp_path: Path) -> None:
    # bhn-gqey.2, invariant 1 (r6 review, ignores.py:1219, repository.py:86): git stages from the folder
    # core.worktree names, so the checks judged the project's bytes while `git add --all` staged the sibling's.
    record = _committed_record(project)
    sibling = _sibling(project, tmp_path, record)
    assert _track(project) == []
    assert _git(project, "config", "core.worktree", str(sibling)).returncode == 0
    assert _only(project, None, _FOREIGN) == (IGNORES_SHADOWED,)
    assert _only(project, (record,), _FOREIGN) == (IGNORES_SHADOWED,)
    assert str(tmp_path) not in "".join(message for _, message in _track(project))
    assert _git(project, "add", "--all").returncode == 0  # the failure this prevents
    assert _stored(project, record) == b"sibling bytes\n"


@pytest.mark.usefixtures("own_home")
@pytest.mark.parametrize("spelled", ["its own path", "a symlinked alias"])
def test_a_worktree_set_to_the_project_itself_passes(project: Path, tmp_path: Path, spelled: str) -> None:
    # Identity decides, not the spelling of a path: an alias of the project names the project.
    record = _committed_record(project)
    alias = tmp_path / "alias"
    alias.symlink_to(project, target_is_directory=True)
    named = project if spelled == "its own path" else alias
    assert _git(project, "config", "core.worktree", str(named)).returncode == 0
    assert _track(project) == []
    assert _track(project, (record,)) == []


@pytest.mark.usefixtures("own_home")
def test_a_linked_worktrees_own_worktree_setting_is_read(project: Path, tmp_path: Path) -> None:
    # Under extensions.worktreeConfig a linked worktree reads its own config.worktree (git-config(1),
    # git-worktree(1), git 2.39), which can name another tree for that worktree alone.
    record = _committed_record(project)
    linked = tmp_path / "linked"
    assert _git(project, "worktree", "add", "-q", "--detach", str(linked), "HEAD").returncode == 0
    _restore(linked, SealedBinaries.git)
    assert _git(project, "config", "core.repositoryFormatVersion", "1").returncode == 0
    assert _git(project, "config", "extensions.worktreeConfig", "true").returncode == 0
    assert _track(linked) == []
    sibling = _sibling(linked, tmp_path, record)
    assert _git(linked, "config", "--worktree", "core.worktree", str(sibling)).returncode == 0
    assert (project / ".git" / "worktrees" / "linked" / "config.worktree").is_file()
    assert _only(linked, None, _FOREIGN) == (IGNORES_SHADOWED,)
    assert _track(project) == []  # the main worktree's configuration names no other tree
    assert _git(linked, "add", "--all").returncode == 0  # the failure this prevents
    assert _stored(linked, record) == b"sibling bytes\n"


@pytest.mark.usefixtures("own_home")
@pytest.mark.parametrize(
    ("key", "value"),
    [("core.bare", "true"), ("core.worktree", ".."), ("core.worktree", ".")],
)
def test_a_bare_setting_or_a_relative_worktree_is_refused(project: Path, key: str, value: str) -> None:
    # Git resolves a relative core.worktree from the git folder, a base the check doesn't pin; `..` is the
    # project itself and still refuses.
    _set_up(project, SealedBinaries.git)
    assert _track(project) == []
    assert _git(project, "config", key, value).returncode == 0
    assert _only(project, None, _FOREIGN) == (IGNORES_SHADOWED,)


_STALE = "differ from the index's"
_OLD_NS = 1_000_000_000 * 10**9


def _stale_record(project: Path, data: bytes = b"new bytes\n") -> str:
    """The reviewer's recipe: a record staged with an old mtime, rewritten in place with `data` (by default at
    the same size), and the mtime restored. Returns the record's path."""
    _set_up(project, SealedBinaries.git)
    record = f"{_RECORD}/model.py"
    _plant(project, record, b"old bytes\n")
    os.utime(project / record, ns=(_OLD_NS, _OLD_NS))
    _commit(project, *_TRACKED_TEXT[:2], record)
    with (project / record).open("r+b") as file:
        file.write(data)
    os.utime(project / record, ns=(_OLD_NS, _OLD_NS))
    return record


def _rewrite_in_a_later_ctime_second(path: Path, data: bytes) -> None:
    """`data` rewritten in place, the mtime restored, until the file's ctime seconds pass the ones it had (so they
    pass the index entry's too): with size and mtime equal, only the ctime tells git the file changed."""
    before = path.stat().st_ctime_ns // 10**9
    deadline = time.monotonic() + 5
    while path.stat().st_ctime_ns // 10**9 <= before:
        assert time.monotonic() < deadline
        time.sleep(0.05)
        path.write_bytes(data)
        os.utime(path, ns=(_OLD_NS, _OLD_NS))


@pytest.mark.parametrize(
    "case",
    [
        ((), b"new bytes\n", None),
        (("core.trustCtime=false",), b"new bytes\n", None),
        (("core.checkStat=minimal",), b"new bytes\n", None),
        (("core.trustCtime=false",), b"new, longer bytes\n", None),
        (((), b"new bytes\n", "ctime")),
        (("core.trustCtime=false",), b"new bytes\n", "mtime"),
        (("core.trustCtime=false",), b"new bytes\n", "ita"),
    ],
    ids=["defaults", "trustCtime=false", "checkStat=minimal", "size", "ctime", "mtime", "ita"],
)
@pytest.mark.parametrize("where", ["repository", "global"])
def test_the_stale_verdict_matches_git(
    project: Path, own_home: Path, case: tuple[tuple[str, ...], bytes, str | None], where: str
) -> None:
    # bhn-gqey.4, the stale verdict (replaces `git diff-files` and the `_WEAK_STAT` refusal): the check refuses
    # whenever `git add --all` keeps the old bytes, and when it passes, git stores the new ones. A setting that
    # narrows git's stat comparison no longer refuses by itself: it only drops the ctime from what git is sure to
    # see changed.
    settings, data, flag = case
    record = _stale_record(project, data)
    target = [] if where == "repository" else ["--file", str(own_home / ".gitconfig")]
    for setting in settings:
        assert _git(project, "config", *target, *setting.split("=", 1)).returncode == 0
    if flag == "mtime":
        os.utime(project / record, ns=(_OLD_NS + 10**9, _OLD_NS + 10**9))
    if flag == "ctime":
        _rewrite_in_a_later_ctime_second(project / record, data)
    if flag == "ita":
        assert _git(project, "rm", "-q", "--cached", "--", record).returncode == 0
        assert _git(project, "add", "-N", "--", record).returncode == 0
    # Final round, F1: the index blob is compared with the clean side of the bytes whatever the stat data say, so
    # every case refuses, those git's stat data would catch included.
    assert _only(project, None, _STALE) == (IGNORES_SHADOWED,)
    assert _only(project, (record,), _STALE) == (IGNORES_SHADOWED,)
    # As the user runs it: once added, the index holds the clean side and the check passes.
    assert _user_git(project, own_home, "add", "--", record).returncode == 0
    if _stored(project, record) == b"old bytes\n":  # git kept the old bytes: the failure this prevents
        assert data == b"new bytes\n" and flag is None  # only where git's stat data can't see the rewrite
        assert _git(project, "rm", "-q", "--cached", "--", record).returncode == 0  # the finding's fix
        assert _git(project, "add", "--", record).returncode == 0
    assert _stored(project, record) == data
    assert _track(project) == []


@pytest.mark.usefixtures("own_home")
def test_the_stat_recipe_under_gits_default_settings_is_refused(
    project: Path,
) -> None:
    # Under git's defaults a same-second rewrite looks clean to a git built without USE_NSEC; the blob comparison
    # refuses it whatever git would do (final round, F1).
    _stale_record(project)
    assert _only(project, None, _STALE) == (IGNORES_SHADOWED,)


@pytest.mark.usefixtures("own_home")
def test_a_rewrite_git_sees_by_its_stat_data_is_refused_until_it_is_added(project: Path) -> None:
    # Final round, F1: a rewrite at another size, which git's stat data always see, is still refused, as a hostile
    # fsmonitor could hide it; once added, the index holds the clean side and the check passes.
    record = _stale_record(project, b"new, longer bytes\n")
    assert _only(project, None, _STALE) == (IGNORES_SHADOWED,)
    assert _only(project, (record,), _STALE) == (IGNORES_SHADOWED,)
    assert _git(project, "add", "--all").returncode == 0
    assert _stored(project, record) == b"new, longer bytes\n"
    assert _track(project) == []
    assert _track(project, (record,)) == []


_FSMONITOR_HOOK = (
    '#!/bin/sh\nprintf "token\\0"\n'  # protocol 2: a token and no changed path, whatever changed
)


@pytest.mark.usefixtures("own_home")
def test_a_hostile_fsmonitor_hook_that_calls_a_changed_record_clean_is_refused(
    project: Path, tmp_path: Path
) -> None:
    # Final round, F1: `git add` trusts CE_FSMONITOR_VALID before it compares stat data (diff-lib.c, git 2.50.1
    # l.226-242). A hook in the repository reports nothing changed, and a record rewritten at another size, with a
    # new mtime, keeps its old blob. The check never asks the hook: it compares the index blob with the clean side.
    _set_up(project, SealedBinaries.git)
    record = f"{_RECORD}/model.py"
    _plant(project, record, b"old bytes\n")
    _commit(project, *_TRACKED_TEXT[:2], record)
    hook = tmp_path / "fsmonitor-hook"
    hook.write_text(_FSMONITOR_HOOK)
    hook.chmod(0o755)
    assert _git(project, "config", "core.fsmonitor", str(hook)).returncode == 0
    assert _git(project, "config", "core.fsmonitorHookVersion", "2").returncode == 0
    assert _git(project, "update-index", "--fsmonitor-valid", "--", record).returncode == 0
    (project / record).write_bytes(b"new, longer bytes\n")
    assert _only(project, None, _STALE) == (IGNORES_SHADOWED,)
    assert _only(project, (record,), _STALE) == (IGNORES_SHADOWED,)
    assert (
        _git(project, "add", "--", record).returncode == 0
    )  # the failure this prevents: git keeps the old blob
    assert _stored(project, record) == b"old bytes\n"


@pytest.mark.usefixtures("own_home")
def test_a_crlf_record_under_core_autocrlf_whose_index_holds_its_clean_side_passes(project: Path) -> None:
    # Final round, F1: the comparison is with the clean side, what `git add` stores, never with a prediction. The
    # managed `-text` keeps core.autocrlf off the record, so git stores the CRLF bytes as they are, and the index
    # entry, written by a git that read core.autocrlf, passes; a racily clean entry changes nothing.
    _set_up(project, SealedBinaries.git)
    assert _git(project, "config", "core.autocrlf", "true").returncode == 0
    record = f"{_RECORD}/notes.md"
    _plant(project, record, b"a\r\nb\r\n")
    _commit(project, *_TRACKED_TEXT[:2], record)
    assert _stored(project, record) == b"a\r\nb\r\n"
    os.utime(project / ".git" / "index", (_OLD_SECONDS, _OLD_SECONDS))  # every entry is now racily clean
    assert _track(project) == []
    assert _track(project, (record,)) == []


@pytest.mark.usefixtures("own_home")
def test_a_stale_entry_the_stat_data_calls_clean_is_refused(project: Path) -> None:
    # The second line of invariant 2: the index blob against the blob of the bytes on disk, with git's stat data
    # judged from the parsed index; under core.trustCtime=false git can't see the same-size rewrite.
    record = _stale_record(project)
    assert _git(project, "config", "core.trustCtime", "false").returncode == 0
    assert _only(project, None, _STALE) == (IGNORES_SHADOWED,)
    assert _only(project, (record,), _STALE) == (IGNORES_SHADOWED,)


@pytest.mark.usefixtures("own_home")
def test_the_stale_recipe_is_refused_under_index_v4(project: Path) -> None:
    # Ruling 3 and invariant 6: the same verdict from a version 4 index with an untracked cache.
    assert _git(project, "config", "feature.manyFiles", "true").returncode == 0
    record = _stale_record(project)
    assert _git(project, "status", "--porcelain").returncode == 0  # writes the untracked cache
    data = (project / ".git" / "index").read_bytes()
    assert data[4:8] == b"\0\0\0\x04" and b"UNTR" in data
    assert _git(project, "config", "core.trustCtime", "false").returncode == 0
    assert _only(project, None, _STALE) == (IGNORES_SHADOWED,)
    assert _git(project, "add", "--all").returncode == 0
    assert _stored(project, record) == b"old bytes\n"


# A stand-in for git-lfs's clean filter: the pointer the LFS spec (v1) defines for the bytes on its input, or one of
# the encodings `_VARIANTS` names (argv[1]), which git-lfs would never write.
_POINTER_CLEAN = """import hashlib, sys
data = sys.stdin.buffer.read()
digest = hashlib.sha256(data).hexdigest()
variant = sys.argv[1] if len(sys.argv) > 1 else "canonical"
version = "version https://git-lfs.github.com/spec/v1\\n"
oid = f"oid sha256:{digest}\\n"
size = f"size {len(data)}\\n"
if variant == "two-oids":
    oid = oid + "oid sha256:" + "0" * 64 + "\\n"
elif variant == "upper-hex":
    oid = oid.upper().replace("OID SHA256:", "oid sha256:")
elif variant == "crlf":
    version, oid, size = (line.replace("\\n", "\\r\\n") for line in (version, oid, size))
elif variant == "ext-line":
    version = version + "ext-0-foo sha256:" + "1" * 64 + "\\n"
elif variant == "leading-zero":
    size = f"size 0{len(data)}\\n"
elif variant == "hawser":
    version = "version https://hawser.github.com/spec/v1\\n"
sys.stdout.write(version + oid + size)
"""
# One word each: git's configuration parser drops the quotes around a filter's argument, and the shell splits it.
_POINTER_VARIANTS = ("two-oids", "upper-hex", "crlf", "ext-line", "leading-zero", "hawser")


def _lfs_route(project: Path, tmp_path: Path, home: Path, variant: str = "canonical") -> None:
    """The managed LFS route's binary committed as the user's git stores it, through an LFS clean filter, with an
    old mtime."""
    script = tmp_path / "clean.py"
    script.write_text(_POINTER_CLEAN)
    lfs = f'[filter "lfs"]\n\tclean = "{sys.executable}" "{script}" "{variant}"\n\tsmudge = cat\n\trequired = true\n'
    (home / ".gitconfig").write_text(lfs)
    _set_up(project, SealedBinaries.lfs)
    _plant(project, _ROUTE, b"old binary\n")
    os.utime(project / _ROUTE, ns=(_OLD_NS, _OLD_NS))
    assert _user_git(project, home, "add", "--", *_TRACKED_TEXT[:2], _ROUTE).returncode == 0
    assert _user_git(project, home, "commit", "-q", "-m", "c").returncode == 0
    assert _stored(project, _ROUTE).startswith(b"version https://")


def _canonical(data: bytes) -> bytes:
    digest = hashlib.sha256(data).hexdigest()
    return f"version https://git-lfs.github.com/spec/v1\noid sha256:{digest}\nsize {len(data)}\n".encode()


def test_an_lfs_pointer_to_the_bytes_on_disk_passes(project: Path, tmp_path: Path, own_home: Path) -> None:
    # The route never enters the oracle; its index blob is the one canonical pointer to the bytes on disk.
    _lfs_route(project, tmp_path, own_home)
    assert _stored(project, _ROUTE) == _canonical(b"old binary\n")
    assert _track(project) == []
    assert _track(project, (_ROUTE,)) == []


@pytest.mark.parametrize("variant", _POINTER_VARIANTS)
def test_a_non_canonical_pointer_git_would_keep_is_refused(
    project: Path, tmp_path: Path, own_home: Path, variant: str
) -> None:
    # bhn-gqey.4, invariant 4: the pointer was matched by `in lines`, so a pointer git-lfs never writes passed. The
    # check builds the one canonical pointer (git-lfs spec: "exactly one valid encoding") and compares blob ids.
    _lfs_route(project, tmp_path, own_home, variant)
    assert _stored(project, _ROUTE) != _canonical(b"old binary\n")  # git really stored the variant
    assert _only(project, None, _STALE) == (IGNORES_SHADOWED,)
    assert _only(project, (_ROUTE,), _STALE) == (IGNORES_SHADOWED,)
    before = _stored(project, _ROUTE)
    assert _user_git(project, own_home, "add", "--all").returncode == 0  # the proof: git keeps that pointer
    assert _stored(project, _ROUTE) == before


def test_a_stale_lfs_pointer_the_stat_data_calls_clean_is_refused(
    project: Path, tmp_path: Path, own_home: Path
) -> None:
    # Invariant 2 for every tracked path, the route included: the pointer in the index names other bytes.
    _lfs_route(project, tmp_path, own_home)
    with (project / _ROUTE).open("r+b") as file:
        file.write(b"new binary\n")
    os.utime(project / _ROUTE, ns=(_OLD_NS, _OLD_NS))
    assert _git(project, "config", "core.trustCtime", "false").returncode == 0
    assert _only(project, None, _STALE) == (IGNORES_SHADOWED,)
    before = _stored(project, _ROUTE)
    assert _user_git(project, own_home, "add", "--all").returncode == 0  # the failure this prevents
    assert _stored(project, _ROUTE) == before


_UNREAD = "isn't a plain file the check can read"
_CHECK_SCRIPT = """
import json, sys
from pathlib import Path
from benchhand_core.storage import ProjectLayout
from benchhand_core.storage.ignores import check_tracking
print(json.dumps([[found.code, found.message] for found in check_tracking(ProjectLayout(Path(sys.argv[1])))]))
"""


def _bounded_track(project: Path) -> list[tuple[str, str]]:
    """`check_tracking` in a child Python under a hard timeout, so a check that blocks fails this test rather
    than hanging the run. The test waits on the child's exit, never on a sleep."""
    try:
        done = subprocess.run(
            [sys.executable, "-c", _CHECK_SCRIPT, str(project)],
            capture_output=True,
            text=True,
            timeout=4 * git_module.GIT_TIMEOUT_SECONDS,
            check=False,
        )
    except subprocess.TimeoutExpired:
        pytest.fail("the check blocked on a plain file")
    assert done.returncode == 0, done.stderr
    return [(code, message) for code, message in json.loads(done.stdout)]


@pytest.mark.usefixtures("own_home")
@pytest.mark.parametrize("name", ["packed-refs", "index"])
def test_a_fifo_with_no_writer_is_refused_promptly(project: Path, name: str) -> None:
    # bhn-gqey.2, invariant 3 (r6 review, repository.py:150; CWE-400): the check blocked in Python on opening
    # a FIFO at `packed-refs`, past git's deadline. The index is read as a plain file too (bhn-gqey.4).
    _set_up(project, SealedBinaries.git)
    assert _track(project) == []
    (project / ".git" / name).unlink(missing_ok=True)
    os.mkfifo(project / ".git" / name)
    found = _bounded_track(project)
    if _REAL_GIT is not None and not git_supported(_REAL_GIT):
        # The child Python has no stand-in: below the floor it is refused first, and promptly.
        assert found and all("older than 2.34.2" in message for _, message in found), found
        return
    assert found and all(_UNREAD in message and "(not a regular file)" in message for _, message in found), (
        found
    )
    assert {code for code, _ in found} == {IGNORES_SHADOWED}


@pytest.mark.usefixtures("own_home")
def test_a_linked_packed_refs_is_refused(project: Path, tmp_path: Path) -> None:
    # A link is never followed: its target is outside what the check can vouch for.
    _set_up(project, SealedBinaries.git)
    target = tmp_path / "elsewhere"
    target.write_bytes(b"# pack-refs with: peeled fully-peeled sorted \n")
    (project / ".git" / "packed-refs").symlink_to(target)
    assert _only(project, None, "(ELOOP)") == (IGNORES_SHADOWED,)
    assert _only(project, None, _UNREAD) == (IGNORES_SHADOWED,)


@pytest.mark.usefixtures("own_home")
def test_a_packed_refs_past_the_default_limit_is_refused(project: Path) -> None:
    # The real default, 16 MiB, by behaviour: valid lines with no replace ref, one byte past it.
    _set_up(project, SealedBinaries.git)
    lines = b"".join(b"%040x refs/tags/t%07d\n" % (1, number) for number in range(16 * 1024 * 1024 // 59 + 1))
    assert len(lines) > 16 * 1024 * 1024
    (project / ".git" / "packed-refs").write_bytes(lines)
    assert _only(project, None, "(larger than the check reads)") == (IGNORES_SHADOWED,)


@pytest.mark.usefixtures("own_home")
def test_a_plain_file_past_the_limit_is_refused(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from benchhand_core.storage import plain as plain_module

    _set_up(project, SealedBinaries.git)
    packed = b"# pack-refs with: peeled fully-peeled sorted \n"
    (project / ".git" / "packed-refs").write_bytes(packed)
    monkeypatch.setattr(plain_module, "PLAIN_FILE_LIMIT", len(packed))
    assert _track(project) == []
    monkeypatch.setattr(plain_module, "PLAIN_FILE_LIMIT", len(packed) - 1)
    assert _only(project, None, "(larger than the check reads)") == (IGNORES_SHADOWED,)


def test_the_plain_file_limit_default_is_pinned() -> None:
    # ADR-0024: spec 003's limits table (research R18) names this default; the registry swap moves it.
    from benchhand_core.storage import plain as plain_module

    assert plain_module.PLAIN_FILE_LIMIT == 16 * 1024 * 1024


_GATE_MODULES = ("repository.py", "oracle.py", "ignores.py", "index.py", "git.py")
_READERS = frozenset({"open", "fdopen", "read_bytes", "read_text"})
# bhn-gqey.4, invariant 5: the only `os.read` calls past `storage.plain`: the runner's pipes from git, and the
# record file `_measured` hashes from a descriptor the check opened without following a link.
_PIPE_READERS = {"git.py": {"_read", "_rest"}, "oracle.py": {"_measured"}}


def _flag_text(tree: ast.Module, source: str, flags: ast.expr) -> str:
    """The source of an `os.open` flags argument, or of the module constant it names."""
    if isinstance(flags, ast.Name):
        for node in tree.body:
            if isinstance(node, ast.Assign) and any(
                isinstance(target, ast.Name) and target.id == flags.id for target in node.targets
            ):
                return ast.get_source_segment(source, node.value) or ""
    return ast.get_source_segment(source, flags) or ""


def _os_reads(source: str, allowed: frozenset[str]) -> list[str]:
    """Each `os.read` in `source` outside the functions named `allowed`."""
    tree = ast.parse(source)
    inside: dict[int, str] = {}
    for function in ast.walk(tree):
        if isinstance(function, ast.FunctionDef):
            for node in ast.walk(function):
                inside.setdefault(id(node), function.name)
    return [
        f"{node.lineno}: os.read"
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and ast.get_source_segment(source, node.func) == "os.read"
        and inside.get(id(node)) not in allowed
    ]


def _direct_reads(source: str, allowed: frozenset[str] = frozenset()) -> list[str]:
    """Each direct read of a file in `source`, past `storage.plain`: `open`, `.open`, `fdopen`, `read_bytes` or
    `read_text`, any `os.open` whose flags name no folder (`O_DIRECTORY`) and aren't the non-blocking,
    link-refusing flags the record files open with, and any `os.read` outside the functions `allowed`.
    `ProjectAnchor.open` holds a folder."""
    tree = ast.parse(source)
    found: list[str] = _os_reads(source, allowed)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        called = ast.get_source_segment(source, node.func) or ""
        name = node.func.attr if isinstance(node.func, ast.Attribute) else called
        if called == "os.open":
            flags = _flag_text(tree, source, node.args[1]) if len(node.args) > 1 else ""
            if "O_DIRECTORY" not in flags and not {"O_NONBLOCK", "O_NOFOLLOW"} <= set(
                flags.replace("os.", " ").split()
            ):
                found.append(f"{node.lineno}: {called}")
        elif name in _READERS and called != "ProjectAnchor.open":
            found.append(f"{node.lineno}: {called}")
    return found


def test_the_gate_reads_no_plain_file_past_the_one_reader() -> None:
    # bhn-gqey.2, invariant 3: every plain file the check reads itself goes through `storage.plain.read_plain`.
    # bhn-gqey.4, invariant 5: the managed files' preflight read them with `os.read`; it now goes through it too.
    folder = Path(ignores_module.__file__).parent
    found = {
        name: _direct_reads((folder / name).read_text(), frozenset(_PIPE_READERS.get(name, ())))
        for name in _GATE_MODULES
    }
    assert found == dict.fromkeys(_GATE_MODULES, [])


def test_a_planted_os_read_is_found_outside_the_pipe_readers() -> None:
    source = "import os\n\ndef _read(fd):\n    return os.read(fd, 1)\n\ndef other(fd):\n    return os.read(fd, 1)\n"
    assert _direct_reads(source, frozenset({"_read"})) == ["7: os.read"]


@pytest.mark.usefixtures("own_home")
@pytest.mark.parametrize("name", [GITIGNORE, GITATTRIBUTES])
def test_a_fifo_at_a_managed_path_is_refused(project: Path, name: str) -> None:
    # Invariant 5: a FIFO at a managed path is refused before a byte is read, and nothing blocks.
    _set_up(project, SealedBinaries.git)
    (project / _MACHINE / name).unlink()
    os.mkfifo(project / _MACHINE / name)
    found = _bounded_track(project)
    assert found and all(code == PATH_REFUSED for code, _ in found), found


@pytest.mark.parametrize(
    "planted",
    [
        "open(path, 'rb')",
        "path.open('rb')",
        "Path(path).read_bytes()",
        "Path(path).read_text()",
        "os.fdopen(fd)",
        "os.open(path, os.O_RDONLY | os.O_CLOEXEC)",
        "os.open(path, _PLANTED)",
    ],
)
def test_a_planted_direct_read_is_found(planted: str) -> None:
    source = (
        f"import os\n_PLANTED = os.O_RDONLY | os.O_NOFOLLOW\n\ndef read(path, fd):\n    return {planted}\n"
    )
    found = _direct_reads(source)
    assert len(found) == 1 and found[0].startswith("5: "), found


_SHARED = b"#" * 999 + b"\n"
_LEVELS = ("", "a/", "a/b/", "a/b/c/", "a/b/c/project/")


@pytest.mark.usefixtures("own_home")
@pytest.mark.parametrize(
    ("limit", "cap"), [("ATTRIBUTE_FILE_LIMIT", 4), ("ATTRIBUTE_BYTES_LIMIT", 3 * len(_SHARED))]
)
def test_every_copy_of_a_shared_attributes_blob_is_charged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, limit: str, cap: int
) -> None:
    # bhn-gqey.2, invariant 4 (r6 review, oracle.py:478,413; CWE-400): the same blob staged at every folder
    # above a record, then removed from the disk, was read once and written once per path per view, past both
    # caps. Each copy is charged before any view is written.
    repo = tmp_path / "repo"
    repo.mkdir()
    assert _git(repo, "init", "-q").returncode == 0
    project = repo / "a" / "b" / "c" / "project"
    project.mkdir(parents=True)
    _set_up(project, SealedBinaries.git)
    shared = [f"{level}{GITATTRIBUTES}" for level in _LEVELS]
    for path in shared:
        _plant(repo, path, _SHARED)
    assert _git(repo, "add", "--", *shared).returncode == 0
    for path in shared:
        (repo / path).unlink()
    assert _track(project) == []
    monkeypatch.setattr(oracle_module, limit, cap)
    assert _only(project, None, _BUDGET) == (IGNORES_CONVERTED,)
    assert _only(project, (f"{_RECORD}/model.py",), _BUDGET) == (IGNORES_CONVERTED,)


@pytest.mark.usefixtures("own_home")
def test_no_view_is_built_once_a_refusal_exists(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Invariant 4: once a check refuses, no attribute view is built, so no view can pass the budget either.
    _set_up(project, SealedBinaries.git)
    assert _git(project, "config", "core.ignoreStat", "true").returncode == 0
    monkeypatch.setattr(oracle_module, "ATTRIBUTE_FILE_LIMIT", 0)
    assert _only(project, None, _MASKED) == (IGNORES_SHADOWED,)


@pytest.mark.usefixtures("own_home")
def test_attribution_charges_every_byte_it_writes(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # bhn-gqey.4, invariant 5 (oracle.py:800): an attribution's probe was charged, its put-back wasn't. With the
    # bytes cap one below what the check writes into its scratch folder, it must refuse on the budget.
    _set_up(project, SealedBinaries.git)
    (project / GITATTRIBUTES).write_bytes(b"* crlf\n" + b"# padding\n" * 200)
    _converting_info(project)
    written: list[int] = []
    real_write = Path.write_bytes

    def counted(self: Path, data: Any) -> int:
        if "benchhand-git-" in str(self):
            written.append(len(data))
        return real_write(self, data)

    monkeypatch.setattr(Path, "write_bytes", counted)
    assert _crlf_findings(project)  # the attribution ran, and named the parent file
    total = sum(written)
    monkeypatch.setattr(oracle_module, "ATTRIBUTE_BYTES_LIMIT", total - 1)
    assert _only(project, None, _BUDGET) == (IGNORES_CONVERTED,)


# The kinds of source a finding can name (data-model.md, `ignores.converted`).
_SOURCE_NAMES = {
    "info": "info/attributes",
    "parent": "a .gitattributes above .benchhand/",
    "user": "core.attributesFile",
    "system": "the system attributes file",
}


@pytest.mark.parametrize(
    ("sources", "picked"),
    [
        (("info",), "info"),
        (("parent",), "parent"),
        (("user",), "user"),
        (("info", "user"), "info"),
        (("parent", "user"), "parent"),
        (("info", "parent", "user"), "info"),
    ],
)
def test_a_finding_names_the_source_gits_lookup_picked(
    project: Path, own_home: Path, sources: tuple[str, ...], picked: str
) -> None:
    # bhn-gqey.2, invariant 5 (r6 review, data-model.md:276, ignores.py:520): the finding listed every possible
    # source; it names the one whose line git used, in gitattributes(5)'s order for git 2.39. A line in
    # info/attributes makes git convert the record, so the check names every attribute set on it, `crlf` too.
    _set_up(project, SealedBinaries.git)
    places = {
        "info": project / ".git" / "info" / "attributes",
        "parent": project / GITATTRIBUTES,
        "user": own_home / ".config" / "git" / "attributes",
    }
    for source in sources:
        places[source].parent.mkdir(parents=True, exist_ok=True)
        places[source].write_bytes(f"* crlf=from-{source}\n".encode())
    _converting_info(project)
    picks = subprocess.run(  # git's own pick, with the test's home
        ["git", "-C", str(project), "check-attr", "crlf", "--", f"{_RECORD}/model.py"],
        capture_output=True,
        text=True,
        env={**os.environ, "GIT_CONFIG_NOSYSTEM": "1"},
        check=True,
    )
    assert picks.stdout.strip().endswith(f": crlf: from-{sources[0]}")
    found = _crlf_findings(project)
    assert found
    for message in found:
        assert f"in {_SOURCE_NAMES[picked]}," in message, message
        assert not [name for kind, name in _SOURCE_NAMES.items() if kind != picked and name in message], (
            message
        )


def _converting_info(project: Path) -> None:
    """A line in info/attributes, which outranks the managed file, that converts every record file."""
    info = project / ".git" / "info" / "attributes"
    held = info.read_bytes() if info.exists() else b""
    info.write_bytes(held + b".benchhand/** text eol=crlf\n")


def _crlf_findings(project: Path) -> list[str]:
    """The messages of the findings that name `crlf`, once every finding is `ignores.converted`."""
    found = _track(project)
    assert {code for code, _ in found} == {IGNORES_CONVERTED}, found
    return [message for _, message in found if message.split("`")[1] == "crlf"]


@pytest.mark.parametrize("source", ["parent", "user"])
def test_a_bom_prefixed_attributes_file_is_named_as_the_source(
    project: Path, own_home: Path, source: str
) -> None:
    # bhn-gqey.4, invariant 5 (oracle.py:892): git strips a UTF-8 BOM from a file's first line alone (attr.c
    # `read_attr_from_file`). The origin probe went before it, which left the BOM on the file's own first line,
    # whose rule then matched nothing, so the finding named the system file. The probe now goes after it.
    _set_up(project, SealedBinaries.git)
    place = project / GITATTRIBUTES if source == "parent" else own_home / ".config" / "git" / "attributes"
    place.parent.mkdir(parents=True, exist_ok=True)
    place.write_bytes(b"\xef\xbb\xbf* crlf\n")
    _converting_info(project)
    picks = subprocess.run(  # git's own reading, with the test's home
        ["git", "-C", str(project), "check-attr", "crlf", "--", f"{_RECORD}/model.py"],
        capture_output=True,
        text=True,
        env={**os.environ, "GIT_CONFIG_NOSYSTEM": "1"},
        check=True,
    )
    assert picks.stdout.strip().endswith(": crlf: set")  # git reads the first line
    found = _crlf_findings(project)
    assert found
    for message in found:
        assert f"in {_SOURCE_NAMES[source]}," in message, message


# --- bhn-gqey.4: read-only by construction ------------------------------------------------------------------

_OLD_SECONDS = 1_000_000_000  # 2001: any file git rewrites gets a newer mtime


def _backdated(project: Path) -> dict[str, tuple[bytes | None, int]]:
    """Every entry of the git folder backdated to 2001, then its bytes (None for a folder or a link) and mtime."""
    for path in sorted((project / ".git").rglob("*"), reverse=True):
        os.utime(path, (_OLD_SECONDS, _OLD_SECONDS), follow_symlinks=False)
    return _git_folder(project)


def _git_folder(project: Path) -> dict[str, tuple[bytes | None, int]]:
    """Every entry of the git folder: its bytes (None for a folder or a link) and its mtime in nanoseconds."""
    found: dict[str, tuple[bytes | None, int]] = {}
    for path in sorted((project / ".git").rglob("*")):
        held = path.lstat()
        data = path.read_bytes() if stat.S_ISREG(held.st_mode) else None
        found[path.relative_to(project).as_posix()] = (data, held.st_mtime_ns)
    return found


_SPLIT = "Git keeps this repository's index split in two"


@pytest.mark.usefixtures("own_home")
def test_a_split_index_is_refused_and_left_untouched(project: Path) -> None:
    # bhn-gqey.4, invariant 2 (ignores.py:834): `ls-files` on a split index refreshed the shared part's mtime, and
    # the check passed. The index is read as a file now; its `link` extension refuses, and nothing is followed.
    _set_up(project, SealedBinaries.git)
    _commit(project, *_TRACKED_TEXT[:2])
    assert _git(project, "config", "core.splitIndex", "true").returncode == 0
    assert _git(project, "update-index", "--split-index").returncode == 0
    assert list((project / ".git").glob("sharedindex.*"))
    before = _backdated(project)
    assert _only(project, None, _SPLIT) == (IGNORES_SHADOWED,)
    assert _only(project, (f"{_RECORD}/model.py",), _SPLIT) == (IGNORES_SHADOWED,)
    assert _git_folder(project) == before
    assert _git(project, "ls-files").returncode == 0  # the proof: git's own read freshens the shared part
    assert _git_folder(project) != before


@pytest.mark.usefixtures("own_home")
def test_a_shared_index_left_behind_is_never_read_and_passes(project: Path) -> None:
    # Ruling 2: git keeps old `sharedindex.*` files after `--no-split-index` for splitIndex.sharedIndexExpire.
    # No command of the check reads them, so they don't refuse.
    _set_up(project, SealedBinaries.git)
    _commit(project, *_TRACKED_TEXT[:2])
    assert _git(project, "update-index", "--split-index").returncode == 0
    assert _git(project, "update-index", "--no-split-index").returncode == 0
    assert list((project / ".git").glob("sharedindex.*"))
    before = _backdated(project)
    assert _track(project) == []
    assert _track(project, (f"{_RECORD}/model.py",)) == []
    assert _git_folder(project) == before


def test_the_check_runs_no_filter_on_a_racily_clean_private_file(
    project: Path, tmp_path: Path, own_home: Path
) -> None:
    # bhn-gqey.4, invariant 1 (ignores.py:1378): `git diff-files` compared the index's stat data with the disk's
    # and hashed a racily clean file through its clean filter. Here a tracked private file below .benchhand/ has
    # the user's marking filter and a racily clean entry, and a record file was rewritten at another size.
    markers = tmp_path / "markers"
    markers.mkdir()
    (own_home / ".gitconfig").write_text(f'[filter "private"]\n\tclean = touch "{markers}/clean"; cat\n')
    _set_up(project, SealedBinaries.git)
    private = f"{_MACHINE}/private.txt"
    _plant(project, private, b"private\n")
    (project / ".gitattributes").write_bytes(f"/{private} filter=private\n".encode())
    record = f"{_RECORD}/model.py"
    _plant(project, record, b"old bytes\n")
    assert _user_git(project, own_home, "add", "-f", "--", private, ".gitattributes", record).returncode == 0
    assert _user_git(project, own_home, "add", "--", *_TRACKED_TEXT[:2]).returncode == 0
    assert _user_git(project, own_home, "commit", "-q", "-m", "c").returncode == 0
    for marker in markers.iterdir():
        marker.unlink()
    # The record is left as staged: since the final round (F1) any other bytes refuse as stale.
    os.utime(project / ".git" / "index", (_OLD_SECONDS, _OLD_SECONDS))  # every entry is now racily clean
    assert _track(project) == []
    assert _track(project, (record,)) == []
    assert list(markers.iterdir()) == []
    found = _user_git(project, own_home, "--no-optional-locks", "diff-files", "--name-only", "--", _MACHINE)
    assert found.returncode == 0  # the proof: the command the check ran before runs the filter
    assert [path.name for path in markers.iterdir()] == ["clean"]


_MANY_FILES = {
    "global manyFiles": ("global", ("feature.manyFiles",)),
    "global untrackedCache": ("global", ("core.untrackedCache",)),
    "repo both": ("repository", ("feature.manyFiles", "core.untrackedCache")),
}


@pytest.mark.parametrize("case", list(_MANY_FILES))
def test_many_files_and_the_untracked_cache_pass(project: Path, own_home: Path, case: str) -> None:
    # bhn-gqey.4, invariant 6 and ruling 3: global feature.manyFiles and core.untrackedCache refused (`_WEAK_STAT`).
    # The index they write (version 4, an `UNTR` extension, a zero trailer from git 2.40) is read, and setup and
    # seal pass with the git folder untouched; `git add` then stores the bytes.
    where, keys = _MANY_FILES[case]
    for key in keys:
        target = ["--file", str(own_home / ".gitconfig")] if where == "global" else []
        assert _user_git(project, own_home, "config", *target, key, "true").returncode == 0
    _set_up(project, SealedBinaries.git)
    record = f"{_RECORD}/model.py"
    _plant(project, record, b"record bytes\n")
    assert _user_git(project, own_home, "add", "--", *_TRACKED_TEXT[:2], record).returncode == 0
    assert _user_git(project, own_home, "commit", "-q", "-m", "c").returncode == 0
    assert _user_git(project, own_home, "status", "--porcelain").returncode == 0  # writes the untracked cache
    data = (project / ".git" / "index").read_bytes()
    assert b"UNTR" in data
    if "feature.manyFiles" in keys:
        assert data[4:8] == b"\0\0\0\x04"
    before = _backdated(project)
    assert _track(project) == []
    assert _track(project, (record,)) == []
    assert _git_folder(project) == before
    (project / record).write_bytes(b"new record bytes\n")
    assert _user_git(project, own_home, "add", "--all").returncode == 0
    assert _stored(project, record) == b"new record bytes\n"


def _hostile(project: Path, tmp_path: Path, home: Path) -> Path:
    """Every hook, a repository `core.fsmonitor` command, marking filter, diff and merge drivers on a path the
    check doesn't judge, the untracked cache and `feature.manyFiles`, each leaving a marker where it runs."""
    markers = tmp_path / "hostile-markers"
    markers.mkdir()
    _marking_hooks(project / ".git" / "hooks", markers)
    hook = tmp_path / "fsmonitor-hook"
    hook.write_text(f"#!/bin/sh\ntouch '{markers}/fsmonitor'\nprintf '/\\0'\n")
    hook.chmod(0o755)
    (home / ".gitconfig").write_text(
        f'[filter "mark"]\n\tclean = touch "{markers}/clean"; cat\n\tsmudge = touch "{markers}/smudge"; cat\n'
        f'[diff "mark"]\n\ttextconv = touch "{markers}/diff"; cat\n'
        f'[merge "mark"]\n\tdriver = touch "{markers}/merge"; false\n[feature]\n\tmanyFiles = true\n'
    )
    for key, value in (("core.fsmonitor", str(hook)), ("core.untrackedCache", "true")):
        assert _git(project, "config", key, value).returncode == 0
    (project / ".gitattributes").write_bytes(b"/docs/** filter=mark diff=mark merge=mark\n")
    _plant(project, "docs/guide.md", b"guide\n")
    return markers


def test_a_hostile_repository_passes_and_is_left_byte_for_byte(
    project: Path, tmp_path: Path, own_home: Path
) -> None:
    # bhn-gqey.4, invariant 1: the gate only reads and judges, whoever set the configuration. Its git folder,
    # backdated, keeps every byte and every mtime, and no hook, monitor or driver runs.
    _set_up(project, SealedBinaries.git)
    markers = _hostile(project, tmp_path, own_home)
    record = f"{_RECORD}/model.py"
    _plant(project, record, b"record bytes\n")
    paths = (".gitattributes", "docs/guide.md", *_TRACKED_TEXT[:2], record)
    assert _user_git(project, own_home, "add", "--", *paths).returncode == 0
    assert _user_git(project, own_home, "commit", "-q", "--no-verify", "-m", "c").returncode == 0
    for marker in markers.iterdir():
        marker.unlink()
    before = _backdated(project)
    assert _track(project) == []
    assert _track(project, (record,)) == []
    assert _git_folder(project) == before
    assert list(markers.iterdir()) == []
    assert _user_git(project, own_home, "status", "--porcelain").returncode == 0  # the proof: git runs them
    assert list(markers.iterdir()) != []


def _fake_version(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, version: str) -> None:
    """A `git` first on `PATH` that answers `git version` with `version` and runs the real git for the rest."""
    real = shutil.which("git")
    assert real is not None
    folder = tmp_path / "versioned-bin"
    folder.mkdir()
    (folder / "git").write_text(
        '#!/bin/sh\nfor word in "$@"; do last="$word"; done\n'
        f'if [ "$last" = version ]; then echo "git version {version}"; exit 0; fi\nexec \'{real}\' "$@"\n'
    )
    (folder / "git").chmod(0o755)
    monkeypatch.setenv("PATH", f"{folder}{os.pathsep}{os.environ['PATH']}")


@pytest.mark.usefixtures("own_home")
@pytest.mark.parametrize(
    ("version", "refused"),
    [
        ("2.33.8", True),
        ("2.34.0", True),
        ("2.34.1", True),
        ("2.34.2", False),
        ("2.35.1", True),
        ("2.35.2", False),
        ("2.36.0", False),
        ("3.0.0", False),
    ],
)
def test_a_git_below_the_floor_is_refused_by_name(
    project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, version: str, refused: bool
) -> None:
    # Ruling 6, raised in the final round (F2): 2.34.1 and 2.35.1 lack the safe.directory ownership check that
    # 2.34.2 and 2.35.2 brought, so they are refused before any discovery.
    _real_floor(monkeypatch)
    _set_up(project, SealedBinaries.git)
    _fake_version(tmp_path, monkeypatch, version)
    if refused:
        assert _only(project, None, "older than 2.34.2 (2.35.2 on the 2.35 line)") == (IGNORES_SHADOWED,)
        (action,) = [finding.action for finding in check_tracking(ProjectLayout(project), None)]
        assert action == (
            "Install git 2.34.2 or later (2.35.2 or later on the 2.35 line) and put it first on PATH, then try again."
        )
    else:
        assert _track(project) == []


@pytest.mark.usefixtures("own_home")
@pytest.mark.parametrize("version", ["2.34.1", "2.50.1", "garbage"])
def test_the_version_is_asked_before_any_repository_discovery(
    project: Path, monkeypatch: pytest.MonkeyPatch, version: str
) -> None:
    # Final round, F2: `git version` reads no repository, so it is the first git call; a git below the floor, or
    # one whose answer can't be parsed, is refused before any `config` or `rev-parse` of the repository runs.
    _real_floor(monkeypatch)
    _set_up(project, SealedBinaries.git)
    calls: list[list[str]] = []
    real = git_module._run

    def recorded(root: Path, args: Sequence[str], *rest: object) -> None:
        calls.append([arg for arg in args if not arg.startswith("core.fsmonitor") and arg != "-c"])
        if args[-1] == "version":
            sink = rest[0]
            sink.add(f"git version {version}\n".encode() if version != "garbage" else b"not a git\n")  # type: ignore[attr-defined]
            return
        real(root, args, *rest)  # type: ignore[arg-type]

    monkeypatch.setattr(git_module, "_run", recorded)
    found = _track(project)
    assert calls[0] == ["version"]
    if version == "2.50.1":
        assert found == []
        assert any(call[:1] == ["rev-parse"] for call in calls)  # discovery ran, after the version
    else:
        assert found and len(calls) == 1  # refused with no discovery call at all


@pytest.mark.parametrize(("version", "refused"), [("2.44.2", True), ("2.45.0", False)])
def test_a_partial_clone_is_refused_where_git_cant_be_stopped_from_fetching(
    tmp_path: Path, own_home: Path, monkeypatch: pytest.MonkeyPatch, version: str, refused: bool
) -> None:
    # Ruling 9: GIT_NO_LAZY_FETCH came in git 2.45 (RelNotes 2.45.0); the version decides, before any object read.
    if not _git_at_least(2, 45):
        pytest.skip("the real git under the version must honour GIT_NO_LAZY_FETCH for the passing case")
    clone = _cloned(tmp_path, "--filter=blob:none")
    fetched = _upload_marker(clone, tmp_path)
    _restore(clone, SealedBinaries.git)
    _fake_version(tmp_path, monkeypatch, version)
    assert _track(clone) == ([(IGNORES_SHADOWED, _PARTIAL_MESSAGE)] if refused else [])
    if (
        refused
    ):  # final round, P2-4: below 2.45 a fetch can't clear the refusal, which keys on the promisor markers
        (action,) = [finding.action or "" for finding in check_tracking(ProjectLayout(clone), None)]
        assert action == _PARTIAL_ACTION
        assert "fetch" not in action.lower().replace("from fetching", "")
    assert not fetched.exists()


@pytest.mark.usefixtures("own_home")
def test_dubious_ownership_is_its_own_finding_and_safe_directory_is_never_set(
    project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Rulings 5 and 10: git's refusal of a repository owned by another user reached the user as "Git couldn't
    # say ..."; it is a fixed finding naming safe.directory now, and no call of the check sets safe.directory.
    if not _git_at_least(2, 36):
        pytest.skip("GIT_TEST_ASSUME_DIFFERENT_OWNER came in git 2.36")
    _set_up(project, SealedBinaries.git)
    log = _logged_git(tmp_path, monkeypatch)
    real = shutil.which("git")
    assert real is not None
    folder = tmp_path / "owner-bin"
    folder.mkdir()
    (folder / "git").write_text(f"#!/bin/sh\nGIT_TEST_ASSUME_DIFFERENT_OWNER=1 exec '{real}' \"$@\"\n")
    (folder / "git").chmod(0o755)
    monkeypatch.setenv("PATH", f"{folder}{os.pathsep}{os.environ['PATH']}")
    assert _track(project) == [(IGNORES_SHADOWED, _cause(GitFailure.ownership))]
    assert "`git config --global --add safe.directory <project>`" in (
        ignores_module._unanswered(IGNORES_SHADOWED, GitFailure.ownership).action or ""
    )
    assert not log.exists() or all("safe.directory" not in " ".join(call) for call in _calls(log))


def test_no_source_of_benchhand_sets_safe_directory() -> None:
    # Ruling 10: benchhand never sets `safe.directory`, in any configuration file or `-c`. A string that is the key
    # alone, or a `key=value` setting of it, anywhere in benchhand-core's source would be one.
    package = Path(ignores_module.__file__).parents[1]
    setting = []
    for source in sorted(package.rglob("*.py")):
        for node in ast.walk(ast.parse(source.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                value = node.value.strip().lower()
                if value == "safe.directory" or "safe.directory=" in value.replace(" ", ""):
                    setting.append(source.name)
    assert setting == []


# --- setup's cleanup after a refused check (ruling H1) ----------------------------------------------------


def test_remove_created_removes_what_the_restore_made_and_keeps_what_existed(project: Path) -> None:
    _plant(project, f"{_MACHINE}/{GITIGNORE}", b"# the user's edit\n")
    anchor = ProjectAnchor.open(ProjectLayout(project))
    try:
        result = restore_managed_files(anchor, SealedBinaries.git)
        assert isinstance(result, IgnoresResult)
        assert (result.restored, result.created) == ((GITIGNORE, GITATTRIBUTES), (GITATTRIBUTES,))
        assert remove_created(anchor, result) == (GITATTRIBUTES,)
        assert remove_created(anchor, result) == ()  # already gone
    finally:
        anchor.close()
    assert sorted(path.name for path in (project / _MACHINE).iterdir()) == [GITIGNORE]
    assert (project / _MACHINE / GITIGNORE).read_bytes() == render_gitignore(SealedBinaries.git)


@pytest.mark.usefixtures("own_home")
def test_a_refused_setup_leaves_no_managed_file_it_made(project: Path) -> None:
    # Setup's order: restore inside `.benchhand/`, check the real tree, and on a refusal remove what it made.
    (project / ".gitignore").write_bytes(b".benchhand/\n")
    anchor = ProjectAnchor.open(ProjectLayout(project))
    try:
        result = restore_managed_files(anchor, None)
        assert isinstance(result, IgnoresResult)
        assert _codes(project) == {IGNORES_SHADOWED}
        assert remove_created(anchor, result) == (GITIGNORE, GITATTRIBUTES)
    finally:
        anchor.close()
    assert list((project / _MACHINE).iterdir()) == []


# --- restore ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize("choice", _CHOICES)
def test_restore_writes_both_files_and_reports_each(project: Path, choice: SealedBinaries) -> None:
    result = _restore(project, choice)
    assert result.restored == (GITIGNORE, GITATTRIBUTES)
    assert [(finding.code, finding.path) for finding in result.findings] == [
        (IGNORES_RESTORED, f"{_MACHINE}/{GITIGNORE}"),
        (IGNORES_RESTORED, f"{_MACHINE}/{GITATTRIBUTES}"),
    ]
    assert (project / _MACHINE / GITIGNORE).read_bytes() == render_gitignore(choice)
    assert (project / _MACHINE / GITATTRIBUTES).read_bytes() == render_gitattributes(choice)
    assert (project / ".gitignore").read_bytes() == b"*.step\n*.stl\n*.FCStd\n"  # FR-026


def test_an_unchanged_pair_is_not_rewritten_or_reported(project: Path) -> None:
    _restore(project, SealedBinaries.git)
    before = {name: (project / _MACHINE / name).stat().st_ino for name in (GITIGNORE, GITATTRIBUTES)}
    result = _restore(project, SealedBinaries.git)
    assert (result.restored, result.findings) == ((), ())
    assert {name: (project / _MACHINE / name).stat().st_ino for name in before} == before


@pytest.mark.parametrize("name", [GITIGNORE, GITATTRIBUTES])
def test_a_hand_edited_file_is_restored_and_reported(project: Path, name: str) -> None:
    _restore(project, SealedBinaries.lfs)
    target = project / _MACHINE / name
    target.write_bytes(target.read_bytes() + b"!/objects/\n")
    result = _restore(project, SealedBinaries.lfs)
    assert result.restored == (name,)
    assert [finding.code for finding in result.findings] == [IGNORES_RESTORED]
    wanted = (
        render_gitignore(SealedBinaries.lfs)
        if name == GITIGNORE
        else render_gitattributes(SealedBinaries.lfs)
    )
    assert target.read_bytes() == wanted


def test_a_changed_choice_rewrites_only_what_differs(project: Path) -> None:
    _restore(project, SealedBinaries.ignored)
    result = _restore(project, SealedBinaries.git)
    assert result.restored == (GITIGNORE,)  # the attributes are the same under `ignored` and `git`


def test_an_emptied_file_is_restored(project: Path) -> None:
    _restore(project, None)
    (project / _MACHINE / GITIGNORE).write_bytes(b"")
    assert _restore(project, None).restored == (GITIGNORE,)


# --- the path boundary (FR-063, analyze S1) ---------------------------------------------------------------


def test_a_linked_machine_folder_is_refused_and_nothing_outside_is_written(
    project: Path, tmp_path: Path
) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (project / _MACHINE).symlink_to(outside, target_is_directory=True)
    anchor = ProjectAnchor.open(ProjectLayout(project))
    try:
        result = restore_managed_files(anchor, SealedBinaries.lfs)
    finally:
        anchor.close()
    assert isinstance(result, PathRefusal)
    assert result.finding.code == PATH_REFUSED
    assert str(tmp_path) not in result.finding.message
    assert list(outside.iterdir()) == []


@pytest.mark.parametrize("name", [GITIGNORE, GITATTRIBUTES])
def test_a_hard_linked_managed_file_is_replaced_not_written_through(
    project: Path, tmp_path: Path, name: str
) -> None:
    (project / _MACHINE).mkdir()
    victim = tmp_path / "victim.txt"
    victim.write_bytes(b"precious")
    os.link(victim, project / _MACHINE / name)
    assert name in _restore(project, None).restored
    assert victim.read_bytes() == b"precious"  # a rename, so the other link keeps its bytes
    assert (project / _MACHINE / name).read_bytes() != b"precious"


@pytest.mark.parametrize("name", [GITIGNORE, GITATTRIBUTES])
def test_a_linked_managed_file_is_refused_and_its_target_untouched(
    project: Path, tmp_path: Path, name: str
) -> None:
    (project / _MACHINE).mkdir()
    victim = tmp_path / "victim.txt"
    victim.write_bytes(b"precious")
    (project / _MACHINE / name).symlink_to(victim)
    anchor = ProjectAnchor.open(ProjectLayout(project))
    try:
        result = restore_managed_files(anchor, None)
    finally:
        anchor.close()
    refusal = result.refusal if isinstance(result, IgnoresRefused) else result
    assert isinstance(refusal, PathRefusal)
    assert refusal.finding.code == PATH_REFUSED
    assert victim.read_bytes() == b"precious"
    if name == GITATTRIBUTES:
        # The ignore file was repaired first; the result is the refusal variant, never a success.
        assert isinstance(result, IgnoresRefused)
        assert not isinstance(result, IgnoresResult)
        assert result.restored == (GITIGNORE,)
        assert [(finding.code, finding.path) for finding in result.findings] == [
            (IGNORES_RESTORED, f"{_MACHINE}/{GITIGNORE}"),
            (PATH_REFUSED, f"{_MACHINE}/{GITATTRIBUTES}"),
        ]
        assert (project / _MACHINE / GITIGNORE).read_bytes() == render_gitignore(None)
    else:
        assert isinstance(result, PathRefusal)  # nothing was completed, so the refusal alone


def test_a_caller_reading_only_the_findings_sees_the_error_of_a_partial_restore(
    project: Path, tmp_path: Path
) -> None:
    (project / _MACHINE).mkdir()
    victim = tmp_path / "victim.txt"
    victim.write_bytes(b"precious")
    (project / _MACHINE / GITATTRIBUTES).symlink_to(victim)
    anchor = ProjectAnchor.open(ProjectLayout(project))
    try:
        result = restore_managed_files(anchor, None)
    finally:
        anchor.close()
    assert isinstance(result, IgnoresRefused)
    assert Severity.error in {finding.severity for finding in result.findings}
    assert str(tmp_path) not in "".join(finding.message for finding in result.findings)
