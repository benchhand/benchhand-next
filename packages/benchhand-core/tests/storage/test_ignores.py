# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The managed ignore files against real git: `git check-ignore -v` and `git check-attr` on planted paths, the
restore of a hand-edited file, and the refusal of a link (spec 003, FR-015, FR-026 to FR-031, FR-063, FR-070;
research R10; plan-review C2; analyze check S1)."""

from __future__ import annotations

import os
import subprocess
import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from benchhand_contracts.models.common.finding_schema import Severity
from benchhand_contracts.models.record.product_schema import SealedBinaries
from benchhand_core.storage import ProjectLayout
from benchhand_core.storage import git as git_module
from benchhand_core.storage import ignores as ignores_module
from benchhand_core.storage.git import GitFailure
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
    assert all("core.attributesFile" in message and str(tmp_path) not in message for _, message in findings)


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


@pytest.mark.usefixtures("own_home")
def test_a_folder_git_cant_use_as_a_repository_is_refused(tmp_path: Path) -> None:
    alone = tmp_path / "alone"
    alone.mkdir()
    (alone / ".git").write_text(f"gitdir: {tmp_path / 'nowhere'}\n")  # git stops here and finds no repository
    _restore(alone, None)
    code, message = _unanswered(alone)
    assert code == IGNORES_SHADOWED
    assert GitFailure.exit.value in message


@pytest.mark.usefixtures("own_home")
def test_a_missing_git_is_refused_not_passed(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _restore(project, None)
    monkeypatch.setenv("PATH", str(project / "no-such-folder"))
    assert _unanswered(project) == (
        IGNORES_SHADOWED,
        f"Git couldn't say which rules apply to the record files: {GitFailure.unavailable.value}. Nothing may be "
        "tracked until it can.",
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
    assert (code, GitFailure.no_input.value in message) == (IGNORES_SHADOWED, True)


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
    assert (code, GitFailure.timeout.value in message) == (IGNORES_SHADOWED, True)


@pytest.mark.usefixtures("own_home")
def test_too_much_output_is_refused_not_passed(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _set_up(project, SealedBinaries.git)
    monkeypatch.setattr(git_module, "GIT_OUTPUT_LIMIT", 64)
    code, message = _unanswered(project)
    assert (code, GitFailure.too_long.value in message) == (IGNORES_SHADOWED, True)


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
def test_a_filter_driver_named_unset_is_refused_and_never_run(project: Path, tmp_path: Path) -> None:
    # `filter=unset` prints as `unset`, as `-filter` does, yet git runs the driver of that name.
    _set_up(project, SealedBinaries.git)
    markers = _marking_driver(project, tmp_path, "unset")
    (project / ".git" / "info" / "attributes").write_bytes(b".benchhand/** filter=unset\n")
    assert _attr(project, f"{_RECORD}/model.py", "filter") == "unset"
    assert _only(project, None, "filter driver named `unset` or `unspecified`") == (IGNORES_CONVERTED,)
    assert list(markers.iterdir()) == []
    _runs_both_ways(project, f"{_RECORD}/model.py", markers)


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
    assert [folder.parent for folder in made] == [scratch]  # one private folder, below the temporary folder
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
