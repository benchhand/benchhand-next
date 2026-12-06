# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The fidelity basis of a bought part, derived from its facts and never stored (005 FR-012 to FR-017, FR-085).

The facts are the part's `bought_geometry` (its dimension source and its STEP) and its envelope, the `model.py`
in its part folder. The core sees model.py as a file: its presence as a regular file is the envelope, and it is
never run, imported or parsed. `basis` gives one of three values: `F3-as-bought`, `F3-envelope` or not cleared.
No contract holds this set, as the basis is derived and has no wire shape, so `Basis` is a local enum. It
qualifies an F3 reading and is no value of the stage fidelity domain `F0` to `F3` (FR-017).

`check` gives, for every bought part, the findings of spec 005's decision table (after FR-017), and `assess`
gives each part's basis with them. A consumer reads the findings with the basis: `counts_as_pass` is true only
for a cleared basis with no error finding. The check isn't part of `validate()`: its consumers, spec 001's F3 rule
list and the detail gate, decide from the stage when its errors block.

A STEP counts when it names no `artifact`, which is never checked for bytes (FR-015), or when its artifact is in
the record and its bytes match `step.sha256`. A named artifact that is missing gives `part.step_missing`, one
whose bytes differ gives `part.step_changed`, and one whose path is a link at any part, is not a regular file or
is not a plain relative path gives `record.path_refused`. That STEP doesn't count, and the part falls to the row
it has without one. The check settles the STEP first and opens model.py only when no STEP counts, so a counting
STEP gives no finding whatever model.py is.

Every file the check reads, each part.yaml, STEP and model.py, is opened once through storage's `SafeRoot` for
the record root `hw/` (spec 003 FR-063, research R16; FR-080, security review S3): walked from the project folder
one part at a time with no link followed, opened without blocking, found regular through that handle, and read
and hashed through it. The part folders are listed from the held `parts/` folder. A part folder that is a link,
or a part.yaml that is a link, a folder, a FIFO or a device, gives one `record.path_refused` at that part's
part.yaml and isn't read; so does a linked `hw/` or `parts/`, at its own path. A part.yaml that the system
refuses to read gives `record.error` there, and one that doesn't meet its contract gives the code of its read
error with a fixed message: such a part has no basis and never counts as a pass, and `validate()` gives the
detail. Neither stops the check of the other parts. A part.yaml whose PN isn't its folder's name isn't a part
of the record, as `store.read_record` reads it, and `validate()` reports it.

The STEP is hashed in fixed chunks with no byte limit: a STEP the size of the disk is read whole. A record is the
user's own, and a process of the same user is outside the single-user threat model of spec 003's FR-063, so the
hash has no work bound of its own. When two parts name the same STEP artifact, each part opens and hashes it
through its own handle: a same-user swap between those two opens can give the two parts different answers, and
each answer is true for the bytes that part read.

A finding names the part by its part number as its subject. A STEP finding of the artifact's own path is located
at it; a refused or unreadable STEP is located at its part's part.yaml and the `artifact` field, never at the path
it names. No finding quotes file bytes, a hash, a host path or system error text.
"""

from __future__ import annotations

import enum
import errno
import hashlib
import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Unpack

from benchhand_contracts import violations
from benchhand_contracts.models.record.part_schema import MakeBuy

from benchhand_core.record import documents, store
from benchhand_core.record.documents import DocumentSpec
from benchhand_core.record.errors import RecordError, RecordTooLargeError
from benchhand_core.record.finding import Finding, FindingFields, Severity, error, pointer, warning
from benchhand_core.record.ignore import is_junk
from benchhand_core.record.model import Part
from benchhand_core.storage.layout import ProjectLayout
from benchhand_core.storage.paths import Folder, PathRefusal, ProjectAnchor, RootName, SafeRoot

FIDELITY_ENVELOPE = "part.fidelity_envelope"
DIMENSION_SOURCE_MISSING = "part.dimension_source_missing"
ENVELOPE_MISSING = "part.envelope_missing"
STEP_MISSING = "part.step_missing"
STEP_CHANGED = "part.step_changed"
PATH_REFUSED = "record.path_refused"

ENVELOPE_NAME = "model.py"
_PART_FILE = "part.yaml"
_PARTS = PurePosixPath(documents.PARTS_DIR).relative_to(documents.HW).as_posix()  # parts/, below hw/
_ARTIFACT = pointer("bought_geometry", "step", "artifact")
_CHUNK = 1 << 16  # the bytes of the STEP hashed at a time
_PROJECT_PATH = (
    "https://benchhand.github.io/benchhand/contracts/common/finding.schema.json#/$defs/ProjectPath"
)
_NOT_ASSESSED = "doesn't read as its contract requires, so its part has no fidelity basis"


class Basis(enum.Enum):
    """The fidelity basis of a bought part: derived, never stored, and no wire shape (FR-016)."""

    as_bought = "F3-as-bought"
    envelope = "F3-envelope"
    not_cleared = "not cleared"


@dataclass(frozen=True)
class PartFidelity:
    """One bought part's basis and the findings of its check, in the order the check meets them."""

    basis: Basis
    findings: tuple[Finding, ...]


@dataclass(frozen=True)
class RecordFidelity:
    """Each bought part's basis and findings, by part number, and the findings of the part folders and record
    folders the check refused or couldn't read, which have no basis."""

    parts: dict[str, PartFidelity]
    unread: tuple[Finding, ...]


def basis(part: Part, envelope: bool, *, artifact_matched: bool = False) -> Basis:
    """The basis of the decision table: `F3-as-bought` when the part's STEP counts, whatever the rest;
    `F3-envelope` with an envelope and a dimension source; not cleared otherwise. A STEP counts when it names no
    artifact, or when it names one and `artifact_matched`: its bytes matched `step.sha256` (FR-085). A part with
    no STEP never reads as `F3-as-bought`, whatever `artifact_matched` says. `envelope` is whether the part
    folder's model.py is a regular file."""
    if _step_counts(part, artifact_matched):
        return Basis.as_bought
    geometry = part.bought_geometry
    sourced = geometry is not None and geometry.dimension_source is not None
    return Basis.envelope if envelope and sourced else Basis.not_cleared


def _step_counts(part: Part, artifact_matched: bool) -> bool:
    step = part.bought_geometry.step if part.bought_geometry is not None else None
    return step is not None and (step.artifact is None or artifact_matched)


def counts_as_pass(basis: Basis, findings: tuple[Finding, ...] | list[Finding]) -> bool:
    """Whether a part counts as a pass: its basis is cleared and it has no finding of severity error."""
    blocking = any(finding.severity is Severity.error for finding in findings)
    return basis is not Basis.not_cleared and not blocking


def check(root: Path) -> list[Finding]:
    """The findings of the record at `root`: those of the folders it refused or couldn't read, then those of
    every bought part, by part number."""
    assessed = assess(root)
    return [
        *assessed.unread,
        *(finding for reading in assessed.parts.values() for finding in reading.findings),
    ]


def assess(root: Path) -> RecordFidelity:
    """Each bought part's basis and findings in the record at `root`, and the findings of what it couldn't read.
    A record with no `hw/` or no `parts/` has no part: `validate()` reports it."""
    return _in_record(root, _assess_record, lambda found: RecordFidelity({}, found))


def assess_part(root: Path, pn: str, part: Part) -> PartFidelity:
    """The basis and findings of the bought part `pn` of the record at `root`, as `assess` gives them; not cleared
    when the record root is absent, refused or can't be opened."""
    return _in_record(
        root,
        lambda record: _assess_part(record, pn, part),
        lambda found: PartFidelity(Basis.not_cleared, found),
    )


def _in_record[T](root: Path, use: Callable[[SafeRoot], T], unread: Callable[[tuple[Finding, ...]], T]) -> T:
    """`use` of the record root `hw/` of the project at `root`, held for the call; `unread` of the findings of a
    project or record root that is absent (none), refused or can't be opened."""
    try:
        anchor = ProjectAnchor.open(ProjectLayout(root, legacy_record=True))
    except FileNotFoundError:
        return unread(())
    except OSError as failure:
        return unread((_unreadable(documents.HW, failure),))
    with anchor:
        record = _held(lambda: anchor.root(RootName.legacy), documents.HW)
        if not isinstance(record, SafeRoot):
            return unread(record)
        with record:
            return use(record)


def _held[T: SafeRoot | Folder](open_it: Callable[[], T | PathRefusal], path: str) -> T | tuple[Finding, ...]:
    """The folder `open_it` holds, or its refusal or read failure as findings at `path`; none when it's absent."""
    try:
        held = open_it()
    except FileNotFoundError:
        return ()
    except OSError as failure:
        return (_unreadable(path, failure),)
    return (_refused(path, held),) if isinstance(held, PathRefusal) else held


def _assess_record(record: SafeRoot) -> RecordFidelity:
    """Every part folder below the held record root, each read and assessed on its own."""
    names = _part_names(record)
    if isinstance(names, tuple):
        return RecordFidelity({}, names)
    parts: dict[str, PartFidelity] = {}
    unread: list[Finding] = []
    for name in names:
        read = _read_part(record, name)
        if isinstance(read, Part):
            if read.make_buy is MakeBuy.buy:
                parts[name] = _assess_part(record, name, read)
        else:
            unread.extend(read)
    return RecordFidelity(parts, tuple(unread))


def _part_names(record: SafeRoot) -> list[str] | tuple[Finding, ...]:
    """The names in `parts/` that may hold a part, in name order, listed from the held folder: each folder and
    each link, never followed, without OS and tool junk. Past the part-folder bound, its finding and no name."""
    folder = _held(lambda: record.folder(_PARTS), documents.PARTS_DIR)
    if not isinstance(folder, Folder):
        return folder
    names: list[str] = []
    limit = store.MAX_PART_FOLDERS
    with folder:
        try:
            with os.scandir(folder.fd) as entries:
                for entry in entries:
                    if is_junk(PurePosixPath(documents.PARTS_DIR, entry.name)):
                        continue
                    if not (entry.is_symlink() or entry.is_dir(follow_symlinks=False)):
                        continue
                    if len(names) >= limit.value:
                        return tuple(RecordTooLargeError(documents.PARTS_DIR, limit).findings())
                    names.append(entry.name)
        except OSError as failure:
            return (_unreadable(documents.PARTS_DIR, failure),)
    return sorted(names)


def _read_part(record: SafeRoot, name: str) -> Part | list[Finding]:
    """The part in the part folder `name`, read from its part.yaml through one handle and parsed by the record's
    own reader; the findings of a part.yaml refused, unreadable or not meeting its contract, none for a folder
    with no part.yaml or a PN that isn't its name."""
    location = _part_location(name)
    try:
        fd = record.open_file(f"{_PARTS}/{name}/{_PART_FILE}")
    except FileNotFoundError:
        return []
    except OSError as failure:
        return [_unreadable(location, failure)]
    if isinstance(fd, PathRefusal):
        return [_refused(location, fd)]
    spec = documents.part(name)
    try:
        part = _parsed(fd, spec)
    except RecordError as failure:
        return [error(failure.code, location, f"{_PART_FILE} {_NOT_ASSESSED}")]
    except OSError as failure:
        return [_unreadable(location, failure)]
    return part if part.pn == name else []


def _parsed(fd: int, spec: DocumentSpec) -> Part:
    """The part the open part.yaml `fd` holds, read within its byte bound and parsed and checked by the record's
    own reader; `fd` is closed."""
    try:
        stream = os.fdopen(fd, "rb", buffering=0)
    except BaseException:
        os.close(fd)
        raise
    with stream:
        data = store.bounded_read(stream, spec.path, store.byte_limit(spec.path))
    return store.document_from_text(spec, store.decoded_text(spec.path, data))


def _part_location(name: str) -> str:
    """Where a finding of the part folder `name` is located: its part.yaml, or `parts/` for a name no finding's
    path can hold."""
    path = documents.part(name).path
    return documents.PARTS_DIR if violations(_PROJECT_PATH, path) else path


def _assess_part(record: SafeRoot, pn: str, part: Part) -> PartFidelity:
    """The basis and findings of the bought part `pn`: its STEP settled first, model.py opened only when no STEP
    counts."""
    matched, findings = _settle_step(record, pn, part)
    if _step_counts(part, matched):
        return PartFidelity(Basis.as_bought, ())
    envelope, envelope_findings = _settle_envelope(record, pn)
    reading = basis(part, envelope, artifact_matched=matched)
    return PartFidelity(reading, (*findings, *envelope_findings, *_row(part, pn, reading, envelope)))


def _settle_step(record: SafeRoot, pn: str, part: Part) -> tuple[bool, list[Finding]]:
    """Whether the part's named STEP artifact matched its sha256, and its error when it doesn't."""
    step = part.bought_geometry.step if part.bought_geometry is not None else None
    if step is None or step.artifact is None:
        return False, []
    digest = _artifact_digest(record, pn, step.artifact)
    if isinstance(digest, Finding):
        return False, [digest]
    path = f"{documents.HW}/{step.artifact}"  # found or missing, the path is a plain one below hw/
    if digest is None:
        message = f"the STEP artifact of {pn} is missing, so its STEP doesn't count"
        return False, [error(STEP_MISSING, path, message, subject=pn)]
    if digest != step.sha256:
        message = f"the bytes of the STEP artifact of {pn} differ from its recorded sha256, so its STEP doesn't count"
        return False, [error(STEP_CHANGED, path, message, subject=pn)]
    return True, []


def _artifact_digest(record: SafeRoot, pn: str, artifact: str) -> str | Finding | None:
    """The sha256 of the artifact, opened once below the record root; None when it is absent. A path that is
    no plain relative path, or that meets a link or a file that isn't regular, is refused; one the system
    refuses to read is unreadable. Both are located at the part's part.yaml and its artifact field."""
    where: FindingFields = {"pointer": _ARTIFACT, "subject": pn}
    location = documents.part(pn).path
    try:
        fd = record.open_file(artifact)
    except FileNotFoundError:
        return None
    except OSError as failure:
        return _unreadable(location, failure, **where)
    if isinstance(fd, PathRefusal):
        return _refused(location, fd, **where)
    try:
        return _digest(fd)
    except OSError as failure:
        return _unreadable(location, failure, **where)
    finally:
        os.close(fd)


def _digest(fd: int) -> str:
    """The sha256 of the open file `fd`, as lowercase hex, read in fixed chunks."""
    digest = hashlib.sha256()
    while chunk := os.read(fd, _CHUNK):
        digest.update(chunk)
    return digest.hexdigest()


def _settle_envelope(record: SafeRoot, pn: str) -> tuple[bool, list[Finding]]:
    """Whether the part folder's model.py is a regular file, opened once and never read; its refusal when it is
    a link, not a regular file or can't be opened, and then it counts as absent."""
    path = f"{documents.PARTS_DIR}/{pn}/{ENVELOPE_NAME}"
    try:
        fd = record.open_file(f"{_PARTS}/{pn}/{ENVELOPE_NAME}")
    except FileNotFoundError:
        return False, []
    except OSError as failure:
        return False, [_unreadable(path, failure, subject=pn)]
    if isinstance(fd, PathRefusal):
        return False, [_refused(path, fd, subject=pn)]
    os.close(fd)
    return True, []


def _refused(path: str, refusal: PathRefusal, **fields: Unpack[FindingFields]) -> Finding:
    """`record.path_refused` at `path`, with storage's fixed message, which names no path and at most an errno."""
    return error(PATH_REFUSED, path, refusal.finding.message, **fields)


def _unreadable(path: str, failure: OSError, **fields: Unpack[FindingFields]) -> Finding:
    """`record.error` at `path`, with a fixed message and the errno's symbolic name: the system's own text can
    name a host path."""
    name = errno.errorcode.get(failure.errno) if failure.errno is not None else None
    message = f"cannot be read: the system refused it ({name})" if name else "cannot be read"
    return error(RecordError.code, path, message, **fields)


def _row(part: Part, pn: str, reading: Basis, envelope: bool) -> list[Finding]:
    """The findings of the part's decision-table row, with no STEP that counts."""
    yaml_path = documents.part(pn).path
    source = part.bought_geometry.dimension_source if part.bought_geometry is not None else None
    if reading is Basis.envelope and source is not None:
        message = f"{pn} is modelled by its envelope, with dimensions from its {source.kind.value}, and no STEP counts"
        where = pointer("bought_geometry", "dimension_source")
        return [warning(FIDELITY_ENVELOPE, yaml_path, message, pointer=where, subject=pn)]
    findings: list[Finding] = []
    if source is None:
        message = f"{pn} is bought and records no dimension source, so it doesn't clear F3"
        findings.append(error(DIMENSION_SOURCE_MISSING, yaml_path, message, subject=pn))
    if not envelope:
        message = f"{pn} is bought and its folder has no {ENVELOPE_NAME} that is a regular file, so it doesn't clear F3"
        envelope_path = f"{documents.PARTS_DIR}/{pn}/{ENVELOPE_NAME}"
        findings.append(error(ENVELOPE_MISSING, envelope_path, message, subject=pn))
    return findings
