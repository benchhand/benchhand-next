# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""One exit code per envelope (spec 009, FR-005, FR-006; research R4), and the CLI-wide sweep behind SC-005 and
IR-085's no-traceback part: no command prints a traceback, and none exits 2 except for a usage or infrastructure error."""

from __future__ import annotations

import shutil
from collections.abc import Callable
from pathlib import Path

import pytest
import typer.main
from benchhand.cli import cli_app as app
from benchhand.cli import main
from benchhand.cli.edge import Edge
from benchhand.cli.exit_codes import exit_code
from benchhand.flags import RECORD_MIGRATION
from benchhand_contracts import Envelope
from benchhand_contracts.models.envelope.envelope_schema import EnvelopeStatus, Verdict
from openfeature.provider.in_memory_provider import InMemoryFlag, InMemoryProvider
from typer.testing import CliRunner

LAMP_ARM_HW = Path(__file__).resolve().parents[3] / "reference" / "examples" / "lamp-arm" / "hw"


def _finding(code: str) -> dict[str, str]:
    return {"code": code, "severity": "error", "subject": "x", "message": "a fixture finding"}


def _envelope(
    status: str, *, verdict: str | None = None, codes: tuple[str, ...] = (), job: bool = False
) -> Envelope:
    payload: dict[str, object] = {
        "status": status,
        "warm": True,
        "findings": [_finding(code) for code in codes],
        "next_actions": [{"tool": "x", "reason": "again", "needs_user": False}]
        if status == "refused"
        else [],
    }
    if status == "refused":
        payload["reason"] = "a fixture refusal"
    if verdict is not None:
        payload["verdict"] = verdict
    if job:
        payload["job"] = {
            "jobId": "job-1",
            "kind": "env/warm",
            "status": "running",
            "progress": {"fraction": None, "message": None},
            "resultPath": None,
            "logPath": "/tmp/job-1.log",
            "exitCode": None,
            "error": None,
            "createdAt": "2026-01-01T00:00:00Z",
            "startedAt": "2026-01-01T00:00:01Z",
            "finishedAt": None,
        }
    return Envelope.model_validate(payload)


ROWS = [
    pytest.param("ok", None, (), 0, id="ok-no-verdict"),
    pytest.param("ok", "pass", (), 0, id="ok-pass"),
    pytest.param("pending", None, (), 0, id="pending"),
    pytest.param("ok", "fail", (), 1, id="ok-fail"),
    pytest.param("ok", "unknown", (), 1, id="ok-unknown"),
    pytest.param("ok", "not_assessed", (), 1, id="ok-not-assessed"),
    pytest.param("refused", None, (), 1, id="refused"),
    pytest.param("error", None, ("tool.failed",), 1, id="error"),
    pytest.param("error", None, ("infra.fixture.down",), 2, id="error-infra-first"),
    pytest.param("error", None, ("tool.failed", "infra.fixture.down"), 1, id="error-infra-not-first"),
    pytest.param("error", None, ("infra.celcheck.missing",), 2, id="celcheck-missing"),
    pytest.param("error", None, ("infra.celcheck.version",), 2, id="celcheck-version"),
]


@pytest.mark.parametrize(("status", "verdict", "codes", "expected"), ROWS)
def test_each_fr006_row_exits_with_its_code(
    status: str, verdict: str | None, codes: tuple[str, ...], expected: int
) -> None:
    envelope = _envelope(status, verdict=verdict, codes=codes, job=status == "pending")
    assert exit_code(envelope) == expected


def test_infra_fixture_exits_2() -> None:
    """The Phase 3 stand-in for spec 010's provider start failure: an ``infra.`` finding first. Spec 010's own
    failure reaches this rule at its report boundary and is checked in Phase 4 (bhn-mol-rk7c.8)."""
    envelope = _envelope("error", codes=("infra.provider.fixture_start_failed", "provider.fixture_detail"))
    assert exit_code(envelope) == 2


def test_a_normal_tool_error_exits_1() -> None:
    assert exit_code(_envelope("error", codes=("record.invalid",))) == 1


def test_every_status_and_verdict_has_a_row() -> None:
    """A new status or verdict can't slip past the table unnoticed."""
    assert {EnvelopeStatus(row.values[0]) for row in ROWS} == set(EnvelopeStatus)
    assert {Verdict(row.values[1]) for row in ROWS if row.values[1]} == set(Verdict)


def test_the_envelope_has_no_exit_code_field() -> None:
    assert not [name for name in Envelope.model_fields if "exit" in name.lower()]
    assert "exit" not in str(Envelope.model_json_schema()["properties"]).lower()


Invoke = Callable[..., object]


def _invoke(make_edge: Callable[..., Edge], args: list[str]):  # noqa: ANN202
    flag = InMemoryFlag("on", {"on": True, "off": False})
    provider = InMemoryProvider({RECORD_MIGRATION.key: flag})
    edge = make_edge(args, provider=lambda: provider)
    return CliRunner().invoke(app, args, obj=edge)


def test_ir085_malformed_record_no_traceback(
    tmp_path: Path, make_edge: Callable[..., Edge], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A record whose product.yaml isn't valid YAML gives a named finding and exit 1, with no traceback."""
    shutil.copytree(LAMP_ARM_HW, tmp_path / "hw")
    (tmp_path / "hw" / "product.yaml").write_text("record_version: [unclosed\n")
    monkeypatch.chdir(tmp_path)
    result = _invoke(make_edge, ["record", "migrate", "hw"])
    assert result.exit_code == 1, result.output
    assert "Traceback" not in result.output
    assert "error record." in result.output
    assert "product.yaml" in result.output


def _leaf_commands() -> list[list[str]]:
    """The argument path of every registered leaf command."""
    paths: list[list[str]] = []

    def walk(command: object, path: list[str]) -> None:
        subs = getattr(command, "commands", None)
        if subs:
            for name, sub in subs.items():
                walk(sub, [*path, name])
        else:
            paths.append(path)

    walk(typer.main.get_command(app), [])
    return paths


MALFORMED = [
    [],
    ["--no-such-option"],
    ["\x00", "not/a/path"],
    ["--undo"],
    ["--apply", "--resume", "--undo", "x", "y"],
]


@pytest.fixture
def isolated_host(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A host that is all under ``tmp_path``: HOME, the XDG directories and the working directory, which holds a
    synthetic project. Nothing of the real user's configuration or state is read or written."""
    for name, folder in {
        "HOME": "home",
        "XDG_CONFIG_HOME": "xdg/config",
        "XDG_STATE_HOME": "xdg/state",
        "XDG_CACHE_HOME": "xdg/cache",
        "XDG_DATA_HOME": "xdg/data",
    }.items():
        (tmp_path / folder).mkdir(parents=True)
        monkeypatch.setenv(name, str(tmp_path / folder))
    project = tmp_path / "project"
    shutil.copytree(LAMP_ARM_HW, project / "hw")
    monkeypatch.chdir(project)
    return project


@pytest.mark.parametrize("path", _leaf_commands(), ids=" ".join)
@pytest.mark.parametrize("extra", MALFORMED, ids=lambda extra: " ".join(extra) or "no-args")
def test_sweep_no_traceback_and_exit_2_only_for_usage(
    path: list[str], extra: list[str], isolated_host: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Every registered command, given malformed input, ends cleanly through ``main()``: parsing the invocation,
    building the edge and running the command raise nothing, print no traceback, and exit 2 only through Click's
    usage error (a usage line or Typer's Error box) or the edge's own infrastructure refusal (FR-064)."""
    assert isolated_host.is_dir()
    code = 0
    try:
        main([*path, *extra])
    except SystemExit as leave:
        code = leave.code if isinstance(leave.code, int) else 1
    captured = capsys.readouterr()
    output = captured.out + captured.err
    assert "Traceback" not in output
    assert code in {0, 1, 2}, output
    if code == 2:
        assert "Usage:" in output or "─ Error ─" in output or output.startswith("error "), output


def test_the_sweep_sees_the_registered_commands() -> None:
    """The sweep can fail by vacuity: it must cover the commands registered today."""
    assert ["version"] in _leaf_commands()
    assert ["record", "migrate"] in _leaf_commands()
