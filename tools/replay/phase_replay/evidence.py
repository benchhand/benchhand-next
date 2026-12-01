# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The hybrid invariant on one sealed version: what its full check expects, and why its evidence falls short.

The expected checks come from the pinned check list (``policy.py``): ``full`` at the version's own stage, plus,
for a freeze, ``design_freeze`` with every family stale, since only evidence on this exact version counts, and,
for an issue, the freeze's checks and ``release``. ``release.seal`` is the issue itself, so it isn't evidence.
The profile's ``check_evidence`` says how the record shows each check: a full sweep is a sweep whose options
are neither smoke nor changed-only, so a smoke sweep never stands in for it.

A result counts when it is applicable: an outcome whose obligation is due at or before the version's stage, or the
status of a bundle that an expected check selects. A smoke sweep or a render that no check expects is a
diagnostic: its fail is a finding, not an ineligible version (FR-072, as amended against FR-020).
"""

from __future__ import annotations

from dataclasses import dataclass

from .policy import STAGE_ORDER, VersionFacts
from .profile import Profile
from .record import OUTPUT_FILES, Bundle, Version

ISSUE_ACT = "release.seal"
# Under exact-version binding no evidence from another version is current, so every family that the
# design_freeze iteration guards with stale is due on the version itself.
STALE_FAMILIES = frozenset({"sweep", "drawing", "fea"})


@dataclass(frozen=True)
class Result:
    bundle: Bundle
    obligation: str
    outcome: str


def current(bundles: tuple[Bundle, ...]) -> tuple[Bundle, ...]:
    """The bundles no rerun has replaced."""
    replaced = {str(b.replaces).removeprefix("hw/") for b in bundles if b.replaces}
    return tuple(b for b in bundles if b.path not in replaced)


def _options_match(bundle: Bundle, options: dict) -> bool:
    actual = bundle.recipe.get("options") or {}
    return all(actual.get(key) == value for key, value in options.items())


def matches(bundle: Bundle, check: str, selector: dict | None) -> bool:
    if selector is None:
        return bundle.top == "checks" and bundle.kind == check
    tests = (
        bundle.top == selector["top"],
        "kind" not in selector or bundle.kind == selector["kind"],
        "producer" not in selector or bundle.producer.startswith(selector["producer"]),
        "operation" not in selector or bundle.recipe.get("operation") == selector["operation"],
        _options_match(bundle, selector.get("options", {})),
        "case_excludes" not in selector
        or selector["case_excludes"] not in str(bundle.recipe.get("case", "")),
    )
    return all(tests)


@dataclass(frozen=True)
class EvidenceView:
    profile: Profile
    version: Version
    bundles: tuple[Bundle, ...]
    stage: str

    def _selector(self, check: str) -> dict | None:
        return self.profile.check_evidence.get(check)

    def for_check(self, check: str) -> tuple[Bundle, ...]:
        selector = self._selector(check)
        return tuple(b for b in current(self.bundles) if matches(b, check, selector))

    def missing_drawings(self) -> tuple[str, ...]:
        drawn = {b.path.rsplit("/", 1)[-1] for b in self.for_check("drawings.all")}
        return tuple(pn for pn in self.version.made_parts if pn not in drawn)

    def expected(self, ask: str) -> tuple[str, ...]:
        joint = self.version.has_independent_joint
        checks = list(self.profile.check_policy.checks("full", VersionFacts(self.version.stage, joint)))
        if ask in ("freeze", "issue"):
            facts = VersionFacts("design_freeze", joint, STALE_FAMILIES)
            checks += self.profile.check_policy.checks("design_freeze", facts)
        if ask == "issue":
            checks += self.profile.check_policy.checks("release", VersionFacts("release", joint))
        return tuple(dict.fromkeys(c for c in checks if c != ISSUE_ACT))

    def missing(self, ask: str) -> tuple[str, ...]:
        missing = []
        for check in self.expected(ask):
            if not self.for_check(check):
                missing.append(check)
            elif check == "drawings.all" and self.missing_drawings():
                missing.append(f"drawings.all ({', '.join(self.missing_drawings())})")
        return tuple(missing)

    def evidence_bundles(self, ask: str) -> tuple[Bundle, ...]:
        selected = {b.path: b for check in self.expected(ask) for b in self.for_check(check)}
        selected |= {b.path: b for b in current(self.bundles) if b.top == "checks"}
        return tuple(selected.values())

    def applicable(self, outcome_stage: str | None) -> bool:
        return outcome_stage is None or STAGE_ORDER.get(outcome_stage, 0) <= STAGE_ORDER[self.version.stage]

    def results(self, bundles: tuple[Bundle, ...], selected: frozenset[str]) -> tuple[Result, ...]:
        """The applicable results of ``bundles``: outcomes due by the version's stage, and the status of a bundle
        an expected check selects."""
        results = []
        for b in bundles:
            results += [Result(b, o.obligation, o.outcome) for o in b.outcomes if self.applicable(o.stage)]
            if not b.outcomes and b.path in selected:
                results.append(Result(b, b.path, b.worst))
        return tuple(r for r in results if r.outcome != "not_applicable")

    def bundle_reasons(self, bundles: tuple[Bundle, ...]) -> list[str]:
        reasons = []
        for b in bundles:
            if b.bound_sha != self.version.manifest_sha:
                reasons.append(f"{b.path} is bound to another version")
            if b.seal:
                reasons.append(f"{b.path} seal broken: {', '.join(b.seal[:3])}")
            if b.result == "missing":
                reasons.append(f"{b.path} result missing")
            elif not b.complete or b.missing_outcomes:
                reasons.append(f"{b.path} incomplete: {b.missing_outcomes} expected results missing")
        return reasons

    def output_reasons(self) -> list[str]:
        reasons = []
        if self.version.seal:
            reasons.append(f"version {self.version.label} seal broken: {', '.join(self.version.seal[:3])}")
        unsealed = [
            f"{pn}/{name}"
            for pn in self.version.made_parts
            for name in OUTPUT_FILES
            if f"manufacturing/{pn}/{name}" not in self.version.files
        ]
        if unsealed:
            reasons.append(f"{len(unsealed)} outputs not sealed in the version, first {unsealed[0]}")
        return reasons

    def failed(self) -> tuple[str, ...]:
        """The checks with a failed applicable result on the view's version, a replaced bundle included: the
        results are the record of the failure (FR-017, FR-072)."""
        own = [b for b in self.bundles if b.bound_sha == self.version.manifest_sha]
        expected = self.expected("freeze")
        selected = frozenset(b.path for b in own for c in expected if matches(b, c, self._selector(c)))
        fails = [r for r in self.results(tuple(own), selected) if r.outcome == "fail"]
        return tuple(sorted({r.bundle.kind for r in fails}))
