# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The decision writer seam (spec 001, FR-018, research R8).

A `DecisionWriter` renders a decision the write boundary has given its id: the decision file's path and
text. It reads no file. The boundary owns every check against the live record: it refuses an id a decision
file already holds with `flow.write.conflict`, naming the file, both before and after it renders. It puts the
text into its commit and writes it, so the commit, not the writer, decides which call gets an id. Spec 16's
decision writer (AP-1) replaces the default through the engine's argument.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from benchhand_core.record.model import Decision
from benchhand_core.record.store import render_new_decision


class DecisionWriter(Protocol):
    def render(self, decision: Decision) -> tuple[str, str]:
        """The project-relative path and the text of `decision`'s new file."""
        ...


@dataclass(frozen=True)
class RecordStoreDecisionWriter:
    """The Phase 2 default: the record store's rendering of a new decision file, which checks the front matter
    and the file name and reads no file.

    STUB(bhn-6en6): spec 16's decision writer replaces this default."""

    def render(self, decision: Decision) -> tuple[str, str]:
        return render_new_decision(decision)
