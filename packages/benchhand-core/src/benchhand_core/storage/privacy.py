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
- `redacted`: each word of a text that holds a URL with userinfo, by spec 005's own test (`has_userinfo`,
  `record.url_credentials`), has everything before its last `@` after the scheme and its slashes replaced, so no
  user or password is kept. A word with no slashes after its first `:`, such as git's `user:token@host:path`,
  has no scheme kept: everything before its last `@` goes, but leading punctuation.
- `unqueried`: each URL in a text, a word with a scheme and a slash, cut at its first `?` or `#`, so a token in a
  query string or a fragment is never kept.
- `home_spellings`, `canonical_home`: the home folder as it is given and as it resolves, so a home reached by a
  link is shown as `~` by either spelling.
- `scrubbed`: a log line by the same rules as a finding: redacted, unqueried, the home folder shown as `~` in
  either spelling, escaped.

What this module doesn't do: it doesn't find a credential that isn't a URL's userinfo or in a URL's query or
fragment, such as a bare key, and it doesn't find a host path other than one under the home folder it is given.
Storage's findings name only project-relative paths and the state subfolder, and storage reads no `.git/config`,
so neither reaches a finding; a log line's caller passes no such value either.
"""

from __future__ import annotations

import os
import re
import unicodedata
from pathlib import Path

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

_WORD = re.compile(r"[^ ]+")
# What a redacted word keeps before `[credential removed]@`: up to its first `:` and the slashes after it, or,
# with no slash there (git's `user:token@host:path`), only its leading punctuation.
_KEPT = re.compile(r"[^:]*:[/\\]+|[^A-Za-z0-9]*")
_URL_START = re.compile(r"[A-Za-z][A-Za-z0-9+.\-]*:[/\\]")
_QUERY_OR_FRAGMENT = re.compile(r"[?#]")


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
    """`text` with the userinfo of each URL in it removed. A word is a run of characters other than a space;
    one that `has_userinfo` judges to hold a user or a password keeps its text up to its first `:` and the
    slashes after it, and what follows its last `@`. Everything between, the userinfo at least, is gone."""
    # Imported here: `record.rules.urls` reads the record store, which takes storage's fences, and storage
    # loads this module.
    from benchhand_core.record.rules.urls import has_userinfo

    def word(match: re.Match[str]) -> str:
        found = match.group()
        if ":" not in found or "@" not in found or not has_userinfo(found):
            return found
        kept = _KEPT.match(found)
        return f"{kept.group() if kept else ''}{REDACTED}@{found.rpartition('@')[2]}"

    return _WORD.sub(word, text)


def unqueried(text: str) -> str:
    """`text` with each URL in it, a word holding a scheme, a `:` and a slash, cut at the first `?` or `#` after
    its scheme: a query string or a fragment may carry a token, and it is never kept."""

    def word(match: re.Match[str]) -> str:
        found = match.group()
        if (start := _URL_START.search(found)) is None:
            return found
        cut = _QUERY_OR_FRAGMENT.search(found, start.end())
        return found if cut is None else found[: cut.start()]

    return _WORD.sub(word, text)


def _home_shown(text: str, home: Path | None) -> str:
    """`text` with the home folder's path, as given or resolved, written `~` wherever it stands as a whole path:
    not inside a longer path part on either side, so `/home/ann` is `~` in `/home/ann/x` and kept in
    `/home/anna` and in `/x/home/ann`."""
    for spelling in home_spellings(home):
        text = re.sub(r"(?<![\w.\-/])" + re.escape(os.fspath(spelling)) + r"(?![\w.\-])", "~", text)
    return text


def scrubbed(text: str, home: Path | None = None) -> str:
    """One log line by the rules of a finding (FR-065): no URL userinfo, no URL query or fragment, the home
    folder as `~` in either spelling, escaped."""
    return escaped(_home_shown(redacted(unqueried(text)), home))
