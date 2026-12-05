# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""How the edge reports the configuration files it loaded to a call's provenance (spec 009, FR-058; spec 011,
FR-065): with the digest of the bytes the loader parsed, without reading an unchanged file again, and, when a
file changed after the parse, a ``cli.config_changed`` refusal whose stamp names only bytes the edge validated.

A synthetic tool whose body uses the configuration stands in for a product tool."""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Callable
from dataclasses import replace
from io import BufferedReader
from pathlib import Path
from types import TracebackType
from typing import Any

import pytest
import typer
from benchhand.cli import edge as edge_module
from benchhand.cli.edge import Edge, ProjectOption
from benchhand_contracts import schema_at
from benchhand_contracts.models.config.benchhand_schema import BenchhandConfig
from benchhand_contracts.models.envelope.envelope_schema import EnvelopeStatus
from benchhand_contracts.models.tool.descriptor_schema import (
    Access,
    BenchhandToolDescriptorProvisional,
    ExecutionMode,
    StageGateClass,
    ToolAnnotations,
)
from benchhand_contracts.models.tool.registry_schema import (
    BenchhandToolRegistryProvisional,
    ToolRegistryEntry,
)
from benchhand_core.config.load import ConfigPaths, LoadedConfig
from benchhand_core.middleware import CallState, Envelope, RunInputs, ToolBody, ToolReport
from benchhand_core.middleware import containment as containment_module
from benchhand_core.middleware import step as step_module
from benchhand_core.middleware.step import NO_PROVIDER_RAN

MakeEdge = Callable[..., Edge]

CONTRACTS = "https://benchhand.github.io/benchhand/contracts/"
NO_ARGUMENTS_ID = f"{CONTRACTS}tool/descriptor.schema.json#/$defs/NoArguments"
NO_PAYLOAD_ID = f"{CONTRACTS}tool/descriptor.schema.json#/$defs/NoPayload"
ENVELOPE_SCHEMA_ID = f"{CONTRACTS}envelope/envelope.schema.json"
TOOL = "synthetic.config"
USER_SETTINGS = b"# the user's settings\n"
PROJECT_SETTINGS = b"# the project's settings\n"
REPLACED = b"# replaced-while-running\n"

project_app = typer.Typer()


@project_app.command()
def where(project: ProjectOption = None) -> None:
    """A synthetic command that works on a project, so the edge reads its ``--project``."""


def _write_registry(folder: Path) -> Path:
    """A generated-registry folder holding the one read tool ``TOOL``, whose input contract is ``NoArguments``."""
    folder.mkdir()
    descriptor = BenchhandToolDescriptorProvisional(
        name=TOOL,
        title=TOOL,
        description="A synthetic tool that uses the configuration.",
        access=Access.read,
        stage_gate_class=StageGateClass.none,
        execution_mode=ExecutionMode.sync,
        phase=2,
        annotations=ToolAnnotations(read_only=True, destructive=False, idempotent=True, open_world=False),
    )
    entry = ToolRegistryEntry.model_validate(
        {
            "descriptor": descriptor.model_dump(mode="json", exclude_none=True),
            "input": {"id": NO_ARGUMENTS_ID, "version": "0.1.0"},
            "payload": {"id": NO_PAYLOAD_ID, "version": "0.1.0"},
            "input_schema": f"{TOOL}.input.schema.json",
            "output_schema": f"{TOOL}.output.schema.json",
        }
    )
    registry = BenchhandToolRegistryProvisional(tools=[entry])
    (folder / "registry.json").write_text(registry.model_dump_json(exclude_none=True))
    input_schema = {
        "$id": f"{CONTRACTS}tools/{TOOL}.input.schema.json",
        "x-version": "0.1.0",
        "x-contract": {"id": NO_ARGUMENTS_ID, "version": "0.1.0"},
        "properties": {"value": {}},
    }
    (folder / entry.input_schema).write_text(json.dumps(input_schema))
    output_schema = {
        "$id": f"{CONTRACTS}tools/{TOOL}.output.schema.json",
        "x-version": "0.1.0",
        "x-contract": {"id": ENVELOPE_SCHEMA_ID, "version": schema_at(ENVELOPE_SCHEMA_ID)["x-version"]},
        "x-payload": {"id": NO_PAYLOAD_ID, "version": "0.1.0"},
        "properties": {"payload": {}},
    }
    (folder / entry.output_schema).write_text(json.dumps(output_schema))
    return folder


def _body(ran: list[bool]) -> Callable[[RunInputs], ToolBody]:
    """A body that reports the configuration and returns its refusal, if any; it notes when it goes on."""

    def factory(inputs: RunInputs) -> ToolBody:
        def body(call: CallState) -> Envelope:
            refused = inputs.report_config(call)
            if refused is not None:
                return refused
            ran.append(True)
            return Envelope(
                status=EnvelopeStatus.ok, warm=True, warm_reason=NO_PROVIDER_RAN, findings=[], next_actions=[]
            )

        return body

    return factory


@pytest.fixture
def reads(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    """Each read of an input through the call's report, by method and file name: the edge's second reads."""
    seen: list[tuple[str, str]] = []
    for name in ("open_input", "read_input_matching"):
        original = getattr(ToolReport, name)

        def spy(self: ToolReport, path: Any, *rest: Any, _name: str = name, _original: Any = original) -> Any:
            seen.append((_name, Path(path).name))
            return _original(self, path, *rest)

        monkeypatch.setattr(ToolReport, name, spy)
    return seen


def _edge(make_edge: MakeEdge, tmp_path: Path, argv: list[str], ran: list[bool]) -> Edge:
    return make_edge(
        argv, app=project_app, bodies={TOOL: _body(ran)}, registry_folder=_write_registry(tmp_path / "tools")
    )


def _stamp(envelope: Envelope) -> list[dict[str, Any]]:
    assert envelope.provenance is not None
    return [item.model_dump(mode="json", exclude_none=True) for item in envelope.provenance.inputs]


def _entry(root: str | None, data: bytes) -> dict[str, str]:
    entry = {"path": "benchhand.toml", "sha256": hashlib.sha256(data).hexdigest()}
    return entry if root is None else {"root": root, **entry}


def _project(tmp_path: Path) -> Path:
    project = tmp_path / "project"
    (project / "design").mkdir(parents=True)
    (project / "benchhand.toml").write_bytes(PROJECT_SETTINGS)
    return project


def test_a_project_call_reports_each_config_file_with_the_loader_s_digest_and_reads_neither_again(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    make_edge: MakeEdge,
    user_config_dir: Path,
    reads: list[tuple[str, str]],
) -> None:
    (user_config_dir / "benchhand.toml").write_bytes(USER_SETTINGS)
    _project(tmp_path)
    monkeypatch.chdir(tmp_path)
    ran: list[bool] = []
    edge = _edge(make_edge, tmp_path, ["--project", "project"], ran)
    envelope = edge.call(TOOL, b"{}")
    assert envelope.status is EnvelopeStatus.ok, envelope.findings
    assert ran == [True]
    assert _stamp(envelope) == [_entry(None, PROJECT_SETTINGS), _entry("user-config", USER_SETTINGS)]
    assert {item["sha256"] for item in _stamp(envelope)} == {read.sha256 for read in edge.loaded.reads}
    assert reads == [], "an unchanged file is not read again"


def test_a_no_project_call_reports_the_user_file_with_the_loader_s_digest_and_reads_it_not_again(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    make_edge: MakeEdge,
    user_config_dir: Path,
    reads: list[tuple[str, str]],
) -> None:
    (user_config_dir / "benchhand.toml").write_bytes(USER_SETTINGS)
    monkeypatch.chdir(tmp_path)
    ran: list[bool] = []
    edge = _edge(make_edge, tmp_path, [], ran)
    [read] = edge.loaded.reads
    envelope = edge.call(TOOL, b"{}")
    assert envelope.status is EnvelopeStatus.ok, envelope.findings
    assert ran == [True]
    assert _stamp(envelope) == [{"root": "user-config", "path": "benchhand.toml", "sha256": read.sha256}]
    assert reads == [], "an unchanged file is not read again"


def test_a_file_touched_after_the_parse_is_confirmed_by_its_bytes_and_reported_with_the_loader_s_digest(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    make_edge: MakeEdge,
    user_config_dir: Path,
    reads: list[tuple[str, str]],
) -> None:
    """A stat that changed says only that the file may have; the edge checks its bytes, and the same bytes go on."""
    file = user_config_dir / "benchhand.toml"
    file.write_bytes(USER_SETTINGS)
    monkeypatch.chdir(tmp_path)
    ran: list[bool] = []
    edge = _edge(make_edge, tmp_path, [], ran)
    loaded = file.stat()
    os.utime(file, ns=(loaded.st_atime_ns, loaded.st_mtime_ns + 1_000_000_000))
    envelope = edge.call(TOOL, b"{}")
    assert envelope.status is EnvelopeStatus.ok, envelope.findings
    assert ran == [True]
    assert _stamp(envelope) == [_entry("user-config", USER_SETTINGS)]
    assert reads == [("read_input_matching", "benchhand.toml")]


def test_a_file_replaced_after_the_parse_refuses_the_call_with_a_stamp_of_only_the_validated_bytes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    make_edge: MakeEdge,
    user_config_dir: Path,
    reads: list[tuple[str, str]],
) -> None:
    """The user file is reported first and is unchanged; the project file is then replaced the way an editor
    saves. The refusal's stamp names the user file's validated bytes and nothing of the replacement's."""
    (user_config_dir / "benchhand.toml").write_bytes(USER_SETTINGS)
    project = _project(tmp_path)
    monkeypatch.chdir(tmp_path)
    ran: list[bool] = []
    edge = _edge(make_edge, tmp_path, ["--project", "project"], ran)
    staged = project / "staged.toml"
    staged.write_bytes(REPLACED)
    staged.replace(project / "benchhand.toml")
    envelope = edge.call(TOOL, b"{}")
    assert envelope.status is EnvelopeStatus.refused
    assert ran == [], "the body did not go on"
    [finding] = envelope.findings
    assert (finding.code, finding.message) == (
        "cli.config_changed",
        "a configuration file changed while the command ran; run it again",
    )
    [again] = envelope.next_actions
    assert (again.tool, again.reason, again.needs_user) == (TOOL, "run it again", False)
    assert _stamp(envelope) == [_entry("user-config", USER_SETTINGS)]
    assert reads == [("read_input_matching", "benchhand.toml")]
    shown = envelope.model_dump_json()
    assert hashlib.sha256(REPLACED).hexdigest() not in shown
    assert str(tmp_path) not in shown and "replaced-while-running" not in shown


def test_a_file_replaced_after_the_loader_read_it_but_before_the_edge_was_built_refuses_the_call(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    make_edge: MakeEdge,
    user_config_dir: Path,
    reads: list[tuple[str, str]],
) -> None:
    """The identity is the loader's own descriptor's, so a file renamed over the one read, before anything else
    of the edge is built, is caught at the call (review r1, P1-1)."""
    file = user_config_dir / "benchhand.toml"
    file.write_bytes(USER_SETTINGS)
    monkeypatch.chdir(tmp_path)
    load = edge_module.load_config

    def load_then_replace(paths: ConfigPaths, **options: Any) -> LoadedConfig[BenchhandConfig]:
        loaded = load(paths, **options)
        staged = user_config_dir / "staged.toml"
        staged.write_bytes(REPLACED)
        staged.replace(file)
        return loaded

    monkeypatch.setattr(edge_module, "load_config", load_then_replace)
    ran: list[bool] = []
    edge = _edge(make_edge, tmp_path, [], ran)
    envelope = edge.call(TOOL, b"{}")
    assert envelope.status is EnvelopeStatus.refused
    assert [finding.code for finding in envelope.findings] == ["cli.config_changed"]
    assert ran == [], "the body did not go on"
    assert _stamp(envelope) == []
    assert reads == [("read_input_matching", "benchhand.toml")]


def test_an_unchanged_config_link_inside_its_root_is_reported_at_its_target_and_not_read_again(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    make_edge: MakeEdge,
    user_config_dir: Path,
    reads: list[tuple[str, str]],
) -> None:
    """The stamp names the file where the containment walk finds it, the link's target (review r1, P1-2)."""
    (user_config_dir / "settings.toml").write_bytes(USER_SETTINGS)
    (user_config_dir / "benchhand.toml").symlink_to("settings.toml")
    monkeypatch.chdir(tmp_path)
    ran: list[bool] = []
    edge = _edge(make_edge, tmp_path, [], ran)
    envelope = edge.call(TOOL, b"{}")
    assert envelope.status is EnvelopeStatus.ok, envelope.findings
    assert ran == [True]
    digest = hashlib.sha256(USER_SETTINGS).hexdigest()
    assert _stamp(envelope) == [{"root": "user-config", "path": "settings.toml", "sha256": digest}]
    assert reads == [], "an unchanged file is not read again"


class _RetargetOnClose:
    """A contained handle that runs ``then`` as it closes, after every use of its descriptor."""

    def __init__(self, inner: BufferedReader, then: Callable[[], None]) -> None:
        self._inner, self._then = inner, then

    def fileno(self) -> int:
        return self._inner.fileno()

    def read(self, size: int = -1) -> bytes:
        return self._inner.read(size)

    def close(self) -> None:
        self._inner.close()
        self._then()

    def __enter__(self) -> _RetargetOnClose:
        return self

    def __exit__(self, *_exc: type[BaseException] | BaseException | TracebackType | None) -> None:
        self.close()


def test_a_config_link_retargeted_after_its_contained_open_is_reported_from_that_one_open(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    make_edge: MakeEdge,
    user_config_dir: Path,
    reads: list[tuple[str, str]],
) -> None:
    """The fast path opens the file once and checks the identity and registers the place on that one descriptor,
    so a link pointed at an identical copy, its old target removed, as that descriptor closes changes nothing.
    Two opens would find the old target gone and refuse the call unchecked (review r2, P2-1)."""
    (user_config_dir / "settings.toml").write_bytes(USER_SETTINGS)
    link = user_config_dir / "benchhand.toml"
    link.symlink_to("settings.toml")
    monkeypatch.chdir(tmp_path)
    ran: list[bool] = []
    edge = _edge(make_edge, tmp_path, [], ran)
    original = containment_module.open_contained
    opens: list[str] = []

    def retarget() -> None:
        (user_config_dir / "copy.toml").write_bytes(USER_SETTINGS)
        link.unlink()
        link.symlink_to("copy.toml")
        (user_config_dir / "settings.toml").unlink()

    def open_then_retarget(reported: Any, context: Any) -> Any:
        contained = original(reported, context)
        opens.append(Path(reported).name)
        if len(opens) == 1:
            return replace(contained, handle=_RetargetOnClose(contained.handle, retarget))
        return contained

    monkeypatch.setattr(containment_module, "open_contained", open_then_retarget)
    monkeypatch.setattr(step_module, "open_contained", open_then_retarget)
    envelope = edge.call(TOOL, b"{}")
    assert envelope.status is EnvelopeStatus.ok, envelope.findings
    assert ran == [True]
    assert opens == ["benchhand.toml"], "one contained open"
    digest = hashlib.sha256(USER_SETTINGS).hexdigest()
    assert _stamp(envelope) == [{"root": "user-config", "path": "settings.toml", "sha256": digest}]
    assert reads == [], "an unchanged file is not read again"


def test_a_user_config_folder_inside_the_project_is_reported_under_the_project_and_not_read_again(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    make_edge: MakeEdge,
    user_config_dir: Path,
    reads: list[tuple[str, str]],
) -> None:
    """Where roots nest, the project names the file first, as the containment walk does (review r1, P1-2)."""
    (tmp_path / "design").mkdir()
    (tmp_path / "benchhand.toml").write_bytes(PROJECT_SETTINGS)
    (user_config_dir / "benchhand.toml").write_bytes(USER_SETTINGS)
    monkeypatch.chdir(tmp_path)
    ran: list[bool] = []
    edge = _edge(make_edge, tmp_path, [], ran)
    envelope = edge.call(TOOL, b"{}")
    assert envelope.status is EnvelopeStatus.ok, envelope.findings
    assert ran == [True]
    assert _stamp(envelope) == [
        _entry(None, PROJECT_SETTINGS),
        {
            "path": f"{user_config_dir.name}/benchhand.toml",
            "sha256": hashlib.sha256(USER_SETTINGS).hexdigest(),
        },
    ]
    assert reads == [], "an unchanged file is not read again"
