# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""A test helper that binds a placeholder body to every entry the shipped tool registry names.

``ToolRegistry.load`` refuses an entry with no body (spec 011, FR-070), so a registry view test that checks one
tool still has to bind the rest. The names come from the registry file, not from a list in a test.
"""

from __future__ import annotations

import json
from importlib.resources import files

from benchhand_core.middleware import CallState, Envelope, ToolBody


def _placeholder(call: CallState) -> Envelope:
    raise AssertionError("no tool body runs in a registry view test")


def shipped_bodies() -> dict[str, ToolBody]:
    """A placeholder body for each tool the shipped registry.json names."""
    registry = json.loads((files("benchhand_contracts") / "tools" / "registry.json").read_text())
    return dict.fromkeys((entry["descriptor"]["name"] for entry in registry["tools"]), _placeholder)
