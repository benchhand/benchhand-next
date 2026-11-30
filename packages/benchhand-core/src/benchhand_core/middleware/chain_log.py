# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The chain log (spec 011, FR-034; plan.md, Storage): one JSON line for each failure the envelope doesn't name,
a telemetry step's or a tool body's, in ``chain.log`` beside the audit folder. A line holds the exception's type
name, never its message or traceback, which can carry argument values (SC-009)."""

from __future__ import annotations

import contextlib
import json
import os
import stat
from datetime import UTC, datetime
from pathlib import Path

from benchhand_core.middleware.step import CallState

CHAIN_LOG = Path(".benchhand") / "logs" / "chain.log"
"""The chain log, relative to the project root."""
# STUB(bhn-p33n): spec 003's logs zone gives the folder.

_DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC
_LOG_FILE = os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
"""``O_NONBLOCK`` makes a FIFO in the log's place fail to open rather than wait for a reader."""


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
        "code": code,
        "where": where,
        "error": type(error).__name__,
    }
    if call.descriptor is not None:  # an unknown name is never copied (FR-066)
        line["tool"] = call.descriptor.name
    try:
        _append(root, json.dumps(line, sort_keys=True) + "\n")
    except OSError:
        return


def _append(root: Path, text: str) -> None:
    """Append ``text`` to the chain log, opened step by step from the project root, so that a link at
    ``.benchhand``, ``logs`` or ``chain.log`` fails the write instead of leading it out of the project."""
    folder = os.open(root, _DIRECTORY)
    try:
        for name in CHAIN_LOG.parts[:-1]:
            inner = _open_folder(folder, name)
            os.close(folder)
            folder = inner
        log = os.open(CHAIN_LOG.name, _LOG_FILE, 0o600, dir_fd=folder)
    finally:
        os.close(folder)
    try:
        status = os.fstat(log)
        if not stat.S_ISREG(status.st_mode):
            raise OSError(f"{CHAIN_LOG} is not a regular file")
        if status.st_nlink > 1:
            raise OSError(f"{CHAIN_LOG} has another hard link")
        os.write(log, text.encode("utf-8"))
    finally:
        os.close(log)


def _open_folder(parent: int, name: str) -> int:
    """The folder ``name`` in ``parent``, made when missing, opened only when it is no link."""
    with contextlib.suppress(FileExistsError):
        os.mkdir(name, 0o700, dir_fd=parent)
    return os.open(name, _DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
