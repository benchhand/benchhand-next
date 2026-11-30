# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""``ProvenanceStamp``: the generated model of ``schemas/tool/provenance.schema.json`` that also checks the
schema's own rules when it is built.

datamodel-code-generator turns the schema's ``oneOf`` of ``tool`` and ``tool_sha256`` into an ordinary union
whose branches each admit the other's field, and drops its ``dependentRequired``. So the generated
``BenchhandProvenanceStampProvisional`` accepts a stamp with both a tool and a tool digest, a known tool
without its contracts, or an unknown one with contracts. This subclass runs the published schema on every
stamp it builds, so no stamp that breaks the contract leaves the process (ADR-0017: every boundary validates
at runtime)."""

from __future__ import annotations

from typing import Self

from pydantic import model_validator

from .models.tool.provenance_schema import BenchhandProvenanceStampProvisional
from .validation import violations

PROVENANCE_SCHEMA_ID = "https://benchhand.github.io/benchhand/contracts/tool/provenance.schema.json"


class ProvenanceStamp(BenchhandProvenanceStampProvisional):
    """A provenance stamp, refused with a pydantic ``ValidationError`` unless it matches the published
    schema."""

    @model_validator(mode="after")
    def _matches_the_published_schema(self) -> Self:
        # Only the fields the caller gave: a field given as None stays, and the contract, which has no null,
        # refuses it.
        found = violations(PROVENANCE_SCHEMA_ID, self.model_dump(mode="json", exclude_unset=True))
        if found:
            raise ValueError("; ".join(str(violation) for violation in found))
        return self
