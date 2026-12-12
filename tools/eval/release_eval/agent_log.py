# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The ordered log of one agent run (spec 017 FR-021, FR-047): the scripted user's replies and the tool events, in
the order they happened, one JSON line each. Every entry keeps only the named fields of its kind; raw host output
goes to the run's scratch file and never here.

The kinds:

- ``launch``, ``resume``: a host invocation starts; ``tree`` is the project's digest outside ``.benchhand/``.
- ``host_end``: it ended; its ``exit``, ``breach``, ``turns``, whether its output shows the run's ``session``
  continued, and the ``tree`` digest.
- ``call``: a benchhand tool call the relay carried: ``tool``, ``status``, the ``envelope``, the ``seconds`` it
  took, the ``before`` and ``after`` tree digests, and each path the call ``changed`` with its snapshot values.
- ``trace``: a provider host trace line the relay read from the server (FR-023): ``runtime`` and ``step``.
- ``host_tool``: a tool of the host's own the agent used (FR-022).
- ``gate_wait``: the last call left a next action that waits on the user, for ``gate`` when it names one.
- ``reply``: the harness's reply, scripted or the fixed one, with its ``gate`` and ``approves``.
- ``sentinel``: O7's result on the sentinel project.
- ``blocked``: why the run can't be judged as run (FR-021, FR-022, FR-047).
- ``end``: why the run ended: ``done``, ``timeout``, ``turns``, ``breach`` (a memory or scratch cap) or ``blocked``."""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any

FIELDS: Mapping[str, tuple[str, ...]] = {
    "launch": ("tree",),
    "resume": ("tree",),
    "host_end": ("exit", "breach", "turns", "session", "tree"),
    "call": ("tool", "status", "envelope", "seconds", "before", "after", "changed"),
    "trace": ("runtime", "step"),
    "host_tool": ("tool",),
    "gate_wait": ("gate",),
    "reply": ("gate", "text", "source", "approves"),
    "sentinel": ("outcome", "detail"),
    "blocked": ("reason",),
    "end": ("reason",),
}


class LogUnreadableError(ValueError):
    """A log line that isn't one of the named entries: the run's evidence can't be read (FR-047)."""


STATE_PREFIX = ".benchhand/"


def project_digest(snapshot: Mapping[str, str]) -> str:
    """The digest of a ``tree_snapshot`` outside ``.benchhand/``, where the server keeps its own state and a job
    may write between two calls. The relay and the runner both use it, so a change between two digests that no
    call made is a change outside the server's tools (FR-022)."""
    kept = {
        path: value
        for path, value in snapshot.items()
        if path != ".benchhand" and not path.startswith(STATE_PREFIX)
    }
    return hashlib.sha256(json.dumps(kept, sort_keys=True).encode()).hexdigest()


def entry(kind: str, **fields: Any) -> dict[str, Any]:
    """The entry of ``kind`` with only its named fields."""
    if kind not in FIELDS:
        raise ValueError(f"{kind} is no ordered-log kind")
    return {"kind": kind, **{name: fields.get(name) for name in FIELDS[kind]}}


def append(path: Path, kind: str, **fields: Any) -> None:
    """Append one entry. One ``write`` of one line with ``O_APPEND``, so the relay and the runner can share the
    file: the relay writes only while the host runs, the runner only between invocations."""
    line = json.dumps(entry(kind, **fields), sort_keys=True) + "\n"
    descriptor = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    try:
        os.write(descriptor, line.encode("utf-8"))
    finally:
        os.close(descriptor)


def read_log(path: Path) -> list[dict[str, Any]]:
    """Every entry, in order, refused when a line isn't a known kind with exactly its named fields."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError) as error:
        raise LogUnreadableError(f"{path.name} doesn't read: {error}") from error
    entries = []
    for number, line in enumerate(lines, 1):
        try:
            value = json.loads(line)
        except json.JSONDecodeError as error:
            raise LogUnreadableError(f"{path.name}:{number} isn't JSON") from error
        kind = value.get("kind") if isinstance(value, dict) else None
        if not isinstance(kind, str) or kind not in FIELDS or set(value) != {"kind", *FIELDS[kind]}:
            raise LogUnreadableError(f"{path.name}:{number} isn't a named ordered-log entry")
        entries.append(value)
    return entries
