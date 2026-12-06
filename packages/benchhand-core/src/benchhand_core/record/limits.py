# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The record rules' limits, declared for the limit registry (ADR-0024): spec 006's assembly bounds (FR-055;
research R21), fields of the ``assembly`` table in ``benchhand.toml``, and spec 007's record and evidence bounds
(FR-040, FR-041; research R16), fields of the ``record`` and ``evidence`` tables.

Each entry's default and minimum come from its generated field in ``config/benchhand``. Each ceiling is derived
(ADR-0024, decision 7): 16 times the default, or ``DEPTH_CEILING`` for a nesting depth. A project's file may lower
each one, and may raise only ``record.quote_max_chars`` (ADR-0024, decision 5)."""

from __future__ import annotations

from types import MappingProxyType

from benchhand_contracts.models.config.benchhand_schema import (
    AssemblySettings,
    EvidenceSettings,
    RecordSettings,
)
from benchhand_contracts.models.config.limits_schema import LimitUnit

from benchhand_core.config.limits import LimitEntry

ASSEMBLY_OWNER = "006"
RECORD_OWNER = "007"

LIMITS: tuple[LimitEntry, ...] = (
    LimitEntry("assembly.max_occurrences", ASSEMBLY_OWNER, AssemblySettings, LimitUnit.entries),
    LimitEntry("assembly.max_subassemblies", ASSEMBLY_OWNER, AssemblySettings, LimitUnit.entries),
    LimitEntry("assembly.max_steps", ASSEMBLY_OWNER, AssemblySettings, LimitUnit.entries),
    LimitEntry("assembly.max_retained_by_ids", ASSEMBLY_OWNER, AssemblySettings, LimitUnit.entries),
    LimitEntry("assembly.max_depth", ASSEMBLY_OWNER, AssemblySettings, LimitUnit.levels),
    LimitEntry("record.max_matrix_bytes", RECORD_OWNER, RecordSettings, LimitUnit.bytes),
    LimitEntry("record.max_matrix_rows", RECORD_OWNER, RecordSettings, LimitUnit.entries),
    LimitEntry("record.max_bom_bytes", RECORD_OWNER, RecordSettings, LimitUnit.bytes),
    LimitEntry("record.max_bom_rows", RECORD_OWNER, RecordSettings, LimitUnit.entries),
    LimitEntry("record.max_document_bytes", RECORD_OWNER, RecordSettings, LimitUnit.bytes),
    LimitEntry("record.max_document_depth", RECORD_OWNER, RecordSettings, LimitUnit.levels),
    LimitEntry("evidence.yaml_aliases", RECORD_OWNER, EvidenceSettings, LimitUnit.entries),
    LimitEntry("record.max_part_folders", RECORD_OWNER, RecordSettings, LimitUnit.entries),
    LimitEntry("record.max_journal_entries", RECORD_OWNER, RecordSettings, LimitUnit.entries),
    LimitEntry("record.max_journal_bytes", RECORD_OWNER, RecordSettings, LimitUnit.bytes),
    LimitEntry(
        "record.quote_max_chars", RECORD_OWNER, RecordSettings, LimitUnit.chars, project_may_raise=True
    ),
)
"""Spec 006's five entries of its research R21, then the nine of spec 007's research R16 that its rules read, in
those tables' order. The registry loads them; this module registers nothing."""

ENTRIES = MappingProxyType({entry.name: entry for entry in LIMITS})
"""Each entry by its name."""
