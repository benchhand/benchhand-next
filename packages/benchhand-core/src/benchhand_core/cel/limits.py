# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Spec 002's limits, declared for the limit registry (002 FR-048, FR-049 and FR-052; research R20; ADR-0024): the
bounds the CEL pipeline reads and runs within, each a field of the ``cel`` table in ``benchhand.toml``.

Each entry's default and minimum come from its generated field in ``cel/settings``. Each ceiling is derived
(ADR-0024, decision 7): 16 times the default, or ``DEPTH_CEILING`` for the two depths. A project's file may
lower each one and raise none (002 FR-052). The evaluation cost stays deferred under ``cel-evaluation-cost``, so
it has no entry."""

from __future__ import annotations

from types import MappingProxyType

from benchhand_contracts.models.cel.settings_schema import BenchhandCelSettingsProvisional as CelSettings
from benchhand_contracts.models.config.limits_schema import LimitUnit

from benchhand_core.config.limits import LimitEntry

OWNER = "002"

LIMITS: tuple[LimitEntry, ...] = (
    LimitEntry("cel.max_source_bytes", OWNER, CelSettings, LimitUnit.bytes),
    LimitEntry("cel.max_artifact_bytes", OWNER, CelSettings, LimitUnit.bytes),
    LimitEntry("cel.max_json_depth", OWNER, CelSettings, LimitUnit.levels),
    LimitEntry("cel.max_expression_depth", OWNER, CelSettings, LimitUnit.levels),
    LimitEntry("cel.compile_timeout_seconds", OWNER, CelSettings, LimitUnit.seconds),
    LimitEntry("cel.max_output_bytes", OWNER, CelSettings, LimitUnit.bytes),
    LimitEntry("cel.max_error_bytes", OWNER, CelSettings, LimitUnit.bytes),
    LimitEntry("cel.max_authored_text_bytes", OWNER, CelSettings, LimitUnit.bytes),
)
"""The eight entries of research R20, in its order. The registry loads them; this module registers nothing."""

ENTRIES = MappingProxyType({entry.name: entry for entry in LIMITS})
"""Each entry by its name."""
