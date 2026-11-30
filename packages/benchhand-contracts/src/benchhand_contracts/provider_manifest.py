# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""``ProviderManifest``: the generated model of ``schemas/provider/manifest.schema.json`` that also checks the
schema's own rules when it is built.

datamodel-code-generator drops the ``not`` of ``PackageRelativePath`` and the ``uniqueItems`` of the freecad
environment's ``addons``, so the generated ``BenchhandProviderToml`` accepts a lock path with a ``..`` segment
or a drive letter, and the same addon listed twice. This subclass runs the published schema on every manifest
it builds, so no manifest that breaks the contract leaves the process (ADR-0017: every boundary validates at
runtime)."""

from __future__ import annotations

from typing import Self

from pydantic import model_validator

from .models.provider.manifest_schema import BenchhandProviderToml
from .validation import violations

PROVIDER_MANIFEST_SCHEMA_ID = "https://benchhand.github.io/benchhand/contracts/provider/manifest.schema.json"


class ProviderManifest(BenchhandProviderToml):
    """A provider manifest, refused with a pydantic ``ValidationError`` unless it matches the published
    schema."""

    @model_validator(mode="after")
    def _matches_the_published_schema(self) -> Self:
        # Only the fields the caller gave, by their manifest names such as requires-python: a field given as
        # None stays, and the contract, which has no null, refuses it.
        instance = self.model_dump(mode="json", by_alias=True, exclude_unset=True)
        found = violations(PROVIDER_MANIFEST_SCHEMA_ID, instance)
        if found:
            raise ValueError("; ".join(str(violation) for violation in found))
        return self
