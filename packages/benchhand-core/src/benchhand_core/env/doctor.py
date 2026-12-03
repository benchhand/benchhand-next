# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""``DoctorService`` (spec 009, FR-019 to FR-030; research R7): runs a fixed, ordered list of check sources,
isolates each, folds the required checks into the report's status and times the run.

The service takes values. It reads no environment variable and evaluates no flag; the edge passes the version
and the sources. Fail closed: a source that raises, returns nothing or returns data that breaks the contract
is an ``unknown`` check with a fixed reason, never a pass and never absent. A reason holds the exception's class
and, for an OS error, its errno name; it never quotes host paths, values or OS text."""

from __future__ import annotations

import errno
import time
from collections.abc import Callable, Iterable, Sequence
from typing import Any

from benchhand_contracts import validation
from benchhand_contracts.models.env.doctor_schema import (
    CheckStatus,
    DoctorCheck,
    DoctorReport,
    DoctorStatus,
)

from .checks import DOCTOR_CHECK_SCHEMA_ID, CheckSource, ProviderNameError, provider_id_segments

_FIX = "Run benchhand doctor again; if the check stays unknown, report its id."
PROVIDER_NAMES_CHECK_ID = "provider.names"


def fold_status(checks: Sequence[DoctorCheck]) -> DoctorStatus:
    """FR-022: only required checks count. ``fail`` if one fails; else ``unknown`` if one is unknown or every
    required check is skipped (no required check counts as all skipped); else ``pass``. A required warn or
    skip counts toward ``pass``; an optional check never changes the status."""
    required = [check.status for check in checks if check.required]
    if CheckStatus.fail in required:
        return DoctorStatus.fail
    if CheckStatus.unknown in required:
        return DoctorStatus.unknown
    if all(status is CheckStatus.skip for status in required):
        return DoctorStatus.unknown
    return DoctorStatus.pass_


class DoctorService:
    """Runs ``sources`` in their given order and builds the ``DoctorReport``."""

    def __init__(
        self,
        sources: Iterable[CheckSource],
        *,
        benchhand_version: str,
        provider_names: Iterable[str] = (),
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._sources = tuple(sources)
        self._version = benchhand_version
        self._provider_names = tuple(provider_names)
        self._clock = clock
        ids = [
            _unknown(source, "probe").id for source in self._sources
        ]  # Refuses a source with a bad identity.
        if len(set(ids)) != len(ids):
            raise ValueError("two check sources have one id")
        if not benchhand_version:
            raise ValueError("benchhand_version is empty")

    def run(self, *, results_unknown: bool = False) -> DoctorReport:
        """Run every source, in order, and fold the report."""
        started = self._clock()
        collision = self._provider_name_check()
        checks = [collision] if collision else self._collect()
        elapsed_ms = max(0, round((self._clock() - started) * 1000))
        return DoctorReport(
            status=fold_status(checks),
            checks=checks,
            results_unknown=results_unknown,
            benchhand_version=self._version,
            elapsed_ms=elapsed_ms,
        )

    def _provider_name_check(self) -> DoctorCheck | None:
        try:
            provider_id_segments(self._provider_names)
        except ProviderNameError as error:
            return DoctorCheck(
                id=PROVIDER_NAMES_CHECK_ID,
                title="Provider names",
                owner="doctor",
                required=True,
                status=CheckStatus.fail,
                fix=f"{error}. Rename one provider.",
            )
        return None

    def _collect(self) -> list[DoctorCheck]:
        checks: list[DoctorCheck] = []
        seen: set[str] = set()
        for source in self._sources:
            # Every other source's fallback id is reserved up front, so a source can't pre-empt it.
            reserved = {other.id for other in self._sources if other is not source}
            produced = _run_source(source, seen | reserved)
            seen.update(check.id for check in produced)
            checks.extend(produced)
        return checks


def _run_source(source: CheckSource, taken: set[str]) -> list[DoctorCheck]:
    try:
        raw = list(source.run())
    except Exception as error:  # noqa: BLE001 - FR-030: any failure in a source is that source's unknown check.
        return [_unknown(source, _reason_of(error))]
    if not raw:
        return [_unknown(source, "The source returned no checks.")]
    checks = [_checked(item) for item in raw]
    if any(check is None for check in checks):
        return [_unknown(source, "The source returned a check that breaks the doctor contract.")]
    valid = [check for check in checks if check is not None]
    ids = [check.id for check in valid]
    if len(set(ids)) != len(ids) or taken.intersection(ids):
        return [_unknown(source, "The source returned a check id that is already in the report.")]
    return valid


def _checked(item: Any) -> DoctorCheck | None:
    """A copy of ``item`` built from its wire form, or ``None`` unless it is a check the contract accepts."""
    if not isinstance(item, DoctorCheck):
        return None
    try:
        wire = item.model_dump(mode="json", by_alias=True, exclude_none=True)
        if validation.violations(DOCTOR_CHECK_SCHEMA_ID, wire):
            return None
        return DoctorCheck.model_validate(wire)
    except Exception:  # noqa: BLE001 - a check that can't be read back is invalid.
        return None


def _reason_of(error: Exception) -> str:
    detail = type(error).__name__
    if isinstance(error, OSError) and type(error.errno) is int and error.errno in errno.errorcode:
        detail = errno.errorcode[error.errno]
    return f"The check could not run ({detail})."


def _unknown(source: CheckSource, reason: str) -> DoctorCheck:
    return DoctorCheck(
        id=source.id,
        title=source.title,
        owner=source.owner,
        required=source.required,
        status=CheckStatus.unknown,
        reason=reason,
        fix=_FIX,
    )
