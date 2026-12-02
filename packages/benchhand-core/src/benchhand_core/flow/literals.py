# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The string and bytes literals of a CEL expression, found by their quotes without parsing it (spec 001,
FR-064).

An excerpt shows each literal with its content elided and its quotes kept, so a sensitive literal in an expression
never reaches a finding. The scan follows CEL's lexical syntax for literals: an optional `r`, `b` or combined
prefix, one or three quotes of either kind, and the escapes CEL defines outside a raw literal.

The scan fails closed. When it can't be sure where a literal starts or ends, it says so (`Scan.certain`), and the
loader then shows no excerpt. It is unsure at an unknown prefix, a bad escape, a literal that doesn't end, a
one-quote literal that crosses a line, and at a backslash, a backtick or a character outside ASCII outside a
literal, since no CEL token holds one there. A checker's text about an expression is shown only when the
expression holds no literal and the scan is sure of that (`Scan.plain`): a checker can quote any fragment of a
literal, unquoted, as cel-expr-python's escape errors do.
"""

from __future__ import annotations

from dataclasses import dataclass

_PREFIXES = frozenset({"", "r", "R", "b", "B", "rb", "rB", "Rb", "RB", "br", "bR", "Br", "BR"})
_SIMPLE_ESCAPES = frozenset("abfnrtv\"'\\?`")
_HEX_ESCAPES = {"x": 2, "X": 2, "u": 4, "U": 8}
_HEX = frozenset("0123456789abcdefABCDEF")
_OCTAL = frozenset("01234567")
_LINE_ENDS = "\r\n"
MASK = "*"


@dataclass(frozen=True)
class Literal:
    """One literal: the span of its content, as offsets into the expression."""

    content_start: int
    content_end: int


@dataclass(frozen=True)
class Scan:
    """The literals of an expression, as far as the scan is sure of them."""

    literals: tuple[Literal, ...]
    certain: bool
    """Whether the scan is sure where every literal of the expression starts and ends."""
    masked: frozenset[int]
    """The offsets of the expression that are the content of a literal, line ends aside."""

    @property
    def plain(self) -> bool:
        """Whether the expression surely holds no literal, so a checker's text about it can quote none."""
        return self.certain and not self.literals


def _word(char: str) -> bool:
    return char.isalnum() or char == "_" or not char.isascii()


def _prefix(text: str, quote_at: int) -> str | None:
    """The prefix of the literal whose quote is at `quote_at`, or None when the word before the quote is no
    prefix CEL knows."""
    start = quote_at
    while start > 0 and _word(text[start - 1]):
        start -= 1
    prefix = text[start:quote_at]
    return prefix if prefix in _PREFIXES else None


def _escape(text: str, at: int, is_bytes: bool) -> int | None:
    """The length of the escape whose backslash is at `at`, or None when CEL defines no such escape."""
    char = text[at + 1 : at + 2]
    if char and char in _SIMPLE_ESCAPES:
        return 2
    if char in _HEX_ESCAPES and not (is_bytes and char in "uU"):
        size = _HEX_ESCAPES[char]
        digits = text[at + 2 : at + 2 + size]
        return 2 + size if len(digits) == size and set(digits) <= _HEX else None
    octal = text[at + 1 : at + 4]
    if len(octal) == 3 and octal[0] in "0123" and set(octal) <= _OCTAL:
        return 4
    return None


def _literal(text: str, quote_at: int, prefix: str) -> tuple[Literal, int] | None:
    """The literal whose quote is at `quote_at` and the offset after it, or None when it has a bad escape, crosses
    a line with one quote, or doesn't end."""
    char = text[quote_at]
    quote = char * 3 if text.startswith(char * 3, quote_at) else char
    raw, is_bytes = "r" in prefix.lower(), "b" in prefix.lower()
    start = at = quote_at + len(quote)
    while at < len(text):
        if text.startswith(quote, at):
            return Literal(start, at), at + len(quote)
        if len(quote) == 1 and text[at] in _LINE_ENDS:
            return None
        size = _escape(text, at, is_bytes) if text[at] == "\\" and not raw else 1
        if size is None:
            return None
        at += size
    return None


def _offsets(text: str, found: list[Literal]) -> frozenset[int]:
    return frozenset(
        offset
        for literal in found
        for offset in range(literal.content_start, literal.content_end)
        if text[offset] not in _LINE_ENDS
    )


def _unsure(char: str) -> bool:
    """Whether `char`, outside a literal and a comment, is one no CEL token holds there."""
    return char in "\\`" or not char.isascii()


def scan(text: str) -> Scan:
    """Every string and bytes literal of `text`, in order, and whether the scan is sure of their bounds. A `//`
    comment holds none. The scan stops at the first place it is unsure of."""
    found: list[Literal] = []
    at = 0
    while at < len(text):
        if text.startswith("//", at):
            newline = text.find("\n", at)
            at = len(text) if newline < 0 else newline
            continue
        if _unsure(text[at]):
            return Scan(tuple(found), False, _offsets(text, found))
        if text[at] not in "\"'":
            at += 1
            continue
        prefix = _prefix(text, at)
        literal = None if prefix is None else _literal(text, at, prefix)
        if literal is None:
            return Scan(tuple(found), False, _offsets(text, found))
        found.append(literal[0])
        at = literal[1]
    return Scan(tuple(found), True, _offsets(text, found))
