# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""fidelity: the derived basis of a bought part, the findings of its check and whether it counts as a pass, row by
row of spec 005's decision table (FR-012 to FR-017, FR-085), and the no-follow, one-handle reads of each part.yaml,
model.py and STEP artifact (FR-080, security review S3).

The test filesystem may be mounted noatime or relatime, so "not read" isn't proven by an unchanged access time.
`watching` records every way a file can be reached while the check runs: each `os.open`, each open by path
(`open`, `io.open`, `Path.open`, `Path.read_bytes`, `Path.read_text`), and each `os.stat` or `Path.stat` that
follows a link, by the device and inode of the file reached. A file outside the record is unread when its inode is
never reached that way and its bytes are unchanged."""

from __future__ import annotations

import builtins
import hashlib
import io
import os
import signal
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from types import FrameType
from typing import Any

import pytest
import yaml
from benchhand_core.flow import merge
from benchhand_core.record import documents, fidelity, store
from benchhand_core.record.errors import WorkLimit
from benchhand_core.record.finding import Finding, Severity
from benchhand_core.record.model import Part
from benchhand_core.record.validate import validate

STEP_BYTES = b"ISO-10303-21;\nHEADER;\nFILE_NAME('bearing.step');\nENDSEC;\nEND-ISO-10303-21;\n"
STEP_SHA = hashlib.sha256(STEP_BYTES).hexdigest()
OTHER_BYTES = b"ISO-10303-21;\nHEADER;\nFILE_NAME('another bearing.step');\nENDSEC;\nEND-ISO-10303-21;\n"
STEP_FILE = "bearing.step"
URL = "https://example.com/catalogue/bearing-625"
PN = "BRG-0001"
OTHER = "BRG-0002"
ENVELOPE_NAME = "model.py"
PART_FILE = "part.yaml"

FIDELITY_CODES = {
    "part.fidelity_envelope",
    "part.dimension_source_missing",
    "part.envelope_missing",
    "part.step_missing",
    "part.step_changed",
}
AS_BOUGHT, ENVELOPE, NOT_CLEARED = (
    fidelity.Basis.as_bought,
    fidelity.Basis.envelope,
    fidelity.Basis.not_cleared,
)
WARNING, ERROR = Severity.warning, Severity.error

Step = str | bytes | None
"""A part's STEP: None, "url" (named by url and sha256, no artifact), "named" (an artifact with no file) or the
bytes of its named artifact's file."""


def part_folder(pn: str) -> str:
    return f"{documents.PARTS_DIR}/{pn}"


def part_path(pn: str) -> str:
    return f"{part_folder(pn)}/{PART_FILE}"


def envelope_path(pn: str) -> str:
    return f"{part_folder(pn)}/{ENVELOPE_NAME}"


def artifact(pn: str) -> str:
    """The STEP artifact as the record names it, relative to the authored folder."""
    return f"parts/{pn}/sources/{STEP_FILE}"


def artifact_path(pn: str) -> str:
    return f"hw/{artifact(pn)}"


def bought_part(pn: str, *, source: bool, step: Step) -> dict[str, Any]:
    part: dict[str, Any] = {
        "PN": pn,
        "rev": "X1",
        "title": "Deep groove ball bearing",
        "material": "Bearing steel",
        "process": "purchased",
        "finish": "As supplied",
        "mass_target": 5,
        "make_buy": "buy",
    }
    geometry: dict[str, Any] = {}
    if source:
        geometry["dimension_source"] = {
            "kind": "datasheet",
            "reference": "Supplier catalogue, dimensions table",
            "url": URL,
            "accessed": "2026-11-28",
        }
    if step == "url":
        geometry["step"] = {"origin": "supplier", "sha256": STEP_SHA, "url": URL, "accessed": "2026-11-28"}
    elif step is not None:
        geometry["step"] = {"origin": "supplier", "sha256": STEP_SHA, "artifact": artifact(pn)}
    if geometry:
        part["bought_geometry"] = geometry
    return part


def write_part(root: Path, part: dict[str, Any]) -> Path:
    folder = root / part_folder(part["PN"])
    folder.mkdir(parents=True, exist_ok=True)
    (folder / PART_FILE).write_text(yaml.safe_dump(part, sort_keys=False), encoding="utf-8")
    return folder


def make(root: Path, pn: str, *, envelope: bool, source: bool, step: Step = None) -> Path:
    """A bought part and its folder: a model.py when `envelope`, and the STEP file when `step` is its bytes."""
    folder = write_part(root, bought_part(pn, source=source, step=step))
    if envelope:
        (folder / ENVELOPE_NAME).write_text("import cadquery\n", encoding="utf-8")
    if isinstance(step, bytes):
        (folder / "sources").mkdir()
        (folder / "sources" / STEP_FILE).write_bytes(step)
    return folder


@pytest.fixture
def root(tmp_path: Path) -> Path:
    project = tmp_path / "project"
    (project / documents.PARTS_DIR).mkdir(parents=True)
    return project


@pytest.fixture
def outside(tmp_path: Path) -> Path:
    """A folder outside the record holding a model.py and a STEP whose bytes match the recorded sha256, so a
    read that followed a link to them would count."""
    folder = tmp_path / "outside"
    (folder / "sources").mkdir(parents=True)
    (folder / ENVELOPE_NAME).write_bytes(b"raise SystemExit('outside')\n")
    (folder / "sources" / STEP_FILE).write_bytes(STEP_BYTES)
    return folder


# --- what the check reaches ------------------------------------------------------------------------------------

Identity = tuple[int, int]

_REAL_STAT = os.stat
_REAL_OPEN = os.open


def _identity(target: Any) -> Identity | None:
    """The device and inode `target` names, following links, or None when it names nothing."""
    try:
        status = os.fstat(target) if isinstance(target, int) else _REAL_STAT(target)
    except (OSError, TypeError, ValueError):
        return None
    return (status.st_dev, status.st_ino)


@dataclass
class Access:
    """What the check reached while it was watched: the names `os.open` was asked for, every file opened (by
    `os.open`, or by path), and every file a stat reached by following a link."""

    names: list[str] = field(default_factory=list)
    opened: Counter[Identity] = field(default_factory=Counter)
    followed: set[Identity] = field(default_factory=set)
    inside: int = 0  # how deep in a recorded open by path the call is: an open it makes is the same open

    def open(self, target: Any) -> None:
        if (found := _identity(target)) is not None:
            self.opened[found] += 1

    def follow(self, status: os.stat_result) -> None:
        self.followed.add((status.st_dev, status.st_ino))

    def opens_of(self, path: Path) -> int:
        """How many times the file at `path` was opened."""
        return self.opened[(status := path.stat()).st_dev, status.st_ino]

    def touched(self, path: Path) -> bool:
        """Whether the file at `path` was opened, or reached by a stat that followed a link."""
        found = _identity(path)
        return found in self.opened or found in self.followed

    def os_open(self, path: Any, flags: int, mode: int = 0o777, *, dir_fd: int | None = None) -> int:
        self.names.append(os.fsdecode(path))
        fd = _REAL_OPEN(path, flags, mode, dir_fd=dir_fd)
        self.open(fd)
        return fd

    def opening(self, real: Callable[..., Any]) -> Callable[..., Any]:
        """`real`, an open by path, that records the file it reaches. An open of a handle already open (an int)
        isn't counted again: its file was counted when `os.open` opened it. Nor is the open an open by path makes
        (`Path.open` calls `io.open`)."""

        def recorded(target: Any, *args: Any, **kwargs: Any) -> Any:
            if not isinstance(target, int) and not self.inside:
                self.open(target)
            self.inside += 1
            try:
                return real(target, *args, **kwargs)
            finally:
                self.inside -= 1

        return recorded

    def statting(self, real: Callable[..., os.stat_result]) -> Callable[..., os.stat_result]:
        """`real`, a stat, that records the file it reaches when it follows a link."""

        def recorded(target: Any, *args: Any, follow_symlinks: bool = True, **kwargs: Any) -> os.stat_result:
            status = real(target, *args, follow_symlinks=follow_symlinks, **kwargs)
            if follow_symlinks:
                self.follow(status)
            return status

        return recorded


_OPENS_BY_PATH: tuple[tuple[Any, str], ...] = (
    (builtins, "open"),
    (io, "open"),
    (Path, "open"),
    (Path, "read_bytes"),
    (Path, "read_text"),
)


@contextmanager
def watching() -> Iterator[Access]:
    """Every open and every link-following stat, recorded while the block runs."""
    seen = Access()
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(os, "open", seen.os_open)
        patch.setattr(os, "stat", seen.statting(_REAL_STAT))
        patch.setattr(Path, "stat", seen.statting(Path.stat))
        for owner, name in _OPENS_BY_PATH:
            patch.setattr(owner, name, seen.opening(getattr(owner, name)))
        yield seen


@pytest.fixture
def alarm() -> Iterator[None]:
    """Fail a test that blocks for more than five seconds instead of hanging the run."""

    def blocked(_signum: int, _frame: FrameType | None) -> None:
        raise TimeoutError("the check blocked")

    previous = signal.signal(signal.SIGALRM, blocked)
    signal.alarm(5)
    yield
    signal.alarm(0)
    signal.signal(signal.SIGALRM, previous)


Row = tuple[str, Severity, str | None, str | None]
"""A finding as a test compares it: its code, its severity, its project-relative path and its pointer."""

Reading = tuple[fidelity.Basis, list[Row], bool]
"""What a test expects of a part: its basis, its exact findings and whether it counts as a pass."""


def rows(findings: tuple[Finding, ...] | list[Finding]) -> list[Row]:
    return [(finding.code, finding.severity, finding.path, finding.pointer) for finding in findings]


def assess_one(root: Path, pn: str) -> fidelity.PartFidelity:
    assessed = fidelity.assess(root)
    assert list(assessed.parts) == [pn]
    assert assessed.unread == ()
    return assessed.parts[pn]


def assert_reading(reading: fidelity.PartFidelity, expected: Reading, pn: str, root: Path) -> None:
    """The basis, the exact findings and counts_as_pass; each finding names the part and quotes no host path,
    no file bytes and no hash."""
    basis, findings, passes = expected
    assert reading.basis is basis
    assert rows(reading.findings) == findings
    assert fidelity.counts_as_pass(reading.basis, reading.findings) is passes
    for finding in reading.findings:
        assert finding.subject == pn
        assert_quotes_nothing(finding, root)


def assert_quotes_nothing(finding: Finding, root: Path) -> None:
    assert str(root.parent) not in finding.message
    assert str(root.parent) not in (finding.path or "")
    assert STEP_SHA not in finding.message
    assert "ISO-10303" not in finding.message


def warned(pn: str) -> Row:
    return ("part.fidelity_envelope", WARNING, part_path(pn), "/bought_geometry/dimension_source")


def no_source(pn: str) -> Row:
    return ("part.dimension_source_missing", ERROR, part_path(pn), None)


def no_envelope(pn: str) -> Row:
    return ("part.envelope_missing", ERROR, envelope_path(pn), None)


def missing(pn: str) -> Row:
    return ("part.step_missing", ERROR, artifact_path(pn), None)


def changed(pn: str) -> Row:
    return ("part.step_changed", ERROR, artifact_path(pn), None)


def refused(path: str) -> Row:
    return ("record.path_refused", ERROR, path, None)


def step_refused(pn: str) -> Row:
    """A STEP artifact refused: located at its part's part.yaml and the artifact field, never at its own path."""
    return ("record.path_refused", ERROR, part_path(pn), "/bought_geometry/step/artifact")


@dataclass(frozen=True)
class Case:
    """One row of the decision table, as one bought part."""

    envelope: bool
    source: bool
    step: Step
    expected: Callable[[str], Reading]


TABLE = {
    "envelope and source, no STEP": Case(True, True, None, lambda pn: (ENVELOPE, [warned(pn)], True)),
    "a STEP named by url and sha256, no artifact": Case(False, False, "url", lambda _: (AS_BOUGHT, [], True)),
    "a named artifact whose bytes match": Case(False, False, STEP_BYTES, lambda _: (AS_BOUGHT, [], True)),
    "envelope, no source": Case(True, False, None, lambda pn: (NOT_CLEARED, [no_source(pn)], False)),
    "source, no envelope": Case(False, True, None, lambda pn: (NOT_CLEARED, [no_envelope(pn)], False)),
    "neither": Case(False, False, None, lambda pn: (NOT_CLEARED, [no_source(pn), no_envelope(pn)], False)),
    "envelope and source, the named artifact missing": Case(
        True, True, "named", lambda pn: (ENVELOPE, [missing(pn), warned(pn)], False)
    ),
    "envelope and source, the named artifact changed": Case(
        True, True, OTHER_BYTES, lambda pn: (ENVELOPE, [changed(pn), warned(pn)], False)
    ),
    "envelope, no source, the named artifact missing": Case(
        True, False, "named", lambda pn: (NOT_CLEARED, [missing(pn), no_source(pn)], False)
    ),
    "source, no envelope, the named artifact changed": Case(
        False, True, OTHER_BYTES, lambda pn: (NOT_CLEARED, [changed(pn), no_envelope(pn)], False)
    ),
    "neither, the named artifact changed": Case(
        False,
        False,
        OTHER_BYTES,
        lambda pn: (NOT_CLEARED, [changed(pn), no_source(pn), no_envelope(pn)], False),
    ),
}


@pytest.mark.parametrize("case", TABLE.values(), ids=TABLE.keys())
def test_each_row_of_the_decision_table(root: Path, case: Case) -> None:
    make(root, PN, envelope=case.envelope, source=case.source, step=case.step)

    reading = assess_one(root, PN)

    assert_reading(reading, case.expected(PN), PN, root)
    assert fidelity.check(root) == list(reading.findings)


def test_each_file_the_check_reads_is_opened_once(root: Path) -> None:
    folder = make(root, PN, envelope=True, source=True, step=OTHER_BYTES)

    with watching() as seen:
        findings = fidelity.check(root)

    assert rows(findings) == [changed(PN), warned(PN)]
    assert seen.opens_of(folder / PART_FILE) == 1
    assert seen.opens_of(folder / "sources" / STEP_FILE) == 1
    assert seen.opens_of(folder / ENVELOPE_NAME) == 1


def test_a_step_named_by_url_is_never_checked_for_bytes(root: Path) -> None:
    make(root, PN, envelope=False, source=False, step="url")

    with watching() as seen:
        reading = assess_one(root, PN)

    assert reading.basis is AS_BOUGHT
    assert STEP_FILE not in seen.names and "sources" not in seen.names


def test_the_sc_003_four_parts(root: Path) -> None:
    make(root, "BRG-0001", envelope=True, source=True)
    make(root, "BRG-0002", envelope=False, source=False, step="url")
    make(root, "BRG-0003", envelope=True, source=False)
    make(root, "BRG-0004", envelope=False, source=True)

    assessed = fidelity.assess(root).parts

    assert_reading(assessed["BRG-0001"], (ENVELOPE, [warned("BRG-0001")], True), "BRG-0001", root)
    assert_reading(assessed["BRG-0002"], (AS_BOUGHT, [], True), "BRG-0002", root)
    assert_reading(assessed["BRG-0003"], (NOT_CLEARED, [no_source("BRG-0003")], False), "BRG-0003", root)
    assert_reading(assessed["BRG-0004"], (NOT_CLEARED, [no_envelope("BRG-0004")], False), "BRG-0004", root)


def test_a_made_part_has_no_basis_and_no_finding(root: Path) -> None:
    made = bought_part("FRM-0001", source=False, step=None) | {"make_buy": "make", "process": "fdm"}
    write_part(root, made)

    assert fidelity.assess(root) == fidelity.RecordFidelity({}, ())
    assert fidelity.check(root) == []


def test_validate_gives_none_of_the_fidelity_findings(template: Path) -> None:
    make(template, "BRG-0001", envelope=True, source=True)
    make(template, "BRG-0002", envelope=False, source=False, step="url")
    make(template, "BRG-0003", envelope=True, source=False, step="named")
    make(template, "BRG-0004", envelope=False, source=True, step=OTHER_BYTES)
    assert {finding.code for finding in fidelity.check(template)} == FIDELITY_CODES

    codes = {finding.code for finding in validate(template)}

    assert not codes & FIDELITY_CODES


def test_the_basis_has_three_values_and_the_stage_domain_stays_f0_to_f3() -> None:
    assert {basis.value for basis in fidelity.Basis} == {"F3-as-bought", "F3-envelope", "not cleared"}
    assert merge.FIDELITIES == ("F0", "F1", "F2", "F3")


# --- the basis is derived from the part: a settled match can't clear a part with no STEP -----------------------


@pytest.mark.parametrize("matched", [True, False], ids=["matched", "unmatched"])
@pytest.mark.parametrize("envelope", [True, False], ids=["envelope", "no-envelope"])
@pytest.mark.parametrize("source", [True, False], ids=["source", "no-source"])
def test_a_part_without_a_step_is_never_as_bought_whatever_the_caller_passes(
    source: bool, envelope: bool, matched: bool
) -> None:
    bare = Part.model_validate(bought_part(PN, source=source, step=None))

    expected = ENVELOPE if envelope and source else NOT_CLEARED
    assert fidelity.basis(bare, envelope, artifact_matched=matched) is expected


def test_a_step_with_no_artifact_counts_and_a_named_one_only_once_its_bytes_matched() -> None:
    by_url = Part.model_validate(bought_part(PN, source=False, step="url"))
    named = Part.model_validate(bought_part(PN, source=False, step="named"))

    assert fidelity.basis(by_url, False) is AS_BOUGHT
    assert fidelity.basis(named, False) is NOT_CLEARED
    assert fidelity.basis(named, False, artifact_matched=True) is AS_BOUGHT


# --- a counting STEP beside a hostile model.py: model.py isn't opened ------------------------------------------


def hostile_envelope(folder: Path, outside: Path, kind: str) -> None:
    target = folder / ENVELOPE_NAME
    if kind == "link":
        target.symlink_to(outside / ENVELOPE_NAME)
    else:
        os.mkfifo(target)


@pytest.mark.usefixtures("alarm")
@pytest.mark.parametrize("kind", ["link", "fifo"])
@pytest.mark.parametrize("step", ["url", STEP_BYTES], ids=["url", "matching-artifact"])
def test_a_counting_step_beside_a_hostile_model_py_gives_no_finding(
    root: Path, outside: Path, kind: str, step: Step
) -> None:
    folder = make(root, PN, envelope=False, source=False, step=step)
    hostile_envelope(folder, outside, kind)

    with watching() as seen:
        reading = assess_one(root, PN)

    assert_reading(reading, (AS_BOUGHT, [], True), PN, root)
    assert ENVELOPE_NAME not in seen.names
    assert not seen.touched(outside / ENVELOPE_NAME)
    # a FIFO is never stat-followed or opened, nor a link followed
    assert not seen.touched(folder / ENVELOPE_NAME)
    assert seen.opens_of(folder / PART_FILE) == 1


# --- no counting STEP: a link or a non-regular file is refused, and isn't read ---------------------------------


@pytest.mark.usefixtures("alarm")
@pytest.mark.parametrize("kind", ["link", "fifo"])
def test_a_model_py_that_is_a_link_or_a_fifo_is_refused_and_counts_as_absent(
    root: Path, outside: Path, kind: str
) -> None:
    folder = make(root, PN, envelope=False, source=True)
    hostile_envelope(folder, outside, kind)
    before = (outside / ENVELOPE_NAME).read_bytes()

    with watching() as seen:
        reading = assess_one(root, PN)

    expected = (NOT_CLEARED, [refused(envelope_path(PN)), no_envelope(PN)], False)
    assert_reading(reading, expected, PN, root)
    assert not seen.touched(outside / ENVELOPE_NAME)
    assert (outside / ENVELOPE_NAME).read_bytes() == before


def test_a_step_linked_outside_is_refused_and_isnt_read(root: Path, outside: Path) -> None:
    folder = make(root, PN, envelope=True, source=True, step="named")
    (folder / "sources").mkdir()
    (folder / "sources" / STEP_FILE).symlink_to(outside / "sources" / STEP_FILE)

    with watching() as seen:
        reading = assess_one(root, PN)

    assert_reading(reading, (ENVELOPE, [step_refused(PN), warned(PN)], False), PN, root)
    assert not seen.touched(outside / "sources" / STEP_FILE)
    assert (outside / "sources" / STEP_FILE).read_bytes() == STEP_BYTES


def test_a_step_under_a_linked_folder_is_refused_and_isnt_read(root: Path, outside: Path) -> None:
    folder = make(root, PN, envelope=True, source=True, step="named")
    (folder / "sources").symlink_to(outside / "sources", target_is_directory=True)

    with watching() as seen:
        reading = assess_one(root, PN)

    assert_reading(reading, (ENVELOPE, [step_refused(PN), warned(PN)], False), PN, root)
    assert not seen.touched(outside / "sources" / STEP_FILE)
    assert not seen.touched(outside / "sources")
    assert (outside / "sources" / STEP_FILE).read_bytes() == STEP_BYTES


@pytest.mark.usefixtures("alarm")
@pytest.mark.parametrize("kind", ["folder", "fifo"])
def test_a_step_artifact_that_is_a_folder_or_a_fifo_is_refused_without_blocking(
    root: Path, kind: str
) -> None:
    folder = make(root, PN, envelope=True, source=True, step="named")
    (folder / "sources").mkdir()
    target = folder / "sources" / STEP_FILE
    if kind == "folder":
        target.mkdir()
    else:
        os.mkfifo(target)

    reading = assess_one(root, PN)

    assert_reading(reading, (ENVELOPE, [step_refused(PN), warned(PN)], False), PN, root)


def test_a_step_that_cannot_be_read_names_the_errno_and_doesnt_count(root: Path) -> None:
    folder = make(root, PN, envelope=True, source=True, step=STEP_BYTES)
    (folder / "sources" / STEP_FILE).chmod(0o000)
    if os.access(folder / "sources" / STEP_FILE, os.R_OK):
        pytest.skip("this user reads a file of mode 000")

    reading = assess_one(root, PN)

    unreadable = ("record.error", ERROR, part_path(PN), "/bought_geometry/step/artifact")
    assert_reading(reading, (ENVELOPE, [unreadable, warned(PN)], False), PN, root)
    assert reading.findings[0].message == "cannot be read: the system refused it (EACCES)"


# --- an artifact path that isn't a plain relative path is refused, and the check goes on ------------------------


def with_artifact(part: Part, text: str) -> Part:
    """`part` with its STEP artifact set to `text`, unchecked, as a caller could hand the check any part."""
    geometry = part.bought_geometry
    assert geometry is not None and geometry.step is not None
    step = geometry.step.model_copy(update={"artifact": text})
    return part.model_copy(update={"bought_geometry": geometry.model_copy(update={"step": step})})


def test_an_artifact_path_with_an_empty_segment_is_refused_and_the_next_part_is_assessed(root: Path) -> None:
    hostile = bought_part(PN, source=True, step="named")
    hostile["bought_geometry"]["step"]["artifact"] = f"parts/{PN}/sources//{STEP_FILE}"
    (write_part(root, hostile) / ENVELOPE_NAME).write_text("import cadquery\n", encoding="utf-8")
    make(root, OTHER, envelope=False, source=False, step=STEP_BYTES)

    findings = fidelity.check(root)

    assert rows(findings) == [step_refused(PN), warned(PN)]
    assert fidelity.assess(root).parts[OTHER].basis is AS_BOUGHT
    for finding in findings:
        assert "//" not in (finding.path or "") and "//" not in finding.message


@pytest.mark.parametrize("kind", ["climbing", "absolute"])
def test_an_artifact_path_that_climbs_or_is_absolute_is_refused_without_an_exception(
    root: Path, outside: Path, kind: str
) -> None:
    make(root, PN, envelope=True, source=True)
    make(root, OTHER, envelope=False, source=False, step=STEP_BYTES)
    target = outside / "sources" / STEP_FILE
    text = (
        str(target)
        if kind == "absolute"
        else f"parts/{PN}/sources/../../../../../outside/sources/{STEP_FILE}"
    )
    assert Path(os.path.normpath(root / "hw" / text)) == target  # followed, it would reach the outside STEP
    hostile = with_artifact(Part.model_validate(bought_part(PN, source=True, step="named")), text)
    counted = Part.model_validate(bought_part(OTHER, source=False, step=STEP_BYTES))

    with watching() as seen:
        reading = fidelity.assess_part(root, PN, hostile)
        other = fidelity.assess_part(root, OTHER, counted)

    assert_reading(reading, (ENVELOPE, [step_refused(PN), warned(PN)], False), PN, root)
    assert_reading(other, (AS_BOUGHT, [], True), OTHER, root)
    assert not seen.touched(target)
    assert text not in reading.findings[0].message


@pytest.mark.parametrize("kind", ["climbing", "absolute"])
def test_check_gives_the_contract_finding_for_a_climbing_or_absolute_artifact_and_the_sibling_is_unchanged(
    root: Path, outside: Path, kind: str
) -> None:
    target = outside / "sources" / STEP_FILE
    text = (
        str(target)
        if kind == "absolute"
        else f"parts/{PN}/sources/../../../../../outside/sources/{STEP_FILE}"
    )
    assert Path(os.path.normpath(root / "hw" / text)) == target  # followed, it would reach the outside STEP
    hostile = bought_part(PN, source=True, step="named")
    hostile["bought_geometry"]["step"]["artifact"] = text
    (write_part(root, hostile) / ENVELOPE_NAME).write_text("import cadquery\n", encoding="utf-8")
    make(root, OTHER, envelope=True, source=True, step=STEP_BYTES)

    with watching() as seen:
        findings = fidelity.check(root)
        assessed = fidelity.assess(root)

    assert rows(findings) == [("record.schema", ERROR, part_path(PN), None)]
    assert list(assessed.parts) == [OTHER]
    assert_reading(assessed.parts[OTHER], (AS_BOUGHT, [], True), OTHER, root)
    assert text not in findings[0].message
    assert not seen.touched(target)


# --- part discovery: a part.yaml reached through a link, or not a regular file, is refused and isn't read -------


def outside_part(outside: Path) -> Path:
    """A part folder outside the record whose part.yaml and model.py would clear the part, so a check that
    followed a link to it would give it a basis."""
    folder = outside / PN
    folder.mkdir()
    (folder / PART_FILE).write_text(yaml.safe_dump(bought_part(PN, source=True, step=None)), encoding="utf-8")
    (folder / ENVELOPE_NAME).write_text("import cadquery\n", encoding="utf-8")
    return folder


def hostile_part(folder: Path, away: Path, kind: str) -> None:
    if kind == "linked folder":
        folder.symlink_to(away, target_is_directory=True)
        return
    folder.mkdir()
    (folder / ENVELOPE_NAME).write_text("import cadquery\n", encoding="utf-8")
    target = folder / PART_FILE
    if kind == "linked part.yaml":
        target.symlink_to(away / PART_FILE)
    elif kind == "fifo part.yaml":
        os.mkfifo(target)
    else:
        target.mkdir()


@pytest.mark.usefixtures("alarm")
@pytest.mark.parametrize("kind", ["linked folder", "linked part.yaml", "fifo part.yaml", "folder part.yaml"])
def test_a_part_yaml_reached_through_a_link_or_not_a_regular_file_is_refused_and_isnt_read(
    root: Path, outside: Path, kind: str
) -> None:
    other = make(root, OTHER, envelope=True, source=True)
    away = outside_part(outside)
    before = (away / PART_FILE).read_bytes()
    hostile_part(root / part_folder(PN), away, kind)

    with watching() as seen:
        findings = fidelity.check(root)

    assert not seen.touched(away / PART_FILE)
    assert not seen.touched(away / ENVELOPE_NAME)
    assert rows(findings) == [refused(part_path(PN)), warned(OTHER)]
    assert_quotes_nothing(findings[0], root)
    assert (away / PART_FILE).read_bytes() == before
    assert seen.opens_of(other / PART_FILE) == 1
    assert seen.opens_of(other / ENVELOPE_NAME) == 1
    assessed = fidelity.assess(root)
    assert list(assessed.parts) == [OTHER]
    assert_reading(assessed.parts[OTHER], (ENVELOPE, [warned(OTHER)], True), OTHER, root)


def test_a_linked_record_root_is_refused_and_nothing_below_it_is_read(tmp_path: Path, outside: Path) -> None:
    away = outside_part(outside)
    elsewhere = tmp_path / "elsewhere"
    (elsewhere / "parts").mkdir(parents=True)
    (elsewhere / "parts" / PN).symlink_to(away, target_is_directory=True)
    project = tmp_path / "project"
    project.mkdir()
    (project / "hw").symlink_to(elsewhere, target_is_directory=True)

    with watching() as seen:
        findings = fidelity.check(project)

    assert rows(findings) == [refused("hw")]
    assert not seen.touched(away / PART_FILE)


# --- a part folder that doesn't read has no basis, and gives its error -----------------------------------------


def test_a_part_yaml_that_fails_its_contract_has_no_basis_and_a_fixed_error(root: Path) -> None:
    hostile = bought_part(PN, source=True, step=None) | {"mass_target": "secret-value"}
    write_part(root, hostile)
    make(root, OTHER, envelope=True, source=True)

    assessed = fidelity.assess(root)

    assert rows(assessed.unread) == [("record.schema", ERROR, part_path(PN), None)]
    assert "secret-value" not in assessed.unread[0].message
    assert list(assessed.parts) == [OTHER]


def test_past_the_part_folder_bound_no_part_is_assessed(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    make(root, PN, envelope=True, source=True)
    make(root, OTHER, envelope=True, source=True)
    monkeypatch.setattr(store, "MAX_PART_FOLDERS", WorkLimit("record.max_part_folders", 1, "part folders"))

    assessed = fidelity.assess(root)

    assert rows(assessed.unread) == [("record.too_large", ERROR, documents.PARTS_DIR, None)]
    assert assessed.parts == {}


# --- containment during use ------------------------------------------------------------------------------------


def test_a_part_folder_swapped_for_a_link_between_the_open_and_the_hash_hashes_the_opened_file(
    root: Path, outside: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = make(root, PN, envelope=False, source=False, step=STEP_BYTES)
    (outside / "sources" / STEP_FILE).write_bytes(OTHER_BYTES)
    real_digest = fidelity._digest
    hashed: list[str] = []

    def swap_then_hash(fd: int) -> str:
        folder.rename(root.parent / "moved")
        folder.symlink_to(outside, target_is_directory=True)
        hashed.append(real_digest(fd))
        return hashed[-1]

    monkeypatch.setattr(fidelity, "_digest", swap_then_hash)

    with watching() as seen:
        reading = assess_one(root, PN)

    assert hashed == [STEP_SHA]
    assert_reading(reading, (AS_BOUGHT, [], True), PN, root)
    assert not seen.touched(outside / "sources" / STEP_FILE)
    assert (outside / "sources" / STEP_FILE).read_bytes() == OTHER_BYTES
