# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The bounded-I/O primitive on real folders: the manifest parse's byte and entry budgets, the tree walk's depth
and entry budgets, and the refusals of a full disk and a cancellation, which remove only the operation's own
assembly folder, from its held handle and never through a link (spec 003, FR-064; research R17, R18; plan-review
S4; CWE-400, CWE-703, CWE-367, CWE-59).

The budgets are small: each test lowers the registry entries' defaults, so no input is built at full scale. One
test pins the real defaults and ceilings by value."""

from __future__ import annotations

import contextlib
import errno
import os
from collections.abc import Callable, Iterator
from pathlib import Path

import pydantic
import pytest
from benchhand_contracts.models.config.benchhand_schema import StorageSettings
from benchhand_contracts.models.config.limits_schema import LimitUnit
from benchhand_contracts.models.record.bundle_manifest_schema import (
    BenchhandSealedBundleManifestManifestJson as BundleManifest,
)
from benchhand_core.config import (
    REGISTRY,
    SETTINGS_LIMIT_PROJECT_RAISE,
    ConfigPaths,
    LimitSource,
    load_config,
    resolve_limits,
)
from benchhand_core.storage import ProjectLayout, bounds
from benchhand_core.storage.bounds import (
    BUDGET_EXCEEDED,
    CANCELLED,
    DISK_FULL,
    MAX_MANIFEST_BYTES,
    MAX_MANIFEST_ENTRIES,
    MAX_PATH_BYTES,
    MAX_WALK_DEPTH,
    MAX_WALK_ENTRIES,
    BoundsRefusal,
    Budgets,
    CancelToken,
    OperationCancelled,
    Tree,
    assemble,
    read_manifest,
    walk,
)
from benchhand_core.storage.limits import ENTRIES
from benchhand_core.storage.paths import PATH_REFUSED, Folder, PathRefusal, ProjectAnchor, RootName, SafeRoot

_DIGEST = "0" * 64
_OUTSIDE_BYTES = b"outside the project"
_BUDGETS = (MAX_MANIFEST_BYTES, MAX_MANIFEST_ENTRIES, MAX_WALK_DEPTH, MAX_WALK_ENTRIES)


@pytest.fixture
def project(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    root.mkdir()
    return root


@pytest.fixture
def outside(tmp_path: Path) -> Path:
    """A file outside the project, which a followed link would reach."""
    file = tmp_path / "outside"
    file.write_bytes(_OUTSIDE_BYTES)
    return file


@pytest.fixture
def staging(project: Path) -> Iterator[SafeRoot]:
    with ProjectAnchor.open(ProjectLayout(project)) as anchor:
        root = anchor.root(RootName.staging, create=True)
        assert isinstance(root, SafeRoot), root
        with root:
            yield root


def _lowered(monkeypatch: pytest.MonkeyPatch, **defaults: int) -> None:
    """Lower registry entries' defaults for one test, through the generated field each entry reads."""
    for field_name, value in defaults.items():
        monkeypatch.setattr(StorageSettings.model_fields[field_name], "default", value)


def _budgets(monkeypatch: pytest.MonkeyPatch, **defaults: int) -> Budgets:
    _lowered(monkeypatch, **defaults)
    return Budgets.from_registry()


def _folder(root: SafeRoot, path: str | None = None) -> Folder:
    held = root.folder(path)
    assert isinstance(held, Folder), held
    return held


def _stopped(result: object, code: str, budget: str | None, tmp_path: Path) -> BoundsRefusal:
    """`result` is a refusal with `code` that names `budget`, and quotes no host path."""
    assert isinstance(result, BoundsRefusal), result
    assert result.finding.code == code
    if budget is not None:
        assert budget in result.finding.message
    assert str(tmp_path) not in result.finding.model_dump_json()
    return result


def _manifest_text(entries: int, pad: int = 0, digest: str = _DIGEST) -> bytes:
    files = ", ".join(f'"f{index}": "{digest}"' for index in range(entries))
    return ('{"files": {' + files + "}}" + " " * pad).encode()


class _ReadSpy:
    """Counts the bytes `os.read` returns."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.total = 0
        real = os.read

        def spy(fd: int, size: int) -> bytes:
            data = real(fd, size)
            self.total += len(data)
            return data

        monkeypatch.setattr(os, "read", spy)


# --- the manifest parse ----------------------------------------------------------------------------------


def test_a_manifest_at_its_byte_budget_is_parsed(
    staging: SafeRoot, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    text = _manifest_text(1)
    (project / ".benchhand" / "staging" / "manifest.json").write_bytes(text)
    budgets = _budgets(monkeypatch, max_manifest_bytes=len(text))

    with _folder(staging) as held:
        manifest = read_manifest(held, "manifest.json", budgets)

    assert not isinstance(manifest, (BoundsRefusal, PathRefusal)), manifest
    assert manifest.files == {"f0": _DIGEST}


def test_a_manifest_one_byte_over_its_budget_is_refused_after_budget_plus_one_bytes(
    staging: SafeRoot, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    text = _manifest_text(1, pad=4096)
    (project / ".benchhand" / "staging" / "manifest.json").write_bytes(text)
    budget = len(_manifest_text(1))
    budgets = _budgets(monkeypatch, max_manifest_bytes=budget)
    spy = _ReadSpy(monkeypatch)

    with _folder(staging) as held:
        result = read_manifest(held, "manifest.json", budgets)

    _stopped(result, BUDGET_EXCEEDED, MAX_MANIFEST_BYTES, tmp_path)
    assert spy.total == budget + 1, "the parse reads its budget plus one byte, and no more"


def test_a_manifest_over_its_entry_budget_is_refused(
    staging: SafeRoot, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = project / ".benchhand" / "staging"
    (folder / "two.json").write_bytes(_manifest_text(2))
    (folder / "three.json").write_bytes(_manifest_text(3))
    budgets = _budgets(monkeypatch, max_manifest_entries=2)

    with _folder(staging) as held:
        kept = read_manifest(held, "two.json", budgets)
        refused = read_manifest(held, "three.json", budgets)

    assert not isinstance(kept, (BoundsRefusal, PathRefusal)) and len(kept.files) == 2
    _stopped(refused, BUDGET_EXCEEDED, MAX_MANIFEST_ENTRIES, tmp_path)


def test_a_manifest_entry_count_takes_its_lists_and_maps_together(
    staging: SafeRoot, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    text = f'{{"files": {{"a": "{_DIGEST}"}}, "inputs": {{"b": "{_DIGEST}"}}, "binaries": ["a"]}}'
    (project / ".benchhand" / "staging" / "manifest.json").write_text(text)
    budgets = _budgets(monkeypatch, max_manifest_entries=2)

    with _folder(staging) as held:
        result = read_manifest(held, "manifest.json", budgets)

    _stopped(result, BUDGET_EXCEEDED, MAX_MANIFEST_ENTRIES, tmp_path)


def test_a_manifest_over_its_entry_budget_is_refused_even_when_it_breaks_its_contract(
    staging: SafeRoot, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The budget is met before the parse, so a broken manifest's parse error never hides it."""
    (project / ".benchhand" / "staging" / "manifest.json").write_bytes(
        _manifest_text(3, digest="not a digest")
    )
    budgets = _budgets(monkeypatch, max_manifest_entries=2)

    with _folder(staging) as held:
        result = read_manifest(held, "manifest.json", budgets)

    _stopped(result, BUDGET_EXCEEDED, MAX_MANIFEST_ENTRIES, tmp_path)


def test_the_entry_count_takes_its_budget_plus_one_entries_and_parses_nothing(
    staging: SafeRoot, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (project / ".benchhand" / "staging" / "manifest.json").write_bytes(_manifest_text(50))
    budgets = _budgets(monkeypatch, max_manifest_entries=3)
    taken: list[None] = []
    real = bounds._entry_starts

    def counting(raw: bytes) -> Iterator[None]:
        for entry in real(raw):
            taken.append(entry)
            yield entry

    def parse(*args: object, **kwargs: object) -> BundleManifest:
        raise AssertionError("a manifest past its entry budget is never parsed")

    monkeypatch.setattr(bounds, "_entry_starts", counting)
    monkeypatch.setattr(BundleManifest, "model_validate_json", parse)

    with _folder(staging) as held:
        result = read_manifest(held, "manifest.json", budgets)

    _stopped(result, BUDGET_EXCEEDED, MAX_MANIFEST_ENTRIES, tmp_path)
    assert len(taken) == 4, "the count stops at the budget plus one entry"


def test_a_counted_key_written_with_escapes_is_counted(
    staging: SafeRoot, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    text = _manifest_text(3).replace(b'"files"', b'"fil\\u0065s"')
    (project / ".benchhand" / "staging" / "manifest.json").write_bytes(text)
    budgets = _budgets(monkeypatch, max_manifest_entries=2)

    with _folder(staging) as held:
        result = read_manifest(held, "manifest.json", budgets)

    _stopped(result, BUDGET_EXCEEDED, MAX_MANIFEST_ENTRIES, tmp_path)


def test_the_entry_count_leaves_out_other_keys_and_nested_values(
    staging: SafeRoot, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only the counted keys' own members and items count: not an unread key's list, nor a string that holds
    brackets, colons, commas or an escaped quote."""
    text = (
        f'{{"note": "a [list] {{\\"files\\": 1}}, b: c", "extra": [1, 2, [3, 4], {{"x": [5]}}],'
        f' "files": {{"a,b:[c]": "{_DIGEST}", "d": "{_DIGEST}"}}}}'
    )
    (project / ".benchhand" / "staging" / "manifest.json").write_text(text)
    budgets = _budgets(monkeypatch, max_manifest_entries=2)

    with _folder(staging) as held:
        manifest = read_manifest(held, "manifest.json", budgets)

    assert not isinstance(manifest, (BoundsRefusal, PathRefusal)), manifest
    assert sorted(manifest.files) == ["a,b:[c]", "d"]


def test_a_manifest_refused_by_its_budget_is_never_taken_as_absent_or_parsed(
    staging: SafeRoot, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Over budget is a refusal, not None and not a parse error of the cut bytes."""
    (project / ".benchhand" / "staging" / "manifest.json").write_bytes(_manifest_text(40))
    budgets = _budgets(monkeypatch, max_manifest_bytes=16)

    with _folder(staging) as held:
        result = read_manifest(held, "manifest.json", budgets)

    assert isinstance(result, BoundsRefusal)


def test_a_manifest_that_breaks_its_contract_raises(staging: SafeRoot, project: Path) -> None:
    (project / ".benchhand" / "staging" / "manifest.json").write_text('{"files": {"a": "not a digest"}}')

    with _folder(staging) as held, pytest.raises(pydantic.ValidationError):
        read_manifest(held, "manifest.json", Budgets.from_registry())


def test_a_manifest_behind_a_link_is_refused_unread(staging: SafeRoot, project: Path, outside: Path) -> None:
    (project / ".benchhand" / "staging" / "manifest.json").symlink_to(outside)

    with _folder(staging) as held:
        result = read_manifest(held, "manifest.json", Budgets.from_registry())

    assert isinstance(result, PathRefusal)
    assert result.finding.code == "storage.path_refused"


# --- the tree walk ---------------------------------------------------------------------------------------


def _deep(base: Path, levels: int) -> None:
    """`levels` nested folders below `base`, the deepest holding a file."""
    folder = base
    for level in range(levels):
        folder = folder / f"d{level}"
    folder.mkdir(parents=True)
    (folder / "leaf").write_bytes(b"leaf")


def test_a_tree_at_its_depth_budget_is_walked_whole(
    staging: SafeRoot, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _deep(project / ".benchhand" / "staging" / "tree", 3)
    budgets = _budgets(monkeypatch, max_walk_depth=3)

    result = walk(staging, "tree", budgets)

    assert result == Tree(folders=("d0", "d0/d1", "d0/d1/d2"), files=("d0/d1/d2/leaf",))


def test_a_tree_one_level_too_deep_is_refused_naming_the_depth_budget(
    staging: SafeRoot, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _deep(project / ".benchhand" / "staging" / "tree", 4)
    budgets = _budgets(monkeypatch, max_walk_depth=3)

    result = walk(staging, "tree", budgets)

    _stopped(result, BUDGET_EXCEEDED, MAX_WALK_DEPTH, tmp_path)


def test_a_walk_stops_at_the_first_entry_past_its_budget(
    staging: SafeRoot, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tree = project / ".benchhand" / "staging" / "tree"
    (tree / "a").mkdir(parents=True)
    (tree / "a" / "f").write_bytes(b"")
    (tree / "g").write_bytes(b"")
    budgets = _budgets(monkeypatch, max_walk_entries=3)

    whole = walk(staging, "tree", budgets)
    (tree / "h").write_bytes(b"")
    stopped = walk(staging, "tree", budgets)

    assert whole == Tree(folders=("a",), files=("g", "a/f"))
    _stopped(stopped, BUDGET_EXCEEDED, MAX_WALK_ENTRIES, tmp_path)


def test_a_walk_refuses_a_link_and_follows_none(
    staging: SafeRoot, project: Path, tmp_path: Path, outside: Path
) -> None:
    tree = project / ".benchhand" / "staging" / "tree"
    tree.mkdir()
    (tree / "link").symlink_to(outside.parent)

    result = walk(staging, "tree", Budgets.from_registry())

    assert isinstance(result, PathRefusal)
    assert result.finding.code == "storage.path_refused"
    assert str(tmp_path) not in result.finding.model_dump_json()


def test_a_walk_with_its_token_set_is_cancelled(staging: SafeRoot, project: Path, tmp_path: Path) -> None:
    (project / ".benchhand" / "staging" / "tree").mkdir()
    cancel = CancelToken()
    cancel.cancel()

    result = walk(staging, "tree", Budgets.from_registry(cancel=cancel))

    _stopped(result, CANCELLED, None, tmp_path)


# --- the tree walk's path length -------------------------------------------------------------------------

_TREE_PREFIX = ".benchhand/staging/tree/"  # `SafeRoot.parts` of staging, then the walk's folder, then `/`


def test_a_path_at_the_path_budget_is_walked_and_one_byte_over_is_refused(
    staging: SafeRoot, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tree = project / ".benchhand" / "staging" / "tree"
    tree.mkdir()
    (tree / ("a" * 10)).write_bytes(b"")
    at_limit = len(_TREE_PREFIX) + 10

    kept = walk(staging, "tree", _budgets(monkeypatch, max_path_bytes=at_limit))
    refused = walk(staging, "tree", _budgets(monkeypatch, max_path_bytes=at_limit - 1))

    assert kept == Tree(folders=(), files=("a" * 10,))
    _stopped(refused, BUDGET_EXCEEDED, MAX_PATH_BYTES, tmp_path)


def test_the_path_budget_counts_encoded_bytes_not_characters(
    staging: SafeRoot, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tree = project / ".benchhand" / "staging" / "tree"
    tree.mkdir()
    (tree / ("é" * 5)).write_bytes(b"")  # 5 characters, 10 bytes

    kept = walk(staging, "tree", _budgets(monkeypatch, max_path_bytes=len(_TREE_PREFIX) + 10))
    refused = walk(staging, "tree", _budgets(monkeypatch, max_path_bytes=len(_TREE_PREFIX) + 9))

    assert isinstance(kept, Tree), kept
    _stopped(refused, BUDGET_EXCEEDED, MAX_PATH_BYTES, tmp_path)


def test_a_folder_past_the_path_budget_is_refused_before_it_is_entered(
    staging: SafeRoot, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (project / ".benchhand" / "staging" / "tree" / "short" / "deeper").mkdir(parents=True)
    budgets = _budgets(monkeypatch, max_path_bytes=len(_TREE_PREFIX + "short/deepe"))
    entered: list[str | None] = []
    real = SafeRoot.folder

    def spy(self: SafeRoot, path: str | None = None, *, create: bool = False) -> Folder | PathRefusal:
        entered.append(path)
        return real(self, path, create=create)

    monkeypatch.setattr(SafeRoot, "folder", spy)

    result = walk(staging, "tree", budgets)

    _stopped(result, BUDGET_EXCEEDED, MAX_PATH_BYTES, tmp_path)
    assert entered == ["tree", "tree/short"], "the folder past the budget is never opened"


def test_a_project_file_lowers_the_path_budget_and_the_walk_reads_it(
    staging: SafeRoot, project: Path, tmp_path: Path
) -> None:
    resolved = _resolved(tmp_path, "[storage]\nmax_path_bytes = 30\n")
    values = resolved["values"]
    assert isinstance(values, dict)
    tree = project / ".benchhand" / "staging" / "tree"
    tree.mkdir()
    (tree / ("a" * 6)).write_bytes(b"")
    (tree / ("b" * 7)).write_bytes(b"")

    budgets = Budgets.from_registry(values)

    assert resolved["findings"] == ()
    assert budgets.max_path_bytes == 30 == len(_TREE_PREFIX) + 6
    _stopped(walk(staging, "tree", budgets), BUDGET_EXCEEDED, MAX_PATH_BYTES, tmp_path)


def test_the_real_path_budget_is_the_registry_default() -> None:
    assert Budgets.from_registry().max_path_bytes == ENTRIES[MAX_PATH_BYTES].default == 4096


# --- the assembly: a full disk and a cancellation --------------------------------------------------------


def _write(held: Folder, name: str, data: bytes) -> None:
    fd = held.create(name)
    assert isinstance(fd, int), fd
    try:
        os.write(fd, data)
    finally:
        os.close(fd)


def _project_with_a_sibling(project: Path) -> Path:
    """A sibling folder of the assembly, with a file, which a cleanup must leave."""
    sibling = project / ".benchhand" / "staging" / "jobs" / "other"
    sibling.mkdir(parents=True)
    (sibling / "kept").write_bytes(b"kept")
    return sibling


def _assert_only_the_assembly_went(project: Path, sibling: Path, outside: Path) -> None:
    jobs = project / ".benchhand" / "staging" / "jobs"
    assert not (jobs / ".assembly-1").exists()
    assert sorted(os.listdir(jobs)) == ["other"]
    assert (sibling / "kept").read_bytes() == b"kept"
    assert outside.read_bytes() == _OUTSIDE_BYTES


@pytest.mark.parametrize("code", [errno.ENOSPC, errno.EDQUOT])
def test_a_full_disk_gives_disk_full_and_removes_only_the_assembly_folder(
    staging: SafeRoot, project: Path, outside: Path, monkeypatch: pytest.MonkeyPatch, code: int
) -> None:
    tmp_path = project.parent
    sibling = _project_with_a_sibling(project)
    real = os.write

    def build(held: Folder, budgets: Budgets) -> str:
        held.make_folder("sub")
        _write(held, "first", b"written")
        nested = staging.folder("jobs/.assembly-1/sub")
        assert isinstance(nested, Folder)
        with nested:
            _write(nested, "second", b"written")

        def full(fd: int, data: bytes) -> int:
            raise OSError(code, os.strerror(code))

        monkeypatch.setattr(os, "write", full)
        _write(held, "third", b"not written")
        return "published"

    result = assemble(staging, "jobs/.assembly-1", Budgets.from_registry(), build)
    monkeypatch.setattr(os, "write", real)

    refusal = _stopped(result, DISK_FULL, None, tmp_path)
    assert f"({errno.errorcode[code]})" in refusal.finding.message
    assert os.strerror(code) not in refusal.finding.message
    assert refusal.cleanup is None
    _assert_only_the_assembly_went(project, sibling, outside)


def test_a_cancellation_gives_cancelled_and_removes_only_the_assembly_folder(
    staging: SafeRoot, project: Path, outside: Path, tmp_path: Path
) -> None:
    sibling = _project_with_a_sibling(project)
    cancel = CancelToken()

    def build(held: Folder, budgets: Budgets) -> str:
        held.make_folder("sub")
        _write(held, "first", b"written")
        budgets.checkpoint()
        cancel.cancel()
        budgets.checkpoint()
        return "published"

    result = assemble(staging, "jobs/.assembly-1", Budgets.from_registry(cancel=cancel), build)

    refusal = _stopped(result, CANCELLED, None, tmp_path)
    assert refusal.cleanup is None
    _assert_only_the_assembly_went(project, sibling, outside)


def test_a_cancellation_before_the_assembly_makes_nothing(
    staging: SafeRoot, project: Path, tmp_path: Path
) -> None:
    cancel = CancelToken()
    cancel.cancel()

    result = assemble(staging, "jobs/.assembly-1", Budgets.from_registry(cancel=cancel), lambda held, b: "x")

    _stopped(result, CANCELLED, None, tmp_path)
    assert not (project / ".benchhand" / "staging" / "jobs").exists()


def test_a_link_in_the_assembly_is_removed_as_a_link_and_its_target_kept(
    staging: SafeRoot, project: Path, outside: Path, tmp_path: Path
) -> None:
    """A link the operation left in its folder is removed as a link, and its target is kept."""
    sibling = _project_with_a_sibling(project)

    def build(held: Folder, budgets: Budgets) -> str:
        os.symlink(outside, project / ".benchhand" / "staging" / "jobs" / ".assembly-1" / "link")
        raise OSError(errno.ENOSPC, "full")

    result = assemble(staging, "jobs/.assembly-1", Budgets.from_registry(), build)

    refusal = _stopped(result, DISK_FULL, None, tmp_path)
    assert refusal.cleanup is None
    _assert_only_the_assembly_went(project, sibling, outside)


def _assembly(project: Path) -> Path:
    return project / ".benchhand" / "staging" / "jobs" / ".assembly-1"


def test_a_link_refusal_removes_the_assembly_and_keeps_each_link_target(
    staging: SafeRoot, project: Path, outside: Path
) -> None:
    """The operation's own walk refuses a link it left; the cleanup removes the link, to a file and to a folder
    beside the assembly, and never what it points at."""
    sibling = _project_with_a_sibling(project)

    def build(held: Folder, budgets: Budgets) -> object:
        held.make_folder("sub")
        _write(held, "first", b"written")
        os.symlink(outside, _assembly(project) / "sub" / "to-a-file")
        os.symlink(sibling, _assembly(project) / "to-a-folder")
        return walk(staging, "jobs/.assembly-1", budgets)

    result = assemble(staging, "jobs/.assembly-1", Budgets.from_registry(), build)

    assert isinstance(result, PathRefusal), result
    assert result.finding.code == PATH_REFUSED
    _assert_only_the_assembly_went(project, sibling, outside)


def test_a_depth_refusal_removes_the_assembly(
    staging: SafeRoot, project: Path, outside: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The operation's walk of a source too deep gives its refusal, and the cleanup removes what it built."""
    sibling = _project_with_a_sibling(project)
    _deep(project / ".benchhand" / "staging" / "source", 4)
    budgets = _budgets(monkeypatch, max_walk_depth=3)

    def build(held: Folder, budgets: Budgets) -> object:
        _deep(_assembly(project), 3)
        return walk(staging, "source", budgets)

    result = assemble(staging, "jobs/.assembly-1", budgets, build)

    refusal = _stopped(result, BUDGET_EXCEEDED, MAX_WALK_DEPTH, tmp_path)
    assert refusal.cleanup is None
    _assert_only_the_assembly_went(project, sibling, outside)


def test_a_cleanup_past_the_depth_budget_stops_and_reports_it_beside_the_refusal(
    staging: SafeRoot, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    budgets = _budgets(monkeypatch, max_walk_depth=2)

    def build(held: Folder, budgets: Budgets) -> str:
        _deep(_assembly(project), 3)
        raise OSError(errno.ENOSPC, "full")

    result = assemble(staging, "jobs/.assembly-1", budgets, build)

    refusal = _stopped(result, DISK_FULL, None, tmp_path)
    assert refusal.cleanup is not None and refusal.cleanup.code == BUDGET_EXCEEDED
    assert MAX_WALK_DEPTH in refusal.cleanup.message
    assert (_assembly(project) / "d0" / "d1" / "d2" / "leaf").read_bytes() == b"leaf"


def test_a_folder_made_at_the_name_before_the_create_is_never_taken_as_its_own(
    staging: SafeRoot, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Another process makes the folder just before the `mkdir`: the create is exclusive, so it refuses."""
    real = os.mkdir

    def mkdir(name: str, mode: int = 0o777, *, dir_fd: int | None = None) -> None:
        if name == ".assembly-1":
            real(name, mode, dir_fd=dir_fd)
            (_assembly(project) / "theirs").write_bytes(b"theirs")
        real(name, mode, dir_fd=dir_fd)

    monkeypatch.setattr(os, "mkdir", mkdir)
    built: list[str] = []

    with pytest.raises(FileExistsError):
        assemble(staging, "jobs/.assembly-1", Budgets.from_registry(), lambda held, b: built.append("x"))

    assert built == []
    assert sorted(os.listdir(_assembly(project))) == ["theirs"]


def test_a_folder_swapped_in_under_the_name_is_never_removed(
    staging: SafeRoot, project: Path, tmp_path: Path
) -> None:
    """The assembly folder is moved away and another put at its name: the cleanup refuses it and removes
    nothing, neither the folder now at the name nor what the moved one holds."""
    moved = project / ".benchhand" / "staging" / "jobs" / "moved"

    def build(held: Folder, budgets: Budgets) -> str:
        _write(held, "first", b"written")
        os.rename(_assembly(project), moved)
        _assembly(project).mkdir()
        (_assembly(project) / "theirs").write_bytes(b"theirs")
        raise OSError(errno.ENOSPC, "full")

    result = assemble(staging, "jobs/.assembly-1", Budgets.from_registry(), build)

    refusal = _stopped(result, DISK_FULL, None, tmp_path)
    assert refusal.cleanup is not None and refusal.cleanup.code == PATH_REFUSED
    assert (_assembly(project) / "theirs").read_bytes() == b"theirs"
    assert (moved / "first").read_bytes() == b"written"
    assert sorted(os.listdir(_assembly(project).parent)) == [".assembly-1", "moved"]


def test_an_empty_folder_swapped_in_under_the_name_is_never_removed(
    staging: SafeRoot, project: Path, tmp_path: Path
) -> None:
    moved = project / ".benchhand" / "staging" / "jobs" / "moved"

    def build(held: Folder, budgets: Budgets) -> str:
        os.rename(_assembly(project), moved)
        _assembly(project).mkdir()
        raise OperationCancelled

    result = assemble(staging, "jobs/.assembly-1", Budgets.from_registry(), build)

    refusal = _stopped(result, CANCELLED, None, tmp_path)
    assert refusal.cleanup is not None and refusal.cleanup.code == PATH_REFUSED
    assert _assembly(project).is_dir()


def test_a_folder_the_roots_access_refuses_is_removed_once_made(project: Path) -> None:
    """The flow root makes only `commits/<DR-NNN>/`: a refused name is given as the refusal, and the folder the
    exclusive create made for it is gone."""
    with ProjectAnchor.open(ProjectLayout(project)) as anchor:
        flow = anchor.root(RootName.flow, create=True)
        assert isinstance(flow, SafeRoot), flow
        with flow:
            result = assemble(flow, "commits/not-a-decision", Budgets.from_registry(), lambda held, b: "x")

    assert isinstance(result, PathRefusal), result
    assert result.finding.code == PATH_REFUSED
    assert os.listdir(project / ".benchhand" / "flow" / "commits") == []


# --- a full disk while the folder is made or removed -----------------------------------------------------


def _failing(monkeypatch: pytest.MonkeyPatch, name: str, code: int, when: Callable[[str], bool]) -> None:
    """`os.<name>` raises `code` for each entry name `when` takes."""
    real = getattr(os, name)

    def failing(entry: str, *args: object, **kwargs: object) -> object:
        if when(entry):
            raise OSError(code, os.strerror(code))
        return real(entry, *args, **kwargs)

    monkeypatch.setattr(os, name, failing)


def test_a_full_disk_while_the_assembly_folder_is_made_gives_disk_full(
    staging: SafeRoot, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _failing(monkeypatch, "mkdir", errno.ENOSPC, lambda entry: entry == ".assembly-1")

    result = assemble(staging, "jobs/.assembly-1", Budgets.from_registry(), lambda held, b: "x")

    refusal = _stopped(result, DISK_FULL, None, tmp_path)
    assert "(ENOSPC)" in refusal.finding.message
    assert not _assembly(project).exists()


def test_a_full_quota_in_the_cleanup_is_reported_beside_the_refusal_it_never_replaces(
    staging: SafeRoot, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def build(held: Folder, budgets: Budgets) -> str:
        _write(held, "first", b"written")
        _failing(monkeypatch, "unlink", errno.EDQUOT, lambda entry: entry == "first")
        raise OperationCancelled

    result = assemble(staging, "jobs/.assembly-1", Budgets.from_registry(), build)

    refusal = _stopped(result, CANCELLED, None, tmp_path)
    assert refusal.cleanup is not None and refusal.cleanup.code == DISK_FULL
    assert "(EDQUOT)" in refusal.cleanup.message
    assert os.strerror(errno.EDQUOT) not in refusal.cleanup.message


@pytest.mark.parametrize("stage", ["mkdir", "unlink"])
def test_another_error_while_the_folder_is_made_or_removed_is_raised(
    staging: SafeRoot, project: Path, monkeypatch: pytest.MonkeyPatch, stage: str
) -> None:
    def build(held: Folder, budgets: Budgets) -> str:
        _write(held, "first", b"written")
        raise OperationCancelled

    _failing(monkeypatch, stage, errno.EIO, lambda entry: entry in (".assembly-1", "first"))

    with pytest.raises(OSError) as raised:
        assemble(staging, "jobs/.assembly-1", Budgets.from_registry(), build)

    assert raised.value.errno == errno.EIO


# --- a cancellation while the operation's walk lists its last folder ------------------------------------


def _cancel_while_listing(monkeypatch: pytest.MonkeyPatch, cancel: CancelToken, *, at_close: bool) -> None:
    """Each listing sets `cancel` after its first entry, or once it has listed every entry and closed."""
    real = os.scandir

    def entries(listing: Iterator[os.DirEntry[str]]) -> Iterator[os.DirEntry[str]]:
        for entry in listing:
            yield entry
            if not at_close:
                cancel.cancel()

    @contextlib.contextmanager
    def hooked(fd: int) -> Iterator[Iterator[os.DirEntry[str]]]:
        with real(fd) as listing:
            yield entries(listing)
        if at_close:
            cancel.cancel()

    monkeypatch.setattr(os, "scandir", hooked)


@pytest.mark.parametrize("at_close", [False, True], ids=["after-the-first-entry", "after-the-last-entry"])
def test_a_cancellation_while_the_last_folder_is_listed_is_no_success(
    staging: SafeRoot, project: Path, outside: Path, monkeypatch: pytest.MonkeyPatch, at_close: bool
) -> None:
    tmp_path = project.parent
    sibling = _project_with_a_sibling(project)
    cancel = CancelToken()

    def build(held: Folder, budgets: Budgets) -> object:
        _write(held, "first", b"written")
        _write(held, "second", b"written")
        _cancel_while_listing(monkeypatch, cancel, at_close=at_close)
        return walk(staging, "jobs/.assembly-1", budgets)

    result = assemble(staging, "jobs/.assembly-1", Budgets.from_registry(cancel=cancel), build)

    refusal = _stopped(result, CANCELLED, None, tmp_path)
    assert refusal.cleanup is None
    _assert_only_the_assembly_went(project, sibling, outside)


def test_another_error_is_raised_and_the_assembly_folder_left(staging: SafeRoot, project: Path) -> None:
    def build(held: Folder, budgets: Budgets) -> str:
        _write(held, "first", b"written")
        raise OSError(errno.EIO, "io")

    with pytest.raises(OSError) as raised:
        assemble(staging, "jobs/.assembly-1", Budgets.from_registry(), build)

    assert raised.value.errno == errno.EIO
    assert (project / ".benchhand" / "staging" / "jobs" / ".assembly-1" / "first").exists()


def test_an_assembly_folder_that_exists_is_never_taken_as_its_own(staging: SafeRoot, project: Path) -> None:
    existing = project / ".benchhand" / "staging" / "jobs" / ".assembly-1"
    existing.mkdir(parents=True)
    (existing / "kept").write_bytes(b"kept")

    with pytest.raises(FileExistsError):
        assemble(staging, "jobs/.assembly-1", Budgets.from_registry(), lambda held, b: "x")

    assert (existing / "kept").read_bytes() == b"kept"


def test_a_finished_assembly_gives_its_result_and_keeps_its_folder(staging: SafeRoot, project: Path) -> None:
    def build(held: Folder, budgets: Budgets) -> str:
        _write(held, "first", b"written")
        return "published"

    assert assemble(staging, "jobs/.assembly-1", Budgets.from_registry(), build) == "published"
    assert (project / ".benchhand" / "staging" / "jobs" / ".assembly-1" / "first").read_bytes() == b"written"


# --- the registry ----------------------------------------------------------------------------------------


def _resolved(tmp_path: Path, project_text: str) -> dict[str, object]:
    project_file = tmp_path / "config" / "benchhand.toml"
    project_file.parent.mkdir()
    project_file.write_text(project_text)
    loaded = load_config(
        ConfigPaths(user_file=None, project_file=project_file), limit_paths=REGISTRY.key_paths()
    )
    assert loaded.findings == ()
    resolved = resolve_limits(loaded.layers)
    return {"values": resolved.values, "findings": resolved.findings}


def test_each_budget_resolves_to_its_default() -> None:
    values = resolve_limits(()).values

    for name in _BUDGETS:
        assert (values[name].value, values[name].source) == (ENTRIES[name].default, LimitSource.default), name


def test_a_project_file_lowers_each_budget_and_the_budgets_read_it(
    staging: SafeRoot, project: Path, tmp_path: Path
) -> None:
    text = "[storage]\nmax_manifest_bytes = 10\nmax_manifest_entries = 20\nmax_walk_depth = 1\nmax_walk_entries = 40\n"
    resolved = _resolved(tmp_path, text)
    values = resolved["values"]
    assert isinstance(values, dict)

    budgets = Budgets.from_registry(values)

    assert resolved["findings"] == ()
    assert (
        budgets.max_manifest_bytes,
        budgets.max_manifest_entries,
        budgets.max_walk_depth,
        budgets.max_walk_entries,
    ) == (10, 20, 1, 40)
    _deep(project / ".benchhand" / "staging" / "tree", 2)
    _stopped(walk(staging, "tree", budgets), BUDGET_EXCEEDED, MAX_WALK_DEPTH, tmp_path)


def test_a_project_file_may_not_raise_a_budget(tmp_path: Path) -> None:
    raised = {name: ENTRIES[name].default + 1 for name in _BUDGETS}
    text = "[storage]\n" + "".join(f"{name.partition('.')[2]} = {value}\n" for name, value in raised.items())
    resolved = _resolved(tmp_path, text)
    values = resolved["values"]
    findings = resolved["findings"]
    assert isinstance(values, dict) and isinstance(findings, tuple)

    assert sorted((finding.code, finding.pointer) for finding in findings) == sorted(
        (SETTINGS_LIMIT_PROJECT_RAISE, f"/storage/{name.partition('.')[2]}") for name in _BUDGETS
    )
    for name in _BUDGETS:
        assert (values[name].value, values[name].source) == (ENTRIES[name].default, LimitSource.default), name


def test_a_project_file_may_lower_the_fence_wait_and_may_not_raise_it(tmp_path: Path) -> None:
    name = "storage.fence_wait_ms"
    (tmp_path / "lowered").mkdir()
    (tmp_path / "raised").mkdir()
    lowered = _resolved(tmp_path / "lowered", "[storage]\nfence_wait_ms = 500\n")
    raised = _resolved(tmp_path / "raised", "[storage]\nfence_wait_ms = 10001\n")
    lowered_values, raised_values = lowered["values"], raised["values"]
    raised_findings = raised["findings"]
    assert isinstance(lowered_values, dict) and isinstance(raised_values, dict)
    assert isinstance(raised_findings, tuple)

    assert lowered["findings"] == ()
    assert (lowered_values[name].value, lowered_values[name].source) == (500, LimitSource.project)
    assert [(f.code, f.pointer) for f in raised_findings] == [
        (SETTINGS_LIMIT_PROJECT_RAISE, "/storage/fence_wait_ms")
    ]
    assert (raised_values[name].value, raised_values[name].source) == (10_000, LimitSource.default)


def test_the_real_defaults_and_ceilings_are_pinned() -> None:
    budgets = Budgets.from_registry()

    assert (
        budgets.max_manifest_bytes,
        budgets.max_manifest_entries,
        budgets.max_walk_depth,
        budgets.max_walk_entries,
    ) == (16_777_216, 100_000, 64, 200_000)
    assert {name: (ENTRIES[name].ceiling, ENTRIES[name].project_may_raise) for name in _BUDGETS} == {
        MAX_MANIFEST_BYTES: (268_435_456, False),
        MAX_MANIFEST_ENTRIES: (1_600_000, False),
        MAX_WALK_DEPTH: (256, False),
        MAX_WALK_ENTRIES: (3_200_000, False),
    }
    fence = ENTRIES["storage.fence_wait_ms"]
    assert (fence.default, fence.minimum, fence.ceiling, fence.unit, fence.project_may_raise) == (
        10_000,
        1,
        160_000,
        LimitUnit.milliseconds,
        False,
    )
