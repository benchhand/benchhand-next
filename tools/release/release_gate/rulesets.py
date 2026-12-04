# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The tag ruleset a release needs (docs/release/candidates.md, "Prerequisites").

The release workflows check that a tag still points at the commit they validated just before they publish, but
that check and the publication are two API calls: a tag that can be moved or deleted between them could be
published from another commit. Only a ruleset that nobody can get around closes that gap, so the check accepts
one known-safe shape and nothing else. At least one tag ruleset must

- have enforcement `active`;
- include both `refs/tags/rc/v*` and `refs/tags/v*`, or `~ALL`;
- have an empty exclude list;
- have an empty `bypass_actors`;
- carry both the `update` and the `deletion` rule.

Every other ruleset fails, however close it comes. A ruleset whose detail lacks a field the check needs is
unreadable, never safe: the API leaves `bypass_actors` out for a token that can't administer the ruleset.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence

REQUIRED_INCLUDES = ("refs/tags/rc/v*", "refs/tags/v*")
REQUIRED_RULES = ("update", "deletion")
PER_PAGE = 100

Fetch = Callable[[str], object]


def _list(ruleset: dict, key: str, what: str) -> list:
    value = ruleset.get(key)
    if key == "bypass_actors" and key not in ruleset:
        raise TypeError(f"{what}: bypass_actors is missing; the API returns it only to an admin token")
    if not isinstance(value, list):
        raise TypeError(f"{what}: {key} is not a list (missing or unreadable)")
    return value


def _strings(ref_name: dict, key: str, what: str) -> list[str]:
    value = _list(ref_name, key, what)
    if not all(isinstance(item, str) for item in value):
        raise TypeError(f"{what}: ref_name.{key} is not a list of strings")
    return value


def _label(ruleset: dict) -> str:
    return f"ruleset {ruleset.get('name', '?')!r} ({ruleset.get('id')})"


def shape_problems(ruleset: dict) -> list[str]:
    """What keeps a tag ruleset from the known-safe shape; empty when it has it. Raises TypeError when a field
    the check needs is missing or is not what the API returns."""
    what = _label(ruleset)
    conditions = ruleset.get("conditions")
    ref_name = conditions.get("ref_name") if isinstance(conditions, dict) else None
    if not isinstance(ref_name, dict):
        raise TypeError(f"{what}: conditions.ref_name is missing or unreadable")
    include = _strings(ref_name, "include", what)
    exclude = _strings(ref_name, "exclude", what)
    bypass = _list(ruleset, "bypass_actors", what)
    rules = _list(ruleset, "rules", what)
    if not all(isinstance(rule, dict) for rule in rules):
        raise TypeError(f"{what}: rules is not a list of objects")
    problems = []
    if ruleset.get("enforcement") != "active":
        problems.append(f"enforcement is {ruleset.get('enforcement')!r}, not 'active'")
    if "~ALL" not in include:
        problems += [f"doesn't include {p}" for p in REQUIRED_INCLUDES if p not in include]
    if exclude:
        problems.append(f"excludes {', '.join(exclude)}")
    if bypass:
        problems.append(f"has {len(bypass)} bypass actor(s)")
    types = {rule.get("type") for rule in rules}
    problems += [f"lacks the {rule} rule" for rule in REQUIRED_RULES if rule not in types]
    return problems


def tag_rulesets(fetch: Fetch, repo: str) -> list[dict]:
    """Every tag ruleset that applies to `repo`, its parents' included, each read in full: the list endpoint
    leaves out the conditions and the bypass actors.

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


def safe_ruleset(rulesets: Sequence[dict]) -> tuple[str | None, list[str]]:
    """The first tag ruleset of the known-safe shape, or None with what each tag ruleset lacks.

    Every tag ruleset is read before the answer, so an unreadable one raises TypeError even beside a safe one.
    """
    tagged = [ruleset for ruleset in rulesets if ruleset.get("target") == "tag"]
    found = [(_label(ruleset), shape_problems(ruleset)) for ruleset in tagged]
    safe = next((label for label, problems in found if not problems), None)
    if safe or found:
        return safe, [f"{label}: {'; '.join(problems)}" for label, problems in found if problems]
    return None, ["no active tag ruleset applies to the repository"]
