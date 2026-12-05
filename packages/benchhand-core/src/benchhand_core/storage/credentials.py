# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The credential forms a storage finding or a storage log line may not carry, beyond a URL's userinfo, query and
fragment (spec 003, FR-065; CWE-532).

`find` returns the spans of `text` that hold a credential: a vendor's token in the format the vendor publishes
(its fixed prefix, a marker inside it, and its alphabet), the value of a `key=value` or `key: value` pair whose
key names a secret or a vendor, an `Authorization` header's credential and a bearer token (RFC 9110, RFC 6750), a
`curl -u` user and secret, the body of a PEM or PGP private key (RFC 7468, RFC 4880), a Kubernetes Secret's data
and a NuGet source credential. `storage.privacy.redacted` replaces each span on top of its URL rules.

The rows are this project's own, each written from the public format the comment above it names. Each row lists
the ids of gitleaks' default rule set (v8.30.1, the version `mise.toml` pins) whose credential form it removes,
so the coverage test can check the table against that list; `NOT_COVERED` names the one id no row covers, with
its reason. No row's text comes from gitleaks.

Each row is the most-redacting shape that still holds its form:

- a run takes every following character of its alphabet, so a longer token goes too, and its floor is the
  format's documented length or less;
- a row asks for no entropy and no file name;
- a vendor that issues its key with no prefix is found by the key it is set under: a key whose name holds the
  vendor's name, its value at least `VENDOR_LEAST` characters, fewer than any of those vendors' keys hold.

A key's value is all of it: any blanks after the operator, then a quoted value to its closing quote (a backslash
escapes the character after it), or an unquoted one to the end of its line (to the next `<` in an XML element,
to the next blank after a call's `,`). A key's name is matched as `fold` writes it, so a lookalike, compatibility
or accented letter in it doesn't hide it, and once more with every invisible character taken out. A secret word
inside one of a few ordinary words (`_ORDINARY`: `key` in `monkey`, `api` in `capital`) names no secret.

Why not a library: the maintained Python scanners, such as Yelp's `detect-secrets` (regular-expression plugins,
a keyword detector and entropy limits), find secrets in files to report them, not spans of a log line to remove.
Taking one would add a dependency whose rows are backtracking regular expressions, with no bound on their work,
and whose rule set doesn't map to the gitleaks ids the coverage test checks the table against. So the storage
layer keeps its own table, in the shape below.

Linear time: no row is a regular expression. Each row finds its fixed needles with `str.find`, then reads a run
of one character class by a lookup in a table built once per class and text, from one pass of a single-class
pattern, which can't backtrack; a quoted value is read once, from its opening quote, by a single-class search
for its quote or a backslash; a YAML block scalar's header is matched on at most `_BLOCK_HEADER` characters;
every other step reads a bounded number of characters, and the two searches
ahead (a PEM footer, a vendor's name) reuse their last answer while it still holds. So a row's work is linear
in the text, whatever it holds: `Found.work` counts it, and the tests bound it.

The text is the original line, before any URL rule or escape, so a span refers to the line's own offsets.
"""

from __future__ import annotations

import base64
import re
import string
import unicodedata
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from typing import Protocol

__all__ = ["NOT_COVERED", "RULES", "VENDOR_LEAST", "Found", "Match", "Rule", "find"]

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
VALUE = _class(_ALNUM_CHARS + "_-.=+/~:%")
"""An `Authorization` scheme or a bearer credential: RFC 6750's b64token, plus the `:` and `%` a vendor's key or an
encoded one holds; never a space, quote or `@`."""
KEY_NAME = CharClass(frozenset(), re.compile("[A-Za-z0-9_.\\- \t\u0080-\U0010ffff]+"))
"""The rest of a key after its needle: `_ACCESS_KEY` in `AWS_SECRET_ACCESS_KEY`, or the words of a phrase, any
letter beyond ASCII among them."""
LETTERS = _class(string.ascii_letters)
BLANK = _class(" \t")
SPACE = _class(_WHITESPACE)
NONSPACE = _class(_WHITESPACE, negated=True)
LINE = _class("\n\r", negated=True)
"""The rest of a line."""
XML_TEXT = _class("<\n\r", negated=True)
"""An XML element's text, up to its end tag."""
XML_NAME = _class(_ALNUM_CHARS + "_-.:")
"""An XML element's name."""
CODE = _class(_WHITESPACE + "@", negated=True)
"""A code token's value: a word up to a blank, or to the `@` the userinfo rules show a host after."""
SEGMENT = _class("/?#" + _WHITESPACE, negated=True)
"""The rest of a URL path segment."""
PEM_LABEL = _class(_ALNUM_CHARS + " _-")
"""An RFC 7468 label: letters, digits, spaces and single hyphens, `_` among them for a vendor's own label."""
_PEM_WINDOW = 100
"""How far after `-----BEGIN` a private key's label may name `PRIVATE KEY`: longer than any label RFC 7468 or
RFC 4880 defines, and a bound, so reading the labels is linear."""
_DASH = _class("-")
_WORD_CHARS = frozenset(_ALNUM_CHARS + "_")
_KEY_TAIL = 32
"""The most name characters a key may hold after its needle, blanks before its operator aside."""
_GAP = 5
"""The most quotes or brackets between a key and its operator, or `=` between the operator and the value; blanks
there are not counted."""
_CLOSERS = frozenset("\"'`])")
"""What may close a key: its quote, the bracket or parenthesis of `env["KEY"]` or `getenv("KEY")`."""
_OPENERS = frozenset("=")
"""What may come between the operator and the value: the second `=` of a comparison's `==`."""
_QUOTES = frozenset("\"'`")
_QUOTE_STOPS = {quote: re.compile(f"[\\\\{quote}]") for quote in _QUOTES}
"""For each quote, the one-character class of what can end or escape a value it opens."""
_OPERATORS = (":::=", "::=", ":=", "?=", "+=", "=>", "||", "=", ":", ">", ",")
"""What sets a key apart from its value, a longer one before any it starts with: shell, INI, TOML and HCL `=`;
YAML, JSON and an HTTP header's `:`; make's `:=`, `::=`, `:::=`, `?=` and `+=`; PHP's and Ruby's `=>`; a JavaScript
default's `||`; an XML element's `>`; a call's or a tuple's `,` (`setenv("KEY", value)`)."""
_UNQUOTED = {">": XML_TEXT, "||": CODE, ",": CODE}
"""Where an unquoted value ends after an operator, when it is not at the end of its line: an XML element's text
at its end tag, a JavaScript default's or a call's argument at a blank."""
_BLOCK = re.compile(r"[|>][-+0-9]{0,2}[ \t]*")
"""A YAML block scalar's header (YAML 1.2, 8.1.1): `|` or `>`, a chomping and an indentation indicator."""
_BLOCK_HEADER = 16
"""The longest line `_BLOCK` is tried on, so trying it is bounded."""
_ORDINARY = frozenset(
    "monkey donkey turkey turnkey hockey jockey whiskey lackey malarkey capital capitol rapid therapist escapist"
    " sapient tapir okapi inaccessible incredible accredited obsession possession global globe blob slob betsy"
    " nonlinear bilinear".split()
)
"""Ordinary words that hold a secret word or a vendor's name inside them, not at their start: a key named by one
(with or without a plural `s`) names no secret. Any other word that holds one still does, so `dbpassword` and
`masterkey` are keys."""
_LONGEST_ORDINARY = max(len(word) for word in _ORDINARY) + 1
_SCHEMES = frozenset(
    "basic bearer digest hoba mutual negotiate oauth scram-sha-1 scram-sha-256 vapid token aws4-hmac-sha256".split()
)
"""The `Authorization` schemes the credential follows: IANA's HTTP authentication scheme registry, GitHub's
`token` and AWS Signature Version 4's `AWS4-HMAC-SHA256`. The credential is the rest of the header's value, a
Digest or AWS parameter list whole; with any other first word, that word is the credential's start."""
_LONGEST_SCHEME = max(len(scheme) for scheme in _SCHEMES)

_LOOKALIKES = dict(
    zip(
        "\u0430\u0432\u0435\u043a\u043c\u043d\u043e\u0440\u0441\u0442\u0443\u0445\u0455\u0456\u0458\u04bb\u0501"
        "\u051b\u051d\u03b1\u03b2\u03b5\u03b6\u03b7\u03b9\u03ba\u03bd\u03bf\u03c1\u03c4\u03c5\u03c7\u0397\u039c"
        "\u039d\u03a5\u0131\u0251\u0261",
        "abekmhopctyxsijhdqwabezhikvoptuxhmnyiag",
        strict=True,
    )
)
"""Letters drawn as an ASCII letter, and that letter: Cyrillic small a, ve, ie, ka, em, en, o, er, es, te, u, ha,
dze, the Ukrainian i, je, shha, komi de, qa and we; Greek small alpha, beta, epsilon, zeta, eta, iota, kappa, nu,
omicron, rho, tau, upsilon and chi, and the capitals eta, mu, nu and upsilon, whose small letter is drawn
otherwise; Latin small dotless i, alpha and script g. A capital not listed folds to its small letter first."""


def _folded(char: str) -> str:
    """The one character `char` matches as: ASCII lower-cased; a lookalike as its letter; else its compatibility
    decomposition without accents, case-folded, when that is one character; else `char` itself."""
    if char.isascii():
        return char.lower()
    if char in _LOOKALIKES:
        return _LOOKALIKES[char]
    parts = unicodedata.normalize("NFKD", char)
    base = "".join(part for part in parts if not unicodedata.combining(part)).casefold()
    return _LOOKALIKES.get(base, base) if len(base) == 1 else char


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
    name and the needles are compared in it."""
    return text.translate(_FOLD)


VENDOR_LEAST = 12
"""The shortest value a key named after a vendor may hold and still be redacted: below the shortest key or id
any of those vendors issues."""


def _b64_lead(text: str, *, fold: bool = False) -> str:
    """The base64 characters `text` alone fixes at the start of any base64 text that starts with it: a vendor
    whose token is base64 of a fixed start shows it this way."""
    raw = text.encode()
    lead = base64.b64encode(raw).decode()[: len(raw) * 8 // 6]
    return lead.lower() if fold else lead


class Scan:
    """One text, its ASCII-folded copy, the run tables built for it so far, and the work done on it."""

    def __init__(self, text: str) -> None:
        self.text = text
        self.folded = fold(text)
        self.work = 0
        self._ends: dict[CharClass, list[int]] = {}
        self._starts: dict[CharClass, list[int]] = {}
        self._next: dict[tuple[str, bool], Span] = {}
        self._closes: dict[int, int] = {}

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

    def _tables(self, cls: CharClass) -> tuple[list[int], list[int]]:
        ends = self._ends.get(cls)
        if ends is None:
            size = len(self.text)
            ends, starts = list(range(size + 1)), list(range(size + 1))
            for run in cls.pattern.finditer(self.text):
                begin, end = run.span()
                ends[begin:end] = [end] * (end - begin)
                starts[begin + 1 : end + 1] = [begin] * (end - begin)
            self.work += 2 * size
            self._ends[cls], self._starts[cls] = ends, starts
        return ends, self._starts[cls]

    def run_end(self, cls: CharClass, at: int) -> int:
        """The end of the run of `cls` that starts at `at`; `at` when none does."""
        self.work += 1
        return self._tables(cls)[0][at]

    def run_start(self, cls: CharClass, end: int) -> int:
        """The start of the run of `cls` that holds the character before `end`; `end` when none does."""
        self.work += 1
        return self._tables(cls)[1][end]

    def runs(self, cls: CharClass) -> Iterator[Span]:
        """Each maximal run of `cls`."""
        self.work += len(self.text)
        for run in cls.pattern.finditer(self.text):
            yield run.span()

    def skip(self, at: int, chars: frozenset[str], limit: int) -> int:
        """`at`, moved past at most `limit` characters of `chars`."""
        end = min(len(self.text), at + limit)
        while at < end and self.text[at] in chars:
            at += 1
        self.work += limit
        return at

    def word_before(self, at: int) -> bool:
        return at > 0 and self.text[at - 1] in _WORD_CHARS

    def quoted_end(self, opening: int) -> int:
        """Where the value the quote at `opening` opens ends: at the same quote, a backslash escaping the character
        after it; at the end of the text when it never closes. Read once per opening quote."""
        end = self._closes.get(opening)
        if end is None:
            stops = _QUOTE_STOPS[self.text[opening]]
            at = opening + 1
            while (stop := stops.search(self.text, at)) is not None and stop.group() == "\\":
                at = stop.start() + 2
            end = len(self.text) if stop is None else stop.start()
            self._closes[opening] = end
            self.work += end - opening
        return end

    def gap(self, at: int, chars: frozenset[str]) -> int:
        """`at`, moved past any whitespace, and past at most `_GAP` of `chars` among it."""
        for _ in range(_GAP):
            at = self.run_end(SPACE, at)
            if self.text[at : at + 1] not in chars:
                return at
            at += 1
        return self.run_end(SPACE, at)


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


def _assigned(scan: Scan, start: int, end: int) -> tuple[int, CharClass] | None:
    """Where the value starts, and the class an unquoted one is a run of, when the key whose needle is at
    `start:end` goes on for at most `_KEY_TAIL` name characters (blanks before the operator aside), then whitespace
    and at most `_GAP` closers, an operator, and whitespace and at most `_GAP` openers. None otherwise, or when the
    operator is a URL's `://`, or the value starts with the `@` that ends a URL's or SCP form's userinfo."""
    name_end = scan.run_end(KEY_NAME, end)
    if scan.run_start(BLANK, name_end) - end > _KEY_TAIL:
        return None
    at = scan.gap(name_end, _CLOSERS)
    operator = next((op for op in _OPERATORS if scan.text.startswith(op, at)), None)
    if operator is None or scan.text.startswith("://", at):
        return None
    value = scan.gap(at + len(operator), _OPENERS)
    if scan.text.startswith("@", value):
        return None
    if operator == ">" and not scan.text.endswith("<", 0, scan.run_start(XML_NAME, start)):
        return value, CODE  # a comparison's or a redirect's `>`, not an XML element's
    return value, _UNQUOTED.get(operator, LINE)


def _value(scan: Scan, start: int, unquoted: CharClass) -> Span | None:
    """The whole value that starts at `start`: inside its quotes when quoted; the rest of the text after a YAML
    block scalar's indicator (`|`, `>-`, `|2`, ...), which its lines follow; else the run of `unquoted` there.
    None at the end of the text."""
    if start >= len(scan.text):
        return None
    if scan.text[start] in _QUOTES:
        return start + 1, scan.quoted_end(start)
    end = scan.run_end(unquoted, start)
    if end - start <= _BLOCK_HEADER and _BLOCK.fullmatch(scan.text, start, end):
        return start, len(scan.text)
    return start, end


def _ordinary(scan: Scan, start: int, end: int) -> bool:
    """Whether the needle at `start:end` lies inside one of the `_ORDINARY` words, the whole run of letters."""
    first, last = scan.run_start(LETTERS, start), scan.run_end(LETTERS, end)
    if last - first > _LONGEST_ORDINARY:
        return False
    word = scan.folded[first:last]
    return word in _ORDINARY or word.removesuffix("s") in _ORDINARY


@dataclass(frozen=True, slots=True)
class Assign:
    """The whole value of a key that holds one of `needles` (in any case, not inside an `_ORDINARY` word), when it
    is at least `least` characters long."""

    ids: tuple[str, ...]
    needles: tuple[str, ...]
    least: int

    def spans(self, scan: Scan) -> Iterator[Span]:
        for needle in self.needles:
            for at in scan.occurrences(needle, True):
                if _ordinary(scan, at, at + len(needle)):
                    continue
                found = _assigned(scan, at, at + len(needle))
                value = None if found is None else _value(scan, *found)
                if value is not None and value[1] - value[0] >= self.least:
                    yield value


@dataclass(frozen=True, slots=True)
class Authorization:
    """An `Authorization` or `Proxy-Authorization` header's credential (RFC 9110): the rest of the header's value
    after a known scheme and its blanks, a Digest parameter list whole (RFC 7616); with any other first word, the
    whole value."""

    ids: tuple[str, ...]
    needles: tuple[str, ...] = ("authorization",)

    def spans(self, scan: Scan) -> Iterator[Span]:
        for at in scan.occurrences(self.needles[0], True):
            found = _assigned(scan, at, at + len(self.needles[0]))
            value = None if found is None else _value(scan, *found)
            if value is None:
                continue
            start, end = value
            first = scan.run_end(VALUE, start)
            if 0 < first - start <= _LONGEST_SCHEME and scan.folded[start:first] in _SCHEMES:
                start = scan.run_end(SPACE, first)
            if end > start:
                yield start, end


@dataclass(frozen=True, slots=True)
class PrivateKey:
    """A private key's body: after its `-----BEGIN <label>-----` line, whose label holds `PRIVATE KEY` (RFC 7468's
    `PRIVATE KEY`, `RSA PRIVATE KEY`, `ENCRYPTED PRIVATE KEY`, ...; RFC 4880's `PGP PRIVATE KEY BLOCK`), up to
    its `-----END`, or to the end of the text when it has none. A header cut short of its closing dashes still
    counts. The label is read within `_PEM_WINDOW`, so reading the labels is linear."""

    ids: tuple[str, ...]
    needles: tuple[str, ...] = ("-----begin", "private key", "-----end")

    def spans(self, scan: Scan) -> Iterator[Span]:
        begin, label, footer = self.needles
        for at in scan.occurrences(begin, True):
            start = at + len(begin)
            window = min(scan.run_end(PEM_LABEL, start), start + _PEM_WINDOW + len(label))
            scan.work += window - start
            found = scan.folded.find(label, start, window)
            if found < 0:
                continue  # no label, or one that names no private key
            rest = found + len(label)
            if scan.folded.startswith(" block", rest):
                rest += len(" block")
            body = scan.run_end(_DASH, rest)
            stop = scan.next(footer, body, True)
            stop = len(scan.text) if stop < 0 else stop
            if stop > body:
                yield body, stop


@dataclass(frozen=True, slots=True)
class KubernetesSecret:
    """In a text that holds a Kubernetes `kind: Secret`, everything after its first `data:` or `stringData:`."""

    ids: tuple[str, ...]
    needles: tuple[str, ...] = ("kind:", "secret", "data:")

    def spans(self, scan: Scan) -> Iterator[Span]:
        kind, secret, data = self.needles
        if not any(self._secret(scan, at + len(kind), secret) for at in scan.occurrences(kind, True)):
            return
        for at in scan.occurrences(data, True):
            plain = not scan.word_before(at) or scan.folded.endswith("string", 0, at)
            if plain and at + len(data) < len(scan.text):
                yield at + len(data), len(scan.text)
                return

    @staticmethod
    def _secret(scan: Scan, at: int, secret: str) -> bool:
        at = scan.skip(scan.run_end(BLANK, at), frozenset("'\""), 1)
        end = at + len(secret)
        return scan.folded.startswith(secret, at) and (
            end >= len(scan.text) or scan.text[end] not in _WORD_CHARS
        )


@dataclass(frozen=True, slots=True)
class NugetCredential:
    """The `value` of a NuGet `packageSourceCredentials` entry whose `key` names the secret (NuGet's
    `nuget.config` reference: `<add key="ClearTextPassword" value="..." />`, or its encrypted `Password`)."""

    ids: tuple[str, ...]
    needles: tuple[str, ...] = ("<add key=",)
    names: frozenset[str] = field(default=frozenset(("password", "cleartextpassword")))

    def spans(self, scan: Scan) -> Iterator[Span]:
        for at in scan.occurrences(self.needles[0], True):
            at = scan.skip(at + len(self.needles[0]), frozenset("'\""), 1)
            name_end = scan.run_end(WORD, at)
            if scan.folded[at:name_end] not in self.names:
                continue
            at = scan.run_end(SPACE, scan.skip(name_end, frozenset("'\""), 1))
            if not scan.folded.startswith("value=", at):
                continue
            at += len("value=")
            quote = scan.text[at : at + 1]
            if quote not in ("'", '"'):
                continue
            close = scan.text.find(quote, at + 1)
            close = len(scan.text) if close < 0 else close
            scan.work += close - at
            if close > at + 1:
                yield at + 1, close


@dataclass(frozen=True, slots=True)
class CurlUser:
    """A curl `-u` or `--user` option's `user:secret` (curl's manual: `-u, --user <user:password>`), after `=` or
    blanks, quoted or not."""

    ids: tuple[str, ...]
    needles: tuple[str, ...] = ("-u", "--user")

    def spans(self, scan: Scan) -> Iterator[Span]:
        text = scan.text
        for needle in self.needles:
            for at in scan.occurrences(needle, False):
                if at > 0 and text[at - 1] not in _WHITESPACE:
                    continue
                at += len(needle)
                at = at + 1 if text.startswith("=", at) else scan.run_end(BLANK, at)
                start, end = self._value(scan, at)
                scan.work += end - start
                if ":" in text[start:end]:
                    yield start, end

    @staticmethod
    def _value(scan: Scan, at: int) -> Span:
        quote = scan.text[at : at + 1]
        if quote not in ("'", '"'):
            return at, scan.run_end(NONSPACE, at)
        close = scan.text.find(quote, at + 1)
        return at + 1, len(scan.text) if close < 0 else close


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
    """How a key spells each vendor name: a name of two or more words also with `_` or `-` between them, or
    none (`new relic`: `newrelic`, `new_relic`, `new-relic`)."""
    return tuple(dict.fromkeys(sep.join(name.split()) for name in names for sep in ("", "_", "-")))


def _vendor(ids: str, *names: str, least: int = VENDOR_LEAST) -> Assign:
    """A key set under a vendor's name, for a vendor that issues its key with no prefix of its own."""
    return Assign(tuple(ids.split()), _names(*names), least)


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

_KEY_VALUES: tuple[Rule, ...] = (
    # A key that names a secret, in a config file, an environment, a header or code: `SECRET=...`,
    # `api_key: ...`, `X-Api-Key: ...`, `"token" => "..."`, `<secret>...`; floor 8.
    Assign(
        ("generic-api-key", "freemius-secret-key", "hashicorp-tf-password", "curl-auth-header"),
        (*_SECRET_WORDS, "session", "signature", "cookie"),
        8,
    ),
    # Sidekiq gem source credential in Bundler's config: `BUNDLE_GEMS__CONTRIBSYS__COM` or
    # `BUNDLE_ENTERPRISE__CONTRIBSYS__COM` = `<8 hex>:<8 hex>`.
    Assign(("sidekiq-secret",), ("contribsys__com",), 17),
    # Telegram Bot API token, under its vendor's name: `<bot id>:<35 base64url>`.
    _vendor("telegram-bot-api-token", "telegram"),
    # Telegram Bot API token, bare (Telegram's Bot API manual: `123456:ABC-DEF1234ghIkl-zyx57W2v1u123ew11`): a
    # bot id of digits, `:` (or `%3A` in a URL), then base64url; floors 5 and 34, the manual's sample's lengths
    # or less.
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
    # Vendors that issue a key or a client id and secret with no prefix of their own: the value of a key whose
    # name holds the vendor's name (`ALGOLIA_API_KEY=...`, `datadog: {api_key: ...}`), at least `VENDOR_LEAST`
    # characters.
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
    _vendor("droneci-access-token", "drone"),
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
    _vendor("sumologic-access-id sumologic-access-token", "sumo"),
    _vendor("travisci-access-token", "travis"),
    _vendor("twitch-api-token", "twitch"),
    _vendor("typeform-api-token", "typeform"),
    _vendor("yandex-api-key yandex-access-token yandex-aws-access-token", "yandex"),
    _vendor("zendesk-secret-key", "zendesk"),
)
"""Vendor keys set under the vendor's name."""

_STRUCTURED: tuple[Rule, ...] = (
    # RFC 9110 `Authorization: <scheme> <credentials>`, and `Proxy-Authorization`.
    Authorization(("curl-auth-header",)),
    # RFC 6750 `Bearer <b64token>`, wherever it is written, of any length.
    Token(("curl-auth-header",), ("bearer",), (_r(BLANK, 1), _r(VALUE, 1)), fold=True, bounded=True, keep=1),
    # curl's `-u`/`--user <user:secret>`.
    CurlUser(("curl-auth-user",)),
    # RFC 7468 and RFC 4880 private keys.
    PrivateKey(("private-key",)),
    # A Kubernetes Secret manifest's `data:` or `stringData:`.
    KubernetesSecret(("kubernetes-secret-yaml",)),
    # A `nuget.config` source credential.
    NugetCredential(("nuget-config-password",)),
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
