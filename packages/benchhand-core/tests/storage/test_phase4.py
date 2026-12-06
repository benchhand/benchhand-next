# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Phase 4 of bhn-gqey.3 (spec 003, FR-065; CWE-532): the storage log writer carries no free text.

One pin per fail-open path the FULL review at fcd74165 found (F1-F5, item 7). Each test reads only the public
surface and names no type that fcd74165 lacked, so it runs there too and fails there by behaviour: a marker is
shown, a refusal doesn't come, or a debug form holds contents. Every credential-shaped value is joined at run time
from neutral fragments.
"""

from __future__ import annotations

import ast
import errno
import subprocess
import sys
from collections.abc import Iterator
from enum import IntEnum, StrEnum
from pathlib import Path, PosixPath
from typing import Any

import pytest
from benchhand_contracts import Finding
from benchhand_core.storage import (
    ProjectLayout,
    StateOpening,
    StateUnavailable,
    credentials,
    privacy,
    storage_registry,
)
from benchhand_core.storage.layout import state_subfolder_digest
from benchhand_core.storage.paths import PathRefusal, ProjectAnchor, RootName, SafeRoot
from benchhand_core.storage.state import StateDatabase

from .conftest import minted_count, minted_name, name_of

MARK = "SECRET" + "MARK" + "V92"
"""The probe marker, joined at run time; no byte of it may be shown."""
_REGISTRY = getattr(privacy, "LogMessage", None)
_MSG: Any = _REGISTRY.log_opened if _REGISTRY is not None else "storage"
"""A registry member; fcd74165's plain `str` there, so a red run on it reaches the behaviour under test."""
STORAGE = Path(__file__).resolve().parents[2] / "src" / "benchhand_core" / "storage"
REPO = Path(__file__).resolve().parents[4]


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "home"
    folder.mkdir()
    monkeypatch.setenv("HOME", str(folder))
    return folder.resolve()


@pytest.fixture
def project(home: Path) -> Path:
    root = home / "project"
    (root / ".git").mkdir(parents=True)
    return root


@pytest.fixture
def anchor(project: Path) -> Iterator[ProjectAnchor]:
    with ProjectAnchor.open(ProjectLayout(project)) as opened:
        yield opened


def _refusal(anchor: ProjectAnchor, project: Path, name: str) -> PathRefusal:
    link = project / ".benchhand" / "logs" / name
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(project / "elsewhere")
    root = anchor.root(RootName.logs)
    assert isinstance(root, SafeRoot), root
    with root:
        refused = root.open_file(name)
    assert isinstance(refused, PathRefusal), refused
    return refused


def _state_finding(project: Path, home: Path, name: str) -> Finding:
    state_dir = home / name
    layout = ProjectLayout(project.resolve())
    layout.state_subfolder(state_dir).mkdir(parents=True)
    layout.state_project_file(state_dir).write_text(f"{project.parent}/someone-else\n")
    opening: StateOpening = storage_registry().open(ProjectLayout(project), state_dir)
    if isinstance(opening.state, StateDatabase):
        opening.state.close()
    assert isinstance(opening.state, StateUnavailable), opening
    (finding,) = opening.findings
    return finding


def _shown_or_refused(value: object) -> str:
    """The line `value` makes as a field, or `""` when the writer refuses it with `TypeError`."""
    try:
        return privacy.shown_line(_MSG, {"path": value})
    except TypeError:
        return ""


def _text_types() -> list[type]:
    """Every field type `storage.privacy` exports that wraps a whole `str` and isn't a name: fcd74165's `Text`."""
    names = ("Text", "FreeText", "Line", "Message")
    return [getattr(privacy, name) for name in names if isinstance(getattr(privacy, name, None), type)]


# F1 and F3a: no free text reaches the writer.

_KEY = "\\u0074" + "oken"
_RECIPES = {
    "f1-json-escaped-key": '{"' + _KEY + '": "' + MARK + '"}',
    "f1-decoded-worker-fragment": '{"data": "' + _KEY + "=" + MARK + '"}',
    "f3a-url-tab-path": "https://example.invalid\t/srv/" + MARK,
}


@pytest.mark.parametrize("recipe", sorted(_RECIPES))
def test_no_field_type_takes_a_phase_4_recipe_as_text(recipe: str) -> None:
    """F1, F3a: the recipe goes in by no type but a name; a bare `str` and any text type are refused or show
    nothing of it."""
    text = _RECIPES[recipe]
    assert _shown_or_refused(text) == ""
    for kind in _text_types():
        assert MARK not in _shown_or_refused(kind(text)), kind


def test_the_writer_refuses_a_str_before_it_writes(anchor: ProjectAnchor, project: Path, home: Path) -> None:
    from benchhand_core.storage.logs import StorageLog, create_log

    log = create_log(anchor, "storage.log")
    assert isinstance(log, StorageLog), log
    with log, pytest.raises(TypeError):
        log.write(_MSG, path=_RECIPES["f1-json-escaped-key"])  # pyright: ignore[reportArgumentType]
    assert (project / ".benchhand" / "logs" / "storage.log").read_bytes() == b""


def test_a_message_outside_the_registry_is_refused() -> None:
    with pytest.raises(TypeError):
        privacy.shown_line("storage.log_opened", {})  # pyright: ignore[reportArgumentType]
    with pytest.raises(TypeError):
        privacy.shown_line(MARK, {})  # pyright: ignore[reportArgumentType]


def test_a_message_outside_the_registry_fails_type_checking(tmp_path: Path) -> None:
    """The type checker refuses a `str` message, and takes a registry member: the check can pass and fail."""
    bad, good = tmp_path / "bad.py", tmp_path / "good.py"
    head = "from benchhand_core.storage.logs import LogMessage, StorageLog\n\n\ndef f(log: StorageLog) -> None:\n"
    bad.write_text(head + "    log.write('storage.log_opened')\n")
    good.write_text(head + "    log.write(LogMessage.log_opened, path=log.name)\n")
    pyright = Path(sys.executable).parent / "pyright"
    run = [str(pyright), "--pythonpath", sys.executable]
    failed = subprocess.run([*run, str(bad)], capture_output=True, text=True, cwd=tmp_path, check=False)
    passed = subprocess.run([*run, str(good)], capture_output=True, text=True, cwd=tmp_path, check=False)
    assert failed.returncode == 1 and "LogMessage" in failed.stdout, failed.stdout
    assert passed.returncode == 0, passed.stdout


# F2: the findings read a name's components as words too.

_BEARER = "Bear" + "er"


def test_a_scheme_then_a_marker_is_removed_from_a_name() -> None:
    assert privacy.shown_name(minted_name(_BEARER, MARK)) == f"{privacy.REMOVED}/{privacy.REMOVED}"
    assert privacy.shown_name(name_of(f"{_BEARER}/{MARK}")) == f"{privacy.REMOVED}/{privacy.REMOVED}"


def test_a_scheme_then_a_marker_is_removed_from_a_path_refusal(anchor: ProjectAnchor, project: Path) -> None:
    finding = _refusal(anchor, project, f"{_BEARER}/{MARK}").finding
    assert MARK not in finding.model_dump_json() and MARK not in repr(finding)


def test_a_scheme_then_a_marker_is_removed_from_a_state_finding(project: Path, home: Path) -> None:
    finding = _state_finding(project, home, f"{_BEARER}/{MARK}")
    assert MARK not in finding.model_dump_json() and MARK not in repr(finding)


def test_a_scheme_then_a_marker_is_removed_from_a_log_line() -> None:
    line = privacy.shown_line(_MSG, {"path": minted_name(_BEARER, MARK)})
    assert MARK not in line and "removed=" in line


def test_a_tool_secret_flag_in_a_name_in_its_shape_is_removed() -> None:
    """A name component in the shown shape (single interior spaces) still meets every row: the tool-flag row
    removes `sshpass -p <marker>` where the shape rule alone would show it."""
    component = "ssh" + "pass -p " + MARK
    assert privacy.shown_name(minted_name(component)) == privacy.REMOVED
    assert MARK not in privacy.shown_line(_MSG, {"path": minted_name("bin", component)})


# F3b: containment on normalised components; a `..` is now removed, not raised (bhn-gqey.11, Q4).

_HOST = privacy._Spec("storage.test_host", (("p", privacy.HostPath),))


def test_a_host_path_with_a_dot_dot_is_removed(home: Path) -> None:
    host = privacy.HostPath(PosixPath(f"{home}/../outside/{MARK}"))
    assert privacy._shown(_HOST, {"p": host}) == f"{_HOST.id}\tp={privacy.REMOVED}\tremoved=1"


def test_a_dot_dot_path_is_no_host_path_under_home(home: Path) -> None:
    assert privacy.shown_host_path(privacy.HostPath(PosixPath(f"{home}/../outside/{MARK}"))) is None
    assert privacy.shown_host_path(privacy.HostPath(PosixPath(home)), minted_name("..", MARK)) is None
    (home / "a").mkdir()
    assert privacy.shown_host_path(privacy.HostPath(PosixPath(home / "a"))) == "~/a"


# F4: exact types.


class _Count(int):
    def __str__(self) -> str:
        return MARK

    __repr__ = __str__


class _Label(StrEnum):
    planted = MARK


class _Number(IntEnum):
    planted = 7


@pytest.mark.parametrize(
    "value", [_Count(3), _Label.planted, _Number.planted], ids=["int-sub", "strenum", "intenum"]
)
def test_an_inexact_or_unapproved_field_is_refused(value: object) -> None:
    with pytest.raises(TypeError):
        privacy.shown_line(_MSG, {"path": value})


def test_exact_bools_counts_and_approved_enums_are_shown() -> None:
    from benchhand_contracts.models.common.finding_schema import Severity

    spec = privacy._Spec("storage.test_typed", (("n", privacy.Count), ("ok", bool), ("level", Severity)))
    line = privacy._shown(spec, {"n": minted_count(3), "ok": False, "level": Severity.warning})
    assert line.endswith("\tn=3\tok=false\tlevel=warning")


def _calls(tree: ast.AST, name: str) -> Iterator[ast.Call]:
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            called = (
                func.id
                if isinstance(func, ast.Name)
                else func.attr
                if isinstance(func, ast.Attribute)
                else ""
            )
            if called == name:
                yield node


# F5: debug forms show a type and a length only.


def test_no_wrapper_repr_or_str_shows_its_contents(home: Path) -> None:
    digest = state_subfolder_digest(ProjectLayout(Path("/nonexistent-project")))
    values = [
        (minted_name("a", MARK), MARK),
        (minted_name(MARK.lower()), MARK.lower()),
        (privacy.HostPath(PosixPath(home / MARK)), MARK),
        (privacy.ErrnoName(errno.ENOENT), "ENOENT"),
        (digest, digest.value),
        (minted_count(424242), "424242"),
    ]
    for value, content in values:
        assert content not in repr(value) and content not in str(value), type(value).__name__
        assert type(value).__name__ in repr(value)


def test_no_refusal_repr_shows_its_parts(anchor: ProjectAnchor, project: Path) -> None:
    refused = _refusal(anchor, project, MARK)
    assert MARK not in repr(refused) and MARK not in str(refused)
    assert repr(refused) == f"PathRefusal(len={len(refused.parts)})"


# Item 7: recognition decides presence only.


def test_no_merged_span_is_offered_and_no_render_site_reads_one() -> None:
    """`Found.spans`, the merge of match offsets, is gone; no module that renders calls `find` or a row's
    `spans`, so no offset reaches a rendered boundary."""
    assert not hasattr(credentials.Found, "spans")
    sites = [
        f"{name}:{call.lineno}"
        for name in ("privacy.py", "logs.py", "paths.py", "state.py", "layout.py")
        for word in ("spans", "find")
        for call in _calls(ast.parse((STORAGE / name).read_text(encoding="utf-8")), word)
        if isinstance(call.func, ast.Attribute)
        and isinstance(call.func.value, ast.Name)
        and call.func.value.id in ("credentials", "rule", "rules")
    ]
    assert sites == []
