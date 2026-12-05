# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The no-replace rename every publish rests on (spec 003, FR-008, research R2)."""

from __future__ import annotations

import ctypes
import errno
import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from benchhand_core.storage import ancestry, bundles
from benchhand_core.storage.bundles import PUBLISH_UNSUPPORTED, PublishUnsupportedError, rename_noreplace


@pytest.fixture
def folder(tmp_path: Path) -> Iterator[ancestry.Held]:
    held = ancestry.open_folder(tmp_path)
    yield held
    held.close()


def test_a_rename_to_a_free_name_moves_the_file(tmp_path: Path, folder: ancestry.Held) -> None:
    (tmp_path / "assembly").write_bytes(b"bundle\n")

    rename_noreplace(folder, "assembly", folder, "published")

    assert sorted(os.listdir(tmp_path)) == ["published"]
    assert (tmp_path / "published").read_bytes() == b"bundle\n"


@pytest.mark.parametrize("kind", ["file", "empty folder"])
def test_an_existing_target_is_refused_and_left_untouched(
    tmp_path: Path, folder: ancestry.Held, kind: str
) -> None:
    source = tmp_path / "assembly"
    source.mkdir()
    (source / "manifest.json").write_bytes(b"{}\n")
    target = tmp_path / "published"
    if kind == "file":
        target.write_bytes(b"the winner's bytes\n")
    else:
        target.mkdir()  # a plain rename replaces an empty folder

    with pytest.raises(FileExistsError):
        rename_noreplace(folder, "assembly", folder, "published")

    assert (source / "manifest.json").read_bytes() == b"{}\n"
    if kind == "file":
        assert target.read_bytes() == b"the winner's bytes\n"
    else:
        assert os.listdir(target) == []


def test_a_system_without_the_call_is_refused_and_nothing_moves(
    tmp_path: Path, folder: ancestry.Held, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "assembly").write_bytes(b"bundle\n")
    monkeypatch.setattr(bundles, "_load", lambda: None)

    with pytest.raises(PublishUnsupportedError) as caught:
        rename_noreplace(folder, "assembly", folder, "published")

    assert caught.value.code == PUBLISH_UNSUPPORTED
    assert sorted(os.listdir(tmp_path)) == ["assembly"]


@pytest.mark.parametrize("failure", [errno.EINVAL, errno.ENOSYS])
def test_a_file_system_that_refuses_the_flag_is_refused(
    tmp_path: Path, folder: ancestry.Held, monkeypatch: pytest.MonkeyPatch, failure: int
) -> None:
    (tmp_path / "assembly").write_bytes(b"bundle\n")

    def refusing(_src_fd: int, _src: bytes, _dst_fd: int, _dst: bytes) -> int:
        ctypes.set_errno(failure)
        return -1

    monkeypatch.setattr(bundles, "_load", lambda: refusing)

    with pytest.raises(PublishUnsupportedError):
        rename_noreplace(folder, "assembly", folder, "published")
    assert sorted(os.listdir(tmp_path)) == ["assembly"]
