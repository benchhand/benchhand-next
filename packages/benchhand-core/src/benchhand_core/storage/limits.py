# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Spec 003's limits that its code reads, declared for the limit registry (research R18; ADR-0024), fields of the
``storage`` table in ``benchhand.toml``.

Each entry's default and minimum come from its generated field in ``config/benchhand``. Each layer overrides the
ones below it within the entry's range (ADR-0026)."""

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
    LimitEntry("storage.max_git_file_bytes", OWNER, StorageSettings, LimitUnit.bytes),
)
"""Research R18's entries that spec 003's code reads so far. The registry loads them; this module registers
nothing."""

ENTRIES = MappingProxyType({entry.name: entry for entry in LIMITS})
"""Each entry by its name."""
