# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The chain wiring of spec 011 (FR-021, FR-056, SC-001; quickstart scenario 4): a synthetic read, write and
sync-or-job tool, loaded through the real registry and called through the real chain and dispatch, show each
of the six steps acting inbound, outbound in reverse and at commit, with pass-through steps. No record copy is
read and no server starts."""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from benchhand_contracts.models.common.finding_schema import BenchhandFinding
from benchhand_contracts.models.envelope.envelope_schema import EnvelopeStatus
from benchhand_core.middleware import (
    CallState,
    ChainSlots,
    Envelope,
    RefusedArgument,
    RegistryRefused,
    Surface,
    ToolRegistry,
    findings,
)
from benchhand_core.middleware.cache import CacheStep
from benchhand_core.middleware.registry import BODY_WITHOUT_DESCRIPTOR
from benchhand_core.record.finding import Finding, Severity
from middleware.conftest import encoded, write_registry

from .conftest import (
    JOB,
    READ,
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


@dataclass
class StandInCache:
    """A recording stand-in for the cache slot, which keeps a deep copy of each entry and returns a copy."""

    entry: Envelope | None = None
    lookups: int = 0
    stores: list[Envelope] = field(default_factory=list)

    def lookup(self, call: CallState) -> Envelope | None:
        self.lookups += 1
        return None if self.entry is None else copy.deepcopy(self.entry)

    def store(self, call: CallState) -> None:
        assert call.envelope is not None
        self.stores.append(copy.deepcopy(call.envelope))


@dataclass
class StandInTelemetry:
    seen: list[Envelope] = field(default_factory=list)

    def record(self, envelope: Envelope) -> None:
        self.seen.append(envelope)


class EditsInPlaceThenRaises:
    """A step that edits the call's envelope in place and then fails."""

    def inbound(self, call: CallState) -> Envelope | None:
        return None

    def outbound(self, call: CallState) -> None:
        assert call.envelope is not None
        call.envelope.findings.append(refusal().findings[0])
        call.envelope.warm = False
        raise RuntimeError("fails after editing in place")

    def commit(self, call: CallState) -> None:
        return None


def without_chain_warnings(result: Envelope) -> list[BenchhandFinding]:
    return [f for f in result.findings if not f.code.startswith("chain.")]


@pytest.mark.parametrize("tool", TOOLS)
def test_slots_with_stand_ins_give_the_envelopes_of_empty_slots(registry: ToolRegistry, tool: str) -> None:
    cache, telemetry = StandInCache(), StandInTelemetry()

    empty = registry.chain(ChainSlots()).call(tool, encoded({}), context(Surface.debug))
    filled = registry.chain(ChainSlots(cache=cache, telemetry=telemetry)).call(
        tool, encoded({}), context(Surface.debug)
    )

    assert filled == empty
    assert cache.lookups == 1
    assert len(cache.stores) == 1
    assert telemetry.seen == [empty]


@pytest.mark.parametrize(("tool", "raw"), [("synthetic.unknown", ARGUMENTS), (JOB, b"{not json")])
def test_slots_a_refused_call_never_reaches_the_cache(registry: ToolRegistry, tool: str, raw: bytes) -> None:
    cache, telemetry = StandInCache(), StandInTelemetry()

    result = registry.chain(ChainSlots(cache=cache, telemetry=telemetry)).call(tool, raw, context())

    assert result.status is EnvelopeStatus.error
    assert (cache.lookups, cache.stores) == (0, [])
    assert len(telemetry.seen) == 1  # telemetry still sees the refusal at commit


def test_slots_a_cache_hit_differs_from_its_miss_only_in_the_cached_flag(
    registry: ToolRegistry, log: Log
) -> None:
    cache = StandInCache()
    chain = registry.chain(ChainSlots(cache=cache))
    miss = chain.call(READ, encoded({}), context(Surface.debug))
    cache.entry = miss  # what a real cache fills once the stamp is known
    log.events.clear()

    hit = chain.call(READ, encoded({}), context(Surface.debug))

    assert log.events == []  # the body didn't run
    assert miss.provenance is not None
    assert hit.provenance is not None
    assert miss.provenance.cached is False
    assert hit.provenance.cached is True
    assert hit.provenance.model_dump() == miss.provenance.model_dump() | {"cached": True}
    assert hit.model_dump(exclude={"provenance", "findings"}) == miss.model_dump(
        exclude={"provenance", "findings"}
    )
    assert without_chain_warnings(hit) == without_chain_warnings(miss)


def test_slots_an_envelope_edited_in_place_by_a_failing_step_leaves_the_cached_entry_unchanged(
    registry: ToolRegistry, log: Log
) -> None:
    cache = StandInCache()
    steps = recording_steps(log)._replace(cache=CacheStep(cache), provenance=EditsInPlaceThenRaises())

    result = recording_chain(registry, steps).call(READ, ARGUMENTS, context())

    assert len(cache.stores) == 1
    assert cache.stores[0].findings == []
    assert cache.stores[0].warm is True
    assert result.warm is True  # the chain undid the failed step's edit too
