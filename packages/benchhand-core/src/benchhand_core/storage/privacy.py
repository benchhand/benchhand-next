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
- `redacted`: the userinfo of each URL in a text removed, so no user, token or password is kept. One tokenizer
  finds the URL candidates: runs of text between whitespace, control characters, quotes, `<`, `>` and `=`. A
  candidate holding a scheme and its slashes, in any case, is a scheme URL: it keeps its scheme and slashes, and
  its authority, read to the first `/` or space, loses everything before its last `@`. That authority holds every
  `@` spec 005's `has_userinfo` (`record.url_credentials`) finds, and more: it runs across a `?` or a `#` and the
  tokenizer's other boundaries, since a password may hold `?`, `#`, `=`, a quote, `<` or `>`, and spec 005's
  readers drop a tab or a newline; and one whose port isn't digits, as a password cut by a `/`, runs on to the
  URL's last `@`. A candidate with no scheme before its `@`, SCP-like (`[userinfo@]host:path`, as git's
  `user:token@host:path` or `token@host:path`) or one `has_userinfo` finds a user in, loses everything before its
  last `@`, back to the last whitespace or control character before it, but for the quotes or `=` that open it.
- `unqueried`: each scheme URL in a text cut at its first `?` or `#` after its userinfo, or its scheme, to the
  next space, so a token in a query string or a fragment is never kept, whatever `=` or quote it holds.
- `home_spellings`, `canonical_home`: the home folder as it is given and as it resolves, so a home reached by a
  link is shown as `~` by either spelling.
- `scrubbed`: a log line by the same rules as a finding: unqueried, redacted, the home folder shown as `~` in
  either spelling, percent-encoded too, wherever a path starts, a `file:` URI's path included, then escaped.

What this module doesn't do: it doesn't find a credential that isn't a URL's userinfo or in a URL's query or
fragment, such as a bare key, and it doesn't find a host path other than one under the home folder it is given.
Storage's findings name only project-relative paths and the state subfolder, and storage reads no `.git/config`,
so neither reaches a finding; a log line's caller passes no such value either.
"""

from __future__ import annotations

import os
import re
import unicodedata
from collections.abc import Callable
from pathlib import Path
from urllib.parse import quote

__all__ = [
    "REDACTED",
    "canonical_home",
    "escaped",
    "home_relative",
    "home_spellings",
    "redacted",
    "scrubbed",
    "unqueried",
]

REDACTED = "[credential removed]"
"""What replaces the userinfo of a URL in a log line."""

# A URL candidate: a run of text with no whitespace, control character, quote, `<`, `>` or `=` in it.
_CANDIDATE = re.compile(r"[^\s\x00-\x1f\x7f-\x9f\"'`<>=]+")
# The boundaries a userinfo may hold: a password may hold `=`, a quote, `<` or `>`.
_MARKS = frozenset("\"'`<>=")
_SCHEME = re.compile(r"[A-Za-z][A-Za-z0-9+.\-]*:")
# A scheme's slashes; spec 005's readers drop a tab or a newline in a URL.
_SLASHES = re.compile(r"[\t\n\r]*[/\\][/\\\t\n\r]*")
# Where a URL ends: whitespace that isn't a control character.
_URL_END = re.compile(r"(?![\x00-\x1f\x7f-\x9f])\s")
_QUERY_OR_FRAGMENT = re.compile(r"[?#]")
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
    """`text` with the userinfo of each URL in it removed, written as `[credential removed]`. Each candidate the
    tokenizer finds is a scheme URL, whose authority loses everything before its last `@`, or, with no scheme
    before its first `@`, an SCP-like form or one `has_userinfo` finds a user in, which loses everything before
    its last `@` back to the last whitespace or control character. The rest of a candidate after a removed
    userinfo, or after a scheme with none, is read again, so a second URL in it loses its own."""
    # Imported here: `record.rules.urls` reads the record store, which takes storage's fences, and storage
    # loads this module.
    from benchhand_core.record.rules.urls import has_userinfo

    pieces: list[str] = []
    done = floor = pos = 0
    while (found := _CANDIDATE.search(text, pos)) is not None:
        start, end = found.span()
        url = _url_at(text, start, end)
        if url is not None and "@" not in text[start:url]:
            floor = pos = url
            userinfo = _url_userinfo(text, url)
        else:
            # An `@` before the scheme: the text before it is read on its own, then the rest again.
            pos = end if url is None else text.find("@", start, url) + 1
            userinfo = _bare_userinfo(text, start, end if url is None else url, floor, has_userinfo)
        if userinfo is not None:
            begin, at = userinfo
            pieces += [text[done:begin], REDACTED]
            done, floor, pos = at, at + 1, at + 1
    pieces.append(text[done:])
    return "".join(pieces)


def _url_at(text: str, start: int, end: int) -> int | None:
    """Where the slashes end of the first scheme in the candidate `text[start:end]`, any case; None for none."""
    for scheme in _SCHEME.finditer(text, start, end):
        if (slashes := _SLASHES.match(text, scheme.end())) is not None:
            return slashes.end()
    return None


def _url_end(text: str, start: int) -> int:
    """Where the URL that reaches `start` ends: at whitespace that isn't a control character, or the text's end."""
    found = _URL_END.search(text, start)
    return len(text) if found is None else found.start()


def _url_userinfo(text: str, after: int) -> tuple[int, int] | None:
    """The userinfo of the URL whose authority starts at `after`, as its start and its last `@`."""
    at = _userinfo_end(text, after, _url_end(text, after))
    return None if at < 0 else (after, at)


def _userinfo_end(text: str, after: int, end: int) -> int:
    """The `@` that ends the userinfo of the URL whose authority starts at `after` and which ends at `end`; -1 for
    none. The authority runs to its first `/`, across a `?`, a `#`, a quote, `=`, `<`, `>` or a control character,
    which a password may hold. One whose port isn't digits, as `user:pass` cut by a `/` in the password, runs on
    to the URL's last `@`."""
    slash = text.find("/", after, end)
    authority_end = end if slash < 0 else slash
    at = text.rfind("@", after, authority_end)
    _, colon, port = text[after:authority_end].rpartition(":")
    if at < 0 and colon and port and "]" not in port and not port.isdigit():
        at = text.rfind("@", authority_end, end)
    return at


def _bare_userinfo(
    text: str, start: int, end: int, floor: int, has_userinfo: Callable[[str], bool]
) -> tuple[int, int] | None:
    """The userinfo of the candidate `text[start:end]`, which has no scheme before its first `@`, as its start and
    its last `@`: an SCP-like `[userinfo@]host:path` always has one, and so does a form `has_userinfo` finds a
    user in. It starts back at the last whitespace or control character, not before `floor`."""
    at = text.rfind("@", start, end)
    if at < 0:
        return None
    slash = text.find("/", at, end)
    if ":" not in text[at + 1 : end if slash < 0 else slash] and not has_userinfo(text[start:end]):
        return None
    begin = start
    while begin > floor and (text[begin - 1] in _MARKS or _CANDIDATE.match(text, begin - 1)):
        begin -= 1
    while begin < start and text[begin] in _MARKS:  # an opening quote or `=` sets the userinfo apart
        begin += 1
    return begin, at


def unqueried(text: str) -> str:
    """`text` with each scheme URL in it cut at the first `?` or `#` after its userinfo, or its scheme, to the
    URL's end, across a quote, `=`, `<`, `>` or a control character: a query string or a fragment may carry a
    token, and it is never kept."""
    pieces: list[str] = []
    done = pos = 0
    while (found := _CANDIDATE.search(text, pos)) is not None:
        pos = found.end()
        if (url := _url_at(text, *found.span())) is None:
            continue
        end = _url_end(text, url)
        at = _userinfo_end(text, url, end)
        if (cut := _QUERY_OR_FRAGMENT.search(text, max(url, at), end)) is not None:
            pieces.append(text[done : cut.start()])
            done = pos = end
    pieces.append(text[done:])
    return "".join(pieces)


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
    """One log line by the rules of a finding (FR-065): no URL query or fragment, no URL userinfo, the home
    folder as `~` in either spelling, escaped."""
    return escaped(_home_shown(redacted(unqueried(text)), home))
