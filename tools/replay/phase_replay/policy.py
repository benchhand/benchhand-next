# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Evaluates the pinned ``checks-by-iteration.celpolicy`` for one version, to say which checks a full check expects.

The flat first-match semantics are the rule-list kind's (ADR-0020): the conditions in order, then the output of
the first that holds. Every activation variable is ``dyn``, as in ``tests/rule_lists.py``, which runs the same
lists. The replay reads three iterations: ``full`` at the version's own stage, ``design_freeze`` for a freeze,
and ``release`` for an issue.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from cel_expr_python import cel

from .record import load_yaml

STAGES = (
    "ground",
    "intent",
    "specify",
    "concept",
    "layout",
    "parts",
    "detail",
    "bom",
    "analysis",
    "critique",
    "reconcile",
    "design_freeze",
    "release",
)
STAGE_ORDER = {stage: index for index, stage in enumerate(STAGES)}


@dataclass(frozen=True)
class VersionFacts:
    """What the pinned list reads about a version. ``stale`` names each family without current evidence on it."""

    stage: str
    has_independent_joint: bool
    stale: frozenset[str] = frozenset()


def _activation(iteration: str, facts: VersionFacts) -> dict[str, Any]:
    return {
        "iteration": iteration,
        "stage": facts.stage,
        "stage_order": {"entries": STAGE_ORDER},
        "version": {"has_independent_joint": facts.has_independent_joint, "git_commit": ""},
        "stale": {"items": [{"family": family, "changed_part": False} for family in sorted(facts.stale)]},
        "record": {"requirements": []},
        "gates": {"entries": {"release": {"approved": True}}},
        "unit": {"moving_pairs_changed": False, "role": ""},
    }


@dataclass(frozen=True)
class CheckPolicy:
    rule: dict

    @classmethod
    def load(cls, path: Path) -> CheckPolicy:
        return cls(load_yaml(path.read_text())["rule"])

    def checks(self, iteration: str, facts: VersionFacts) -> tuple[str, ...]:
        data = _activation(iteration, facts)
        env = cel.NewEnv(variables=dict.fromkeys(data, cel.Type.DYN))
        for choice in self.rule["match"]:
            if "condition" not in choice or env.compile(choice["condition"]).eval(data=data).value() is True:
                output = env.compile(choice["output"]).eval(data=data).plain_value()
                if not isinstance(output, list):
                    raise ValueError(
                        f"the checks list gives {output!r}, not a list, for {iteration} at {facts.stage}"
                    )
                return tuple(str(check) for check in output)
        return ()
