# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Spec 003's limits that its code reads, declared for the limit registry (research R18; ADR-0024), fields of the
``storage`` table in ``benchhand.toml``.

Each entry's default and minimum come from its generated field in ``config/benchhand``. A project's file may lower
each one and raise none (ADR-0024, decision 5)."""

from __future__ import annotations

from types import MappingProxyType

from benchhand_contracts.models.config.benchhand_schema import StorageSettings
from benchhand_contracts.models.config.limits_schema import LimitUnit

from benchhand_core.config.limits import LimitEntry

OWNER = "003"

PATH_MAX = 4096
"""Linux's ``PATH_MAX``, the longest path that opens: ``storage.max_path_bytes``'s ceiling (research R18)."""

LIMITS: tuple[LimitEntry, ...] = (
    LimitEntry("storage.max_path_bytes", OWNER, StorageSettings, LimitUnit.bytes, stated_ceiling=PATH_MAX),
    # FR-064 and research R17's budgets; the ceilings are research R18's: 16 times the default, 256 for a depth.
    LimitEntry(
        "storage.max_manifest_bytes", OWNER, StorageSettings, LimitUnit.bytes, stated_ceiling=268_435_456
    ),
    LimitEntry(
        "storage.max_manifest_entries", OWNER, StorageSettings, LimitUnit.entries, stated_ceiling=1_600_000
    ),
    LimitEntry("storage.max_walk_depth", OWNER, StorageSettings, LimitUnit.levels, stated_ceiling=256),
    LimitEntry(
        "storage.max_walk_entries", OWNER, StorageSettings, LimitUnit.entries, stated_ceiling=3_200_000
    ),
    # The fence wait (FR-069; lead ruling, round 1 of PR #194): registered before the fences module reads it, so
    # a project's file may lower it and raise none. Its ceiling is the derived one, 16 times the default.
    LimitEntry("storage.fence_wait_ms", OWNER, StorageSettings, LimitUnit.milliseconds),
)
"""Research R18's entries that spec 003's code reads so far, and the fence wait. The registry loads them; this
module registers nothing."""

ENTRIES = MappingProxyType({entry.name: entry for entry in LIMITS})
"""Each entry by its name."""
