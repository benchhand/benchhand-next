# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""save_document_text: one document's text checked against its contract, then written inside the record root
through a temporary file and a rename, refusing a link at any path part (FR-007, FR-080)."""

from __future__ import annotations

import dataclasses
import errno
import json
import os
import re
import signal
import stat
from collections.abc import Callable, Iterator
from importlib.resources import files
from pathlib import Path
from types import FrameType
from typing import Any

import pytest
import yaml
from benchhand_core.record import documents, store
from benchhand_core.record.errors import RecordError, RecordSchemaError

from .test_record_transaction import proof_of

OUTSIDE_TEXT = b"record_version: 3\nid: outside-the-root\n"
OUTSIDE_MTIME_NS = 1_000_000_000_000_000_000  # set on the outside folder, so any entry made in it shows
FLOW_LOCK = ".benchhand/flow/.lock"  # a save of product.yaml holds the flow write boundary's flock
TXN_LOCK = ".benchhand/record-txn/lock"  # and, after it, the record transaction's lock
GENERATION = (
    ".benchhand/record-txn/generation"  # bumped when its journal is written and again when it settles
)


def product_example() -> dict[str, Any]:
    """The first valid product of the contract's published examples."""
    examples = files("benchhand_contracts") / "examples" / "record" / "product.examples.json"
    [case, *_] = json.loads(examples.read_text(encoding="utf-8"))["cases"]
    return case["valid"][0]


def flow_style_text() -> str:
    """A product.yaml whose mappings are flow style, with comments, and its keys in reverse contract order."""
    product = product_example()
    lines = ["# The record of a small product, written by hand.\n"]
    for key in reversed(list(product)):
        value = yaml.safe_dump(product[key], default_flow_style=True, width=1_000).strip()
        value = value.removesuffix("\n...").strip()
        lines.append(f"{key}: {value}  # {key} as asked\n")
    return "".join(lines)


@pytest.fixture
def root(tmp_path: Path) -> Path:
    project = tmp_path / "project"
    (project / documents.DESIGN).mkdir(parents=True)
    return project


@pytest.fixture
def outside(tmp_path: Path) -> Path:
    folder = tmp_path / "outside"
    folder.mkdir()
    (folder / "product.yaml").write_bytes(OUTSIDE_TEXT)
    os.utime(folder, ns=(OUTSIDE_MTIME_NS, OUTSIDE_MTIME_NS))
    return folder


def untouched(outside: Path) -> bool:
    """The outside folder holds only its file, as written, and no entry was made or removed in it."""
    status = outside.stat()
    return files_under(outside) == {"product.yaml": OUTSIDE_TEXT} and status.st_mtime_ns == OUTSIDE_MTIME_NS


def files_under(folder: Path) -> dict[str, bytes]:
    return {str(path.relative_to(folder)): path.read_bytes() for path in folder.rglob("*") if path.is_file()}


def assert_refused(caught: pytest.ExceptionInfo[RecordError], tmp_path: Path) -> None:
    """One record.path_refused at the document's path, quoting no host path."""
    [finding] = caught.value.findings()
    assert (finding.code, finding.path) == ("record.path_refused", documents.PRODUCT.path)
    assert str(tmp_path) not in finding.message and str(tmp_path) not in str(caught.value)


def assert_refused_and_kept(caught: pytest.ExceptionInfo[RecordError], tmp_path: Path) -> None:
    """A write refused after its journal was written, whose restore is refused the same way: the journal stays and
    refuses writes (FR-081), after a record.path_refused at the document's path, quoting no host path."""
    codes = [(finding.code, finding.path) for finding in caught.value.findings()]
    assert codes == [
        ("record.transaction_unrecoverable", ".benchhand/record-txn/journal"),
        ("record.path_refused", documents.PRODUCT.path),
    ]
    assert str(tmp_path) not in str(caught.value.findings())


def temporary_in(folder: Path) -> bool:
    """Whether a temporary file of the document's write is in `folder`: the store's other writes, its journal and
    its generation, are made under .benchhand/."""
    return any(entry.name.endswith(".tmp") for entry in folder.iterdir())


def test_valid_flow_style_text_is_written_with_its_comments_and_key_order(root: Path) -> None:
    (root / documents.PRODUCT.path).write_text("record_version: 3\n", encoding="utf-8")
    text = flow_style_text()

    store.save_document_text(root, documents.PRODUCT, text)

    assert (root / documents.PRODUCT.path).read_bytes() == text.encode("utf-8")
    assert store.read_document(root, documents.PRODUCT).id == product_example()["id"]
    assert sorted(os.listdir(root / documents.DESIGN)) == ["product.yaml"]  # no temporary file is left


def test_a_missing_folder_is_created_inside_the_root(root: Path) -> None:
    spec = dataclasses.replace(documents.PRODUCT, path="design/nested/product.yaml")

    store.save_document_text(root, spec, flow_style_text())

    assert (root / "design" / "nested" / "product.yaml").read_text(encoding="utf-8") == flow_style_text()


@pytest.fixture(params=[0o077, 0o000], ids=["umask-077", "umask-000"])
def umask(request: pytest.FixtureRequest) -> Iterator[int]:
    previous = os.umask(request.param)
    yield request.param
    os.umask(previous)


@pytest.mark.usefixtures("umask")
@pytest.mark.parametrize("existing", [None, 0o640], ids=["new-file", "replaced-file"])
def test_the_temporary_file_is_private_and_the_file_gets_its_mode_at_the_rename(
    root: Path, monkeypatch: pytest.MonkeyPatch, existing: int | None
) -> None:
    target = root / documents.PRODUCT.path
    if existing is not None:
        target.write_text("record_version: 3\n", encoding="utf-8")
        target.chmod(existing)
    seen: list[int] = []

    def note_temporary_mode() -> None:
        if not temporary_in(root / documents.DESIGN):
            return
        [temporary] = [entry for entry in (root / documents.DESIGN).iterdir() if entry.name.endswith(".tmp")]
        seen.append(temporary.stat().st_mode & 0o777)

    run_after(monkeypatch, "_write_private", note_temporary_mode)

    store.save_document_text(root, documents.PRODUCT, flow_style_text())

    assert seen == [0o600]
    expected = store.NEW_DOCUMENT_MODE if existing is None else existing
    assert target.stat().st_mode & 0o777 == expected


def test_invalid_text_is_refused_with_a_located_finding_before_any_write(root: Path) -> None:
    target = root / documents.PRODUCT.path
    target.write_text(flow_style_text(), encoding="utf-8")
    before = files_under(root)
    text = flow_style_text().replace("units: mm", "units: furlongs")

    with pytest.raises(RecordSchemaError) as caught:
        store.save_document_text(root, documents.PRODUCT, text)

    [finding] = caught.value.findings()
    assert (finding.path, finding.pointer) == (documents.PRODUCT.path, "/units")
    assert "furlongs" not in finding.message
    assert files_under(root) == before


def test_a_target_linked_outside_the_root_is_refused(root: Path, outside: Path, tmp_path: Path) -> None:
    (root / documents.PRODUCT.path).symlink_to(outside / "product.yaml")

    with pytest.raises(RecordError) as caught:
        store.save_document_text(root, documents.PRODUCT, flow_style_text())

    assert_refused(caught, tmp_path)
    assert untouched(outside)
    assert (root / documents.PRODUCT.path).is_symlink()


def test_a_target_under_a_linked_folder_is_refused(tmp_path: Path, outside: Path) -> None:
    root = tmp_path / "project"
    root.mkdir()
    (root / documents.DESIGN).symlink_to(outside, target_is_directory=True)

    with pytest.raises(RecordError) as caught:
        store.save_document_text(root, documents.PRODUCT, flow_style_text())

    assert_refused(caught, tmp_path)
    assert untouched(outside)


@pytest.fixture
def alarm() -> Iterator[None]:
    """Fail a test that blocks for more than five seconds instead of hanging the run."""

    def blocked(_signum: int, _frame: FrameType | None) -> None:
        raise TimeoutError("the save blocked")

    previous = signal.signal(signal.SIGALRM, blocked)
    signal.alarm(5)
    yield
    signal.alarm(0)
    signal.signal(signal.SIGALRM, previous)


@pytest.mark.usefixtures("alarm")
def test_a_target_that_is_a_fifo_is_refused_without_blocking(root: Path, tmp_path: Path) -> None:
    os.mkfifo(root / documents.PRODUCT.path)

    with pytest.raises(RecordError) as caught:
        store.save_document_text(root, documents.PRODUCT, flow_style_text())

    assert_refused(caught, tmp_path)
    assert sorted(os.listdir(root / documents.DESIGN)) == ["product.yaml"]


def test_a_folder_where_the_file_should_be_is_refused(root: Path, tmp_path: Path) -> None:
    (root / documents.PRODUCT.path).mkdir()

    with pytest.raises(RecordError) as caught:
        store.save_document_text(root, documents.PRODUCT, flow_style_text())

    assert_refused(caught, tmp_path)
    assert os.listdir(root / documents.PRODUCT.path) == []


def test_a_file_where_a_folder_should_be_is_refused(tmp_path: Path) -> None:
    root = tmp_path / "project"
    root.mkdir()
    (root / documents.DESIGN).write_bytes(b"not a folder\n")

    with pytest.raises(RecordError) as caught:
        store.save_document_text(root, documents.PRODUCT, flow_style_text())

    assert_refused(caught, tmp_path)
    assert (root / documents.DESIGN).read_bytes() == b"not a folder\n"


@pytest.mark.parametrize(
    "path", ["../product.yaml", "/product.yaml", "design//product.yaml", "design/./product.yaml"]
)
def test_a_path_that_is_not_plain_and_relative_is_refused_before_any_write(
    root: Path, tmp_path: Path, path: str
) -> None:
    spec = dataclasses.replace(documents.PRODUCT, path=path)
    invalid = flow_style_text().replace("units: mm", "units: furlongs")

    with pytest.raises(ValueError, match="no empty, . or .. part") as caught:  # before the text is checked
        store.save_document_text(root, spec, invalid)

    assert str(tmp_path) not in str(caught.value)
    assert not (tmp_path / "product.yaml").exists() and files_under(root) == {}


SECRET = "s3cr3t-answer"


@pytest.mark.parametrize(
    "tail",
    [f"{SECRET}: 1\n{SECRET}: 2\n", f"? [{SECRET}]\n: 1\n", f"notes: [{SECRET}\n"],
    ids=["key-given-twice", "key-not-text", "not-yaml"],
)
def test_text_that_is_not_strict_yaml_is_refused_without_quoting_it(root: Path, tail: str) -> None:
    with pytest.raises(RecordError) as caught:
        store.save_document_text(root, documents.PRODUCT, flow_style_text() + tail)

    [finding] = caught.value.findings()
    assert finding.path == documents.PRODUCT.path
    assert re.search(r"line \d+: .*, at column \d+$", finding.message)
    assert SECRET not in finding.message and SECRET not in str(caught.value)
    assert files_under(root) == {}


def run_after(monkeypatch: pytest.MonkeyPatch, name: str, action: Callable[[], None]) -> None:
    """Run `action` each time the store's private step `name` returns."""
    step = getattr(store, name)

    def stepped_then_acted(*args: Any) -> Any:
        result = step(*args)
        action()
        return result

    monkeypatch.setattr(store, name, stepped_then_acted)


def swap_while_writing(monkeypatch: pytest.MonkeyPatch, root: Path, swap: Callable[[], None]) -> None:
    """Run `swap` once, after the document's temporary file is written and before it is renamed into place."""
    swapped: list[bool] = []

    def swap_once() -> None:
        if not swapped and temporary_in(root / documents.DESIGN):
            swapped.append(True)
            swap()

    run_after(monkeypatch, "_write_private", swap_once)


def test_a_folder_moved_out_of_the_root_before_the_temporary_file_is_made_is_refused_and_left_alone(
    root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    design = root / documents.DESIGN
    (design / "product.yaml").write_bytes(b"record_version: 3\n")
    moved = tmp_path / "elsewhere"
    moved.mkdir()

    def move_out() -> None:
        design.rename(moved / "design")
        os.utime(moved / "design", ns=(OUTSIDE_MTIME_NS, OUTSIDE_MTIME_NS))

    enter = store._enter_folder
    moved_out: list[bool] = []

    def entered_then_moved_out(parent: int, name: str, path: str, shown: str) -> int:
        fd = enter(parent, name, path, shown)
        if path == documents.PRODUCT.path and not moved_out:  # not the walks to the locks, nor the restore
            moved_out.append(True)
            move_out()
        return fd

    monkeypatch.setattr(store, "_enter_folder", entered_then_moved_out)

    with pytest.raises(RecordError) as caught:
        store.save_document_text(root, documents.PRODUCT, flow_style_text())

    assert_refused(caught, tmp_path)
    assert files_under(moved / "design") == {"product.yaml": b"record_version: 3\n"}
    assert (moved / "design").stat().st_mtime_ns == OUTSIDE_MTIME_NS  # no temporary file was made there
    # the roll-back puts the earlier bytes back where the journal found them, inside the root
    assert files_under(root / "design") == {"product.yaml": b"record_version: 3\n"}


def test_a_folder_swapped_for_a_link_while_writing_is_refused_and_nothing_outside_changes(
    root: Path, outside: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    design = root / documents.DESIGN
    (design / "product.yaml").write_bytes(b"record_version: 3\n")

    def swap() -> None:
        design.rename(root / "moved")
        design.symlink_to(outside, target_is_directory=True)

    swap_while_writing(monkeypatch, root, swap)

    with pytest.raises(RecordError) as caught:
        store.save_document_text(root, documents.PRODUCT, flow_style_text())

    assert_refused_and_kept(caught, tmp_path)
    assert untouched(outside)
    assert files_under(root / "moved") == {"product.yaml": b"record_version: 3\n"}  # the temporary is removed


def test_a_target_swapped_for_a_link_while_writing_is_refused_and_the_file_outside_is_unchanged(
    root: Path, outside: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = root / documents.PRODUCT.path
    target.write_bytes(b"record_version: 3\n")

    def swap() -> None:
        target.unlink()
        target.symlink_to(outside / "product.yaml")

    swap_while_writing(monkeypatch, root, swap)

    with pytest.raises(RecordError) as caught:
        store.save_document_text(root, documents.PRODUCT, flow_style_text())

    assert_refused_and_kept(caught, tmp_path)
    assert untouched(outside)
    assert sorted(os.listdir(root / documents.DESIGN)) == ["product.yaml"] and target.is_symlink()


def test_a_project_folder_that_cannot_be_opened_names_no_host_path(tmp_path: Path) -> None:
    with pytest.raises(RecordError) as caught:
        store.save_document_text(tmp_path / "absent", documents.PRODUCT, flow_style_text())

    [finding] = caught.value.findings()
    assert (finding.path, finding.message) == (  # a text save refuses a missing project folder up front
        documents.DESIGN,
        "cannot be written: the project folder is missing, and a text save doesn't make it",
    )
    assert str(tmp_path) not in finding.message and str(tmp_path) not in str(caught.value)
    assert not (tmp_path / "absent").exists()


@pytest.mark.skipif(os.geteuid() == 0, reason="root writes into a read-only folder")
def test_a_refused_write_names_the_errno_and_not_the_system_text(root: Path) -> None:
    design = root / documents.DESIGN
    design.chmod(0o500)
    try:
        with pytest.raises(RecordError) as caught:
            store.save_document_text(root, documents.PRODUCT, flow_style_text())
    finally:
        design.chmod(0o700)

    [finding] = caught.value.findings()
    assert (finding.code, finding.message) == (
        "record.error",
        "cannot be written: the system refused it (EACCES)",
    )
    assert os.strerror(errno.EACCES) not in str(caught.value)


def test_a_failure_with_no_errno_gives_a_fixed_message(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    create = store._create_temporary

    def refused(folder: int, name: str) -> Any:
        if name != "product.yaml":  # the generation's write, before and after
            return create(folder, name)
        raise OSError(f"the disk at {root} said no")

    monkeypatch.setattr(store, "_create_temporary", refused)

    with pytest.raises(RecordError) as caught:
        store.save_document_text(root, documents.PRODUCT, flow_style_text())

    [finding] = caught.value.findings()
    assert (finding.code, finding.message) == ("record.error", "cannot be written")
    assert "said no" not in str(caught.value)


def test_a_temporary_name_already_taken_is_refused_and_left_alone(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(store.secrets, "token_hex", lambda _size: "0" * 16)
    taken = root / documents.DESIGN / f".product.yaml.{'0' * 16}.tmp"
    taken.write_bytes(b"another writer's bytes\n")

    with pytest.raises(RecordError) as caught:
        store.save_document_text(root, documents.PRODUCT, flow_style_text())

    [finding] = caught.value.findings()
    assert finding.message == "cannot be written: the system refused it (EEXIST)"
    assert files_under(root) == {
        f"design/{taken.name}": b"another writer's bytes\n",
        FLOW_LOCK: b"",
        TXN_LOCK: b"",
        GENERATION: b"2\n",  # the journal was written, then rolled back
    } | proof_of(root)  # the proof of the folder's chain, written before the transaction


def fail_fsync(monkeypatch: pytest.MonkeyPatch, root: Path, of_folder: bool) -> None:
    """Make `os.fsync` fail once with EIO, quoting a host path, for the document's folder, or for the document's
    temporary file. The store's own writes under .benchhand/ flush as before."""
    sync = os.fsync
    design = root / documents.DESIGN
    failed: list[bool] = []

    def failing(fd: int) -> None:
        status = os.fstat(fd)
        folder = (status.st_dev, status.st_ino) == (design.stat().st_dev, design.stat().st_ino)
        document = stat.S_ISREG(status.st_mode) and temporary_in(design)
        if not failed and (folder if of_folder else document):
            failed.append(True)
            raise OSError(errno.EIO, "the disk at /Users/someone failed")
        sync(fd)

    monkeypatch.setattr(os, "fsync", failing)


def test_a_file_that_cannot_be_flushed_is_not_renamed_into_place(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = root / documents.PRODUCT.path
    target.write_bytes(b"record_version: 3\n")
    fail_fsync(monkeypatch, root, of_folder=False)

    with pytest.raises(RecordError) as caught:
        store.save_document_text(root, documents.PRODUCT, flow_style_text())

    assert caught.value.message == "cannot be written: the system refused it (EIO)"
    assert files_under(root) == {
        documents.PRODUCT.path: b"record_version: 3\n",
        FLOW_LOCK: b"",
        TXN_LOCK: b"",
        GENERATION: b"2\n",
    } | proof_of(root)  # the temporary is removed; the proof of the folder's chain stays


def test_a_folder_that_cannot_be_flushed_after_the_rename_is_reported_and_rolled_back(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fail_fsync(monkeypatch, root, of_folder=True)

    with pytest.raises(RecordError) as caught:
        store.save_document_text(root, documents.PRODUCT, flow_style_text())

    assert caught.value.message == "cannot be written: the system refused it (EIO)"
    assert "/Users/someone" not in str(caught.value)
    assert sorted(os.listdir(root / documents.DESIGN)) == []  # the file it created is removed (FR-006)


def test_a_folder_moved_out_of_the_root_is_refused_before_the_file_in_it_is_read(
    root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    design = root / documents.DESIGN
    (design / "product.yaml").write_bytes(b"record_version: 3\n")
    moved = tmp_path / "elsewhere"
    moved.mkdir()
    reads: list[str] = []
    read_bounded = store.bounded_read

    def spy(stream: Any, path: str, limit: Any) -> bytes:
        if path == documents.PRODUCT.path:  # not the transaction's own state under .benchhand/
            reads.append(path)
        return read_bounded(stream, path, limit)

    monkeypatch.setattr(store, "bounded_read", spy)

    def move_out() -> None:
        design.rename(moved / "design")

    opened = store._open_folder

    def opened_then_moved_out(parent: int, name: str, path: str, shown: str) -> int | None:
        fd = opened(parent, name, path, shown)
        if path == documents.PRODUCT.path and design.is_dir():  # the first walk to the file, its bounds check
            move_out()
        return fd

    monkeypatch.setattr(store, "_open_folder", opened_then_moved_out)

    with pytest.raises(RecordError) as caught:
        store.save_document_text(root, documents.PRODUCT, flow_style_text())

    assert_refused(caught, tmp_path)
    assert reads == []  # nothing outside the root was read
