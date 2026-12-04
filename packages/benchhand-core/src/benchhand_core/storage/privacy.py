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
- `redacted`: each URL in a text written only in a known shape, by a positive-shape rule:
  1. A candidate is a run of text that only whitespace, a control character, a quote (`"`, `'`, `` ` ``) or an
     angle bracket (`<`, `>`) ends. No `@`, `?`, `#`, `/`, `=` or `:` ends one, so a candidate fails towards
     the larger one.
  2. A scheme URL starts at a scheme, any case, whose `:` a `/` or a `\\` follows, or at one of WHATWG's
     special schemes (`http`, `https`, `ws`, `wss`, `ftp`, `file`), any case, with or without a slash, as a
     browser reads `https:host?query`; it runs to its candidate's end. It is split by `urllib.parse.urlsplit`
     and rebuilt as `scheme://host[:port]` and its path, with no userinfo, query or fragment. The rebuilt
     string is written only when the URL holds only RFC 3986 unreserved, reserved and pct-encoded characters,
     every `%` with two hex digits after it; its host is non-empty, `file:` excepted, and is a name or a
     bracketed literal, with a port of digits only; its port is read without an error; its path doesn't hold
     both an `@` and a `:`, as another URL's userinfo or an SCP-like one would; and splitting the rebuilt
     string again gives the same scheme, host and port. Anything else, the whole URL is the placeholder
     `[credential removed]`. Over-redaction fails closed.
  3. The text of a candidate before its scheme URL, or a whole candidate with none, that holds an `@`, such as
     an SCP-like `[userinfo@]host:path` (git's `user:token@host:path` or `token@host:path`), loses everything
     before its last `@` to the placeholder, back to the last whitespace or control character before it, so a
     userinfo a quote or an angle bracket cut is removed whole, but for the quotes or angle brackets that open
     it, and not before what a URL or a removal before it left.
  A `file:` URI takes rule 2 too; the path it keeps then has the home folder shown as `~` (`scrubbed`).
- `home_spellings`, `canonical_home`: the home folder as it is given and as it resolves, so a home reached by a
  link is shown as `~` by either spelling.
- `scrubbed`: a log line by the same rules as a finding: redacted, the home folder shown as `~` in either
  spelling, percent-encoded too, wherever a path starts, a `file:` URI's path included, then escaped.

What this module doesn't do:

STUB(bhn-mol-9jv.10): non-URL credentials (bare keys, bearer headers, key=value secrets) in log lines and findings

It doesn't find a host path other than one under the home folder it is given. Storage's findings name only
project-relative paths and the state subfolder, and storage reads no `.git/config`, so neither reaches a
finding; a log line's caller passes no such value either.
"""

from __future__ import annotations

import os
import re
import unicodedata
from pathlib import Path
from urllib.parse import quote, urlsplit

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
"""The fixed placeholder: what replaces an SCP-like form's userinfo, or a whole URL not in a known shape."""

# A candidate (rule 1): a run of text with no whitespace, control character, quote, `<` or `>` in it.
_CANDIDATE = re.compile(r"[^\s\x00-\x1f\x7f-\x9f\"'`<>]+")
# The boundaries a userinfo may hold, which the walk back from its `@` crosses.
_MARKS = frozenset("\"'`<>")
# A scheme URL's start (rule 2): a scheme, any case, whose `:` a slash or a backslash follows, or a special scheme
# a browser reads a host after with no slash.
_SCHEME_URL = re.compile(r"[A-Za-z][A-Za-z0-9+.\-]*:(?=[/\\])|(?<![A-Za-z0-9+.\-])(?i:https?|wss?|ftp|file):")
# RFC 3986's characters: unreserved, reserved, and `%` with two hex digits.
_RFC_3986 = re.compile(r"(?:[A-Za-z0-9\-._~:/?#\[\]@!$&'()*+,;=]|%[0-9A-Fa-f]{2})*")
# A host, a name or a bracketed literal, with an optional port of digits.
_HOST_PORT = re.compile(r"(?:[A-Za-z0-9\-._~]*|\[[A-Za-z0-9\-._~:%]+\])(?::[0-9]*)?")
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


def redacted(text: str) -> str:
    """`text` with each URL in it written in its known shape or as the placeholder, and the userinfo of each
    other candidate holding an `@` removed, by the module's positive-shape rule."""
    pieces: list[str] = []
    done = floor = 0
    for found in _CANDIDATE.finditer(text):
        start, end = found.span()
        url = _SCHEME_URL.search(text, start, end)
        stop = end if url is None else url.start()
        if (at := text.rfind("@", start, stop)) >= 0:
            begin = _userinfo_start(text, start, floor)
            pieces += [text[done:begin], REDACTED]
            done, floor = at, at + 1
        if url is not None:
            pieces += [text[done : url.start()], _shown(text[url.start() : end])]
            done = floor = end
    pieces.append(text[done:])
    return "".join(pieces)


def _userinfo_start(text: str, start: int, floor: int) -> int:
    """Where the userinfo of the candidate at `start` begins: back across the quotes, angle brackets and text a
    password may hold, to the last whitespace or control character, not before `floor`, then past the quotes
    and angle brackets that open it."""
    begin = start
    while begin > floor and (text[begin - 1] in _MARKS or _CANDIDATE.match(text, begin - 1)):
        begin -= 1
    while begin < start and text[begin] in _MARKS:
        begin += 1
    return begin


def _shown(url: str) -> str:
    """The scheme URL `url` as `scheme://host[:port]` and its path when it is in a known shape; the placeholder
    otherwise."""
    rebuilt = _rebuilt(url) if _RFC_3986.fullmatch(url) else None
    return REDACTED if rebuilt is None else rebuilt


def _rebuilt(url: str) -> str | None:
    """`url` as its scheme, in the case it is written in, `://`, its host and port, and its path, when its host,
    port and path are in a known shape and the rebuilt string splits again to the same scheme, host and port;
    None otherwise."""
    try:
        parts = urlsplit(url)
        host_port = parts.netloc.rpartition("@")[2]
        rebuilt = f"{url[: len(parts.scheme)]}://{host_port}{parts.path}"
        again = urlsplit(rebuilt)
        same = (again.scheme, again.hostname, again.port) == (parts.scheme, parts.hostname, parts.port)
    except ValueError:
        return None  # urllib refused the URL or its port; the error is never shown
    hosted = parts.hostname is not None or parts.scheme == "file"
    known = hosted and _HOST_PORT.fullmatch(host_port) is not None and not {"@", ":"} <= set(parts.path)
    return rebuilt if same and known else None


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
