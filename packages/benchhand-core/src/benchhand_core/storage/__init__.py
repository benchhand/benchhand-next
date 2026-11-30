# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Project storage: the zones on disk, sealed bundles, the object store and the state database (spec 003)."""

from benchhand_contracts.models.record.bundle_manifest_schema import BundleKind

from benchhand_core.storage.layout import ProjectLayout

__all__ = ["BundleKind", "ProjectLayout"]
