# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Every entry point that takes limits passes the store's one limit gate (spec 009, FR-073; spec 005, FR-041,
FR-081; PR #210 review r4b, lead ruling: no public entry point takes raw limits).

A project's ``benchhand.toml`` sets a limit the store reads to a value that can't be applied. A caller that gives
the registry defaults, a plain ``JournalLimits`` no settings file gave, or no limits at all, to a record
transaction, to the settle of a record journal or to the flow write boundary, is refused with the loader's or
the resolver's own finding, quoting no value and no host path, and the targets, the journal and the project
folder are left exactly as they were. Every test runs on a copy of the migrated lamp-arm record in tmp_path."""

from __future__ import annotations

import contextlib
import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from benchhand_core.flow.boundary import WriteBoundary
from benchhand_core.flow.decisions import RecordStoreDecisionWriter
from benchhand_core.record import store
from benchhand_core.record.errors import RecordError

from .test_record_settings_refusal import (
    BAD_BOM_ROW_BOUNDS,
    LOWERED,
    _assert_refused,
    _bad_file,
    _limit_findings,
    _whole,
)
from .test_record_transaction import PRODUCT, changed_pair, interrupted

# A bad value of each kind of limit the store reads: a work bound of the wrong type, and a journal bound below its
# minimum. Each text and the code its loader or resolver gives.
BAD_STORE_VALUES = {
    "bom-rows-quoted": BAD_BOM_ROW_BOUNDS["quoted"],
    "journal-entries-below-minimum": (
        f"[record]\nmax_journal_entries = -{LOWERED}\n",
        "settings.limit_out_of_range",
    ),
}
GIVEN = ["explicit-defaults", "none"]
JOURNAL = ["interrupted", "absent"]
FLOW_LOCK = ".benchhand/flow/.lock"


def _project(lamp_arm: Path, tmp_path: Path, case: tuple[str, str], journal: str) -> str:
    """Leave a killed writer's journal when `journal` says so, then set the project's file to the bad value of
    `case`, and give its code."""
    if journal == "interrupted":
        interrupted(lamp_arm, changed_pair(lamp_arm), PRODUCT)
        assert (lamp_arm / store.TXN_JOURNAL).is_dir()
    text, code = case
    paths = _bad_file(tmp_path, lamp_arm, "project", text)
    assert code in _limit_findings(paths), "the case's value is a bad one"
    return code


def _limits(given: str) -> store.JournalLimits | None:
    """The limits a caller gives, built before the refusal is awaited so only the entry point itself can pass."""
    return store.JournalLimits.default() if given == "explicit-defaults" else None


@contextlib.contextmanager
def _folder(root: Path) -> Iterator[int]:
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
    try:
        yield fd
    finally:
        os.close(fd)


@pytest.mark.parametrize("given", GIVEN)
@pytest.mark.parametrize("case", BAD_STORE_VALUES.values(), ids=BAD_STORE_VALUES.keys())
def test_a_record_transaction_under_a_bad_project_value_is_refused_whatever_limits_it_is_given(
    lamp_arm: Path, tmp_path: Path, case: tuple[str, str], given: str
) -> None:
    """`RecordTransaction` runs the store's limit gate as it is made: given the registry defaults or no limits, a
    transaction that would replace the product document is refused with the project file's finding, and the
    product document, the transaction state and the project folder are left as they were."""
    code = _project(lamp_arm, tmp_path, case, "absent")
    text = changed_pair(lamp_arm, "r4b")[PRODUCT]
    limits = _limits(given)
    before = _whole(lamp_arm)

    with pytest.raises(RecordError) as refused:  # noqa: PT012 -- the transaction's whole use is the call
        with store.RecordTransaction(lamp_arm, targets=[PRODUCT], limits=limits) as transaction:
            transaction.write(PRODUCT, text)
    _assert_refused(refused, code, tmp_path)
    assert _whole(lamp_arm) == before


@pytest.mark.parametrize("journal", JOURNAL)
@pytest.mark.parametrize("given", GIVEN)
@pytest.mark.parametrize("case", BAD_STORE_VALUES.values(), ids=BAD_STORE_VALUES.keys())
def test_settling_a_record_journal_under_a_bad_project_value_is_refused_whatever_limits_it_is_given(
    lamp_arm: Path, tmp_path: Path, case: tuple[str, str], given: str, journal: str
) -> None:
    """`settle_journal`, the flow write boundary's settle, runs the store's limit gate before it takes the lock,
    whether or not a journal is there: given the registry defaults or no limits, it is refused with the project
    file's finding, and a killed writer's journal stays for the next writer, with every file as it was."""
    code = _project(lamp_arm, tmp_path, case, journal)
    limits = _limits(given)
    before = _whole(lamp_arm)

    with _folder(lamp_arm) as fd, pytest.raises(RecordError) as refused:
        store.settle_journal(fd, lamp_arm, limits)
    _assert_refused(refused, code, tmp_path)
    assert _whole(lamp_arm) == before


@pytest.mark.parametrize("journal", JOURNAL)
@pytest.mark.parametrize("given", GIVEN)
@pytest.mark.parametrize("entry", ["write", "recover"])
def test_the_flow_write_boundary_under_a_bad_project_value_is_refused_whatever_journal_limits_it_holds(
    lamp_arm: Path, tmp_path: Path, entry: str, given: str, journal: str
) -> None:
    """`WriteBoundary.write` and `WriteBoundary.recover` reach the store through `settle_journal`, so the
    boundary's `journal_limits`, the registry defaults or none, never stand in for the project's check: each is
    refused with the project file's finding before it reads or publishes anything. The boundary holds the flow lock
    before its settle, so the empty lock file, created when missing and never removed (spec 003, FR-070), is the
    one entry it may add; every other file and folder is as it was."""
    code = _project(lamp_arm, tmp_path, BAD_BOM_ROW_BOUNDS["quoted"], journal)
    boundary = WriteBoundary(lamp_arm, RecordStoreDecisionWriter(), journal_limits=_limits(given))
    before = _whole(lamp_arm)

    with pytest.raises(RecordError) as refused:  # noqa: PT012 -- the session's whole use is the call
        if entry == "write":
            with boundary.write([PRODUCT]):
                pass
        else:
            boundary.recover()
    _assert_refused(refused, code, tmp_path)
    after = _whole(lamp_arm)
    added = set(after) - set(before)
    assert added <= {".benchhand", ".benchhand/flow", FLOW_LOCK}
    assert after.get(FLOW_LOCK, b"") == b""
    assert {path: after[path] for path in before} == before


@pytest.mark.parametrize("case", BAD_STORE_VALUES.values(), ids=BAD_STORE_VALUES.keys())
def test_the_projects_journal_limits_are_refused_under_a_bad_project_value(
    lamp_arm: Path, tmp_path: Path, case: tuple[str, str]
) -> None:
    """`journal_limits`, the gate's own read of the project's file, refuses with its finding and makes nothing."""
    code = _project(lamp_arm, tmp_path, case, "absent")
    before = _whole(lamp_arm)

    with pytest.raises(RecordError) as refused:
        store.journal_limits(lamp_arm)
    _assert_refused(refused, code, tmp_path)
    assert _whole(lamp_arm) == before
