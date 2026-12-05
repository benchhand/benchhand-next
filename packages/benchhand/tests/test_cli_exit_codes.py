# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""One exit code per envelope (spec 009, FR-005, FR-006; research R4), and the CLI-wide sweep behind SC-005 and
IR-085's no-traceback part: no command prints a traceback, and none exits 2 except for a usage or infrastructure error."""

from __future__ import annotations

import os
import shutil
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import NamedTuple

import pytest
import typer.main
from benchhand import cli as cli_package
from benchhand.cli import cli_app as app
from benchhand.cli import edge as edge_module
from benchhand.cli import main
from benchhand.cli.edge import REGISTRY_UNREADABLE, Edge, Host
from benchhand.cli.exit_codes import exit_code
from benchhand.flags import RECORD_MIGRATION
from benchhand_contracts import Envelope
from benchhand_contracts.models.envelope.envelope_schema import EnvelopeStatus, Verdict
from benchhand_core.config.limits import (
    REGISTRY,
    SETTINGS_LIMIT_NOT_APPLIED,
    SETTINGS_LIMIT_OUT_OF_RANGE,
    SETTINGS_LIMIT_PROJECT_RAISE,
)
from benchhand_core.middleware.registry import REGISTRY_FILE
from openfeature.provider.in_memory_provider import InMemoryFlag, InMemoryProvider
from platformdirs import user_config_path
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


USAGE = 2
REFUSED = 1
OK = 0
SWEEP = [
    # (command, extra arguments, exit code, text the output must hold). A usage error holds Click's message;
    # the migrate rows with a message from app.py reach record_migrate's own argument checks, past the flag.
    (["version"], [], OK, "0."),
    (["version"], ["--no-such-option"], USAGE, "No such option"),
    (["version"], ["\x00", "not/a/path"], USAGE, "unexpected extra argument"),
    (["version"], ["--undo"], USAGE, "No such option"),
    (["version"], ["--apply", "--resume", "--undo", "x", "y"], USAGE, "No such option"),
    (["record", "migrate"], [], USAGE, "expected the project's hw/ directory"),
    (["record", "migrate"], ["--no-such-option"], USAGE, "No such option"),
    (["record", "migrate"], ["\x00", "not/a/path"], USAGE, "embedded null character"),
    (["record", "migrate"], ["--undo"], USAGE, "requires an argument"),
    (["record", "migrate"], ["--apply", "--resume", "--undo", "x", "y"], USAGE, "takes no HW"),
    (["record", "migrate"], ["--resume", "hw"], REFUSED, "error migrate.deprecated hw"),
    (["record", "migrate"], ["--undo", "x", "hw"], USAGE, "takes no HW, --apply or --resume"),
    (["record", "migrate"], ["not-hw"], USAGE, "expected the project's hw/ directory"),
]


@pytest.fixture
def isolated_host(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A host that is all under ``tmp_path``: HOME, the XDG directories and the working directory, which holds a
    synthetic project. Nothing of the real user's configuration or state is read or written. The record-migration
    flag is on, through the flag provider the edge reads its flags from (the shipped flags.yaml has it off), so
    ``record migrate`` reaches its argument checks."""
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
    (project / "design").mkdir()  # the record folder marks the project (spec 003, FR-001)
    monkeypatch.chdir(project)
    provider = InMemoryProvider({RECORD_MIGRATION.key: InMemoryFlag("on", {"on": True, "off": False})})
    monkeypatch.setattr(edge_module, "file_provider", lambda: provider)
    return project


def _run_main(args: list[str], capsys: pytest.CaptureFixture[str]) -> tuple[int, str]:
    """The exit code and the combined output of ``main(args)``."""
    code, out, err = _run_main_split(args, capsys)
    return code, out + err


def _run_main_split(args: list[str], capsys: pytest.CaptureFixture[str]) -> tuple[int, str, str]:
    """The exit code, stdout and stderr of ``main(args)``, kept apart."""
    code = 0
    try:
        main(args)
    except SystemExit as leave:
        code = leave.code if isinstance(leave.code, int) else 1
    captured = capsys.readouterr()
    return code, captured.out, captured.err


@pytest.mark.parametrize("row", SWEEP, ids=[" ".join([*path, *extra]) for path, extra, _, _ in SWEEP])
def test_sweep_each_row_ends_with_its_outcome(
    row: tuple[list[str], list[str], int, str], isolated_host: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Every registered command, given malformed input, ends cleanly through ``main()`` with the outcome the row
    names: parsing the invocation, building the edge and running the command raise nothing, print no traceback,
    and exit 2 only as Click's usage error. A row that ends otherwise, such as an edge that couldn't be built
    (``error `` and exit 2) or a disabled command (exit 1), fails here."""
    path, extra, expected, text = row
    assert isolated_host.is_dir()
    code, output = _run_main([*path, *extra], capsys)
    assert "Traceback" not in output
    assert code == expected, output
    assert text in output, output
    if expected == USAGE:
        assert "Usage:" in output or "─ Error ─" in output, output
        assert not output.startswith("error "), output


@pytest.mark.parametrize(
    "registry",
    [pytest.param(None, id="missing"), pytest.param("{not json", id="malformed")],
)
def test_an_unreadable_registry_is_an_infrastructure_refusal(
    registry: str | None,
    isolated_host: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """FR-064: a registry the edge can't read stops ``main()`` before any command: ``error `` on stderr, exit 2,
    no traceback, and no host path."""
    folder = tmp_path / "registry"
    if registry is not None:
        folder.mkdir()
        (folder / REGISTRY_FILE).write_text(registry)
    real = Host.current
    monkeypatch.setattr(Host, "current", lambda: replace(real(), registry_folder=folder))
    code, out, err = _run_main_split(["version"], capsys)
    assert code == 2
    assert out == ""
    assert err.startswith(f"error {REGISTRY_UNREADABLE}"), err
    assert "Traceback" not in err
    assert str(tmp_path) not in err


def test_the_sweep_covers_every_registered_command() -> None:
    """The sweep can fail by vacuity: every registered leaf command has a row, and the two known ones exist."""
    leaves = _leaf_commands()
    assert ["version"] in leaves
    assert ["record", "migrate"] in leaves
    assert {tuple(path) for path, *_ in SWEEP} == {tuple(leaf) for leaf in leaves}


def _write_config(isolated_host: Path, *, user: str | None = None, project: str | None = None) -> None:
    """Write the user's ``benchhand.toml`` where the edge looks for it on this host, and the project's."""
    if user is not None:
        folder = user_config_path(edge_module.APP_NAME)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / edge_module.CONFIG_FILE).write_text(user, encoding="utf-8")
    if project is not None:
        (isolated_host / edge_module.CONFIG_FILE).write_text(project, encoding="utf-8")


def test_a_project_raise_of_a_limit_is_warned_and_ignored(
    isolated_host: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """FR-074: a project may not raise flow.escalate_after_attempts; the raise is a warning on stderr, the
    value in force stays the default, and the command runs."""
    _write_config(isolated_host, project="[flow]\nescalate_after_attempts = 5\n")

    code, out, err = _run_main_split(["version"], capsys)

    assert code == OK, err
    assert out.startswith("0."), out
    assert (
        f"warning {SETTINGS_LIMIT_PROJECT_RAISE}: benchhand.toml line 2: flow.escalate_after_attempts can't be "
        "raised by a project's file; the value in force is 3 attempts, from default\n"
    ) in err
    assert SETTINGS_LIMIT_NOT_APPLIED not in err
    assert "5" not in err.replace(SETTINGS_LIMIT_PROJECT_RAISE, "")


BAD_LIMIT_VALUES: dict[str, tuple[str, str, str, str]] = {
    # Each kind of bad value of one registered limit that isn't a journal bound, flow.max_issues (minimum 1, ceiling
    # 1600): the file's text, the finding code that refuses it, the key the finding names, and the value as the
    # file writes it, which no line of the output may quote.
    "wrong-type": ('[flow]\nmax_issues = "37"\n', "settings.invalid_value", "flow.max_issues", '"37"'),
    "float": ("[flow]\nmax_issues = 37.5\n", "settings.invalid_value", "flow.max_issues", "37.5"),
    "contract-invalid-table": ("flow = 37\n", "settings.invalid_value", "flow", "37"),
    "above-ceiling": (
        "[flow]\nmax_issues = 987654\n",
        SETTINGS_LIMIT_OUT_OF_RANGE,
        "flow.max_issues",
        "987654",
    ),
    "below-minimum": ("[flow]\nmax_issues = -5\n", SETTINGS_LIMIT_OUT_OF_RANGE, "flow.max_issues", "-5"),
}
LIMIT_READERS = [["version"], ["record", "migrate", "hw"]]
"""Every registered command: each one loads both files, and the edge resolves every registered limit for it."""
LAYER_LABELS = {"user": "<user-config>/benchhand.toml", "project": "benchhand.toml"}
"""How a finding names each layer's file (FR-065)."""


@pytest.mark.parametrize("command", LIMIT_READERS, ids=[" ".join(command) for command in LIMIT_READERS])
@pytest.mark.parametrize("layer", ["user", "project"])
@pytest.mark.parametrize("case", BAD_LIMIT_VALUES.values(), ids=BAD_LIMIT_VALUES.keys())
def test_a_bad_limit_value_refuses_a_command_that_reads_it(
    case: tuple[str, str, str, str],
    layer: str,
    command: list[str],
    isolated_host: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Spec 009, FR-073 (owner ruling REFUSE, 2026-12-05): the user's or the project's file sets a registered limit
    to a value of the wrong type, one the contract check prunes, or one out of its range. The command never runs on
    the layer below: the edge refuses it before dispatch with the loader's or the registry's own finding (FR-064:
    exit 2, stderr only), naming the file by its label and the key, and quoting neither the value nor a host path."""
    text, code, key, written = case
    _write_config(isolated_host, **{layer: text})

    status, out, err = _run_main_split(command, capsys)

    assert status == 2, err
    assert out == ""
    assert err.startswith("error "), err
    [line] = [line for line in err.splitlines() if line.startswith(f"  {code}: ")]
    assert f"{LAYER_LABELS[layer]} line " in line, line
    assert key in line, line
    assert written not in err
    assert "takes its default" not in err
    assert str(isolated_host.parent) not in err
    assert "Traceback" not in err


REPORTED_BAD_VALUES = {
    **{kind: (text, code) for kind, (text, code, _, _) in BAD_LIMIT_VALUES.items()},
    "journal-bound-quoted": ('[record]\nmax_journal_entries = "5"\n', "settings.invalid_value"),
    "journal-bound-below": ("[record]\nmax_journal_entries = 0\n", SETTINGS_LIMIT_OUT_OF_RANGE),
}
"""Each bad limit value of the refusal matrix, and two of a record journal bound, which shares the gate."""


class Reported(NamedTuple):
    """What the stand-in reporter was handed: each error finding's code, and each limit in force at a value that
    isn't its default, by name, as its value and the source that set it."""

    codes: tuple[str, ...]
    changed: dict[str, tuple[int, str]]


def _stand_in_reporter(monkeypatch: pytest.MonkeyPatch) -> list[Reported]:
    """Swap the CLI app for one whose ``doctor`` is a stand-in reporter: it records the code of each error finding
    about the configuration that the edge hands it, and each limit's value in force that isn't its default, with
    the source that set it, and returns, so ``main`` exits 0. ``doctor``'s own ``config`` check is bhn-95yf; this
    pins only what the edge gives it. A second command keeps the app a group."""
    stand_in = typer.Typer()
    seen: list[Reported] = []
    defaults = {entry.name: entry.default for entry in REGISTRY.entries()}

    def report(ctx: typer.Context) -> None:
        edge = ctx.find_object(Edge)
        assert edge is not None
        found = (*edge.loaded.findings, *edge.limits.findings)
        changed = {
            name: (value.value, value.source.value)
            for name, value in edge.limits.values.items()
            if value.value != defaults[name]
        }
        seen.append(Reported(tuple(f.code for f in found if f.severity.value == "error"), changed))

    stand_in.command("doctor")(report)
    stand_in.command("version")(lambda: typer.echo("stand-in"))
    monkeypatch.setattr(cli_package, "cli_app", stand_in)
    return seen


@pytest.mark.parametrize("layer", ["user", "project"])
@pytest.mark.parametrize("case", REPORTED_BAD_VALUES.values(), ids=REPORTED_BAD_VALUES.keys())
def test_a_bad_limit_value_leaves_the_config_reporter_running_with_its_finding(
    case: tuple[str, str],
    layer: str,
    isolated_host: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Spec 009, FR-073 and FR-076: ``doctor`` reports a bad limit value and goes on, so the edge never refuses it,
    journal bounds included, and hands it the loader's or the registry's finding to report. The edge prints
    nothing for it, so no value is quoted."""
    text, code = case
    seen = _stand_in_reporter(monkeypatch)
    _write_config(isolated_host, **{layer: text})

    status, out, err = _run_main_split(["doctor"], capsys)

    assert status == OK, err
    assert seen == [Reported((code,), {})]
    assert out == "" and err == ""


MIXED_LAYERS = {
    # A bad value in one layer and a valid lowered value of the same limit, flow.max_issues (default 100), in the
    # other: the layer that holds the bad value, its text, the finding code, and the valid layer's text.
    "user-valid-project-bad": ("project", '[flow]\nmax_issues = "37"\n', "settings.invalid_value", "user"),
    "project-valid-user-bad": (
        "user",
        "[flow]\nmax_issues = 987654\n",
        SETTINGS_LIMIT_OUT_OF_RANGE,
        "project",
    ),
}


@pytest.mark.parametrize("case", MIXED_LAYERS.values(), ids=MIXED_LAYERS.keys())
def test_a_bad_limit_value_over_a_valid_lowered_one_leaves_the_config_reporter_running_with_both(
    case: tuple[str, str, str, str],
    isolated_host: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """PR #210 review r1, P1 (spec 009, FR-073 and FR-076): one layer sets flow.max_issues to a bad value and the
    other lowers it to a valid 37, so the value in force isn't the default. ``doctor`` still reaches dispatch, and
    the edge hands it both the bad value's finding and the valid layer's value with its source; the default-only
    guard of bhn-ut5o never stops the reporter. Every other command is still refused before dispatch."""
    bad_layer, bad_text, code, valid_layer = case
    seen = _stand_in_reporter(monkeypatch)
    _write_config(isolated_host, **{bad_layer: bad_text, valid_layer: "[flow]\nmax_issues = 37\n"})

    status, out, err = _run_main_split(["doctor"], capsys)

    assert status == OK, err
    assert seen == [Reported((code,), {"flow.max_issues": (37, valid_layer)})]
    assert out == "" and err == ""

    status, out, err = _run_main_split(["version"], capsys)

    assert status == 2, err
    assert out == "" and "stand-in" not in err
    assert f"  {code}: " in err
    assert len(seen) == 1


def test_a_refused_setting_outside_every_limit_table_leaves_the_command_running(
    isolated_host: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """An unknown table holds no registered limit, so its refusal leaves every limit known: the loader's finding is
    printed and the command runs (FR-063)."""
    _write_config(isolated_host, user="[nonsense]\nkey = 1\n")

    status, out, err = _run_main_split(["version"], capsys)

    assert status == OK, err
    assert out.startswith("0."), out
    assert "settings.unknown_key" in err


NON_LIMIT_FIELDS = {
    # A malformed value of a field the contract declares in a limit's table that isn't a registered limit, beside a
    # valid value of each provider limit: the layer, the file's text, and the value as written.
    "manifests-not-an-array": ("user", "[providers]\nmanifests = 5\nhook_timeout_s = 300\n", "5"),
    "manifest-entry-malformed": (
        "project",
        "[providers]\nmanifests = [7]\nlong_hook_timeout_s = 3600\n",
        "7",
    ),
    "timeouts-not-a-table": ("user", '[providers]\ntimeouts = "x"\n', '"x"'),
    "timeout-entry-below-one": ("project", '[providers.timeouts]\n"solver/solve" = -9\n', "-9"),
}


@pytest.mark.parametrize("case", NON_LIMIT_FIELDS.values(), ids=NON_LIMIT_FIELDS.keys())
def test_a_refused_field_that_is_no_limit_in_a_limit_table_leaves_the_command_running(
    case: tuple[str, str, str], isolated_host: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """PR #210 review r1, medium (spec 009, FR-063, FR-073): ``providers.manifests`` and the ``providers.timeouts``
    overrides are fields of the providers table that aren't registered limits, so a refused value there leaves
    providers.hook_timeout_s and providers.long_hook_timeout_s known. The loader's finding is printed and the command
    runs, quoting no value."""
    layer, text, written = case
    _write_config(isolated_host, **{layer: text})

    status, out, err = _run_main_split(["version"], capsys)

    assert status == OK, err
    assert out.startswith("0."), out
    assert f"error settings.invalid_value: the {'project' if layer == 'project' else 'user'}'s " in err, err
    assert written not in err


@pytest.mark.parametrize(
    ("layer", "text", "code"),
    [
        pytest.param(
            "user", "[record]\nmax_journal_entires = 1\n", "settings.unknown_key", id="misspelt in [record]"
        ),
        pytest.param(
            "project",
            "[providers]\nhook_timeout_s_ = 1\n",
            "settings.unknown_key",
            id="misspelt in [providers]",
        ),
        pytest.param(
            "project",
            '[providers]\nhook_timeout_s = "30"\n',
            "settings.invalid_value",
            id="provider limit quoted",
        ),
        pytest.param(
            "user",
            "[providers]\nlong_hook_timeout_s = 99999999\n",
            SETTINGS_LIMIT_OUT_OF_RANGE,
            id="above ceiling",
        ),
    ],
)
def test_a_misspelt_key_or_a_bad_provider_limit_in_a_limit_table_refuses_the_command(
    layer: str, text: str, code: str, isolated_host: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """PR #184 review r3 and PR #210 review r1 (spec 009, FR-073): a key the limit table's contract doesn't declare
    may be a limit spelt wrong, so it leaves the table's limits unknown, and a bad value at a provider limit's own
    path is that limit's. Either refuses the command before dispatch with the loader's or the registry's finding,
    quoting no value."""
    _write_config(isolated_host, **{layer: text})

    status, out, err = _run_main_split(["version"], capsys)

    assert status == 2, err
    assert out == ""
    assert err.startswith("error "), err
    assert f"  {code}: " in err
    assert '"30"' not in err and "99999999" not in err
    assert str(isolated_host.parent) not in err


PATH_LIKE_KEY = "/srv/someone/private/solver/solve"
"""A key the user chose that holds a host path, which no finding may quote, in whole or in part. The path is
synthetic, outside every user's home root."""


@pytest.mark.parametrize("layer", ["user", "project"])
def test_a_refusal_for_a_key_the_user_named_names_its_parent_and_line_and_never_the_key(
    layer: str, isolated_host: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """PR #210 review r1, medium (spec 009, FR-065): the providers table holds a key its contract doesn't declare,
    named with a host path. It may be a provider limit spelt wrong, so the command is refused; the refusal names the
    file's label, the line and the safe parent key, ``providers``, and quotes neither the key nor its value."""
    _write_config(isolated_host, **{layer: f'[providers]\n"{PATH_LIKE_KEY}" = 4321\n'})

    status, out, err = _run_main_split(["version"], capsys)

    assert status == 2, err
    assert out == ""
    assert (
        f"  settings.unknown_key: {LAYER_LABELS[layer]} line 2: a key in providers is not a setting\n" in err
    ), err
    for shown in (out, err):
        assert "/srv/" not in shown and "someone" not in shown and "private" not in shown
        assert "4321" not in shown


USER_NAMED_TIMEOUTS = {
    # A providers.timeouts override whose key the user chose: the file's text, the finding code, and what the
    # finding says after the safe parent key.
    "key-breaks-its-pattern": (
        f'[providers.timeouts]\n"{PATH_LIKE_KEY}" = 30\n',
        "settings.unknown_key",
        "a key in providers.timeouts is not a valid key here",
    ),
    "valid-key-bad-value": (
        '[providers.timeouts]\n"someone/private" = -4321\n',
        "settings.invalid_value",
        "a value in providers.timeouts must be at least 1",
    ),
}


@pytest.mark.parametrize("layer", ["user", "project"])
@pytest.mark.parametrize("case", USER_NAMED_TIMEOUTS.values(), ids=USER_NAMED_TIMEOUTS.keys())
def test_a_finding_about_a_timeout_key_the_user_named_names_its_parent_and_line_and_never_the_key(
    case: tuple[str, str, str], layer: str, isolated_host: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """PR #210 review r1, medium (spec 009, FR-065): a providers.timeouts key is a name the user chooses, and may
    hold a host path. The loader's finding, which ``doctor`` reports as it is, names the parent key and the line,
    and no field of it quotes the key or the value; the command runs, since the override is no limit."""
    text, code, said = case
    _write_config(isolated_host, **{layer: text})
    edge = edge_module.build_edge(None, Host.current())
    [finding] = edge.loaded.findings

    assert finding.code == code
    assert finding.message.startswith(f"{LAYER_LABELS[layer]} line 2: {said}"), finding.message
    assert finding.pointer in (None, "/providers/timeouts")
    shown = finding.model_dump_json()
    assert "someone" not in shown and "private" not in shown and "4321" not in shown

    status, out, err = _run_main_split(["version"], capsys)

    assert status == OK, err
    assert "someone" not in out + err and "private" not in out + err


@pytest.mark.parametrize(
    ("layer", "text", "name"),
    [
        pytest.param(
            "project", "[flow]\nmax_issues = 37\n", "flow.max_issues", id="project lowers a moved limit"
        ),
        pytest.param(
            "user", "[doctor]\nprobe_timeout_s = 3\n", "doctor.probe_timeout_s", id="user lowers a 009 limit"
        ),
    ],
)
def test_a_limit_changed_from_its_default_refuses_the_command(
    layer: str, text: str, name: str, isolated_host: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Until each consumer reads its resolved value (bhn-ut5o), a limit in force at a value other than its
    default refuses the command before any call, as an edge failure (FR-064): exit 2, stderr only, naming the
    limit and never the value or a path."""
    _write_config(isolated_host, **{layer: text})

    code, out, err = _run_main_split(["version"], capsys)

    assert code == 2, err
    assert out == ""
    assert err.startswith("error "), err
    assert f"  {SETTINGS_LIMIT_NOT_APPLIED}: the limit {name} can't be changed from its default yet" in err
    assert text.rstrip().rsplit(" ", 1)[1] not in err
    assert str(isolated_host.parent) not in err
    assert "Traceback" not in err


@pytest.mark.parametrize(
    ("layer", "text", "code"),
    [
        pytest.param(
            "user", '[record]\nmax_journal_entries = "5"\n', "settings.invalid_value", id="user quotes"
        ),
        pytest.param(
            "project", '[record]\nmax_journal_bytes = "64"\n', "settings.invalid_value", id="project quotes"
        ),
        pytest.param("user", "record = 5\n", "settings.invalid_value", id="user record is not a table"),
        pytest.param(
            "user", "[record]\nmax_journal_entries = 0\n", "settings.limit_out_of_range", id="user below"
        ),
    ],
)
def test_a_journal_bound_a_file_leaves_unknown_refuses_the_command(
    layer: str, text: str, code: str, isolated_host: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Failing closed (PR #184 review r3, medium): the user's or the project's file sets a record journal bound the
    loader refuses, or one out of its range, so the bound in force would silently be its default. The edge refuses
    the command before any call with the loader's or the resolver's own finding (FR-064): exit 2, stderr only,
    quoting no value and no host path."""
    _write_config(isolated_host, **{layer: text})

    status, out, err = _run_main_split(["version"], capsys)

    assert status == 2, err
    assert out == ""
    assert err.startswith("error "), err
    assert f"  {code}: " in err
    assert '"5"' not in err and '"64"' not in err
    assert str(isolated_host.parent) not in err
    assert "Traceback" not in err


def _config_file(isolated_host: Path, layer: str) -> Path:
    """Where the edge looks for the ``layer``'s ``benchhand.toml`` on this host."""
    folder = user_config_path(edge_module.APP_NAME) if layer == "user" else isolated_host
    return folder / edge_module.CONFIG_FILE


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads a file whatever its mode")
@pytest.mark.parametrize("layer", ["user", "project"])
def test_an_unreadable_config_file_refuses_the_command_and_never_takes_the_defaults(
    layer: str, isolated_host: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Spec 009, FR-063 and FR-065: a file that can't be read at all is the stronger case of one that doesn't
    parse, and only a missing file gives the defaults. A file the user lowered a limit in, then made unreadable,
    would otherwise run at the default: the edge refuses the command with the loader's own finding, which names
    the file alone (FR-064: exit 2, stderr only)."""
    _write_config(isolated_host, **{layer: "[flow]\nmax_issues = 37\n"})
    file = _config_file(isolated_host, layer)
    file.chmod(0o000)
    try:
        status, out, err = _run_main_split(["version"], capsys)
    finally:
        file.chmod(0o600)

    assert status == 2, err
    assert out == ""
    assert err.startswith("error "), err
    assert "  settings.unreadable: " in err
    assert "(EACCES)" in err
    assert "max_issues" not in err and "37" not in err
    assert str(isolated_host.parent) not in err
    assert "Traceback" not in err


@pytest.mark.parametrize("layer", ["user", "project"])
def test_a_dangling_config_link_inside_its_folder_refuses_the_command_and_never_takes_the_defaults(
    layer: str, isolated_host: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """PR #184 review r4, P1, fail closed (spec 009, FR-061, FR-063): the layer's benchhand.toml is a dangling link
    to a file inside its own folder. It passes the containment check and its open finds no file, yet the entry is
    there, so it is no missing file: the edge refuses the command with settings.unreadable and the errno's name,
    naming the file alone and never the link's target (FR-064: exit 2, stderr only)."""
    file = _config_file(isolated_host, layer)
    file.parent.mkdir(parents=True, exist_ok=True)
    file.symlink_to("gone-settings.toml")

    status, out, err = _run_main_split(["version"], capsys)

    assert status == 2, err
    assert out == ""
    assert err.startswith("error "), err
    assert "  settings.unreadable: " in err
    assert "(ENOENT)" in err
    assert "gone-settings" not in err
    assert str(isolated_host.parent) not in err
    assert "Traceback" not in err


@pytest.mark.parametrize("layer", ["user", "project"])
def test_a_config_file_edited_while_it_is_read_refuses_the_command_and_never_takes_its_torn_bytes(
    layer: str, isolated_host: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """PR #184 review r6, F1, fail closed (spec 009, FR-061, FR-063): a hand edit in place lands in the layer's
    benchhand.toml each time a descriptor of it has read its bytes, before the ``fstat`` that checks them (a spy on
    ``os.fstat``). The bytes may be of neither state, so the limits it sets are unknown: the edge refuses the
    command with settings.unreadable, naming the file alone and quoting none of its values (FR-064: exit 2, stderr
    only). The file sets a limit at its default, so the same file read whole runs the command: only the torn read
    refuses it."""
    _write_config(isolated_host, **{layer: "[doctor]\nprobe_timeout_s = 5\n"})
    file = _config_file(isolated_host, layer)
    real_fstat = os.fstat
    edits: list[int] = []

    def fstat(fd: int) -> os.stat_result:
        found, current = real_fstat(fd), os.stat(file)
        if (found.st_dev, found.st_ino) != (current.st_dev, current.st_ino) or os.lseek(
            fd, 0, os.SEEK_CUR
        ) == 0:
            return found
        with file.open("ab") as writer:
            writer.write(b"# edited while it was read\n")
        edits.append(fd)
        return real_fstat(fd)

    monkeypatch.setattr(os, "fstat", fstat)
    status, out, err = _run_main_split(["version"], capsys)

    assert edits, "the spy tore the file's read"
    assert status == 2, err
    assert out == ""
    assert err.startswith("error "), err
    assert "  settings.unreadable: " in err
    assert "changed while it was read" in err
    assert "probe_timeout_s" not in err
    assert str(isolated_host.parent) not in err
    assert "Traceback" not in err


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads a file whatever its mode")
def test_an_unreadable_config_file_leaves_the_config_reporter_running(isolated_host: Path) -> None:
    """``doctor`` reports each configuration finding itself, so the refusal never stops it: it is the one command
    that reads a file the others refuse (FR-063)."""
    _write_config(isolated_host, project="[flow]\nmax_issues = 37\n")
    file = _config_file(isolated_host, "project")
    file.chmod(0o000)
    try:
        edge = edge_module.build_edge(None, Host.current())
    finally:
        file.chmod(0o600)
    edge_module.require_readable_settings(edge, ["doctor"])
    with pytest.raises(edge_module.EdgeFailed):
        edge_module.require_readable_settings(edge, ["version"])


def test_a_missing_config_file_still_gives_the_defaults(
    isolated_host: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Only a missing file gives the defaults, with no finding (FR-061)."""
    status, out, err = _run_main_split(["version"], capsys)

    assert status == OK, err
    assert out.startswith("0."), out
    assert "settings." not in err


LOWERED = "4321"
"""The journal bound each broken file lowers, which no line of the refusal may quote."""

# Each kind of file that exists and can't be used: its text, and the loader's own finding code.
BROKEN_SETTINGS: dict[str, tuple[str, str]] = {
    "toml-syntax": (f"[record\nmax_journal_entries = {LOWERED}\n", "settings.parse_error"),
    "whole-file-check": (
        f"[record]\nmax_journal_entries = {LOWERED}\n[providers]\nmanifests = [0x" + "f" * 5000 + "]\n",
        "settings.invalid_value",
    ),
    "record-wrong-type": (f'[record]\nmax_journal_entries = "{LOWERED}"\n', "settings.invalid_value"),
}


@pytest.mark.parametrize("layer", ["user", "project"])
@pytest.mark.parametrize("case", BROKEN_SETTINGS.values(), ids=BROKEN_SETTINGS.keys())
def test_a_config_file_that_cant_be_parsed_or_checked_refuses_the_command_and_never_takes_the_defaults(
    layer: str, case: tuple[str, str], isolated_host: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """PR #184 review r5, P1, fail closed (lead ruling 2026-12-05; spec 009 FR-063, spec 005 FR-081): the layer's
    benchhand.toml exists but isn't valid TOML, fails its contract as a whole, or holds a wrong-typed [record]
    value, so the journal bound it lowers can't be known. The edge refuses the command before it dispatches, with
    the loader's own finding (FR-064: exit 2, stderr only), quoting no value of the file and no host path. It never
    runs on the defaults in place of the file."""
    text, code = case
    _write_config(isolated_host, **{layer: text})

    status, out, err = _run_main_split(["version"], capsys)

    assert status == 2, err
    assert out == ""
    assert err.startswith("error "), err
    assert f"  {code}: " in err
    assert LOWERED not in err and "f" * 20 not in err
    assert str(isolated_host.parent) not in err
    assert "Traceback" not in err


@pytest.mark.parametrize("kind", ["toml-syntax", "whole-file-check"])
def test_a_config_file_that_cant_be_parsed_or_checked_leaves_the_config_reporter_running(
    kind: str, isolated_host: Path
) -> None:
    """``doctor`` reports each configuration finding itself, so a file the loader dropped whole never stops it
    (FR-063); every other command is refused."""
    _write_config(isolated_host, project=BROKEN_SETTINGS[kind][0])
    edge = edge_module.build_edge(None, Host.current())

    edge_module.require_readable_settings(edge, ["doctor"])
    with pytest.raises(edge_module.EdgeFailed) as refused:
        edge_module.require_readable_settings(edge, ["version"])
    assert [finding.code for finding in refused.value.findings] == [BROKEN_SETTINGS[kind][1]]
