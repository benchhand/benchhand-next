# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The tag ruleset a release needs (docs/release/candidates.md, "Prerequisites").

The release workflow checks that a tag still points at the commit it validated just before it publishes, but a
tag that can be moved or deleted after that could still be republished from another commit. An active tag
ruleset that restricts update and deletion of `rc/v*` and `v*` closes that. The gate's full mode reads the
repository's rulesets through the API and fails unless both patterns are covered.

A ruleset covers a pattern when one of its include globs matches the pattern's own text (so `refs/tags/v*`,
`refs/tags/**` and `~ALL` cover `refs/tags/v*`, and `refs/tags/v1*` does not) and no exclude glob matches
the pattern or a tag of that form. `*` stops at `/` and `**` does not, as in GitHub's ref-name conditions.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence

# The release tag patterns, and a tag of each form for the exclude check.
REQUIRED: dict[str, str] = {
    "refs/tags/rc/v*": "refs/tags/rc/v0.0.0-rc.1",
    "refs/tags/v*": "refs/tags/v0.0.0",
}
REQUIRED_RULES = frozenset({"update", "deletion"})
PER_PAGE = 100

Fetch = Callable[[str], object]


def _glob(pattern: str) -> re.Pattern[str]:
    """A ref-name glob as a regex: `**` matches across `/`, `*` and `?` don't; `[...]` is a class."""
    parts = re.split(r"(\*\*|\*|\?|\[[^\]]*\])", pattern)
    special = {"**": ".*", "*": "[^/]*", "?": "[^/]"}
    regex = "".join(
        special.get(part) or (part if part.startswith("[") and part.endswith("]") else re.escape(part))
        for part in parts
    )
    return re.compile(regex)


def _matches(globs: Sequence[str], *names: str) -> bool:
    return "~ALL" in globs or any(_glob(g).fullmatch(name) for g in globs for name in names)


def _strings(value: object, what: str) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise TypeError(f"{what} is not a list of strings")
    return value


def _rule_types(ruleset: dict, pattern: str) -> set[str]:
    """The rule types an active tag ruleset applies to `pattern`; empty when it doesn't apply."""
    name = ruleset.get("name", ruleset.get("id"))
    if ruleset.get("target") != "tag" or ruleset.get("enforcement") != "active":
        return set()
    conditions = ruleset.get("conditions")
    ref_name = conditions.get("ref_name") if isinstance(conditions, dict) else None
    if not isinstance(ref_name, dict):
        return set()
    include = _strings(ref_name.get("include"), f"ruleset {name}: ref_name.include")
    exclude = _strings(ref_name.get("exclude"), f"ruleset {name}: ref_name.exclude")
    if not _matches(include, pattern) or _matches(exclude, pattern, REQUIRED[pattern]):
        return set()
    rules = ruleset.get("rules")
    if not isinstance(rules, list) or not all(isinstance(rule, dict) for rule in rules):
        raise TypeError(f"ruleset {name}: rules is not a list of objects")
    return {str(rule.get("type")) for rule in rules}


def tag_rulesets(fetch: Fetch, repo: str) -> list[dict]:
    """Every tag ruleset that applies to `repo`, its parents' included, each read in full.

    Raises TypeError or ValueError when an answer is not what the API returns, so an unreadable answer is never
    "no ruleset"; `fetch` raises RuntimeError when the call fails.
    """
    url = f"repos/{repo}/rulesets?includes_parents=true&targets=tag&per_page={PER_PAGE}"
    listed = fetch(url)
    if not isinstance(listed, list) or not all(isinstance(item, dict) for item in listed):
        raise TypeError(f"{url}: expected a JSON array of objects")
    if len(listed) >= PER_PAGE:
        raise ValueError(f"{url}: {PER_PAGE} or more rulesets; refusing to guess")
    rulesets = []
    for summary in listed:
        ruleset_id = summary.get("id")
        if not isinstance(ruleset_id, int) or isinstance(ruleset_id, bool):
            raise TypeError(f"{url}: a ruleset without an integer id")
        if summary.get("target") == "tag":
            detail = fetch(f"repos/{repo}/rulesets/{ruleset_id}?includes_parents=true")
            if not isinstance(detail, dict):
                raise TypeError(f"ruleset {ruleset_id}: expected a JSON object")
            rulesets.append(detail)
    return rulesets


def unprotected(rulesets: Sequence[dict]) -> list[str]:
    """Each release tag pattern that no active tag ruleset restricts update and deletion of, with what lacks."""
    problems = []
    for pattern in REQUIRED:
        applied: set[str] = set()
        for ruleset in rulesets:
            applied |= _rule_types(ruleset, pattern)
        lacking = sorted(REQUIRED_RULES - applied)
        if lacking:
            problems.append(f"{pattern}: no active tag ruleset restricts {' and '.join(lacking)}")
    return problems
