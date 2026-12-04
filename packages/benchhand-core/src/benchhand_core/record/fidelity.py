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
whose bytes differ gives `part.step_changed`, and one that is a link or not a regular file gives
`record.path_refused`. That STEP doesn't count, and the part falls to the row it has without one. The check
settles the STEP first and opens model.py only when no STEP counts, so a counting STEP gives no finding whatever
model.py is.

Each file is opened once, through the record root's no-follow walk and a non-blocking open
(`store.read_regular`, FR-080, security review S3), and is checked, read and hashed through that handle. The
STEP is hashed in fixed chunks with no byte limit: a STEP the size of the disk is read whole. A record is the
user's own, and a process of the same user is outside the single-user threat model of spec 003's FR-063, so the
hash has no work bound of its own.

A finding names the part by its part number as its subject and the location project-relative. It quotes no file
bytes, hash, host path or system error text.
"""

from __future__ import annotations

import enum
import hashlib
import os
from dataclasses import dataclass
from pathlib import Path

from benchhand_contracts.models.record.part_schema import MakeBuy

from benchhand_core.record import documents, store
from benchhand_core.record.errors import RecordError
from benchhand_core.record.finding import Finding, Severity, error, pointer, warning
from benchhand_core.record.model import Part

FIDELITY_ENVELOPE = "part.fidelity_envelope"
DIMENSION_SOURCE_MISSING = "part.dimension_source_missing"
ENVELOPE_MISSING = "part.envelope_missing"
STEP_MISSING = "part.step_missing"
STEP_CHANGED = "part.step_changed"

ENVELOPE_NAME = "model.py"
_CHUNK = 1 << 16  # the bytes of the STEP hashed at a time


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


def basis(part: Part, envelope: bool, *, step_counts: bool) -> Basis:
    """The basis of the decision table: `F3-as-bought` when the STEP counts, whatever the rest; `F3-envelope` with
    an envelope and a dimension source; not cleared otherwise. `envelope` is whether the part folder's model.py is
    a regular file, and `step_counts` whether the STEP counts, each as `assess` settles it."""
    if step_counts:
        return Basis.as_bought
    geometry = part.bought_geometry
    sourced = geometry is not None and geometry.dimension_source is not None
    return Basis.envelope if envelope and sourced else Basis.not_cleared


def counts_as_pass(basis: Basis, findings: tuple[Finding, ...] | list[Finding]) -> bool:
    """Whether a part counts as a pass: its basis is cleared and it has no finding of severity error."""
    blocking = any(finding.severity is Severity.error for finding in findings)
    return basis is not Basis.not_cleared and not blocking


def check(root: Path) -> list[Finding]:
    """The findings of every bought part of the record at `root`, by part number."""
    return [finding for reading in assess(root).values() for finding in reading.findings]


def assess(root: Path) -> dict[str, PartFidelity]:
    """Each bought part's basis and findings, by part number. A part whose part.yaml doesn't read has neither:
    `validate()` reports it."""
    parts = store.read_record(root).parts
    return {pn: assess_part(root, pn, parts[pn]) for pn in sorted(parts) if parts[pn].make_buy is MakeBuy.buy}


def assess_part(root: Path, pn: str, part: Part) -> PartFidelity:
    """The basis and findings of the bought part `pn`: its STEP settled first, model.py opened only when no STEP
    counts."""
    step_counts, findings = _settle_step(root, pn, part)
    if step_counts:
        return PartFidelity(Basis.as_bought, ())
    envelope, envelope_findings = _settle_envelope(root, pn)
    reading = basis(part, envelope, step_counts=False)
    return PartFidelity(reading, (*findings, *envelope_findings, *_row(part, pn, reading, envelope)))


def _settle_step(root: Path, pn: str, part: Part) -> tuple[bool, list[Finding]]:
    """Whether the part's STEP counts, and its error when it names an artifact that doesn't."""
    step = part.bought_geometry.step if part.bought_geometry is not None else None
    if step is None:
        return False, []
    if step.artifact is None:
        return True, []
    path = f"{documents.HW}/{step.artifact}"  # an artifact path is relative to the authored folder
    try:
        digest = store.read_regular(root, path, _digest)
    except RecordError as refused:
        return False, [error(refused.code, refused.path, refused.message, subject=pn)]
    if digest is None:
        message = f"the STEP artifact of {pn} is missing, so its STEP doesn't count"
        return False, [error(STEP_MISSING, path, message, subject=pn)]
    if digest != step.sha256:
        message = f"the bytes of the STEP artifact of {pn} differ from its recorded sha256, so its STEP doesn't count"
        return False, [error(STEP_CHANGED, path, message, subject=pn)]
    return True, []


def _digest(fd: int) -> str:
    """The sha256 of the open file `fd`, as lowercase hex, read in fixed chunks."""
    digest = hashlib.sha256()
    while chunk := os.read(fd, _CHUNK):
        digest.update(chunk)
    return digest.hexdigest()


def _settle_envelope(root: Path, pn: str) -> tuple[bool, list[Finding]]:
    """Whether the part folder's model.py is a regular file, opened once and never read; its refusal when it is
    a link, not a regular file or can't be opened, and then it counts as absent."""
    path = f"{documents.PARTS_DIR}/{pn}/{ENVELOPE_NAME}"
    try:
        present = store.read_regular(root, path, lambda _fd: True)
    except RecordError as refused:
        return False, [error(refused.code, refused.path, refused.message, subject=pn)]
    return present is not None, []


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
