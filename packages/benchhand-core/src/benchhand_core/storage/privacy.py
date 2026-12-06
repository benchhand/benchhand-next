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

import errno
import os
import re
import unicodedata
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from enum import StrEnum
from ipaddress import IPv4Address, IPv6Address
from pathlib import Path
from string import ascii_letters, digits
from urllib.parse import quote, urlsplit

from benchhand_core.storage import credentials

__all__ = [
    "REDACTED",
    "REMOVED",
    "Digest",
    "ErrnoName",
    "Field",
    "HostPath",
    "Name",
    "Text",
    "canonical_home",
    "escaped",
    "home_relative",
    "home_spellings",
    "redacted",
    "scrubbed",
    "shown_component",
    "shown_host_path",
    "shown_line",
    "shown_name",
]

REDACTED = "[credential removed]"
"""The fixed placeholder: what replaces an SCP-like form's userinfo, a whole URL not in a known shape, or a
credential."""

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
    """Project URL and userinfo displays from the original line, with overlapping drops taking precedence."""
    # A legacy slash/backslash or browser-special prefix can also precede split userinfo.
    # Consume the same envelope, but never promote its post-@ text to a valid URL.
    first = next(_schemes(text, 0, len(text)), None)
    last_at = -1 if first is None else text.rfind("@", first.end)
    tokens = _tokens(text, len(text) if first is None else first.start)
    pieces: list[str] = []
    done = 0
    for token in tokens:
        pieces.append(text[done : token.start])
        if first is not None and last_at >= first.end and token.start <= first.start < token.end:
            tail = token if last_at < token.end else next(item for item in tokens if last_at < item.end)
            pieces.append(_joined_url(text, token, first, tail, last_at))
            done = tail.end
        else:
            pieces.append(_ordinary_token(text, token))
            done = token.end
    pieces.append(text[done:])
    return "".join(pieces)


def _userinfo_hidden(text: str, start: int, end: int) -> str:
    at = text.rfind("@", start, end)
    if at < 0:
        return text[start:end]
    prefix = text[start:at]
    return prefix[: len(prefix) - len(prefix.lstrip(_OPENERS))] + REDACTED + text[at:end]


def _placeholder_after(text: str, start: int, url_start: int) -> str:
    """The text of a token before its URL start, D5-masked, then the placeholder for the URL onward."""
    return _userinfo_hidden(text, start, url_start) + REDACTED


def _ordinary_token(text: str, token: _Token) -> str:
    scheme = token.scheme
    if scheme is None:
        return _userinfo_hidden(text, token.start, token.kept_end)
    if token.nested:
        return _placeholder_after(text, token.start, scheme.start)
    shown = _shown(text[scheme.start : token.kept_end])
    if shown is None:
        return _placeholder_after(text, token.start, scheme.start)
    return _userinfo_hidden(text, token.start, scheme.start) + shown


def _joined_url(text: str, token: _Token, first: _Scheme, tail: _Token, last_at: int) -> str:
    # All indices still refer to original text: keep the original scheme prefix and the post-@ suffix that
    # survived the query and fragment drop, which already ends `tail.kept_end`. Never retry a dropped suffix.
    # Each fallback keeps the token's text before the first URL start, D5-masked.
    fallback = _placeholder_after(text, token.start, first.start)
    if not first.valid_absolute or token.scheme != first or last_at >= tail.kept_end - 1:
        return fallback
    start, end = last_at + 1, tail.kept_end
    if text[start] == "/" or _MALFORMED_ESCAPE.search(text, first.end, last_at):
        return fallback
    if next(_schemes(text, start, end), None) is not None:
        return fallback
    shown = _shown(text[first.start : first.end] + text[start:end])
    return fallback if shown is None else _userinfo_hidden(text, token.start, first.start) + shown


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


# Whole-field rendering (bhn-gqey.3). Recognition only answers "is something here?"; no offset into a field is
# ever computed, so no grammar can move a boundary. A hit removes whole fields.

REMOVED = "[removed]"
"""What a field or a name component is shown as when it can't be shown. It says nothing about why, and it is no
valid name component, so it can't be read as one."""

_COMPONENT = re.compile(r"[A-Za-z0-9._][A-Za-z0-9._-]*(?: [A-Za-z0-9._-]+)*")
"""A name component in its one shown shape: ASCII letters, digits, `.`, `_`, `-` and single interior spaces,
not starting with `-`."""
_COMPONENT_MAX = 128
_HEX_RUN = re.compile(r"[0-9A-Fa-f]{32}")
_WORD_RUN = re.compile(r"[A-Za-z0-9_-]{40,}")
_DIGEST = re.compile(r"[0-9a-f]{32}|[0-9a-f]{64}")
_ERRNO = re.compile(r"E[A-Z0-9]{1,15}")
_FIELD_NAME = re.compile(r"[a-z][a-z0-9_]{0,31}")
_REMOVED_FIELD = "removed"
_HOST_PATH = re.compile(r"(?:[Ff][Ii][Ll][Ee]:(?://[^/~]*)?|(?<![\w.\-/~]))/[\w.\-~]")
"""A host path's start outside the home folder, once that is `~`: a `file:` URI's path or a place a path may
start, then `/` and a path character."""
_URL_AUTHORITY = re.compile(r"(?<![A-Za-z0-9+.\-])(?![Ff][Ii][Ll][Ee]:)[A-Za-z][A-Za-z0-9+.\-]*://[^/ ]*")
"""A URL's scheme and authority, other than a `file:` URI's: the path after it is the URL's, not a host's."""
_SCAN_BLANKS = re.compile(f"[{_CONTROLS}]")


@dataclass(frozen=True, slots=True)
class Digest:
    """A content digest at a layout position: exactly 32 or 64 lowercase hex digits, checked when it is made, and
    shown as itself."""

    value: str

    def __post_init__(self) -> None:
        if not isinstance(self.value, str):
            raise TypeError("a digest is a str")
        if not _DIGEST.fullmatch(self.value):
            raise ValueError("a digest is 32 or 64 lowercase hex digits")


@dataclass(frozen=True, slots=True)
class ErrnoName:
    """An `errno` name, such as `ENOENT`, checked when it is made, and shown as itself."""

    value: str

    def __post_init__(self) -> None:
        if not isinstance(self.value, str) or not _ERRNO.fullmatch(self.value):
            raise ValueError("an errno name is E and up to 15 capitals or digits")
        if self.value not in errno.errorcode.values():
            raise ValueError("an errno name is one errno.errorcode holds")


@dataclass(frozen=True, slots=True)
class Text:
    """A whole string the host built: the one free-text field. It is never a fragment of streamed output."""

    value: str

    def __post_init__(self) -> None:
        if type(self.value) is not str:
            raise TypeError("a text field takes a whole str")


@dataclass(frozen=True, slots=True, init=False)
class Name:
    """A project-relative path or an id, as components split at `/`; a `Digest` stands for a layout position."""

    parts: tuple[str | Digest, ...]

    def __init__(self, *parts: str | Digest) -> None:
        split: list[str | Digest] = []
        for part in parts:
            if isinstance(part, Digest):
                split.append(part)
            elif type(part) is str:
                split.extend(part.split("/"))
            else:
                raise TypeError("a name takes str components or digests")
        object.__setattr__(self, "parts", tuple(split))


@dataclass(frozen=True, slots=True)
class HostPath:
    """A host path, shown as `~/<components>` under the home folder, each component as a name's is."""

    path: Path

    def __post_init__(self) -> None:
        if not isinstance(self.path, Path):
            raise TypeError("a host path is a Path")


Field = int | bool | StrEnum | ErrnoName | Digest | Name | HostPath | Text
"""What a log line's field may be. Anything else, a bare `str` among them, is refused."""


def _scan_view(text: str) -> str:
    """What the rows read: every C0 and C1 control, U+2028 and U+2029 as a blank (Q1). Never the escaped text."""
    return _SCAN_BLANKS.sub(" ", text)


def _verdict(text: str) -> credentials.Verdict:
    return credentials.verdict(_scan_view(text))


def _component_shown(part: str) -> bool:
    """Whether a name component is in its shown shape and no row hits it."""
    if not 0 < len(part) <= _COMPONENT_MAX or not _COMPONENT.fullmatch(part):
        return False
    if _HEX_RUN.search(part) or any(_mixed(run.group()) for run in _WORD_RUN.finditer(part)):
        return False
    found = credentials.verdict(part)
    return not found.hit and not found.over


def _mixed(run: str) -> bool:
    return any(char.isdigit() for char in run) and any(char.isalpha() for char in run)


def shown_component(part: str | Digest) -> str:
    """One name component: a digest as itself; a component in its shape that no row hits as itself; else
    `REMOVED`."""
    if isinstance(part, Digest):
        return part.value
    return part if _component_shown(part) else REMOVED


def shown_name(*parts: str | Digest) -> str:
    """A name, one component at a time, joined by `/` (FR-065). A row's hit in the components read together, a
    URL or a webhook path spread over them, removes every component but a digest."""
    named = Name(*parts).parts
    words = [part for part in named if isinstance(part, str)]
    together = len(words) > 1 and _blocked(credentials.verdict("/".join(words)))
    return "/".join(
        part.value if isinstance(part, Digest) else REMOVED if together else shown_component(part)
        for part in named
    )


def _blocked(found: credentials.Verdict) -> bool:
    return found.hit or found.over


def shown_host_path(path: Path, home: Path | None, *below: str | Digest) -> str | None:
    """`path`, then `below`, as `~/<components>` when `path` lies in a spelling of `home`; None elsewhere."""
    for spelling in home_spellings(home):
        if path.is_relative_to(spelling):
            inner = [part for part in path.relative_to(spelling).parts if part]
            parts = (*inner, *below)
            return "/".join(("~", shown_name(*parts))) if parts else "~"
    return None


@dataclass(slots=True)
class _Record:
    """What one log line's free text reads as, for the verdict: each text and name component, in call order."""

    pieces: list[str]
    removed: int = 0


def _free_pieces(value: Field, home: Path | None) -> list[str]:
    """What a free field reads as for the verdict, as given: a text; a name's or host path's components, alone
    and joined by `/`."""
    if isinstance(value, Text):
        return [value.value]
    words: list[str] = []
    if isinstance(value, Name):
        words = [part for part in value.parts if isinstance(part, str)]
    elif isinstance(value, HostPath):
        words = list(value.path.parts)
    return [*words, "/".join(words)] if len(words) > 1 else words


def _displays(values: list[tuple[str, Field]], home: Path | None) -> dict[str, str]:
    """Each text as the URL and home rules would show it, by field name, worked out once. Each is scanned on its
    own too: a host those rules lower-case can form a token the text as given doesn't hold."""
    return {key: _home_shown(redacted(value.value), home) for key, value in values if isinstance(value, Text)}


def _record_hit(pieces: list[str], displays: list[str]) -> bool | None:
    """True when a row hits any piece or display, or the pieces read together in call order (G1); None when a
    scan passes its work bound, so the line can't be shown at all; False otherwise."""
    verdicts = [_verdict(piece) for piece in (*pieces, *displays)]
    if len(pieces) > 1:
        verdicts.append(_verdict(" ".join(pieces)))
    if any(found.over for found in verdicts):
        return None
    return any(found.hit for found in verdicts)


def _typed(value: Field) -> str | None:
    """A typed field as it is shown, never scanned; None for a free field."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, StrEnum):
        return value.value
    if isinstance(value, int):
        return str(value)
    if isinstance(value, (ErrnoName, Digest)):
        return value.value
    return None


def _free_shown(value: Name | HostPath | Text, home: Path | None, record: _Record, display: str) -> str:
    if isinstance(value, Text):
        if _HOST_PATH.search(_URL_AUTHORITY.sub("u", display)):
            record.removed += 1
            return REMOVED
        return escaped(display)
    if isinstance(value, HostPath):
        host = shown_host_path(value.path, home)
        if host is None:
            record.removed += 1
            return REMOVED
        record.removed += host.split("/").count(REMOVED)
        return host
    shown = shown_name(*value.parts)
    record.removed += shown.split("/").count(REMOVED)
    return shown


def _checked(message: str, fields: Mapping[str, object]) -> list[tuple[str, Field]]:
    if any(unicodedata.category(char) in ("Cc", "Cf", "Zl", "Zp") for char in message):
        raise ValueError("a log message holds no control character")
    checked: list[tuple[str, Field]] = []
    for key, value in fields.items():
        if not _FIELD_NAME.fullmatch(key) or key == _REMOVED_FIELD:
            raise ValueError("a field name is a short lower-case identifier, and not `removed`")
        if not isinstance(value, (int, StrEnum, ErrnoName, Digest, Name, HostPath, Text)):
            raise TypeError(
                "a log field is a count, flag, enum member, errno name, digest, name, host path or text"
            )
        checked.append((key, value))
    return checked


def shown_line(message: str, fields: Mapping[str, object], home: Path | None) -> str:
    """One log line (FR-065): `message`, then a TAB and `name=value` for each field in order, then
    `removed=<count>` when anything was shown as `REMOVED`. A row's hit in any text or name, alone or all of them
    read together, removes every text and name of the line; a scan past its work bound removes the whole line."""
    checked = _checked(message, fields)
    record = _Record([piece for _, value in checked for piece in _free_pieces(value, home)])
    displays = _displays(checked, home)
    hit = _record_hit(record.pieces, list(displays.values()))
    if hit is None:
        return f"{REMOVED}\t{_REMOVED_FIELD}={len(checked) or 1}"
    shown: list[str] = [message]
    for key, value in checked:
        shown.append(f"{key}={_field_shown(value, hit, home, record, displays.get(key, ''))}")
    if record.removed:
        shown.append(f"{_REMOVED_FIELD}={record.removed}")
    return "\t".join(shown)


def _field_shown(value: Field, hit: bool, home: Path | None, record: _Record, display: str) -> str:
    if not isinstance(value, (Name, HostPath, Text)):
        typed = _typed(value)
        if typed is not None:
            return typed
    if hit or not isinstance(value, (Name, HostPath, Text)):
        record.removed += 1
        return REMOVED
    return _free_shown(value, home, record, display)
