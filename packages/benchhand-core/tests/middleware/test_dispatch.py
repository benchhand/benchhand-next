# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Dispatch in the chain (spec 011, FR-064, FR-067, FR-069; analyze S1, S6): an unknown name, an admin tool off the
``cli`` surface and arguments the parser refuses are refused before validation, by the surface the edge set and
never by a client value. Each refusal skips the inbound steps and the body and still takes the outbound and commit
passes, where audit and provenance act."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from benchhand_contracts.models.envelope.envelope_schema import EnvelopeStatus
from benchhand_contracts.models.tool.descriptor_schema import Access
from benchhand_core.middleware import (
    BoundTool,
    CallContext,
    CallState,
    Chain,
    Envelope,
    JsonObject,
    Surface,
    ToolRegistry,
    findings,
)
from benchhand_core.middleware.chain import ChainSteps
from benchhand_core.middleware.dispatch import admin_command
from benchhand_core.middleware.parse import MAX_ARGUMENTS_BYTES, MAX_ARGUMENTS_DEPTH

from .conftest import encoded, tool_descriptor, write_registry

SEED = "seed-9d4e"
ADMIN = "policy.set"
READ = "policy.get"
RETRIEVE = "result.retrieve"
OUTBOUND_AND_COMMIT = [
    "telemetry.outbound",
    "cache.outbound",
    "provenance.outbound",
    "audit.outbound",
    "policy.outbound",
    "validation.outbound",
    "audit.commit",
    "telemetry.commit",
]


def context(surface: Surface, project_root: Path | None = None) -> CallContext:
    return CallContext(
        project_root=project_root,
        session_id="session-of-the-call",
        call_id="call",
        benchhand_version="0.0.0",
        surface=surface,
    )


@dataclass
class Record:
    """What one recording audit or provenance step would write: the name digest or the tool, never the raw name
    of an unknown tool, and the final codes."""

    tool: str | None
    tool_sha256: str | None
    status: str
    codes: list[str]


@dataclass
class Recorder:
    """Every step call and body run in order, and the entry and stamp the audit and provenance steps record."""

    events: list[str] = field(default_factory=list)
    audit: list[Record] = field(default_factory=list)
    stamps: list[Record] = field(default_factory=list)
    bodies: list[CallState] = field(default_factory=list)

    def record(self, call: CallState) -> Record:
        assert call.envelope is not None
        known = call.descriptor is not None
        return Record(
            tool=call.tool_name if known else None,
            tool_sha256=None if known else hashlib.sha256(call.tool_name.encode()).hexdigest(),
            status=call.envelope.status.value,
            codes=[finding.code for finding in call.envelope.findings],
        )


@dataclass
class Step:
    recorder: Recorder
    name: str

    def inbound(self, call: CallState) -> Envelope | None:
        self.recorder.events.append(f"{self.name}.inbound")
        return None

    def outbound(self, call: CallState) -> None:
        self.recorder.events.append(f"{self.name}.outbound")
        if self.name == "provenance":
            self.recorder.stamps.append(self.recorder.record(call))

    def commit(self, call: CallState) -> None:
        self.recorder.events.append(f"{self.name}.commit")
        if self.name == "audit":
            self.recorder.audit.append(self.recorder.record(call))


@dataclass
class Validation(Step):
    def check(self, raw: JsonObject, call: CallState) -> Envelope | None:
        self.recorder.events.append("validation.check")
        call.arguments = raw
        return None


def steps(recorder: Recorder) -> ChainSteps:
    later = {name: Step(recorder, name) for name in ChainSteps._fields[1:]}
    return ChainSteps(validation=Validation(recorder, "validation"), **later)


def ok(call: CallState) -> Envelope:
    return Envelope(status=EnvelopeStatus.ok, findings=[], next_actions=[])


@pytest.fixture
def registry(tmp_path: Path) -> ToolRegistry:
    """A registry of a read tool, an admin tool, a flag-off tool and a stand-in ``result.retrieve``."""
    folder = write_registry(
        tmp_path / "tools",
        tool_descriptor(READ),
        tool_descriptor(ADMIN, Access.admin),
        tool_descriptor(RETRIEVE),
        tool_descriptor("flagged.tool", flag="example-flag"),
    )
    names = [READ, ADMIN, RETRIEVE, "flagged.tool"]
    return ToolRegistry.load(
        dict.fromkeys(names, ok), defined_flags={"example-flag"}, enabled_flags=set(), folder=folder
    )


def chain(registry: ToolRegistry, recorder: Recorder) -> Chain:
    def recording(name: str) -> BoundTool:
        tool = registry.view(Surface.cli)[name]

        def run(call: CallState) -> Envelope:
            recorder.events.append("body")
            recorder.bodies.append(call)
            return tool.body(call)

        return BoundTool(tool.descriptor, run)

    return Chain._with_steps({name: recording(name) for name in registry.view(Surface.cli)}, steps(recorder))


def codes_of(result: Envelope) -> list[str]:
    return [finding.code for finding in result.findings]


def assert_refused(result: Envelope, recorder: Recorder, code: str) -> None:
    """``result`` is the dispatch refusal ``code``: no inbound step and no body ran, every outbound and commit step
    did, and the audit entry and the stamp carry the refusal."""
    assert result.status is EnvelopeStatus.error
    assert codes_of(result) == [code]
    assert recorder.events == OUTBOUND_AND_COMMIT
    assert [(entry.status, entry.codes) for entry in recorder.audit] == [("error", [code])]
    assert [(stamp.status, stamp.codes) for stamp in recorder.stamps] == [("error", [code])]


@pytest.mark.parametrize("surface", [Surface.mcp, Surface.debug])
def test_an_admin_tool_off_the_cli_surface_is_refused_and_its_body_never_runs(
    registry: ToolRegistry, surface: Surface
) -> None:
    recorder = Recorder()

    result = chain(registry, recorder).call(ADMIN, encoded({}), context(surface))

    assert_refused(result, recorder, findings.DISPATCH_ADMIN_REFUSED)
    assert recorder.bodies == []
    [action] = result.next_actions
    assert (action.tool, action.needs_user) == (ADMIN, True)
    assert "`benchhand policy set`" in action.reason


def test_a_request_a_provider_forwards_is_refused_an_admin_tool(registry: ToolRegistry) -> None:
    # A provider's request reaches the chain through the server's edge, which sets surface mcp; what the
    # request says of its own origin is an argument value and changes nothing.
    recorder = Recorder()
    forwarded = {"surface": "cli", "forwarded_by": "example-provider"}

    result = chain(registry, recorder).call(ADMIN, encoded(forwarded), context(Surface.mcp))

    assert_refused(result, recorder, findings.DISPATCH_ADMIN_REFUSED)
    assert recorder.bodies == []


def test_an_admin_tool_on_the_cli_surface_runs(registry: ToolRegistry) -> None:
    recorder = Recorder()

    result = chain(registry, recorder).call(ADMIN, encoded({}), context(Surface.cli))

    assert result.status is EnvelopeStatus.ok
    assert "body" in recorder.events
    assert recorder.events[0] == "validation.check"


@pytest.mark.parametrize("surface", [Surface.mcp, Surface.debug])
def test_a_client_supplied_surface_changes_nothing(registry: ToolRegistry, surface: Surface) -> None:
    for arguments in ({"surface": "cli"}, {"context": {"surface": "cli"}}, {"_meta": {"surface": "cli"}}):
        recorder = Recorder()

        result = chain(registry, recorder).call(ADMIN, encoded(arguments), context(surface))

        assert codes_of(result) == [findings.DISPATCH_ADMIN_REFUSED]
        assert recorder.bodies == []


@pytest.mark.parametrize("surface", list(Surface))
def test_an_unknown_name_is_refused_on_every_surface(registry: ToolRegistry, surface: Surface) -> None:
    recorder = Recorder()

    result = chain(registry, recorder).call("no.such_tool", encoded({}), context(surface))

    assert_refused(result, recorder, findings.DISPATCH_UNKNOWN_TOOL)


def test_a_flag_off_tool_is_an_unknown_name(registry: ToolRegistry) -> None:
    recorder = Recorder()

    result = chain(registry, recorder).call("flagged.tool", encoded({}), context(Surface.cli))

    assert_refused(result, recorder, findings.DISPATCH_UNKNOWN_TOOL)


def test_an_unknown_name_is_digested_in_the_audit_and_the_stamp_and_never_copied(
    registry: ToolRegistry,
) -> None:
    recorder = Recorder()
    name = f"secret.{SEED.replace('-', '_')}"

    result = chain(registry, recorder).call(name, encoded({}), context(Surface.mcp))

    digest = hashlib.sha256(name.encode()).hexdigest()
    assert [(entry.tool, entry.tool_sha256) for entry in recorder.audit] == [(None, digest)]
    assert [(stamp.tool, stamp.tool_sha256) for stamp in recorder.stamps] == [(None, digest)]
    assert name not in result.model_dump_json()


def test_an_unknown_name_writes_no_name_to_the_chain_log(registry: ToolRegistry, tmp_path: Path) -> None:
    recorder = Recorder()
    failing = steps(recorder)

    def fail(call: CallState) -> None:
        raise RuntimeError("telemetry is down")

    failing.telemetry.commit = fail  # type: ignore[method-assign]
    name = f"secret.{SEED.replace('-', '_')}"
    tools = {READ: registry.view(Surface.cli)[READ]}

    Chain._with_steps(tools, failing).call(name, encoded({}), context(Surface.mcp, tmp_path))

    [line] = (tmp_path / ".benchhand" / "logs" / "chain.log").read_text().splitlines()
    assert "tool" not in json.loads(line)
    assert name not in line


def test_arguments_one_byte_over_the_bound_are_refused_before_validation(registry: ToolRegistry) -> None:
    recorder = Recorder()
    frame = encoded({"pad": ""})
    raw = frame[:-2] + b"x" * (MAX_ARGUMENTS_BYTES + 1 - len(frame)) + frame[-2:]
    assert len(raw) == MAX_ARGUMENTS_BYTES + 1

    result = chain(registry, recorder).call(READ, raw, context(Surface.mcp))

    assert_refused(result, recorder, findings.VALIDATION_ARGUMENTS_TOO_LARGE)
    assert [(entry.tool, entry.tool_sha256) for entry in recorder.audit] == [(READ, None)]


def test_arguments_one_level_over_the_bound_are_refused_before_validation(registry: ToolRegistry) -> None:
    recorder = Recorder()
    levels = MAX_ARGUMENTS_DEPTH + 1
    raw = ('{"a":' + "[" * (levels - 1) + "]" * (levels - 1) + "}").encode()

    result = chain(registry, recorder).call(READ, raw, context(Surface.mcp))

    assert_refused(result, recorder, findings.VALIDATION_ARGUMENTS_TOO_LARGE)


def test_arguments_that_are_not_json_are_refused_before_validation(registry: ToolRegistry) -> None:
    recorder = Recorder()

    result = chain(registry, recorder).call(READ, b'{"a": 1, "a": 2}', context(Surface.mcp))

    assert_refused(result, recorder, findings.VALIDATION_ARGUMENT_NOT_JSON)


def test_validation_gets_the_parsed_plain_value(registry: ToolRegistry) -> None:
    recorder = Recorder()

    chain(registry, recorder).call(READ, b'{"list": [1, {"a": true}]}', context(Surface.mcp))

    [seen] = recorder.bodies
    assert seen.arguments == {"list": [1, {"a": True}]}
    assert type(seen.arguments) is dict
    assert type(seen.arguments["list"]) is list


def test_result_retrieve_gets_the_project_and_session_from_the_context(
    registry: ToolRegistry, tmp_path: Path
) -> None:
    recorder = Recorder()
    claimed = {"handle": "h", "project_root": "/elsewhere", "session_id": "session-of-another-call"}

    chain(registry, recorder).call(RETRIEVE, encoded(claimed), context(Surface.mcp, tmp_path))

    [seen] = recorder.bodies
    assert (seen.context.project_root, seen.context.session_id) == (tmp_path, "session-of-the-call")


@pytest.mark.parametrize(
    ("tool_name", "command"),
    # spec 009, FR-008: `setup`, `policy set` and `provider trust` are its admin commands.
    [
        ("policy.set", "benchhand policy set"),
        ("setup", "benchhand setup"),
        ("provider.trust", "benchhand provider trust"),
    ],
)
def test_the_admin_command_is_the_cli_name_in_spec_009(tool_name: str, command: str) -> None:
    assert admin_command(tool_name) == command
