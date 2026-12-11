# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Validate on the citations of a gate decision (spec 012, B2; bead `bhn-mmr4h`): FR-051 and FR-072.

`relaxation` and `accepts_intervals` each name a decision. Validate gives one finding for a citation of no decision
(`decision.reference`), one for a decision that doesn't approve (`decision.not_approving`) and, for
`accepts_intervals`, one for a decision on another version (`decision.intervals_version`). The cad-flow oracle holds
no such case, so each expected value is written out here."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from benchhand_core.record.validate import validate

from .test_record_validate import found, write_decision

CHAT = {"channel": "chat", "by": "the user", "quote": "Yes."}
CODES = ("decision.reference", "decision.not_approving", "decision.intervals_version")
CITING = "design/decisions/DR-022-test.md"


def _gate(number: int, version: str | None, status: str = "approved", **extra: Any) -> dict[str, Any]:
    front: dict[str, Any] = {
        "id": f"DR-{number:03d}",
        "kind": "gate",
        "title": f"Detail {status}",
        "date": "2026-12-11",
        "status": status,
        "gate": "detail",
        "stage": "detail",
    }
    if version is not None:
        front["version"] = version
    if status == "approved":
        front["approval"] = CHAT
    return front | extra


def _cited(root: Path, citing: dict[str, Any]) -> set[tuple[str, str | None, str | None]]:
    write_decision(root, citing)
    return {item for item in found(validate(root)) if item[0] in CODES}


@pytest.mark.parametrize("field", ["relaxation", "accepts_intervals"])
def test_a_citation_of_a_decision_that_approves_on_the_same_version_is_no_finding(
    lamp_arm: Path, field: str
) -> None:
    write_decision(lamp_arm, _gate(21, "v3"))

    assert _cited(lamp_arm, _gate(22, "v3", **{field: "DR-021"})) == set()


@pytest.mark.parametrize("field", ["relaxation", "accepts_intervals"])
def test_a_citation_of_no_decision_is_one_reference_finding(lamp_arm: Path, field: str) -> None:
    assert _cited(lamp_arm, _gate(22, "v3", **{field: "DR-077"})) == {
        ("decision.reference", CITING, f"/{field}")
    }


@pytest.mark.parametrize("field", ["relaxation", "accepts_intervals"])
@pytest.mark.parametrize("status", ["provisional", "void"])
def test_a_citation_of_a_gate_decision_that_does_not_approve_is_one_finding(
    lamp_arm: Path, field: str, status: str
) -> None:
    write_decision(lamp_arm, _gate(21, "v3", status))

    assert _cited(lamp_arm, _gate(22, "v3", **{field: "DR-021"})) == {
        ("decision.not_approving", CITING, f"/{field}")
    }


@pytest.mark.parametrize("status", ["proposed", "rejected"])
def test_a_citation_of_a_design_decision_that_does_not_accept_is_one_finding(
    lamp_arm: Path, status: str
) -> None:
    design = {"id": "DR-021", "kind": "design", "title": "Policy", "date": "2026-12-11", "status": status}
    write_decision(lamp_arm, design)

    assert _cited(lamp_arm, _gate(22, "v3", relaxation="DR-021")) == {
        ("decision.not_approving", CITING, "/relaxation")
    }


def test_a_relaxation_may_cite_an_accepted_design_decision_that_names_no_version(lamp_arm: Path) -> None:
    design = {"id": "DR-021", "kind": "design", "title": "Relax", "date": "2026-12-11", "status": "accepted"}
    write_decision(lamp_arm, design)

    assert _cited(lamp_arm, _gate(22, "v3", relaxation="DR-021")) == set()


@pytest.mark.parametrize("cited_version", ["v2", "v4"])
def test_an_acceptance_on_another_version_is_one_intervals_version_finding(
    lamp_arm: Path, cited_version: str
) -> None:
    write_decision(lamp_arm, _gate(21, cited_version))

    assert _cited(lamp_arm, _gate(22, "v3", accepts_intervals="DR-021")) == {
        ("decision.intervals_version", CITING, "/accepts_intervals")
    }


def test_an_acceptance_that_names_no_version_counts_as_another_version(lamp_arm: Path) -> None:
    design = {"id": "DR-021", "kind": "design", "title": "Accept", "date": "2026-12-11", "status": "accepted"}
    write_decision(lamp_arm, design)

    assert _cited(lamp_arm, _gate(22, "v3", accepts_intervals="DR-021")) == {
        ("decision.intervals_version", CITING, "/accepts_intervals")
    }


def test_a_relaxation_on_another_version_is_no_finding(lamp_arm: Path) -> None:
    """Only `accepts_intervals` is bound to the decision's own version (FR-051)."""
    write_decision(lamp_arm, _gate(21, "v2"))

    assert _cited(lamp_arm, _gate(22, "v3", relaxation="DR-021")) == set()


def test_an_acceptance_on_another_version_that_does_not_approve_gives_both_findings(lamp_arm: Path) -> None:
    write_decision(lamp_arm, _gate(21, "v2", "provisional"))

    assert _cited(lamp_arm, _gate(22, "v3", accepts_intervals="DR-021")) == {
        ("decision.not_approving", CITING, "/accepts_intervals"),
        ("decision.intervals_version", CITING, "/accepts_intervals"),
    }


def test_each_bad_citation_of_one_decision_is_its_own_finding(lamp_arm: Path) -> None:
    write_decision(lamp_arm, _gate(21, "v2"))

    findings = _cited(lamp_arm, _gate(22, "v3", relaxation="DR-077", accepts_intervals="DR-021"))

    assert findings == {
        ("decision.reference", CITING, "/relaxation"),
        ("decision.intervals_version", CITING, "/accepts_intervals"),
    }
