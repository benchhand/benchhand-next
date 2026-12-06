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
import re
import shutil
import stat
import subprocess
import tracemalloc
from collections.abc import Callable, Iterator
from pathlib import Path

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
    ASSEMBLY_PREFIX,
    BUDGET_EXCEEDED,
    CANCELLED,
    CLEANUP_FAILED,
    DISK_FULL,
    MANIFEST_UNREADABLE,
    MAX_MANIFEST_BYTES,
    MAX_MANIFEST_ENTRIES,
    MAX_PATH_BYTES,
    MAX_WALK_DEPTH,
    MAX_WALK_ENTRIES,
    Assembly,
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


_MARKER = "synthetic-marker-5e1f"
# A manifest the model can't parse, each holding the marker: none of its bytes may reach the finding.
_UNREADABLE = {
    "an-unterminated-string": ('{"files": {"' + _MARKER).encode(),
    "invalid-utf-8": ('{"' + _MARKER).encode() + b'\xff\xfe": {}}',
    "a-contract-break": ('{"files": "' + _MARKER + '"}').encode(),
    "trailing-garbage": ('{"files": {}} ' + _MARKER).encode(),
    "not-an-object": ('["' + _MARKER + '"]').encode(),
}


@pytest.mark.parametrize("raw", list(_UNREADABLE.values()), ids=list(_UNREADABLE))
def test_a_manifest_that_does_not_parse_is_unreadable_and_quotes_none_of_it(
    staging: SafeRoot, project: Path, tmp_path: Path, raw: bytes
) -> None:
    """Every parse error gives `objects.manifest_unreadable` with a fixed message; pydantic's own error, which
    quotes the input, never leaves `read_manifest`."""
    (project / ".benchhand" / "staging" / "manifest.json").write_bytes(raw)

    with _folder(staging) as held:
        result = read_manifest(held, "manifest.json", Budgets.from_registry())

    refusal = _stopped(result, MANIFEST_UNREADABLE, None, tmp_path)
    assert refusal.cleanup is None
    assert refusal.finding.path is None and refusal.finding.pointer is None
    assert _MARKER not in refusal.finding.model_dump_json()
    assert _MARKER not in repr(refusal)


def test_the_unreadable_finding_is_the_same_whatever_the_parse_error(
    staging: SafeRoot, project: Path
) -> None:
    folder = project / ".benchhand" / "staging"
    for index, raw in enumerate(_UNREADABLE.values()):
        (folder / f"m{index}.json").write_bytes(raw)

    with _folder(staging) as held:
        results = [
            read_manifest(held, f"m{index}.json", Budgets.from_registry())
            for index in range(len(_UNREADABLE))
        ]

    assert all(isinstance(result, BoundsRefusal) for result in results), results
    assert (
        len({result.finding.model_dump_json() for result in results if isinstance(result, BoundsRefusal)})
        == 1
    )


def test_an_absent_manifest_raises_file_not_found(staging: SafeRoot) -> None:
    with _folder(staging) as held, pytest.raises(FileNotFoundError):
        read_manifest(held, "manifest.json", Budgets.from_registry())


def test_a_manifest_behind_a_link_is_refused_unread(staging: SafeRoot, project: Path, outside: Path) -> None:
    (project / ".benchhand" / "staging" / "manifest.json").symlink_to(outside)

    with _folder(staging) as held:
        result = read_manifest(held, "manifest.json", Budgets.from_registry())

    assert isinstance(result, PathRefusal)
    assert result.finding.code == "storage.path_refused"


_OS_TEXT = "disk said no at /secret/host/path"


@pytest.mark.parametrize("failing", ["read", "close"])
def test_a_manifest_read_or_close_error_is_unreadable_and_quotes_none_of_it(
    staging: SafeRoot, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failing: str
) -> None:
    """An `OSError` while the manifest is read, or while it is closed, gives `objects.manifest_unreadable` with a
    fixed message naming at most the errno: neither the error's own text nor a byte of the manifest leaves."""
    (project / ".benchhand" / "staging" / "manifest.json").write_bytes(_manifest_text(1) + _MARKER.encode())
    real_close = os.close

    def fail(*args: object) -> bytes:
        raise OSError(errno.EIO, _OS_TEXT)

    def close_then_fail(fd: int) -> None:
        real_close(fd)
        raise OSError(errno.EIO, _OS_TEXT)

    with _folder(staging) as held:
        if failing == "read":
            monkeypatch.setattr(os, "read", fail)
        else:
            monkeypatch.setattr(os, "close", close_then_fail)
        result = read_manifest(held, "manifest.json", Budgets.from_registry())
        monkeypatch.undo()

    refusal = _stopped(result, MANIFEST_UNREADABLE, None, tmp_path)
    shown = refusal.finding.model_dump_json()
    assert "EIO" in refusal.finding.message
    assert _OS_TEXT not in shown and "secret" not in shown and _MARKER not in shown
    assert refusal.finding.path is None


def test_a_manifest_read_error_closes_the_manifest(
    staging: SafeRoot, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (project / ".benchhand" / "staging" / "manifest.json").write_bytes(_manifest_text(1))
    closed: list[int] = []
    real_close = os.close

    def fail(*args: object) -> bytes:
        raise OSError(errno.EIO, _OS_TEXT)

    def close(fd: int) -> None:
        closed.append(fd)
        real_close(fd)

    with _folder(staging) as held:
        monkeypatch.setattr(os, "read", fail)
        monkeypatch.setattr(os, "close", close)
        result = read_manifest(held, "manifest.json", Budgets.from_registry())
        monkeypatch.undo()

    assert isinstance(result, BoundsRefusal) and result.finding.code == MANIFEST_UNREADABLE
    assert len(closed) == 2  # the primitive's lookup handle, then the read handle of the manifest
    with pytest.raises(OSError, match="Bad file descriptor"):
        os.fstat(closed[0])


def test_a_memory_error_while_a_manifest_is_read_is_raised(
    staging: SafeRoot, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (project / ".benchhand" / "staging" / "manifest.json").write_bytes(_manifest_text(1))

    def fail(*args: object) -> bytes:
        raise MemoryError

    with _folder(staging) as held:
        monkeypatch.setattr(os, "read", fail)
        with pytest.raises(MemoryError):
            read_manifest(held, "manifest.json", Budgets.from_registry())


# --- the manifest's entry count: one pass, a fixed state -------------------------------------------------

_MIB = 1 << 20
# A valid manifest holding one string of a mebibyte: a value the model reads not, a key of `files`, and an item
# of `binaries`; and how many entries each holds.
_LONG = {
    "a-top-level-value": (b'{"files": {}, "note": "' + b"a" * _MIB + b'"}', 0),
    "a-key-of-files": (b'{"files": {"' + b"a" * _MIB + b'": "' + _DIGEST.encode() + b'"}}', 1),
    "an-item-of-binaries": (b'{"files": {}, "binaries": ["' + b"a" * _MIB + b'"]}', 1),
}


def _peak(act: Callable[[], object]) -> tuple[object, int]:
    """What `act` gives, and the most memory Python's allocator held for it at once, by `tracemalloc`."""
    tracemalloc.start()
    try:
        result = act()
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    return result, peak


@pytest.mark.parametrize("where", list(_LONG))
def test_the_entry_count_of_a_mebibyte_string_holds_no_copy_of_it(where: str) -> None:
    """The count keeps a fixed state, so a string of a mebibyte costs it no more than a short one: under 1/64
    of the input, where a copy of the string, or a regex's backtracking state for it, is the input's size or more."""
    raw, entries = _LONG[where]

    counted, peak = _peak(lambda: sum(1 for _ in bounds._entry_starts(raw)))

    assert counted == entries
    assert peak < len(raw) // 64, f"{peak} bytes at the peak for {len(raw)} bytes of input"


@pytest.mark.parametrize("where", list(_LONG))
def test_a_manifest_with_a_mebibyte_string_is_read_in_under_four_times_its_size(
    staging: SafeRoot, project: Path, where: str
) -> None:
    """The whole read holds the bytes read, the join of their chunks a second copy for a moment, and the parsed
    model the string a third time: four times the input leaves one copy's room, and a cost per byte, such as the
    regex this count replaced, goes far past it."""
    raw, _entries = _LONG[where]
    (project / ".benchhand" / "staging" / "manifest.json").write_bytes(raw)

    with _folder(staging) as held:
        manifest, peak = _peak(lambda: read_manifest(held, "manifest.json", Budgets.from_registry()))

    assert isinstance(manifest, BundleManifest), manifest
    assert peak < 4 * len(raw), f"{peak} bytes at the peak for {len(raw)} bytes of input"


# Five entries, each string holding an escaped quote or an escaped backslash, some beside brackets, commas and
# colons that are only text; the note at the top level ends on an escaped backslash.
_ESCAPED = (
    r'{"note": "a \" ] } , : \\", "files": {"k\"[,:": "D", "k\\": "D"},'
    r' "binaries": ["x\"],[", "y\\", "\\\""]}'
).replace("D", _DIGEST)


def test_the_entry_count_skips_escaped_quotes_and_backslashes_inside_strings(
    staging: SafeRoot, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (project / ".benchhand" / "staging" / "manifest.json").write_text(_ESCAPED)

    with _folder(staging) as held:
        kept = read_manifest(held, "manifest.json", _budgets(monkeypatch, max_manifest_entries=5))
        refused = read_manifest(held, "manifest.json", _budgets(monkeypatch, max_manifest_entries=4))

    assert not isinstance(kept, (BoundsRefusal, PathRefusal)), kept
    assert sorted(kept.files) == ['k"[,:', "k\\"]
    assert kept.binaries == ['x"],[', "y\\", '\\"']
    _stopped(refused, BUDGET_EXCEEDED, MAX_MANIFEST_ENTRIES, tmp_path)


def test_an_object_inside_an_entry_counts_as_one_entry(
    staging: SafeRoot, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    text = (
        '{"files": {}, "inputs": {"i": "D"}, "parts": {"P1": {"outputs": ["a", "b"], "rev": "A"},'
        ' "P2": {"outputs": [], "rev": "B"}}}'
    ).replace("D", _DIGEST)
    (project / ".benchhand" / "staging" / "manifest.json").write_text(text)

    with _folder(staging) as held:
        kept = read_manifest(held, "manifest.json", _budgets(monkeypatch, max_manifest_entries=3))
        refused = read_manifest(held, "manifest.json", _budgets(monkeypatch, max_manifest_entries=2))

    assert not isinstance(kept, (BoundsRefusal, PathRefusal)), kept
    assert kept.parts is not None and sorted(kept.parts) == ["P1", "P2"]
    _stopped(refused, BUDGET_EXCEEDED, MAX_MANIFEST_ENTRIES, tmp_path)


def test_a_list_or_an_object_as_an_item_of_a_counted_list_counts_as_one_entry(
    staging: SafeRoot, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two nested items: within a budget of two the count passes and the model refuses them; within one the
    count refuses first."""
    text = '{"files": {}, "binaries": [["x", "y", "z"], {"a": ["b", "c"], "d": {}}]}'
    (project / ".benchhand" / "staging" / "manifest.json").write_text(text)

    with _folder(staging) as held:
        unreadable = read_manifest(held, "manifest.json", _budgets(monkeypatch, max_manifest_entries=2))
        refused = read_manifest(held, "manifest.json", _budgets(monkeypatch, max_manifest_entries=1))

    _stopped(unreadable, MANIFEST_UNREADABLE, None, tmp_path)
    _stopped(refused, BUDGET_EXCEEDED, MAX_MANIFEST_ENTRIES, tmp_path)


@pytest.mark.parametrize(
    "text",
    [
        '{"files": {"a": "' + _DIGEST,
        '{"files": {"a": "' + _DIGEST + '"}, "note": "never closed}',
        '{"files": {"never closed',
    ],
    ids=["a-value", "a-top-level-value", "a-key"],
)
def test_a_manifest_with_an_unterminated_string_is_refused(
    staging: SafeRoot, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, text: str
) -> None:
    (project / ".benchhand" / "staging" / "manifest.json").write_text(text)

    with _folder(staging) as held:
        result = read_manifest(held, "manifest.json", _budgets(monkeypatch, max_manifest_entries=1))

    _stopped(result, MANIFEST_UNREADABLE, None, tmp_path)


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


def test_a_starting_folder_past_the_path_budget_is_refused_before_it_is_opened(
    staging: SafeRoot, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (project / ".benchhand" / "staging" / "tree").mkdir()
    at_limit = len(_TREE_PREFIX.removesuffix("/"))
    opened: list[str | None] = []
    real = SafeRoot.folder

    def spy(self: SafeRoot, path: str | None = None, *, create: bool = False) -> Folder | PathRefusal:
        opened.append(path)
        return real(self, path, create=create)

    monkeypatch.setattr(SafeRoot, "folder", spy)

    kept = walk(staging, "tree", _budgets(monkeypatch, max_path_bytes=at_limit))
    refused = walk(staging, "tree", _budgets(monkeypatch, max_path_bytes=at_limit - 1))

    assert kept == Tree(folders=(), files=())
    _stopped(refused, BUDGET_EXCEEDED, MAX_PATH_BYTES, tmp_path)
    assert opened == ["tree"], "the starting folder past the budget is never opened"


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


def _write(held: Assembly, name: str, data: bytes) -> None:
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


def _assemblies(project: Path) -> list[Path]:
    """The assembly folders in the staging root."""
    return sorted((project / ".benchhand" / "staging").glob(f"{ASSEMBLY_PREFIX}*"))


def _assembly(project: Path) -> Path:
    """The one assembly folder in the staging root."""
    (found,) = _assemblies(project)
    return found


def _setfacl(path: Path, spec: str) -> None:
    if shutil.which("setfacl") is None:
        pytest.skip("setfacl is not installed")
    done = subprocess.run(["setfacl", "-m", spec, str(path)], capture_output=True, check=False)
    if done.returncode != 0:
        pytest.skip("ACLs are off on this file system")


def _assert_only_the_assembly_went(project: Path, sibling: Path, outside: Path) -> None:
    assert _assemblies(project) == []
    assert set(os.listdir(project / ".benchhand" / "staging")) - {"source"} == {"jobs"}
    assert sorted(os.listdir(sibling.parent)) == ["other"]
    assert (sibling / "kept").read_bytes() == b"kept"
    assert outside.read_bytes() == _OUTSIDE_BYTES


@pytest.mark.parametrize("code", [errno.ENOSPC, errno.EDQUOT])
def test_a_full_disk_gives_disk_full_and_removes_only_the_assembly_folder(
    staging: SafeRoot, project: Path, outside: Path, monkeypatch: pytest.MonkeyPatch, code: int
) -> None:
    tmp_path = project.parent
    sibling = _project_with_a_sibling(project)
    real = os.write

    def build(held: Assembly, budgets: Budgets) -> str:
        assert held.make_folder("sub") is None
        _write(held, "first", b"written")
        _write(held, "sub/second", b"written")

        def full(fd: int, data: bytes) -> int:
            raise OSError(code, os.strerror(code))

        monkeypatch.setattr(os, "write", full)
        _write(held, "third", b"not written")
        return "published"

    result = assemble(staging, Budgets.from_registry(), build)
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

    def build(held: Assembly, budgets: Budgets) -> str:
        held.make_folder("sub")
        _write(held, "first", b"written")
        budgets.checkpoint()
        cancel.cancel()
        budgets.checkpoint()
        return "published"

    result = assemble(staging, Budgets.from_registry(cancel=cancel), build)

    refusal = _stopped(result, CANCELLED, None, tmp_path)
    assert refusal.cleanup is None
    _assert_only_the_assembly_went(project, sibling, outside)


def test_a_cancellation_before_the_assembly_makes_nothing(
    staging: SafeRoot, project: Path, tmp_path: Path
) -> None:
    cancel = CancelToken()
    cancel.cancel()

    result = assemble(staging, Budgets.from_registry(cancel=cancel), lambda held, b: "x")

    _stopped(result, CANCELLED, None, tmp_path)
    assert os.listdir(project / ".benchhand" / "staging") == []


def test_a_link_in_the_assembly_is_removed_as_a_link_and_its_target_kept(
    staging: SafeRoot, project: Path, outside: Path, tmp_path: Path
) -> None:
    """A link the operation left in its folder is removed as a link, and its target is kept."""
    sibling = _project_with_a_sibling(project)

    def build(held: Assembly, budgets: Budgets) -> str:
        os.symlink(outside, _assembly(project) / "link")
        raise OSError(errno.ENOSPC, "full")

    result = assemble(staging, Budgets.from_registry(), build)

    refusal = _stopped(result, DISK_FULL, None, tmp_path)
    assert refusal.cleanup is None
    _assert_only_the_assembly_went(project, sibling, outside)


def test_a_link_refusal_removes_the_assembly_and_keeps_each_link_target(
    staging: SafeRoot, project: Path, outside: Path
) -> None:
    """The operation's own walk refuses a link it left; the cleanup removes a link in the assembly folder itself,
    and never what it points at."""
    sibling = _project_with_a_sibling(project)

    def build(held: Assembly, budgets: Budgets) -> object:
        _write(held, "first", b"written")
        os.symlink(sibling, _assembly(project) / "to-a-folder")
        return walk(staging, held.path, budgets)

    result = assemble(staging, Budgets.from_registry(), build)

    assert isinstance(result, PathRefusal), result
    assert result.finding.code == PATH_REFUSED
    _assert_only_the_assembly_went(project, sibling, outside)


def test_a_link_in_a_folder_the_assembly_did_not_make_private_refuses_and_a_retry_still_assembles(
    staging: SafeRoot, project: Path, outside: Path, tmp_path: Path
) -> None:
    """Ruling 3: a link is unlinked unopened only in this call's own 0700 assembly folder. The same link in a
    folder the build made inside it (0755, not the folder this call made and holds by identity) refuses and is
    kept, its target untouched; the refusal leaves nothing that stops a retry."""
    sibling = _project_with_a_sibling(project)

    def build(held: Assembly, budgets: Budgets) -> object:
        held.make_folder("sub")
        os.symlink(outside, _assembly(project) / "sub" / "to-a-file")
        raise OSError(errno.ENOSPC, "full")

    result = assemble(staging, Budgets.from_registry(), build)

    assert isinstance(result, BoundsRefusal | PathRefusal), result
    assert result.cleanup is not None
    assert str(tmp_path) not in result.cleanup.model_dump_json()
    (left,) = _assemblies(project)
    assert (left / "sub" / "to-a-file").is_symlink()
    assert outside.read_bytes() == _OUTSIDE_BYTES
    assert (sibling / "kept").read_bytes() == b"kept"
    again = assemble(staging, Budgets.from_registry(), lambda held, b: "x")
    assert again == "x", again


@pytest.mark.parametrize("hazard", ["0750", "acl"])
def test_a_link_in_an_assembly_folder_no_longer_private_refuses(
    staging: SafeRoot, project: Path, outside: Path, tmp_path: Path, hazard: str
) -> None:
    """Ruling 3: once the assembly folder is 0750, or carries an ACL grant, it is no longer this call's own
    private folder, so a link in it refuses and is kept, and its target is untouched."""

    def build(held: Assembly, budgets: Budgets) -> object:
        folder = _assembly(project)
        os.symlink(outside, folder / "to-a-file")
        if hazard == "0750":
            folder.chmod(0o750)
        else:
            _setfacl(folder, "u:nobody:r,m::---")  # the mask keeps the mode 0700; the entry still grants
            assert stat.S_IMODE(folder.stat().st_mode) == 0o700
        raise OSError(errno.ENOSPC, "full")

    result = assemble(staging, Budgets.from_registry(), build)

    assert isinstance(result, BoundsRefusal | PathRefusal), result
    assert result.cleanup is not None
    assert str(tmp_path) not in result.cleanup.model_dump_json()
    (left,) = _assemblies(project)
    assert (left / "to-a-file").is_symlink()
    assert outside.read_bytes() == _OUTSIDE_BYTES


def _deep_in(held: Assembly, levels: int) -> object:
    """`levels` nested folders made through `held`, the deepest holding a file; the first refusal, else None."""
    folder = ""
    for level in range(levels):
        folder = f"{folder}d{level}"
        made = held.make_folder(folder)
        if made is not None:
            return made
        folder = f"{folder}/"
    fd = held.create(f"{folder}leaf")
    if not isinstance(fd, int):
        return fd
    os.close(fd)
    return None


def test_a_depth_refusal_removes_the_assembly(
    staging: SafeRoot, project: Path, outside: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The operation's walk of a source too deep gives its refusal, and the cleanup removes what it built."""
    sibling = _project_with_a_sibling(project)
    _deep(project / ".benchhand" / "staging" / "source", 4)
    budgets = _budgets(monkeypatch, max_walk_depth=3)

    def build(held: Assembly, budgets: Budgets) -> object:
        assert _deep_in(held, 3) is None
        return walk(staging, "source", budgets)

    result = assemble(staging, budgets, build)

    refusal = _stopped(result, BUDGET_EXCEEDED, MAX_WALK_DEPTH, tmp_path)
    assert refusal.cleanup is None
    _assert_only_the_assembly_went(project, sibling, outside)


def test_a_build_past_the_depth_budget_is_refused_and_the_assembly_removed(
    staging: SafeRoot, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The build's own folder too deep is refused before it is made, so the cleanup can take all of it."""
    budgets = _budgets(monkeypatch, max_walk_depth=2)
    left: list[bool] = []

    def build(held: Assembly, budgets: Budgets) -> object:
        refused = _deep_in(held, 3)
        left.append((_assembly(project) / "d0" / "d1" / "d2").exists())
        return refused

    result = assemble(staging, budgets, build)

    refusal = _stopped(result, BUDGET_EXCEEDED, MAX_WALK_DEPTH, tmp_path)
    assert refusal.cleanup is None
    assert left == [False], "the folder past the budget is never made"
    assert _assemblies(project) == []


_ASSEMBLY_PATH_BYTES = len(".benchhand/staging/") + len(ASSEMBLY_PREFIX) + 32
# Each budget at its edge: its lowered default, the entries that reach it (a trailing `/` makes a folder), and the
# one entry past it.
_EDGES = {
    MAX_WALK_DEPTH: ({"max_walk_depth": 2}, ["a/", "a/b/", "a/b/f"], "a/b/c/"),
    MAX_WALK_ENTRIES: ({"max_walk_entries": 3}, ["a", "b/", "b/c"], "d"),
    MAX_PATH_BYTES: ({"max_path_bytes": _ASSEMBLY_PATH_BYTES + 5}, ["abcd", "e/"], "abcde"),
}


def _make(held: Assembly, entry: str) -> object:
    """`entry` made through `held`: a folder for a trailing `/`, else a file; its refusal, else None."""
    if entry.endswith("/"):
        return held.make_folder(entry.removesuffix("/"))
    fd = held.create(entry)
    if not isinstance(fd, int):
        return fd
    os.close(fd)
    return None


@pytest.mark.parametrize("budget", list(_EDGES))
def test_a_build_at_a_budget_builds_and_its_cleanup_removes_it_whole(
    staging: SafeRoot, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, budget: str
) -> None:
    defaults, entries, _past = _EDGES[budget]
    budgets = _budgets(monkeypatch, **defaults)
    walked: list[object] = []

    def build(held: Assembly, budgets: Budgets) -> str:
        for entry in entries:
            assert _make(held, entry) is None, entry
        walked.append(walk(staging, held.path, budgets))
        raise OperationCancelled

    result = assemble(staging, budgets, build)

    refusal = _stopped(result, CANCELLED, None, tmp_path)
    assert refusal.cleanup is None
    assert isinstance(walked[0], Tree), walked[0]
    assert _assemblies(project) == []


@pytest.mark.parametrize("budget", list(_EDGES))
def test_a_build_one_entry_past_a_budget_is_refused_before_it_is_made_and_leaves_nothing(
    staging: SafeRoot, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, budget: str
) -> None:
    defaults, entries, past = _EDGES[budget]
    budgets = _budgets(monkeypatch, **defaults)
    left: list[bool] = []

    def build(held: Assembly, budgets: Budgets) -> object:
        for entry in entries:
            assert _make(held, entry) is None, entry
        refused = _make(held, past)
        left.append((_assembly(project) / past.removesuffix("/")).exists())
        return refused

    result = assemble(staging, budgets, build)

    refusal = _stopped(result, BUDGET_EXCEEDED, budget, tmp_path)
    assert refusal.cleanup is None
    assert left == [False], "the entry past the budget is never made"
    assert _assemblies(project) == []


def test_entries_made_around_the_assembly_past_the_depth_budget_stop_the_cleanup_and_are_reported(
    staging: SafeRoot, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Entries a build makes by a raw `os` call aren't counted: a cleanup that meets them past its budget stops
    and reports it beside the refusal (the module's stated limit)."""
    budgets = _budgets(monkeypatch, max_walk_depth=2)

    def build(held: Assembly, budgets: Budgets) -> str:
        _deep(_assembly(project), 3)
        raise OSError(errno.ENOSPC, "full")

    result = assemble(staging, budgets, build)

    refusal = _stopped(result, DISK_FULL, None, tmp_path)
    assert refusal.cleanup is not None and refusal.cleanup.code == BUDGET_EXCEEDED
    assert MAX_WALK_DEPTH in refusal.cleanup.message
    assert (_assembly(project) / "d0" / "d1" / "d2" / "leaf").read_bytes() == b"leaf"


def test_an_assembly_folder_past_the_path_budget_is_refused_before_it_is_made(
    staging: SafeRoot, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    refused = assemble(
        staging, _budgets(monkeypatch, max_path_bytes=_ASSEMBLY_PATH_BYTES - 1), lambda held, b: "x"
    )
    assert os.listdir(project / ".benchhand" / "staging") == []
    kept = assemble(staging, _budgets(monkeypatch, max_path_bytes=_ASSEMBLY_PATH_BYTES), lambda h, b: "x")

    _stopped(refused, BUDGET_EXCEEDED, MAX_PATH_BYTES, tmp_path)
    assert kept == "x"
    assert len(_assemblies(project)) == 1


def test_a_folder_made_at_the_name_before_the_create_is_never_taken_as_its_own(
    staging: SafeRoot, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Another process makes the folder just before the `mkdir`: the create is exclusive, so it refuses."""
    real = os.mkdir

    def mkdir(name: str, mode: int = 0o777, *, dir_fd: int | None = None) -> None:
        if isinstance(name, str) and name.startswith(ASSEMBLY_PREFIX):
            real(name, mode, dir_fd=dir_fd)
            (_assembly(project) / "theirs").write_bytes(b"theirs")
        real(name, mode, dir_fd=dir_fd)

    monkeypatch.setattr(os, "mkdir", mkdir)
    built: list[str] = []

    result = assemble(staging, Budgets.from_registry(), lambda held, b: built.append("x"))

    assert isinstance(result, PathRefusal), result
    assert result.finding.code == PATH_REFUSED
    assert "already exists" in result.finding.message
    assert built == []
    assert sorted(os.listdir(_assembly(project))) == ["theirs"]


def _a_full_private_folder(path: Path, elsewhere: Path) -> None:
    path.mkdir()
    path.chmod(0o700)
    (path / "theirs").write_bytes(b"theirs")


def _an_open_empty_folder(path: Path, elsewhere: Path) -> None:
    path.mkdir()
    path.chmod(0o755)


def _a_link_to_a_folder(path: Path, elsewhere: Path) -> None:
    path.symlink_to(elsewhere)


def _untouched(path: Path, elsewhere: Path, put: Callable[[Path, Path], None]) -> None:
    """What `put` put at `path` is as it was put."""
    if put is _a_link_to_a_folder:
        assert path.is_symlink() and os.readlink(path) == str(elsewhere)
    elif put is _a_full_private_folder:
        assert os.listdir(path) == ["theirs"] and (path / "theirs").read_bytes() == b"theirs"
    else:
        assert os.listdir(path) == [] and (path.stat().st_mode & 0o777) == 0o755
    assert os.listdir(elsewhere) == ["kept"]


@pytest.mark.parametrize("put", [_a_full_private_folder, _an_open_empty_folder, _a_link_to_a_folder])
def test_an_entry_swapped_in_between_the_mkdir_and_the_open_is_refused_untouched(
    staging: SafeRoot,
    project: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    put: Callable[[Path, Path], None],
) -> None:
    """Another process moves the folder just made and puts its own entry at the name before the open: a link, a
    folder that holds a file, or one of another mode is refused, and neither it nor the moved folder is used."""
    folder = project / ".benchhand" / "staging"
    moved = tmp_path / "moved"
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "kept").write_bytes(b"kept")
    real = os.mkdir
    swapped: list[Path] = []

    def mkdir(name: str, mode: int = 0o777, *, dir_fd: int | None = None) -> None:
        real(name, mode, dir_fd=dir_fd)
        if isinstance(name, str) and name.startswith(ASSEMBLY_PREFIX):
            os.rename(folder / name, moved)
            put(folder / name, elsewhere)
            swapped.append(folder / name)

    monkeypatch.setattr(os, "mkdir", mkdir)
    built: list[str] = []

    result = assemble(staging, Budgets.from_registry(), lambda held, b: built.append("x"))

    assert isinstance(result, PathRefusal), result
    assert result.finding.code == PATH_REFUSED
    assert str(tmp_path) not in result.finding.model_dump_json()
    assert built == []
    _untouched(swapped[0], elsewhere, put)
    assert os.listdir(moved) == []


def test_a_folder_another_user_owns_is_refused_and_nothing_in_it_used_or_removed(
    staging: SafeRoot, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The assembly folder opened is owned by another user, as `geteuid` reports once it is made: refused."""
    euid = os.geteuid()
    real = Folder.make_private_child

    def make_private_child(self: Folder, name: str) -> Folder | PathRefusal:
        made = real(self, name)
        monkeypatch.setattr(os, "geteuid", lambda: euid + 1)
        return made

    monkeypatch.setattr(Folder, "make_private_child", make_private_child)
    built: list[str] = []

    result = assemble(staging, Budgets.from_registry(), lambda held, b: built.append("x"))

    assert isinstance(result, PathRefusal), result
    assert result.finding.code == PATH_REFUSED
    assert built == []
    assert os.listdir(_assembly(project)) == []


def test_a_swap_after_the_open_never_makes_the_swapped_in_folder_the_owner(
    staging: SafeRoot, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The owner is the folder held, by `fstat` on its handle: a private, empty folder put at the name once the
    folder is open is never removed, nor is the moved one, which the build's handle still holds."""
    folder = project / ".benchhand" / "staging"
    moved = tmp_path / "moved"
    real = Folder.make_private_child
    theirs: list[Path] = []

    def make_private_child(self: Folder, name: str) -> Folder | PathRefusal:
        made = real(self, name)
        os.rename(folder / name, moved)
        (folder / name).mkdir()
        (folder / name).chmod(0o700)
        theirs.append(folder / name)
        return made

    monkeypatch.setattr(Folder, "make_private_child", make_private_child)

    def build(held: Assembly, budgets: Budgets) -> str:
        raise OSError(errno.ENOSPC, "full")

    result = assemble(staging, Budgets.from_registry(), build)

    refusal = _stopped(result, DISK_FULL, None, tmp_path)
    assert refusal.cleanup is not None and refusal.cleanup.code == PATH_REFUSED
    assert theirs[0].is_dir() and os.listdir(theirs[0]) == []
    assert moved.is_dir()


def test_a_finished_assembly_folder_is_private_and_named_at_random(staging: SafeRoot, project: Path) -> None:
    paths: list[str] = []

    def build(held: Assembly, budgets: Budgets) -> str:
        paths.append(held.path)
        return "published"

    assert assemble(staging, Budgets.from_registry(), build) == "published"
    assert assemble(staging, Budgets.from_registry(), build) == "published"

    assert len(set(paths)) == 2
    for path in paths:
        assert re.fullmatch(rf"{re.escape(ASSEMBLY_PREFIX)}[0-9a-f]{{32}}", path), path
        assert (project / ".benchhand" / "staging" / path).stat().st_mode & 0o777 == 0o700


def test_a_folder_swapped_in_under_the_name_is_never_removed(
    staging: SafeRoot, project: Path, tmp_path: Path
) -> None:
    """The assembly folder is moved away and another put at its name: the cleanup refuses it and removes
    nothing, neither the folder now at the name nor what the moved one holds."""
    moved = project / ".benchhand" / "staging" / "moved"
    names: list[Path] = []

    def build(held: Assembly, budgets: Budgets) -> str:
        _write(held, "first", b"written")
        names.append(_assembly(project))
        os.rename(names[0], moved)
        names[0].mkdir()
        (names[0] / "theirs").write_bytes(b"theirs")
        raise OSError(errno.ENOSPC, "full")

    result = assemble(staging, Budgets.from_registry(), build)

    refusal = _stopped(result, DISK_FULL, None, tmp_path)
    assert refusal.cleanup is not None and refusal.cleanup.code == PATH_REFUSED
    assert (names[0] / "theirs").read_bytes() == b"theirs"
    assert (moved / "first").read_bytes() == b"written"
    assert sorted(os.listdir(moved.parent)) == sorted([names[0].name, "moved"])


def test_an_empty_folder_swapped_in_under_the_name_is_never_removed(
    staging: SafeRoot, project: Path, tmp_path: Path
) -> None:
    moved = project / ".benchhand" / "staging" / "moved"
    names: list[Path] = []

    def build(held: Assembly, budgets: Budgets) -> str:
        names.append(_assembly(project))
        os.rename(names[0], moved)
        names[0].mkdir()
        raise OperationCancelled

    result = assemble(staging, Budgets.from_registry(), build)

    refusal = _stopped(result, CANCELLED, None, tmp_path)
    assert refusal.cleanup is not None and refusal.cleanup.code == PATH_REFUSED
    assert names[0].is_dir()


@pytest.mark.parametrize("name", [RootName.sealed, RootName.objects])
def test_a_root_other_than_staging_is_refused_before_anything_is_made(project: Path, name: RootName) -> None:
    """An assembly folder lives only in `.benchhand/staging/`: a root of any other name is refused, even one this
    user owns with mode 0700 whose access allows anything, and nothing is made in it or anywhere else."""
    built: list[str] = []
    with ProjectAnchor.open(ProjectLayout(project)) as anchor:
        other = anchor.root(name, create=True)
        assert isinstance(other, SafeRoot), other
        with other:
            os.chmod(project / ".benchhand" / name.value, 0o700)
            result = assemble(other, Budgets.from_registry(), lambda held, b: built.append("x"))

    assert isinstance(result, PathRefusal), result
    assert result.finding.code == PATH_REFUSED
    assert result.finding.path is None
    assert built == []
    assert os.listdir(project / ".benchhand") == [name.value]
    assert os.listdir(project / ".benchhand" / name.value) == []


def _nothing_made(project: Path) -> None:
    """Nothing was made in the staging folder or anywhere else under `.benchhand/`."""
    assert os.listdir(project / ".benchhand") == ["staging"]
    assert os.listdir(project / ".benchhand" / "staging") == []


@pytest.mark.parametrize("umask", [0o077, 0o277, 0o177, 0o022], ids=["077", "277", "177", "022"])
def test_the_assembly_folder_is_exactly_0700_whatever_the_umask_and_the_umask_is_never_touched(
    staging: SafeRoot, project: Path, monkeypatch: pytest.MonkeyPatch, umask: int
) -> None:
    """FR-065 (lead ruling B, round 8): the build gets a folder of exactly 0700, set through its handle, under a
    umask that takes an owner bit (277, 177) as under any other; `os.umask` is never called, so the umask the test
    set is the one in force afterwards."""
    real_umask = os.umask
    calls: list[int] = []
    modes: list[int] = []
    previous = real_umask(umask)
    try:
        monkeypatch.setattr(os, "umask", lambda mask: calls.append(mask) or real_umask(mask))
        result = assemble(
            staging,
            Budgets.from_registry(),
            lambda held, b: modes.append(stat.S_IMODE(os.stat(_assembly(project)).st_mode)),
        )
        monkeypatch.undo()
    finally:
        left = real_umask(previous)

    assert not isinstance(result, (PathRefusal, BoundsRefusal)), result
    assert modes == [0o700]
    assert calls == []
    assert left == umask


@pytest.mark.skipif(os.geteuid() == 0, reason="root opens a 0000 folder")
@pytest.mark.parametrize("umask", [0o700, 0o777], ids=["700", "777"])
def test_a_umask_that_leaves_the_assembly_folder_unopenable_is_refused_and_the_folder_left(
    staging: SafeRoot, project: Path, umask: int
) -> None:
    """A umask that takes the owner's read bit leaves the folder made 0000: it can't be opened, so neither checked
    nor set through a handle. The call is refused, never raised, the build isn't run, and the folder, never checked,
    is left and the finding says so (the stricter outcome, round 8). A retry under a usable umask makes one."""
    built: list[str] = []
    previous = os.umask(umask)
    try:
        result = assemble(staging, Budgets.from_registry(), lambda held, b: built.append("x"))
    finally:
        os.umask(previous)

    assert isinstance(result, PathRefusal), result
    assert result.finding.code == PATH_REFUSED
    assert "the folder was left in place" in result.finding.message and "(EACCES)" in result.finding.message
    assert built == []
    left = _assemblies(project)
    assert len(left) == 1
    left[0].chmod(0o700)
    retried = assemble(staging, Budgets.from_registry(), lambda held, b: built.append("y"))
    assert not isinstance(retried, (PathRefusal, BoundsRefusal)), retried
    assert built == ["y"]


@pytest.mark.parametrize("when", ["before-the-open", "after-the-open"])
def test_an_empty_private_folder_swapped_in_after_the_mkdir_is_never_adopted_or_removed(
    staging: SafeRoot, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, when: str
) -> None:
    """Round 7, high (`bounds.py:809`): after the `stat` that takes the assembly folder's identity, an empty folder
    of this user's, mode 0700, is put at its name, before the open or between the open and the identity check. It
    would pass every check `assemble` makes on its own, so only the identity tells it apart: the call is refused,
    the build isn't run, the handle is closed, and the replacement stays, never adopted or removed."""
    folder = project / ".benchhand" / "staging"
    real_open = os.open
    opened: list[int] = []
    swapped: list[os.stat_result] = []

    def swap(name: str) -> None:
        os.rename(folder / name, tmp_path / "moved")
        (folder / name).mkdir()
        (folder / name).chmod(0o700)
        swapped.append((folder / name).stat())

    def hooked_open(path: str, flags: int, mode: int = 0o777, *, dir_fd: int | None = None) -> int:
        if not isinstance(path, str) or not path.startswith(ASSEMBLY_PREFIX) or swapped:
            return real_open(path, flags, mode, dir_fd=dir_fd)
        if when == "before-the-open":
            swap(path)
        fd = real_open(path, flags, mode, dir_fd=dir_fd)
        opened.append(fd)
        if when == "after-the-open":
            swap(path)
        return fd

    monkeypatch.setattr(os, "open", hooked_open)
    built: list[str] = []
    result = assemble(staging, Budgets.from_registry(), lambda held, b: built.append("x"))
    monkeypatch.undo()

    assert isinstance(result, PathRefusal), result
    assert "was replaced by another folder after it was made" in result.finding.message
    assert str(tmp_path) not in result.finding.model_dump_json()
    assert built == []
    assert len(opened) == 1
    with pytest.raises(OSError) as raised:
        os.fstat(opened[0])
    assert raised.value.errno == errno.EBADF
    (kept,) = _assemblies(project)
    assert (kept.stat().st_dev, kept.stat().st_ino) == (swapped[0].st_dev, swapped[0].st_ino)
    assert os.listdir(kept) == []
    assert os.listdir(tmp_path / "moved") == []


@pytest.mark.parametrize("mode", [0o755, 0o750, 0o711, 0o500])
def test_a_staging_folder_of_another_mode_is_refused_and_nothing_is_made(
    staging: SafeRoot, project: Path, tmp_path: Path, mode: int
) -> None:
    os.chmod(project / ".benchhand" / "staging", mode)
    built: list[str] = []
    try:
        result = assemble(staging, Budgets.from_registry(), lambda held, b: built.append("x"))
    finally:
        os.chmod(project / ".benchhand" / "staging", 0o700)

    assert isinstance(result, PathRefusal), result
    assert result.finding.code == PATH_REFUSED
    assert "0700" in result.finding.message
    assert result.finding.path is None and str(tmp_path) not in result.finding.model_dump_json()
    assert built == []
    _nothing_made(project)


def _fstat_of(monkeypatch: pytest.MonkeyPatch, fd: int, **changed: int) -> None:
    """`os.fstat` of `fd` reports `changed` (`st_uid`, `st_mode`); every other handle's is as it is."""
    real = os.fstat
    fields = (
        "st_mode",
        "st_ino",
        "st_dev",
        "st_nlink",
        "st_uid",
        "st_gid",
        "st_size",
        "st_atime",
        "st_mtime",
    )

    def fstat(target: int) -> os.stat_result:
        found = real(target)
        if target != fd:
            return found
        values: list[float] = [changed[name] if name in changed else getattr(found, name) for name in fields]
        return os.stat_result((*values, found.st_ctime))

    monkeypatch.setattr(os, "fstat", fstat)


@pytest.mark.parametrize(
    "changed",
    [{"st_uid": os.geteuid() + 1}, {"st_mode": stat.S_IFDIR | 0o770}, {"st_mode": stat.S_IFREG | 0o700}],
    ids=["another-owner", "another-mode", "not-a-folder"],
)
def test_a_staging_handle_whose_fstat_is_not_this_users_private_folder_is_refused(
    staging: SafeRoot, project: Path, monkeypatch: pytest.MonkeyPatch, changed: dict[str, int]
) -> None:
    """The check is `fstat` on the held staging handle, never a lookup of its name: what the name shows (this
    user's, 0700) doesn't count."""
    _fstat_of(monkeypatch, staging.fd, **changed)
    built: list[str] = []

    result = assemble(staging, Budgets.from_registry(), lambda held, b: built.append("x"))

    assert isinstance(result, PathRefusal), result
    assert result.finding.code == PATH_REFUSED
    assert built == []
    _nothing_made(project)


def test_the_assembly_folder_is_made_directly_in_the_staging_folder(staging: SafeRoot, project: Path) -> None:
    seen: list[tuple[tuple[str, ...], tuple[str, ...]]] = []

    def build(held: Assembly, budgets: Budgets) -> str:
        seen.append((staging.parts, held.parts))
        return "published"

    assert assemble(staging, Budgets.from_registry(), build) == "published"

    ((root_parts, parts),) = seen
    assert root_parts == (".benchhand", "staging")
    assert len(parts) == 1 and parts[0].startswith(ASSEMBLY_PREFIX)
    assert os.listdir(project / ".benchhand" / "staging") == [parts[0]]
    assert os.listdir(project / ".benchhand") == ["staging"]


# --- an assembly's own entries: a folder over a file it made ---------------------------------------------


def test_a_folder_at_a_path_the_assembly_made_as_a_file_is_refused_as_folder_make_refuses_it(
    staging: SafeRoot, project: Path
) -> None:
    """`make_folder` of a file the build made gives the refusal `Folder.make_folder` gives for an existing file,
    and makes nothing; the file stays."""
    (project / ".benchhand" / "staging" / "plain").write_bytes(b"plain")
    with _folder(staging) as held:
        expected = held.make_folder("plain")
    seen: list[object] = []

    def build(held: Assembly, budgets: Budgets) -> str:
        _write(held, "a", b"file")
        seen.append(held.make_folder("a"))
        seen.append((_assembly(project) / "a").read_bytes())
        return "published"

    assert assemble(staging, Budgets.from_registry(), build) == "published"

    refused, kept = seen
    assert isinstance(expected, PathRefusal) and isinstance(refused, PathRefusal), (expected, refused)
    assert refused.finding.code == expected.finding.code == PATH_REFUSED
    assert refused.finding.message == expected.finding.message
    assert kept == b"file"
    assert os.listdir(_assembly(project)) == ["a"]


def test_a_path_made_twice_is_refused_by_create_and_a_folder_made_again_is_kept(
    staging: SafeRoot, project: Path
) -> None:
    seen: list[object] = []

    def build(held: Assembly, budgets: Budgets) -> str:
        _write(held, "a", b"file")
        assert held.make_folder("d") is None
        assert held.make_folder("d") is None
        for path in ("a", "d"):
            with pytest.raises(FileExistsError):
                held.create(path)
            seen.append(path)
        return "published"

    assert assemble(staging, Budgets.from_registry(), build) == "published"

    assert seen == ["a", "d"]
    assert sorted(os.listdir(_assembly(project))) == ["a", "d"]
    assert (_assembly(project) / "a").read_bytes() == b"file"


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
    _failing(monkeypatch, "mkdir", errno.ENOSPC, lambda entry: str(entry).startswith(ASSEMBLY_PREFIX))

    result = assemble(staging, Budgets.from_registry(), lambda held, b: "x")

    refusal = _stopped(result, DISK_FULL, None, tmp_path)
    assert "(ENOSPC)" in refusal.finding.message
    assert _assemblies(project) == []


def test_a_full_quota_in_the_cleanup_is_reported_beside_the_refusal_it_never_replaces(
    staging: SafeRoot, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def build(held: Assembly, budgets: Budgets) -> str:
        _write(held, "first", b"written")
        _failing(monkeypatch, "unlink", errno.EDQUOT, lambda entry: entry == "first")
        raise OperationCancelled

    result = assemble(staging, Budgets.from_registry(), build)

    refusal = _stopped(result, CANCELLED, None, tmp_path)
    assert refusal.cleanup is not None and refusal.cleanup.code == DISK_FULL
    assert "(EDQUOT)" in refusal.cleanup.message
    assert os.strerror(errno.EDQUOT) not in refusal.cleanup.message


def test_another_error_while_the_folder_is_made_is_raised(
    staging: SafeRoot, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _failing(monkeypatch, "mkdir", errno.EIO, lambda entry: str(entry).startswith(ASSEMBLY_PREFIX))

    with pytest.raises(OSError) as raised:
        assemble(staging, Budgets.from_registry(), lambda held, b: "x")

    assert raised.value.errno == errno.EIO


@pytest.mark.parametrize("primary", [CANCELLED, DISK_FULL])
@pytest.mark.parametrize("stage", ["unlink", "rmdir", "rename"])
def test_a_cleanup_error_never_replaces_the_primary_refusal_and_is_attached_beside_it(
    staging: SafeRoot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, primary: str, stage: str
) -> None:
    """Round 7, medium (`bounds.py:672`): an `EIO` in the cleanup, removing a file, the folder, or renaming it aside,
    after a cancellation or a full disk. The primary refusal stays the result, the cleanup's finding is attached
    beside it with a fixed message and the errno's name only, and nothing is raised."""

    def build(held: Assembly, budgets: Budgets) -> str:
        _write(held, "first", b"written")
        _failing(monkeypatch, stage, errno.EIO, lambda entry: True)
        if primary == DISK_FULL:
            raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))
        raise OperationCancelled

    result = assemble(staging, Budgets.from_registry(), build)
    monkeypatch.undo()

    refusal = _stopped(result, primary, None, tmp_path)
    assert refusal.cleanup is not None and refusal.cleanup.code == CLEANUP_FAILED
    assert refusal.cleanup.message.endswith("(EIO).")
    assert os.strerror(errno.EIO) not in refusal.cleanup.model_dump_json()
    assert str(tmp_path) not in refusal.cleanup.model_dump_json()
    assert len(_assemblies(tmp_path / "project")) == 1  # what the cleanup hadn't removed is left


def test_a_cleanup_error_after_the_assembly_folders_mode_refusal_is_attached_beside_it(
    staging: SafeRoot, project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Round 8, medium (`paths.py:412`): the assembly folder's mode can't be set, and the `rmdir` that removes it again
    fails with `EIO`. `assemble` gives the mode refusal first, the build isn't run, and the cleanup's finding is
    beside it with the errno's name only; the folder is left."""

    def fchmod(fd: int, mode: int) -> None:
        raise OSError(errno.EPERM, os.strerror(errno.EPERM))

    monkeypatch.setattr(os, "fchmod", fchmod)
    _failing(monkeypatch, "rmdir", errno.EIO, lambda entry: str(entry).startswith(ASSEMBLY_PREFIX))
    built: list[str] = []

    result = assemble(staging, Budgets.from_registry(), lambda held, b: built.append("x"))
    monkeypatch.undo()

    refusal = _stopped(result, PATH_REFUSED, None, tmp_path)
    assert "the folder was left in place" in refusal.finding.message
    assert refusal.finding.message.endswith("(EPERM).")
    assert refusal.cleanup is not None and refusal.cleanup.code == CLEANUP_FAILED
    assert refusal.cleanup.message.endswith("(EIO).")
    assert os.strerror(errno.EIO) not in refusal.cleanup.model_dump_json()
    assert str(tmp_path) not in refusal.cleanup.model_dump_json()
    assert built == []
    assert len(_assemblies(project)) == 1


# --- a cancellation while the operation's walk lists or inspects a folder -------------------------------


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

    def build(held: Assembly, budgets: Budgets) -> object:
        _write(held, "first", b"written")
        _write(held, "second", b"written")
        _cancel_while_listing(monkeypatch, cancel, at_close=at_close)
        return walk(staging, held.path, budgets)

    result = assemble(staging, Budgets.from_registry(cancel=cancel), build)

    refusal = _stopped(result, CANCELLED, None, tmp_path)
    assert refusal.cleanup is None
    _assert_only_the_assembly_went(project, sibling, outside)


def test_a_cancellation_while_an_entry_is_inspected_stops_the_walk_before_a_later_refusal(
    staging: SafeRoot, project: Path, outside: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The token is checked before each entry is stat'ed: one set while `a` is inspected stops the walk before
    `z`, a link it would refuse, so no other refusal masks the cancellation, and the assembly is removed."""
    sibling = _project_with_a_sibling(project)
    source = project / ".benchhand" / "staging" / "source"
    source.mkdir()
    (source / "a").write_bytes(b"a")
    (source / "z").symlink_to(outside)
    cancel = CancelToken()
    real = Folder.stat
    inspected: list[str] = []

    def stat(self: Folder, name: str) -> os.stat_result | PathRefusal:
        inspected.append(name)
        if name == "a":
            cancel.cancel()
        return real(self, name)

    monkeypatch.setattr(Folder, "stat", stat)

    def build(held: Assembly, budgets: Budgets) -> object:
        _write(held, "first", b"written")
        return walk(staging, "source", budgets)

    result = assemble(staging, Budgets.from_registry(cancel=cancel), build)

    refusal = _stopped(result, CANCELLED, None, tmp_path)
    assert refusal.cleanup is None
    assert inspected == ["a"], "the entry after the cancellation is never stat'ed"
    _assert_only_the_assembly_went(project, sibling, outside)


def test_a_cancellation_while_the_last_entry_is_inspected_is_no_success(
    staging: SafeRoot, project: Path, outside: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A token set while the walk's last entry is stat'ed meets no later per-entry check: the walk checks it once
    more before it returns, so the result is the cancellation, and the assembly is removed."""
    sibling = _project_with_a_sibling(project)
    source = project / ".benchhand" / "staging" / "source"
    source.mkdir()
    (source / "a").write_bytes(b"a")
    (source / "b").write_bytes(b"b")
    cancel = CancelToken()
    real = Folder.stat

    def stat(self: Folder, name: str) -> os.stat_result | PathRefusal:
        found = real(self, name)
        if name == "b":
            cancel.cancel()
        return found

    monkeypatch.setattr(Folder, "stat", stat)

    result = assemble(
        staging,
        Budgets.from_registry(cancel=cancel),
        lambda held, budgets: walk(staging, "source", budgets),
    )

    refusal = _stopped(result, CANCELLED, None, tmp_path)
    assert refusal.cleanup is None
    _assert_only_the_assembly_went(project, sibling, outside)


def test_another_error_is_raised_and_the_assembly_folder_left(staging: SafeRoot, project: Path) -> None:
    def build(held: Assembly, budgets: Budgets) -> str:
        _write(held, "first", b"written")
        raise OSError(errno.EIO, "io")

    with pytest.raises(OSError) as raised:
        assemble(staging, Budgets.from_registry(), build)

    assert raised.value.errno == errno.EIO
    assert (_assembly(project) / "first").exists()


def test_a_finished_assembly_gives_its_result_and_keeps_its_folder(staging: SafeRoot, project: Path) -> None:
    def build(held: Assembly, budgets: Budgets) -> str:
        _write(held, "first", b"written")
        return "published"

    assert assemble(staging, Budgets.from_registry(), build) == "published"
    assert (_assembly(project) / "first").read_bytes() == b"written"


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
