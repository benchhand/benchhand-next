# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The audit's byte budget and rotation (spec 011, FR-047, FR-071; research R9, R21; analyze S8; SC-011), through
the real chain and on real files, with small budgets and an injected UTC day: a long run stays under the budget
and rotates at the size and the day, the oldest files go first, and a budget that can't be met costs the entry,
never the tool's outcome."""

from __future__ import annotations

import multiprocessing
from datetime import UTC, datetime, tzinfo
from pathlib import Path
from typing import Any, ClassVar, Self

import pytest
from benchhand_contracts.models.tool.audit_schema import AuditSettings
from benchhand_core.middleware import ChainSlots, findings
from benchhand_core.middleware import audit as audit_module
from benchhand_core.middleware.audit import AUDIT_PATH, AuditStep

from .conftest import encoded
from .test_audit_step import bound, chain_of, context, entries_in

DAY = "2026-11-29"
NEXT_DAY = "2026-11-30"


class _Day(datetime):
    """The audit step's clock: the UTC time a test sets, so a test moves the day without sleeping."""

    current: ClassVar[datetime] = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)

    @classmethod
    def now(cls, tz: tzinfo | None = None) -> Self:
        moment = cls.current
        return cls(*moment.timetuple()[:6], moment.microsecond, tzinfo=tz or UTC)


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> type[_Day]:
    monkeypatch.setattr(_Day, "current", datetime(2026, 11, 29, 12, 0, tzinfo=UTC))
    monkeypatch.setattr(audit_module, "datetime", _Day)
    return _Day


@pytest.fixture
def project(tmp_path: Path) -> Path:
    folder = tmp_path / "project"
    folder.mkdir()
    return folder


@pytest.fixture
def line_bytes(tmp_path: Path, clock: type[_Day]) -> int:
    """The size of one entry of ``example.read``, written to a folder of its own."""
    elsewhere = tmp_path / "measure"
    elsewhere.mkdir()
    chain_of(bound("example.read")).call("example.read", encoded({}), context(elsewhere))
    (written,) = (elsewhere / AUDIT_PATH).iterdir()
    return written.stat().st_size


def _chain(budget: int, rotate: int) -> Any:
    settings = AuditSettings(budget_bytes=budget, rotate_bytes=rotate)
    return chain_of(bound("example.read"), slots=ChainSlots(audit=settings))


def _sizes(folder: Path) -> dict[str, int]:
    return {path.name: path.stat().st_size for path in sorted(folder.iterdir())}


def test_a_long_run_stays_under_the_budget_and_rotates_at_the_size(
    project: Path, line_bytes: int, clock: type[_Day]
) -> None:
    # Room for two lines a file, with slack for an entry a digit longer, and three files in the budget.
    rotate = 2 * line_bytes + line_bytes // 2
    budget = 3 * rotate
    chain = _chain(budget, rotate)
    folder = project / AUDIT_PATH

    for _ in range(40):
        result = chain.call("example.read", encoded({}), context(project))
        assert result.findings == []
        assert sum(_sizes(folder).values()) <= budget

    sizes = _sizes(folder)
    assert all(size <= rotate for size in sizes.values())
    # 40 entries at two a file make parts 0 to 19; the budget keeps the newest three, the last one being written.
    assert list(sizes) == [f"{DAY}.17.jsonl", f"{DAY}.18.jsonl", f"{DAY}.19.jsonl"]
    assert len(entries_in(folder)) == 6


def test_the_audit_rotates_at_the_utc_day_change(project: Path, line_bytes: int, clock: type[_Day]) -> None:
    rotate = 2 * line_bytes + line_bytes // 2
    chain = _chain(budget=100 * line_bytes, rotate=rotate)
    folder = project / AUDIT_PATH

    clock.current = datetime(2026, 11, 29, 23, 59, 59, 999_000, tzinfo=UTC)
    for _ in range(3):  # the day's file, then one entry in its part 1, which has room for another
        chain.call("example.read", encoded({}), context(project))
    clock.current = datetime(2026, 11, 30, 0, 0, 0, 1_000, tzinfo=UTC)
    chain.call("example.read", encoded({}), context(project))

    assert {name: round(size / line_bytes) for name, size in _sizes(folder).items()} == {
        f"{DAY}.jsonl": 2,
        f"{DAY}.1.jsonl": 1,
        f"{NEXT_DAY}.jsonl": 1,
    }


def test_the_day_change_is_a_rotation_that_removes_the_oldest_files(
    project: Path, line_bytes: int, clock: type[_Day]
) -> None:
    rotate = 2 * line_bytes + line_bytes // 2
    chain = _chain(budget=2 * rotate, rotate=rotate)
    folder = project / AUDIT_PATH

    for _ in range(3):  # the day's file, then its part 1
        chain.call("example.read", encoded({}), context(project))
    clock.current = datetime(2026, 11, 30, 0, 0, 1, tzinfo=UTC)
    result = chain.call("example.read", encoded({}), context(project))

    assert result.findings == []
    assert list(_sizes(folder)) == [f"{DAY}.1.jsonl", f"{NEXT_DAY}.jsonl"]


def test_the_oldest_files_by_day_and_part_go_first_at_chain_start(
    project: Path, line_bytes: int, clock: type[_Day]
) -> None:
    folder = project / AUDIT_PATH
    folder.mkdir(parents=True)
    names = [
        "2026-11-01.jsonl",
        "2026-11-02.jsonl",
        "2026-11-02.2.jsonl",
        "2026-11-02.10.jsonl",
        "2026-11-03.jsonl",
    ]
    for name in names:
        (folder / name).write_bytes(b"{}" + b" " * 97 + b"\n")  # 100 bytes
    (folder / "notes.txt").write_bytes(b"x" * 10_000)  # not an audit file: neither counted nor removed
    # The others must leave the day's new file its rotation size: at most 300 bytes, three of the five.
    rotate = line_bytes + 50
    chain = _chain(budget=rotate + 300, rotate=rotate)

    result = chain.call("example.read", encoded({}), context(project))

    assert result.findings == []
    assert sorted(_sizes(folder)) == sorted(
        ["2026-11-02.2.jsonl", "2026-11-02.10.jsonl", "2026-11-03.jsonl", f"{DAY}.jsonl", "notes.txt"]
    )


def _outcome(result: Any) -> tuple[Any, ...]:
    """A tool's outcome without the audit's warning: its status, payload and the other findings."""
    kept = [finding.code for finding in result.findings if finding.code != findings.AUDIT_NOT_WRITTEN]
    return result.status, result.payload, kept


def test_a_budget_smaller_than_an_entry_stops_writing_and_keeps_every_outcome(
    project: Path, clock: type[_Day], tmp_path: Path
) -> None:
    starved = _chain(budget=16, rotate=16)
    reference = chain_of(bound("example.read"))
    calls = [("example.read", {}), ("example.read", {"value": 1}), ("unknown.tool", {})]

    results = [starved.call(name, encoded(arguments), context(project)) for name, arguments in calls]
    expected = [reference.call(name, encoded(arguments), context(tmp_path)) for name, arguments in calls]

    assert [_outcome(result) for result in results] == [_outcome(result) for result in expected]
    assert [result.status.value for result in results] == ["ok", "error", "error"]
    for result in results:
        assert [finding.code for finding in result.findings][-1] == findings.AUDIT_NOT_WRITTEN
        assert result.findings[-1].message == (
            "This call's audit entry was not written: the audit folder can't be held under its byte budget."
        )
    assert list((project / AUDIT_PATH).iterdir()) == []


def test_an_old_file_that_cant_be_removed_stops_writing_and_is_kept(
    project: Path, line_bytes: int, clock: type[_Day], monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = project / AUDIT_PATH
    folder.mkdir(parents=True)
    old = folder / "2026-11-01.jsonl"
    old.write_bytes(b"{}" + b" " * (2 * line_bytes) + b"\n")
    chain = _chain(budget=3 * line_bytes, rotate=line_bytes + line_bytes // 2)

    def refuse(*args: Any, **kwargs: Any) -> None:
        raise PermissionError(1, "refused")

    monkeypatch.setattr(audit_module.os, "unlink", refuse)
    refused = chain.call("example.read", encoded({}), context(project))
    monkeypatch.undo()
    monkeypatch.setattr(audit_module, "datetime", _Day)
    written = chain.call("example.read", encoded({}), context(project))

    assert refused.status.value == "ok"
    assert [finding.code for finding in refused.findings] == [findings.AUDIT_NOT_WRITTEN]
    assert "byte budget" in refused.findings[0].message
    assert "/" not in refused.findings[0].message
    # The next append removes the old file to meet the budget, and writes.
    assert written.findings == []
    assert list(_sizes(folder)) == [f"{DAY}.jsonl"]


def test_the_rotation_size_is_held_to_the_budget(project: Path, line_bytes: int, clock: type[_Day]) -> None:
    budget = 2 * line_bytes + line_bytes // 2
    chain = _chain(budget=budget, rotate=100 * line_bytes)

    results = [chain.call("example.read", encoded({}), context(project)) for _ in range(5)]

    assert all(result.findings == [] for result in results)
    sizes = _sizes(project / AUDIT_PATH)
    assert sum(sizes.values()) <= budget
    assert list(sizes) == [f"{DAY}.2.jsonl"]


def test_the_limit_defaults_and_ceilings_are_those_of_the_registry_entries() -> None:
    mib = 1024 * 1024
    assert (audit_module.BUDGET_BYTES, audit_module.BUDGET_BYTES_CEILING) == (64 * mib, 1024 * mib)
    assert (audit_module.ROTATE_BYTES, audit_module.ROTATE_BYTES_CEILING) == (8 * mib, 128 * mib)
    assert ChainSlots().audit == AuditSettings(budget_bytes=64 * mib, rotate_bytes=8 * mib)
    held = AuditStep(AuditSettings(budget_bytes=2**40, rotate_bytes=2**40))
    assert (held._budget_bytes, held._rotate_bytes) == (1024 * mib, 128 * mib)


def _append_calls(project: str, count: int, budget: int, rotate: int, start: Any) -> None:
    """One process's appends on the pinned day, begun when ``start`` is set; each must be written."""
    audit_module.datetime = _Day
    start.wait()
    settings = AuditSettings(budget_bytes=budget, rotate_bytes=rotate, lock_wait_ms=16_000)
    chain = chain_of(bound("example.read"), slots=ChainSlots(audit=settings))
    for _ in range(count):
        result = chain.call("example.read", encoded({}), context(Path(project)))
        assert result.findings == [], [finding.message for finding in result.findings]


def test_two_processes_appending_under_one_budget_stay_under_it_with_whole_lines(
    project: Path, line_bytes: int, clock: type[_Day]
) -> None:
    rotate = 3 * line_bytes + line_bytes // 2
    budget = 3 * rotate
    spawn = multiprocessing.get_context("spawn")
    start = spawn.Event()
    workers = [
        spawn.Process(target=_append_calls, args=(str(project), 30, budget, rotate, start)) for _ in range(2)
    ]
    for worker in workers:
        worker.start()
    start.set()
    for worker in workers:
        worker.join(120)
        assert worker.exitcode == 0

    folder = project / AUDIT_PATH
    sizes = _sizes(folder)
    assert sum(sizes.values()) <= budget
    assert all(size <= rotate for size in sizes.values())
    # Every line left is a whole entry: no file was removed or rotated while the other process wrote to it.
    assert len(entries_in(folder)) >= 6
    assert f"{DAY}.jsonl" not in sizes
