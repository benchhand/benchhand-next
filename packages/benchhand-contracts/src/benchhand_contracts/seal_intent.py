# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""``SealIntent``: the generated model of ``schemas/record/seal-intent.schema.json`` that also checks the
schema's own rules when it is built.

datamodel-code-generator drops the schema's ``not`` rules and its ``uniqueItems``, so the generated
``BenchhandSealIntentSealJsonProvisional`` accepts a carried check of kind ``versions``, a subject of ``.`` or
``..``, or the same carried check twice. This subclass runs the published schema on every seal intent it
builds, so no intent that breaks the contract leaves the process (ADR-0017: every boundary validates at
runtime)."""

from __future__ import annotations

from typing import Self

from pydantic import model_validator

from .models.record.seal_intent_schema import BenchhandSealIntentSealJsonProvisional
from .validation import violations

SEAL_INTENT_SCHEMA_ID = "https://benchhand.github.io/benchhand/contracts/record/seal-intent.schema.json"


class SealIntent(BenchhandSealIntentSealJsonProvisional):
    """A seal intent, refused with a pydantic ``ValidationError`` unless it matches the published schema."""

    @model_validator(mode="after")
    def _matches_the_published_schema(self) -> Self:
        # Every key the caller supplied is checked, None included, as the seal intent has no null.
        found = violations(
            SEAL_INTENT_SCHEMA_ID, self.model_dump(mode="json", by_alias=True, exclude_unset=True)
        )
        if found:
            raise ValueError("; ".join(str(violation) for violation in found))
        return self
