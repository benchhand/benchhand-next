# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Storage test helpers: the one test minter of a `Name` and a `Count` (bhn-gqey.11, FO3, C5), and `logged`, the
public-bytes seam: a log line read back from the file `create_log(...).write(...)` made in a tmp project, with
`HOME` set to a tmp folder."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from benchhand_core.storage import ProjectLayout
from benchhand_core.storage.logs import StorageLog, create_log
from benchhand_core.storage.paths import ProjectAnchor
from benchhand_core.storage.privacy import (
    _COUNT_MINT,
    _NAME_MINT,
    Count,
    Digest,
    LogMessage,
    Name,
    _shown,
    _Spec,
)


def minted_name(*parts: str | Digest) -> Name:
    """A `Name` of exactly `parts`, as the walk would mint it; the tests' one route to a name."""
    return Name(_NAME_MINT, tuple(parts))


def name_of(text: str) -> Name:
    """`text`'s `/`-separated parts as a minted name."""
    return minted_name(*text.split("/"))


def minted_count(value: int) -> Count:
    """A `Count` as a storage counter would mint it."""
    return Count(_COUNT_MINT, value)


type Logged = Callable[..., bytes]


@pytest.fixture
def logged_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The tmp folder `HOME` names for `logged`."""
    folder = tmp_path / "logged-home"
    folder.mkdir()
    monkeypatch.setenv("HOME", str(folder))
    return folder


@pytest.fixture
def logged(tmp_path: Path, logged_home: Path) -> Iterator[Logged]:
    """`logged(message, **fields)`: the bytes one `write` puts in a new log file. A `LogMessage` goes through
    `StorageLog.write`; a test-built `_Spec` through the same render, since no member takes its keys."""
    project = tmp_path / "logged-project"
    (project / ".git").mkdir(parents=True)
    count = iter(range(1_000_000))
    with ProjectAnchor.open(ProjectLayout(project)) as anchor:

        def write(message: LogMessage | _Spec, /, **fields: object) -> bytes:
            path = f"line-{next(count)}.log"
            log = create_log(anchor, path)
            assert isinstance(log, StorageLog), log
            with log:
                if isinstance(message, LogMessage):
                    log.write(message, **fields)  # type: ignore[arg-type]
                else:
                    log._line(_shown(message, fields))
            return (project / ".benchhand" / "logs" / path).read_bytes()

        yield write
