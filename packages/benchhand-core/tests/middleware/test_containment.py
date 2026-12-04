# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Containment of reported files (spec 011, FR-065; research R18): a reported input is opened only inside the
project or a named root, through a walk that follows no link, and only as a regular file. Each refusal gives
``chain.provenance.input_outside_roots`` with no digest and no resolved outside path."""

from __future__ import annotations

import errno
import fcntl
import hashlib
import os
import subprocess
import sys
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from benchhand_core.middleware import (
    CallContext,
    InputOutsideRoots,
    NamedRoot,
    ReportedInput,
    Surface,
    ToolReport,
    containment,
    findings,
)

from .conftest import assert_findings_match_contract

PROJECT_BYTES = b"name: bracket\n"
OUTSIDE_BYTES = b"outside-secret\n"
CONFIG_BYTES = b"theme = 'dark'\n"


@dataclass(frozen=True)
class Tree:
    """A temp project, a user-config folder and an outside folder, each with one file."""

    project: Path
    config: Path
    outside: Path


@pytest.fixture
def tree(tmp_path: Path) -> Tree:
    project, config, outside = tmp_path / "project", tmp_path / "config", tmp_path / "outside"
    (project / "hw").mkdir(parents=True)
    (project / "hw" / "part.yaml").write_bytes(PROJECT_BYTES)
    config.mkdir()
    (config / "user.toml").write_bytes(CONFIG_BYTES)
    outside.mkdir()
    (outside / "part.yaml").write_bytes(OUTSIDE_BYTES)
    (project / "hw" / "out-file").symlink_to(outside / "part.yaml")
    (project / "hw" / "out-folder").symlink_to(outside, target_is_directory=True)
    (project / "hw" / "in-file").symlink_to(project / "hw" / "part.yaml")
    (config / "out-file").symlink_to(outside / "part.yaml")
    return Tree(project=project, config=config, outside=outside)


def call_context(project: Path | None, config: Path | None = None) -> CallContext:
    return CallContext(
        project_root=project,
        session_id="session",
        call_id="call",
        benchhand_version="0.0.0",
        surface=Surface.mcp,
        user_config_root=config,
    )


def read_all(report: ToolReport, given: str | Path) -> bytes:
    with report.open_input(given) as handle:
        return handle.read()


def assert_refused(report: ToolReport, given: str, tree: Tree) -> None:
    with pytest.raises(InputOutsideRoots) as refused:
        report.open_input(given)
    finding = refused.value.finding
    assert finding.code == findings.PROVENANCE_INPUT_OUTSIDE_ROOTS
    assert finding.subject == findings.INPUT_PATH_SUBJECT
    assert_findings_match_contract([finding])
    assert report.inputs == []
    assert report.refusals == [finding]
    shown = finding.model_dump_json().replace(given, "") if given else finding.model_dump_json()
    for outside in {str(tree.outside), os.path.realpath(tree.outside)}:
        assert outside not in shown, "the finding names an outside path the tool didn't give"


@pytest.mark.parametrize("given", ["hw/part.yaml", "hw/../hw/part.yaml", "./hw/part.yaml", "hw/in-file"])
def test_a_project_file_is_hashed_with_a_project_relative_path(tree: Tree, given: str) -> None:
    report = ToolReport(call_context(tree.project))
    assert read_all(report, given) == PROJECT_BYTES
    assert report.inputs == [ReportedInput(None, "hw/part.yaml", hashlib.sha256(PROJECT_BYTES).hexdigest())]
    assert report.refusals == []


def test_an_absolute_path_inside_the_project_is_stamped_relative_to_it(tree: Tree) -> None:
    report = ToolReport(call_context(tree.project))
    assert read_all(report, tree.project / "hw" / "part.yaml") == PROJECT_BYTES
    assert [(entry.root, entry.path) for entry in report.inputs] == [(None, "hw/part.yaml")]


@pytest.mark.parametrize("with_project", [True, False])
def test_a_user_config_file_is_stamped_by_its_root(tree: Tree, with_project: bool) -> None:
    report = ToolReport(call_context(tree.project if with_project else None, config=tree.config))
    assert read_all(report, str(tree.config / "user.toml")) == CONFIG_BYTES
    digest = hashlib.sha256(CONFIG_BYTES).hexdigest()
    assert report.inputs == [ReportedInput(NamedRoot.user_config, "user.toml", digest)]


def outside_file(tree: Tree) -> str:
    return str(tree.outside / "part.yaml")


REFUSED: dict[str, Callable[[Tree], str]] = {
    "absolute path outside the project": outside_file,
    "dot-dot escape": lambda tree: "../outside/part.yaml",
    "dot-dot escape below a folder": lambda tree: "hw/../../outside/part.yaml",
    "link inside the project to an outside file": lambda tree: "hw/out-file",
    "link inside the project to an outside folder": lambda tree: "hw/out-folder/part.yaml",
    "link inside a named root to an outside file": lambda tree: str(tree.config / "out-file"),
    "directory": lambda tree: "hw",
    "the project folder itself": lambda tree: ".",
    "Windows-style relative path": lambda tree: "hw\\part.yaml",
    "Windows-style escape": lambda tree: "..\\outside\\part.yaml",
    "Windows drive path": lambda tree: "C:\\outside\\part.yaml",
    "Windows drive path with slashes": lambda tree: "C:/outside/part.yaml",
    "empty path": lambda tree: "",
    "NUL in the path": lambda tree: "hw/part.yaml\0x",
}


@pytest.mark.parametrize("case", REFUSED.keys())
def test_a_path_that_escapes_the_roots_is_refused(tree: Tree, case: str) -> None:
    report = ToolReport(call_context(tree.project, config=tree.config))
    assert_refused(report, REFUSED[case](tree), tree)


def test_the_finding_names_a_relative_given_path_as_its_path(tree: Tree) -> None:
    report = ToolReport(call_context(tree.project))
    with pytest.raises(InputOutsideRoots) as refused:
        report.open_input("hw/out-file")
    assert refused.value.finding.path == "hw/out-file"
    assert "hw/out-file" not in refused.value.finding.message


def test_an_absolute_given_path_is_named_nowhere_in_the_finding(tree: Tree) -> None:
    report = ToolReport(call_context(tree.project))
    with pytest.raises(InputOutsideRoots) as refused:
        report.open_input(outside_file(tree))
    finding = refused.value.finding
    assert finding.path is None
    assert finding.subject == findings.INPUT_PATH_SUBJECT
    assert str(tree.outside.parent) not in finding.model_dump_json()
    assert str(tree.outside.parent) not in str(refused.value)


@pytest.mark.parametrize("given", ["", "../outside/part.yaml", "hw\\part.yaml"])
def test_a_given_path_that_is_not_a_project_path_is_named_by_the_input_path_subject(
    tree: Tree, given: str
) -> None:
    report = ToolReport(call_context(tree.project))
    with pytest.raises(InputOutsideRoots) as refused:
        report.open_input(given)
    finding = refused.value.finding
    assert (finding.path, finding.subject) == (None, findings.INPUT_PATH_SUBJECT)
    assert not given or given not in finding.message


@pytest.mark.parametrize("given", ["hw/part.yaml", "user.toml"])
def test_a_call_with_no_project_refuses_a_relative_path(tree: Tree, given: str) -> None:
    assert_refused(ToolReport(call_context(None, config=tree.config)), given, tree)


def test_a_call_with_no_project_refuses_a_file_outside_every_named_root(tree: Tree) -> None:
    report = ToolReport(call_context(None, config=tree.config))
    assert_refused(report, outside_file(tree), tree)
    assert_refused(ToolReport(call_context(None)), str(tree.project / "hw" / "part.yaml"), tree)


def swap_after_check(monkeypatch: pytest.MonkeyPatch, swap: Callable[[], None]) -> None:
    """Run ``swap`` after the realpath check passed and before the walk opens anything."""
    check = containment._locate

    def check_then_swap(*arguments: Any) -> Any:
        located = check(*arguments)
        swap()
        return located

    monkeypatch.setattr(containment, "_locate", check_then_swap)


@dataclass(frozen=True)
class Decoy:
    """A project below a base folder, and an outside decoy tree laid out like it."""

    base: Path
    project: Path
    decoy: Path


@pytest.fixture
def decoy(tmp_path: Path) -> Decoy:
    base, decoy = tmp_path / "base", tmp_path / "decoy"
    for top, content in ((base, PROJECT_BYTES), (decoy, OUTSIDE_BYTES)):
        (top / "project" / "hw").mkdir(parents=True)
        (top / "project" / "hw" / "part.yaml").write_bytes(content)
    return Decoy(base=base, project=base / "project", decoy=decoy)


def swap_for_decoy(decoy: Decoy) -> None:
    """Swap the project's parent folder for a link to the decoy tree."""
    decoy.base.rename(decoy.base.with_name("base-before"))
    decoy.base.symlink_to(decoy.decoy, target_is_directory=True)


def test_a_root_ancestor_swapped_for_a_link_after_the_check_does_not_move_the_open(
    decoy: Decoy, monkeypatch: pytest.MonkeyPatch
) -> None:
    swap_after_check(monkeypatch, lambda: swap_for_decoy(decoy))
    report = ToolReport(call_context(decoy.project))
    assert read_all(report, "hw/part.yaml") == PROJECT_BYTES
    assert report.inputs[0].sha256 == hashlib.sha256(PROJECT_BYTES).hexdigest()


def test_a_root_ancestor_swapped_for_a_link_after_the_root_was_pinned_is_refused(
    decoy: Decoy, monkeypatch: pytest.MonkeyPatch
) -> None:
    pin = containment._pin_roots

    def pin_then_swap(context: CallContext) -> list[containment._PinnedRoot]:
        pinned = pin(context)
        swap_for_decoy(decoy)
        return pinned

    monkeypatch.setattr(containment, "_pin_roots", pin_then_swap)
    report = ToolReport(call_context(decoy.project))
    with pytest.raises(InputOutsideRoots) as refused:
        report.open_input("hw/part.yaml")
    assert "root folder that changed" in refused.value.finding.message
    assert report.inputs == []


def test_a_parent_folder_swapped_for_an_outside_link_after_the_check_fails_the_open(
    tree: Tree, monkeypatch: pytest.MonkeyPatch
) -> None:
    hw = tree.project / "hw"

    def swap() -> None:
        hw.rename(tree.project / "hw-before")
        hw.symlink_to(tree.outside, target_is_directory=True)

    swap_after_check(monkeypatch, swap)
    report = ToolReport(call_context(tree.project))
    assert_refused(report, "hw/part.yaml", tree)


def test_a_file_swapped_for_an_outside_link_after_the_check_fails_the_open(
    tree: Tree, monkeypatch: pytest.MonkeyPatch
) -> None:
    part = tree.project / "hw" / "part.yaml"

    def swap() -> None:
        part.unlink()
        part.symlink_to(tree.outside / "part.yaml")

    swap_after_check(monkeypatch, swap)
    report = ToolReport(call_context(tree.project))
    assert_refused(report, "hw/part.yaml", tree)


def test_the_returned_handle_reads_the_file_the_check_opened(tree: Tree) -> None:
    part = tree.project / "hw" / "part.yaml"
    report = ToolReport(call_context(tree.project))
    with report.open_input("hw/part.yaml") as handle:
        replacement = tree.project / "hw" / "replacement"
        replacement.write_bytes(OUTSIDE_BYTES)
        replacement.replace(part)
        read = handle.read()
    assert read == PROJECT_BYTES
    assert report.inputs[0].sha256 == hashlib.sha256(read).hexdigest()


def test_the_contained_handle_reads_in_blocking_mode(tree: Tree) -> None:
    # The body's handle gives no descriptor, so the check is on the handle containment opens.
    with containment.open_contained("hw/part.yaml", call_context(tree.project)).handle as handle:
        assert fcntl.fcntl(handle.fileno(), fcntl.F_GETFL) & os.O_NONBLOCK == 0


FIFO_OPEN = """
import sys
from pathlib import Path
from benchhand_core.middleware import CallContext, InputOutsideRoots, Surface, ToolReport

context = CallContext(
    project_root=Path(sys.argv[1]), session_id="s", call_id="c", benchhand_version="0", surface=Surface.mcp
)
try:
    ToolReport(context).open_input("pipe")
except InputOutsideRoots as refused:
    print(refused.finding.code)
"""


def test_a_fifo_with_no_writer_is_refused_without_blocking(tree: Tree) -> None:
    os.mkfifo(tree.project / "pipe")
    # A blocking open waits for a writer forever; the timeout fails the test instead of hanging it.
    done = subprocess.run(
        [sys.executable, "-c", FIFO_OPEN, str(tree.project)],
        capture_output=True,
        text=True,
        timeout=5,
        check=True,
    )
    assert done.stdout.strip() == findings.PROVENANCE_INPUT_OUTSIDE_ROOTS


def test_a_missing_file_inside_the_project_raises_file_not_found(tree: Tree) -> None:
    report = ToolReport(call_context(tree.project))
    with pytest.raises(FileNotFoundError):
        report.open_input("hw/absent.yaml")
    assert report.inputs == []
    assert report.refusals == []


# No descriptor leaks when a handoff fails (PR #9 review, CWE-775).


def open_descriptors() -> set[str]:
    return set(os.listdir("/dev/fd"))


@pytest.fixture
def no_leak() -> Iterator[None]:
    """Fails the test when it left a descriptor open that it didn't have at the start."""
    before = open_descriptors()
    yield
    assert open_descriptors() == before


@pytest.mark.usefixtures("no_leak")
def test_a_failed_fdopen_before_it_takes_the_descriptor_closes_it(
    tree: Tree, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*arguments: Any, **keywords: Any) -> Any:
        raise OSError(errno.ENOMEM, "no file object")

    monkeypatch.setattr(containment, "FileIO", refuse)
    with pytest.raises(OSError, match="no file object"):
        ToolReport(call_context(tree.project)).open_input("hw/part.yaml")


@pytest.mark.usefixtures("no_leak")
def test_a_failure_after_the_file_object_owns_the_descriptor_closes_it_once(
    tree: Tree, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_close = os.close
    closed: list[int] = []
    owned: list[int] = []

    def refuse_buffer(raw: Any) -> Any:
        owned.append(raw.fileno())
        raise OSError(errno.ENOMEM, "no buffer")

    def spy_close(fd: int) -> None:
        closed.append(fd)
        real_close(fd)

    monkeypatch.setattr(containment, "BufferedReader", refuse_buffer)
    monkeypatch.setattr(os, "close", spy_close)
    with pytest.raises(OSError, match="no buffer"):
        ToolReport(call_context(tree.project)).open_input("hw/part.yaml")
    assert len(owned) == 1
    assert owned[0] not in closed, "closed a descriptor its file object owns"


@pytest.mark.usefixtures("no_leak")
def test_a_failed_fstat_on_a_later_root_closes_every_pinned_root(
    tree: Tree, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_fstat = os.fstat
    calls: list[int] = []

    def second_fstat_fails(fd: int) -> os.stat_result:
        calls.append(fd)
        if len(calls) == 2:
            raise OSError(errno.EIO, "fstat failed")
        return real_fstat(fd)

    monkeypatch.setattr(os, "fstat", second_fstat_fails)
    with pytest.raises(OSError, match="fstat failed"):
        ToolReport(call_context(tree.project, config=tree.config)).open_input("hw/part.yaml")
    assert len(calls) == 2


def fail_closing(monkeypatch: pytest.MonkeyPatch, kind: str) -> None:
    """Make the close of a ``walked`` folder or a pinned ``root`` fail, after the descriptor is released."""
    real_open, real_close = os.open, os.close
    failing: set[int] = set()

    def record(path: Any, flags: int, *arguments: Any, **keywords: Any) -> int:
        fd = real_open(path, flags, *arguments, **keywords)
        in_walk = keywords.get("dir_fd") is not None
        if flags & os.O_DIRECTORY and in_walk == (kind == "walked"):
            failing.add(fd)
        return fd

    def close(fd: int) -> None:
        real_close(fd)
        if fd in failing:
            failing.discard(fd)
            raise OSError(errno.EIO, "close failed")

    monkeypatch.setattr(os, "open", record)
    monkeypatch.setattr(os, "close", close)


@pytest.mark.usefixtures("no_leak")
@pytest.mark.parametrize("given", ["hw/part.yaml", "hw/deep/part.yaml"])
def test_a_failed_folder_close_during_the_walk_leaves_no_descriptor_open(
    tree: Tree, monkeypatch: pytest.MonkeyPatch, given: str
) -> None:
    (tree.project / "hw" / "deep").mkdir()
    (tree.project / "hw" / "deep" / "part.yaml").write_bytes(PROJECT_BYTES)
    fail_closing(monkeypatch, "walked")
    with pytest.raises(OSError, match="close failed"):
        ToolReport(call_context(tree.project)).open_input(given)


@pytest.mark.usefixtures("no_leak")
def test_a_failed_root_close_after_the_file_is_open_leaves_no_descriptor_open(
    tree: Tree, monkeypatch: pytest.MonkeyPatch
) -> None:
    fail_closing(monkeypatch, "root")
    with pytest.raises(OSError, match="close failed"):
        ToolReport(call_context(tree.project, config=tree.config)).open_input("hw/part.yaml")


# A folder the caller pinned itself: every part opened beneath its descriptor, no link followed at all.


def test_a_named_root_open_through_open_input_still_follows_a_link_inside_its_root(tree: Tree) -> None:
    # The beneath helpers leave the existing callers' rule alone: a link that stays inside a root is still read
    # as its target, and one that leaves it is still refused.
    (tree.config / "in-file").symlink_to(tree.config / "user.toml")
    report = ToolReport(call_context(None, config=tree.config))
    assert read_all(report, str(tree.config / "in-file")) == CONFIG_BYTES
    assert report.inputs == [
        ReportedInput(NamedRoot.user_config, "user.toml", hashlib.sha256(CONFIG_BYTES).hexdigest())
    ]
    assert_refused(ToolReport(call_context(None, config=tree.config)), str(tree.config / "out-file"), tree)


@pytest.fixture
def pinned_project(tree: Tree) -> Iterator[int]:
    fd = os.open(tree.project, os.O_RDONLY | os.O_DIRECTORY)
    yield fd
    os.close(fd)


def test_open_beneath_reads_a_file_below_the_pinned_folder(pinned_project: int) -> None:
    with containment.open_beneath(pinned_project, "hw/part.yaml") as handle:
        assert fcntl.fcntl(handle.fileno(), fcntl.F_GETFL) & os.O_NONBLOCK == 0
        assert handle.read() == PROJECT_BYTES


BENEATH_REFUSED: dict[str, Callable[[Tree], str]] = {
    "absolute path outside the folder": outside_file,
    "absolute path inside the folder": lambda tree: str(tree.project / "hw" / "part.yaml"),
    "dot-dot escape": lambda tree: "../outside/part.yaml",
    "dot-dot that comes back inside": lambda tree: "hw/../hw/part.yaml",
    "dot part": lambda tree: "./hw/part.yaml",
    "empty part": lambda tree: "hw//part.yaml",
    "link to an outside file": lambda tree: "hw/out-file",
    "link to an outside folder": lambda tree: "hw/out-folder/part.yaml",
    "link that stays inside the folder": lambda tree: "hw/in-file",
    "folder": lambda tree: "hw",
    "Windows-style path": lambda tree: "hw\\part.yaml",
    "empty path": lambda tree: "",
    "NUL in the path": lambda tree: "hw/part.yaml\0x",
}


@pytest.mark.usefixtures("no_leak")
@pytest.mark.parametrize("case", BENEATH_REFUSED.keys())
def test_open_beneath_refuses_any_path_that_is_not_plain_parts_without_links(
    tree: Tree, pinned_project: int, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    outside = os.stat(tree.outside / "part.yaml")
    opened: list[tuple[int, int]] = []
    real_open = os.open

    def spy(path: Any, flags: int, *arguments: Any, **keywords: Any) -> int:
        fd = real_open(path, flags, *arguments, **keywords)
        status = os.fstat(fd)
        opened.append((status.st_dev, status.st_ino))
        return fd

    monkeypatch.setattr(os, "open", spy)
    given = BENEATH_REFUSED[case](tree)
    with pytest.raises(InputOutsideRoots) as refused:
        containment.open_beneath(pinned_project, given)
    finding = refused.value.finding
    assert finding.code == findings.PROVENANCE_INPUT_OUTSIDE_ROOTS
    assert str(tree.outside.parent) not in finding.model_dump_json()
    assert (outside.st_dev, outside.st_ino) not in opened


def test_open_folder_beneath_opens_a_plain_folder_and_refuses_a_linked_one(
    tree: Tree, pinned_project: int
) -> None:
    fd = containment.open_folder_beneath(pinned_project, "hw")
    try:
        assert os.path.samestat(os.fstat(fd), os.stat(tree.project / "hw"))
    finally:
        os.close(fd)
    for given in ("hw/out-folder", "hw/part.yaml", ".."):
        with pytest.raises(InputOutsideRoots):
            containment.open_folder_beneath(pinned_project, given)


AT_FDCWD = getattr(os, "AT_FDCWD", -100 if sys.platform == "linux" else None)
"""The descriptor that makes a ``dir_fd`` open resolve against the working folder. Python's ``os`` doesn't
export it on every version, so Linux's value stands in where it is missing; elsewhere the case is skipped."""

NOT_A_FOLDER: dict[str, Callable[[Tree], int]] = {
    "AT_FDCWD": lambda tree: AT_FDCWD if AT_FDCWD is not None else -100,
    "a negative descriptor": lambda tree: -1,
    "a regular file's descriptor": lambda tree: os.open(tree.project / "hw" / "part.yaml", os.O_RDONLY),
}
"""A ``folder_fd`` that holds no folder open, built from the tree. ``AT_FDCWD`` resolves against the working
folder."""


@pytest.mark.parametrize("opener", ["file", "folder"])
@pytest.mark.parametrize("case", NOT_A_FOLDER.keys())
def test_a_descriptor_that_holds_no_folder_is_refused_before_anything_is_opened(
    tree: Tree, monkeypatch: pytest.MonkeyPatch, case: str, opener: str
) -> None:
    if case == "AT_FDCWD" and AT_FDCWD is None:
        pytest.skip("the platform has no AT_FDCWD")
    # The working folder holds the very path asked for, so a walk from it would succeed.
    monkeypatch.chdir(tree.project)
    folder_fd = NOT_A_FOLDER[case](tree)
    opens: list[str] = []
    real_open = os.open

    def spy(path: Any, *arguments: Any, **keywords: Any) -> int:
        opens.append(os.fspath(path))
        return real_open(path, *arguments, **keywords)

    monkeypatch.setattr(os, "open", spy)
    try:
        with pytest.raises(InputOutsideRoots) as refused:
            if opener == "file":
                containment.open_beneath(folder_fd, "hw/part.yaml")
            else:
                containment.open_folder_beneath(folder_fd, "hw")
    finally:
        if folder_fd >= 0:
            os.close(folder_fd)
    finding = refused.value.finding
    assert finding.code == findings.PROVENANCE_INPUT_OUTSIDE_ROOTS
    assert str(tree.project) not in finding.model_dump_json()
    assert opens == []


FIFO_BENEATH = """
import os
import sys
from benchhand_core.middleware import InputOutsideRoots, containment

folder = os.open(sys.argv[1], os.O_RDONLY | os.O_DIRECTORY)
try:
    containment.open_beneath(folder, "pipe")
except InputOutsideRoots as refused:
    print(refused.finding.code)
"""


def test_open_beneath_refuses_a_fifo_with_no_writer_without_blocking(tree: Tree) -> None:
    os.mkfifo(tree.project / "pipe")
    done = subprocess.run(
        [sys.executable, "-c", FIFO_BENEATH, str(tree.project)],
        capture_output=True,
        text=True,
        timeout=5,
        check=True,
    )
    assert done.stdout.strip() == findings.PROVENANCE_INPUT_OUTSIDE_ROOTS
