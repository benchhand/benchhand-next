# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The decision writer seam (spec 001, FR-018, research R8).

A `DecisionWriter` renders a decision the write boundary has given its id: the decision file's path and
text. The boundary puts that text into its commit and writes it, so the commit, not the writer, decides which
call gets an id. Spec 16's decision writer (AP-1) replaces the default through the engine's argument.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from benchhand_core.flow.commits import decision_at
from benchhand_core.record.errors import RecordError
from benchhand_core.record.model import Decision
from benchhand_core.record.store import render_new_decision


class DecisionWriter(Protocol):
    def render(self, decision: Decision) -> tuple[str, str]:
        """The project-relative path and the text of `decision`'s new file."""
        ...


@dataclass(frozen=True)
class RecordStoreDecisionWriter:
    """The Phase 2 default: the record store's rendering of a new decision file, which checks the front matter
    and the file name. It reads no decision file: it refuses an id another file already holds
    (`decision.duplicate`) from the confined listing of the decisions folder.

    STUB(bhn-6en6): spec 16's decision writer replaces this default."""

    root: Path

    def render(self, decision: Decision) -> tuple[str, str]:
        path, text = render_new_decision(decision)
        found = decision_at(self.root, decision.id)
        if found is not None:
            raise RecordError(path, "a decision file already holds this id", code="decision.duplicate")
        return path, text
