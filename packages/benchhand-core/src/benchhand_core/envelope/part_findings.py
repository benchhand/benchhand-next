# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The findings of a failed build and of an interference, worded so that the first finding names what to fix
(spec 008 FR-010, FR-011, FR-036; IR-200; bead bhn-9mh).

The interference finding sets its subject to the first part number and names both part numbers and the overlap
volume in mm³. The build-error finding sets its subject to the part number and, when the kernel reports them, its
path to the model file and its line to the failing line. The caller names the code, since the rule that found the
fault is the caller's; these only word the result."""

from __future__ import annotations

from benchhand_core.envelope.builder import QUOTE_MAX_CHARS
from benchhand_core.envelope.conventions import _number
from benchhand_core.record.finding import Finding, Severity

_CUT = "…"


def interference_finding(
    *, code: str, first: str, second: str, overlap_mm3: float, path: str | None = None
) -> Finding:
    """An error finding that part ``first`` interferes with part ``second`` by ``overlap_mm3``. The message reads
    ``LMP-0002 interferes with LMP-0003 by 4.5 mm³``; ``measured`` holds the volume as a quantity. ``path`` is the
    file the check read, when there is one."""
    fields: dict[str, object] = {
        "code": code,
        "severity": Severity.error,
        "message": f"{first} interferes with {second} by {_number(overlap_mm3)} mm³",
        "subject": first,
        "measured": {"value": overlap_mm3, "units": "mm3"},
    }
    if path is not None:
        fields["path"] = path
    return Finding.model_validate(fields)


def build_error_finding(
    *, code: str, part: str, error_text: str, model_file: str | None = None, line: int | None = None
) -> Finding:
    """An error finding that ``part`` failed to build. ``error_text`` is the kernel's, as one line cut to the
    quote bound. ``model_file`` and ``line`` (1-based) are what the kernel reports of the failing place; a line
    needs its file, as the finding contract requires."""
    reported = " ".join(error_text.split())
    if len(reported) > QUOTE_MAX_CHARS:
        reported = reported[: QUOTE_MAX_CHARS - len(_CUT)] + _CUT
    message = f"{part} failed to build: {reported}" if reported else f"{part} failed to build"
    place = {"path": model_file, "line": line}
    fields = {"code": code, "severity": Severity.error, "message": message, "subject": part}
    return Finding.model_validate(
        fields | {name: value for name, value in place.items() if value is not None}
    )
