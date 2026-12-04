# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""record/rules/assembly_steps.py's spec 006 check: `direction_frame_findings` warns when a step's direction,
which is in the receiving part's model frame, looks written in the assembly frame (FR-028, research R14)."""

from __future__ import annotations

from typing import Any

import pytest
from benchhand_core.record.finding import Finding, Severity
from benchhand_core.record.model import Assembly, as_json
from benchhand_core.record.rules import nesting
from benchhand_core.record.rules.assembly import inventory
from benchhand_core.record.rules.assembly_steps import DIRECTION_FRAME, direction_frame_findings

STEP = "seat_bushing"
DIAGONAL = [1.0, 1.0, 0.0]  # no principal axis, so a 90 degree turn about it maps no axis onto an axis


def turn(axis: list[float], angle: float) -> dict[str, Any]:
    return {"rotation": {"axis": axis, "angle_deg": angle}}


def findings(
    direction: list[float],
    own: dict[str, Any] | None = None,
    subassembly: dict[str, Any] | None = None,
    into: str = "@boss",
) -> list[Finding]:
    """The direction-frame findings of one heat-set step into the occurrence `boss`, placed by `own` inside a
    subassembly placed by `subassembly`."""
    boss: dict[str, Any] = {"id": "boss", "PN": "LMP-0001"}
    base: dict[str, Any] = {"id": "base", "title": "Base", "parts": ["LMP-0008"], "occurrences": ["@boss"]}
    if own is not None:
        boss["placement"] = own
    if subassembly is not None:
        base["placement"] = subassembly
    step = {
        "id": STEP,
        "kind": "heat_set",
        "part": "LMP-0008",
        "into": into,
        "interface": "IF-001",
        "direction": direction,
        "acceptance": {"kind": "flush", "features": ["top_end", "boss_top_face"]},
    }
    assembly = Assembly.model_validate(
        {"occurrences": [boss], "subassemblies": [base], "joints": [], "operations": [step]}
    )
    return of_record(as_json(assembly))


def of_record(record: dict[str, Any]) -> list[Finding]:
    """The direction-frame findings of `record`, given its inventory and its nesting findings as validate does."""
    assembly = Assembly.model_validate(record)
    placed, _ = inventory(assembly, {})
    return direction_frame_findings(as_json(assembly), placed, nesting.check(assembly, placed))


def test_direction_frame_warns_on_an_assembly_axis_the_rotated_receiver_lacks() -> None:
    """US8 scenario 3: the receiver is turned 90 degrees, and the step's direction is an assembly axis but
    none of the receiver's."""
    [found] = findings([0, 0, -1], subassembly=turn(DIAGONAL, 90))
    assert (found.code, found.severity, found.path) == (
        DIRECTION_FRAME,
        Severity.warning,
        "design/assembly.yaml",
    )
    assert (found.pointer, found.subject) == ("/operations/0/direction", STEP)
    assert STEP in found.message
    assert "@boss" in found.message
    assert "assembly frame" in found.message
    assert "model frame" in found.message
    # It quotes no raw value: neither the direction nor the rotation.
    assert not any(character.isdigit() for character in found.message)


@pytest.mark.parametrize(
    ("own", "subassembly", "warned"),
    [
        (turn(DIAGONAL, 90), None, True),
        (None, turn(DIAGONAL, 90), True),
        # Each turn alone would warn; composed, they cancel, so the receiver isn't rotated.
        (turn(DIAGONAL, -90), turn(DIAGONAL, 90), False),
        # Two 45 degree turns about Z compose to 90 degrees, which maps the axes onto themselves.
        (turn([0, 0, 1], 45), turn([0, 0, 1], 45), False),
        ({"translation_mm": [10, 0, 0], **turn([0, 0, 1], 45)}, {"translation_mm": [0, 5, 0]}, True),
    ],
)
def test_direction_frame_reads_the_receivers_composed_placement(
    own: dict[str, Any] | None, subassembly: dict[str, Any] | None, warned: bool
) -> None:
    assert bool(findings([1, 0, 0], own, subassembly)) is warned


def test_direction_frame_gives_none_for_a_direction_along_a_rotated_receiver_axis() -> None:
    """A 30 degree turn about X keeps X a receiver axis, so a direction along X is along both frames."""
    assert findings([1, 0, 0], subassembly=turn([1, 0, 0], 30)) == []
    assert findings([-1, 0, 0], subassembly=turn([1, 0, 0], 30)) == []
    assert [found.code for found in findings([0, 0, 1], subassembly=turn([1, 0, 0], 30))] == [DIRECTION_FRAME]


@pytest.mark.parametrize(
    ("own", "subassembly"),
    [
        (None, None),
        ({"translation_mm": [10, 20, 30]}, None),
        (turn(DIAGONAL, 360), turn([0, 0, 1], 0)),
    ],
)
@pytest.mark.parametrize("direction", [[0, 0, -1], [1, 0, 0], [1, 2, 3]])
def test_direction_frame_gives_none_on_an_unrotated_receiver(
    own: dict[str, Any] | None, subassembly: dict[str, Any] | None, direction: list[float]
) -> None:
    assert findings(direction, own, subassembly) == []


@pytest.mark.parametrize(
    ("direction", "warned"),
    [
        ([1e-7, 0, -1], True),  # within 1e-6 of -Z
        ([1e-4, 0, -1], False),  # off every axis, so it can't be told from a receiver-frame direction
        ([1, 1, 0], False),
    ],
)
def test_direction_frame_takes_an_assembly_axis_within_its_tolerance(
    direction: list[float], warned: bool
) -> None:
    assert bool(findings(direction, subassembly=turn(DIAGONAL, 90))) is warned


@pytest.mark.parametrize("direction", [[1, 0, 0], [0, -1, 0], [0, 0, 1]])
def test_direction_frame_cant_tell_the_frames_apart_under_a_quarter_turn_about_a_principal_axis(
    direction: list[float],
) -> None:
    """The stated limit: 90 degrees about Z maps the axis set onto itself, so every assembly axis is also a
    receiver axis and no direction warns, though one written in the assembly frame is wrong here."""
    assert findings(direction, subassembly=turn([0, 0, 1], 90)) == []


def test_direction_frame_gives_none_when_the_receiver_doesnt_resolve() -> None:
    assert findings([0, 0, -1], subassembly=turn(DIAGONAL, 90), into="@nowhere") == []


def step_into_boss() -> dict[str, Any]:
    return {
        "id": STEP,
        "kind": "heat_set",
        "part": "LMP-0008",
        "into": "@boss",
        "interface": "IF-001",
        "direction": [0, 0, -1],
        "acceptance": {"kind": "flush", "features": ["top_end", "boss_top_face"]},
    }


def holding_boss(ident: str, **extra: Any) -> dict[str, Any]:
    return {"id": ident, "title": ident, "occurrences": ["@boss"], **extra}


KIT = {"id": "kit", "title": "Kit", "parts": ["LMP-0008"]}


@pytest.mark.parametrize("rotated_first", [True, False])
def test_direction_frame_gives_none_for_a_receiver_in_two_subassemblies_in_either_order(
    rotated_first: bool,
) -> None:
    """`assembly.occurrence` refuses the inventory, and the receiver's chain would be whichever subassembly
    comes first: the rotated one warns, the other doesn't. Refused, it gives none in both orders."""
    rotated = holding_boss("turned", placement=turn(DIAGONAL, 90))
    plain = holding_boss("plain")
    groups = [rotated, plain] if rotated_first else [plain, rotated]
    record = {
        "occurrences": [{"id": "boss", "PN": "LMP-0001"}],
        "subassemblies": [KIT, *groups],
        "joints": [],
        "operations": [step_into_boss()],
    }
    assert of_record(record) == []


@pytest.mark.parametrize(("parent", "warned"), [("missing", False), ("base", True)])
def test_direction_frame_gives_none_when_an_unknown_parent_cuts_the_receivers_chain(
    parent: str, warned: bool
) -> None:
    """`arm` turns the receiver, but a parent that names no subassembly leaves the rest of its chain unknown, so
    the composed placement isn't its pose. A known parent keeps the warning."""
    record = {
        "occurrences": [{"id": "boss", "PN": "LMP-0001"}],
        "subassemblies": [
            {**KIT, "id": "base"},
            holding_boss("arm", parent=parent, placement=turn(DIAGONAL, 90)),
        ],
        "joints": [],
        "operations": [step_into_boss()],
    }
    assert bool(of_record(record)) is warned
