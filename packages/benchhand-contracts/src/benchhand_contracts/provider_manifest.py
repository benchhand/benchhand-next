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

from typing import ClassVar

from .checked import SchemaCheckedModel
from .models.provider.manifest_schema import BenchhandProviderToml

PROVIDER_MANIFEST_SCHEMA_ID = "https://benchhand.github.io/benchhand/contracts/provider/manifest.schema.json"


class ProviderManifest(SchemaCheckedModel, BenchhandProviderToml):
    """A provider manifest, refused with a ``ContractRefusal`` unless it matches the published
    schema."""

    published_schema_id: ClassVar[str] = PROVIDER_MANIFEST_SCHEMA_ID
