# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Loads the pinned legacy flow and the draft hybrid profile that the phase replay runs together."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml

HYBRID_PROFILE = Path(__file__).with_name("hybrid-profile.yaml")
REPO_ROOT = Path(__file__).resolve().parents[3]
LEGACY_FLOW = REPO_ROOT / "tests" / "fixtures" / "flow" / "prototype-412b5d9" / "flow.yaml"


@dataclass(frozen=True)
class Profile:
    stages: tuple[str, ...]
    staged_gates: tuple[str, ...]
    edge_gates: dict[tuple[str, str], str]
    phase_of_stage: dict[str, str]
    phase_labels: dict[str, str]
    make_and_test: bool
    commitment_basis: dict[str, tuple[str, ...]]
    approach_gate: str
    freeze_expects: tuple[str, ...]
    routes: tuple[tuple[str, str], ...]
    escalate_after: int


def _phase_of_stage(phases: list[dict], stages: tuple[str, ...]) -> dict[str, str]:
    owner: dict[str, str] = {}
    for phase in phases:
        for stage in phase["stages"]:
            if stage in owner:
                raise ValueError(f"stage {stage} sits in phases {owner[stage]} and {phase['id']}")
            owner[stage] = phase["id"]
    missing = [s for s in stages if s not in owner]
    unknown = [s for s in owner if s not in stages]
    if missing or unknown:
        raise ValueError(f"phases miss stages {missing} and name unknown stages {unknown}")
    return owner


def load_profile(legacy_flow: Path = LEGACY_FLOW, hybrid: Path = HYBRID_PROFILE) -> Profile:
    """Loads both files. Refuses a hybrid profile that leaves a legacy stage without exactly one phase."""
    flow = yaml.safe_load(legacy_flow.read_text())
    draft = yaml.safe_load(hybrid.read_text())
    stages = tuple(flow["stages"])
    commitments = draft["commitments"]
    return Profile(
        stages=stages,
        staged_gates=tuple(g["id"] for g in flow["gates"] if g["kind"] == "provisional+full+human"),
        edge_gates={(e["from"], e["to"]): e["gate"] for e in flow["edges"] if "gate" in e},
        phase_of_stage=_phase_of_stage(draft["phases"], stages),
        phase_labels={p["id"]: p["label"] for p in draft["phases"]},
        make_and_test=bool(draft["make_and_test"]),
        commitment_basis={kind: tuple(c.get("basis", ())) for kind, c in commitments.items()},
        approach_gate=commitments["approach"]["migrate_from_gate"],
        freeze_expects=tuple(draft["freeze_expects"]),
        routes=tuple((r["prefix"], r["activity"]) for r in draft["routes"]),
        escalate_after=int(draft["escalate_after"]),
    )
