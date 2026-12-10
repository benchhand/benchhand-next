# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The two record states change impact compares (spec 013 FR-019, FR-030, FR-031, FR-064; research R6).

A side is a sealed version (`since_version`), the current record, or, in process, any `Record` with its geometry.
Each reads its fingerprints through spec 007's `subject_fingerprints`, never a second set (FR-019). Geometry is
the sha256 of each part's model source: a sealed version's from its manifest (`version_geometry`), the current
record's from design/parts/<PN>/model.py (`current_geometry`).

Reading a side writes nothing (FR-030) and never raises. When no side can be formed, `NoSide` names why: a broken
assembly inventory gives its findings and is never fingerprinted as if it were valid (FR-031). A `since_version`
that names no sealed version is the one refusal of the call, `impact.version_unknown` (FR-064).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from benchhand_core.record.errors import RecordError
from benchhand_core.record.evidence import fingerprints as fp
from benchhand_core.record.evidence.digest import MANIFEST
from benchhand_core.record.evidence.paths import SEALED_ROOT
from benchhand_core.record.evidence.reader import (
    current_geometry,
    read_snapshot,
    sealed_manifest,
    version_geometry,
)
from benchhand_core.record.evidence.view import view
from benchhand_core.record.finding import Finding, error
from benchhand_core.record.model import Record
from benchhand_core.record.rules import nesting
from benchhand_core.record.rules.assembly import UNKNOWN_PART, Inventory, inventory
from benchhand_core.storage.layout import ProjectLayout
from benchhand_core.storage.legacy import LegacyPathRefusedError, LegacyTree, legacy_tree

VERSION_UNKNOWN = "impact.version_unknown"


@dataclass(frozen=True)
class Since:
    """The sealed version a side was read from, as the `record/change-impact` payload's `since` names it."""

    version: str
    manifest_sha256: str


@dataclass(frozen=True)
class Side:
    """One record state: the record, its valid assembly inventory and its geometry (PN -> model source sha256).
    `since` is set for a sealed version only."""

    record: Record
    inventory: Inventory
    geometry: Mapping[str, str | None]
    since: Since | None = None

    def fingerprints(self) -> dict[str, dict[str, str]]:
        """Spec 007's fingerprints of every subject of this side, per dependency domain."""
        return fp.subject_fingerprints(view(self.record), self.inventory, self.geometry)


@dataclass(frozen=True)
class NoSide:
    """No side is formed, and the findings say why. `refused` is set only when `since_version` names no sealed
    version (`impact.version_unknown`), which refuses the whole call (FR-064). Otherwise the comparison reports
    the findings (FR-031, FR-070)."""

    findings: tuple[Finding, ...]
    refused: bool = False


def _inventory_problems(record: Record, placed: Inventory, findings: list[Finding]) -> tuple[Finding, ...]:
    """The findings that refuse `placed`: each inventory problem except an occurrence of a missing part, which
    alone refuses no inventory, and each cycle of subassembly parent links. The inventory leaves an occurrence
    on or below such a cycle unplaced and names it in no finding of its own."""
    cycles = [found for found in nesting.check(record.assembly, placed) if found.code == nesting.CYCLE]
    return (*(found for found in findings if found.code != UNKNOWN_PART), *cycles)


def _side(record: Record, geometry: Mapping[str, str | None], since: Since | None = None) -> Side | NoSide:
    """`record` as a side, or the problems of its broken inventory (FR-031)."""
    placed, findings = inventory(record.assembly, record.parts)
    if placed.refused:
        return NoSide(_inventory_problems(record, placed, findings))
    return Side(record, placed, dict(geometry), since)


def record_side(record: Record, geometry: Mapping[str, str | None]) -> Side | NoSide:
    """The in-process form: `record` with `geometry`, as the refresh and the tests compare two `Record`s."""
    return _side(record, geometry)


def current_side(root: Path, record: Record) -> Side | NoSide:
    """`record`, the current record of the project at `root`, with the geometry of its model sources now."""
    try:
        geometry = current_geometry(root)
    except OSError:
        return NoSide((error("record.unreadable", "design/parts", "the part folders cannot be listed"),))
    return _side(record, geometry)


def _version_unknown(version: str) -> NoSide:
    where = f"{SEALED_ROOT}/versions/{version}/{MANIFEST}"
    return NoSide((error(VERSION_UNKNOWN, where, f"{version} names no sealed version"),), refused=True)


def _in_snapshot(snapshot: str, found: Finding) -> Finding:
    """`found`, a finding of a snapshot document, with its path under the snapshot folder, not design/."""
    if (found.path or "").startswith(f"{snapshot}/"):
        return found
    return found.model_copy(update={"path": f"{snapshot}/{found.path}"})


def _snapshot_side(tree: LegacyTree, current: Record, version: str) -> Side | NoSide:
    sealed = f"{SEALED_ROOT}/versions/{version}"
    snapshot = f"{sealed}/record"
    if tree.kind(f"{sealed}/{MANIFEST}") != "file":
        return _version_unknown(version)
    manifest = sealed_manifest(tree, version)
    if tree.kind(snapshot) != "folder":
        return NoSide((error("record.missing", snapshot, f"{version} has no record snapshot"),))
    try:
        record = read_snapshot(tree, snapshot, current)
    except RecordError as failure:
        return NoSide(tuple(_in_snapshot(snapshot, found) for found in failure.findings()))
    since = Since(version, manifest.sha256)
    return _side(record, version_geometry(manifest.data), since)


def _version_side(tree: LegacyTree | None, current: Record, version: str) -> Side | NoSide:
    if tree is None:
        return _version_unknown(version)
    sealed = f"{SEALED_ROOT}/versions/{version}"
    try:
        return _snapshot_side(tree, current, version)
    except RecordError as failure:
        return NoSide(tuple(failure.findings()))
    except LegacyPathRefusedError as refused:
        found = refused.refusal.finding
        return NoSide((found if found.path else found.model_copy(update={"path": sealed}),))
    except (OSError, ValueError, RecursionError):
        return NoSide((error("record.unreadable", sealed, f"{version} does not read"),))


def version_side(root: Path, current: Record, version: str, *, legacy_record: bool = False) -> Side | NoSide:
    """Sealed `version` of the project at `root`, whose current record is `current`: the record snapshot it was
    built from, with the current ledgers and decisions, and the geometry its manifest names. The sealed history
    lies under hw/ and is read only with `legacy_record`; with it off, every version is unknown.

    STUB(bhn-bhx6m): reads the prototype's version folder through spec 007's `read_snapshot` and
    `version_geometry` until spec 003's sealed-version reader replaces them."""
    with legacy_tree(ProjectLayout(root, legacy_record=legacy_record)) as tree:
        return _version_side(tree, current, version)
