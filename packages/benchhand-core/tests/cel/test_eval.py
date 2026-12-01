# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""``CelHost.eval`` (spec 002, FR-025, FR-027, FR-028, FR-051; US4, SC-005, quickstart scenario 7): the activation
is validated per variable against its own schema node before the rule runs, a number its field can't hold is
refused, and a failed evaluation gives ``cel.eval.unknown`` with no output."""

from __future__ import annotations

import dataclasses
import hashlib
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest
import yaml
from benchhand_contracts.models.cel.scope_schema import (
    BenchhandCelRuleScopeFileProvisional,
    ScopeDeclaration,
    ScopeSlot,
    ScopeVariable,
)
from benchhand_core.cel import CelHost, EvalRefused, Evaluation, Program, ProgramRefused
from benchhand_core.cel.activation import unrepresentable_path
from benchhand_core.cel.findings import (
    ACTIVATION_INVALID,
    ACTIVATION_UNREPRESENTABLE,
    EVAL_UNKNOWN,
)
from benchhand_core.cel.host import (
    EVAL_FAILED_MESSAGE,
    ITERATION_BUDGET_MESSAGE,
    OUTPUT_TYPE_MESSAGE,
    _verified_bundle_program,
)
from benchhand_core.flow.limits import DEFAULT_LIMITS
from google.protobuf import descriptor_pb2

REPO_ROOT = Path(__file__).resolve().parents[4]
GATE = "synthetic.gate"
VERIFICATION = "synthetic.verification"
PROTOCOL_SCHEMA = "https://benchhand.github.io/benchhand/contracts/provider/protocol.schema.json"


def _declarations() -> list[ScopeDeclaration]:
    text = (REPO_ROOT / "contracts" / "cel" / "scopes.yaml").read_text(encoding="utf-8")
    return BenchhandCelRuleScopeFileProvisional.model_validate(yaml.safe_load(text)).scopes


@pytest.fixture(scope="module")
def host() -> CelHost:
    slots = {ScopeSlot.gate_requirement: GATE, ScopeSlot.rigor: VERIFICATION}
    return CelHost(slots, declarations=_declarations())


def _program(host: CelHost, slot: ScopeSlot, expression: str) -> Program:
    result = host.check(slot, expression)
    assert result.program is not None, result.issues
    return host.program(result.program.scope, result.program)


def _decision(**change: object) -> dict[str, object]:
    decision: dict[str, object] = {
        "id": "DR-012",
        "kind": "gate",
        "title": "Provisional layout freeze of v3",
        "date": "2026-11-22",
        "status": "provisional",
        "gate": "layout_freeze",
        "stage": "layout",
        "version": "v3",
        "evidence": ["hw/checks/v3/assembly/result.json"],
    }
    return {**decision, **change}


def _row(**change: object) -> dict[str, object]:
    row = {
        "requirement": "REQ-001",
        "method": "T",
        "criteria": "travel",
        "result": "planned",
        "evidence": "e",
    }
    return {**row, **change}


def _bom(**change: object) -> dict[str, object]:
    bom: dict[str, object] = {
        "level": 1,
        "PN": "LMP-0001",
        "rev": "X1",
        "qty": 1,
        "title": "Base plate",
        "material": "PETG",
        "process": "fdm",
        "make_buy": "make",
        "supplier": None,
        "mass": 313,
    }
    return {**bom, **change}


class _Spy:
    """An expression that records each call and raises ``error`` when it has one."""

    def __init__(self, error: Exception | None = None) -> None:
        self.calls: list[Mapping[str, object]] = []
        self.error = error

    def eval(self, *, data: Mapping[str, object]) -> object:
        self.calls.append(data)
        if self.error is not None:
            raise self.error
        raise AssertionError("the spy has no result")


def _refusal(host: CelHost, program: Program, activation: Mapping[str, object]) -> EvalRefused:
    spy = _Spy()
    with pytest.raises(EvalRefused) as refused:
        host.eval(dataclasses.replace(program, expression=spy), activation)
    assert spy.calls == [], "the rule ran on a refused activation"
    return refused.value


# --- evaluation ---------------------------------------------------------------------------------------------


def test_eval_gives_the_output(host: CelHost) -> None:
    program = _program(host, ScopeSlot.gate_requirement, "decision.status == 'provisional'")

    assert host.eval(program, {"decision": _decision()}) == Evaluation(True, None)
    assert host.eval(program, {"decision": _decision(status="approved")}) == Evaluation(False, None)


def test_eval_gives_a_list_of_strings(host: CelHost) -> None:
    program = _program(host, ScopeSlot.rigor, "[row.requirement, bom.PN]")

    result = host.eval(program, {"row": _row(), "bom": _bom()})

    assert result == Evaluation(("REQ-001", "LMP-0001"), None)


def test_eval_refuses_a_program_of_another_profile(host: CelHost) -> None:
    program = _program(host, ScopeSlot.gate_requirement, "true")

    with pytest.raises(ProgramRefused):
        host.eval(dataclasses.replace(program, profile_digest="0" * 64), {"decision": _decision()})


# --- the activation (FR-027) ---------------------------------------------------------------------------------


def test_activation_invalid(host: CelHost) -> None:
    program = _program(host, ScopeSlot.gate_requirement, "decision.status == 'approved'")
    decision = _decision()
    del decision["title"]

    refused = _refusal(host, program, {"decision": decision})

    [finding] = refused.findings
    assert finding.code == ACTIVATION_INVALID
    assert finding.subject == GATE
    assert finding.message == "variable decision breaks its schema at /: it lacks title"


def test_activation_invalid_quotes_no_value(host: CelHost) -> None:
    program = _program(host, ScopeSlot.gate_requirement, "true")

    refused = _refusal(host, program, {"decision": _decision(status="secret-status-value")})

    [finding] = refused.findings
    assert finding.code == ACTIVATION_INVALID
    assert finding.message.startswith("variable decision breaks its schema at /")
    assert "secret-status-value" not in finding.message


def test_activation_invalid_field_outside_the_schema(host: CelHost) -> None:
    """A member the schema doesn't admit is refused before ``ParseDict``, which would drop it silently."""
    program = _program(host, ScopeSlot.gate_requirement, "true")

    refused = _refusal(host, program, {"decision": _decision(unexpected="x")})

    [finding] = refused.findings
    assert finding.code == ACTIVATION_INVALID
    assert finding.message.startswith("variable decision breaks its schema")


@pytest.mark.parametrize(
    ("activation", "message"),
    [
        ({}, "the activation has no variable decision"),
        (
            {"decision": _decision(), "other": 1},
            "the activation holds a variable the scope doesn't declare",
        ),
    ],
)
def test_activation_invalid_variables(host: CelHost, activation: dict[str, object], message: str) -> None:
    program = _program(host, ScopeSlot.gate_requirement, "true")

    refused = _refusal(host, program, activation)

    assert [(finding.code, finding.message) for finding in refused.findings] == [
        (ACTIVATION_INVALID, message)
    ]


def test_activation_invalid_without_a_declaration() -> None:
    bare = CelHost({ScopeSlot.gate_requirement: GATE})
    program = _program(bare, ScopeSlot.gate_requirement, "true")

    refused = _refusal(bare, program, {"decision": _decision()})

    [finding] = refused.findings
    assert finding.code == ACTIVATION_INVALID
    assert "no declaration" in finding.message


def test_two_variable_scope(host: CelHost) -> None:
    """Each variable is validated against its own schema node, before the projection drops ``row.evidence``."""
    program = _program(host, ScopeSlot.rigor, "[row.result, string(bom.qty)]")

    assert host.eval(program, {"row": _row(), "bom": _bom()}) == Evaluation(("planned", "1"), None)

    without_evidence = _row()
    del without_evidence["evidence"]
    [row_refusal] = _refusal(host, program, {"row": without_evidence, "bom": _bom()}).findings
    assert row_refusal.message == "variable row breaks its schema at /: it lacks evidence"

    without_pn = _bom()
    del without_pn["PN"]
    [bom_refusal] = _refusal(host, program, {"row": _row(), "bom": without_pn}).findings
    assert bom_refusal.code == ACTIVATION_INVALID
    assert bom_refusal.message == "variable bom breaks its schema at /: it lacks PN"

    swapped = _refusal(host, program, {"row": _bom(), "bom": _row()}).findings
    assert [finding.message.split(" breaks")[0] for finding in swapped] == ["variable row", "variable bom"]


# --- the numeric boundary (FR-051) ---------------------------------------------------------------------------


@pytest.fixture
def error_host(profiles: Path) -> CelHost:
    """A scope ``test.error`` whose variable ``error`` is ``provider/protocol``'s ``ErrorObject``, whose
    integer ``code`` has no bound, read as a message with an ``int64`` field ``code``."""
    file = descriptor_pb2.FileDescriptorProto(name="test/error.proto", package="test.error", syntax="proto3")
    message = file.message_type.add(name="ErrorObject")
    message.field.add(name="code", number=1, type=descriptor_pb2.FieldDescriptorProto.TYPE_INT64)
    message.field.add(name="message", number=2, type=descriptor_pb2.FieldDescriptorProto.TYPE_STRING)
    data = descriptor_pb2.FileDescriptorSet(file=[file]).SerializeToString()
    (profiles / "test.error.binpb").write_bytes(data)
    manifest: dict[str, Any] = json.loads((profiles / f"{GATE}.profile.json").read_text(encoding="utf-8"))
    manifest |= {
        "name": "test.error",
        "descriptor_set": {"file": "test.error.binpb", "sha256": hashlib.sha256(data).hexdigest()},
        "variables": [{"name": "error", "type": "test.error.ErrorObject"}],
    }
    (profiles / "test.error.profile.json").write_text(json.dumps(manifest), encoding="utf-8")
    variable = ScopeVariable.model_validate(
        {"name": "error", "schema": PROTOCOL_SCHEMA, "pointer": "/$defs/ErrorObject"}
    )
    declaration = ScopeDeclaration(
        name="test.error", slot=ScopeSlot.gate_requirement, variables=[variable], omit=[]
    )
    return CelHost({ScopeSlot.gate_requirement: "test.error"}, declarations=[declaration], profiles=profiles)


def _error(code: int) -> dict[str, object]:
    return {"code": code, "message": "m", "data": {"code": "internal-error"}}


@pytest.mark.parametrize("code", [2**63, -(2**63) - 1])
def test_unrepresentable(error_host: CelHost, code: int) -> None:
    program = _program(error_host, ScopeSlot.gate_requirement, "error.code != 0")

    refused = _refusal(error_host, program, {"error": _error(code)})

    [finding] = refused.findings
    assert finding.code == ACTIVATION_UNREPRESENTABLE
    assert finding.subject == "test.error"
    assert (
        finding.message == "variable error, field code, holds a number its field can't hold without rounding"
    )
    assert str(code) not in finding.message


@pytest.mark.parametrize("code", [2**63 - 1, -(2**63)])
def test_unrepresentable_boundary_is_held_exactly(error_host: CelHost, code: int) -> None:
    program = _program(error_host, ScopeSlot.gate_requirement, f"error.code == {code}")

    assert error_host.eval(program, {"error": _error(code)}) == Evaluation(True, None)


def test_unrepresentable_in_a_packaged_scope(host: CelHost) -> None:
    """``bom.qty`` is a schema-valid integer at 2^63, one past its int64 field."""
    program = _program(host, ScopeSlot.rigor, "[bom.PN]")

    refused = _refusal(host, program, {"row": _row(), "bom": _bom(qty=2**63)})

    [finding] = refused.findings
    assert finding.code == ACTIVATION_UNREPRESENTABLE
    assert finding.message.startswith("variable bom, field qty,")


def test_unrepresentable_double(host: CelHost) -> None:
    """An integer that a ``double`` field could hold only by rounding it is found, at its path."""
    bom = host.load(VERIFICATION).pool.FindMessageTypeByName("benchhand.contracts.record.bom_row.BomRow")

    assert unrepresentable_path(bom, {"mass": 2**53 + 1}) == "mass"
    assert unrepresentable_path(bom, {"mass": 2**53}) is None
    assert unrepresentable_path(bom, {"mass": 10**400}) == "mass"


# --- a failed evaluation (FR-028) ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("expression", "decision", "message"),
    [
        ("1 / (size(decision.evidence) - 1) == 0", _decision(), "the evaluation divided by zero"),
        (
            "{'other': true}[decision.id]",
            _decision(),
            "the evaluation read a map key that the map doesn't hold",
        ),
        ("dyn(decision.id) < dyn(1)", _decision(), "no overload of an operator takes the values it got"),
    ],
    ids=["division_by_zero", "missing_map_key", "type_mismatch"],
)
def test_eval_unknown(host: CelHost, expression: str, decision: dict[str, object], message: str) -> None:
    program = _program(host, ScopeSlot.gate_requirement, expression)

    result = host.eval(program, {"decision": decision})

    assert result.value is None
    assert result.unknown is not None
    assert (result.unknown.code, result.unknown.subject, result.unknown.message) == (
        EVAL_UNKNOWN,
        GATE,
        message,
    )
    assert "DR-012" not in result.unknown.message


def test_eval_unknown_iteration_budget(host: CelHost) -> None:
    """cel-expr-python's comprehension budget runs out on a list of ``flow.max_activation_entries`` entries,
    which the flow's activation bound admits."""
    program = _program(host, ScopeSlot.gate_requirement, "decision.evidence.all(e, e != '')")
    entries = DEFAULT_LIMITS.max_activation_entries
    fits = _decision(evidence=[f"hw/checks/{index}.json" for index in range(entries - 1)])
    at_bound = _decision(evidence=[f"hw/checks/{index}.json" for index in range(entries)])

    assert host.eval(program, {"decision": fits}) == Evaluation(True, None)
    result = host.eval(program, {"decision": at_bound})

    assert result.value is None
    assert result.unknown is not None
    assert (result.unknown.code, result.unknown.message) == (EVAL_UNKNOWN, ITERATION_BUDGET_MESSAGE)


def test_eval_unknown_wrong_output_type(host: CelHost) -> None:
    """A program whose output isn't its slot's type, such as a bundle's of another kind, is a failed evaluation,
    never a coerced value."""
    loaded = host.load(GATE)
    payload = loaded.env.compile("decision.id").serialize()
    program = host.program(GATE, _verified_bundle_program(GATE, loaded.profile_digest, payload))

    result = host.eval(program, {"decision": _decision()})

    assert result.value is None
    assert result.unknown is not None
    assert (result.unknown.code, result.unknown.message) == (EVAL_UNKNOWN, OUTPUT_TYPE_MESSAGE)


def test_eval_unknown_engine_exception(host: CelHost) -> None:
    """Any other exception the engine raises is a failed evaluation with a fixed message, never its text."""
    program = _program(host, ScopeSlot.gate_requirement, "true")
    spy = _Spy(RuntimeError("INTERNAL: something about DR-012"))

    result = host.eval(dataclasses.replace(program, expression=spy), {"decision": _decision()})

    assert len(spy.calls) == 1
    assert result.value is None
    assert result.unknown is not None
    assert (result.unknown.code, result.unknown.message) == (EVAL_UNKNOWN, EVAL_FAILED_MESSAGE)
