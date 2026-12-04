# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

# /// script
# requires-python = ">=3.12"
# dependencies = ["jsonschema>=4.23", "pyyaml>=6.0", "referencing>=0.28.4"]
# ///
"""Capture the prototype's service-class release scope at release.toml reference_commit 412b5d9.

Calls evidence.in_release_scope and reads evidence.SERVICE_POLICY for every obligation family that
manufacturing_intent.required_checks emits (plus the requirement.* and policy.* prefixes), at every evidence
level, for every service class and for no class. It also records each class's levels, claims, trial flag and
the findings a waived obligation draws (evidence._waiver_findings) at each level. Run from the prototype's
skills/cad-record/scripts directory of a checkout or export of 412b5d9:

    uv run --script <this file> <output path>
"""

import importlib
import json
import sys
from pathlib import Path

sys.path.insert(0, ".")
evidence = importlib.import_module("evidence")
mi = evidence.mi

# Families required_checks adds under a literal name (manufacturing_intent.py:2661-2846).
LITERAL_FAMILIES = (
    "intent.use_case",
    "intent.assembly_operations",
    "intent.functions",
    "intent.material",
    "intent.critical_surfaces",
    "intent.route",
    "intent.interface",
    "assembly.order",
    "assembly.access",
    "assembly.joint",
    "cad.readback",
    "cad.glb_step_agreement",
    "cad.declared_dimensions",
    "route.consistency",
    "route.operation_plan",
    "export.3mf",
    "optical.route",
    "optical.transmission",
    "engineering.strength",
    "engineering.stiffness",
    "engineering.load_cases",
    "engineering.creep",
    "engineering.fatigue",
    "engineering.impact",
    "engineering.anisotropy",
    "engineering.stop_reaction",
    "feature.fit",
    "feature.inspection",
    "interface.fit",
    "interface.stack",
    "contact.compatibility",
    "motion.play",
)
# required_checks emits process.<kind>.coverage for any route kind with no PROCESS_CHECKS contract
# (manufacturing_intent.py:2733); the kind set is open-ended, so one representative stands for it: the
# prototype's own unsupported kind "sintering" (skills/cad-record/tests/test_manufacturing_intent.py:256,733).
UNSUPPORTED_KIND_FAMILIES = ("process.sintering.coverage",)
# Families built from a level: requirement.<level>, policy.<level>, interface.acceptance.<level>.
LEVEL_PREFIXES = ("requirement", "policy", "interface.acceptance")


def families() -> list[str]:
    found: set[str] = {*LITERAL_FAMILIES, *UNSUPPORTED_KIND_FAMILIES}
    for kind, checks in mi.PROCESS_CHECKS.items():
        prefix = "purchase" if kind == "purchased" else f"process.{kind}"
        found.update(f"{prefix}.{family}" for family, _level, _stage in checks)
        found.add(f"process.{kind}.coverage")
    found.update(family for _function, family, _level in mi._FUNCTION_CHECKS)
    found.update(f"{prefix}.{level}" for prefix in LEVEL_PREFIXES for level in mi.EVIDENCE_LEVELS)
    return sorted(found)


def waivers(service_class: str | None) -> dict[str, list[str]]:
    return {
        level: sorted(
            f.code for f in evidence._waiver_findings({"id": "x", "level": level}, "x", service_class)
        )
        for level in mi.EVIDENCE_LEVELS
    }


def main() -> None:
    levels = list(mi.EVIDENCE_LEVELS)
    classes = sorted(evidence.SERVICE_POLICY)
    keys: list[str | None] = [*classes, None]
    names = [key or "(none)" for key in keys]
    policy = evidence.SERVICE_POLICY
    out = {
        "source": "prototype 412b5d9 evidence.in_release_scope and SERVICE_POLICY",
        "levels": levels,
        "no_class": "(none)",
        "classes": {
            name: {
                "family_prefixes": None if policy[name].families is None else list(policy[name].families),
                "levels": [lv for lv in levels if lv in policy[name].levels],
                "claims": [lv for lv in levels if lv in policy[name].claims],
                "trial": policy[name].trial,
                "waivers": waivers(name),
            }
            for name in classes
        },
        "no_class_waivers": waivers(None),
        "scope": {
            family: {
                level: {
                    name: evidence.in_release_scope({"family": family, "level": level}, key)
                    for name, key in zip(names, keys, strict=True)
                }
                for level in levels
            }
            for family in families()
        },
    }
    Path(sys.argv[1]).write_text(json.dumps(out, indent=1, sort_keys=True) + "\n", encoding="utf-8")


main()
