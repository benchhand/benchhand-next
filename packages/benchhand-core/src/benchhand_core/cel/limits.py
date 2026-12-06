# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Spec 002's limits, declared for the limit registry (002 FR-048, FR-049 and FR-052; research R20; ADR-0024): the
bounds the CEL pipeline reads and runs within, each a field of the ``cel`` table in ``benchhand.toml``.

Each entry's default and minimum come from its generated field in ``cel/settings``'s ``CelLimits``, the part of
the CEL settings that ``benchhand.toml`` holds. Each ceiling is derived (ADR-0024, decision 7): 16 times the
default, or ``DEPTH_CEILING`` for the two depths. Each layer overrides the ones below it within that range
(ADR-0026).
The evaluation cost stays deferred under ``cel-evaluation-cost``, so it has no entry."""

from __future__ import annotations

from types import MappingProxyType

from benchhand_contracts.models.cel.settings_schema import CelLimits
from benchhand_contracts.models.config.limits_schema import LimitUnit

from benchhand_core.config.limits import LimitEntry

OWNER = "002"

LIMITS: tuple[LimitEntry, ...] = (
    LimitEntry("cel.max_source_bytes", OWNER, CelLimits, LimitUnit.bytes),
    LimitEntry("cel.max_artifact_bytes", OWNER, CelLimits, LimitUnit.bytes),
    LimitEntry("cel.max_json_depth", OWNER, CelLimits, LimitUnit.levels),
    LimitEntry("cel.max_expression_depth", OWNER, CelLimits, LimitUnit.levels),
    LimitEntry("cel.compile_timeout_seconds", OWNER, CelLimits, LimitUnit.seconds),
    LimitEntry("cel.max_output_bytes", OWNER, CelLimits, LimitUnit.bytes),
    LimitEntry("cel.max_error_bytes", OWNER, CelLimits, LimitUnit.bytes),
    LimitEntry("cel.max_authored_text_bytes", OWNER, CelLimits, LimitUnit.bytes),
)
"""The eight entries of research R20, in its order. The registry loads them; this module registers nothing."""

ENTRIES = MappingProxyType({entry.name: entry for entry in LIMITS})
"""Each entry by its name."""
