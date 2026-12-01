# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The string and bytes literals of a CEL expression, found by their quotes without parsing it (spec 001,
FR-064).

An excerpt, and a message the engine takes from the CEL checker, shows each literal with its content elided and
its quotes kept, so a sensitive literal in an expression never reaches a finding. The scan follows CEL's literal
syntax: an optional `r`, `b` or combined prefix, one or three quotes of either kind, and backslash escapes outside
a raw literal. An unterminated one-quote literal ends at the end of its line, and any other at the end of the text.
"""

from __future__ import annotations

from dataclasses import dataclass

_PREFIXES = frozenset({"r", "R", "b", "B", "rb", "rB", "Rb", "RB", "br", "bR", "Br", "BR"})
MASK = "*"


@dataclass(frozen=True)
class Literal:
    """One literal: the span of its content, as offsets into the expression."""

    content_start: int
    content_end: int


def _raw(text: str, quote_at: int) -> bool:
    start = quote_at
    while start > 0 and text[start - 1].isalpha():
        start -= 1
    prefix = text[start:quote_at]
    standalone = start == 0 or not (text[start - 1].isalnum() or text[start - 1] == "_")
    return standalone and prefix in _PREFIXES and "r" in prefix.lower()


def _literal(text: str, quote_at: int) -> tuple[Literal, int]:
    char = text[quote_at]
    quote = char * 3 if text.startswith(char * 3, quote_at) else char
    raw = _raw(text, quote_at)
    start = at = quote_at + len(quote)
    while at < len(text):
        if text.startswith(quote, at):
            return Literal(start, at), at + len(quote)
        if len(quote) == 1 and text[at] == "\n":
            return Literal(start, at), at
        at += 2 if text[at] == "\\" and not raw else 1
    return Literal(start, len(text)), len(text)


def literals(text: str) -> list[Literal]:
    """Every string and bytes literal of `text`, in order. A `//` comment holds none."""
    found: list[Literal] = []
    at = 0
    while at < len(text):
        if text.startswith("//", at):
            newline = text.find("\n", at)
            at = len(text) if newline < 0 else newline
        elif text[at] in "\"'":
            literal, at = _literal(text, at)
            found.append(literal)
        else:
            at += 1
    return found


def literal_offsets(text: str) -> frozenset[int]:
    """The offsets of `text` that are the content of a literal."""
    return frozenset(
        offset
        for literal in literals(text)
        for offset in range(literal.content_start, literal.content_end)
        if text[offset] != "\n"
    )


def _common_prefix(one: str, other: str) -> int:
    size = 0
    while size < min(len(one), len(other)) and one[size] == other[size]:
        size += 1
    return size


def _mask_line(shown: list[str], text: str, content: str) -> None:
    # Every full occurrence of the line, wherever it is, and every run after a quote that starts like it.
    at = text.find(content)
    while at >= 0:
        shown[at : at + len(content)] = MASK * len(content)
        at = text.find(content, at + 1)
    for start in (at + 1 for at, char in enumerate(text) if char in "\"'"):
        size = _common_prefix(text[start:], content)
        shown[start : start + size] = MASK * size


def mask_message(message: str, expression: str) -> str:
    """The first line of a checker's `message` about `expression`, with each literal's content elided wherever the
    message quotes it, in full or cut short. Each line of a literal over several lines counts on its own: its full
    text anywhere, and every run after an opening quote that starts like it, either quote."""
    text = message.split("\n", 1)[0]
    shown = list(text)
    for literal in literals(expression):
        content = expression[literal.content_start : literal.content_end]
        for line in content.split("\n"):
            for part in {line, line.strip()} - {""}:
                _mask_line(shown, text, part)
    return "".join(shown)
