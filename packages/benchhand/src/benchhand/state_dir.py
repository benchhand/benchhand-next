# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The user state directory an edge passes to the chain (spec 011, FR-045; spec 003, FR-042).

benchhand-core reads no environment variable (spec 003), so each edge that builds a ``CallContext`` reads
``BENCHHAND_STATE_DIR`` here, once per run, and sets ``CallContext.state_dir`` to what this returns. The CLI edge
uses it now; the MCP edge reuses it (bhn-mol-fvtx.5).

Limit: the refusal comes before any flag decision, configuration read, call or write, but not before argv parsing.
``main()`` parses the command line before it builds the edge, and that parse's path conversion may stat a path
argument before the refusal. That is metadata only: no call runs and nothing is written."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from benchhand_contracts import Finding

STATE_DIR_VARIABLE = "BENCHHAND_STATE_DIR"
STATE_DIR_NOT_ABSOLUTE = "state.dir_not_absolute"
"""The refusal of a run whose ``BENCHHAND_STATE_DIR`` is not an absolute path (FR-045; provisional wording). The
run stops before any call: no relative folder and no fallback to the platform folder (fail closed). The lead ruled
``state_dir.not_absolute``, which the finding contract's code pattern refuses (no ``_`` in the first word), so it
joins spec 003's ``state.*`` codes."""
STATE_DIR_NOT_ABSOLUTE_MESSAGE = f"{STATE_DIR_VARIABLE} must be an absolute path; unset it to use the default"
"""Fixed text: it quotes no value of the variable and names no host path (FR-065)."""


class StateDirRefused(Exception):
    """``BENCHHAND_STATE_DIR`` holds a value the edge refuses; ``finding`` says why."""

    def __init__(self, finding: Finding) -> None:
        self.finding = finding.model_copy(deep=True)
        super().__init__(finding.message)


def resolve_state_dir(environ: Mapping[str, str]) -> Path | None:
    """The user state directory ``environ`` names: ``BENCHHAND_STATE_DIR`` as an absolute path, or None, for the
    platform's user state folder, when it is unset or empty. ``environ`` is read once. Raises
    ``StateDirRefused`` with ``state.dir_not_absolute`` when the value is a relative path."""
    value = environ.get(STATE_DIR_VARIABLE, "")
    if not value:
        return None
    folder = Path(value)
    if not folder.is_absolute():
        raise StateDirRefused(
            Finding.model_validate(
                {
                    "code": STATE_DIR_NOT_ABSOLUTE,
                    "severity": "error",
                    "subject": STATE_DIR_VARIABLE,
                    "message": STATE_DIR_NOT_ABSOLUTE_MESSAGE,
                }
            )
        )
    return folder
