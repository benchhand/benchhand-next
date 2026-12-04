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
  `record.url_credentials`), has everything before its last `@` after the scheme replaced, so no user or
  password is kept.
- `scrubbed`: a log line by the same rules as a finding: redacted, the home folder shown as `~`, escaped.

What this module doesn't do: it doesn't find a credential that isn't a URL's userinfo, such as a token in a
query string or a bare key, and it doesn't find a host path other than one under the home folder it is given.
Storage's findings name only project-relative paths and the state subfolder, and storage reads no `.git/config`,
so neither reaches a finding; a log line's caller passes no such value either.
"""

from __future__ import annotations

import os
import re
import unicodedata
from pathlib import Path

__all__ = ["REDACTED", "escaped", "home_relative", "redacted", "scrubbed"]

REDACTED = "[credential removed]"
"""What replaces the userinfo of a URL in a log line."""

_WORD = re.compile(r"[^ ]+")
_SCHEME_SLASHES = "/\\"


def escaped(text: str) -> str:
    """`text` with each control, format or line-separator character, such as an escape, a newline or a
    bidirectional override, each lone surrogate, and each `%`, written as the `%XX` escapes of its UTF-8 bytes
    (FR-065). A backslash escape would not do: a `ProjectPath` holds no backslash."""
    return "".join(_escape(char) for char in text)


def _escape(char: str) -> str:
    if char != "%" and unicodedata.category(char) not in ("Cc", "Cf", "Cs", "Zl", "Zp"):
        return char
    return "".join(f"%{byte:02X}" for byte in char.encode("utf-8", "surrogatepass"))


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
        head, _, rest = found.partition(":")
        body = rest.lstrip(_SCHEME_SLASHES)
        return f"{head}:{rest[: len(rest) - len(body)]}{REDACTED}@{found.rpartition('@')[2]}"

    return _WORD.sub(word, text)


def _home_shown(text: str, home: Path | None) -> str:
    """`text` with the home folder's path written `~` wherever it stands as a whole path part: not followed by a
    character a folder name may go on with, so `/home/ann` is `~` in `/home/ann/x` and kept in `/home/anna`."""
    if home is None or not home.parts[1:]:
        return text
    return re.sub(re.escape(os.fspath(home)) + r"(?![\w.\-])", "~", text)


def scrubbed(text: str, home: Path | None = None) -> str:
    """One log line by the rules of a finding (FR-065): no URL userinfo, the home folder as `~`, escaped."""
    return escaped(_home_shown(redacted(text), home))
