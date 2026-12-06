# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Findings: the generated model of contracts/common/finding.schema.json, and JSON Pointers into documents."""

from __future__ import annotations

from typing import TypedDict, Unpack

from benchhand_contracts import Finding
from benchhand_contracts.models.common.finding_schema import FindingArgument, Severity

__all__ = [
    "Finding",
    "Severity",
    "argument",
    "error",
    "info",
    "pointer",
    "root_label",
    "shown_path",
    "warning",
]


class FindingFields(TypedDict, total=False):
    """The optional fields of a finding; a field left out (or None) is absent, as the contract has no null."""

    pointer: str | None
    line: int | None
    column: int | None
    subject: str | None
    action: str | None


def _finding(severity: Severity, code: str, path: str, message: str, optional: FindingFields) -> Finding:
    present = {name: value for name, value in optional.items() if value is not None}
    fields = {"code": code, "severity": severity, "path": path, "message": message}
    return Finding.model_validate(fields | present)


def error(code: str, path: str, message: str, **optional: Unpack[FindingFields]) -> Finding:
    """A blocking finding."""
    return _finding(Severity.error, code, path, message, optional)


def warning(code: str, path: str, message: str, **optional: Unpack[FindingFields]) -> Finding:
    """A finding that never blocks, about something that is likely wrong."""
    return _finding(Severity.warning, code, path, message, optional)


def info(code: str, path: str, message: str, **optional: Unpack[FindingFields]) -> Finding:
    """A finding that never blocks."""
    return _finding(Severity.info, code, path, message, optional)


def argument(
    code: str,
    where: FindingArgument,
    subject: str,
    message: str,
    *,
    action: str | None = None,
) -> Finding:
    """A blocking finding about a tool argument (FR-043): it carries ``argument`` and no ``path``."""
    fields = {
        "code": code,
        "severity": Severity.error,
        "argument": where,
        "message": message,
        "subject": subject,
    }
    present = {} if action is None else {"action": action}
    return Finding.model_validate(fields | present)


def pointer(*parts: str | int) -> str:
    """The JSON Pointer (RFC 6901) of the path `parts` into a document."""
    return "".join("/" + str(part).replace("~", "~0").replace("/", "~1") for part in parts)


def root_label(finding: Finding) -> str | None:
    """The label of the named root a finding's path is relative to, such as `<provider:acme>`, or None for a project
    path (FR-064)."""
    root = finding.root
    return None if root is None else f"<{root.kind.value}:{root.name}>"


def shown_path(finding: Finding) -> str | None:
    """A finding's `path` as people read it: a project path as it is, and a path under a named root after the
    root's label, such as `<provider:acme>/rules/dispatch.yaml`, so it never reads as a project file (FR-064)."""
    label = root_label(finding)
    if label is None or finding.path is None:
        return finding.path
    return f"{label}/{finding.path}"
