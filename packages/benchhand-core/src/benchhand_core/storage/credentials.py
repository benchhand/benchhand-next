# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The credential forms a storage finding or a storage log line may not carry, beyond a URL's userinfo, query and
fragment (spec 003, FR-065; CWE-532).

`find` returns the spans of `text` that hold a credential: a vendor's token in the format the vendor publishes
(its fixed prefix, a marker inside it, and its alphabet); and, positionally, what follows a secret label or an auth
scheme: the value of a `key=value` or `key: value` pair whose key names a secret or a vendor, an `Authorization`
header's value and a bearer token (RFC 9110, RFC 6750), a key attribute that names a secret beside the value it
holds (a NuGet source credential); a `curl -u` user and secret, the body of a PEM or PGP private key (RFC 7468,
RFC 4880) and a Kubernetes Secret's data. `storage.privacy.redacted` replaces each span on top of its URL rules.

The rows are this project's own, each written from the public format the comment above it names. Each row lists
the ids of gitleaks' default rule set (v8.30.1, the version `mise.toml` pins) whose credential form it removes,
so the coverage test can check the table against that list; `NOT_COVERED` names the one id no row covers, with
its reason. No row's text comes from gitleaks.

The one invariant for a labelled value (`_labelled`):

1. Recognition. A secret label is a key name that holds one of the table's secret words (`_LABEL_WORDS`), or a
   vendor's name as a whole token (a name boundary on both sides: no letter or digit, nor a lower-case letter
   before an upper-case one, joins it to more of the name), compared as `fold` writes it. A secret word glued
   into a longer word still names a secret (`APIKEY`, `dbpassword`), unless the whole word is one of the
   ordinary words in `_ORDINARY` (`monkey`, `keyboard`, `tokenizer`, `authority`, `secretary`). Then optional
   whitespace, a quote or bracket that closes the key, and a separator, each read as `fold` writes it, so a
   fullwidth or other compatibility `:` or `=` is one, as are `=>`, `:=` and the rest of `_OPERATORS`.
2. Drop. From the start of the value (after the separator and its whitespace) through the end of the logical
   line, and every following line indented deeper than the label's line (a YAML block scalar, a header's
   continuation line, a wrapped parameter list); a line that ends with a backslash goes on into the next.
   Quoting, escapes, comments and attribute order don't shorten it: the span is positional. It only grows: a
   value that opens a quote (one character or three) and leaves it open goes on through the block of the line that
   holds its close (`Scan.open_quote_end`), so a triple-quoted or multi-line flow string goes whole at any
   indentation. No floor on its length. A command-line option that names a secret (`--api-key <value>`) takes
   its value after blanks; a key's subscript (`api_keys[0]`) is part of its name.
3. Attribute pairs. A key attribute (`_KEY_ATTRIBUTES`: `key="ClearTextPassword"`, `name: DB_PASSWORD`) whose
   value names a secret drops its block from the first separator on: its own line, or the block of the line it
   continues, so a value attribute before it goes too.
4. `@`. A drop stops at an `@` only inside a URL's or an SCP-like remote's userinfo, the `@` that sets the host
   apart, as the URL rules show it; anywhere else `@` is text.
5. A text with no recognised label, scheme or token keeps its exact characters.

A token row's run takes every following character of its alphabet, so a longer token goes too, and its floor is
the format's documented length or less; a row asks for no entropy and no file name.

Why not a library: the maintained Python scanners, such as Yelp's `detect-secrets` (regular-expression plugins,
a keyword detector and entropy limits), find secrets in files to report them, not spans of a log line to remove.
Taking one would add a dependency whose rows are backtracking regular expressions, with no bound on their work,
and whose rule set doesn't map to the gitleaks ids the coverage test checks the table against. So the storage
layer keeps its own table, in the shape below.

Linear time: no row is a regular expression. Each row finds its fixed needles with `str.find`, then reads a run
of one character class by a lookup in a table built once per class and text, from one pass of a single-class
pattern, which can't backtrack. A drop's end is a lookup in the text's line table (`_Lines`), built in one pass
with a stack; a separator is read on at most `_SEPARATOR_CHARS` characters; the `@` and the `://` before an
offset, and the next separator after one, are lookups in tables built in one pass, as are the count of a quote
before an offset and its next one after. Every other step reads a
bounded number of characters, and the two searches ahead (a PEM footer, a vendor's name) reuse their last answer
while it still holds. So a row's work is linear in the text, whatever it holds: `Found.work` counts it, and the
tests bound it.

The text is the original line, before any URL rule or escape, so a span refers to the line's own offsets.
"""

from __future__ import annotations

import base64
import itertools
import re
import string
import unicodedata
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from typing import Protocol

__all__ = [
    "LINE_WORK_PER_CHAR",
    "NOT_COVERED",
    "RULES",
    "Found",
    "Match",
    "Rule",
    "Verdict",
    "find",
    "verdict",
    "views",
]

Span = tuple[int, int]


@dataclass(frozen=True, slots=True)
class CharClass:
    """A set of characters, and the pattern of a run of them. A negated class lists the characters it excludes,
    and only its pattern is used."""

    chars: frozenset[str]
    pattern: re.Pattern[str]


def _class(chars: str, *, negated: bool = False) -> CharClass:
    body = "".join(re.escape(char) for char in chars)
    return CharClass(frozenset(chars), re.compile(f"[{'^' if negated else ''}{body}]+"))


_ALNUM_CHARS = string.ascii_letters + string.digits
_WHITESPACE = " \t\n\r\f\v"
ALNUM = _class(_ALNUM_CHARS)
"""Base62: what most vendors write a token's random part in."""
UPPER_ALNUM = _class(string.ascii_uppercase + string.digits)
DIGITS = _class(string.digits)
HEX = _class(string.hexdigits)
HEX_COLON = _class(string.hexdigits + ":")
WORD = _class(_ALNUM_CHARS + "_-")
"""Base64url without padding, or a token whose parts `_` or `-` join."""
TOKEN = _class(_ALNUM_CHARS + "_-.")
TOKEN_EQ = _class(_ALNUM_CHARS + "_-.=")
B64 = _class(_ALNUM_CHARS + "+/=")
B64URL = _class(_ALNUM_CHARS + "_-+/=")
"""Either base64 alphabet, with padding."""
B64ALL = _class(_ALNUM_CHARS + "_-+/=.")
B64JWT = _class(_ALNUM_CHARS + "_-+/=\\")
JWT = _class(_ALNUM_CHARS + "_-/\\")
"""A JWT part: base64url, with the `\\/` a JSON string escapes `/` to."""
JWT_TAIL = _class(_ALNUM_CHARS + "_-/\\.=")
AZURE = _class(_ALNUM_CHARS + "_~.-")
WEBHOOK = _class(_ALNUM_CHARS + "_-@/")
KEY_NAME = CharClass(frozenset(), re.compile("[A-Za-z0-9_.\\-\\[ \t\u0080-\U0010ffff]+"))
"""The rest of a key after its needle, read in the folded text: `_ACCESS_KEY` in `AWS_SECRET_ACCESS_KEY`, the
words of a phrase, any letter beyond ASCII among them, or a subscript's `[` (`api_keys[0]`, whose `]` is a closer).
A compatibility `:` or `=` is folded to it first, so it ends the name."""
IDENTIFIER = CharClass(frozenset(), re.compile("[A-Za-z0-9_.\\-\u0080-\U0010ffff]+"))
"""A key attribute's value, read in the folded text: a name with no blank in it."""
LETTERS = _class(string.ascii_letters)
BLANK = _class(" \t")
SPACE = _class(_WHITESPACE)
NONSPACE = _class(_WHITESPACE, negated=True)
_CONTROLS = "".join(map(chr, range(0x20))) + "".join(map(chr, range(0x7F, 0xA0))) + "\u2028\u2029"
URL_WORD = _class(" " + _CONTROLS, negated=True)
"""A word as the URL rules split a line: a run with no space and no control character."""
HOST = _class(_ALNUM_CHARS + ".-")
"""An SCP-like remote's host."""
_BREAKS = frozenset("\n\r")
"""What ends a physical line."""
SEGMENT = _class("/?#" + _WHITESPACE, negated=True)
"""The rest of a URL path segment."""
PEM_LABEL = _class(_ALNUM_CHARS + " _-")
"""An RFC 7468 label: letters, digits, spaces and single hyphens, `_` among them for a vendor's own label."""
_DASH = _class("-")
_WORD_CHARS = frozenset(_ALNUM_CHARS + "_")
_CLOSERS = _class(_WHITESPACE + "\"'`])\\")
"""What may come between a key and its operator, any number of them: whitespace, its quote, the bracket or
parenthesis of `env["KEY"]` or `getenv("KEY")`, a backslash that goes on into the next line."""
_OPENERS = _class(_WHITESPACE + "=\\")
"""What may come between the operator and the value, any number of them: whitespace, the second `=` of a
comparison's `==`, a backslash that goes on into the next line."""
SCHEME = _class(_ALNUM_CHARS + "+.-")
_URL_SCHEMES = frozenset("http https ws wss ftp ftps sftp file ssh git svn s3".split())
"""The URL schemes whose `://` sets no value apart after a phrase that holds a secret word."""
_LONGEST_SCHEME = max(map(len, _URL_SCHEMES))
_NAME_TAIL = CharClass(frozenset(), re.compile("[A-Za-z0-9_.\\-\\[\\] \t\"'`)\\\\\u0080-\U0010ffff]+"))
"""A key's name tail: `KEY_NAME` together with the closers, so a subscript and its quotes (`api_keys["prod"]`,
`env["K"]`) are part of the name before its operator."""
_QUOTES = frozenset("\"'`")
_STRING_PREFIXES = frozenset("rbfu")
"""The letters a string literal may start with before its quote (Python's `r`, `b`, `f` and `u`), as `fold`
writes them."""
_OPERATORS = (":::=", "::=", "===", ":=", "?=", "+=", "==", "=>", "||", "=", ":", ">", ",")
"""What sets a key apart from its value, a longer one before any it starts with: shell, INI, TOML and HCL `=`;
YAML, JSON and an HTTP header's `:`; make's `:=`, `::=`, `:::=`, `?=` and `+=`; a comparison's `==` and `===`;
PHP's and Ruby's `=>`; a JavaScript default's `||`; an XML element's `>`; a call's or a tuple's `,`
(`setenv("KEY", value)`). Each is read as `_expanded` writes its characters."""
_SEPARATOR_CHARS = max(len(operator) for operator in _OPERATORS)
"""The most characters a separator is read on: one compatibility character may stand for all of one."""
_PAIR_SEPARATORS = frozenset(":=>")
"""Where an attribute pair's drop may start: after the first of these on its block's first line."""
_ORDINARY = frozenset(
    "monkey donkey turkey turnkey hockey jockey whiskey lackey malarkey capital capitol rapid therapist escapist"
    " sapient tapir okapi apiary inaccessible accessible accessory incredible accredited obsession possession"
    " global globe blob slob betsy nonlinear bilinear keyboard keynote keystone keystroke keyword tokenizer"
    " tokenize tokenized tokenizing tokenization authority authorities author authored authoring authentic"
    " secretary secretaries secretariat".split()
)
"""Ordinary words that hold a secret word inside them: a key named by one (with or without a plural `s`) names
no secret. Any other word that holds one still does, so `dbpassword`, `APIKEY` and `masterkey` are keys. A
vendor's name is matched as a whole token, so it needs no such list."""
_LONGEST_ORDINARY = max(len(word) for word in _ORDINARY) + 1
_KEY_ATTRIBUTES = ("key", "name", "variable", "field", "parameter", "setting")
"""Attributes that name the setting a sibling attribute holds, at the end of a word: NuGet's and .NET's `key`,
the `name` of a Kubernetes, ECS, HTML, Spring or Ant entry (`<param name=...>`, `<property name=...>`),
CloudFormation's `ParameterKey`, Elastic Beanstalk's `OptionName`."""

_LOOKALIKES = dict(
    zip(
        "\u0430\u0432\u0435\u043a\u043c\u043d\u043e\u0440\u0441\u0442\u0443\u0445\u0455\u0456\u0458\u04bb\u0501"
        "\u051b\u051d\u03b1\u03b2\u03b5\u03b6\u03b7\u03b9\u03ba\u03bd\u03bf\u03c1\u03c4\u03c5\u03c7\u0397\u039c"
        "\u039d\u03a5\u0131\u0251\u0261"
        "\u2236\ua789\u02d0\u02f8\u05c3\u0589\ua78a\u2e40\u30a0\u1400",
        "abekmhopctyxsijhdqwabezhikvoptuxhmnyiag::::::====",
        strict=True,
    )
)
"""Characters drawn as an ASCII one, and that one: Cyrillic small a, ve, ie, ka, em, en, o, er, es, te, u, ha,
dze, the Ukrainian i, je, shha, komi de, qa and we; Greek small alpha, beta, epsilon, zeta, eta, iota, kappa, nu,
omicron, rho, tau, upsilon and chi, and the capitals eta, mu, nu and upsilon, whose small letter is drawn
otherwise; Latin small dotless i, alpha and script g. A capital not listed folds to its small letter first. Then
the colons and equals signs with no compatibility form: the ratio, the modifier letter colon, the triangular
colon, the raised colon, Hebrew sof pasuq, the Armenian full stop, the modifier letter short equals sign, the
double hyphen, the katakana-hiragana double hyphen and Canadian syllabics hyphen."""


def _expanded(char: str) -> str:
    """What `char` reads as: ASCII lower-cased; a lookalike as its character; else its compatibility
    decomposition without accents, case-folded, which may be more than one character (`\u2a74` is `::=`)."""
    if char.isascii():
        return char.lower()
    if char in _LOOKALIKES:
        return _LOOKALIKES[char]
    parts = unicodedata.normalize("NFKD", char)
    base = "".join(part for part in parts if not unicodedata.combining(part)).casefold()
    return _LOOKALIKES.get(base, base) if len(base) == 1 else base


def _folded(char: str) -> str:
    """The one character `char` matches as: `_expanded`, when that is one character; its first, when it is a
    run of separator characters (so a name ends there); else `char` itself."""
    base = _expanded(char)
    if len(base) == 1 or (base and set(base) <= _SEPARATOR_TEXT):
        return base[:1]
    return char


_SEPARATOR_TEXT = frozenset("".join(_OPERATORS))


class _Fold(dict[int, str]):
    """`_folded` for each code point, worked out once, as `str.translate` takes it."""

    def __missing__(self, code: int) -> str:
        folded = self[code] = _folded(chr(code))
        return folded


_FOLD = _Fold()
_INVISIBLE = frozenset(("Cf", "Mn", "Me"))
"""The categories of a character a key name may hide behind: a format character (a zero-width space or joiner, a
soft hyphen, a direction mark) or a combining mark."""


def fold(text: str) -> str:
    """`text` with each character as `_folded` writes it: one for one, so an offset in it is one in `text`. A key
    name, a separator and the needles are compared in it."""
    return text.translate(_FOLD)


def _boundary(text: str, at: int) -> bool:
    """Whether a name boundary lies before `text[at]`: at either end, beside a character that is no letter or
    digit, between a letter and a digit, before an upper-case letter after a lower-case one, or before the last
    upper-case letter of a run that a lower-case one follows (`APIKey`)."""
    if at <= 0 or at >= len(text):
        return True
    before, after = text[at - 1], text[at]
    if not (before.isalnum() and after.isalnum()) or before.isdigit() != after.isdigit():
        return True
    if before.islower() and after.isupper():
        return True
    return before.isupper() and after.isupper() and text[at + 1 : at + 2].islower()


def _b64_lead(text: str, *, fold: bool = False) -> str:
    """The base64 characters `text` alone fixes at the start of any base64 text that starts with it: a vendor
    whose token is base64 of a fixed start shows it this way."""
    raw = text.encode()
    lead = base64.b64encode(raw).decode()[: len(raw) * 8 // 6]
    return lead.lower() if fold else lead


@dataclass(frozen=True, slots=True)
class _Lines:
    """A text's physical lines, which `\n` or `\r` ends, and the block each one heads."""

    of: list[int]
    """The line each offset lies on, the break that ends a line on it, and the text's end on the last."""
    starts: list[int]
    block: list[int]
    """Where the block a line heads ends: the end of its last line among it and the lines after it that are
    blank or indented deeper, and of the line after it when it ends with a backslash."""
    parent: list[int]
    """The nearest earlier non-blank line indented less, or -1."""


def _indent(text: str, start: int, end: int) -> int | None:
    """The width of a line's leading whitespace, a tab to the next multiple of 8; None for a blank line."""
    width = 0
    for at in range(start, end):
        char = text[at]
        if char == "\t":
            width += 8 - width % 8
        elif char.isspace():
            width += 1
        else:
            return width
    return None


def _blocks(ends: list[int], indents: list[int | None]) -> list[int]:
    """For each line, where its block ends, read from the last line to the first with a stack of the lines no
    deeper than the ones after them, so each line is pushed and popped once."""
    block = ends[:]
    previous, last = [-1] * len(ends), -1
    for index, width in enumerate(indents):
        previous[index] = last
        last = index if width is not None else last
    stack: list[int] = []
    for index in reversed(range(len(ends))):
        width = indents[index]
        if width is None:
            continue
        while stack and (indents[stack[-1]] or 0) > width:
            stack.pop()
        block[index] = ends[previous[stack[-1]]] if stack else ends[last]
        stack.append(index)
    return block


def _parents(indents: list[int | None]) -> list[int]:
    parent = [-1] * len(indents)
    stack: list[int] = []
    for index, width in enumerate(indents):
        if width is None:
            continue
        while stack and (indents[stack[-1]] or 0) >= width:
            stack.pop()
        parent[index] = stack[-1] if stack else -1
        stack.append(index)
    return parent


def _lines(text: str) -> _Lines:
    starts, ends = [0], []
    for at, char in enumerate(text):
        if char in _BREAKS:
            ends.append(at)
            starts.append(at + 1)
    ends.append(len(text))
    of = [0] * (len(text) + 1)
    for index, (start, end) in enumerate(zip(starts, ends, strict=True)):
        of[start : end + 1] = [index] * (end + 1 - start)
    indents = [_indent(text, start, end) for start, end in zip(starts, ends, strict=True)]
    block = _blocks(ends, indents)
    for index in reversed(range(len(ends) - 1)):
        if ends[index] > starts[index] and text[ends[index] - 1] == "\\":
            block[index] = max(block[index], block[index + 1])  # a backslash goes on into the next line
    return _Lines(of, starts, block, _parents(indents))


def _quote_marks(text: str, quote: str) -> list[int]:
    """Where `quote` stands in `text`, in one pass: three quote characters in a row, read left to right without
    overlap; or one quote character, but one after an odd run of backslashes, which escape it."""
    if len(quote) > 1:
        return [found.start() for found in re.finditer(re.escape(quote), text)]
    marks, slashes = [], 0
    for at, char in enumerate(text):
        if char == quote and slashes % 2 == 0:
            marks.append(at)
        slashes = slashes + 1 if char == "\\" else 0
    return marks


def _previous(size: int, marks: Iterable[int]) -> list[int]:
    """For each offset up to `size`, the last of `marks` (in order) at or before it, or -1."""
    table, last, at = [-1] * (size + 1), -1, 0
    for mark in marks:
        table[at:mark] = [last] * (mark - at)
        last, at = mark, mark
    table[at:] = [last] * (size + 1 - at)
    return table


class Scan:
    """One text, its ASCII-folded copy, the run and line tables built for it so far, and the work done on it."""

    def __init__(self, text: str) -> None:
        self.text = text
        self.folded = fold(text)
        self.work = 0
        self._ends: dict[tuple[CharClass, bool], list[int]] = {}
        self._starts: dict[tuple[CharClass, bool], list[int]] = {}
        self._next: dict[tuple[str, bool], Span] = {}
        self._lines: _Lines | None = None
        self._marks: dict[str, list[int]] = {}
        self._scp: dict[int, bool] = {}
        self._named: dict[Span, bool] = {}
        self._counts: dict[str, tuple[list[int], list[int]]] = {}

    def occurrences(self, needle: str, fold: bool) -> Iterator[int]:
        """Each offset `needle` starts at, in order; in the folded text when `fold`."""
        hay = self.folded if fold else self.text
        start = 0
        while (found := hay.find(needle, start)) >= 0:
            self.work += found - start + len(needle)
            yield found
            start = found + 1
        self.work += len(hay) - start

    def next(self, needle: str, start: int, fold: bool) -> int:
        """Where `needle` next starts at or after `start`, or -1. Asked again from a later `start`, it reuses its last
        answer while that still holds, so a row that asks in order reads the text once."""
        last = self._next.get((needle, fold))
        if last is not None and last[0] <= start and (last[1] < 0 or last[1] >= start):
            return last[1]
        hay = self.folded if fold else self.text
        found = hay.find(needle, start)
        self.work += (len(hay) if found < 0 else found + len(needle)) - start
        self._next[(needle, fold)] = (start, found)
        return found

    def _tables(self, cls: CharClass, folded: bool) -> tuple[list[int], list[int]]:
        key = (cls, folded)
        ends = self._ends.get(key)
        if ends is None:
            size = len(self.text)
            ends, starts = list(range(size + 1)), list(range(size + 1))
            for run in cls.pattern.finditer(self.folded if folded else self.text):
                begin, end = run.span()
                ends[begin:end] = [end] * (end - begin)
                starts[begin + 1 : end + 1] = [begin] * (end - begin)
            self.work += 2 * size
            self._ends[key], self._starts[key] = ends, starts
        return ends, self._starts[key]

    def run_end(self, cls: CharClass, at: int, folded: bool = False) -> int:
        """The end of the run of `cls` that starts at `at`, in the folded text when `folded`; `at` when none does."""
        self.work += 1
        return self._tables(cls, folded)[0][at]

    def run_start(self, cls: CharClass, end: int, folded: bool = False) -> int:
        """The start of the run of `cls` that holds the character before `end`; `end` when none does."""
        self.work += 1
        return self._tables(cls, folded)[1][end]

    def runs(self, cls: CharClass) -> Iterator[Span]:
        """Each maximal run of `cls`."""
        self.work += len(self.text)
        for run in cls.pattern.finditer(self.text):
            yield run.span()

    def skip(self, at: int, chars: frozenset[str], limit: int) -> int:
        """`at`, moved past at most `limit` characters of `chars`, as the folded text writes them."""
        end = min(len(self.text), at + limit)
        while at < end and self.folded[at] in chars:
            at += 1
        self.work += limit
        return at

    def word_before(self, at: int) -> bool:
        return at > 0 and self.text[at - 1] in _WORD_CHARS

    def whole(self, start: int, end: int) -> bool:
        """Whether `start:end` is a whole token: a name boundary before it and after it."""
        self.work += 4
        return _boundary(self.text, start) and _boundary(self.text, end)

    def gap(self, at: int, cls: CharClass) -> int:
        """`at`, moved past the run of `cls` there, as the folded text writes it, so a compatibility space or quote
        counts."""
        return self.run_end(cls, at, folded=True)

    @property
    def lines(self) -> _Lines:
        if self._lines is None:
            self._lines = _lines(self.text)
            self.work += 3 * len(self.text) + 4 * len(self._lines.starts)
        return self._lines

    def block_end(self, *offsets: int) -> int:
        """The furthest end of the blocks the lines that hold `offsets` head."""
        lines = self.lines
        self.work += len(offsets)
        return max(lines.block[lines.of[offset]] for offset in offsets)

    def _mark(self, name: str) -> list[int]:
        """A table built in one pass: for `@` and `://`, the last start at or before each offset; for `sep`, the
        first of `_PAIR_SEPARATORS` at or after each offset, or the text's end."""
        table = self._marks.get(name)
        if table is None:
            size = len(self.text)
            if name == "sep":
                table, first = [size] * (size + 1), size
                for at in reversed(range(size)):
                    first = at if self.folded[at] in _PAIR_SEPARATORS else first
                    table[at] = first
            else:
                table = _previous(size, (found.start() for found in re.finditer(re.escape(name), self.text)))
            self.work += size
            self._marks[name] = table
        return table

    def userinfo_stop(self, label: int, value: int) -> int | None:
        """Where the drop of a value at `value`, whose label is at `label`, stops at an `@`: when the label, the
        value and a later `@` lie in one word of a URL (after its `://`) or of an SCP-like remote (`@host:path`),
        at the last `@` of that word, which sets the host apart. None anywhere else, where `@` is text."""
        self.work += 4
        word_end = self.run_end(URL_WORD, label)
        last_at = self._mark("@")[word_end - 1] if word_end > value else -1
        if last_at < value:
            return None
        word_start = self.run_start(URL_WORD, label + 1)
        if self._mark("://")[label] >= word_start or self._scp_host(last_at):
            return last_at
        return None

    def _scp_host(self, at: int) -> bool:
        """Whether an SCP-like remote's host follows the `@` at `at`: a name with a dot in it, then `:`."""
        found = self._scp.get(at)
        if found is None:
            end = self.run_end(HOST, at + 1)
            found = self.text.startswith(":", end) and "." in self.text[at + 1 : end]
            self.work += end - at
            self._scp[at] = found
        return found

    def pair_start(self, named: int) -> Span:
        """The drop of a key attribute at `named` that names a secret: from the first of `_PAIR_SEPARATORS` on the
        line its own line continues (the nearest earlier line indented less), or on the text's first line when it
        continues none, through the end of that line's block, or of the text."""
        lines = self.lines
        parent = lines.parent[lines.of[named]]
        start = lines.starts[parent] if parent >= 0 else 0
        end = lines.block[parent] if parent >= 0 else len(self.text)
        self.work += 3
        return self.run_end(BLANK, min(self._mark("sep")[start] + 1, len(self.text)), folded=True), end

    def names_secret(self, start: int, end: int) -> bool:
        """Whether the name at `start:end` names a secret: it holds a secret word outside an ordinary word, or a
        vendor's name as a whole token. Worked out once per name."""
        found = self._named.get((start, end))
        if found is None:
            found = _names_secret(self, start, end)
            self._named[(start, end)] = found
        return found

    def _quote_tables(self, quote: str) -> tuple[list[int], list[int]]:
        """For `quote` (one quote character, or three of one), as the folded text writes it (`_quote_marks`),
        built in one pass each: how many the text holds before each offset, and the first at or after each offset
        (the text's length when none is)."""
        tables = self._counts.get(quote)
        if tables is None:
            size = len(self.text)
            marks = _quote_marks(self.folded, quote)
            count, after, first = [0] * (size + 1), [size] * (size + 1), size
            for mark in marks:
                count[mark + 1] += 1
            for at in range(size):
                count[at + 1] += count[at]
            for at in reversed(range(size)):
                first = at if count[at + 1] > count[at] else first
                after[at] = first
            self.work += 3 * size
            tables = self._counts[quote] = (count, after)
        return tables

    def open_quote_end(self, value: int, end: int) -> int:
        """Where a drop from `value` to `end` ends when the value opens a quote (after up to two string-prefix
        letters, `r'''`, `b"`) that `value:end` leaves open, an odd count of that quote: through the block of the
        line that holds the next one, or the text's end, so a triple-quoted or multi-line flow string goes whole,
        however its lines are indented. `end` otherwise."""
        self.work += 4
        at = value
        while at - value < 2 and at < end and self.folded[at] in _STRING_PREFIXES:
            at += 1
        quote = self.folded[at : at + 1]
        if quote not in _QUOTES:
            return end
        quote = quote * 3 if self.folded.startswith(quote * 3, at) else quote
        count, after = self._quote_tables(quote)
        if (count[end] - count[at]) % 2 == 0:
            return end
        close = after[end]
        return len(self.text) if close >= len(self.text) else self.block_end(close)


class Rule(Protocol):
    """One row: the gitleaks ids it covers, the fixed strings it looks for, and the spans it finds."""

    @property
    def ids(self) -> tuple[str, ...]: ...

    @property
    def needles(self) -> tuple[str, ...]: ...

    def spans(self, scan: Scan) -> Iterator[Span]: ...


@dataclass(frozen=True, slots=True)
class Run:
    """A run of at least `least` characters of `cls`, as long as the text holds them."""

    cls: CharClass
    least: int


Part = str | Run
"""A literal, or a run."""


@dataclass(frozen=True, slots=True)
class Token:
    """A token that starts with one of `needles`, then `parts` in order, then any run of `tail`. `bounded`: the
    needle starts a word. `keep`: the parts before this index are shown, and the span starts at it; by default the
    whole token goes. `fold`: the needles and literals match in any case (they are written lower-case)."""

    ids: tuple[str, ...]
    needles: tuple[str, ...]
    parts: tuple[Part, ...]
    fold: bool = False
    bounded: bool = False
    tail: CharClass | None = None
    keep: int | None = None

    def spans(self, scan: Scan) -> Iterator[Span]:
        for needle in self.needles:
            for at in scan.occurrences(needle, self.fold):
                if self.bounded and scan.word_before(at):
                    continue
                found = self._matched(scan, at, at + len(needle))
                if found is not None:
                    yield found

    def _matched(self, scan: Scan, start: int, at: int) -> Span | None:
        hay = scan.folded if self.fold else scan.text
        for index, part in enumerate(self.parts):
            if index == self.keep:
                start = at
            if isinstance(part, str):
                if not hay.startswith(part, at):
                    return None
                at += len(part)
                continue
            end = scan.run_end(part.cls, at)
            if end - at < part.least:
                return None
            at = end
        if self.tail is not None:
            at = scan.run_end(self.tail, at)
        return start, at


@dataclass(frozen=True, slots=True)
class Around:
    """A token held together by one of `needles` inside it: a run of `left` before the needle, and of `right`
    after it when given."""

    ids: tuple[str, ...]
    needles: tuple[str, ...]
    left: Run
    right: Run | None = None
    fold: bool = False

    def spans(self, scan: Scan) -> Iterator[Span]:
        for needle in self.needles:
            for at in scan.occurrences(needle, self.fold):
                start = scan.run_start(self.left.cls, at)
                end = at + len(needle)
                if self.right is not None:
                    end, after = scan.run_end(self.right.cls, end), end
                    if end - after < self.right.least:
                        continue
                if at - start >= self.left.least:
                    yield start, end


def _separator(scan: Scan, at: int) -> tuple[str, int] | None:
    """The operator at `at` and where it ends, each character read as `_expanded` writes it, so a fullwidth,
    small or other compatibility form (`\uff1a`, `\ufe66`, `\u2a74`) is the operator it stands for; None when
    there is none. Read on at most `_SEPARATOR_CHARS` characters."""
    expanded, ends = "", {}
    for index in range(at, min(at + _SEPARATOR_CHARS, len(scan.text))):
        expanded += _expanded(scan.text[index])
        ends[len(expanded)] = index + 1
    scan.work += _SEPARATOR_CHARS
    operator = next((op for op in _OPERATORS if expanded.startswith(op) and len(op) in ends), None)
    return None if operator is None else (operator, ends[len(operator)])


def _assigned(scan: Scan, start: int, end: int) -> int | None:
    """Where the value starts, when the key whose needle is at `start:end` goes on as a name (`KEY_NAME`, in the
    folded text), then whitespace and closers, a separator, and whitespace and openers: so a value on the next
    line, after a separator that ends its own, starts there. None otherwise, or when the name has a blank in it
    and its last word is a URL scheme before `://`: a phrase, then a URL, not a value."""
    name_end = scan.run_end(_NAME_TAIL, end, folded=True)
    at = scan.gap(name_end, _CLOSERS)
    found = _separator(scan, at)
    if found is None:
        return None
    operator, after = found
    if operator == ":" and scan.text.startswith("//", after) and _phrase_url(scan, end, at):
        return None
    return scan.gap(after, _OPENERS)


def _phrase_url(scan: Scan, end: int, colon: int) -> bool:
    """Whether the name from `end` to the `:` at `colon` has a blank in it and ends with a URL scheme."""
    scheme = scan.run_start(SCHEME, colon, folded=True)
    if colon - scheme > _LONGEST_SCHEME:
        return False  # no URL scheme is that long; no slice is copied, so a long run costs one lookup
    return scan.run_end(IDENTIFIER, end, folded=True) < colon and scan.folded[scheme:colon] in _URL_SCHEMES


def _dropped(scan: Scan, label: int, value: int) -> Span | None:
    """The drop of a value at `value` whose label is at `label`: through the end of the logical line it starts
    on and of the label's, and every line after either indented deeper (`Scan.block_end`); or, inside a URL's or
    an SCP-like remote's userinfo, to the `@` before its host. None when nothing is left to drop."""
    if value >= len(scan.text):
        return None
    stop = scan.userinfo_stop(label, value)
    end = scan.open_quote_end(value, scan.block_end(label, value)) if stop is None else stop
    return (value, end) if end > value else None


def _labelled(scan: Scan, start: int, end: int) -> Span | None:
    """The drop after the label whose needle is at `start:end`, when a separator follows it."""
    value = _assigned(scan, start, end)
    return None if value is None else _dropped(scan, start, value)


def _ordinary(scan: Scan, start: int, end: int) -> bool:
    """Whether the needle at `start:end` lies inside one of the `_ORDINARY` words, compared on the whole name
    segment `_boundary` cuts around it (whole-label matching): so `hockeyPuck` is `hockey` then `Puck`."""
    text, first, last = scan.text, start, end
    while first > 0 and start - first <= _LONGEST_ORDINARY and not _boundary(text, first):
        first -= 1
    while last < len(text) and last - end <= _LONGEST_ORDINARY and not _boundary(text, last):
        last += 1
    scan.work += 4 * (last - first) + 2
    if last - first > _LONGEST_ORDINARY:
        return False
    word = scan.folded[first:last]
    return word in _ORDINARY or word.removesuffix("s") in _ORDINARY


def _secret_word(scan: Scan, start: int, end: int) -> bool:
    """Whether `start:end` holds one of `_LABEL_WORDS` outside an `_ORDINARY` word."""
    for word in _LABEL_WORDS:
        at = scan.folded.find(word, start, end)
        scan.work += end - start
        while at >= 0:
            if not _ordinary(scan, at, at + len(word)):
                return True
            at = scan.folded.find(word, at + 1, end)
    return False


def _names_secret(scan: Scan, start: int, end: int) -> bool:
    """`Scan.names_secret`: a secret word, or a vendor's name made of up to three tokens in a row, the tokens cut
    at every name boundary or only where no letter or digit is, so a name in any case is found."""
    if _secret_word(scan, start, end):
        return True
    scan.work += 8 * (end - start)
    for cut in (_boundary, _non_alnum_boundary):
        cuts = [at for at in range(start, end + 1) if cut(scan.text, at)]
        parts = [
            scan.folded[left:right] for left, right in itertools.pairwise(cuts) if scan.text[left].isalnum()
        ]
        if any(
            "".join(parts[at : at + size]) in _VENDOR_NAMES for size in (1, 2, 3) for at in range(len(parts))
        ):
            return True
    return False


def _non_alnum_boundary(text: str, at: int) -> bool:
    return at <= 0 or at >= len(text) or not (text[at - 1].isalnum() and text[at].isalnum())


@dataclass(frozen=True, slots=True)
class Assign:
    """The drop after a key that holds one of `needles` (in any case): inside any word but an `_ORDINARY` one, or,
    when `whole`, as a whole token."""

    ids: tuple[str, ...]
    needles: tuple[str, ...]
    whole: bool = False

    def spans(self, scan: Scan) -> Iterator[Span]:
        for needle in self.needles:
            for at in scan.occurrences(needle, True):
                end = at + len(needle)
                if not (scan.whole(at, end) if self.whole else not _ordinary(scan, at, end)):
                    continue
                if (dropped := _labelled(scan, at, end)) is not None:
                    yield dropped


@dataclass(frozen=True, slots=True)
class Authorization:
    """An `Authorization` or `Proxy-Authorization` header's value (RFC 9110), its scheme and a Digest parameter
    list included (RFC 7616); or, when `standalone`, the credential after an RFC 6750 `Bearer` and its blanks or a
    separator, wherever it is written: each dropped as a labelled value is."""

    ids: tuple[str, ...]
    needles: tuple[str, ...] = ("authorization",)
    standalone: bool = False

    def spans(self, scan: Scan) -> Iterator[Span]:
        for needle in self.needles:
            for at in scan.occurrences(needle, True):
                end = at + len(needle)
                dropped = _labelled(scan, at, end) if not self.standalone else self._scheme(scan, at, end)
                if dropped is not None:
                    yield dropped

    @staticmethod
    def _scheme(scan: Scan, at: int, end: int) -> Span | None:
        """The drop after a standalone scheme word at `at:end`, when blanks or a separator follow it."""
        if scan.word_before(at):
            return None
        value = scan.run_end(BLANK, end, folded=True)
        found = _separator(scan, value)
        if found is not None:
            value = scan.gap(found[1], _OPENERS)
        elif value == end or scan.text[value : value + 1] in _BREAKS:
            return None
        return _dropped(scan, at, value)


@dataclass(frozen=True, slots=True)
class AttributePair:
    """A key attribute (one of `needles`, ending a word) whose value names a secret, beside the attribute that
    holds it, in either order: NuGet's `<add key="ClearTextPassword" value="..." />` or `<add value="..."
    key="Password" />`, a Kubernetes or ECS `name: DB_PASSWORD` before or after its `value`. Its whole block goes,
    from the first separator on (`Scan.pair_start`)."""

    ids: tuple[str, ...]
    needles: tuple[str, ...] = _KEY_ATTRIBUTES

    def spans(self, scan: Scan) -> Iterator[Span]:
        for needle in self.needles:
            for at in scan.occurrences(needle, True):
                end = at + len(needle)
                if not _boundary(scan.text, end) or (value := _assigned(scan, at, end)) is None:
                    continue
                name = scan.skip(value, _QUOTES, 1)
                name_end = scan.run_end(KEY_NAME, name, folded=True)
                if name_end > name and scan.names_secret(name, name_end):
                    start, stop = scan.pair_start(at)
                    if stop > start:
                        yield start, stop


@dataclass(frozen=True, slots=True)
class PrivateKey:
    """A private key's body: after its `-----BEGIN <label>-----` line, whose label holds `PRIVATE KEY` (RFC 7468's
    `PRIVATE KEY`, `RSA PRIVATE KEY`, `ENCRYPTED PRIVATE KEY`, ...; RFC 4880's `PGP PRIVATE KEY BLOCK`), up to
    its `-----END`, or to the end of the text when it has none. A header cut short of its closing dashes still
    counts. The label is found by a search ahead that reuses its last answer, so reading the labels is linear."""

    ids: tuple[str, ...]
    needles: tuple[str, ...] = ("-----begin", "private key", "-----end")

    def spans(self, scan: Scan) -> Iterator[Span]:
        begin, label, footer = self.needles
        for at in scan.occurrences(begin, True):
            start = at + len(begin)
            found = scan.next(label, start, True)
            if found < 0 or found + len(label) > scan.run_end(PEM_LABEL, start):
                continue  # no label, or one that names no private key
            rest = found + len(label)
            if scan.folded.startswith(" block", rest):
                rest += len(" block")
            body = scan.run_end(_DASH, rest)
            stop = scan.next(footer, body, True)
            stop = len(scan.text) if stop < 0 else stop
            if stop > body:
                yield body, stop


def _properties(scan: Scan, at: int) -> int:
    """`at`, moved past any YAML 1.2 node properties (section 6.9) and the blanks after each: a tag (verbatim
    `!<...>`, `!!x`, `!h!x`, `!x` or `!`) or an anchor (`&x`). Each step reads characters once."""
    text = scan.text
    while at < len(text) and text[at] in "!&":
        start = at
        if text.startswith("!<", at):
            close = text.find(">", at)
            at = len(text) if close < 0 else close + 1
        else:
            at = scan.run_end(NONSPACE, at)
        scan.work += at - start
        at = scan.run_end(SPACE, at, folded=True)
    return at


@dataclass(frozen=True, slots=True)
class KubernetesSecret:
    """In a text that holds a Kubernetes `kind: Secret`, everything after its first `data` or `stringData` key's
    separator, in YAML or JSON: whitespace, a closing quote and a compatibility `:` included."""

    ids: tuple[str, ...]
    needles: tuple[str, ...] = ("kind", "secret", "data")

    def spans(self, scan: Scan) -> Iterator[Span]:
        kind, secret, data = self.needles
        if not any(self._secret(scan, at + len(kind), secret) for at in scan.occurrences(kind, True)):
            return
        for at in scan.occurrences(data, True):
            plain = not scan.word_before(at) or scan.folded.endswith("string", 0, at)
            found = _separator(scan, scan.gap(at + len(data), _CLOSERS)) if plain else None
            if found is not None and found[1] < len(scan.text):
                yield found[1], len(scan.text)
                return

    @staticmethod
    def _secret(scan: Scan, at: int, secret: str) -> bool:
        found = _separator(scan, scan.gap(at, _CLOSERS))
        if found is None:
            return False
        at = _properties(scan, scan.run_end(SPACE, found[1], folded=True))
        at = scan.skip(at, _QUOTES, 1)
        end = at + len(secret)
        return scan.folded.startswith(secret, at) and (
            end >= len(scan.text) or scan.folded[end] not in _WORD_CHARS
        )


@dataclass(frozen=True, slots=True)
class CurlUser:
    """A curl `-u` or `--user` option's `user:secret` (curl's manual: `-u, --user <user:password>`), after `=` or
    blanks, quoted or not: through the end of its logical line, as a labelled value goes."""

    ids: tuple[str, ...]
    needles: tuple[str, ...] = ("-u", "--user")

    def spans(self, scan: Scan) -> Iterator[Span]:
        text = scan.text
        for needle in self.needles:
            for at in scan.occurrences(needle, False):
                if at > 0 and text[at - 1] not in _CURL_BEFORE:
                    continue
                value = at + len(needle)
                value = value + 1 if text.startswith("=", value) else scan.run_end(BLANK, value)
                start, end = self._value(scan, value)
                scan.work += end - start
                if ":" in text[start:end]:
                    yield value, scan.block_end(at, value)

    @staticmethod
    def _value(scan: Scan, at: int) -> Span:
        quote = scan.text[at : at + 1]
        if quote not in ("'", '"'):
            return at, scan.run_end(NONSPACE, at)
        close = scan.text.find(quote, at + 1)
        return at + 1, len(scan.text) if close < 0 else close


@dataclass(frozen=True, slots=True)
class Option:
    """A command-line option whose name names a secret (`Scan.names_secret`), then blanks and its value:
    `--api-key <value>`, `--token <value>`, `--client-secret <value>`. The value goes as a labelled value does,
    through its logical line and deeper-indented block; `--token=<value>` is a labelled value already."""

    ids: tuple[str, ...]
    needles: tuple[str, ...] = ("--",)

    def spans(self, scan: Scan) -> Iterator[Span]:
        text = scan.text
        for needle in self.needles:
            for at in scan.occurrences(needle, False):
                name = at + len(needle)
                if (
                    scan.word_before(at)
                    or text[at - 1 : at] == "-"
                    or scan.run_end(LETTERS, name, True) == name
                ):
                    continue
                name_end = scan.run_end(WORD, name, folded=True)
                if scan.names_secret(name, name_end):
                    yield at, max(name_end, len(text))


_TOKEN_CHARS = frozenset(_ALNUM_CHARS + "_-.")
_CURL_BEFORE = _WHITESPACE + "\"'`"
"""What may stand before curl's `-u`: whitespace, or a quote (`\"-u\" 'user:secret'`)."""


def _token_edge(text: str, at: int) -> bool:
    """Whether a command-line token may start or end at `at`: at either end, or beside a character no token
    word holds (a blank, a quote, a bracket, `/`, `=`, `;`, `|`)."""
    return at <= 0 or at >= len(text) or text[at - 1] not in _TOKEN_CHARS or text[at] not in _TOKEN_CHARS


@dataclass(frozen=True, slots=True)
class ToolFlag:
    """A tool that takes a secret by a flag of its own: one of `tools` as a whole token or a path's basename (in
    any case), and one of `flags` (in its own case: `-p` isn't `-P`) at a token's start anywhere in the same text,
    glued to its value or not. `also`: a word the text must hold too (`login`, so `docker run -p` is no hit).
    `slash`: any token of the form `user/secret` counts as the flag (Oracle's `sqlplus user/secret@db`)."""

    ids: tuple[str, ...]
    tools: tuple[str, ...]
    flags: tuple[str, ...] = ()
    also: str | None = None
    slash: bool = False

    @property
    def needles(self) -> tuple[str, ...]:
        return self.tools

    def spans(self, scan: Scan) -> Iterator[Span]:
        tool = next(self._tools(scan), None)
        if tool is None or (self.also is not None and scan.next(self.also, 0, True) < 0):
            return
        if any(self._flagged(scan)):
            yield tool, len(scan.text)

    def _tools(self, scan: Scan) -> Iterator[int]:
        text = scan.text
        for needle in self.tools:
            for at in scan.occurrences(needle, True):
                if (at == 0 or text[at - 1] not in _TOKEN_CHARS) and _token_edge(text, at + len(needle)):
                    yield at

    def _flagged(self, scan: Scan) -> Iterator[bool]:
        text = scan.text
        for flag in self.flags:
            for at in scan.occurrences(flag, False):
                if at == 0 or text[at - 1] not in _TOKEN_CHARS:
                    yield True
        if self.slash:
            for at in scan.occurrences("/", False):
                if 0 < at < len(text) - 1 and text[at - 1] in _WORD_CHARS and text[at + 1] not in _WHITESPACE:
                    yield True


@dataclass(frozen=True, slots=True)
class PassArgument:
    """OpenSSL's `pass:<secret>` argument form (openssl-passphrase-options(1)), at a word's start."""

    ids: tuple[str, ...]
    needles: tuple[str, ...] = ("pass:",)

    def spans(self, scan: Scan) -> Iterator[Span]:
        for needle in self.needles:
            for at in scan.occurrences(needle, True):
                if (at == 0 or scan.text[at - 1] not in _TOKEN_CHARS) and at + len(needle) < len(scan.text):
                    yield at, len(scan.text)


@dataclass(frozen=True, slots=True)
class Mentioned:
    """In a text that names one of `needles` (in any case), each run of at least `least` characters of `cls`."""

    ids: tuple[str, ...]
    needles: tuple[str, ...]
    cls: CharClass
    least: int

    def spans(self, scan: Scan) -> Iterator[Span]:
        if any(scan.next(needle, 0, True) >= 0 for needle in self.needles):
            yield from (span for span in scan.runs(self.cls) if span[1] - span[0] >= self.least)


def _r(cls: CharClass, least: int) -> Run:
    return Run(cls, least)


def _prefixed(
    ids: str, needles: tuple[str, ...], *parts: Part, word: bool = True, fold: bool = False
) -> Token:
    """A token that starts with one of `needles` (at the start of a word, unless `word` is False), then `parts`.
    `fold`: in any case; its needles and literals are written lower-case."""
    return Token(tuple(ids.split()), needles, parts, fold=fold, bounded=word)


def _names(*names: str) -> tuple[str, ...]:
    """How a key spells each vendor name: a name of two or more words also with `_`, `-` or a space between them,
    or none (`new relic`: `newrelic`, `new_relic`, `new-relic`, `new relic`)."""
    return tuple(dict.fromkeys(sep.join(name.split()) for name in names for sep in ("", "_", "-", " ")))


def _vendor(ids: str, *names: str) -> Assign:
    """A key set under a vendor's name, as a whole token, for a vendor that issues its key with no prefix of its
    own."""
    return Assign(tuple(ids.split()), _names(*names), whole=True)


# Each row: the public format it follows, then the row. A floor below a format's own length says so.

_CLOUD: tuple[Rule, ...] = (
    # AWS IAM unique-ID prefixes for access keys (AKIA long-term, ASIA temporary, ABIA STS bearer, ACCA
    # context-specific) + 16 upper-case base32, wherever the id starts, a word character before it too.
    _prefixed("aws-access-token", ("AKIA", "ASIA", "ABIA", "ACCA"), _r(UPPER_ALNUM, 16), word=False),
    # An early AWS access key ID: `A3T` + upper-case base32. AWS documents no such prefix; the row stays so the
    # table redacts no less than before (the stricter outcome, recorded in the PR).
    _prefixed("aws-access-token", ("A3T",), _r(UPPER_ALNUM, 16), word=False),
    # Amazon Bedrock long-term API key: `ABSK` + base64; floor 64.
    _prefixed("aws-amazon-bedrock-api-key-long-lived", ("ABSK",), _r(B64, 64)),
    # Amazon Bedrock short-term API key: `bedrock-api-key-` + a base64 presigned URL of the service's host.
    Token(
        ("aws-amazon-bedrock-api-key-short-lived",),
        ("bedrock-api-key-" + _b64_lead("bedrock.amazonaws.com"),),
        (),
        tail=B64ALL,
    ),
    # Google Cloud API key: `AIza` + 35 base64url (39 in all).
    _prefixed("gcp-api-key", ("AIza",), _r(WORD, 35)),
    # Alibaba Cloud AccessKey ID: `LTAI` + base62; floor 12.
    _prefixed("alibaba-access-key-id", ("LTAI",), _r(ALNUM, 12)),
    # Microsoft Entra client secret: 3 characters, a digit, `Q~`, then 34; floors 3 and 30.
    Around(("azure-ad-client-secret",), ("Q~",), _r(AZURE, 3), _r(AZURE, 30)),
    # Cloudflare Origin CA key: `v1.0-` + hex + `-` + hex; floors 24 and 64.
    _prefixed("cloudflare-origin-ca-key", ("v1.0-",), _r(HEX, 24), "-", _r(HEX, 64), word=False),
    # DigitalOcean token prefixes: `doo_v1_` OAuth, `dop_v1_` personal, `dor_v1_` refresh, + 64 hex.
    _prefixed(
        "digitalocean-access-token digitalocean-pat digitalocean-refresh-token",
        ("doo_v1_", "dop_v1_", "dor_v1_"),
        _r(HEX, 64),
        fold=True,
    ),
    # Heroku API key, new format: `HRKU-` + base64url; floor 40.
    _prefixed("heroku-api-key-v2", ("HRKU-",), _r(WORD, 40)),
    # HCP Terraform API token: 14 base62 + `.atlasv1.` + base64url; right floor 40.
    Around(("hashicorp-tf-api-token",), (".atlasv1.",), _r(ALNUM, 14), _r(B64URL, 40)),
    # Vault token prefixes (1.10 on): `hvs.` service, `hvb.` batch, `hvr.` recovery; floor 24.
    _prefixed("vault-service-token vault-batch-token", ("hvs.", "hvb.", "hvr."), _r(WORD, 24)),
    # Vault tokens before 1.10: `s.` service, `b.` batch, + 24 base62.
    _prefixed("vault-service-token vault-batch-token", ("s.", "b."), _r(ALNUM, 24)),
    # OpenShift OAuth access token: `sha256~` + 43 base64url; floor 40.
    _prefixed("openshift-user-token", ("sha256~",), _r(WORD, 40)),
    # Databricks personal access token: `dapi` + 32 hex, then an optional `-N` suffix.
    Token(("databricks-api-token",), ("dapi",), (_r(HEX, 32),), bounded=True, tail=WORD),
    # Doppler token prefixes: `dp.pt.` personal, `dp.st.` service, `dp.ct.` CLI, `dp.sa.` service account,
    # `dp.scim.`, `dp.audit.`; floor 40.
    _prefixed(
        "doppler-api-token",
        ("dp.pt.", "dp.st.", "dp.ct.", "dp.sa.", "dp.scim.", "dp.audit."),
        _r(ALNUM, 40),
        word=False,
    ),
    # Pulumi access token: `pul-` + 40 hex.
    _prefixed("pulumi-api-token", ("pul-",), _r(HEX, 40)),
    # Scalingo API token: `tk-us-` + base64url; floor 40.
    _prefixed("scalingo-api-token", ("tk-us-",), _r(WORD, 40)),
    # Fly.io tokens: `fo1_` personal, `fm1a_`, `fm1r_`, `fm2_` macaroons (flyctl's prefixes); floor 40.
    _prefixed("flyio-access-token", ("fo1_", "fm1a_", "fm1r_", "fm2_"), _r(B64URL, 40)),
    # Netlify personal access token: `nfp_` + base62; floor 36. Without its prefix, `_VENDORS` takes it.
    _prefixed("netlify-access-token", ("nfp_",), _r(ALNUM, 36)),
    # PlanetScale: `pscale_tkn_` service token, `pscale_oauth_` OAuth token, `pscale_pw_` database secret;
    # floor 30.
    _prefixed(
        "planetscale-api-token planetscale-oauth-token planetscale-password",
        ("pscale_tkn_", "pscale_oauth_", "pscale_pw_"),
        _r(TOKEN_EQ, 30),
        fold=True,
    ),
    # ClickHouse Cloud API key secret: `4b1d` + base62; floor 36.
    _prefixed("clickhouse-cloud-api-secret-key", ("4b1d",), _r(ALNUM, 36)),
    # Octopus Deploy API key: `API-` + upper-case base32; floor 20.
    _prefixed("octopus-deploy-api-key", ("API-",), _r(UPPER_ALNUM, 20)),
    # Harness personal or service-account token: `pat.` or `sat.` + account id (22) + `.` + token id (24) +
    # `.` + secret (20).
    _prefixed(
        "harness-api-key",
        ("pat.", "sat."),
        *(_r(WORD, 22), ".", _r(ALNUM, 24), ".", _r(ALNUM, 20)),
        word=False,
    ),
    # Dynatrace API token: `dt0c01.` + 24-character public part + `.` + 64-character secret.
    _prefixed("dynatrace-api-token", ("dt0c01.",), _r(ALNUM, 24), ".", _r(ALNUM, 64), word=False),
    # SettleMint tokens: `sm_aat_` application, `sm_pat_` personal, `sm_sat_` service; floor 16.
    _prefixed(
        "settlemint-application-access-token settlemint-personal-access-token settlemint-service-access-token",
        ("sm_aat_", "sm_pat_", "sm_sat_"),
        _r(ALNUM, 16),
    ),
    # Defined Networking API key: `dnkey-` + base32 groups joined by `-`; floor 20.
    _prefixed("defined-networking-api-token", ("dnkey-",), _r(WORD, 20)),
    # Infracost API key: `ico-` + base62; floor 32.
    _prefixed("infracost-api-token", ("ico-",), _r(ALNUM, 32)),
)
"""Cloud, infrastructure and deployment platforms."""

_CODE: tuple[Rule, ...] = (
    # GitHub token formats: `ghp_` personal, `gho_` OAuth, `ghu_` user-to-server, `ghs_` server-to-server,
    # `ghr_` refresh, + 36 base62.
    _prefixed(
        "github-pat github-oauth github-app-token github-refresh-token",
        ("ghp_", "gho_", "ghu_", "ghs_", "ghr_"),
        _r(ALNUM, 36),
        word=False,
    ),
    # GitHub fine-grained personal access token: `github_pat_` + 22 base62 + `_` + 59 base62; floor 22.
    _prefixed("github-fine-grained-pat", ("github_pat_",), _r(WORD, 22), word=False),
    # GitLab token prefixes: `glpat-` personal, project and group, `gloas-` OAuth application secret, `gldt-`
    # deploy, `glrt-` runner, `GR1348941` runner registration, `glcbt-` CI/CD job, `glptt-` pipeline trigger,
    # `glft-` feed, `glimt-` incoming mail, `glagent-` agent for Kubernetes, `glsoat-` SCIM, `glffct-` feature
    # flag client; + at least 20 base64url, a routable token's `.`-joined parts included.
    _prefixed(
        "gitlab-pat gitlab-pat-routable gitlab-oauth-app-secret gitlab-deploy-token"
        " gitlab-runner-authentication-token gitlab-runner-authentication-token-routable gitlab-rrt"
        " gitlab-cicd-job-token gitlab-ptt gitlab-feed-token gitlab-incoming-mail-token"
        " gitlab-kubernetes-agent-token gitlab-scim-token gitlab-feature-flag-client-token",
        ("glpat-", "gloas-", "gldt-", "glrt-", "GR1348941", "glcbt-", "glptt-", "glft-", "glimt-")
        + ("glagent-", "glsoat-", "glffct-"),
        _r(TOKEN, 20),
        word=False,
    ),
    # GitLab session cookie: `_gitlab_session=` + a 32-hex session id; floor 20.
    _prefixed("gitlab-session-cookie", ("_gitlab_session=",), _r(ALNUM, 20), word=False),
    # npm access token: `npm_` + 36 base62.
    _prefixed("npm-access-token", ("npm_",), _r(ALNUM, 36), fold=True),
    # PyPI API token: `pypi-` + a base64url macaroon, version 2 (`Ag`); floor 60.
    _prefixed("pypi-upload-token", ("pypi-Ag",), _r(WORD, 60), word=False),
    # RubyGems API key: `rubygems_` + 48 hex.
    _prefixed("rubygems-api-token", ("rubygems_",), _r(HEX, 48)),
    # Clojars deploy token: `CLOJARS_` + base62; floor 40.
    _prefixed("clojars-api-token", ("clojars_",), _r(ALNUM, 40), word=False, fold=True),
    # JFrog Artifactory API key: `AKCp` + base62; floor 60.
    _prefixed("artifactory-api-key", ("AKCp",), _r(ALNUM, 60)),
    # JFrog reference token: base64 of `reftkn:...`, read from the base64 of its first three bytes, `ref`;
    # floor 50 after them.
    _prefixed("artifactory-reference-token", (_b64_lead("ref"),), _r(ALNUM, 50)),
    # Atlassian API token: `ATATT` + base64url; floor 60.
    _prefixed("atlassian-api-token", ("ATATT",), _r(B64URL, 60)),
    # Sourcegraph access token: `sgp_` + hex (with a `_`-joined instance id in the new format); floor 40.
    _prefixed("sourcegraph-access-token", ("sgp_",), _r(WORD, 40), fold=True),
    # Sentry auth tokens: `sntrys_` organization, `sntryu_` user; floor 40.
    _prefixed("sentry-org-token sentry-user-token", ("sntrys_", "sntryu_"), _r(B64, 40)),
    # Grafana API key, legacy: base64 of `{"k":"`; floor 40 after it.
    _prefixed("grafana-api-key", (_b64_lead('{"k":"', fold=True),), _r(B64, 40), fold=True),
    # Grafana Cloud access policy token: `glc_` + base64; floor 32.
    _prefixed("grafana-cloud-api-token", ("glc_",), _r(B64, 32), fold=True),
    # Grafana service account token: `glsa_` + 32 base62 + `_` + 8-hex checksum.
    _prefixed("grafana-service-account-token", ("glsa_",), _r(ALNUM, 32), "_", _r(HEX, 8), fold=True),
    # ReadMe API key: `rdme_` + base62; floor 40.
    _prefixed("readme-api-token", ("rdme_",), _r(ALNUM, 40)),
    # Postman API key: `PMAK-` + 24 hex + `-` + 34 hex.
    _prefixed("postman-api-token", ("PMAK-",), _r(HEX, 24), "-", _r(HEX, 34)),
    # Prefect API key: `pnu_` user, `pnb_` service account, + 36 base62.
    _prefixed("prefect-api-token", ("pnu_", "pnb_"), _r(ALNUM, 36)),
    # Linear API key: `lin_api_` personal, `lin_oauth_` OAuth, + base62; floor 32.
    _prefixed("linear-api-key", ("lin_api_", "lin_oauth_"), _r(ALNUM, 32), word=False, fold=True),
    # Notion integration token: `ntn_` + base62, or before 2024 `secret_` + 43 base62; floor 40.
    _prefixed("notion-api-token", ("ntn_", "secret_"), _r(ALNUM, 40)),
    # Frame.io developer token: `fio-u-` + base64url; floor 40.
    _prefixed("frameio-api-token", ("fio-u-",), _r(B64URL, 40), word=False, fold=True),
    # age X25519 identity: Bech32 `AGE-SECRET-KEY-1` + 58 upper-case characters.
    _prefixed("age-secret-key", ("AGE-SECRET-KEY-1",), _r(UPPER_ALNUM, 58), word=False),
    # 1Password Secret Key: `A3-` + `-`-joined base32 groups; floor 30.
    _prefixed("1password-secret-key", ("A3-",), _r(WORD, 30)),
    # 1Password service account token: `ops_` + base64 JSON; floor 100.
    _prefixed("1password-service-account-token", ("ops_",), _r(B64, 100), word=False),
)
"""Code hosting, CI, package registries, observability and developer tools."""

_AI: tuple[Rule, ...] = (
    # Anthropic API keys: `sk-ant-` + a kind and version (`api03-`, `admin01-`) + base64url; floor 40.
    _prefixed("anthropic-api-key anthropic-admin-api-key", ("sk-ant-",), _r(WORD, 40)),
    # OpenAI API key: `sk-` (`sk-proj-`, ...) + base62 around base64 of `OpenAI`; floors 16 and 16.
    Around(("openai-api-key",), (_b64_lead("OpenAI"),), _r(WORD, 16), _r(WORD, 16)),
    # Perplexity API key: `pplx-` + base62; floor 40.
    _prefixed("perplexity-api-key", ("pplx-",), _r(ALNUM, 40)),
    # Hugging Face tokens: `hf_` user, `api_org_` organization, + base62; floor 30.
    _prefixed(
        "huggingface-access-token huggingface-organization-api-token", ("hf_", "api_org_"), _r(ALNUM, 30)
    ),
)
"""AI model providers."""

_COMMERCE: tuple[Rule, ...] = (
    # Stripe API keys: `sk_` secret or `rk_` restricted + a mode (`live`, `test`) + `_` + base62; floor 10.
    _prefixed("stripe-access-token", ("sk_", "rk_"), _r(ALNUM, 4), "_", _r(ALNUM, 10)),
    # Square: `EAAA` access token, `sq0atp-` legacy access token, `sq0csp-` application secret; floor 22.
    _prefixed("square-access-token", ("EAAA", "sq0atp-", "sq0csp-"), _r(WORD, 22)),
    # Shopify token prefixes: `shpat_` admin, `shpca_` custom app, `shppa_` private app, `shpss_` shared
    # secret, + 32 hex.
    _prefixed(
        "shopify-access-token shopify-custom-access-token shopify-private-app-access-token shopify-shared-secret",
        ("shpat_", "shpca_", "shppa_", "shpss_"),
        _r(HEX, 32),
        word=False,
    ),
    # Shippo API token: `shippo_live_` or `shippo_test_` + 40 hex.
    _prefixed("shippo-api-token", ("shippo_live_", "shippo_test_"), _r(HEX, 40)),
    # Duffel access token: `duffel_live_` or `duffel_test_` + base64url; floor 40.
    _prefixed("duffel-api-token", ("duffel_live_", "duffel_test_"), _r(B64URL, 40), word=False),
    # EasyPost API key: `EZAK` production, `EZTK` test, + base62; floor 40.
    _prefixed("easypost-api-token easypost-test-api-token", ("EZAK", "EZTK"), _r(ALNUM, 40)),
    # Flutterwave keys: `FLWSECK` secret and encryption, `FLWPUBK` public, then `_TEST-` in test mode, hex and
    # `-X`; floor 12 after the prefix.
    _prefixed(
        "flutterwave-secret-key flutterwave-encryption-key flutterwave-public-key",
        ("FLWSECK", "FLWPUBK"),
        _r(WORD, 12),
        word=False,
    ),
    # Adobe OAuth client secret: `p8e-` + base62; floor 32.
    _prefixed("adobe-client-secret", ("p8e-",), _r(ALNUM, 32)),
    # Airtable personal access token: `pat` + 14 base62 + `.` + 64 hex.
    _prefixed("airtable-personnal-access-token", ("pat",), _r(ALNUM, 14), ".", _r(HEX, 64)),
    # Authress service client access key: `<client id>.<key id>.acc_<account id>.<base64 private key>`;
    # floors 8 and 30.
    Around(("authress-service-client-access-key",), (".acc_",), _r(TOKEN, 8), _r(B64ALL, 30)),
    # MaxMind license key: base62 groups joined by `_`, ending `_mmk`; floor 30.
    Around(("maxmind-license-key",), ("_mmk",), _r(WORD, 30)),
    # 42 API application secret: `s-s4t2ud-` or `s-s4t2af-` + 64 hex.
    _prefixed("intra42-client-secret", ("s-s4t2ud-", "s-s4t2af-"), _r(HEX, 64), fold=True),
)
"""Payments, commerce and business services."""

_MESSAGING: tuple[Rule, ...] = (
    # Slack token types: `xoxb-` bot, `xoxp-` user, `xoxa-` and `xoxr-` workspace app access and refresh,
    # `xoxs-` and `xoxo-` legacy, `xoxe.xoxb-`/`xoxe.xoxp-` rotating access, `xoxe-` refresh, `xapp-`
    # app-level; floor 7.
    _prefixed(
        "slack-bot-token slack-user-token slack-app-token slack-legacy-token slack-legacy-bot-token"
        " slack-legacy-workspace-token slack-config-access-token slack-config-refresh-token",
        ("xoxb-", "xoxp-", "xoxa-", "xoxr-", "xoxs-", "xoxo-", "xoxe.", "xoxe-", "xapp-"),
        _r(TOKEN, 7),
        word=False,
        fold=True,
    ),
    # Slack incoming webhook and workflow URL: `hooks.slack.com/services/`, `/workflows/` or `/triggers/` +
    # `/`-joined ids and a secret; floor 20.
    _prefixed(
        "slack-webhook-url",
        ("hooks.slack.com/services/", "hooks.slack.com/workflows/", "hooks.slack.com/triggers/"),
        _r(B64, 20),
        word=False,
    ),
    # Microsoft Teams incoming webhook URL: `webhook.office.com/webhookb2/` + a GUID, `@`, a GUID and
    # `/IncomingWebhook/...`; floor 36.
    _prefixed("microsoft-teams-webhook", ("webhook.office.com/webhookb2/",), _r(WEBHOOK, 36), word=False),
    # Twilio API key SID: `SK` + 32 hex.
    _prefixed("twilio-api-key", ("SK",), _r(HEX, 32), word=False),
    # Brevo (Sendinblue) API key: `xkeysib-`, SMTP key `xsmtpsib-`, + 64 hex + `-` + 16 base62; floor 64.
    _prefixed("sendinblue-api-token", ("xkeysib-", "xsmtpsib-"), _r(WORD, 64)),
    # SendGrid API key: `SG.` + 22 base64url + `.` + 43 base64url; floor 50.
    _prefixed("sendgrid-api-token", ("SG.",), _r(TOKEN_EQ, 50)),
    # Meta (Facebook) access token: `EAA` + base62; floor 100.
    _prefixed("facebook-page-access-token", ("EAA",), _r(ALNUM, 100)),
    # Meta (Facebook) app access token: `<app id>|<app secret>`, the `|` also percent-encoded (`%7C`, so any
    # `%`); floors 15 and 24.
    Around(("facebook-access-token",), ("|", "%"), _r(DIGITS, 15), _r(WORD, 24)),
    # Sidekiq Enterprise and Pro gem source URL: `<user>:<secret>@gems.contribsys.com` or
    # `@enterprise.contribsys.com`, each 8 hex.
    Around(
        ("sidekiq-sensitive-url",),
        ("@gems.contribsys.com", "@enterprise.contribsys.com"),
        _r(HEX_COLON, 17),
        fold=True,
    ),
    # JSON Web Token (RFC 7519): base64url header `.` payload `.` signature; a JSON object's base64url starts
    # `ey`; floors 10 and 10.
    Token(("jwt",), ("ey",), (_r(WORD, 10), ".ey", _r(JWT, 10)), bounded=True, tail=JWT_TAIL),
    # A JWT base64-encoded once more: base64 of `eyJ`; floor 40.
    _prefixed("jwt-base64", (_b64_lead("eyJ"),), _r(B64JWT, 40)),
)
"""Messaging, social and web tokens."""

_SECRET_WORDS = ("secret", "token", "passw", "pwd", "key", "auth", "cred", "api", "access", "private")
"""The words a key names a secret with, in any case: `passw` holds `passwd` and `password`, `cred` holds
`creds` and `credential`, `auth` holds `oauth` and `authorization`."""
_LABEL_WORDS = (*_SECRET_WORDS, "session", "signature", "cookie")
"""The words a secret label holds, inside any word but an `_ORDINARY` one."""

_KEY_VALUES: tuple[Rule, ...] = (
    # A key that names a secret, in a config file, an environment, a header or code: `SECRET=...`,
    # `api_key: ...`, `X-Api-Key: ...`, `"token" => "..."`, `<secret>...`; no floor.
    Assign(
        ("generic-api-key", "freemius-secret-key", "hashicorp-tf-password", "curl-auth-header"),
        _LABEL_WORDS,
    ),
    # Sidekiq gem source credential in Bundler's config: `BUNDLE_GEMS__CONTRIBSYS__COM` or
    # `BUNDLE_ENTERPRISE__CONTRIBSYS__COM` = `<8 hex>:<8 hex>`.
    Assign(("sidekiq-secret",), ("contribsys__com",), whole=True),
    # Telegram Bot API token, under its vendor's name: `<bot id>:<35 base64url>`.
    _vendor("telegram-bot-api-token", "telegram"),
    # Telegram Bot API token, bare (Telegram's Bot API manual: the bot's id, `:`, then its secret): digits, `:`
    # (or `%3A` in a URL), then base64url; floors 5 and 34, the lengths of the manual's sample token or less.
    Around(("telegram-bot-api-token",), (":", "%3a"), _r(DIGITS, 5), _r(WORD, 34), fold=True),
    # Telegram Bot API request path (`https://api.telegram.org/bot<token>/METHOD_NAME`): after `/bot`, a bot id
    # of digits and the rest of the path segment, however the token's `:` is written; floor 5.
    Token(("telegram-bot-api-token",), ("/bot",), (_r(DIGITS, 5),), fold=True, tail=SEGMENT, keep=0),
    # X (Twitter) keys and tokens under its vendor's name; a bearer token is percent-encoded.
    _vendor(
        "twitter-api-key twitter-api-secret twitter-access-token twitter-access-secret twitter-bearer-token",
        "twitter",
    ),
    # Kraken API secret under its vendor's name: base64, so it may start with `+` or `/`.
    _vendor("kraken-access-token", "kraken"),
    # Sourcegraph access token before its `sgp_` prefix: 40 hex, in a text that names Sourcegraph.
    Mentioned(("sourcegraph-access-token",), ("sourcegraph",), HEX, 40),
)
"""Values of a key that names a secret, and vendor keys with a shape of their own."""

_VENDORS: tuple[Rule, ...] = (
    # Vendors that issue a key or a client id and secret with no prefix of their own: the drop after a key whose
    # name holds the vendor's name as a whole token (`ALGOLIA_API_KEY=...`, `datadog: {api_key: ...}`).
    _vendor("adafruit-api-key", "adafruit"),
    _vendor("adobe-client-id", "adobe"),
    _vendor("airtable-api-key", "airtable"),
    _vendor("algolia-api-key", "algolia"),
    _vendor("alibaba-secret-key", "alibaba", "aliyun"),
    _vendor("asana-client-id asana-client-secret", "asana"),
    _vendor("atlassian-api-token", "atlassian", "jira", "confluence"),
    _vendor("beamer-api-token", "beamer"),
    _vendor("bitbucket-client-id bitbucket-client-secret", "bitbucket"),
    _vendor("bittrex-access-key bittrex-secret-key", "bittrex"),
    _vendor("cisco-meraki-api-key", "meraki"),
    _vendor("cloudflare-api-key cloudflare-global-api-key", "cloudflare"),
    _vendor("codecov-access-token", "codecov"),
    _vendor("cohere-api-token", "cohere"),
    _vendor("coinbase-access-token", "coinbase"),
    _vendor("confluent-access-token confluent-secret-key", "confluent"),
    _vendor("contentful-delivery-api-token", "contentful"),
    _vendor("datadog-access-token", "datadog"),
    _vendor("discord-api-token discord-client-id discord-client-secret", "discord"),
    _vendor("droneci-access-token", "drone", "drone ci"),
    _vendor("dropbox-api-token dropbox-long-lived-api-token dropbox-short-lived-api-token", "dropbox"),
    _vendor("etsy-access-token", "etsy"),
    _vendor("facebook-secret", "facebook", "meta app"),
    _vendor("fastly-api-token", "fastly"),
    _vendor("finicity-api-token finicity-client-secret", "finicity"),
    _vendor("finnhub-access-token", "finnhub"),
    _vendor("flickr-access-token", "flickr"),
    _vendor("freshbooks-access-token", "fresh books"),
    _vendor("gitter-access-token", "gitter"),
    _vendor("gocardless-api-token", "go cardless"),
    _vendor("heroku-api-key", "heroku"),
    _vendor("hubspot-api-key", "hub spot"),
    _vendor("intercom-api-key", "intercom"),
    _vendor("jfrog-api-key jfrog-identity-token", "jfrog", "artifactory", "bintray", "xray"),
    _vendor("kucoin-access-token kucoin-secret-key", "kucoin"),
    _vendor("launchdarkly-access-token", "launch darkly"),
    _vendor("linear-client-secret", "linear"),
    _vendor("linkedin-client-id linkedin-client-secret", "linked in"),
    _vendor("lob-api-key lob-pub-api-key", "lob"),
    _vendor("looker-client-id looker-client-secret", "looker"),
    _vendor("mailchimp-api-key", "mail chimp"),
    _vendor("mailgun-private-api-token mailgun-pub-key mailgun-signing-key", "mailgun"),
    _vendor("mapbox-api-token", "mapbox"),
    _vendor("mattermost-access-token", "mattermost"),
    _vendor("messagebird-api-token messagebird-client-id", "message bird"),
    _vendor("netlify-access-token", "netlify"),
    _vendor(
        "new-relic-user-api-key new-relic-user-api-id new-relic-browser-api-token new-relic-insert-key",
        "new relic",
    ),
    _vendor("nytimes-access-token", "nytimes", "new york times"),
    _vendor("okta-access-token", "okta"),
    _vendor("plaid-client-id plaid-secret-key plaid-api-token", "plaid"),
    _vendor("privateai-api-token", "private ai"),
    _vendor("rapidapi-access-token", "rapid api"),
    _vendor("sendbird-access-id sendbird-access-token", "send bird"),
    _vendor("sentry-access-token", "sentry"),
    _vendor("snyk-api-token", "snyk"),
    _vendor("sonar-api-token", "sonar"),
    _vendor("squarespace-access-token", "squarespace"),
    _vendor("sumologic-access-id sumologic-access-token", "sumo", "sumo logic"),
    _vendor("travisci-access-token", "travis", "travis ci"),
    _vendor("twitch-api-token", "twitch"),
    _vendor("typeform-api-token", "typeform"),
    _vendor("yandex-api-key yandex-access-token yandex-aws-access-token", "yandex"),
    _vendor("zendesk-secret-key", "zendesk"),
)
"""Vendor keys set under the vendor's name."""

_TOOL_IDS = ("generic-api-key",)
_MYSQL = (
    "mysql",
    "mysqladmin",
    "mysqldump",
    "mysqlimport",
    "mysqlshow",
    "mysqlcheck",
    "mysqlslap",
    "mariadb",
)
_LDAP = ("ldapsearch", "ldapadd", "ldapmodify", "ldapdelete", "ldapmodrdn", "ldapcompare", "ldapwhoami")
_MONGO = ("mongo", "mongosh", "mongodump", "mongorestore", "mongoexport", "mongoimport", "mongostat")
_TOOL_FLAGS: tuple[Rule, ...] = (
    # sshpass(1) `-p <secret>`.
    ToolFlag(_TOOL_IDS, ("sshpass",), ("-p",)),
    # MySQL 8.4 and MariaDB clients: `-p<secret>`, glued (`-P` is the port).
    ToolFlag(_TOOL_IDS, (*_MYSQL, "mariadb-admin", "mariadb-dump"), ("-p",)),
    # redis-cli `-a <secret>`, `--pass <secret>`.
    ToolFlag(_TOOL_IDS, ("redis-cli",), ("-a", "--pass")),
    # OpenLDAP clients `-w <secret>`; ldappasswd also `-s` and `-a`.
    ToolFlag(_TOOL_IDS, _LDAP, ("-w",)),
    ToolFlag(_TOOL_IDS, ("ldappasswd",), ("-w", "-s", "-a")),
    # sqlcmd and bcp `-P`, ipmitool `-P`, zip and unzip `-P`.
    ToolFlag(_TOOL_IDS, ("sqlcmd", "bcp", "ipmitool", "zip", "unzip"), ("-P",)),
    # 7-Zip and RAR `-p<secret>`.
    ToolFlag(_TOOL_IDS, ("7z", "7za", "7zz", "rar", "unrar"), ("-p",)),
    # Registry logins: `docker login -p`, and the same for podman, buildah, skopeo, helm and nerdctl; `az login -p`.
    ToolFlag(_TOOL_IDS, ("docker", "podman", "buildah", "skopeo", "helm", "nerdctl", "az"), ("-p",), "login"),
    # The MongoDB tools and cqlsh `-p <secret>`.
    ToolFlag(_TOOL_IDS, (*_MONGO, "mongotop", "mongofiles", "cqlsh"), ("-p",)),
    # smbclient and rpcclient `-U user%secret`; lftp `-u user,secret`; htpasswd `-b` (batch, secret given).
    ToolFlag(_TOOL_IDS, ("smbclient", "rpcclient"), ("-U",)),
    ToolFlag(_TOOL_IDS, ("lftp",), ("-u",)),
    ToolFlag(_TOOL_IDS, ("htpasswd",), ("-b", "-nb", "-bc", "-cb")),
    # curl `-E`/`--cert <cert:secret>` and `-U`/`--proxy-user <user:secret>`.
    ToolFlag(_TOOL_IDS, ("curl",), ("-E", "--cert", "-U", "--proxy-user")),
    # keytool's store and key secrets (`storepass` holds no secret word the label rows read).
    ToolFlag(
        _TOOL_IDS,
        ("keytool",),
        ("-storepass", "-srcstorepass", "-deststorepass", "-keypass", "-srckeypass", "-destkeypass"),
    ),
    # FreeRDP `/p:<secret>`.
    ToolFlag(_TOOL_IDS, ("xfreerdp", "wlfreerdp", "sdl-freerdp", "freerdp"), ("/p:",)),
    # Oracle's sqlplus, sqlldr, expdp, impdp and rman take `user/secret@db`.
    ToolFlag(_TOOL_IDS, ("sqlplus", "sqlldr", "expdp", "impdp", "rman"), slash=True),
)
"""The tool-flag table (bhn-gqey.3, Q6). The `pg_dump`-style tools take no secret flag: their `-p` is the port."""

_STRUCTURED: tuple[Rule, ...] = (
    # RFC 9110 `Authorization: <scheme> <credentials>`, and `Proxy-Authorization`.
    Authorization(("curl-auth-header",)),
    # RFC 6750 `Bearer <b64token>`, wherever it is written, of any length.
    Authorization(("curl-auth-header",), ("bearer",), standalone=True),
    # curl's `-u`/`--user <user:secret>`.
    CurlUser(("curl-auth-user",)),
    # A command-line option that names a secret, quoted or not, with or without its value: `--api-key <value>`.
    Option(("generic-api-key",)),
    # OpenSSL's `pass:<secret>` argument (openssl-passphrase-options(1)), at a word's start, for any tool.
    PassArgument(("generic-api-key",)),
    # Tools that take a secret by a flag of their own, each from its own manual.
    *_TOOL_FLAGS,
    # RFC 7468 and RFC 4880 private keys.
    PrivateKey(("private-key",)),
    # A Kubernetes Secret manifest's `data:` or `stringData:`.
    KubernetesSecret(("kubernetes-secret-yaml",)),
    # A key attribute that names a secret beside its value: a `nuget.config` source credential's
    # `<add key="ClearTextPassword" value="..." />`, in either order.
    AttributePair(("nuget-config-password",)),
)
"""Headers, options and documents that hold a credential."""

RULES: tuple[Rule, ...] = (
    *_CLOUD,
    *_CODE,
    *_AI,
    *_COMMERCE,
    *_MESSAGING,
    *_KEY_VALUES,
    *_VENDORS,
    *_STRUCTURED,
)
"""Every row."""

_VENDOR_NAMES = frozenset(
    "".join(needle.replace("_", " ").replace("-", " ").split())
    for rule in RULES
    if isinstance(rule, Assign) and rule.whole
    for needle in rule.needles
)
"""Each name a whole-token row looks for, its words run together, as `Scan.names_secret` compares them."""

NOT_COVERED: dict[str, str] = {
    "pkcs12-file": "it flags a file by its `.p12` or `.pfx` name, not a credential the text holds",
}
"""The gitleaks ids no row covers, with the reason."""


@dataclass(frozen=True, slots=True)
class Match:
    """A span of the text, and the ids of the row that found it."""

    start: int
    end: int
    ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Found:
    """What `find` found, and the work it took: characters read, plus table lookups."""

    matches: tuple[Match, ...]
    work: int

    def spans(self) -> list[Span]:
        """The matches' spans, sorted, with overlapping and touching ones merged."""
        merged: list[Span] = []
        for start, end in sorted((match.start, match.end) for match in self.matches):
            if merged and start <= merged[-1][1]:
                merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
            else:
                merged.append((start, end))
        return merged


def find(text: str, rules: Iterable[Rule] = RULES) -> Found:
    """Each credential span in `text` that a row of `rules` finds, and the work it took; in a text that holds an
    invisible character, each span found with those taken out too, on the text's own offsets."""
    rules = tuple(rules)
    found = _found(text, rules)
    visible = _visible(text)
    if visible is None:
        return found
    bare, kept = visible
    inner = _found(bare, rules)
    shifted = (Match(kept[match.start], kept[match.end - 1] + 1, match.ids) for match in inner.matches)
    return Found((*found.matches, *shifted), found.work + inner.work + len(text))


def _found(text: str, rules: tuple[Rule, ...]) -> Found:
    scan = Scan(text)
    matches = tuple(
        Match(start, end, rule.ids) for rule in rules for start, end in rule.spans(scan) if end > start
    )
    return Found(matches, scan.work)


def _visible(text: str) -> tuple[str, list[int]] | None:
    """`text` with each `_INVISIBLE` character taken out, and the offset in `text` of each one kept; None when it
    holds none."""
    if text.isascii():
        return None
    kept = [index for index, char in enumerate(text) if unicodedata.category(char) not in _INVISIBLE]
    if len(kept) == len(text):
        return None
    return "".join(text[index] for index in kept), kept


# The verdict (bhn-gqey.3): recognition only. A row answers "is something here?" in each of three views of a
# text; no offset of a view is ever mapped back, so no view needs to keep the text's offsets.

LINE_WORK_PER_CHAR = 64 * len(RULES)
"""The most work the whole table may take per character of one view; `Verdict.bound` is three views of it."""
_VIEW_BLANKS = re.compile("[\x00-\x1f\x7f-\x9f\u2028\u2029]")
_JOINT = re.compile(r"[\"'`][ \t()]*(?:\|\||\.\.|[+.&~])[ \t()]*[\"'`]")
"""A string-concatenation joint: a quote, blanks or parentheses, one of `+ . & ~ .. ||`, blanks or parentheses,
a quote. Each piece of the pattern is one character class or a fixed string, so it can't backtrack further than
the blanks between two quotes."""


@dataclass(frozen=True, slots=True)
class Verdict:
    """Whether a row recognised anything in a text, the work that took (the views' cost included), and the bound
    the work must stay within. `over`: the bound was passed, so the text can't be shown."""

    hit: bool
    work: int
    view_work: int
    bound: int

    @property
    def over(self) -> bool:
        return self.work > self.bound


def _expanded_view(text: str) -> str:
    """V2: `text` without its `_INVISIBLE` characters, each non-ASCII character whose `_expanded` form is more than
    one character written as that form (`\ufb02` as `fl`, `\u00df` as `ss`). ASCII case is kept."""
    if text.isascii():
        return text
    pieces: list[str] = []
    for char in text:
        if char.isascii():
            pieces.append(char)
        elif unicodedata.category(char) not in _INVISIBLE:
            expanded = _expanded(char)
            pieces.append(expanded if len(expanded) > 1 else char)
    return "".join(pieces)


def views(text: str) -> tuple[tuple[str, ...], int]:
    """The distinct views a verdict scans, and the work of building them: V1, controls read as blanks; V2, V1
    without invisible characters and with expanding forms expanded; V3, V2 without string-concatenation joints."""
    first = _VIEW_BLANKS.sub(" ", text)
    second = _expanded_view(first)
    third = _JOINT.sub("", second)
    return tuple(dict.fromkeys((first, second, third))), len(first) + len(second) + len(third)


def verdict(text: str, rules: Iterable[Rule] = RULES) -> Verdict:
    """Whether any row of `rules` recognises anything in any view of `text`, and the work it took."""
    rules = tuple(rules)
    scanned, view_work = views(text)
    work = view_work
    bound = 3 * LINE_WORK_PER_CHAR * max(len(text), 1) + view_work
    for view in scanned:
        scan = Scan(view)
        hit = any(end > start for rule in rules for start, end in rule.spans(scan))
        work += scan.work
        if hit:
            return Verdict(True, work, view_work, bound)
    return Verdict(False, work, view_work, bound)
