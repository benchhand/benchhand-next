# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Stage documents: a missing record document is a finding only from the stage that produces it (FR-014).

The stage that produces each document is a named input, the stage-output map built from the loaded flow's
`FlowStage.outputs`; this module keeps no table of its own. The part-records rule is the map's `parts/` entry and
keeps `record.no_parts` (FR-015).
"""

from __future__ import annotations

from collections.abc import Mapping

from benchhand_contracts.models.record.common_schema import Stage

from benchhand_core.record import documents
from benchhand_core.record.errors import RecordError, RecordMissingError
from benchhand_core.record.finding import Finding, error, info
from benchhand_core.record.store import RecordRead

StageOutputs = Mapping[str, Stage]
"""Each record document, named relative to design/ as `FlowStage.outputs` names it (a directory ends in /), to the
stage that produces it."""

# With no stage-output map, or a map that doesn't name parts/, part records are needed from the layout stage on,
# the behaviour before FR-014.
NO_MAP_PARTS_FROM = Stage.layout  # STUB(bhn-ebea)
STAGES = list(Stage)


def _reached(stage: Stage, producer: Stage) -> bool:
    return STAGES.index(stage) >= STAGES.index(producer)


def _producer(path: str, stage_outputs: StageOutputs) -> Stage | None:
    """The stage that produces `path`. A map that doesn't name parts/ keeps the layout start for parts/."""
    name = path.removeprefix(f"{documents.DESIGN}/")
    named = stage_outputs.get(name, stage_outputs.get(f"{name}/"))
    if named is None and path == documents.PARTS_DIR:
        return NO_MAP_PARTS_FROM
    return named


def _reported(found: RecordError, stage: Stage, stage_outputs: StageOutputs) -> bool:
    """Whether `found` is a finding at `stage`: every error but a missing document whose producing stage the
    record hasn't reached. A missing document the map doesn't name is reported, as with no map; parts/ keeps the
    layout start."""
    if not isinstance(found, RecordMissingError):
        return True
    producer = _producer(found.path, stage_outputs)
    return producer is None or _reached(stage, producer)


def _no_parts(read: RecordRead, stage: Stage, stage_outputs: StageOutputs | None) -> list[Finding]:
    """`record.no_parts` when parts/ reads but holds no part record, from the stage that produces parts/ on."""
    parts_unread = any(found.path.startswith(documents.PARTS_DIR) for found in read.errors)
    if read.parts or parts_unread:
        return []
    producer = _producer(documents.PARTS_DIR, stage_outputs) if stage_outputs is not None else None
    if not _reached(stage, producer or NO_MAP_PARTS_FROM):
        return []
    message = f"no part records found; the {stage.value} stage needs {documents.PARTS_DIR}/<PN>/part.yaml"
    return [error("record.no_parts", documents.PARTS_DIR, message)]


def _stage_unknown(read: RecordRead) -> list[Finding]:
    """With a map but no readable product.yaml, the record's stage is unknown: product.yaml keeps its own finding,
    no other document is reported missing, and the check is named as skipped (FR-027, FR-043)."""
    own = [
        found
        for found in read.errors
        if not isinstance(found, RecordMissingError) or found.path == documents.PRODUCT.path
    ]
    findings = [finding for found in own for finding in found.findings()]
    message = f"stage-document check skipped: {documents.PRODUCT.path} doesn't read, so the record's stage is unknown"
    return [*findings, info("record.check_skipped", documents.PRODUCT.path, message)]


def check(read: RecordRead, stage_outputs: StageOutputs | None) -> list[Finding]:
    """The findings of every error `read` met that holds at the record's stage, then `record.no_parts`. With no
    map, every error is a finding at every stage and part records are needed from layout on."""
    if stage_outputs is not None and read.product is None:
        return _stage_unknown(read)
    stage = read.product.flow.stage if read.product is not None else None
    reported = [
        found
        for found in read.errors
        if stage is None or stage_outputs is None or _reported(found, stage, stage_outputs)
    ]
    findings = [finding for found in reported for finding in found.findings()]
    return findings if stage is None else findings + _no_parts(read, stage, stage_outputs)
