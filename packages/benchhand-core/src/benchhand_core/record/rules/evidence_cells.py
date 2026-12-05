# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""verification.csv evidence cells: each filled-in cell names a current file the record holds (FR-010 to FR-013,
IR-063).

Every filled-in cell is checked, whatever the row's result, and its first fault is its one finding (FR-026):

1. its form: a trailing colon, a final `.` part or a trailing `/`, or only a template placeholder;
2. where it lies, by the location rule the evidence assessment shares (`evidence.paths.project_location`), with
   no `..` or empty part. An absolute path is judged by where it lies, as the prototype does: it lies inside
   only when it begins with the resolved project folder as written, and is walked as the project path it names;
3. that each part of the path is a folder and the last a regular file, with no link (FR-039), each part reached
   from the one project folder opened for the whole matrix;
4. that the file exists; a folder on its path that cannot be opened is a finding of its own.

A `pass` row needs a filled-in cell. Validate calls no git: whether git tracks the file stays the assessment's
judgement alone. No cited file is opened for reading.

Limit: the project folder is opened after validate has read the matrix, by its resolved path, so another
process of the same user that swaps the folder between the read and the open gets the cells judged against the
replacement. That is outside the constitution's single-user threat model (spec 003 FR-063), as for the state
database's folder (#42). Once opened, the folder stays the one every cell is judged in."""

from __future__ import annotations

import errno
import os
import re
import stat
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from benchhand_contracts.models.record.verification_row_schema import Result

from benchhand_core.record import documents
from benchhand_core.record.evidence.paths import project_location
from benchhand_core.record.finding import Finding, error, info, pointer
from benchhand_core.record.limits import ENTRIES
from benchhand_core.record.store import MatrixRow, VerificationMatrix

VERIFICATION = documents.VERIFICATION.path
EVIDENCE = "evidence"
RESULT = "result"
CHECK = "verification evidence"
PLACEHOLDERS = frozenset({"tbd", "todo", "n/a", "none", "-"})  # matched case-insensitively after stripping
QUOTE_MAX_CHARS = ENTRIES["record.quote_max_chars"].default
"""The most characters of a quote a finding shows: the default of the registry's entry ``record.quote_max_chars``."""
_PLAIN_PATH = re.compile(r"[A-Za-z0-9_.+-]+(?:/[A-Za-z0-9_.+-]+)*")
_NOT_PLAIN = "is not a plain path: name the file with no .. or empty part"
_CLOEXEC = getattr(os, "O_CLOEXEC", 0)
_FOLDER = os.O_RDONLY | os.O_DIRECTORY | _CLOEXEC
# what a no-follow open of a folder that became a link gives: ELOOP (Linux), ENOTDIR (macOS), EMLINK (FreeBSD)
_LINK_ERRNOS = frozenset({errno.ELOOP, errno.ENOTDIR, errno.EMLINK})


class _Found(Enum):
    REGULAR = "is a regular file"
    MISSING = "does not exist"
    LINK = "is a symbolic link or lies below one: cite the file itself"
    NOT_REGULAR = "is not a regular file"
    UNCHECKED = "cannot be checked: a folder on its path cannot be opened"


def _enter(fd: int, part: str) -> int | _Found:
    """The folder `part` below the folder `fd`, opened without following a link; or what it is instead. A part
    that was a folder at its stat but fails the no-follow open changed in between, and is refused as a link."""
    status = os.stat(part, dir_fd=fd, follow_symlinks=False)
    if not stat.S_ISDIR(status.st_mode):
        return _Found.LINK if stat.S_ISLNK(status.st_mode) else _Found.MISSING
    try:
        return os.open(part, _FOLDER | os.O_NOFOLLOW, dir_fd=fd)
    except OSError as failure:
        if failure.errno in _LINK_ERRNOS:
            return _Found.LINK
        raise


def _anchor(root: Path) -> int | None:
    """The project folder, opened once for the whole matrix without following a link; None when it cannot be.

    STUB(bhn-cisl): storage/paths.py's `ProjectAnchor` replaces this open."""
    try:
        return os.open(root, _FOLDER | os.O_NOFOLLOW)
    except OSError:
        return None


def _probe(anchor: int | None, parts: tuple[str, ...]) -> _Found:
    """What `parts` names below the project folder `anchor`, reached one part at a time from the folder before
    it, following no link and reading no file.

    STUB(bhn-cisl): storage/paths.py's `SafeRoot` replaces this walk; the tests that refuse a link at each part
    stay."""
    if anchor is None:
        return _Found.UNCHECKED
    fd = os.dup(anchor)
    try:
        for part in parts[:-1]:
            child = _enter(fd, part)
            if isinstance(child, _Found):
                return child
            os.close(fd)
            fd = child
        status = os.stat(parts[-1], dir_fd=fd, follow_symlinks=False)
    except (FileNotFoundError, NotADirectoryError):
        return _Found.MISSING
    except OSError:
        return _Found.UNCHECKED
    finally:
        os.close(fd)
    if stat.S_ISLNK(status.st_mode):
        return _Found.LINK
    return _Found.REGULAR if stat.S_ISREG(status.st_mode) else _Found.NOT_REGULAR


def _named(row: MatrixRow, path: str | None) -> str:
    """How a finding names a cell: its row, and its path only when that is a plain project path within the quote
    bound, so no finding echoes an absolute, home or outside path, an escape or a long text (FR-040)."""
    where = f"row {row.index} (line {row.line})"
    plain = path is not None and len(path) <= QUOTE_MAX_CHARS and _PLAIN_PATH.fullmatch(path) is not None
    if plain and path is not None and ".." not in path.split("/"):
        return f"{where}: evidence {path}"
    return f"{where}: the evidence path"


def _finding(code: str, row: MatrixRow, path: str | None, problem: str) -> Finding:
    message = f"{_named(row, path)} {problem}"
    return error(code, VERIFICATION, message, pointer=pointer(row.index, EVIDENCE))


def _form_fault(cell: str) -> tuple[str, str] | None:
    """The path a malformed cell names, and its fault."""
    if cell.casefold() in PLACEHOLDERS or (cell.startswith("<") and cell.endswith(">")):
        return cell, "is a placeholder, not a path"
    if cell.endswith(":"):
        return cell.rstrip(":"), "ends in a colon"
    if cell == "." or cell.endswith(("/", "/.")):
        return cell, "ends in a . part or a slash, not a file name"
    return None


def _placed(root: Path, cell: str) -> Path:
    """`cell` placed below the resolved project folder `root`, without reading the filesystem: a relative cell
    joined to it, and an absolute one taken as written. An absolute cell lies inside only when its parts as
    written, `..` left in place, begin with `root`'s; one with a `..` part is then refused like a relative one."""
    if not cell.startswith("/"):
        return Path(os.path.normpath(root / cell))
    written = Path(cell)  # pathlib drops `.` and repeated slashes but keeps `..`
    return Path(os.path.normpath(written)) if written.is_relative_to(root) else written


@dataclass(frozen=True)
class _Project:
    """The project a matrix's cells are judged against: its resolved folder and the one open handle of it every
    walk starts from (None when it could not be opened)."""

    root: Path
    anchor: int | None


_FOUND_CODES = {
    _Found.LINK: "verification.evidence_not_regular",
    _Found.NOT_REGULAR: "verification.evidence_not_regular",
    _Found.MISSING: "verification.evidence_missing",
    _Found.UNCHECKED: "verification.evidence_unreadable",
}


def _cell(project: _Project, row: MatrixRow, cell: str) -> Finding | None:
    """The one finding on a filled-in cell, its first fault; None for a cell that names a current file."""
    form = _form_fault(cell)
    if form is not None:
        return _finding("verification.evidence_form", row, *form)
    location = project_location(project.root, cell, _placed(project.root, cell))
    if location.problem is not None or location.rel is None:
        return _finding("verification.evidence_location", row, location.rel, location.problem or "")
    parts = cell.removeprefix("/").split("/")
    if "\0" in cell or any(part in ("", "..") for part in parts):
        return _finding("verification.evidence_location", row, None, _NOT_PLAIN)
    found = _probe(project.anchor, tuple(location.rel.split("/")))
    if found is _Found.REGULAR:
        return None
    return _finding(_FOUND_CODES[found], row, location.rel, found.value)


def _skipped(column: str, why: str) -> Finding:
    message = f"the {CHECK} check is skipped: the column {column} is {why}"
    return info("record.check_skipped", VERIFICATION, message, line=1, subject=column)


def check(root: Path, matrix: VerificationMatrix) -> list[Finding]:
    """The evidence-cell findings on the matrix of the project at `root`. A row with the wrong number of fields,
    or whose evidence or result cell breaks the row contract, has its own finding and is not judged again. A
    column the header lacks or names twice is named as skipped when a row has a cell it would judge."""
    if not matrix.rows:
        return []
    unusable = dict.fromkeys(matrix.missing, "missing") | dict.fromkeys(
        matrix.duplicated, "named more than once"
    )
    if EVIDENCE in unusable:
        return [_skipped(EVIDENCE, unusable[EVIDENCE])]
    base = root.resolve()
    project = _Project(base, _anchor(base))
    try:
        return _rows(project, matrix, unusable)
    finally:
        if project.anchor is not None:
            os.close(project.anchor)


def _empty(row: MatrixRow) -> Finding:
    message = f"row {row.index} (line {row.line}) states pass with no evidence: name the file that shows it"
    return error("verification.evidence_empty", VERIFICATION, message, pointer=pointer(row.index, EVIDENCE))


def _rows(project: _Project, matrix: VerificationMatrix, unusable: dict[str, str]) -> list[Finding]:
    findings: list[Finding] = []
    unjudged = False
    for row in matrix.rows:
        cell = row.cells.get(EVIDENCE)
        if not isinstance(cell, str):
            continue
        text = cell.strip()
        if text:
            finding = _cell(project, row, text)
            findings.extend([finding] if finding is not None else [])
        elif RESULT in unusable:
            unjudged = True
        elif row.cells.get(RESULT) == Result.pass_:
            findings.append(_empty(row))
    if unjudged:
        findings.append(_skipped(RESULT, unusable[RESULT]))
    return findings
