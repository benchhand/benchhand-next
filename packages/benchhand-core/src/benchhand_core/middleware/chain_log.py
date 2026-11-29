# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The chain log (spec 011, FR-034; plan.md, Storage): one JSON line for each failure the envelope doesn't name,
a telemetry step's or a tool body's, in ``chain.log`` beside the audit folder. A line holds the exception's type
name, never its message or traceback, which can carry argument values (SC-009)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from benchhand_core.middleware.step import CallState

CHAIN_LOG = Path(".benchhand") / "logs" / "chain.log"
"""The chain log, relative to the project root."""
# STUB(bhn-p33n): spec 003's logs zone gives the folder.


def write(call: CallState, code: str, where: str, error: Exception) -> None:
    """Append the line for ``error``, raised at ``where`` (such as ``telemetry.commit``), to the call's chain log.

    Never raises. The chain drops a write that fails, because it has nowhere left to report it."""
    root = call.context.project_root
    if root is None:
        # STUB(bhn-mjd7): a call with no project writes under the user state directory, once core has
        # platformdirs.
        return
    line = {
        "time": datetime.now(UTC).isoformat(),
        "session_id": call.context.session_id,
        "call_id": call.context.call_id,
        "tool": call.descriptor.name,
        "code": code,
        "where": where,
        "error": type(error).__name__,
    }
    path = root / CHAIN_LOG
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as log:
            log.write(json.dumps(line, sort_keys=True) + "\n")
    except OSError:
        return
