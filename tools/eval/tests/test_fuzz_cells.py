# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The fuzz cell runner (spec 017 FR-028, FR-030, SEC-008): a recorded failure doesn't end its cell's budget, a
failing cell leaves the others running, a cell that exhausts its input space is complete while one that stops
short is unspent, and the replay runs the committed corpus, then the open findings' reproducers, before
generating. The check here stands in for a tool call so the runner itself is what runs."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from hypothesis import strategies as st
from release_eval.budget import BudgetCounter, ExampleSource
from release_eval.crash_class import CrashClasses, Failure
from release_eval.fuzz import (
    OPEN_REPRODUCERS_VARIABLE,
    CaseSite,
    FuzzCell,
    Judged,
    first_failure,
    replay_roots,
)
from release_eval.oracles import CaseKind, OracleResult, Outcome, applicable_oracles

CELL = "F1/fake.tool/valid"


def applicable(index: int) -> frozenset:
    return applicable_oracles(CaseKind.fuzz, "F1", index)


def judged(index: int, failed: bool = False, incomplete: bool = False) -> Judged:
    outcomes = {oracle: Outcome.passed for oracle in applicable(index)}
    if failed:
        outcomes[min(outcomes)] = Outcome.failed
    if incomplete:
        outcomes[max(outcomes)] = Outcome.incomplete
    results = {oracle: OracleResult(oracle, outcome) for oracle, outcome in outcomes.items()}
    return first_failure(results, CaseSite(CELL, "F1", "fake.tool"))


def cell_of(counter: BudgetCounter, name: str, budget: int, check: Callable[[Any, int], Judged]) -> FuzzCell:
    return FuzzCell("F1", name, counter.cell(name, budget), check, applicable, seed=0)


def test_a_cell_with_a_recorded_failure_spends_the_rest_of_its_budget(tmp_path: Path) -> None:
    cell = cell_of(BudgetCounter(), CELL, 25, lambda _value, index: judged(index, failed=index == 0))

    cell.generate(st.integers())
    written = cell.finish(tmp_path)

    assert (cell.generated, cell.budget.counted, cell.budget.failed, len(cell.failures)) == (25, 25, 1, 1)
    assert cell.budget.spent
    assert [path.parent.name for path in written] == ["F1", "findings"]


def test_a_failing_cell_leaves_the_other_cells_running(tmp_path: Path) -> None:
    counter = BudgetCounter()
    failing = cell_of(counter, "F1/a.tool/valid", 25, lambda _value, index: judged(index, failed=True))
    passing = cell_of(counter, "F1/b.tool/valid", 25, lambda _value, index: judged(index))

    for cell in (failing, passing):
        cell.generate(st.integers())
        cell.finish(tmp_path)

    report = counter.report()
    assert {name: (line["counted"], line["failed"]) for name, line in report.items()} == {
        "F1/a.tool/valid": (25, 25),
        "F1/b.tool/valid": (25, 0),
    }


def test_a_cell_that_exhausts_its_input_space_is_complete_with_its_distinct_inputs() -> None:
    counter = BudgetCounter()
    cell = cell_of(counter, CELL, 25, lambda _value, index: judged(index))

    cell.generate(st.sampled_from(["a", "b", "c"]))

    assert counter.report() == {
        CELL: {
            "budget": 25,
            "counted": 3,
            "incomplete": 0,
            "failed": 0,
            "unspent": 0,
            "exhausted": {"distinct_inputs": 3},
        }
    }
    assert counter.clean()


def test_a_cell_that_runs_out_of_room_before_its_count_is_unspent() -> None:
    counter = BudgetCounter()
    cell = cell_of(counter, CELL, 25, lambda _value, index: judged(index, incomplete=index >= 10))

    cell.generate(st.integers())

    assert counter.report()[CELL] == {
        "budget": 25,
        "counted": 10,
        "incomplete": 15,
        "failed": 0,
        "unspent": 15,
        "exhausted": None,
    }
    assert not cell.budget.spent
    assert not counter.clean()


def test_a_short_count_without_an_exhausted_space_is_unspent() -> None:
    counter = BudgetCounter()
    budget = counter.cell(CELL, 25)

    budget.counted = 12

    assert (budget.spent, budget.report()["unspent"], budget.report()["exhausted"]) == (False, 13, None)
    assert not counter.clean()


def _classes_of(value: Any) -> CrashClasses:
    classes = CrashClasses()
    classes.add(Failure("O1", CELL, "F1", "P1", value, seed=7, exception_type=f"Error{value}"))
    return classes


def corpus_bytes(root: Path) -> dict[str, bytes]:
    return {
        path.relative_to(root).as_posix(): path.read_bytes() for path in root.rglob("*") if path.is_file()
    }


def test_the_replay_runs_the_committed_corpus_then_the_open_reproducers_before_generating(
    tmp_path: Path,
) -> None:
    committed, open_findings = tmp_path / "corpus", tmp_path / "open"
    _classes_of("committed").write(committed)
    _classes_of("open").write(open_findings)
    before = corpus_bytes(committed), corpus_bytes(open_findings)
    seen: list[Any] = []

    def check(value: Any, index: int) -> Judged:
        seen.append(value)
        return judged(index, failed=isinstance(value, str))

    cell = cell_of(BudgetCounter(), CELL, 25, check)
    cell.replay(replay_roots({OPEN_REPRODUCERS_VARIABLE: str(open_findings)}, corpus=committed))
    cell.generate(st.integers())
    written = cell.finish(tmp_path / "round")

    assert seen[:2] == ["committed", "open"]
    assert cell.sources[:3] == [
        ExampleSource.corpus_replay,
        ExampleSource.corpus_replay,
        ExampleSource.generated,
    ]
    assert cell.budget.counted == 25
    assert (corpus_bytes(committed), corpus_bytes(open_findings)) == before
    assert [path.relative_to(tmp_path).parts[:2] for path in written] == [
        ("round", "corpus"),
        ("round", "findings"),
    ]
    assert json.loads(written[0].read_text())["reproducers"][0]["input"] == ""
