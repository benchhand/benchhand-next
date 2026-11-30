# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""``VerificationRow``: the generated model of ``schemas/record/verification-row.schema.json`` that also checks
the schema's own rules when it is built.

datamodel-code-generator drops the schema's ``allOf`` of ``if``/``then`` rules, so the generated
``BenchhandVerificationMatrixRowHwVerificationCsv`` accepts a ``not_applicable`` row with neither a reason nor a
decision, or a ``waived`` row without both. This subclass runs the published schema on every row it builds, so
no row that breaks the contract leaves the process (ADR-0017: every boundary validates at runtime)."""

from __future__ import annotations

from typing import Self

from pydantic import model_validator

from .models.record.verification_row_schema import BenchhandVerificationMatrixRowHwVerificationCsv
from .validation import violations

VERIFICATION_ROW_SCHEMA_ID = (
    "https://benchhand.github.io/benchhand/contracts/record/verification-row.schema.json"
)


class VerificationRow(BenchhandVerificationMatrixRowHwVerificationCsv):
    """A verification matrix row, refused with a pydantic ``ValidationError`` unless it matches the published
    schema."""

    @model_validator(mode="after")
    def _matches_the_published_schema(self) -> Self:
        # Every key the caller supplied is checked, None included: a blank reason or decision cell reads back
        # as null, and the schema counts a null one as absent.
        found = violations(
            VERIFICATION_ROW_SCHEMA_ID, self.model_dump(mode="json", by_alias=True, exclude_unset=True)
        )
        if found:
            raise ValueError("; ".join(str(violation) for violation in found))
        return self
