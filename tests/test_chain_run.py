# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The chain run (tools/chain_run, spec 011 quickstart scenario 11) on a small synthetic record: the real chain
over the installed packages, a read tool and a write tool, and the checks the review gate relies on."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from chain_run.checks import audit_problems, tree_digest
from chain_run.cli import main
from chain_run.run import run

NOTES = "the lamp sweep notes, a line the audit must never repeat\nsecond line of the notes file\n"


def make_record_copy(tmp_path: Path) -> Path:
    project = tmp_path / "record"
    (project / "hw").mkdir(parents=True)
    (project / "hw" / "product.yaml").write_text(NOTES, encoding="utf-8")
    (project / "hw" / "parts").mkdir()
    (project / "hw" / "parts" / "bracket.yaml").write_text("id: bracket\n", encoding="utf-8")
    return project


def test_the_run_leaves_the_record_byte_identical_and_its_envelopes_and_audit_pass(tmp_path: Path) -> None:
    project = make_record_copy(tmp_path)
    before = tree_digest(project / "hw")

    report = run(project, tmp_path / "out", calls=3)

    assert report.problems == []
    assert (report.unchanged_after_read, report.unchanged_after_write) == (True, True)
    assert tree_digest(project / "hw") == before
    assert before[1] == 2
    # 2 checked calls, 1 + 3 timed read calls, 1 write call, 1 + 3 timed write calls.
    assert (report.envelope_count, report.audit_lines) == (11, 11)
    written = sorted((tmp_path / "out").glob("envelope-*.json"))
    assert len(written) == 11
    statuses = {json.loads(path.read_text(encoding="utf-8"))["status"] for path in written}
    assert statuses == {"ok", "error"}  # the one malformed call is the error


def test_a_second_run_on_the_same_copy_is_refused_before_it_calls_anything(tmp_path: Path) -> None:
    project = make_record_copy(tmp_path)
    run(project, tmp_path / "out", calls=1)

    with pytest.raises(SystemExit, match="already holds an audit"):
        run(project, tmp_path / "again", calls=1)

    assert not (tmp_path / "again").exists()


def test_the_audit_check_names_a_value_repeated_from_the_arguments_or_the_record(tmp_path: Path) -> None:
    project = make_record_copy(tmp_path)
    run(project, tmp_path / "out", calls=1)
    lines = (tmp_path / "out" / "audit.jsonl").read_text(encoding="utf-8").splitlines()
    wires = {
        json.loads(line)["call_id"]: {"provenance": json.loads(line).get("provenance")} for line in lines
    }

    assert audit_problems(lines, wires, ["no such text"]) == []
    assert audit_problems(lines, wires, ["synthetic.read"]) == ["the audit holds 1 forbidden text(s)"]
    assert audit_problems(lines[:-1], wires, [])  # one call without its audit line


def test_the_tree_digest_changes_when_a_record_file_changes(tmp_path: Path) -> None:
    project = make_record_copy(tmp_path)
    before = tree_digest(project / "hw")

    (project / "hw" / "parts" / "bracket.yaml").write_text("id: other\n", encoding="utf-8")

    assert tree_digest(project / "hw") != before


def test_main_exits_zero_on_a_clean_run_and_prints_no_record_file_name(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    project = make_record_copy(tmp_path)

    assert main(["--record-copy", str(project), "--out", str(tmp_path / "out")]) == 0

    printed = capsys.readouterr().out
    assert "unchanged after the read tool: True" in printed
    assert "product.yaml" not in printed
    assert "bracket" not in printed
