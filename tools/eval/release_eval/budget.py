# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The fuzz profiles and the budget counter (spec 017 FR-028, research R1, plan "The CI and nightly split").

``ci`` runs 25 examples per target, derandomized, on every PR; ``nightly`` runs 200 with a random seed that its
run records; ``round`` runs each target's budget from the spec's Fuzz budgets table, which the dry run freezes.
``tests/fuzz/conftest.py`` registers the three and loads the one ``HYPOTHESIS_PROFILE`` names.

A target's budget counts only generated examples checked against every oracle that applies. An example with an
applicable oracle left unobserved is ``incomplete`` and counts nothing. A corpus replay, a shrink step, a skipped
example and the second run of O6 count toward no budget. Each cell, a tool, a path parameter or a matrix cell,
keeps its own count: a failing cell records the failure and goes on."""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from release_eval.oracles import OracleId, OracleResult, Outcome

PROFILE_VARIABLE = "HYPOTHESIS_PROFILE"
DEFAULT_PROFILE = "ci"
PROFILE_EXAMPLES = {"ci": 25, "nightly": 200}
ROUND_BUDGETS = {
    "F1": 2000,
    "F2": 2000,
    "F3": 1000,
    "F4": 2000,
    "F5": 500,
    "F6": 500,
    "F7": 0,
    "F8": 200,
    "F9": 250,
    "F10": 200,
}
"""The generated examples per cell at the ``round`` profile, from the spec's Fuzz budgets: F1 per tool, valid and
invalid together; F2 and F3 per file kind; F4 per scope profile; F5 per path parameter; F6 its random
combinations beyond the full matrix; F7 its matrix alone; F8 its random interleavings per write tool; F9 its
service and child kills; F10 its start-cancel races. The dry run freezes them before rc.10."""


def register_profiles(settings: Any) -> None:
    """Register ``ci``, ``nightly`` and ``round`` on hypothesis's ``settings``, each on hypothesis's own defaults
    whatever profile is loaded. The harness keeps no example database: a reproducer lives in its round's scratch
    or, once its fix is reviewed, the corpus (FR-030)."""
    base = {"parent": settings.get_profile("default"), "deadline": None, "database": None}
    settings.register_profile("ci", max_examples=PROFILE_EXAMPLES["ci"], derandomize=True, **base)
    settings.register_profile("nightly", max_examples=PROFILE_EXAMPLES["nightly"], derandomize=False, **base)
    settings.register_profile("round", max_examples=max(ROUND_BUDGETS.values()), derandomize=False, **base)


def load_profile(settings: Any, environ: Mapping[str, str]) -> str:
    """Load the profile ``HYPOTHESIS_PROFILE`` names, ``ci`` when unset, and give its name."""
    name = environ.get(PROFILE_VARIABLE, DEFAULT_PROFILE)
    settings.load_profile(name)
    return name


def target_budget(profile: str, target: str) -> int:
    """The examples one cell of ``target`` runs at ``profile``."""
    if profile == "round":
        return ROUND_BUDGETS[target]
    return PROFILE_EXAMPLES[profile]


class ExampleSource(StrEnum):
    generated = "generated"
    corpus_replay = "corpus_replay"
    shrink = "shrink"
    skipped = "skipped"
    o6_second_run = "o6_second_run"


class ExampleStatus(StrEnum):
    counted = "counted"
    incomplete = "incomplete"
    not_counted = "not_counted"


@dataclass
class CellBudget:
    """One cell's budget and what it has spent."""

    cell: str
    budget: int
    counted: int = 0
    incomplete: int = 0
    failed: int = 0

    def record(
        self,
        source: ExampleSource,
        applicable: Collection[OracleId],
        results: Mapping[OracleId, OracleResult],
    ) -> ExampleStatus:
        if source is not ExampleSource.generated:
            return ExampleStatus.not_counted
        observed = {oracle for oracle, result in results.items() if result.outcome is not Outcome.incomplete}
        if not set(applicable) <= observed:
            self.incomplete += 1
            return ExampleStatus.incomplete
        self.counted += 1
        if any(results[oracle].outcome is Outcome.failed for oracle in applicable):
            self.failed += 1
        return ExampleStatus.counted

    @property
    def unspent(self) -> int:
        """What a cap left of the budget, reported when the target stops short (FR-028)."""
        return max(self.budget - self.counted, 0)


@dataclass
class BudgetCounter:
    """The cells of one fuzz run, each independent of the others."""

    cells: dict[str, CellBudget] = field(default_factory=dict)

    def cell(self, name: str, budget: int) -> CellBudget:
        return self.cells.setdefault(name, CellBudget(name, budget))

    def clean(self) -> bool:
        """Every cell spent its budget with no incomplete example (FR-043, item 5, for this run)."""
        return all(cell.unspent == 0 and cell.incomplete == 0 for cell in self.cells.values())
