# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Spec 009's own limits, declared for the limit registry (FR-077; research R16): the probe bounds of
``doctor`` (FR-066), the managed download's bounds of ``setup`` (FR-068), and the walk bounds and list count of
``rules compile`` (FR-069).

Each entry's default and minimum come from its generated settings field in ``config/benchhand``; each ceiling is
derived (ADR-0024, decision 7): 16 times the default, or ``DEPTH_CEILING`` for the walk depth. Each layer
overrides the ones below it within that range (ADR-0026)."""

from __future__ import annotations

from types import MappingProxyType

from benchhand_contracts.models.config.benchhand_schema import DoctorSettings, RulesSettings, SetupSettings

from benchhand_core.config import LimitEntry, LimitUnit

OWNER = "009"

LIMITS: tuple[LimitEntry, ...] = (
    LimitEntry("doctor.probe_timeout_s", OWNER, DoctorSettings, LimitUnit.seconds),
    LimitEntry("doctor.probe_max_output_bytes", OWNER, DoctorSettings, LimitUnit.bytes),
    LimitEntry("setup.download_timeout_s", OWNER, SetupSettings, LimitUnit.seconds),
    LimitEntry("setup.download_max_bytes", OWNER, SetupSettings, LimitUnit.bytes),
    LimitEntry("setup.extract_max_bytes", OWNER, SetupSettings, LimitUnit.bytes),
    LimitEntry("setup.extract_max_entries", OWNER, SetupSettings, LimitUnit.entries),
    LimitEntry("rules.max_walk_entries", OWNER, RulesSettings, LimitUnit.entries),
    LimitEntry("rules.max_walk_depth", OWNER, RulesSettings, LimitUnit.levels),
    LimitEntry("rules.max_lists", OWNER, RulesSettings, LimitUnit.entries),
)
"""The nine entries of research R16, in its order. The registry loads them; this module registers nothing."""

ENTRIES = MappingProxyType({entry.name: entry for entry in LIMITS})
"""Each entry by its name."""
