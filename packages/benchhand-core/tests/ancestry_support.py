# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Test seams for another local user and for the walk budgets (spec 003, FR-063, FR-064; PR #207 round 5).

pace runs as one user without sudo, so an owner other than this user is the `os.fstat` owner double at the
boundary that tests/storage/test_ancestry.py uses; a mode that opens a folder to group or others is made for real.
The listing counter is the work counter of a bounded walk: how many entries each `os.scandir` of one folder gave,
never a timing."""

from __future__ import annotations

import dataclasses
import os
from collections.abc import Iterator
from pathlib import Path
from types import TracebackType
from typing import Any

import pytest
from benchhand_core.storage import ancestry
from benchhand_core.storage.bounds import Budgets


def foreign(monkeypatch: pytest.MonkeyPatch, entry: Path, uid: int | None = None) -> None:
    """`fstat` of the held `entry`, a folder or a file, shows it owned by `uid` (another user by default)."""
    owner = os.geteuid() + 1 if uid is None else uid
    real = os.fstat
    identity = (entry.stat().st_dev, entry.stat().st_ino)

    def fstat(fd: int) -> os.stat_result:
        found = real(fd)
        if (found.st_dev, found.st_ino) != identity:
            return found
        fields = list(found)
        fields[4] = owner
        return os.stat_result(fields)

    monkeypatch.setattr(ancestry.os, "fstat", fstat)


def lower_budgets(monkeypatch: pytest.MonkeyPatch, **values: int) -> None:
    """Every `Budgets.from_registry` from now on gives the registry's budgets with `values` lowered."""
    real = Budgets.from_registry

    def from_registry(*args: Any, **kwargs: Any) -> Budgets:
        return dataclasses.replace(real(*args, **kwargs), **values)

    monkeypatch.setattr(Budgets, "from_registry", from_registry)


class _Counted:
    def __init__(self, listing: Any, counts: list[int]) -> None:
        self.listing, self.counts, self.slot = listing, counts, len(counts)
        counts.append(0)

    def __enter__(self) -> _Counted:
        return self

    def __exit__(
        self, kind: type[BaseException] | None, value: BaseException | None, traceback: TracebackType | None
    ) -> None:
        self.listing.__exit__(kind, value, traceback)

    def __iter__(self) -> Iterator[os.DirEntry[str]]:
        for entry in self.listing:
            self.counts[self.slot] += 1
            yield entry


def count_listings(monkeypatch: pytest.MonkeyPatch, folder: Path) -> list[int]:
    """The work counter: one count per `os.scandir` of `folder`'s handle, of the entries that listing gave."""
    identity = (folder.stat().st_dev, folder.stat().st_ino)
    real = os.scandir
    counts: list[int] = []

    def scandir(path: Any = ".") -> Any:
        listing = real(path)
        if isinstance(path, int):
            found = os.fstat(path)
            if (found.st_dev, found.st_ino) == identity:
                return _Counted(listing, counts)
        return listing

    monkeypatch.setattr(os, "scandir", scandir)
    return counts
