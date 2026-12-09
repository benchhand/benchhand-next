# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""What the run checks: the record copy's bytes, each envelope against its contract, and the audit lines."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any

from benchhand_contracts import AuditEntry, ProvenanceStamp, violations
from benchhand_contracts import Envelope as CheckedEnvelope
from benchhand_contracts.audit import AUDIT_SCHEMA_ID
from benchhand_contracts.provenance import PROVENANCE_SCHEMA_ID

MIN_CONTENT_LINE = 12
"""A line of the read input shorter than this isn't searched for in the audit: it would match by chance."""
MAX_CONTENT_LINES = 200


def tree_digest(root: Path) -> tuple[str, int]:
    """The sha256 over every path (relative to ``root``, sorted) and every file's bytes under ``root``, and the
    file count. A link is hashed by its target text, never followed."""
    digest = hashlib.sha256()
    files = 0
    for folder, subfolders, names in os.walk(root):
        subfolders.sort()
        for name in sorted(names):
            path = Path(folder, name)
            digest.update(path.relative_to(root).as_posix().encode() + b"\0")
            if path.is_symlink():
                digest.update(os.readlink(path).encode())
            else:
                with path.open("rb") as handle:
                    for block in iter(lambda: handle.read(1 << 20), b""):
                        digest.update(block)
            files += 1
    return digest.hexdigest(), files


def envelope_problems(tool: str, wire: dict[str, Any]) -> list[str]:
    """Each way ``wire`` fails the envelope contract or its provenance contract."""
    problems: list[str] = []
    try:
        CheckedEnvelope.model_validate(wire)
    except ValueError as error:
        problems.append(f"{tool}: the envelope fails its contract: {error.__class__.__name__}")
    stamp = wire.get("provenance")
    if stamp is None:
        return [*problems, f"{tool}: the envelope carries no provenance stamp"]
    if violations(PROVENANCE_SCHEMA_ID, stamp):
        problems.append(f"{tool}: the stamp fails tool/provenance")
    try:
        ProvenanceStamp.model_validate(stamp)
    except ValueError:
        problems.append(f"{tool}: the stamp fails its generated model")
    return problems


def audit_problems(lines: list[str], calls: dict[str, dict[str, Any]], forbidden: list[str]) -> list[str]:
    """Each way the audit ``lines`` fall short: not one valid entry per call, an entry whose stamp differs from the
    call's, or any ``forbidden`` text (an argument value, a line of the record) anywhere in a line. ``calls`` maps
    each call id to its envelope's wire form."""
    problems: list[str] = []
    entries: dict[str, dict[str, Any]] = {}
    for line in lines:
        entry = json.loads(line)
        if violations(AUDIT_SCHEMA_ID, entry):
            problems.append("an audit line fails tool/audit")
        try:
            AuditEntry.model_validate(entry)
        except ValueError:
            problems.append("an audit line fails its generated model")
        entries[entry["call_id"]] = entry
    if len(lines) != len(calls) or set(entries) != set(calls):
        problems.append(f"{len(lines)} audit lines for {len(calls)} calls, or the call ids differ")
    problems += [
        "an audit entry's stamp differs from its envelope's"
        for call_id, entry in entries.items()
        if call_id in calls and entry.get("provenance") != calls[call_id].get("provenance")
    ]
    text = "\n".join(lines)
    found = sum(item in text for item in forbidden)
    if found:
        problems.append(f"the audit holds {found} forbidden text(s)")
    return problems


def content_probes(data: bytes) -> list[str]:
    """The lines of a read input the audit must not repeat, as they stand and as JSON escapes them: the long ones, at
    most ``MAX_CONTENT_LINES``."""
    lines = (line.strip() for line in data.decode("utf-8", errors="replace").splitlines())
    long = [line for line in lines if len(line) >= MIN_CONTENT_LINE][:MAX_CONTENT_LINES]
    return [
        *long,
        *(json.dumps(line)[1:-1] for line in long),
    ]  # the audit escapes quotes and control characters
