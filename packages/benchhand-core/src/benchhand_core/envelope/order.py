# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The finding order of every result (spec 008, FR-008; research R5): errors, then warnings, then information
findings, with the producer's order kept within a severity. The first finding after the order is the result's
first actionable one (FR-036)."""

from __future__ import annotations

from collections.abc import Iterable

from benchhand_contracts.models.common.finding_schema import BenchhandFinding, Severity

SEVERITY_ORDER: tuple[Severity, ...] = (Severity.error, Severity.warning, Severity.info)
"""The severities in the order their findings come in a result."""

_RANK = {severity: rank for rank, severity in enumerate(SEVERITY_ORDER)}


def order_findings[F: BenchhandFinding](findings: Iterable[F]) -> list[F]:
    """Copies of ``findings``, errors first, then warnings, then information findings. The sort is stable, so
    findings of one severity keep the producer's order. The copies are deep, so the result shares no finding
    with the caller."""
    return sorted(
        (finding.model_copy(deep=True) for finding in findings), key=lambda finding: _RANK[finding.severity]
    )


def first_actionable_finding[F: BenchhandFinding](findings: Iterable[F]) -> F | None:
    """A copy of the finding that comes first after ``order_findings``: the first error, else the first warning,
    else the first information finding. None when there is no finding."""
    first: F | None = None
    for (
        finding
    ) in findings:  # copy each new best as it is yielded, as order_findings does: at most three copies
        if first is None or _RANK[finding.severity] < _RANK[first.severity]:
            first = finding.model_copy(deep=True)
    return first
