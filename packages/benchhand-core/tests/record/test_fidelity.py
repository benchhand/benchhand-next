# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""fidelity: the derived basis of a bought part, the findings of its check and whether it counts as a pass, row by
row of spec 005's decision table (FR-012 to FR-017, FR-085), and the no-follow, one-handle reads of its model.py
and STEP artifact (FR-080, security review S3).

The test filesystem may be mounted noatime or relatime, so "not opened" is proven by recording every `os.open`:
the name each call is asked for, and the device and inode of each file it opens. A file outside the record is
unread when its inode is never opened and its bytes are unchanged."""

from __future__ import annotations

import hashlib
import os
import signal
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from types import FrameType
from typing import Any

import pytest
import yaml
from benchhand_core.flow import merge
from benchhand_core.record import documents, fidelity
from benchhand_core.record.finding import Finding, Severity
from benchhand_core.record.model import Part
from benchhand_core.record.validate import validate

STEP_BYTES = b"ISO-10303-21;\nHEADER;\nFILE_NAME('bearing.step');\nENDSEC;\nEND-ISO-10303-21;\n"
STEP_SHA = hashlib.sha256(STEP_BYTES).hexdigest()
OTHER_BYTES = b"ISO-10303-21;\nHEADER;\nFILE_NAME('another bearing.step');\nENDSEC;\nEND-ISO-10303-21;\n"
STEP_FILE = "bearing.step"
URL = "https://example.com/catalogue/bearing-625"
PN = "BRG-0001"

FIDELITY_CODES = {
    fidelity.FIDELITY_ENVELOPE,
    fidelity.DIMENSION_SOURCE_MISSING,
    fidelity.ENVELOPE_MISSING,
    fidelity.STEP_MISSING,
    fidelity.STEP_CHANGED,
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


def envelope_path(pn: str) -> str:
    return f"{part_folder(pn)}/{fidelity.ENVELOPE_NAME}"


def artifact(pn: str) -> str:
    """The STEP artifact as the record names it, relative to the authored folder."""
    return f"{part_folder(pn).removeprefix(documents.HW + '/')}/sources/{STEP_FILE}"


def artifact_path(pn: str) -> str:
    return f"{documents.HW}/{artifact(pn)}"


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
    (folder / "part.yaml").write_text(yaml.safe_dump(part, sort_keys=False), encoding="utf-8")
    return folder


def make(root: Path, pn: str, *, envelope: bool, source: bool, step: Step = None) -> Path:
    """A bought part and its folder: a model.py when `envelope`, and the STEP file when `step` is its bytes."""
    folder = write_part(root, bought_part(pn, source=source, step=step))
    if envelope:
        (folder / fidelity.ENVELOPE_NAME).write_text("import cadquery\n", encoding="utf-8")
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
    (folder / fidelity.ENVELOPE_NAME).write_bytes(b"raise SystemExit('outside')\n")
    (folder / "sources" / STEP_FILE).write_bytes(STEP_BYTES)
    return folder


@dataclass
class Opens:
    """Every `os.open` call: the name asked for, and the (device, inode) of each file it opened."""

    names: list[str] = field(default_factory=list)
    inodes: set[tuple[int, int]] = field(default_factory=set)

    def opened(self, path: Path) -> bool:
        status = path.stat()
        return (status.st_dev, status.st_ino) in self.inodes


@pytest.fixture
def opens(monkeypatch: pytest.MonkeyPatch) -> Opens:
    record = Opens()
    real_open = os.open

    def recording(path: Any, flags: int, mode: int = 0o777, *, dir_fd: int | None = None) -> int:
        record.names.append(os.fsdecode(path))
        fd = real_open(path, flags, mode, dir_fd=dir_fd)
        status = os.fstat(fd)
        record.inodes.add((status.st_dev, status.st_ino))
        return fd

    monkeypatch.setattr(os, "open", recording)
    return record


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


Row = tuple[str, Severity, str | None]
"""A finding as a test compares it: its code, its severity and its project-relative path."""

Reading = tuple[fidelity.Basis, list[Row], bool]
"""What a test expects of a part: its basis, its exact findings and whether it counts as a pass."""


def rows(findings: tuple[Finding, ...] | list[Finding]) -> list[Row]:
    return [(finding.code, finding.severity, finding.path) for finding in findings]


def assess_one(root: Path, pn: str) -> fidelity.PartFidelity:
    assessed = fidelity.assess(root)
    assert list(assessed) == [pn]
    return assessed[pn]


def assert_reading(reading: fidelity.PartFidelity, expected: Reading, pn: str, root: Path) -> None:
    """The basis, the exact findings and counts_as_pass; each finding names the part and quotes no host path,
    no file bytes and no hash."""
    basis, findings, passes = expected
    assert reading.basis is basis
    assert rows(reading.findings) == findings
    assert fidelity.counts_as_pass(reading.basis, reading.findings) is passes
    for finding in reading.findings:
        assert finding.subject == pn
        assert str(root.parent) not in finding.message
        assert STEP_SHA not in finding.message
        assert "ISO-10303" not in finding.message


def warned(pn: str) -> Row:
    return (fidelity.FIDELITY_ENVELOPE, WARNING, documents.part(pn).path)


def no_source(pn: str) -> Row:
    return (fidelity.DIMENSION_SOURCE_MISSING, ERROR, documents.part(pn).path)


def no_envelope(pn: str) -> Row:
    return (fidelity.ENVELOPE_MISSING, ERROR, envelope_path(pn))


def missing(pn: str) -> Row:
    return (fidelity.STEP_MISSING, ERROR, artifact_path(pn))


def changed(pn: str) -> Row:
    return (fidelity.STEP_CHANGED, ERROR, artifact_path(pn))


def refused(path: str) -> Row:
    return ("record.path_refused", ERROR, path)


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


def test_only_the_envelope_part_and_a_counting_step_count_as_a_pass() -> None:
    passing = {name for name, case in TABLE.items() if case.expected(PN)[2]}
    assert passing == {
        "envelope and source, no STEP",
        "a STEP named by url and sha256, no artifact",
        "a named artifact whose bytes match",
    }


def test_a_step_named_by_url_is_never_checked_for_bytes(root: Path, opens: Opens) -> None:
    make(root, PN, envelope=False, source=False, step="url")

    assert assess_one(root, PN).basis is AS_BOUGHT
    assert STEP_FILE not in opens.names and "sources" not in opens.names


def test_the_sc_003_four_parts(root: Path) -> None:
    make(root, "BRG-0001", envelope=True, source=True)
    make(root, "BRG-0002", envelope=False, source=False, step="url")
    make(root, "BRG-0003", envelope=True, source=False)
    make(root, "BRG-0004", envelope=False, source=True)

    assessed = fidelity.assess(root)

    assert_reading(assessed["BRG-0001"], (ENVELOPE, [warned("BRG-0001")], True), "BRG-0001", root)
    assert_reading(assessed["BRG-0002"], (AS_BOUGHT, [], True), "BRG-0002", root)
    assert_reading(assessed["BRG-0003"], (NOT_CLEARED, [no_source("BRG-0003")], False), "BRG-0003", root)
    assert_reading(assessed["BRG-0004"], (NOT_CLEARED, [no_envelope("BRG-0004")], False), "BRG-0004", root)


def test_a_made_part_has_no_basis_and_no_finding(root: Path) -> None:
    made = bought_part("FRM-0001", source=False, step=None) | {"make_buy": "make", "process": "fdm"}
    write_part(root, made)

    assert fidelity.assess(root) == {}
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


def test_basis_reads_the_table_from_the_settled_facts() -> None:
    sourced = Part.model_validate(bought_part(PN, source=True, step=None))
    bare = Part.model_validate(bought_part(PN, source=False, step=None))

    assert fidelity.basis(bare, False, step_counts=True) is AS_BOUGHT
    assert fidelity.basis(sourced, True, step_counts=False) is ENVELOPE
    assert fidelity.basis(sourced, False, step_counts=False) is NOT_CLEARED
    assert fidelity.basis(bare, True, step_counts=False) is NOT_CLEARED


# --- a counting STEP beside a hostile model.py: model.py isn't opened ------------------------------------------


def hostile_envelope(folder: Path, outside: Path, kind: str) -> None:
    target = folder / fidelity.ENVELOPE_NAME
    if kind == "link":
        target.symlink_to(outside / fidelity.ENVELOPE_NAME)
    else:
        os.mkfifo(target)


@pytest.mark.usefixtures("alarm")
@pytest.mark.parametrize("kind", ["link", "fifo"])
@pytest.mark.parametrize("step", ["url", STEP_BYTES], ids=["url", "matching-artifact"])
def test_a_counting_step_beside_a_hostile_model_py_gives_no_finding(
    root: Path, outside: Path, opens: Opens, kind: str, step: Step
) -> None:
    folder = make(root, PN, envelope=False, source=False, step=step)
    hostile_envelope(folder, outside, kind)

    reading = assess_one(root, PN)

    assert_reading(reading, (AS_BOUGHT, [], True), PN, root)
    assert fidelity.ENVELOPE_NAME not in opens.names
    assert not opens.opened(outside / fidelity.ENVELOPE_NAME)


# --- no counting STEP: a link or a non-regular file is refused, and isn't read ---------------------------------


@pytest.mark.usefixtures("alarm")
@pytest.mark.parametrize("kind", ["link", "fifo"])
def test_a_model_py_that_is_a_link_or_a_fifo_is_refused_and_counts_as_absent(
    root: Path, outside: Path, opens: Opens, kind: str
) -> None:
    folder = make(root, PN, envelope=False, source=True)
    hostile_envelope(folder, outside, kind)
    before = (outside / fidelity.ENVELOPE_NAME).read_bytes()

    reading = assess_one(root, PN)

    expected = (NOT_CLEARED, [refused(envelope_path(PN)), no_envelope(PN)], False)
    assert_reading(reading, expected, PN, root)
    assert not opens.opened(outside / fidelity.ENVELOPE_NAME)
    assert (outside / fidelity.ENVELOPE_NAME).read_bytes() == before


def test_a_step_linked_outside_is_refused_and_isnt_read(root: Path, outside: Path, opens: Opens) -> None:
    folder = make(root, PN, envelope=True, source=True, step="named")
    (folder / "sources").mkdir()
    (folder / "sources" / STEP_FILE).symlink_to(outside / "sources" / STEP_FILE)

    reading = assess_one(root, PN)

    assert_reading(reading, (ENVELOPE, [refused(artifact_path(PN)), warned(PN)], False), PN, root)
    assert not opens.opened(outside / "sources" / STEP_FILE)
    assert (outside / "sources" / STEP_FILE).read_bytes() == STEP_BYTES


def test_a_step_under_a_linked_folder_is_refused_and_isnt_read(
    root: Path, outside: Path, opens: Opens
) -> None:
    folder = make(root, PN, envelope=True, source=True, step="named")
    (folder / "sources").symlink_to(outside / "sources", target_is_directory=True)

    reading = assess_one(root, PN)

    assert_reading(reading, (ENVELOPE, [refused(artifact_path(PN)), warned(PN)], False), PN, root)
    assert not opens.opened(outside / "sources" / STEP_FILE)
    assert not opens.opened(outside / "sources")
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

    assert_reading(reading, (ENVELOPE, [refused(artifact_path(PN)), warned(PN)], False), PN, root)


def test_a_step_that_cannot_be_read_names_the_errno_and_doesnt_count(root: Path) -> None:
    folder = make(root, PN, envelope=True, source=True, step=STEP_BYTES)
    (folder / "sources" / STEP_FILE).chmod(0o000)
    if os.access(folder / "sources" / STEP_FILE, os.R_OK):
        pytest.skip("this user reads a file of mode 000")

    reading = assess_one(root, PN)

    unreadable = ("record.error", ERROR, artifact_path(PN))
    assert_reading(reading, (ENVELOPE, [unreadable, warned(PN)], False), PN, root)
    assert reading.findings[0].message == "cannot be read: the system refused it (EACCES)"


# --- containment during use ------------------------------------------------------------------------------------


def test_a_part_folder_swapped_for_a_link_between_the_open_and_the_hash_hashes_the_opened_file(
    root: Path, outside: Path, opens: Opens, monkeypatch: pytest.MonkeyPatch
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

    reading = assess_one(root, PN)

    assert hashed == [STEP_SHA]
    assert_reading(reading, (AS_BOUGHT, [], True), PN, root)
    assert not opens.opened(outside / "sources" / STEP_FILE)
    assert (outside / "sources" / STEP_FILE).read_bytes() == OTHER_BYTES
