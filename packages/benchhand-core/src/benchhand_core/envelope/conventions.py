# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""How a finding is worded so that a unit can act on it without opening another result file (spec 008 B2).

A finding about a measured quantity names its subject, the measured value with its unit and the limit it was
judged against, in its message (FR-012; prototype bead benchhand-u9o7), and in the structured ``measured`` and
``limit`` quantities of ``common/finding`` (B8), which hold the same value, limit and unit."""

from __future__ import annotations

from decimal import Decimal
from typing import Literal

from benchhand_contracts.models.common.finding_schema import Severity

from benchhand_core.record.finding import Finding

type Bound = Literal["minimum", "maximum"]
"""Which side of the limit is allowed: a ``minimum`` limit is violated by a value below it, a ``maximum`` limit by a
value above it."""


def _number(value: float) -> str:
    """``value`` as people write it: ``0.8``, ``3`` and ``1200``, never ``3.0`` or ``1.2e+03``. The digits are the
    shortest that round-trip, so a value just below its limit never reads as the limit itself."""
    text = format(Decimal(repr(float(value))), "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return "0" if text in {"", "-0"} else text


def measurement_finding(  # noqa: PLR0913 - one measured quantity has this many parts, all of them required
    *,
    code: str,
    severity: Severity,
    path: str,
    subject: str,
    what: str,
    value: float,
    limit: float,
    unit: str,
    bound: Bound,
) -> Finding:
    """A finding that the measured ``what`` of ``subject`` broke its ``limit``. The message reads
    ``LMP-0001 wall thickness 0.8 mm is below the 1.2 mm minimum``: the subject, the value with its unit and the
    limit with its unit; ``measured`` and ``limit`` carry the same numbers as spec 005 quantities in ``unit``, which must
    be one of the units of ``common/quantity``. The caller judged the value, this only words the result; ``bound`` says which side of the
    limit the value is on."""
    side = "below" if bound == "minimum" else "above"
    message = f"{subject} {what} {_number(value)} {unit} is {side} the {_number(limit)} {unit} {bound}"
    return Finding.model_validate(
        {
            "code": code,
            "severity": severity,
            "path": path,
            "message": message,
            "subject": subject,
            "measured": {"value": value, "units": unit},
            "limit": {"value": limit, "units": unit},
        }
    )
