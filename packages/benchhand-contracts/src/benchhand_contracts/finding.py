# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""``Finding``: the generated model of ``schemas/common/finding.schema.json`` that also checks the schema's
own rules when it is built.

datamodel-code-generator drops the schema's ``not``, ``if``/``then`` and ``dependentRequired`` rules, so the
generated ``BenchhandFinding`` accepts a finding that names both a path and an argument, a path and a
host_path, neither and no subject, or a pointer, line or column without what it needs. This subclass runs
the published schema on every finding it builds, so no finding that breaks the contract leaves the process
(ADR-0017: every boundary validates at runtime)."""

from __future__ import annotations

from typing import Self

from pydantic import model_validator

from .models.common.finding_schema import BenchhandFinding
from .validation import violations

FINDING_SCHEMA_ID = "https://benchhand.github.io/benchhand/contracts/common/finding.schema.json"


class Finding(BenchhandFinding):
    """A finding, refused with a pydantic ``ValidationError`` unless it matches the published schema."""

    @model_validator(mode="after")
    def _matches_the_published_schema(self) -> Self:
        # Only the fields the caller gave: a field given as None stays, and the contract, which has no null,
        # refuses it.
        found = violations(FINDING_SCHEMA_ID, self.model_dump(mode="json", exclude_unset=True))
        if found:
            raise ValueError("; ".join(str(violation) for violation in found))
        return self
