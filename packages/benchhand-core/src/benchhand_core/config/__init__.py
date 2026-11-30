# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""``benchhand.toml``, the configuration file (spec 009, FR-061 to FR-063): ``load_config`` reads the user's and
the project's file, which ``ConfigPaths`` names, and returns their merge and a finding for each refused part."""

from __future__ import annotations

from .load import (
    BENCHHAND_CONFIG_SCHEMA_ID,
    SETTINGS_INVALID_VALUE,
    SETTINGS_PARSE_ERROR,
    SETTINGS_UNKNOWN_KEY,
    SETTINGS_UNREADABLE,
    ConfigPaths,
    LoadedConfig,
    load_config,
)

__all__ = [
    "BENCHHAND_CONFIG_SCHEMA_ID",
    "SETTINGS_INVALID_VALUE",
    "SETTINGS_PARSE_ERROR",
    "SETTINGS_UNKNOWN_KEY",
    "SETTINGS_UNREADABLE",
    "ConfigPaths",
    "LoadedConfig",
    "load_config",
]
