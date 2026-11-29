# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The chain's stable finding codes (spec 011, research R7), and the order of the findings steps add
(FR-028, FR-029). Each code matches the finding code pattern of ``contracts/common/finding.tsp``."""

from __future__ import annotations

from collections.abc import Iterable

from benchhand_core.record.finding import Finding, Severity

DISPATCH_UNKNOWN_TOOL = "chain.dispatch.unknown_tool"
DISPATCH_ADMIN_REFUSED = "chain.dispatch.admin_refused"
VALIDATION_ARGUMENT_INVALID = "chain.validation.argument_invalid"
VALIDATION_ARGUMENT_NOT_JSON = "chain.validation.argument_not_json"
VALIDATION_ARGUMENTS_TOO_LARGE = "chain.validation.arguments_too_large"
VALIDATION_RESULT_INVALID = "chain.validation.result_invalid"
RESULT_OVER_BOUND = "chain.result.over_bound"
PROVENANCE_INPUT_OUTSIDE_ROOTS = "chain.provenance.input_outside_roots"
POLICY_STAGE_UNKNOWN = "chain.policy.stage_unknown"
AUDIT_NOT_WRITTEN = "chain.audit.not_written"
PROVENANCE_NOT_STAMPED = "chain.provenance.not_stamped"

VALIDATION_FAILED = "chain.validation.failed"
POLICY_FAILED = "chain.policy.failed"
AUDIT_FAILED = "chain.audit.failed"
PROVENANCE_FAILED = "chain.provenance.failed"
CACHE_FAILED = "chain.cache.failed"
TELEMETRY_FAILED = "chain.telemetry.failed"

_SEVERITY_RANK = {Severity.error: 0, Severity.warning: 1, Severity.info: 2}


def order_findings(findings: Iterable[Finding]) -> list[Finding]:
    """Every finding, errors first, then warnings, then info, each severity in the producer's order."""
    # STUB(bhn-lplr): spec 008's envelope builder orders the findings; this stable severity sort stands in.
    return sorted(findings, key=lambda finding: _SEVERITY_RANK[finding.severity])
