"""The conformance kit against real provider processes: the reference provider passes every case, and
each deliberate defect fails the case that guards it."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from benchhand_provider import cli, contract
from benchhand_provider.conformance import EXIT_INCOMPLETE, EXIT_PASSED, Timers, run_conformance
from benchhand_provider.conformance.cases import examples

ECHO = Path(__file__).parents[1] / "examples" / "echo"
FAULTY = Path(__file__).parent / "fixtures" / "faulty_provider.py"
FAULTY_MANIFEST = {
    "name": "faulty",
    "version": "0.0.0",
    "protocol": {"min": 1, "max": 1},
    "kinds": ["cli"],
    "hooks": [{"kind": "cli", "id": "run"}],
    "command": ["python", "faulty_provider.py"],
    "environment": {"kind": "system"},
    "needs": {"freecad": False, "chromium": False, "network": False},
}
FAST = Timers(cancel_grace=1.0, exit=2.0)


def test_the_echo_provider_passes_every_case(capsys: pytest.CaptureFixture[str]) -> None:
    status = cli.main(
        [
            "conformance",
            "--manifest",
            str(ECHO / "benchhand-provider.toml"),
            "--inputs",
            str(ECHO / "conformance-inputs.json"),
            "--",
            sys.executable,
            str(ECHO / "provider.py"),
        ]
    )
    out = capsys.readouterr().out
    assert status == EXIT_PASSED, out
    assert "17 passed, 0 failed, 0 skipped" in out


def test_a_command_that_does_not_start_leaves_the_run_incomplete(capsys: pytest.CaptureFixture[str]) -> None:
    status = cli.main(["conformance", "--only", "initialize", "--", "/nonexistent/provider"])
    assert status == EXIT_INCOMPLETE
    assert "provider-spawn-failed" in capsys.readouterr().err


def _faulty(mode: str, case: str, **options: object) -> tuple[str, str]:
    report = run_conformance(
        [sys.executable, str(FAULTY), mode],
        only=[case],
        timers=FAST,
        inputs={"cli/run": {"slow": {"sleep": 1}}},
        **options,  # type: ignore[arg-type]
    )
    (result,) = report.results
    return result.status, result.detail


@pytest.mark.parametrize(
    ("mode", "case", "expected"),
    [
        ("hang", "cancel", "provider-timeout"),
        ("crash", "call", "provider-exited with status 3"),
        ("stray-stdout", "call", "provider-protocol-violation"),
        ("write-outside", "call", "wrote outside outDir"),
        ("bad-digest", "call", "provider-output-invalid"),
    ],
)
def test_a_defect_fails_the_case_that_guards_it(mode: str, case: str, expected: str) -> None:
    status, detail = _faulty(mode, case)
    assert status == "fail"
    assert expected in detail


@pytest.mark.parametrize(("mode", "expected"), [("needs-network", "needs"), ("kernel-hook", "kinds")])
def test_a_reply_that_disagrees_with_the_manifest_fails_initialize(mode: str, expected: str) -> None:
    status, detail = _faulty(mode, "initialize", manifest=FAULTY_MANIFEST)
    assert status == "fail"
    assert f"provider-declaration-mismatch: {expected}" in detail


def test_the_runtime_answers_for_a_hook_that_ignores_a_cancel() -> None:
    # The hook sleeps through the cancel; the runtime answers request-cancelled inside the grace.
    status, detail = _faulty("stubborn", "cancel")
    assert status == "pass", detail
    assert "request-cancelled" in detail


@pytest.mark.parametrize(
    ("mode", "expected"),
    [
        ("unknown-without-reason", "cli/run failed: the provider produced an invalid CliRunResult"),
        ("raises", "cli/run failed: cli/run failed: RuntimeError"),
    ],
)
def test_the_runtime_answers_a_bad_hook_with_internal_error(mode: str, expected: str) -> None:
    status, detail = _faulty(mode, "call")
    assert status == "fail"
    assert expected in detail


def test_a_required_feature_the_host_lacks_refuses_initialize() -> None:
    status, detail = _faulty("requires-cancel", "required-features")
    assert (status, detail) == ("pass", "requires ['cancel']")


@pytest.mark.parametrize(
    "definition",
    ["InitializeResult", "Artifact", "ProgressParams", "LogParams", "ErrorObject", "HookResultBase"],
)
def test_what_the_runtime_sends_keeps_the_contract_examples_unchanged(definition: str) -> None:
    from benchhand_contracts.models.provider import protocol_schema

    model = getattr(protocol_schema, definition)
    for example in examples(definition)[0]:
        assert contract.to_wire(model.model_validate(example)) == example
