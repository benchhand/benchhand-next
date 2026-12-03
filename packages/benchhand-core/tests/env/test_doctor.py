# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""DoctorService: the fold, source isolation, timing and provider-name ids (spec 009, FR-020 to FR-030).
Ports reference/skills/cad-flow/tests/test_preflight.py:70 (a required failure fails the report) and :78
(the report carries elapsed time)."""

from __future__ import annotations

import errno
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

import pytest
from benchhand_contracts import Finding
from benchhand_contracts.models.env.doctor_schema import CheckStatus, DoctorCheck, DoctorStatus
from benchhand_core.env import (
    PROVIDER_NAMES_CHECK_ID,
    CheckSource,
    DoctorService,
    ProviderNameError,
    check_from_finding,
    provider_id_segment,
    provider_id_segments,
)

P, W, F, S, U = (
    CheckStatus.pass_,
    CheckStatus.warn,
    CheckStatus.fail,
    CheckStatus.skip,
    CheckStatus.unknown,
)


def make(id: str, status: CheckStatus, *, required: bool = True) -> DoctorCheck:  # noqa: A002
    return DoctorCheck(
        id=id,
        title=id,
        owner="test",
        required=required,
        status=status,
        reason="why" if status in (S, U) else None,
        fix="do it" if status in (W, F, U) else None,
    )


@dataclass
class Source:
    id: str
    result: Any = None
    error: BaseException | None = None
    title: str = "A source"
    owner: str = "test"
    required: bool = True
    calls: list[int] = field(default_factory=list)

    def run(self) -> Sequence[DoctorCheck]:
        self.calls.append(1)
        if self.error:
            raise self.error
        return self.result if self.result is not None else [make(self.id, P)]


def report_of(*sources: CheckSource, **kwargs: Any):
    return DoctorService(sources, benchhand_version="1.2.3", **kwargs).run()


# Ports test_preflight.py:70 and :78.
def test_required_failure_fails_the_report() -> None:
    report = report_of(Source("uv"), Source("freecad", [make("freecad", F)]))
    assert report.status is DoctorStatus.fail
    assert [c.fix for c in report.checks] == [None, "do it"]


def test_report_has_elapsed_ms_and_version() -> None:
    ticks = iter([10.0, 11.25])
    report = report_of(Source("uv"), clock=lambda: next(ticks))
    assert report.elapsed_ms == 1250
    assert report.benchhand_version == "1.2.3"


@pytest.mark.parametrize(
    ("checks", "expected"),
    [
        ([(F, True), (P, True)], DoctorStatus.fail),
        ([(U, True), (P, True)], DoctorStatus.unknown),
        ([(W, True), (P, True)], DoctorStatus.pass_),
        ([(P, True), (U, False)], DoctorStatus.pass_),
        ([(P, True), (F, False)], DoctorStatus.pass_),
        ([(S, True), (P, True)], DoctorStatus.pass_),
        ([(W, True)], DoctorStatus.pass_),
        ([(S, True), (S, True)], DoctorStatus.unknown),
        ([(S, True), (P, False)], DoctorStatus.unknown),
        ([(F, True), (U, True)], DoctorStatus.fail),
        ([], DoctorStatus.unknown),
    ],
    ids=[
        "required-fail",
        "required-unknown",
        "required-warn",
        "optional-unknown",
        "optional-fail",
        "required-skip-rest-pass",
        "required-warn-only",
        "all-required-skipped",
        "required-skipped-optional-pass",
        "fail-beats-unknown",
        "no-checks",
    ],
)
def test_fold(checks: list[tuple[CheckStatus, bool]], expected: DoctorStatus) -> None:
    sources = [Source(f"c{i}", [make(f"c{i}", s, required=r)]) for i, (s, r) in enumerate(checks)]
    assert report_of(*sources).status is expected


def test_raising_source_is_unknown_with_reason_and_others_still_run() -> None:
    after = Source("after")
    report = report_of(Source("a", error=RuntimeError("secret /home/x")), after)
    first = report.checks[0]
    assert (first.id, first.status, first.required) == ("a", U, True)
    assert first.reason == "The check could not run (RuntimeError)."
    assert "secret" not in str(first) and first.fix
    assert after.calls and report.status is DoctorStatus.unknown


def test_os_error_reports_errno_name_only() -> None:
    error = OSError(errno.EACCES, "Permission denied", "/home/x/secret")
    reason = report_of(Source("a", error=error)).checks[0].reason
    assert reason == "The check could not run (EACCES)."


@pytest.mark.parametrize("bad_errno", [[1], {}, "EACCES", float(errno.EACCES), 99999])
def test_os_error_with_odd_errno_uses_fixed_reason_and_later_sources_run(bad_errno: Any) -> None:
    error = OSError(bad_errno, "boom")
    after = Source("after")
    report = report_of(Source("a", error=error), after)
    assert report.checks[0].reason == "The check could not run (OSError)."
    assert after.calls and [c.id for c in report.checks] == ["a", "after"]


def test_source_cannot_emit_a_later_sources_fallback_id() -> None:
    later = Source("later", error=RuntimeError("x"))
    report = report_of(Source("first", [make("later", P)]), later)
    assert [(c.id, c.status) for c in report.checks] == [("first", U), ("later", U)]
    assert report.status is DoctorStatus.unknown


def test_source_cannot_emit_a_later_sources_id_when_later_is_malformed() -> None:
    report = report_of(Source("first", [make("later", P)]), Source("later", [object()]))
    assert [c.id for c in report.checks] == ["first", "later"]
    assert all(c.status is U for c in report.checks)


class _FlakyId:
    """A source whose ``id`` read depends on whether ``run`` has happened: ``before`` first, ``after`` once it
    has (``None`` makes the read raise). ``run`` returns ``result`` or raises ``error``."""

    title, owner, required = "A source", "test", True

    def __init__(
        self, before: str | None, after: str | None, *, result: Any = None, error: Exception | None = None
    ):
        self._ids = (before, after)
        self._result, self._error, self._ran = result, error, False

    @property
    def id(self) -> str:
        value = self._ids[self._ran]
        if value is None:
            raise RuntimeError("no id")
        return value

    def run(self) -> Sequence[DoctorCheck]:
        self._ran = True
        if self._error:
            raise self._error
        return self._result


def test_id_that_breaks_after_run_does_not_abort_the_report() -> None:
    report = report_of(
        Source("first"), _FlakyId("fragile", None, result=[make("fragile", P)]), Source("last")
    )
    assert [(c.id, c.status) for c in report.checks] == [("first", P), ("fragile", P), ("last", P)]


def test_source_that_changes_its_id_then_raises_leaves_no_duplicate() -> None:
    report = report_of(_FlakyId("mover", "later", error=RuntimeError("x")), Source("later"))
    ids = [c.id for c in report.checks]
    assert ids == ["mover", "later"] and len(set(ids)) == len(ids)


def test_unreadable_id_is_refused_with_one_finding_and_others_run() -> None:
    before, after = Source("before"), Source("after")
    report = report_of(before, _FlakyId(None, None, result=[]), after)
    assert [c.status for c in report.checks] == [P, U, P]
    assert before.calls and after.calls
    assert report.checks[1].id == "doctor_source_1" and report.status is DoctorStatus.unknown


def test_optional_source_failure_does_not_change_status() -> None:
    report = report_of(Source("a"), Source("b", error=ValueError(), required=False))
    assert report.checks[1].status is U and report.status is DoctorStatus.pass_


def test_order_follows_sources() -> None:
    report = report_of(Source("b"), Source("a"), Source("c"))
    assert [c.id for c in report.checks] == ["b", "a", "c"]


@pytest.mark.parametrize(
    "result",
    [[], ["not a check"], [make("a", P), make("a", P)], [make("uv", P)]],
    ids=["empty", "wrong-type", "duplicate-in-source", "duplicate-across-sources"],
)
def test_invalid_source_output_is_unknown(result: list[Any]) -> None:
    report = report_of(Source("uv"), Source("a", result))
    check = report.checks[1]
    assert (check.id, check.status) == ("a", U)
    assert report.status is DoctorStatus.unknown


def test_check_that_breaks_conditional_rules_is_unknown() -> None:
    bad = DoctorCheck(id="a", title="t", owner="o", required=True, status=F)  # a fail with no fix
    check = report_of(Source("a", [bad])).checks[0]
    assert check.status is U


def test_returned_check_is_a_copy() -> None:
    original = make("a", P)
    report = report_of(Source("a", [original]))
    assert report.checks[0] is not original


def test_duplicate_source_ids_refused() -> None:
    with pytest.raises(ValueError, match="one id"):
        DoctorService([Source("a"), Source("a")], benchhand_version="1")


def test_results_unknown_is_passed_through() -> None:
    service = DoctorService([Source("a")], benchhand_version="1")
    assert service.run(results_unknown=True).results_unknown is True
    assert service.run().results_unknown is False


def test_provider_hyphen_maps_to_underscore() -> None:
    assert provider_id_segment("kernel-cadquery") == "kernel_cadquery"


def test_provider_name_collision_fails_closed_with_one_finding() -> None:
    source = Source("uv")
    report = report_of(source, provider_names=["a-b", "a_b"])
    assert [(c.id, c.status) for c in report.checks] == [(PROVIDER_NAMES_CHECK_ID, F)]
    assert report.status is DoctorStatus.fail and not source.calls


def test_provider_names_without_collision_run_sources() -> None:
    assert report_of(Source("uv"), provider_names=["a-b", "a-c"]).status is DoctorStatus.pass_


def test_invalid_provider_name_fails_closed() -> None:
    with pytest.raises(ProviderNameError):
        provider_id_segments(["Bad Name"])
    assert report_of(Source("uv"), provider_names=["Bad Name"]).status is DoctorStatus.fail


def test_finding_message_and_action_reach_the_check() -> None:
    finding = Finding.model_validate(
        {
            "code": "settings.outside_roots",
            "severity": "error",
            "path": "benchhand.toml",
            "message": "A configuration path leads outside its folder.",
            "action": "Point the path inside the folder.",
        }
    )
    check = check_from_finding(finding, id="config", title="Config", owner="config", required=True)
    report = report_of(Source("config", [check]))
    got = report.checks[0]
    assert (got.status, got.fix) == (F, "Point the path inside the folder.")
    assert {f.name: f.value for f in got.facts or []} == {
        "code": "settings.outside_roots",
        "message": "A configuration path leads outside its folder.",
    }
    assert report.status is DoctorStatus.fail
