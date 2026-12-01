# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The result envelope's rules (spec 008): the finding order and the first actionable finding, and the verdict
rule."""

from benchhand_core.envelope.order import SEVERITY_ORDER, first_actionable_finding, order_findings
from benchhand_core.envelope.verdict import WEAKEST_FIRST, weakest

__all__ = [
    "SEVERITY_ORDER",
    "WEAKEST_FIRST",
    "first_actionable_finding",
    "order_findings",
    "weakest",
]
