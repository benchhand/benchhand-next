# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""``Envelope``: the generated model of ``schemas/envelope/envelope.schema.json`` that also checks the schema's
own rules when it is built.

datamodel-code-generator drops the schema's ``allOf`` of ``if``/``then`` rules, so the generated
``BenchhandMcpToolResultEnvelopeProvisional`` accepts a cold result with no ``warm_reason``, a refusal with
no reason, a job handle on a result that isn't pending, or a verdict on one that isn't ok. This subclass runs
the published schema on every envelope it builds, so no envelope that breaks the contract leaves the process
(ADR-0017: every boundary validates at runtime)."""

from __future__ import annotations

from typing import Self

from pydantic import model_validator

from .models.envelope.envelope_schema import BenchhandMcpToolResultEnvelopeProvisional
from .validation import violations

ENVELOPE_SCHEMA_ID = "https://benchhand.github.io/benchhand/contracts/envelope/envelope.schema.json"


class Envelope(BenchhandMcpToolResultEnvelopeProvisional):
    """A tool result envelope, refused with a pydantic ``ValidationError`` unless it matches the published
    schema."""

    @model_validator(mode="after")
    def _matches_the_published_schema(self) -> Self:
        # A field set to None is absent, as the envelope and its findings have no null. The job handle has
        # required nulls, such as resultPath, so it keeps every field it was given.
        instance = self.model_dump(mode="json", by_alias=True, exclude_none=True)
        if self.job is not None:
            instance["job"] = self.job.model_dump(mode="json", by_alias=True, exclude_unset=True)
        found = violations(ENVELOPE_SCHEMA_ID, instance)
        if found:
            raise ValueError("; ".join(str(violation) for violation in found))
        return self
