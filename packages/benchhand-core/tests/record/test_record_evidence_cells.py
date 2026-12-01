# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""rules/evidence_cells.py: each filled-in evidence cell of verification.csv names a current file the record
holds (FR-010 to FR-013, FR-039, FR-040). The location cases port the prototype's
test_evidence_paths.py `test_each_location_outside_the_record_is_refused` (reference_commit 412b5d9), judged
here by validate as well as by the assessment's PathJudge through the one shared rule."""

from __future__ import annotations

import builtins
import csv
import io
import os
import subprocess
from pathlib import Path
from typing import Any

import pytest
from benchhand_contracts import validate as validate_contract
from benchhand_core.record.evidence.path_judge import GitView, PathJudge, judge_all
from benchhand_core.record.evidence.paths import HOME, OUTSIDE, SCRATCH, PathQuery
from benchhand_core.record.finding import Finding
from benchhand_core.record.validate import validate

FINDING_ID = "https://benchhand.github.io/benchhand/contracts/common/finding.schema.json"
MATRIX = "hw/verification.csv"
HEADER = ["requirement", "method", "criteria", "result", "evidence"]
SWEEP = "hw/checks/sweep.json"
EVIDENCE_CODES = frozenset(
    {
        "verification.evidence_form",
        "verification.evidence_empty",
        "verification.evidence_location",
        "verification.evidence_not_regular",
        "verification.evidence_missing",
    }
)


@pytest.fixture
def root(lamp_arm: Path) -> Path:
    """The lamp-arm project with one current evidence file, hw/checks/sweep.json."""
    (lamp_arm / "hw/checks").mkdir()
    (lamp_arm / SWEEP).write_text("{}\n", encoding="utf-8")
    return lamp_arm


def set_cells(root: Path, cells: dict[int, tuple[str, str]], header: list[str] = HEADER) -> None:
    """Give the data rows at the keys of `cells` their (result, evidence), the matrix written with `header`."""
    with (root / MATRIX).open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    for index, (result, evidence) in cells.items():
        rows[index] |= {"result": result, "evidence": evidence}
    with (root / MATRIX).open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(header)
        writer.writerows([[row[name] for name in header] for row in rows])


def evidence_findings(root: Path) -> list[Finding]:
    return [finding for finding in validate(root) if finding.code in EVIDENCE_CODES]


def shown(findings: list[Finding]) -> list[tuple[str, str | None]]:
    return [(finding.code, finding.pointer) for finding in findings]


# --- form (FR-010) ---------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "cell",
    ["TBD", "todo", "N/A", "None", "-", "  tbd  ", "<path to the sweep result>", f"{SWEEP}:"],
    ids=["TBD", "todo", "N/A", "None", "dash", "padded", "angle-brackets", "trailing-colon"],
)
def test_each_placeholder_form_gives_one_form_finding_on_a_row_that_is_not_pass(
    root: Path, cell: str
) -> None:
    set_cells(root, {0: ("planned", cell)})
    findings = evidence_findings(root)
    # a form fault is the cell's one finding: no location or existence finding follows it (FR-026)
    assert shown(findings) == [("verification.evidence_form", "/0/evidence")]
    validate_contract(FINDING_ID, findings[0].model_dump(mode="json", exclude_unset=True))


def test_a_path_that_only_contains_a_placeholder_word_is_no_placeholder(root: Path) -> None:
    (root / "hw/checks/none").mkdir()
    (root / "hw/checks/none/todo.json").write_text("{}\n", encoding="utf-8")
    set_cells(root, {0: ("pass", "hw/checks/none/todo.json"), 1: ("pass", "hw/checks/<draft>.json")})
    assert shown(evidence_findings(root)) == [("verification.evidence_missing", "/1/evidence")]


# --- an empty cell (FR-012) ------------------------------------------------------------------------------


def test_a_pass_row_with_an_empty_cell_gives_one_empty_finding_and_a_planned_one_none(root: Path) -> None:
    set_cells(root, {0: ("pass", ""), 1: ("pass", "   "), 2: ("planned", "")})
    findings = evidence_findings(root)
    assert shown(findings) == [
        ("verification.evidence_empty", "/0/evidence"),
        ("verification.evidence_empty", "/1/evidence"),
    ]
    assert findings[0].message == "row 0 (line 2) states pass with no evidence: name the file that shows it"


def test_a_row_whose_result_breaks_its_contract_gets_no_empty_finding(root: Path) -> None:
    set_cells(root, {0: ("PASSED", "")})
    findings = validate(root)
    assert ("record.schema", "/0/result") in shown(findings)
    assert evidence_findings(root) == []


# --- location (FR-013, FR-040) ---------------------------------------------------------------------------

# evidence_paths.py's cases: each location outside the record, as a structured path (the cell is one path)
LOCATIONS = {
    "dotdot escape": ("../outside/result.json", OUTSIDE),
    "absolute outside": ("/etc/hosts.json", OUTSIDE),
    "home": ("~/measurements/result.csv", HOME),
    "tmp": ("/tmp/result.json", OUTSIDE),
    "var folders": ("/var/folders/ab/cd/result.json", OUTSIDE),
    "hw/.cad scratch": ("hw/.cad/builds.json", SCRATCH),
    "dotdot into scratch": ("hw/../.cad-work/layout/regional_v1.py", SCRATCH),
    ".cad-work scratch": (".cad-work/layout/regional_v1.py", SCRATCH),
}


@pytest.mark.parametrize(("cell", "problem"), LOCATIONS.values(), ids=LOCATIONS.keys())
def test_each_location_outside_the_record_gives_one_location_finding_before_existence(
    root: Path, cell: str, problem: str
) -> None:
    # the in-project files exist, so only location refuses them
    for scratch in ("hw/.cad/builds.json", ".cad-work/layout/regional_v1.py"):
        (root / scratch).parent.mkdir(parents=True, exist_ok=True)
        (root / scratch).write_text("scratch\n", encoding="utf-8")
    (root.parent / "outside").mkdir()
    (root.parent / "outside/result.json").write_text("outside\n", encoding="utf-8")
    set_cells(root, {0: ("planned", cell)})
    findings = evidence_findings(root)
    assert shown(findings) == [("verification.evidence_location", "/0/evidence")]
    assert findings[0].message.endswith(problem)


@pytest.mark.parametrize("cell", ["../outside/result.json", "~/measurements/result.csv", "OUTSIDE"])
def test_a_path_outside_the_project_is_named_as_outside_and_never_echoed(root: Path, cell: str) -> None:
    outside = root.parent / "outside"
    outside.mkdir()
    (outside / "result.json").write_text("outside\n", encoding="utf-8")
    cell = str(outside / "result.json") if cell == "OUTSIDE" else cell
    set_cells(root, {0: ("pass", cell)})
    [finding] = evidence_findings(root)
    text = finding.model_dump_json()
    assert finding.message.startswith("row 0 (line 2): the evidence path is ")
    for echoed in ("result.json", "measurements", str(root.parent), "outside/"):
        assert echoed not in text, text


def test_scratch_inside_the_project_is_named_by_its_project_path(root: Path) -> None:
    set_cells(root, {0: ("planned", "hw/../.cad-work/layout/regional_v1.py")})
    [finding] = evidence_findings(root)
    assert finding.message == f"row 0 (line 2): evidence .cad-work/layout/regional_v1.py {SCRATCH}"


@pytest.mark.parametrize(
    "cell",
    ["ABSOLUTE", "hw/../hw/checks/sweep.json", "hw//checks/sweep.json", "hw/checks/"],
    ids=["absolute-inside", "dotdot-inside", "empty-part", "trailing-slash"],
)
def test_a_path_inside_the_project_that_is_not_plain_and_relative_is_a_location_finding(
    root: Path, cell: str
) -> None:
    cell = str(root.resolve() / SWEEP) if cell == "ABSOLUTE" else cell
    set_cells(root, {0: ("pass", cell)})
    [finding] = evidence_findings(root)
    assert (finding.code, finding.pointer) == ("verification.evidence_location", "/0/evidence")
    assert finding.message.startswith(
        "row 0 (line 2): the evidence path is not a plain project-relative path"
    )
    assert str(root.resolve()) not in finding.model_dump_json()


def test_a_dot_slash_path_to_a_current_file_is_clean(root: Path) -> None:
    set_cells(root, {0: ("pass", f"./{SWEEP}")})
    assert evidence_findings(root) == []


TABLE = [*(cell for cell, _ in LOCATIONS.values()), SWEEP, "hw/checks/absent.json", "hw/checks"]


@pytest.mark.parametrize("cell", TABLE)
def test_validate_and_the_path_judge_give_each_path_the_same_location_verdict(root: Path, cell: str) -> None:
    """FR-013: one location rule. PathJudge refuses a path by location (home, outside, scratch) exactly when
    validate gives it a location finding, with the same reason; its git step is not reached here."""
    set_cells(root, {0: ("planned", cell)})
    located = [
        finding for finding in evidence_findings(root) if finding.code == "verification.evidence_location"
    ]
    verdict = PathJudge(root, GitView(not_worktree=True)).judge(PathQuery(cell, True))
    if verdict.problem in (HOME, OUTSIDE, SCRATCH):
        assert [finding.message.endswith(verdict.problem) for finding in located] == [True]
    else:
        assert (verdict.problem, located) == (None, [])


# --- links and files that are not regular (FR-039) --------------------------------------------------------


@pytest.fixture
def opened(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The name of each path validate opens, through os.open or the io open."""
    names: list[str] = []
    real_os_open, real_io_open = os.open, io.open

    def os_open(path: Any, *args: Any, **kwargs: Any) -> int:
        names.append(os.fsdecode(path))
        return real_os_open(path, *args, **kwargs)

    def io_open(file: Any, *args: Any, **kwargs: Any) -> Any:
        names.append(os.fsdecode(file) if isinstance(file, (str, bytes, os.PathLike)) else repr(file))
        return real_io_open(file, *args, **kwargs)

    monkeypatch.setattr(os, "open", os_open)
    monkeypatch.setattr(io, "open", io_open)
    monkeypatch.setattr(builtins, "open", io_open)
    return names


def _links(root: Path) -> dict[str, str]:
    """A cell for each link case: a link to a current file, a link below a linked folder, a link out of the
    project, and a directory."""
    checks = root / "hw/checks"
    (checks / "to-sweep.json").symlink_to("sweep.json")
    (root / "hw/linked-checks").symlink_to("checks")
    outside = root.parent / "outside-target.json"
    outside.write_text("outside\n", encoding="utf-8")
    (checks / "to-outside.json").symlink_to(outside)
    return {
        "link to a current file": "hw/checks/to-sweep.json",
        "below a linked folder": "hw/linked-checks/sweep.json",
        "link out of the project": "hw/checks/to-outside.json",
        "directory": "hw/checks",
    }


def test_a_link_at_any_part_and_a_directory_each_give_a_not_regular_finding_and_no_read(
    root: Path, opened: list[str]
) -> None:
    cases = _links(root)
    set_cells(root, {index: ("pass", cell) for index, cell in enumerate(cases.values())})
    opened.clear()
    findings = evidence_findings(root)
    names = list(opened)

    assert shown(findings) == [
        ("verification.evidence_not_regular", f"/{index}/evidence") for index in range(len(cases))
    ]
    assert findings[0].message == (
        "row 0 (line 2): evidence hw/checks/to-sweep.json is a symbolic link or lies below one: cite the file itself"
    )
    assert findings[3].message == "row 3 (line 5): evidence hw/checks is not a regular file"
    # no cited file, link or link target is opened; the record's own documents are
    assert any(name.endswith("verification.csv") for name in names)
    cited = ("sweep.json", "to-sweep.json", "to-outside.json", "outside-target.json", "linked-checks")
    assert [name for name in names if Path(name).name in cited] == []


def test_a_fifo_gives_a_not_regular_finding_without_blocking(root: Path) -> None:
    os.mkfifo(root / "hw/checks/pipe.json")
    set_cells(root, {0: ("pass", "hw/checks/pipe.json")})
    assert shown(evidence_findings(root)) == [("verification.evidence_not_regular", "/0/evidence")]


def test_a_folder_swapped_for_a_link_after_its_check_is_refused_and_never_followed(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The walk opens each folder with O_NOFOLLOW, so a folder replaced by a link between its stat and its open
    fails the open instead of following the link to the current file it names."""
    set_cells(root, {0: ("pass", SWEEP)})
    real_stat = os.stat
    swapped: list[str] = []

    def swapping_stat(path: Any, *args: Any, **kwargs: Any) -> os.stat_result:
        found = real_stat(path, *args, **kwargs)
        if path == "checks" and kwargs.get("dir_fd") is not None and not swapped:
            os.rename(root / "hw/checks", root / "hw/checks-real")
            os.symlink("checks-real", root / "hw/checks")
            swapped.append(path)
        return found

    monkeypatch.setattr(os, "stat", swapping_stat)
    findings = evidence_findings(root)
    monkeypatch.undo()
    assert swapped == ["checks"]
    assert shown(findings) == [("verification.evidence_not_regular", "/0/evidence")]


# --- existence (FR-011) ----------------------------------------------------------------------------------


def test_a_missing_file_below_a_file_or_with_a_long_name_is_missing_and_a_long_name_is_not_echoed(
    root: Path,
) -> None:
    long = f"hw/checks/{'x' * 130}.json"
    set_cells(root, {0: ("planned", f"{SWEEP}/inner.json"), 1: ("pass", long)})
    findings = evidence_findings(root)
    assert shown(findings) == [
        ("verification.evidence_missing", "/0/evidence"),
        ("verification.evidence_missing", "/1/evidence"),
    ]
    assert findings[0].message == f"row 0 (line 2): evidence {SWEEP}/inner.json does not exist"
    assert findings[1].message == "row 1 (line 3): the evidence path does not exist"


# --- skips (FR-027) ----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("header", "why"),
    [
        (["requirement", "method", "criteria", "result"], "missing"),
        (["requirement", "method", "criteria", "result", "evidence", "evidence"], "named more than once"),
    ],
    ids=["missing", "duplicated"],
)
def test_an_unusable_evidence_column_names_the_evidence_check_skipped_once(
    root: Path, header: list[str], why: str
) -> None:
    with (root / MATRIX).open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    with (root / MATRIX).open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(header)
        writer.writerows([[row.get(name) or "TBD" for name in header] for row in rows])
    skips = [
        f for f in validate(root) if f.code == "record.check_skipped" and "verification evidence" in f.message
    ]
    assert [(f.subject, f.message) for f in skips] == [
        ("evidence", f"the verification evidence check is skipped: the column evidence is {why}")
    ]
    assert evidence_findings(root) == []


# --- no git, no subprocess (FR-013) ------------------------------------------------------------------------


def test_validate_starts_no_subprocess(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    class NoProcess(Exception):
        pass

    def refuse(*args: Any, **kwargs: Any) -> Any:
        raise NoProcess(args)

    for name in ("Popen", "run", "call", "check_call", "check_output"):
        monkeypatch.setattr(subprocess, name, refuse)
    for name in ("system", "posix_spawn", "posix_spawnp", "fork", "execv", "execve"):
        monkeypatch.setattr(os, name, refuse, raising=False)
    set_cells(
        root, {0: ("pass", SWEEP), 1: ("pass", "../outside.json"), 2: ("pass", "hw/checks/absent.json")}
    )

    assert shown(evidence_findings(root)) == [
        ("verification.evidence_location", "/1/evidence"),
        ("verification.evidence_missing", "/2/evidence"),
    ]
    # the assessment's path judge does run git, so the same refusal stops it
    with pytest.raises(NoProcess):
        judge_all(root, [PathQuery(SWEEP, True)])
