# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Atomic writes and durable folder creation (spec 003, FR-064; ADR-0026 decision 2): a crash or a full disk before
the rename leaves the old bytes and no temporary file, and every folder made is synced into its parent."""

from __future__ import annotations

import errno
import os
from pathlib import Path

import pytest
from benchhand_core.storage import atomic


def _synced(monkeypatch: pytest.MonkeyPatch) -> list[tuple[int, int]]:
    """The (device, inode) of every file or folder `atomic` syncs from now on, in order."""
    synced: list[tuple[int, int]] = []
    real = atomic._sync

    def sync(fd: int) -> None:
        status = os.fstat(fd)
        synced.append((status.st_dev, status.st_ino))
        real(fd)

    monkeypatch.setattr(atomic, "_sync", sync)
    return synced


def _identity(path: Path) -> tuple[int, int]:
    status = path.stat()
    return status.st_dev, status.st_ino


def _failing_write(monkeypatch: pytest.MonkeyPatch, failure: BaseException) -> None:
    """Make the next write land half its bytes in the temporary file, then fail with `failure`."""
    real = atomic._write_all

    def half_then_fail(fd: int, data: bytes) -> None:
        real(fd, data[: len(data) // 2])
        raise failure

    monkeypatch.setattr(atomic, "_write_all", half_then_fail)


def test_a_write_replaces_the_file_whole_and_keeps_its_mode(tmp_path: Path) -> None:
    target = tmp_path / "product.yaml"
    target.write_bytes(b"old\n")
    target.chmod(0o640)

    atomic.write_atomic(target, b"new\n")

    assert target.read_bytes() == b"new\n"
    assert target.stat().st_mode & 0o777 == 0o640
    assert sorted(os.listdir(tmp_path)) == ["product.yaml"]


def test_a_crash_before_the_rename_keeps_the_old_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The write dies with half the new bytes in the temporary file: the target still holds every old byte."""
    target = tmp_path / "product.yaml"
    target.write_bytes(b"old bytes that must survive\n")
    _failing_write(monkeypatch, KeyboardInterrupt())

    with pytest.raises(KeyboardInterrupt):
        atomic.write_atomic(target, b"new bytes that never land whole\n" * 64)

    assert target.read_bytes() == b"old bytes that must survive\n"


@pytest.mark.parametrize("existing", [True, False], ids=["replace", "create"])
def test_a_full_disk_publishes_nothing_and_removes_the_temporary_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, existing: bool
) -> None:
    target = tmp_path / "build.json"
    if existing:
        target.write_bytes(b"{}\n")
    _failing_write(monkeypatch, OSError(errno.ENOSPC, "No space left on device"))

    with pytest.raises(OSError) as caught:
        atomic.write_atomic(target, b'{"big": true}\n' * 1024)

    assert caught.value.errno == errno.ENOSPC
    assert sorted(os.listdir(tmp_path)) == (["build.json"] if existing else [])
    assert not existing or target.read_bytes() == b"{}\n"


def test_a_write_syncs_the_file_before_the_rename_and_the_folder_after(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "manifest.json"
    target.write_bytes(b"old\n")
    synced = _synced(monkeypatch)
    renamed: list[tuple[int, int]] = []
    real_replace = os.replace

    def replace(source: Path, destination: Path) -> None:
        renamed.append(_identity(Path(source)))
        real_replace(source, destination)

    monkeypatch.setattr(atomic.os, "replace", replace)

    atomic.write_atomic(target, b"new\n")

    assert synced == [renamed[0], _identity(tmp_path)]  # the temporary file, then the folder
    assert _identity(target) == renamed[0]


def test_make_dirs_syncs_the_parent_of_each_folder_it_creates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Three missing levels below an existing folder: each is created top down, and its parent is synced before
    the next level goes into it, so no crash keeps a deeper folder and loses the entry of one above it."""
    synced = _synced(monkeypatch)
    made = tmp_path / "staging" / "job-1" / "results"

    atomic.make_dirs(made)

    assert made.is_dir()
    assert synced == [
        _identity(tmp_path),
        _identity(tmp_path / "staging"),
        _identity(tmp_path / "staging" / "job-1"),
    ]


def test_make_dirs_syncs_nothing_when_the_folder_exists(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    synced = _synced(monkeypatch)

    atomic.make_dirs(tmp_path)

    assert synced == []
