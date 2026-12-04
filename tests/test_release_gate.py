# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The release-readiness gate (tools/release/release_gate/gate.py, docs/release/readiness-gate.md)."""

from __future__ import annotations

import json
import subprocess
import sys
import tomllib
from collections.abc import Sequence
from pathlib import Path

import pytest
from release_gate import gate
from release_gate.cli import main
from release_gate.gate import FAIL, INCOMPLETE, PASS, Result, exit_code, run_gate

ROOT = Path(__file__).resolve().parents[1]
TRUSTED = list(gate.TRUSTED_COMMANDS["acceptance-rc1"])
SUMMARY = "docs/phases/phase-0-1.md"


def config(**changes: object) -> dict:
    """A gate configuration with one candidate and its trusted acceptance command."""
    base: dict = {
        "release": {"version": "0.3.0"},
        "beads": {"allowed_open": []},
        "candidate": [{"n": 1, "summary": SUMMARY, "acceptance": "acceptance-rc1", "cut": "bhn-cut1"}],
        "command": [{"id": "acceptance-rc1", "title": "rc.1 acceptance", "run": list(TRUSTED)}],
    }
    base.update(changes)
    return base


class Runner:
    """Answers each argv from a table and records what ran. An argv not in the table exits 0 with no output."""

    def __init__(self, answers: dict[tuple[str, ...], tuple[int, str]] | None = None) -> None:
        self.answers = answers or {}
        self.ran: list[tuple[str, ...]] = []

    def __call__(self, argv: Sequence[str]) -> subprocess.CompletedProcess[str]:
        self.ran.append(tuple(argv))
        code, out = self.answers.get(tuple(argv), (0, ""))
        return subprocess.CompletedProcess(list(argv), code, out, "bd: boom" if code else "")


def bd(issues: object, code: int = 0) -> dict[tuple[str, ...], tuple[int, str]]:
    argv = ("bd", "list", "--all", "--label", "release:0.3.0", "--json", "--limit", "0")
    return {argv: (code, issues if isinstance(issues, str) else json.dumps(issues))}


def bead(bead_id: str, *labels: str, status: str = "open") -> dict:
    return {"id": bead_id, "status": status, "labels": ["release:0.3.0", *labels]}


def by_id(results: list[Result]) -> dict[str, Result]:
    return {result.id: result for result in results}


# --- trusted commands ---


def test_the_committed_config_configures_every_trusted_command() -> None:
    committed = tomllib.loads((ROOT / "tools/release/release-gate.toml").read_text(encoding="utf-8"))
    assert gate.check_commands_configured(committed).status == PASS
    assert gate.check_candidate(committed, None).status == PASS


@pytest.mark.parametrize(
    ("command", "problem"),
    [
        ({"id": "acceptance-rc1", "run": [*TRUSTED[:-2]]}, "run must be exactly"),
        ({"id": "acceptance-rc1", "run": ["true"]}, "run must be exactly"),
        ({"id": "acceptance-rc1", "run": "uv run pytest -m rc1"}, "list of strings"),
        ({"id": 7, "run": list(TRUSTED)}, "command id must be a string"),
    ],
)
def test_a_command_that_is_not_its_trusted_argv_fails_and_never_runs(command: dict, problem: str) -> None:
    runner = Runner()
    results = run_gate(config(command=[command]), runner, commands_only=True)
    assert by_id(results)["commands-configured"].status == FAIL
    assert problem in by_id(results)["commands-configured"].evidence
    assert runner.ran == []
    assert exit_code(results) == 1


def test_an_extra_or_duplicate_command_fails() -> None:
    extra = {"id": "lint", "run": ["just", "lint"]}
    entry = config()["command"][0]
    for commands, problem in (([entry, extra], "not a trusted command: lint"), ([entry, entry], "duplicate")):
        result = gate.check_commands_configured(config(command=commands))
        assert result.status == FAIL and problem in result.evidence


def test_a_missing_trusted_command_fails() -> None:
    result = gate.check_commands_configured(config(command=[]))
    assert result.status == FAIL and "missing: acceptance-rc1" in result.evidence


# --- exit codes ---


def test_a_passing_command_exits_0_a_failing_one_1() -> None:
    assert exit_code(run_gate(config(), Runner(), commands_only=True)) == 0
    failing = Runner({tuple(TRUSTED): (5, "7194 deselected")})
    results = run_gate(config(), failing, commands_only=True)
    assert by_id(results)["acceptance-rc1"].status == FAIL
    assert "exit 5" in by_id(results)["acceptance-rc1"].evidence
    assert exit_code(results) == 1


def test_a_missing_program_is_incomplete_and_exits_2(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gate.shutil, "which", lambda _: None)
    runner = Runner()
    results = run_gate(config(), runner, commands_only=True)
    assert by_id(results)["acceptance-rc1"].status == INCOMPLETE
    assert runner.ran == []
    assert exit_code(results) == 2


def test_a_failure_outranks_an_incomplete_item() -> None:
    results = [Result("a", "a", INCOMPLETE, ""), Result("b", "b", FAIL, ""), Result("c", "c", PASS, "")]
    assert exit_code(results) == 1


# --- the tag against the candidates ---


@pytest.mark.parametrize(
    ("tag", "status", "evidence"),
    [
        ("rc/v0.3.0-rc.1", PASS, "candidate tag rc/v0.3.0-rc.1"),
        ("v0.3.0", PASS, "stable tag v0.3.0"),
        ("rc/v0.4.0-rc.1", FAIL, "not a tag of the configured release 0.3.0"),
        ("rc/v0.3.0-rc.2", FAIL, "no [[candidate]] n = 2"),
        ("v0.3.0-rc.1", INCOMPLETE, "neither"),
        ("refs/tags/v0.3.0", INCOMPLETE, "neither"),
    ],
)
def test_the_tag_must_name_a_configured_candidate(tag: str, status: str, evidence: str) -> None:
    result = gate.check_candidate(config(), tag)
    assert result.status == status and evidence in result.evidence


def test_a_missing_phase_summary_fails_a_tagged_run_and_is_listed_otherwise() -> None:
    absent = config(candidate=[{"n": 1, "summary": "docs/phases/none.md", "acceptance": "acceptance-rc1"}])
    tagged = gate.check_candidate(absent, "rc/v0.3.0-rc.1")
    assert tagged.status == FAIL and "docs/phases/none.md is not in the tree" in tagged.evidence
    untagged = gate.check_candidate(absent, None)
    assert untagged.status == PASS and "needed before the tag" in untagged.evidence


def test_a_candidate_whose_acceptance_is_not_configured_fails() -> None:
    result = gate.check_candidate(config(command=[]), "rc/v0.3.0-rc.1")
    assert result.status == FAIL and "acceptance command acceptance-rc1 is not configured" in result.evidence


def test_candidates_must_be_numbered_from_1() -> None:
    skipped = config(candidate=[{"n": 2, "summary": SUMMARY, "acceptance": "acceptance-rc1"}])
    result = gate.check_candidate(skipped, None)
    assert result.status == INCOMPLETE and "numbered 1, 2" in result.evidence


# --- tracker items ---


def test_a_candidate_needs_its_rc_beads_closed_but_its_cut_bead() -> None:
    issues = [
        bead("bhn-cut1", "rc.1"),
        bead("bhn-done", "rc.1", status="closed"),
        bead("bhn-open", "rc.1"),
        bead("bhn-later", "rc.2"),
    ]
    results = by_id(run_gate(config(), Runner(bd(issues)), Path("/nonexistent"), tag="rc/v0.3.0-rc.1"))
    assert results["scope-beads"].status == FAIL
    assert results["scope-beads"].evidence == "1 open: bhn-open"


def test_stable_needs_every_release_bead_closed_but_the_allowed_ones() -> None:
    issues = [bead("bhn-epic"), bead("bhn-open", "rc.2")]
    allowed = config(beads={"allowed_open": ["bhn-epic"]})
    result = gate.check_scope_beads(
        gate.tracker_issues(Runner(bd(issues)), "release:0.3.0"), allowed, _tag("v0.3.0")
    )
    assert result.status == FAIL and result.evidence == "1 open: bhn-open"


def test_an_open_stub_fails_stable_and_is_listed_on_a_candidate() -> None:
    issues = gate.tracker_issues(Runner(bd([bead("bhn-stub", "stub", "rc.2")])), "release:0.3.0")
    assert gate.check_stubs(issues, _tag("v0.3.0")).status == FAIL
    on_rc = gate.check_stubs(issues, _tag("rc/v0.3.0-rc.1"))
    assert on_rc.status == PASS and "bhn-stub" in on_rc.evidence


def test_a_bead_without_the_release_label_does_not_count() -> None:
    issues = [{"id": "bhn-x", "status": "open", "labels": ["rc.1"]}]
    assert gate.tracker_issues(Runner(bd(issues)), "release:0.3.0") == []


@pytest.mark.parametrize(
    ("output", "code", "reason"),
    [
        ("", 0, "not JSON"),
        ("{}", 0, "expected a JSON array"),
        (["bhn-x"], 0, "record 0 is not an object"),
        ([{"id": "bhn-x", "status": "open"}], 0, "lacks a valid `labels`"),
        ([{"id": "", "status": "open", "labels": []}], 0, "lacks a valid `id`"),
        ("[]", 1, "bd: boom"),
    ],
)
def test_unusable_tracker_output_is_incomplete_never_a_pass(output: object, code: int, reason: str) -> None:
    results = run_gate(config(), Runner(bd(output, code)), Path("/nonexistent"), tag="rc/v0.3.0-rc.1")
    tracker = by_id(results)["tracker"]
    assert tracker.status == INCOMPLETE and reason in tracker.evidence
    assert exit_code(results) == 2


def test_a_missing_bd_is_incomplete() -> None:
    def no_bd(argv: Sequence[str]) -> subprocess.CompletedProcess[str]:
        if argv[0] == "bd":
            raise FileNotFoundError(2, "No such file", argv[0])
        return subprocess.CompletedProcess(list(argv), 0, "", "")

    results = run_gate(config(), no_bd, Path("/nonexistent"), tag="rc/v0.3.0-rc.1")
    tracker = by_id(results)["tracker"]
    assert tracker.status == INCOMPLETE and tracker.evidence == "bd is not installed"


# --- the owner's sign-offs ---


SIGNED = """
[[sign-off]]
candidate = "rc/v0.3.0-rc.1"
approver = "sjors"
date = 2026-12-10
evidence = ["https://github.com/benchhand/benchhand-next/issues/1"]
"""

TWO = config(
    candidate=[
        {"n": 1, "summary": SUMMARY, "acceptance": "acceptance-rc1"},
        {"n": 2, "summary": SUMMARY, "acceptance": "acceptance-rc1"},
    ]
)


def test_the_first_candidate_needs_no_sign_off(tmp_path: Path) -> None:
    results = gate.check_sign_offs(config(), _tag("rc/v0.3.0-rc.1"), tmp_path / "missing.toml")
    assert [(r.status, r.evidence) for r in results] == [(PASS, "no earlier candidate")]


def test_a_later_candidate_needs_the_owners_sign_off_of_the_one_before(tmp_path: Path) -> None:
    evidence = tmp_path / "release-evidence.toml"
    assert gate.check_sign_offs(TWO, _tag("rc/v0.3.0-rc.2"), evidence)[0].evidence.startswith("evidence file")
    evidence.write_text(SIGNED, encoding="utf-8")
    [result] = gate.check_sign_offs(TWO, _tag("rc/v0.3.0-rc.2"), evidence)
    assert result.status == PASS and result.evidence.startswith("sjors 2026-12-10")
    stable = gate.check_sign_offs(TWO, _tag("v0.3.0"), evidence)
    assert [(r.id, r.status, r.evidence) for r in stable][1] == ("sign-off:rc.2", FAIL, "no record")


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        (('"https://github.com', '"http://github.com'), "not https"),
        (('approver = "sjors"', 'approver = " "'), "no approver"),
        (("date = 2026-12-10", 'date = "2026-12-10"'), "not a TOML date"),
        (("date = 2026-12-10", "date = 2026-12-10\nnote = 1"), "unknown keys note"),
    ],
)
def test_a_sign_off_that_does_not_count(tmp_path: Path, change: tuple[str, str], problem: str) -> None:
    evidence = tmp_path / "release-evidence.toml"
    evidence.write_text(SIGNED.replace(*change), encoding="utf-8")
    [result] = gate.check_sign_offs(TWO, _tag("rc/v0.3.0-rc.2"), evidence)
    assert result.status == FAIL and problem in result.evidence


def test_two_sign_offs_of_one_candidate_are_refused(tmp_path: Path) -> None:
    evidence = tmp_path / "release-evidence.toml"
    evidence.write_text(SIGNED + SIGNED, encoding="utf-8")
    [result] = gate.check_sign_offs(TWO, _tag("rc/v0.3.0-rc.2"), evidence)
    assert result.status == FAIL and "two sign-offs of rc/v0.3.0-rc.1" in result.evidence


# --- the command line ---


def test_full_mode_without_a_tag_exits_2(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["gate"]) == 2
    assert "full mode needs --tag" in capsys.readouterr().err


def test_the_tag_command_prints_the_workflow_outputs(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["tag", "rc/v0.3.0-rc.12"]) == 0
    assert capsys.readouterr().out.split() == [
        "tag=rc/v0.3.0-rc.12",
        "kind=rc",
        "base=0.3.0",
        "version=0.3.0rc12",
        "prerelease=true",
    ]
    assert main(["tag", "v0.3"]) == 1


def test_the_module_runs_as_a_script() -> None:
    done = subprocess.run(
        [sys.executable, "-m", "release_gate", "tag", "v0.3.0"],
        capture_output=True,
        text=True,
        check=False,
        cwd=ROOT,
        env={"PYTHONPATH": str(ROOT / "tools/release"), "PATH": ""},
    )
    assert done.returncode == 0 and "version=0.3.0" in done.stdout


def _tag(name: str) -> gate.Tag:
    return gate.parse_tag(name)
