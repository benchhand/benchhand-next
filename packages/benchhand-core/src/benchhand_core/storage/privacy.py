# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""What a storage finding or a storage log line may show (spec 003, FR-065; plan-review S5; constitution X;
CWE-117, CWE-532).

- `escaped`: control, format and line-separator characters, lone surrogates and `%` written as `%XX`, so a
  path or a label can't forge a line or hide text. A finding's `path` and `host_path` and every log line take
  it.
- `home_relative`: a host path outside the project shown with `~` for the home folder, for spec 008's
  `host_path`; a path outside the home folder has no display, and its finding names none.
- `redacted`: once a line has a URL start, every `?` or `#` at or after the first one begins a dropped span that
  runs through the next space, wherever any `@` falls; a control character, the tab, the newline, U+0085 and
  U+2028 among them, never ends it. Spaces delimit words; spaces and controls delimit tokens; quotes and
  brackets do not. All drops refer to the original log line and form a union, the most-redacting one winning.
  Every `://` starts a URL. Its scheme is the longest suffix of the preceding run of RFC 3986 scheme
  characters starting with an ASCII letter. Any earlier prefix is plain text. Without a valid suffix, the URL
  still triggers the drops but is shown as the fixed placeholder. Drop everything after the first `://`
  through the last later `@`, even across spaces. Before the first URL, or in a line with no `://`, e-mail
  and SCP-like userinfo is replaced through the last `@` of its token, leaving the `@` as a display marker.
  Write only the scheme, lower-case host (without a trailing dot) and path of what survives of a URL. A valid
  DNS-style name or IP literal is required, except for a hostless `file:` URI. Discard the port. Retain
  surrounding quotes and brackets only on successful validation and only if not already dropped. Malformed
  or ambiguous URL tokens become `[credential removed]`, from the URL start on: the token's text before it is
  kept, with the `@` rule above applied to it. A `file:` path then takes the same home masking as
  other paths. On top of the URL rules, each credential span `storage.credentials` finds in the original line
  (a provider's token, a `key=value` secret, an `Authorization` or bearer header, a private key's body) is
  `[credential removed]`; a URL that holds one shows as the placeholder.
- `home_spellings`, `canonical_home`: the home folder as it is given and as it resolves, so a home reached by a
  link is shown as `~` by either spelling.
- `scrubbed`: a log line by the same rules as a finding: redacted, the home folder shown as `~` in either
  spelling, percent-encoded too, wherever a path starts, a `file:` URI's path included, then escaped. Each name
  and path a storage finding renders takes it too (`storage.paths`, `storage.state`); a host path takes
  `redacted` before `home_relative` shows it under `~` and escapes it.

What this module doesn't do:

It doesn't find a host path other than one under the home folder it is given. Storage's findings name only
project-relative paths and the state subfolder, and storage reads no `.git/config`, so neither reaches a
finding; a log line's caller passes no such value either.
"""

from __future__ import annotations

import os
import re
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass
from ipaddress import IPv4Address, IPv6Address
from pathlib import Path
from string import ascii_letters, digits
from urllib.parse import quote, urlsplit

from benchhand_core.storage import credentials

__all__ = [
    "REDACTED",
    "canonical_home",
    "escaped",
    "home_relative",
    "home_spellings",
    "redacted",
    "scrubbed",
]

REDACTED = "[credential removed]"
"""The fixed placeholder: what replaces an SCP-like form's userinfo, a whole URL not in a known shape, or a
credential."""

_MASK = "\ue000"
"""What a credential's characters are while the URL rules run: no URL holds it, and no rule decides by it. Each run
of it is written as `REDACTED`, one in the line as given too."""
_MASKED_RUN = re.compile(f"{_MASK}+")

_WHITESPACE = " "
"""The one whitespace character: it alone ends a word, and so a dropped query or fragment. A control character,
the tab, the newline, U+0085 and U+2028 among them, never does, nor does any other space character."""
_CONTROLS = "\x00-\x1f\x7f-\x9f\u2028\u2029"
_WORD = re.compile(f"[^{_WHITESPACE}]+")
_TOKEN = re.compile(f"[^{_WHITESPACE}{_CONTROLS}]+")
_QUERY_OR_FRAGMENT = re.compile(r"[?#]")
_MALFORMED_ESCAPE = re.compile(r"\\|%(?![0-9A-Fa-f]{2})")
_OPENERS = "\"'`<([{"
_CLOSERS = "'\")]>}"
_SCHEME_CHARS = frozenset(ascii_letters + digits + "+.-")
_SPECIAL_SCHEMES = frozenset(("http", "https", "ws", "wss", "ftp", "file"))
_RFC_3986 = re.compile(r"(?:[A-Za-z0-9\-._~:/?#\[\]@!$&'()*+,;=]|%[0-9A-Fa-f]{2})*")
_AUTHORITY = re.compile(r"(?:[A-Za-z0-9.-]*|\[[0-9A-Fa-f:.]+\])(?::[0-9]+)?")
_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
# Where a home folder's path may start: a `file:` URI's path start, as `file:`, `file://` or `file://<host>`,
# any case, or after a character no path part holds, the line's start, whitespace, a quote and `=` among them.
_FILE_URI_PATH = r"(?P<uri>[Ff][Ii][Ll][Ee]:(?://[^/]*)?)"
_PATH_START = rf"(?:{_FILE_URI_PATH}|(?<![\w.\-/]))"
_PATH_END = r"(?![\w.\-])"


def escaped(text: str) -> str:
    """`text` with each control, format or line-separator character, such as an escape, a newline or a
    bidirectional override, each lone surrogate, and each `%`, written as the `%XX` escapes of its UTF-8 bytes
    (FR-065). A backslash escape would not do: a `ProjectPath` holds no backslash."""
    return "".join(_escape(char) for char in text)


def _escape(char: str) -> str:
    if char != "%" and unicodedata.category(char) not in ("Cc", "Cf", "Cs", "Zl", "Zp"):
        return char
    return "".join(f"%{byte:02X}" for byte in char.encode("utf-8", "surrogatepass"))


def canonical_home(home: Path) -> Path | None:
    """`home` resolved, every link in it followed; None when it can't be resolved, so no path is shown under it."""
    try:
        return home.resolve()
    except (OSError, RuntimeError):
        return None


def home_spellings(home: Path | None) -> tuple[Path, ...]:
    """The spellings of `home` a text may hold: as given, made absolute, and resolved, the longer first; none for
    no home or a home of `/`, which would show every path."""
    if home is None:
        return ()
    given = Path(os.path.abspath(home))
    found = dict.fromkeys(spelling for spelling in (given, canonical_home(given)) if spelling is not None)
    return tuple(sorted((spelling for spelling in found if spelling.parts[1:]), key=lambda p: -len(str(p))))


def home_relative(path: Path, home: Path | None) -> str | None:
    """`path` as `~` or `~/<below>` when it lies in `home`, escaped; None when there is no home or it lies
    elsewhere, so the caller names no host path at all (FR-065). Both are compared as given: a caller passes
    them resolved alike."""
    if home is None or not home.parts[1:] or not path.is_relative_to(home):
        return None
    below = path.relative_to(home).as_posix()
    return escaped("~" if below == "." else f"~/{below}")


@dataclass(frozen=True, slots=True)
class _Scheme:
    start: int
    end: int
    valid_absolute: bool


@dataclass(frozen=True, slots=True)
class _Token:
    start: int
    end: int
    kept_end: int
    scheme: _Scheme | None
    nested: bool = False


def _scheme_char(char: str) -> bool:
    return char in _SCHEME_CHARS


def _legacy_scheme(text: str, start: int, colon: int) -> bool:
    return text[colon + 1 : colon + 2] in ("/", "\\") or text[start:colon].lower() in _SPECIAL_SCHEMES


def _schemes(text: str, start: int, end: int) -> Iterator[_Scheme]:
    """Find the earliest letter in each run, without rescanning suffixes."""
    run = start
    suffix = None
    for index in range(start, end):
        char = text[index]
        if _scheme_char(char):
            if suffix is None and char in ascii_letters:
                suffix = index
            continue
        if char == ":":
            if text.startswith("://", index, end):
                # Even a missing scheme owns the separator and triggers the drops.
                yield _Scheme(index if suffix is None else suffix, index + 3, suffix is not None)
            elif suffix == run and _legacy_scheme(text, run, index):
                yield _Scheme(run, index + 1, False)
        run = index + 1
        suffix = None


def _tokens(text: str, origin: int) -> Iterator[_Token]:
    """Each token of `text`. From a word's first `?` or `#` at or after `origin`, the line's first URL start, the
    token holding it runs to the word's end and keeps nothing from that mark on; no later token of the word is
    yielded."""
    for word in _WORD.finditer(text):
        start, end = max(word.start(), origin), word.end()
        cut = _QUERY_OR_FRAGMENT.search(text, start, end) if start < end else None
        for token in _TOKEN.finditer(text, *word.span()):
            if cut is not None and cut.start() < token.end():
                yield _token(text, token.start(), end, cut.start())
                break
            yield _token(text, token.start(), token.end(), token.end())


def _token(text: str, start: int, end: int, kept_end: int) -> _Token:
    schemes = _schemes(text, start, kept_end)
    scheme = next(schemes, None)
    nested = scheme is not None and next(schemes, None) is not None
    return _Token(start, end, kept_end, scheme, nested)


def redacted(text: str) -> str:
    """Project URL and userinfo displays from the original line, with overlapping drops taking precedence; then
    every credential span `credentials.find` finds in the original line, on top of them."""
    # The URL rules decide on `text`; what they show they take from `shown`, where each credential character
    # but `@` is the mask, so a URL holding one fails its re-parse and becomes the placeholder.
    shown = _masked(text)
    # A legacy slash/backslash or browser-special prefix can also precede split userinfo.
    # Consume the same envelope, but never promote its post-@ text to a valid URL.
    first = next(_schemes(text, 0, len(text)), None)
    last_at = -1 if first is None else text.rfind("@", first.end)
    tokens = _tokens(text, len(text) if first is None else first.start)
    pieces: list[str] = []
    done = 0
    for token in tokens:
        pieces.append(shown[done : token.start])
        if first is not None and last_at >= first.end and token.start <= first.start < token.end:
            tail = token if last_at < token.end else next(item for item in tokens if last_at < item.end)
            pieces.append(_joined_url(_Line(text, shown), token, first, tail, last_at))
            done = tail.end
        else:
            pieces.append(_ordinary_token(shown, token))
            done = token.end
    pieces.append(shown[done:])
    # Once more on what is shown, so no display the URL rules build, a lower-cased host among them, holds one.
    return _MASKED_RUN.sub(REDACTED, _masked("".join(pieces)))


@dataclass(frozen=True, slots=True)
class _Line:
    text: str  # the original line, which every decision reads
    shown: str  # the line with its credentials masked, which every display takes from


def _masked(text: str) -> str:
    """`text` with each character of a credential span, but `@`, written as the mask. `@` stays, so the userinfo
    rules, which look for the last `@`, drop the same text."""
    spans = credentials.find(text).spans()
    if not spans:
        return text
    pieces: list[str] = []
    done = 0
    for start, end in spans:
        pieces.append(text[done:start])
        pieces.append("".join(char if char == "@" else _MASK for char in text[start:end]))
        done = end
    pieces.append(text[done:])
    return "".join(pieces)


def _masked_prefix(text: str, start: int, end: int) -> str:
    at = text.rfind("@", start, end)
    if at < 0:
        return text[start:end]
    prefix = text[start:at]
    return prefix[: len(prefix) - len(prefix.lstrip(_OPENERS))] + REDACTED + text[at:end]


def _placeholder_after(text: str, start: int, url_start: int) -> str:
    """The text of a token before its URL start, D5-masked, then the placeholder for the URL onward."""
    return _masked_prefix(text, start, url_start) + REDACTED


def _ordinary_token(shown: str, token: _Token) -> str:
    scheme = token.scheme
    if scheme is None:
        return _masked_prefix(shown, token.start, token.kept_end)
    if token.nested:
        return _placeholder_after(shown, token.start, scheme.start)
    url = _shown(shown[scheme.start : token.kept_end])
    if url is None:
        return _placeholder_after(shown, token.start, scheme.start)
    return _masked_prefix(shown, token.start, scheme.start) + url


def _joined_url(line: _Line, token: _Token, first: _Scheme, tail: _Token, last_at: int) -> str:
    # All indices still refer to original text: keep the original scheme prefix and the post-@ suffix that
    # survived the query and fragment drop, which already ends `tail.kept_end`. Never retry a dropped suffix.
    # Each fallback keeps the token's text before the first URL start, D5-masked.
    text, shown = line.text, line.shown
    fallback = _placeholder_after(shown, token.start, first.start)
    if not first.valid_absolute or token.scheme != first or last_at >= tail.kept_end - 1:
        return fallback
    start, end = last_at + 1, tail.kept_end
    if text[start] == "/" or _MALFORMED_ESCAPE.search(text, first.end, last_at):
        return fallback
    if next(_schemes(text, start, end), None) is not None:
        return fallback
    url = _shown(shown[first.start : first.end] + shown[start:end])
    return fallback if url is None else _masked_prefix(shown, token.start, first.start) + url


def _shown(url: str) -> str | None:
    body = url.rstrip(_CLOSERS)
    # The first closing bracket of an IPv6 authority is URL syntax, not an external wrapper.
    if url[len(body) :].startswith("]") and body.partition("://")[2].startswith("["):
        body += "]"
    rebuilt = _rebuilt(body) if _RFC_3986.fullmatch(body) else None
    return None if rebuilt is None else rebuilt + url[len(body) :]


def _rebuilt(url: str) -> str | None:
    try:
        parts = urlsplit(url)
        if not parts.scheme or not _AUTHORITY.fullmatch(parts.netloc) or "@" in parts.path:
            return None
        _ = parts.port  # Reject an invalid port even though no port is displayed.
        host = _shown_host(parts.hostname or "", parts.netloc, parts.scheme)
        if host is None:
            return None
        rebuilt = f"{url[: len(parts.scheme)]}://{host}{parts.path}"
        again = urlsplit(rebuilt)
        original_host = (parts.hostname or "").removesuffix(".")
        if (again.scheme, again.hostname or "") == (parts.scheme, original_host):
            return rebuilt
    except ValueError:
        pass  # urllib or ipaddress refused the URL; the error is never shown
    return None


def _shown_host(host: str, authority: str, scheme: str) -> str | None:
    if not host:
        return "" if scheme == "file" and not authority else None
    if authority.startswith("["):
        IPv6Address(host)
        return f"[{host}]"
    host = host.removesuffix(".")
    labels = host.split(".")
    if not all(_LABEL.fullmatch(label) for label in labels):
        return None
    if len(labels) == 4 and all(label.isdigit() for label in labels):
        IPv4Address(host)
    return host


def _home_texts(home: Path | None) -> list[str]:
    """Each spelling of `home`, as given or resolved, as a path and percent-encoded as a `file:` URI writes it; the
    longer first."""
    paths = (os.fspath(spelling) for spelling in home_spellings(home))
    texts = dict.fromkeys(text for path in paths for text in (path, quote(path)))
    return sorted(texts, key=len, reverse=True)


def _home_shown(text: str, home: Path | None) -> str:
    """`text` with the home folder's path, in each spelling `_home_texts` gives, written `~` wherever a path
    starts and it stands whole: at the line's start, after whitespace, a quote, `=` or any other character no path
    part holds, or at a `file:` URI's path start (`file:`, `file://`, `file://<host>`), and not followed by more
    of a path part. So `/home/ann` is `~` in `/home/ann/x` and in `file:///home/ann/x`, and kept in `/home/anna`
    and in `/x/home/ann`."""
    for spelling in _home_texts(home):
        pattern = re.compile(_PATH_START + re.escape(spelling) + _PATH_END)
        text = pattern.sub(lambda found: f"{found['uri'] or ''}~", text)
    return text


def scrubbed(text: str, home: Path | None = None) -> str:
    """One log line by the rules of a finding (FR-065): each URL in its known shape or the placeholder, no
    SCP-like userinfo, the home folder as `~` in either spelling, escaped."""
    return escaped(_home_shown(redacted(text), home))
