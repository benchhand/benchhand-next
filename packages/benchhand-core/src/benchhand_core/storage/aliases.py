# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The storage layer's alias key: the one function that says when two names are the same file to a file system
that folds case or normalises Unicode (spec 003, FR-071; lead ruling 2026-12-05, round 5, bhn-mol-9jv.8;
CWE-178, CWE-693).

macOS (APFS and HFS+) and Windows (NTFS) keep one entry for `A.txt` and `a.txt`, and macOS one for `é` written
precomposed (NFC) and decomposed (NFD). Git on such a system then sees only one of two names a seal plans, or
reads a `.GITIGNORE` as the `.gitignore` it looks for. A check that compares names string for string passes
both on Linux and lets a clone on macOS or Windows lose a file. So every comparison of names in the storage
layer goes through `alias_key`, and two names whose keys are equal are one name.

The key of a path is, for each `/`-separated component, its NFC form, case-folded (`str.casefold`, the full
Unicode folding, so `Straße` and `STRASSE` meet), then put in NFC again: folding can decompose a character, and
the last step makes the key one form. Two components meet when any of these file systems could take them for
one entry; the key is never used to name a file, only to compare names. It may join names that no file system
does (it is the stricter side: a refusal, never a lost file).

There is one such function. Don't add a second.
"""

from __future__ import annotations

import unicodedata

__all__ = ["alias_key"]


def alias_key(path: str) -> tuple[str, ...]:
    """The alias key of `path`: each `/`-separated component in NFC, case-folded, then in NFC again."""
    return tuple(
        unicodedata.normalize("NFC", unicodedata.normalize("NFC", part).casefold())
        for part in path.split("/")
    )
