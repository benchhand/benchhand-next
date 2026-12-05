# SPDX-FileCopyrightText: 2026 Sjors Robroek
# SPDX-FileCopyrightText: 2019 Zachary Rice
#
# SPDX-License-Identifier: MPL-2.0 AND MIT

"""The credential forms a storage finding or a storage log line may not carry, beyond a URL's userinfo, query and
fragment (spec 003, FR-065; CWE-532).

Third-party notice: the rule ids of `RULES` and `NOT_COVERED`, and the keywords, prefixes and lengths each row
holds, are taken from gitleaks' default rule set (gitleaks 8.30.1, `config/gitleaks.toml`,
https://github.com/gitleaks/gitleaks), Copyright (c) 2019 Zachary Rice, under the MIT License
(LICENSES/MIT.txt; NOTICE). None of its regular expressions is copied: each row is written here as code.

`find` returns the spans of `text` that hold a credential: an API key or token in its provider's public format
(a fixed prefix, an infix or a suffix, and a length), the value of a `key=value` or `key: value` pair whose key
names a secret or a provider, an `Authorization` header's credential, a bearer token, a `curl -u` user and
password, the body of a private key after its `-----BEGIN ... PRIVATE KEY-----` header, a Kubernetes secret's
`data:` and a NuGet password. `storage.privacy.redacted` replaces each span on top of its URL rules.

Coverage: each row of `RULES` names the ids of gitleaks' default rule set (the version `mise.toml` pins) whose
credential form it removes; `NOT_COVERED` names the one id no row covers, with its reason. Each row's form is
written here from the provider's public token format, as the most-redacting shape that still holds the form:
a run takes every following character of its class, not only the format's exact length, so a longer token goes
too; a row asks for no entropy, no stop word and no file name; a `key=value` row redacts any value at least as
long as the shortest one its provider issues.

Linear time: no row is a regular expression. Each row finds its fixed needles with `str.find`, then reads a run
of one character class by a lookup in a table built once per class and text, from one pass of a single-class
pattern, which can't backtrack; every other step reads a bounded number of characters. So a row's work is
linear in the text, whatever it holds: `Found.work` counts it, and the tests bound it.

The text is the original line, before any URL rule or escape, so a span refers to the line's own offsets.
"""

from __future__ import annotations

import re
import string
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from typing import Protocol

__all__ = ["NOT_COVERED", "RULES", "Found", "Match", "Rule", "find"]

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
UPPER_ALNUM = _class(string.ascii_uppercase + string.digits)
DIGITS = _class(string.digits)
HEX = _class(string.hexdigits)
HEX_COLON = _class(string.hexdigits + ":")
WORD = _class(_ALNUM_CHARS + "_-")
TOKEN = _class(_ALNUM_CHARS + "_-.")
TOKEN_EQ = _class(_ALNUM_CHARS + "_-.=")
B64 = _class(_ALNUM_CHARS + "+/=")
B64URL = _class(_ALNUM_CHARS + "_-+/=")
B64ALL = _class(_ALNUM_CHARS + "_-+/=.")
B64JWT = _class(_ALNUM_CHARS + "_-+/=\\")
JWT = _class(_ALNUM_CHARS + "_-/\\")
JWT_TAIL = _class(_ALNUM_CHARS + "_-/\\.=")
AZURE = _class(_ALNUM_CHARS + "_~.-")
WEBHOOK = _class(_ALNUM_CHARS + "_-@/")
VALUE = _class(_ALNUM_CHARS + "_-.=+/~:%")
"""An `Authorization` or bearer credential: what a token, a base64 text or a provider's key is written in; never a
space, quote or `@`."""
ASSIGNED = _class(_ALNUM_CHARS + "_-.=+/")
"""A `key=value` value: a word, a token or a base64 text."""
ASSIGNED_FIRST = _class(_ALNUM_CHARS + "_-.=")
"""What a `key=value` value starts with, so a path or a URL's `//` is no value."""
IDENT = _class(_ALNUM_CHARS + "_-. \t")
BLANK = _class(" \t")
SPACE = _class(_WHITESPACE)
NONSPACE = _class(_WHITESPACE, negated=True)
PEM_LABEL = _class(_ALNUM_CHARS + " _-")
_WORD_CHARS = frozenset(_ALNUM_CHARS + "_")
_QUOTES_AND_SPACE = frozenset("'\"" + _WHITESPACE)
_VALUE_OPENERS = frozenset("`'\"=" + _WHITESPACE)
_OPERATORS = (":::=", "::=", ":=", "||", "=>", "?=", "=", ">", ":", ",")
"""What sets a key apart from its value, the longer first."""
_SCHEMES = frozenset(("basic", "bearer", "token", "api-token"))
"""The `Authorization` schemes whose next word is the credential."""
_ASCII_LOWER = str.maketrans(string.ascii_uppercase, string.ascii_lowercase)
_LONGEST_SCHEME = max(len(scheme) for scheme in _SCHEMES)
_BEDROCK_SHORT_LIVED = "bedrock-api-key-" + "YmVkcm9jay5hbWF6b25hd3MuY29t"
"""A short-lived Bedrock key's fixed start, the base64 of its service's host (joined here, so no source line holds
it whole)."""


class Scan:
    """One text, its ASCII-folded copy, the run tables built for it so far, and the work done on it."""

    def __init__(self, text: str) -> None:
        self.text = text
        self.folded = text.translate(_ASCII_LOWER)  # one character for one, unlike `str.lower`
        self.work = 0
        self._ends: dict[CharClass, list[int]] = {}
        self._starts: dict[CharClass, list[int]] = {}
        self._next: dict[tuple[str, bool], Span] = {}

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


def _assigned(scan: Scan, at: int) -> int | None:
    """Where the value starts, when a key that ends at `at` (plus up to 20 more name characters) is followed by
    up to three quotes or spaces, an operator and up to five quotes, spaces or `=`; None otherwise."""
    name_end = scan.run_end(IDENT, at)
    if name_end - at > 23:  # 20 name characters, and up to three spaces or tabs before the operator
        return None
    at = scan.skip(name_end, _QUOTES_AND_SPACE, 3)
    operator = next((op for op in _OPERATORS if scan.text.startswith(op, at)), None)
    if operator is None:
        return None
    return scan.skip(at + len(operator), _VALUE_OPENERS, 5)


@dataclass(frozen=True, slots=True)
class Assign:
    """The value of a key that holds one of `needles` (in any case): at least `least` characters of `value`, the
    first of them one of `first`."""

    ids: tuple[str, ...]
    needles: tuple[str, ...]
    least: int
    value: CharClass = ASSIGNED
    first: CharClass = ASSIGNED_FIRST

    def spans(self, scan: Scan) -> Iterator[Span]:
        for needle in self.needles:
            for at in scan.occurrences(needle, True):
                start = _assigned(scan, at + len(needle))
                if start is None or scan.text[start : start + 1] not in self.first.chars:
                    continue
                end = scan.run_end(self.value, start)
                if end - start >= self.least:
                    yield start, end


@dataclass(frozen=True, slots=True)
class Authorization:
    """An `Authorization` header's credential: the word after a known scheme, or else the first word and the
    one after it."""

    ids: tuple[str, ...]
    needles: tuple[str, ...] = ("authorization",)

    def spans(self, scan: Scan) -> Iterator[Span]:
        for at in scan.occurrences(self.needles[0], True):
            start = _assigned(scan, at + len(self.needles[0]))
            if start is None:
                continue
            first = scan.run_end(VALUE, start)
            if first == start:
                continue
            after = scan.run_end(BLANK, first)
            second = scan.run_end(VALUE, after) if after > first else after
            if first - start > _LONGEST_SCHEME or scan.folded[start:first] not in _SCHEMES:
                yield start, first
            if second > after:
                yield after, second


@dataclass(frozen=True, slots=True)
class PrivateKey:
    """A private key's body: from the end of its `-----BEGIN ... PRIVATE KEY-----` header to its `-----END`, or
    to the end of the text when it has none."""

    ids: tuple[str, ...]
    needles: tuple[str, ...] = ("-----begin", "private key", "-----end")

    def spans(self, scan: Scan) -> Iterator[Span]:
        begin, label, footer = self.needles
        for at in scan.occurrences(begin, True):
            start = at + len(begin)
            found = scan.folded.find(label, start, start + 100 + len(label))
            scan.work += 100 + len(label)
            if found < 0 or scan.run_end(PEM_LABEL, start) < found:
                continue
            end = found + len(label)
            if scan.folded.startswith(" block", end):
                end += len(" block")
            end = scan.skip(end, frozenset("-"), 5)
            stop = scan.next(footer, end, True)
            stop = len(scan.text) if stop < 0 else stop
            if stop > end:
                yield end, stop


@dataclass(frozen=True, slots=True)
class KubernetesSecret:
    """In a text that holds `kind: Secret`, everything after its first `data:`."""

    ids: tuple[str, ...]
    needles: tuple[str, ...] = ("kind:", "secret", "data:")

    def spans(self, scan: Scan) -> Iterator[Span]:
        kind, secret, data = self.needles
        if not any(self._secret(scan, at + len(kind), secret) for at in scan.occurrences(kind, True)):
            return
        for at in scan.occurrences(data, True):
            if not scan.word_before(at) and at + len(data) < len(scan.text):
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
class NugetPassword:
    """The `value` of a NuGet `<add key="Password" ...>` or `ClearTextPassword` entry."""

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
    """A `-u` or `--user` option's `user:password`, after whitespace, quoted or not."""

    ids: tuple[str, ...]
    needles: tuple[str, ...] = ("-u", "--user")

    def spans(self, scan: Scan) -> Iterator[Span]:
        text = scan.text
        for needle in self.needles:
            for at in scan.occurrences(needle, False):
                if at > 0 and text[at - 1] not in _WHITESPACE:
                    continue
                at += len(needle)
                at = at + 1 if text.startswith("=", at) else scan.skip(at, BLANK.chars, 5)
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


def _tok(ids: str, needles: tuple[str, ...], *parts: Part) -> Token:
    return Token(tuple(ids.split()), needles, parts)


def _word(ids: str, needles: tuple[str, ...], *parts: Part) -> Token:
    """A token whose needle starts a word."""
    return Token(tuple(ids.split()), needles, parts, bounded=True)


def _folded(ids: str, needles: tuple[str, ...], *parts: Part, bounded: bool = False) -> Token:
    return Token(tuple(ids.split()), needles, parts, fold=True, bounded=bounded)


def _kv(
    ids: str,
    needles: tuple[str, ...],
    least: int,
    value: CharClass = ASSIGNED,
    first: CharClass = ASSIGNED_FIRST,
) -> Assign:
    return Assign(tuple(ids.split()), needles, least, value, first)


_COLON = _class(_ALNUM_CHARS + "_-.=+/:")
_PERCENT = _class(_ALNUM_CHARS + "_-.=+/%")


def _r(cls: CharClass, least: int) -> Run:
    return Run(cls, least)


_TOKENS: tuple[Rule, ...] = (
    _word("1password-secret-key", ("A3-",), _r(WORD, 36)),
    _tok("1password-service-account-token", ("ops_eyJ",), _r(B64, 250)),
    _word("adobe-client-secret", ("p8e-",), _r(ALNUM, 32)),
    _tok("age-secret-key", ("AGE-SECRET-KEY-1",), _r(UPPER_ALNUM, 58)),
    _word("airtable-personnal-access-token", ("pat",), _r(ALNUM, 14), ".", _r(HEX, 64)),
    _word("alibaba-access-key-id", ("LTAI",), _r(ALNUM, 20)),
    _word("anthropic-admin-api-key", ("sk-ant-admin01-",), _r(WORD, 95)),
    _word("anthropic-api-key", ("sk-ant-api03-",), _r(WORD, 95)),
    _word("artifactory-api-key", ("AKCp",), _r(ALNUM, 69)),
    _word("artifactory-reference-token", ("cmVmd",), _r(ALNUM, 59)),
    _word("atlassian-api-token", ("ATATT3",), _r(B64URL, 186)),
    _word(
        "authress-service-client-access-key",
        ("sc_", "ext_", "scauth_", "authress_"),
        *(_r(ALNUM, 5), ".", _r(ALNUM, 4), ".acc", _r(WORD, 11), ".", _r(B64URL, 30)),
    ),
    _word("aws-access-token", ("AKIA", "ASIA", "ABIA", "ACCA", "A3T"), _r(UPPER_ALNUM, 16)),
    _word("aws-amazon-bedrock-api-key-long-lived", ("ABSK",), _r(B64, 109)),
    Token(
        ("aws-amazon-bedrock-api-key-short-lived",),
        (_BEDROCK_SHORT_LIVED,),
        (),
        tail=B64ALL,
    ),
    _word("clickhouse-cloud-api-secret-key", ("4b1d",), _r(ALNUM, 38)),
    _folded("clojars-api-token", ("clojars_",), _r(ALNUM, 60)),
    _word("cloudflare-origin-ca-key", ("v1.0-",), _r(HEX, 24), "-", _r(HEX, 146)),
    Token(("databricks-api-token",), ("dapi",), (_r(HEX, 32),), bounded=True, tail=WORD),
    _word("digitalocean-access-token", ("doo_v1_",), _r(HEX, 64)),
    _word("digitalocean-pat", ("dop_v1_",), _r(HEX, 64)),
    _folded("digitalocean-refresh-token", ("dor_v1_",), _r(HEX, 64), bounded=True),
    _tok("doppler-api-token", ("dp.pt.",), _r(ALNUM, 43)),
    _tok("duffel-api-token", ("duffel_test_", "duffel_live_"), _r(B64URL, 43)),
    _tok("dynatrace-api-token", ("dt0c01.",), _r(ALNUM, 24), ".", _r(ALNUM, 64)),
    _word("easypost-api-token", ("EZAK",), _r(ALNUM, 54)),
    _word("easypost-test-api-token", ("EZTK",), _r(ALNUM, 54)),
    _word("facebook-page-access-token", ("EAAM", "EAAC"), _r(ALNUM, 100)),
    _tok("flutterwave-encryption-key flutterwave-secret-key", ("FLWSECK_TEST-",), _r(WORD, 12)),
    _tok("flutterwave-public-key", ("FLWPUBK_TEST-",), _r(WORD, 32)),
    _word("flyio-access-token", ("fo1_",), _r(WORD, 43)),
    _word("flyio-access-token", ("fm1a_", "fm1r_", "fm2_"), _r(B64, 100)),
    _folded("frameio-api-token", ("fio-u-",), _r(B64URL, 64)),
    _word("gcp-api-key", ("AIza",), _r(WORD, 35)),
    _tok("github-app-token", ("ghu_", "ghs_"), _r(ALNUM, 36)),
    _tok("github-fine-grained-pat", ("github_pat_",), _r(WORD, 82)),
    _tok("github-oauth", ("gho_",), _r(ALNUM, 36)),
    _tok("github-pat", ("ghp_",), _r(ALNUM, 36)),
    _tok("github-refresh-token", ("ghr_",), _r(ALNUM, 36)),
    _tok("gitlab-cicd-job-token", ("glcbt-",), _r(WORD, 22)),
    _tok("gitlab-deploy-token", ("gldt-",), _r(WORD, 20)),
    _tok("gitlab-feature-flag-client-token", ("glffct-",), _r(WORD, 20)),
    _tok("gitlab-feed-token", ("glft-",), _r(WORD, 20)),
    _tok("gitlab-incoming-mail-token", ("glimt-",), _r(WORD, 25)),
    _tok("gitlab-kubernetes-agent-token", ("glagent-",), _r(WORD, 50)),
    _tok("gitlab-oauth-app-secret", ("gloas-",), _r(WORD, 64)),
    _tok("gitlab-pat gitlab-pat-routable", ("glpat-",), _r(TOKEN, 20)),
    _tok("gitlab-ptt", ("glptt-",), _r(HEX, 40)),
    _tok("gitlab-rrt", ("GR1348941",), _r(WORD, 20)),
    _tok(
        "gitlab-runner-authentication-token gitlab-runner-authentication-token-routable",
        ("glrt-",),
        _r(TOKEN, 20),
    ),
    _tok("gitlab-scim-token", ("glsoat-",), _r(WORD, 20)),
    _tok("gitlab-session-cookie", ("_gitlab_session=",), _r(ALNUM, 32)),
    _folded("grafana-api-key", ("eyjrijoi",), _r(B64, 70), bounded=True),
    _folded("grafana-cloud-api-token", ("glc_",), _r(B64, 32), bounded=True),
    _folded("grafana-service-account-token", ("glsa_",), _r(ALNUM, 32), "_", _r(HEX, 8), bounded=True),
    _tok("harness-api-key", ("pat.", "sat."), _r(WORD, 22), ".", _r(ALNUM, 24), ".", _r(ALNUM, 20)),
    _word("heroku-api-key-v2", ("HRKU-AA",), _r(WORD, 58)),
    _word("huggingface-access-token", ("hf_",), _r(ALNUM, 34)),
    _word("huggingface-organization-api-token", ("api_org_",), _r(ALNUM, 34)),
    _word("infracost-api-token", ("ico-",), _r(ALNUM, 32)),
    _folded("intra42-client-secret", ("s-s4t2ud-", "s-s4t2af-"), _r(HEX, 64), bounded=True),
    Token(("jwt",), ("ey",), (_r(ALNUM, 17), ".ey", _r(JWT, 17)), bounded=True, tail=JWT_TAIL),
    _word("jwt-base64", ("ZXlK",), _r(B64JWT, 46)),
    _folded("linear-api-key", ("lin_api_",), _r(ALNUM, 40)),
    _tok("microsoft-teams-webhook", ("webhook.office.com/webhookb2/",), _r(WEBHOOK, 73)),
    _word("notion-api-token", ("ntn_",), _r(ALNUM, 46)),
    _folded("npm-access-token", ("npm_",), _r(ALNUM, 36), bounded=True),
    _word("octopus-deploy-api-key", ("API-",), _r(UPPER_ALNUM, 26)),
    _word("openshift-user-token", ("sha256~",), _r(WORD, 43)),
    _word("perplexity-api-key", ("pplx-",), _r(ALNUM, 48)),
    _folded(
        "planetscale-api-token planetscale-oauth-token planetscale-password",
        ("pscale_tkn_", "pscale_oauth_", "pscale_pw_"),
        _r(TOKEN_EQ, 32),
        bounded=True,
    ),
    _word("postman-api-token", ("PMAK-",), _r(HEX, 24), "-", _r(HEX, 34)),
    _word("prefect-api-token", ("pnu_",), _r(ALNUM, 36)),
    _word("pulumi-api-token", ("pul-",), _r(HEX, 40)),
    _tok("pypi-upload-token", ("pypi-AgEIcHlwaS5vcmc",), _r(WORD, 50)),
    _word("readme-api-token", ("rdme_",), _r(ALNUM, 70)),
    _word("rubygems-api-token", ("rubygems_",), _r(HEX, 48)),
    _word("scalingo-api-token", ("tk-us-",), _r(WORD, 48)),
    _word("sendgrid-api-token", ("SG.",), _r(TOKEN_EQ, 66)),
    _word("sendinblue-api-token", ("xkeysib-",), _r(HEX, 64), "-", _r(ALNUM, 16)),
    _word("sentry-org-token", ("sntrys_eyJpYXQiO",), _r(B64, 36)),
    _word("sentry-user-token", ("sntryu_",), _r(HEX, 64)),
    _word("settlemint-application-access-token", ("sm_aat_",), _r(ALNUM, 16)),
    _word("settlemint-personal-access-token", ("sm_pat_",), _r(ALNUM, 16)),
    _word("settlemint-service-access-token", ("sm_sat_",), _r(ALNUM, 16)),
    _word("shippo-api-token", ("shippo_live_", "shippo_test_"), _r(HEX, 40)),
    _tok("shopify-access-token", ("shpat_",), _r(HEX, 32)),
    _tok("shopify-custom-access-token", ("shpca_",), _r(HEX, 32)),
    _tok("shopify-private-app-access-token", ("shppa_",), _r(HEX, 32)),
    _tok("shopify-shared-secret", ("shpss_",), _r(HEX, 32)),
    _folded("slack-app-token", ("xapp-",), _r(WORD, 7)),
    _tok("slack-bot-token slack-legacy-bot-token", ("xoxb-",), _r(WORD, 21)),
    _folded("slack-config-access-token", ("xoxe.xoxb-", "xoxe.xoxp-"), _r(WORD, 165)),
    _folded("slack-config-refresh-token", ("xoxe-",), _r(WORD, 148)),
    _tok("slack-legacy-token", ("xoxo-", "xoxs-"), _r(WORD, 7)),
    _tok("slack-legacy-workspace-token", ("xoxa-", "xoxr-"), _r(WORD, 8)),
    _tok("slack-user-token", ("xoxp-", "xoxe-"), _r(WORD, 61)),
    _tok(
        "slack-webhook-url",
        ("hooks.slack.com/services/", "hooks.slack.com/workflows/", "hooks.slack.com/triggers/"),
        _r(B64, 43),
    ),
    _folded("sourcegraph-access-token", ("sgp_",), _r(WORD, 40), bounded=True),
    _word("square-access-token", ("EAAA", "sq0atp-"), _r(WORD, 22)),
    _word(
        "stripe-access-token",
        ("sk_test_", "sk_live_", "sk_prod_", "rk_test_", "rk_live_", "rk_prod_"),
        _r(ALNUM, 10),
    ),
    _tok("twilio-api-key", ("SK",), _r(HEX, 32)),
    _word("vault-batch-token", ("hvb.",), _r(WORD, 138)),
    _word("vault-service-token", ("hvs.",), _r(WORD, 90)),
    _word("vault-service-token", ("s.",), _r(ALNUM, 24)),
)
"""Tokens in a provider's format, by its prefix."""

_AROUND: tuple[Rule, ...] = (
    Around(("azure-ad-client-secret",), ("Q~",), _r(AZURE, 4), _r(AZURE, 31)),
    Around(("facebook-access-token",), ("|", "%"), _r(DIGITS, 15), _r(WORD, 27)),
    Around(("hashicorp-tf-api-token",), (".atlasv1.",), _r(ALNUM, 14), _r(B64URL, 60)),
    Around(("maxmind-license-key",), ("_mmk",), _r(WORD, 36)),
    Around(("openai-api-key",), ("T3BlbkFJ",), _r(WORD, 20), _r(WORD, 20)),
    Around(
        ("sidekiq-sensitive-url",),
        ("@gems.contribsys.com", "@enterprise.contribsys.com"),
        _r(HEX_COLON, 17),
        fold=True,
    ),
)
"""Tokens in a provider's format, by a marker inside or at the end."""

_ASSIGNED: tuple[Rule, ...] = (
    _kv(
        "generic-api-key freemius-secret-key",
        ("access", "auth", "api", "credential", "creds", "key", "password", "passwd", "secret", "token"),
        10,
    ),
    _kv("hashicorp-tf-password", ("password",), 8),
    _kv("curl-auth-header", ("key", "token"), 8),
    _kv("adafruit-api-key", ("adafruit",), 32),
    _kv("adobe-client-id", ("adobe",), 32),
    _kv("airtable-api-key", ("airtable",), 17),
    _kv("algolia-api-key", ("algolia",), 32),
    _kv("alibaba-secret-key", ("alibaba",), 30),
    _kv("asana-client-id asana-client-secret", ("asana",), 16),
    _kv("atlassian-api-token", ("atlassian", "confluence", "jira"), 24),
    _kv("beamer-api-token", ("beamer",), 46),
    _kv("bitbucket-client-id bitbucket-client-secret", ("bitbucket",), 32),
    _kv("bittrex-access-key bittrex-secret-key", ("bittrex",), 32),
    _kv("cisco-meraki-api-key", ("meraki",), 40),
    _kv("cloudflare-api-key cloudflare-global-api-key", ("cloudflare",), 37),
    _kv("codecov-access-token", ("codecov",), 32),
    _kv("cohere-api-token", ("cohere", "co_api_key"), 40),
    _kv("coinbase-access-token", ("coinbase",), 64),
    _kv("confluent-access-token confluent-secret-key", ("confluent",), 16),
    _kv("contentful-delivery-api-token", ("contentful",), 43),
    _kv("datadog-access-token", ("datadog",), 40),
    _kv("defined-networking-api-token", ("dnkey",), 85),
    _kv("discord-api-token discord-client-id discord-client-secret", ("discord",), 18),
    _kv("droneci-access-token", ("droneci",), 32),
    _kv("dropbox-api-token dropbox-long-lived-api-token dropbox-short-lived-api-token", ("dropbox",), 15),
    _kv("etsy-access-token", ("etsy",), 24),
    _kv("facebook-secret", ("facebook",), 32),
    _kv("fastly-api-token", ("fastly",), 32),
    _kv("finicity-api-token finicity-client-secret", ("finicity",), 20),
    _kv("finnhub-access-token", ("finnhub",), 20),
    _kv("flickr-access-token", ("flickr",), 32),
    _kv("freshbooks-access-token", ("freshbooks",), 64),
    _kv("gitter-access-token", ("gitter",), 40),
    _kv("gocardless-api-token", ("gocardless",), 45),
    _kv("heroku-api-key", ("heroku",), 36),
    _kv("hubspot-api-key", ("hubspot",), 36),
    _kv("intercom-api-key", ("intercom",), 60),
    _kv("jfrog-api-key jfrog-identity-token", ("jfrog", "artifactory", "bintray", "xray"), 64),
    _kv("kraken-access-token", ("kraken",), 80, ASSIGNED, ASSIGNED),
    _kv("kucoin-access-token kucoin-secret-key", ("kucoin",), 24),
    _kv("launchdarkly-access-token", ("launchdarkly",), 40),
    _kv("linear-client-secret", ("linear",), 32),
    _kv("linkedin-client-id linkedin-client-secret", ("linkedin", "linked_in", "linked-in"), 14),
    _kv("lob-api-key lob-pub-api-key", ("lob",), 40),
    _kv("looker-client-id looker-client-secret", ("looker",), 20),
    _kv("mailchimp-api-key", ("mailchimp",), 37),
    _kv("mailgun-private-api-token mailgun-pub-key mailgun-signing-key", ("mailgun",), 36),
    _kv("mapbox-api-token", ("mapbox",), 85),
    _kv("mattermost-access-token", ("mattermost",), 26),
    _kv("messagebird-api-token messagebird-client-id", ("messagebird", "message_bird", "message-bird"), 25),
    _kv("netlify-access-token", ("netlify",), 40),
    _kv(
        "new-relic-browser-api-token new-relic-insert-key new-relic-user-api-id new-relic-user-api-key",
        ("new-relic", "newrelic", "new_relic"),
        24,
    ),
    _kv("nytimes-access-token", ("nytimes", "new-york-times", "newyorktimes"), 32),
    _kv("okta-access-token", ("okta",), 42),
    _kv("plaid-api-token plaid-client-id plaid-secret-key", ("plaid",), 24),
    _kv("privateai-api-token", ("privateai", "private_ai", "private-ai"), 32),
    _kv("rapidapi-access-token", ("rapidapi",), 50),
    _kv("sendbird-access-id sendbird-access-token", ("sendbird",), 36),
    _kv("sentry-access-token", ("sentry",), 64),
    _kv("sidekiq-secret", ("bundle_enterprise__contribsys__com", "bundle_gems__contribsys__com"), 17, _COLON),
    _kv("snyk-api-token", ("snyk",), 36),
    _kv("sonar-api-token", ("sonar",), 40),
    _kv("squarespace-access-token", ("squarespace",), 36),
    _kv("sumologic-access-id sumologic-access-token", ("sumo",), 14),
    _kv("telegram-bot-api-token", ("telegr",), 41, _COLON),
    _kv("travisci-access-token", ("travis",), 22),
    _kv("twitch-api-token", ("twitch",), 30),
    _kv(
        "twitter-access-secret twitter-access-token twitter-api-key twitter-api-secret twitter-bearer-token",
        ("twitter",),
        25,
        _PERCENT,
    ),
    _kv("typeform-api-token", ("typeform",), 63),
    _kv("yandex-access-token yandex-api-key yandex-aws-access-token", ("yandex",), 39),
    _kv("zendesk-secret-key", ("zendesk",), 40),
    Mentioned(("sourcegraph-access-token",), ("sourcegraph",), HEX, 40),
)
"""Values of a key that names a secret or a provider."""

_STRUCTURED: tuple[Rule, ...] = (
    Authorization(("curl-auth-header",)),
    Token(("curl-auth-header",), ("bearer",), (_r(BLANK, 1), _r(VALUE, 8)), fold=True, bounded=True, keep=1),
    CurlUser(("curl-auth-user",)),
    PrivateKey(("private-key",)),
    KubernetesSecret(("kubernetes-secret-yaml",)),
    NugetPassword(("nuget-config-password",)),
)
"""Headers, options and documents that hold a credential."""

RULES: tuple[Rule, ...] = (*_TOKENS, *_AROUND, *_ASSIGNED, *_STRUCTURED)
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
    """Each credential span in `text` that a row of `rules` finds, and the work it took."""
    scan = Scan(text)
    matches = tuple(
        Match(start, end, rule.ids) for rule in rules for start, end in rule.spans(scan) if end > start
    )
    return Found(matches, scan.work)
