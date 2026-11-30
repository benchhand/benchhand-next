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
from benchhand_core.record.finding import Finding, error
from benchhand_core.record.store import RecordRead

StageOutputs = Mapping[str, Stage]
"""Each record document, named relative to hw/ as `FlowStage.outputs` names it (a directory ends in /), to the
stage that produces it."""

PARTS = "parts/"
# With no stage-output map, part records are needed from the layout stage on, the behaviour before FR-014.
NO_MAP_PARTS_FROM = Stage.layout  # STUB(bhn-ebea)
STAGES = list(Stage)


def _reached(read: RecordRead, producer: Stage | None) -> bool:
    """Whether the record's stage is `producer` or later. A document no stage produces, or a record whose
    product.yaml doesn't read, counts as reached, so a missing document is reported rather than hidden."""
    if producer is None or read.product is None:
        return True
    return STAGES.index(read.product.flow.stage) >= STAGES.index(producer)


def _producer(path: str, stage_outputs: StageOutputs) -> Stage | None:
    name = path.removeprefix(f"{documents.HW}/")
    return stage_outputs.get(name, stage_outputs.get(f"{name}/"))


def _not_yet_produced(record_error: RecordError, read: RecordRead, stage_outputs: StageOutputs) -> bool:
    if not isinstance(record_error, RecordMissingError):
        return False
    return not _reached(read, _producer(record_error.path, stage_outputs))


def reported_errors(read: RecordRead, stage_outputs: StageOutputs | None) -> list[RecordError]:
    """The errors of `read` that are findings at the record's stage: every one but a missing document whose
    producing stage the record hasn't reached. With no map, every one, at every stage."""
    if stage_outputs is None:
        return list(read.errors)
    return [found for found in read.errors if not _not_yet_produced(found, read, stage_outputs)]


def no_parts(read: RecordRead, stage_outputs: StageOutputs | None) -> list[Finding]:
    """`record.no_parts` when parts/ reads but holds no part record, from the stage that produces parts/ on.
    A map without parts/ needs part records at every stage; with no map, they are needed from layout on."""
    parts_unread = any(found.path.startswith(documents.PARTS_DIR) for found in read.errors)
    if read.parts or read.product is None or parts_unread:
        return []
    producer = NO_MAP_PARTS_FROM if stage_outputs is None else stage_outputs.get(PARTS)
    if not _reached(read, producer):
        return []
    stage = read.product.flow.stage
    message = f"no part records found; the {stage.value} stage needs {documents.PARTS_DIR}/<PN>/part.yaml"
    return [error("record.no_parts", documents.PARTS_DIR, message)]
