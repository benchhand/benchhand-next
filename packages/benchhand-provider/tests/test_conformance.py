"""The conformance kit against real provider processes: the reference provider passes every case, and
each deliberate defect fails the case that guards it."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from benchhand_provider import cli, contract
from benchhand_provider.conformance import EXIT_INCOMPLETE, EXIT_PASSED, Timers, run_conformance
from benchhand_provider.conformance.cases import CASES, examples

ECHO = Path(__file__).parents[1] / "examples" / "echo"
FIXTURES = Path(__file__).parent / "fixtures"
FAULTY = FIXTURES / "faulty_provider.py"
RAW = FIXTURES / "raw_provider.py"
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
FAST = Timers(cancel_grace=1.0, shutdown=2.0, exit=2.0)
SLOW_INPUT = {"cli/run": {"slow": {"sleep": 30}}}


def _echo(*options: str) -> list[str]:
    return ["conformance", *options, "--", sys.executable, str(ECHO / "provider.py")]


def test_the_echo_provider_passes_every_case(capsys: pytest.CaptureFixture[str]) -> None:
    manifest = ["--manifest", str(ECHO / "benchhand-provider.toml")]
    status = cli.main(_echo(*manifest, "--inputs", str(ECHO / "conformance-inputs.json")))
    out = capsys.readouterr().out
    assert status == EXIT_PASSED, out
    assert f"{len(CASES)} passed, 0 failed, 0 incomplete, 0 not applicable" in out


def test_without_a_manifest_or_inputs_the_run_is_incomplete(capsys: pytest.CaptureFixture[str]) -> None:
    status = cli.main(_echo("--only", "initialize,cancel"))
    out = capsys.readouterr().out
    assert status == EXIT_INCOMPLETE, out
    assert "0 passed, 0 failed, 2 incomplete" in out


def test_a_command_that_does_not_start_leaves_the_run_incomplete(capsys: pytest.CaptureFixture[str]) -> None:
    status = cli.main(["conformance", "--only", "initialize", "--", "/nonexistent/provider"])
    assert status == EXIT_INCOMPLETE
    assert "provider-spawn-failed" in capsys.readouterr().err


def _run(script: Path, mode: str, case: str, manifest: dict[str, object] | None = None) -> tuple[str, str]:
    report = run_conformance(
        [sys.executable, str(script), mode], only=[case], timers=FAST, inputs=SLOW_INPUT, manifest=manifest
    )
    (result,) = report.results
    return result.status, result.detail


# Each defect, the case that must catch it, and what the failure must say.
RUNTIME_DEFECTS = [
    ("hang", "cancel", "provider-timeout"),
    ("crash", "call", "provider-exited with status 3"),
    ("stray-stdout", "call", "provider-protocol-violation"),
    ("write-outside", "call", "a write outside outDir"),
    ("edit-existing", "call", "product.yaml was modified"),
    ("delete-existing", "call", "benchhand.toml was deleted"),
    ("write-tmp", "call", "a write outside outDir"),
    ("unlisted-file", "call", "without listing them"),
    ("bad-digest", "call", "doesn't match its bytes or sha256"),
    ("ignores-artifacts-feature", "features", "sent artifacts without the feature"),
    ("unknown-without-reason", "call", "the provider produced an invalid CliRunResult"),
    ("raises", "call", "cli/run failed: RuntimeError"),
    ("deep-output", "call", "the provider produced an invalid CliRunResult"),
    ("strict-extras", "request-examples", "unknown fields are ignored"),
]
RAW_DEFECTS = [
    ("close-stdout", "initialize", "closed its standard output but still ran"),
    ("early-notify", "initialize", "$/log arrived before the host sent initialized"),
    ("duplicate-reply", "cancel", "a second reply to request"),
    ("progress-after-reply", "call", "which isn't a hook request in flight"),
    ("late-cancel", "cancel", "within the 1 s cancel grace"),
    ("log-flood", "timeout", "within the 1 s cancel grace"),
    ("reply-after-shutdown", "shutdown-in-flight", "after the answer to shutdown"),
    ("work-after-cancel", "cancel", "changed after the reply"),
    ("no-max-in-flight", "initialize", "must state maxInFlight"),
    ("unsafe-int-output", "call", "an integer outside"),
    ("wrong-error-code", "unknown-method", "must have code -32601"),
    ("unknown-notification", "call", "the notification $/cancelRequest"),
    ("sends-request", "call", "the provider sent the request $/log"),
]


@pytest.mark.parametrize(("mode", "case", "expected"), RUNTIME_DEFECTS)
def test_a_runtime_provider_defect_fails_the_case_that_guards_it(mode: str, case: str, expected: str) -> None:
    status, detail = _run(FAULTY, mode, case)
    assert status == "fail", detail
    assert expected in detail


@pytest.mark.parametrize(("mode", "case", "expected"), RAW_DEFECTS)
def test_a_protocol_violation_the_runtime_prevents_fails_the_kit(mode: str, case: str, expected: str) -> None:
    status, detail = _run(RAW, mode, case)
    assert status == "fail", detail
    assert expected in detail


@pytest.mark.parametrize(("mode", "expected"), [("needs-network", "needs"), ("kernel-hook", "kinds")])
def test_a_reply_that_disagrees_with_the_manifest_fails_initialize(mode: str, expected: str) -> None:
    status, detail = _run(FAULTY, mode, "initialize", FAULTY_MANIFEST)
    assert status == "fail"
    assert f"provider-declaration-mismatch: {expected}" in detail


@pytest.mark.parametrize(
    ("mode", "case", "note"),
    [
        ("returns-after-cancel", "cancel", "coverage pass"),  # a single result after a cancel is allowed
        ("requires-cancel", "features", "requires ['cancel']"),
        ("requires-progress", "features", "requires ['progress']"),
        ("prints-at-startup", "initialize", "manifest agrees"),
    ],
)
def test_conformant_behaviour_passes(mode: str, case: str, note: str) -> None:
    status, detail = _run(FAULTY, mode, case, FAULTY_MANIFEST)
    assert status == "pass", detail
    assert note in detail


@pytest.mark.parametrize(
    "definition",
    ["InitializeResult", "Artifact", "ProgressParams", "LogParams", "ErrorObject", "HookResultBase"],
)
def test_what_the_runtime_sends_keeps_the_contract_examples_unchanged(definition: str) -> None:
    from benchhand_contracts.models.provider import protocol_schema

    model = getattr(protocol_schema, definition)
    for example in examples(definition)[0]:
        assert contract.to_wire(model.model_validate(example)) == example
