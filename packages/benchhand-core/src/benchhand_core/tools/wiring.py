# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The body factory of each built tool, by tool name, which ``build_chain`` binds to a run's inputs (spec 011,
FR-060). Each tool's owner adds its entry."""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType

from benchhand_core.middleware.build import BodyFactory

BODIES: Mapping[str, BodyFactory] = MappingProxyType({})
"""The body factory of each built tool, by tool name."""
