# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Loads the pinned legacy flow, its check list, and the draft hybrid profile that the phase replay runs together.

Loading refuses a hybrid profile that would weaken the invariant or a commitment: an unknown key, a stage in no
phase or in two, a commitment missing or moved off its gate, a commitment gate left out of ``asks_user``, and a
``sweep.full`` identity that a smoke or changed-only sweep would match. ``commitment_modes`` refuses a project
policy that sets a commitment gate to ``auto``. The four commitments are explicit owner acts in every profile
(FR-027, as amended 2026-11-30).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .policy import CheckPolicy
from .record import load_yaml

HYBRID_PROFILE = Path(__file__).with_name("hybrid-profile.yaml")
REPO_ROOT = Path(__file__).resolve().parents[3]
LEGACY_FLOW = REPO_ROOT / "tests" / "fixtures" / "flow" / "prototype-412b5d9" / "flow.yaml"
PROFILE_KEYS = frozenset(
    {"phases", "make_and_test", "commitments", "asks_user", "check_evidence", "routes", "escalate_after"}
)
# Each commitment and the human step that records it. No profile or policy may move, drop or delegate one.
COMMITMENT_GATES = {
    "brief": "brief",
    "approach": "layout_freeze",
    "freeze": "design_freeze",
    "issue": "release",
}
ASKING_MODES = frozenset({"ask", "chat"})
FULL_SWEEP_OPTIONS = {"smoke": False, "changed_only": None}


@dataclass(frozen=True)
class Profile:
    stages: tuple[str, ...]
    staged_gates: tuple[str, ...]
    edge_gates: dict[tuple[str, str], str]
    check_policy: CheckPolicy
    phase_of_stage: dict[str, str]
    phase_labels: dict[str, str]
    make_and_test: bool
    commitment_items: dict[str, tuple[str, ...]]
    approach_gate: str
    check_evidence: dict[str, dict]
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


def _refuse_weakening(draft: dict) -> None:
    unknown = sorted(set(draft) - PROFILE_KEYS)
    if unknown:
        raise ValueError(f"the profile sets unknown keys {unknown}; a profile can't change the invariant")
    gates = {kind: c.get("gate") for kind, c in draft["commitments"].items()}
    if gates != COMMITMENT_GATES:
        raise ValueError(f"the commitments must be {COMMITMENT_GATES}, not {gates} (FR-027, FR-068)")
    delegated = [gate for gate in COMMITMENT_GATES.values() if gate not in draft["asks_user"]]
    if delegated:
        raise ValueError(f"{delegated} must ask the user (FR-027, FR-074)")
    sweep = draft["check_evidence"].get("sweep.full", {})
    if sweep.get("options") != FULL_SWEEP_OPTIONS or sweep.get("case_excludes") != "smoke":
        raise ValueError(
            f"sweep.full must require options {FULL_SWEEP_OPTIONS} and exclude a smoke case, or a smoke sweep would"
            " satisfy it"
        )


def load_profile(legacy_flow: Path = LEGACY_FLOW, hybrid: Path = HYBRID_PROFILE) -> Profile:
    flow = load_yaml(legacy_flow.read_text())
    draft = load_yaml(hybrid.read_text())
    _refuse_weakening(draft)
    stages = tuple(flow["stages"])
    commitments = draft["commitments"]
    return Profile(
        stages=stages,
        staged_gates=tuple(g["id"] for g in flow["gates"] if g["kind"] == "provisional+full+human"),
        edge_gates={(e["from"], e["to"]): e["gate"] for e in flow["edges"] if "gate" in e},
        check_policy=CheckPolicy.load(legacy_flow.parent / flow["rules"]["checks_by_iteration"]["file"]),
        phase_of_stage=_phase_of_stage(draft["phases"], stages),
        phase_labels={p["id"]: p["label"] for p in draft["phases"]},
        make_and_test=bool(draft["make_and_test"]),
        commitment_items={kind: tuple(c.get("items", ())) for kind, c in commitments.items()},
        approach_gate=commitments["approach"]["gate"],
        check_evidence=draft["check_evidence"],
        routes=tuple((r["prefix"], r["activity"]) for r in draft["routes"]),
        escalate_after=int(draft["escalate_after"]),
    )


def commitment_modes(policy: dict) -> dict[str, str]:
    """The effective mode of each commitment gate under a project policy (``contracts/record/policy.tsp``).

    A commitment gate set to a mode that doesn't ask is refused. ``default: auto`` leaves every commitment gate at
    ``ask``, as FR-027 leaves design freeze and release.
    """
    gates = policy.get("gates") or {}
    modes = {gate: str((gates.get(gate) or {}).get("mode", "ask")) for gate in COMMITMENT_GATES.values()}
    relaxed = sorted(gate for gate, mode in modes.items() if mode not in ASKING_MODES)
    if relaxed:
        raise ValueError(f"the policy sets commitment gates {relaxed} to a mode that doesn't ask (FR-027)")
    return modes
