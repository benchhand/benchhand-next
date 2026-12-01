# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The verdict rule (spec 008, FR-004; research R6): a check's verdict is no stronger than its weakest assessed
part, in the order fail, unknown, not_assessed, pass. Spec 001's gate aggregation (its FR-021) uses the same
function, so one order holds at both."""

from __future__ import annotations

from collections.abc import Iterable

from benchhand_contracts.models.envelope.envelope_schema import Verdict

WEAKEST_FIRST: tuple[Verdict, ...] = (Verdict.fail, Verdict.unknown, Verdict.not_assessed, Verdict.pass_)
"""The verdicts from the weakest to the strongest."""


def weakest(verdicts: Iterable[Verdict]) -> Verdict:
    """The weakest of the parts' ``verdicts``. No part gives ``not_assessed``, because nothing was assessed, so
    ``pass`` needs at least one part and every part passing. It takes verdicts only: a warning or information
    finding never lowers the verdict."""
    given = set(verdicts)
    return next((verdict for verdict in WEAKEST_FIRST if verdict in given), Verdict.not_assessed)
