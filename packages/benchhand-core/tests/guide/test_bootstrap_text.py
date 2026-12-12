# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The MCP server instructions text: the FR-029 message, inside the 512 characters a host reads (SC-008)."""

from __future__ import annotations

from importlib.resources import files

# FR-029, word for word.
MESSAGE = (
    "This project uses benchhand. Call `flow.guide` before starting and whenever unsure; "
    "follow its next action; ask the user at gates as instructed."
)
HOST_READS = 512


def _instructions() -> str:
    return (files("benchhand_core") / "guide" / "bootstrap" / "instructions.md").read_text(encoding="utf-8")


def test_instructions_hold_the_message_in_512() -> None:
    assert MESSAGE in _instructions()[:HOST_READS]


def test_instructions_are_the_message() -> None:
    assert _instructions().strip() == MESSAGE
