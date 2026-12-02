# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The chain wiring of spec 011 (FR-021, FR-056, SC-001; quickstart scenario 4): a synthetic read, write and
sync-or-job tool, loaded through the real registry and called through the real chain and dispatch, show each
of the six steps acting inbound, outbound in reverse and at commit, with pass-through steps. No record copy is
read and no server starts."""

from __future__ import annotations

from pathlib import Path

import pytest
from benchhand_contracts.models.envelope.envelope_schema import EnvelopeStatus
from benchhand_core.middleware import (
    ChainSlots,
    Envelope,
    RefusedArgument,
    RegistryRefused,
    Surface,
    ToolRegistry,
    findings,
)
from benchhand_core.middleware.registry import BODY_WITHOUT_DESCRIPTOR
from benchhand_core.record.finding import Finding, Severity
from middleware.conftest import encoded, write_registry

from .conftest import (
    JOB,
    TOOLS,
    WRITE,
    Log,
    context,
    ok_envelope,
    recording_chain,
    recording_steps,
    synthetic_descriptors,
)

INBOUND = [
    "validation.check",
    "policy.inbound",
    "audit.inbound",
    "provenance.inbound",
    "cache.inbound",
    "telemetry.inbound",
]
OUTBOUND_BEFORE_CUT = ["telemetry.outbound", "cache.outbound", "provenance.outbound"]
OUTBOUND_AFTER_CUT = ["audit.outbound", "policy.outbound", "validation.outbound"]
COMMIT = ["audit.commit", "telemetry.commit"]
ARGUMENTS = encoded({"value": "seed-7f3a"})


def refusal() -> Envelope:
    found = Finding(code="synthetic.refused", severity=Severity.error, path="benchhand.toml", message="no")
    return ok_envelope().model_copy(update={"status": EnvelopeStatus.error, "findings": [found]})


@pytest.mark.parametrize("tool", TOOLS)
def test_every_step_acts_on_every_tool_in_the_order_of_fr_021(
    registry: ToolRegistry, cut_log: Log, tool: str
) -> None:
    chain = recording_chain(registry, recording_steps(cut_log))

    result = chain.call(tool, ARGUMENTS, context())

    assert cut_log.events == [
        *INBOUND,
        f"body:{tool}",
        *OUTBOUND_BEFORE_CUT,
        "cut",
        *OUTBOUND_AFTER_CUT,
        *COMMIT,
    ]
    assert result.status is EnvelopeStatus.ok


@pytest.mark.parametrize("tool", TOOLS)
@pytest.mark.parametrize("step", ["policy", "cache"])
def test_a_refused_call_skips_the_later_inbound_steps_and_the_body_yet_every_step_acts_outbound(
    registry: ToolRegistry, cut_log: Log, step: str, tool: str
) -> None:
    chain = recording_chain(registry, recording_steps(cut_log, {step: refusal()}))

    result = chain.call(tool, ARGUMENTS, context())

    ended = INBOUND.index(f"{step}.inbound") + 1
    assert cut_log.events == [
        *INBOUND[:ended],
        *OUTBOUND_BEFORE_CUT,
        "cut",
        *OUTBOUND_AFTER_CUT,
        *COMMIT,
    ]
    assert result.status is EnvelopeStatus.error


def test_a_validation_refusal_skips_the_body_and_every_later_inbound_step(
    registry: ToolRegistry, cut_log: Log
) -> None:
    refused = (RefusedArgument(findings.VALIDATION_ARGUMENT_INVALID, "/value"),)
    steps = recording_steps(cut_log, {"validation": refusal()}, refused)

    result = recording_chain(registry, steps).call(WRITE, ARGUMENTS, context())

    assert cut_log.events == ["validation.check", *OUTBOUND_BEFORE_CUT, "cut", *OUTBOUND_AFTER_CUT, *COMMIT]
    assert result.status is EnvelopeStatus.error
    assert [f.code for f in result.findings] == ["synthetic.refused"]


@pytest.mark.parametrize(("tool", "raw"), [("synthetic.unknown", ARGUMENTS), (JOB, b"{not json")])
def test_a_dispatch_refusal_runs_no_inbound_step_and_no_body_yet_audit_and_telemetry_act(
    registry: ToolRegistry, cut_log: Log, tool: str, raw: bytes
) -> None:
    result = recording_chain(registry, recording_steps(cut_log)).call(tool, raw, context())

    assert cut_log.events == [*OUTBOUND_BEFORE_CUT, "cut", *OUTBOUND_AFTER_CUT, *COMMIT]
    assert result.status is EnvelopeStatus.error


@pytest.mark.parametrize("tool", TOOLS)
def test_the_registry_chain_with_empty_slots_runs_each_body(
    registry: ToolRegistry, log: Log, tool: str
) -> None:
    result = registry.chain(ChainSlots()).call(tool, encoded({}), context(Surface.debug))

    assert log.events == [f"body:{tool}"]
    assert result.status is EnvelopeStatus.ok


def test_a_registry_load_with_a_body_that_has_no_descriptor_is_refused(tmp_path: Path) -> None:
    folder = write_registry(tmp_path / "tools", *synthetic_descriptors())
    bodies = {name: lambda call: ok_envelope() for name in (*TOOLS, "synthetic.ghost")}

    with pytest.raises(RegistryRefused) as refused:
        ToolRegistry.load(bodies, defined_flags=set(), enabled_flags=set(), folder=folder)

    assert [(f.code, f.subject) for f in refused.value.findings] == [
        (BODY_WITHOUT_DESCRIPTOR, "synthetic.ghost")
    ]
