# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""``CheckSource``: one owner's doctor checks (spec 009, data-model.md; FR-030), and the helpers a source uses
to build a ``DoctorCheck``. The check and report shapes are the generated ``env/doctor`` models (ADR-0017)."""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from typing import Protocol

from benchhand_contracts import Finding
from benchhand_contracts.models.common.finding_schema import Severity
from benchhand_contracts.models.env.doctor_schema import CheckStatus, DoctorCheck, DoctorFact

DOCTOR_CHECK_SCHEMA_ID = (
    "https://benchhand.github.io/benchhand/contracts/env/doctor.schema.json#/$defs/DoctorCheck"
)

_SEGMENT = re.compile(r"^[a-z0-9_]+$")
_NO_FIX = "Correct the file the message names, then run benchhand doctor again."


class CheckSource(Protocol):
    """One owner's doctor checks. ``id``, ``title``, ``owner`` and ``required`` name the source's own check,
    which the service reports as ``unknown`` when ``run`` raises or returns data that breaks the contract."""

    @property
    def id(self) -> str: ...

    @property
    def title(self) -> str: ...

    @property
    def owner(self) -> str: ...

    @property
    def required(self) -> bool: ...

    def run(self) -> Sequence[DoctorCheck]:
        """Inspect and return the source's checks. It should not raise; the service isolates it if it does."""
        ...


class ProviderNameError(ValueError):
    """A provider name can't be a check id segment, or two names map to one segment."""


def provider_id_segment(name: str) -> str:
    """The check id segment of a provider name: its hyphens become underscores (009 Q2). Refuse a name whose
    result isn't a segment of the finding code's rule."""
    segment = name.replace("-", "_")
    if not _SEGMENT.fullmatch(segment):
        raise ProviderNameError("a provider name doesn't map to a check id segment")
    return segment


def provider_id_segments(names: Iterable[str]) -> dict[str, str]:
    """``provider_id_segment`` of each name, refusing a set of names where two map to one segment."""
    mapping: dict[str, str] = {}
    taken: set[str] = set()
    for name in names:
        segment = provider_id_segment(name)
        if segment in taken:
            raise ProviderNameError("two provider names map to one check id")
        taken.add(segment)
        mapping[name] = segment
    return mapping


_STATUS_OF_SEVERITY = {
    Severity.error: CheckStatus.fail,
    Severity.warning: CheckStatus.warn,
    Severity.info: CheckStatus.pass_,
}


def check_from_finding(finding: Finding, *, id: str, title: str, owner: str, required: bool) -> DoctorCheck:  # noqa: A002
    """A check that carries a finding through: the finding's severity gives the status, its message and code
    are facts and its ``action`` is the check's fix (FR-063: configuration findings are doctor checks)."""
    status = _STATUS_OF_SEVERITY[finding.severity]
    fix = finding.action
    if fix is None and status is not CheckStatus.pass_:
        fix = _NO_FIX
    return DoctorCheck(
        id=id,
        title=title,
        owner=owner,
        required=required,
        status=status,
        fix=fix,
        facts=[
            DoctorFact(name="code", value=finding.code),
            DoctorFact(name="message", value=finding.message),
        ],
    )
