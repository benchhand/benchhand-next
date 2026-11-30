# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""record/evidence/joints.py: the pin's JointTests that test_evidence.py doesn't already cover (spec 006 SC-001).

Each test names its oracle: reference/skills/cad-record/tests/test_assembly_operations.py JointTests (:130) at
release.toml reference_commit 412b5d9. The pin's TST record is the lamp-arm record here: its press fit
`fit_bearing` seats LMP-0008 into LMP-0001, whose material profile, petg, takes the place of tst_polymer_printed.

joint_results gives each joint's result and the reasons that decide it, not producer findings. So each pin
assertion on a finding's code reads the code from its reason (`codes`), and an assertion on a finding's
criterion value reads that value in the reason. The pin's assertions on a finding's severity, criterion source
and id, and on an outcome row's level, have no counterpart: a record-decided joint result carries none of them.
The host-without-a-material-profile branch of the pin's :194 case is test_evidence.py
test_record_obligations_come_from_the_record (the press_base_pin row of the lamp-arm golden).
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

from benchhand_core.record.evidence.assess import _part_of as part_of_inventory
from benchhand_core.record.evidence.joints import PartOf, joint_results
from benchhand_core.record.evidence.obligations import JOINING_KINDS
from benchhand_core.record.evidence.view import RecordView, view
from benchhand_core.record.rules import assembly_steps
from benchhand_core.record.rules.assembly import inventory
from benchhand_core.record.store import load_record

from .test_evidence import DATASHEET

JOINT = "assembly.joint@op:fit_bearing"
HOST_PROFILE = "petg"
TEMPERATURE_LIMITS = ("max_service_temperature", "heat_deflection_temperature")
FIT_BEARING = {
    "id": "fit_bearing",
    "kind": "press_fit",
    "part": "LMP-0008",
    "into": "LMP-0001",
    "interface": "IF-001",
    "direction": [0, 0, -1],
    "acceptance": {"kind": "seated", "features": ["bearing_face", "seat_floor"]},
}


def source(kind: str, reference: str = "TST", **extra: Any) -> dict[str, Any]:
    return {"kind": kind, "reference": reference, **extra}


def known(value: Any, basis: str = "measured", sources: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {"status": "known", "value": value, "basis": basis, "sources": sources or []}


def unknown(reason: str) -> dict[str, Any]:
    return {"status": "unknown", "reason": reason}


def degrees(lower: float, upper: float) -> dict[str, Any]:
    return known({"lower": lower, "upper": upper, "units": "deg_C"})


PULL_OUT = known("TST pull-out test", "measured", sources=[source("test", "TST pull-out")])
SUPPLIER = {"sources": [source("supplier", "TST insert datasheet")], "basis": "supplier_typical"}


def with_limit(
    record: RecordView, limit: float | None, sourced: bool, limit_source: dict[str, Any] | None
) -> RecordView:
    """`record` with the host's temperature limits replaced by a max_service_temperature of `limit` deg_C, a
    datasheet value (or `limit_source`) unless not `sourced` (an estimate), or by none."""
    profile = record.materials[HOST_PROFILE]
    properties = [p for p in profile.get("properties", []) if p.get("name") not in TEMPERATURE_LIMITS]
    if limit is not None:
        sources = [limit_source or DATASHEET] if sourced else []
        value = known(
            {"value": limit, "units": "deg_C"}, "supplier_typical" if sourced else "estimate", sources
        )
        properties.append({"name": "max_service_temperature", "value": value})
    return replace(
        record, materials={**record.materials, HOST_PROFILE: {**profile, "properties": properties}}
    )


def joint_record(
    lamp_arm: Path,
    operations: list[dict[str, Any]],
    temperature: dict[str, Any] | None = None,
    limit: float | None = 60.0,
    **host: Any,
) -> RecordView:
    """The lamp-arm record with `operations` as its steps, `temperature` as its use-case temperature, and the
    host limit of `with_limit` (`host` holds its `sourced` and `limit_source`); the pin's JointTests.record."""
    record = view(load_record(lamp_arm))
    use_case = dict(record.use_case)
    if temperature is not None:
        use_case["environment"] = {**use_case["environment"], "temperature": temperature}
    record = replace(
        record,
        product={**record.product, "use_case": use_case},
        assembly={**record.assembly, "operations": operations},
    )
    return with_limit(record, limit, host.get("sourced", True), host.get("limit_source"))


def lamp_arm_part_of(lamp_arm: Path) -> PartOf:
    loaded = load_record(lamp_arm)
    placed, _ = inventory(loaded.assembly, loaded.parts)
    return part_of_inventory(placed)


def fit_bearing(**fields: Any) -> list[dict[str, Any]]:
    return [{**FIT_BEARING, **fields}]


def fasten(**fields: Any) -> list[dict[str, Any]]:
    """A fully sourced screw into the housing; the pin's JointTests.fasten."""
    item = {
        "id": "screw",
        "kind": "fasten",
        "part": "LMP-0008",
        "into": "LMP-0001",
        "direction": [0, 0, -1],
        "acceptance": {"kind": "torqued", "features": ["head"]},
        "retention": known("TST insert pull-out 400 N", **SUPPLIER),
        "engagement": known({"value": 6, "units": "mm"}, **SUPPLIER),
        "torque": known({"value": 0.8, "units": "N_m"}, **SUPPLIER),
    }
    return [{**item, **fields}]


def _code(text: str, outcome: str) -> str:
    """The pin's finding code for one reason of joint_results (assembly_operations.py:633-760)."""
    if "retention of the" in text:
        return "assembly.retention_unknown"
    for name in ("engagement", "torque"):
        if f"thread {name}" in text:
            return f"assembly.{name}_unknown"
    code = "assembly.edge_distance" if "edge distance" in text else "assembly.joint_temperature"
    return code if outcome == "fail" else f"{code}_unknown"


def codes(results: dict[str, tuple[str, str]], obligation: str) -> dict[str, str]:
    """Each reason's code and outcome, as the pin's JointTests.codes gives them, for the only joint judged."""
    assert set(results) == {obligation}, "every result names its step's assembly.joint obligation"
    outcome, reason = results[obligation]
    if outcome == "pass":
        return {}
    return {_code(text, outcome): outcome for text in reason.split("; ")}


def test_a_press_fit_without_retention_evidence_stays_unknown(lamp_arm: Path) -> None:
    """test_assembly_operations.py:171 test_a_press_fit_without_retention_evidence_stays_unknown."""
    record = joint_record(lamp_arm, fit_bearing(), degrees(10, 40))
    results = joint_results(record, lamp_arm_part_of(lamp_arm))
    assert codes(results, JOINT) == {"assembly.retention_unknown": "unknown"}
    outcome, reason = results[JOINT]
    assert outcome == "unknown"
    assert "retention" in reason
    assert assembly_steps.JOINING == JOINING_KINDS, (
        "the record's joint obligations and this check cover one set"
    )


def test_a_host_that_resolves_to_no_part_keeps_the_joint_unknown(lamp_arm: Path) -> None:
    """test_assembly_operations.py:194 test_a_host_that_resolves_to_no_part_keeps_the_joint_unknown. Sourced
    retention alone never passes a press fit whose host material cannot be read: an occurrence reference with
    no part_of resolution stays unknown."""
    record = joint_record(lamp_arm, fit_bearing(into="@frame", retention=PULL_OUT), degrees(10, 40))
    results = joint_results(record, lamp_arm_part_of(lamp_arm))
    assert codes(results, JOINT) == {"assembly.joint_temperature_unknown": "unknown"}
    assert "@frame resolves to no part" in results[JOINT][1]
    resolved = joint_results(record, lambda ref: "LMP-0001" if ref == "@frame" else ref)
    assert resolved[JOINT][0] == "pass"


def test_an_estimated_host_limit_can_fail_a_joint_but_never_pass_it(lamp_arm: Path) -> None:
    """test_assembly_operations.py:210 test_an_estimated_host_limit_can_fail_a_joint_but_never_pass_it. A limit
    that is an estimate cannot show the host holds: within it the joint stays unknown even with sourced
    retention; above it the joint still fails."""
    part_of = lamp_arm_part_of(lamp_arm)
    within = joint_results(
        joint_record(lamp_arm, fit_bearing(retention=PULL_OUT), degrees(10, 40), sourced=False), part_of
    )
    assert codes(within, JOINT) == {"assembly.joint_temperature_unknown": "unknown"}
    assert "max_service_temperature 60 deg_C (estimate) is not a qualified limit" in within[JOINT][1]
    assert within[JOINT][0] == "unknown"
    above = joint_results(
        joint_record(lamp_arm, fit_bearing(retention=PULL_OUT), degrees(10, 80), sourced=False), part_of
    )
    assert codes(above, JOINT) == {"assembly.joint_temperature": "fail"}
    assert above[JOINT][0] == "fail"


def test_a_guideline_sourced_host_limit_never_passes_a_joint(lamp_arm: Path) -> None:
    """test_assembly_operations.py:226 test_a_guideline_sourced_host_limit_never_passes_a_joint."""
    guideline = source("guideline", "fdm.generic", revision="1", sha256="a" * 64)
    record = joint_record(lamp_arm, fit_bearing(retention=PULL_OUT), degrees(10, 40), limit_source=guideline)
    within = joint_results(record, lamp_arm_part_of(lamp_arm))
    assert codes(within, JOINT) == {"assembly.joint_temperature_unknown": "unknown"}
    assert within[JOINT][0] == "unknown"


def test_a_fastener_needs_sourced_engagement_torque_and_edge_distance(lamp_arm: Path) -> None:
    """test_assembly_operations.py:233 test_a_fastener_needs_sourced_engagement_torque_and_edge_distance."""
    screw = {
        "id": "screw",
        "kind": "fasten",
        "part": "LMP-0008",
        "into": "LMP-0001",
        "direction": [0, 0, -1],
        "acceptance": {"kind": "torqued", "features": ["head"]},
        "torque": unknown("not specified"),
    }
    record = joint_record(lamp_arm, [screw], limit=None)
    found = codes(joint_results(record, lamp_arm_part_of(lamp_arm)), "assembly.joint@op:screw")
    assert found == {
        "assembly.retention_unknown": "unknown",
        "assembly.engagement_unknown": "unknown",
        "assembly.torque_unknown": "unknown",
        "assembly.edge_distance_unknown": "unknown",
    }


def edge_distance(criterion: dict[str, Any], distance: dict[str, Any]) -> list[dict[str, Any]]:
    return fasten(edge_distance={"criterion": criterion, "distance": distance})


def criterion(operator: str, value: Any, **extra: Any) -> dict[str, Any]:
    return {"property": "edge_distance", "operator": operator, "value": value, "units": "mm", **extra}


def screw_result(lamp_arm: Path, operations: list[dict[str, Any]]) -> dict[str, tuple[str, str]]:
    return joint_results(joint_record(lamp_arm, operations, limit=None), lamp_arm_part_of(lamp_arm))


def test_the_edge_distance_is_judged_against_its_criterion(lamp_arm: Path) -> None:
    """test_assembly_operations.py:243 test_the_edge_distance_is_judged_against_its_criterion."""
    screw = "assembly.joint@op:screw"
    minimum = criterion(">=", 4.5, source=source("standard", "TST-STD-2 insert edge distance"))
    cases = {
        "meets its minimum": (known({"lower": 4.5, "upper": 5.0, "units": "mm"}), "pass", {}),
        "short of its minimum": (
            known({"value": 4200, "units": "um"}),
            "fail",
            {"assembly.edge_distance": "fail"},
        ),
        "not measured": (
            unknown("not measured on the model"),
            "unknown",
            {"assembly.edge_distance_unknown": "unknown"},
        ),
    }
    for name, (distance, outcome, expected) in cases.items():
        results = screw_result(lamp_arm, edge_distance(minimum, distance))
        assert codes(results, screw) == expected, name
        assert results[screw][0] == outcome, name
    failed = screw_result(lamp_arm, edge_distance(minimum, known({"value": 4, "units": "mm"})))
    assert "the edge distance is 4..4 mm, the criterion >= 4.5 mm" in failed[screw][1]
    between = criterion("between", [3, 6])
    wide = screw_result(lamp_arm, edge_distance(between, known({"lower": 5, "upper": 7, "units": "mm"})))
    assert codes(wide, screw) == {"assembly.edge_distance": "fail"}, (
        "a between criterion bounds the upper end too"
    )


def test_a_strict_edge_distance_criterion_is_refused_never_read_as_a_minimum(lamp_arm: Path) -> None:
    """test_assembly_operations.py:265 test_a_strict_edge_distance_criterion_is_refused_never_read_as_a_minimum."""
    screw = "assembly.joint@op:screw"
    for operator in (">", "<", "<="):
        results = screw_result(
            lamp_arm, edge_distance(criterion(operator, 4.5), known({"value": 9, "units": "mm"}))
        )
        assert codes(results, screw) == {"assembly.edge_distance_unknown": "unknown"}, operator
        assert results[screw][0] == "unknown", operator
