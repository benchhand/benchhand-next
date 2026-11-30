# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Replays a record copy under the pinned legacy flow and the draft hybrid profile, one version at a time.

``observe`` reads one version's runs the way the hybrid engine would at check time. It appends any failure
to an append-only findings ledger, so a version that ever failed stays failed, and it routes each open
finding to the activity that owns it. ``assess`` derives, for one version, the phase, freeze and issue
eligibility under both models, the state of each commitment, and the results accepted as not verified.
``commit`` records a commitment with its basis hashes, and refuses a freeze or an issue that the invariant
refuses.

The hybrid's new records (commitments, dispositions, trials and the release purpose) live in the copy's
``hybrid.yaml``, a draft record that docs/contract/flow-hybrid-delta.md proposes contracts for. Without that
file, the replay migrates what the legacy record supports and backfills no consent: the layout_freeze
approval becomes an unconfirmed approach commitment, and a decision that accepts unproved results becomes
an accepted-not-verified item.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .profile import Profile
from .record import (
    Decision,
    Finding,
    Run,
    Version,
    load_yaml,
    read_decisions,
    read_requirements,
    read_runs,
    read_version,
    read_versions,
    sha256_file,
    version_number,
)

HYBRID_RECORD = "hybrid.yaml"
OUTPUT_FILES = ("manufacturing.json", "part.3mf", "part.stl")


@dataclass(frozen=True)
class Verdict:
    allowed: bool
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class RoutedFinding:
    kind: str
    code: str
    subject: str
    outcome: str
    activity: str
    attempts: int


@dataclass(frozen=True)
class CommitmentState:
    kind: str
    version: str
    decision: str
    changed: int
    migrated: bool

    @property
    def stale(self) -> bool:
        return self.changed > 0

    @property
    def text(self) -> str:
        how = f"migrated from {self.decision}, unconfirmed" if self.migrated else self.decision
        changed = (
            f" · {self.changed} result{'s' if self.changed > 1 else ''} changed since" if self.changed else ""
        )
        return f"{self.kind}: approved on {self.version} ({how}){changed}"


@dataclass(frozen=True)
class Assessment:
    label: str
    stage: str
    phase: str
    legacy_freeze: Verdict
    legacy_issue: Verdict
    hybrid_freeze: Verdict
    hybrid_issue: Verdict
    commitments: tuple[CommitmentState, ...]
    accepted_not_verified: tuple[str, ...]
    findings: tuple[RoutedFinding, ...]

    @property
    def stale(self) -> tuple[str, ...]:
        return tuple(c.text for c in self.commitments if c.stale)


@dataclass
class Replay:
    root: Path
    profile: Profile
    failed: dict[str, set[str]] = field(default_factory=dict)
    attempts: dict[tuple[str, str, str], int] = field(default_factory=dict)
    routed: dict[str, tuple[RoutedFinding, ...]] = field(default_factory=dict)
    _decisions: list[Decision] | None = None
    _requirements: list[dict] | None = None

    # The record

    def versions(self) -> list[Version]:
        return read_versions(self.root)

    def decisions(self) -> list[Decision]:
        """The decision records, read once per replay: a replay never writes one."""
        if self._decisions is None:
            self._decisions = read_decisions(self.root, self.profile.edge_gates)
        return self._decisions

    def requirements(self) -> list[dict]:
        if self._requirements is None:
            self._requirements = read_requirements(self.root)
        return self._requirements

    def hybrid_record(self) -> dict:
        path = self.root / HYBRID_RECORD
        data = load_yaml(path.read_text()) if path.is_file() else None
        record = data or {}
        for key in ("commitments", "dispositions", "trials"):
            record.setdefault(key, [])
        record.setdefault("release", {})
        return record

    def write_hybrid_record(self, record: dict) -> None:
        (self.root / HYBRID_RECORD).write_text(yaml.safe_dump(record, sort_keys=False))

    # Observation: the findings ledger and routing

    def observe(self, label: str) -> tuple[Run, ...]:
        runs = read_runs(self.root, label)
        for run in runs:
            if run.worst == "fail":
                self.failed.setdefault(label, set()).add(run.kind)
        self.routed[label] = self._route(runs)
        return runs

    def observe_all(self) -> list[str]:
        labels = [v.label for v in self.versions()]
        for label in labels:
            self.observe(label)
        return labels

    def _open_findings(self, run: Run) -> list[Finding]:
        found = [f for f in run.findings if f.outcome in ("fail", "unknown")]
        if not found and run.worst != "pass":
            found = [Finding(f"{run.kind}.{run.worst}", run.path, run.path, run.worst)]
        return found

    def _activity(self, code: str, attempts: int) -> str:
        if attempts >= self.profile.escalate_after:
            return f"chat (owner), after {attempts} attempts"
        return next((a for prefix, a in self.profile.routes if code.startswith(prefix)), "lead")

    def _route(self, runs: tuple[Run, ...]) -> tuple[RoutedFinding, ...]:
        kinds = {run.kind for run in runs}
        now = {(run.kind, f.code, f.subject): f for run in runs for f in self._open_findings(run)}
        for key in [k for k in self.attempts if k[0] in kinds and k not in now]:
            del self.attempts[key]
        routed = []
        for key, finding in now.items():
            self.attempts[key] = self.attempts.get(key, 0) + 1
            activity = self._activity(finding.code, self.attempts[key])
            routed.append(
                RoutedFinding(
                    key[0], finding.code, finding.subject, finding.outcome, activity, self.attempts[key]
                )
            )
        return tuple(routed)

    # Legacy: the 13-stage profile as the prototype ran it

    def legacy_gates(self, number: int) -> dict[str, str]:
        state: dict[str, str] = {}
        for d in self.decisions():
            if d.gate and d.step and (d.version is None or version_number(d.version) <= number):
                state[d.gate] = d.step
        return state

    def legacy_freeze(self, version: Version, runs: tuple[Run, ...]) -> Verdict:
        reasons = []
        if version.stage != "design_freeze":
            reasons.append(f"stage check: freeze runs only at design_freeze; the stage is {version.stage}")
        gates = self.legacy_gates(version.number)
        reasons += [
            f"gate {g} is {gates.get(g, 'open')}"
            for g in self.profile.staged_gates
            if gates.get(g) != "approved"
        ]
        worst = _aggregate(runs)
        if worst != "pass":
            reasons.append(f"full check on the runs present: {worst}")
        reasons += self._missing_outputs(version)
        return Verdict(not reasons, tuple(reasons))

    def legacy_issue(self, version: Version) -> Verdict:
        reasons = []
        if version.stage != "release":
            reasons.append(f"stage check: release runs only at release; the stage is {version.stage}")
        product = load_yaml((self.root / "versions" / version.label / "record" / "product.yaml").read_text())
        if not product["flow"].get("frozen"):
            reasons.append("no frozen marker")
        if self.legacy_gates(version.number).get("release") != "approved":
            reasons.append("gate release is not approved")
        return Verdict(not reasons, tuple(reasons))

    # Hybrid: the invariant

    def _missing_outputs(self, version: Version) -> list[str]:
        missing = []
        for part in version.made_parts:
            outputs = [f"versions/{version.label}/manufacturing/{part}/{name}" for name in OUTPUT_FILES]
            outputs.append(f"drawings/{version.label}/{part}/manifest.json")
            missing += [path for path in outputs if not (self.root / path).is_file()]
        return [f"{len(missing)} outputs missing, first {missing[0]}"] if missing else []

    def _dispositions(self, label: str, kind: str) -> dict[str, dict]:
        return {
            d["obligation"]: d
            for d in self.hybrid_record()["dispositions"]
            if d["version"] == label and d["disposition"] == kind
        }

    def _run_reasons(self, version: Version, run: Run) -> list[str]:
        reasons = []
        if run.bound_sha != version.manifest_sha:
            reasons.append(f"run {run.path} is bound to another version")
        missing = set(run.expected) - {o.obligation for o in run.outcomes}
        if not run.complete or missing:
            reasons.append(f"run {run.path} is incomplete: {len(missing)} expected results missing")
        return reasons

    def _result_reasons(self, label: str, runs: tuple[Run, ...]) -> list[str]:
        accepted = self._dispositions(label, "accepted_not_verified")
        results = [(o.obligation, o.outcome) for run in runs for o in run.outcomes]
        results += [(run.path, run.worst) for run in runs if not run.outcomes and run.worst != "pass"]
        fails = [ob for ob, out in results if out == "fail"]
        unknown = [ob for ob, out in results if out == "unknown" and ob not in accepted]
        reasons = [
            f"a failed result can't be accepted: {ob} ({accepted[ob]['decision']})"
            for ob in fails
            if ob in accepted
        ]
        if fails:
            reasons.append(f"{len(fails)} failed results")
        if unknown:
            reasons.append(f"{len(unknown)} unverified results not accepted")
        return reasons

    def _trial_reasons(self, label: str, when: str) -> list[str]:
        trials = self.hybrid_record()["trials"]
        tried = {t["requirement"] for t in trials if t["version"] == label and t["result"] == "pass"}
        wanted = [r["id"] for r in self.requirements() if r.get("verification", {}).get("trial") == when]
        return [f"trial missing before {when}: {req}" for req in wanted if req not in tried]

    def hybrid_freeze(self, version: Version, runs: tuple[Run, ...]) -> Verdict:
        reasons = []
        if version.label in self.failed:
            kinds = ", ".join(sorted(self.failed[version.label]))
            reasons.append(f"failed on {version.label} ({kinds}); only a new candidate can qualify")
        present = {run.kind for run in runs}
        reasons += [
            f"expected run missing: {kind}" for kind in self.profile.freeze_expects if kind not in present
        ]
        for run in runs:
            reasons += self._run_reasons(version, run)
        reasons += self._result_reasons(version.label, runs)
        reasons += self._missing_outputs(version)
        reasons += self._trial_reasons(version.label, "freeze")
        return Verdict(not reasons, tuple(reasons))

    def _release_trial_reasons(self, label: str) -> list[str]:
        release = self.hybrid_record()["release"]
        if not release.get("claims_trial_evidence"):
            return []
        trials = self.hybrid_record()["trials"]
        revision = release.get("revision")
        tied = [
            t for t in trials if t["version"] == label and t.get("revision") == revision and t.get("specimen")
        ]
        if tied:
            return []
        return [
            f"the release claims trial evidence; no trial of revision {revision} on {label} names a specimen"
        ]

    def hybrid_issue(self, version: Version, runs: tuple[Run, ...]) -> Verdict:
        reasons = list(self.hybrid_freeze(version, runs).reasons)
        freeze = self._latest("freeze", version.number)
        if freeze is None or freeze.version != version.label:
            reasons.append(f"no freeze commitment on {version.label}")
        elif freeze.stale:
            reasons.append(f"the freeze on {version.label} is stale: {freeze.changed} results changed")
        reasons += self._release_trial_reasons(version.label)
        reasons += self._trial_reasons(version.label, "issue")
        return Verdict(not reasons, tuple(reasons))

    # Commitments

    def basis(self, kind: str, label: str) -> dict[str, str]:
        """The basis hashes of a commitment of ``kind`` judged on version ``label``."""
        if kind in ("brief", "approach"):
            folder = self.root / "versions" / label
            return {key: _sha_or_absent(folder / key) for key in self.profile.commitment_basis[kind]}
        version = read_version(self.root, label)
        files = [f"versions/{label}/manifest.json"]
        files += [f"{run.path}/manifest.json" for run in read_runs(self.root, label)]
        files += [f"versions/{label}/manufacturing/{p}/{n}" for p in version.made_parts for n in OUTPUT_FILES]
        basis = {path: _sha_or_absent(self.root / path) for path in files}
        if kind == "issue":
            basis["release"] = repr(sorted(self.hybrid_record()["release"].items()))
        return basis

    def _recorded(self) -> list[dict]:
        """Every commitment in the hybrid record, or, without one, those the legacy record migrates to."""
        record = self.hybrid_record()
        if record["commitments"]:
            return record["commitments"]
        approvals = [
            d for d in self.decisions() if d.gate == self.profile.approach_gate and d.step == "approved"
        ]
        return [
            {
                "kind": "approach",
                "version": d.version,
                "decision": d.id,
                "basis": self.basis("approach", str(d.version)),
                "migrated": True,
            }
            for d in approvals
            if d.version
        ]

    def _state(self, entry: dict, number: int) -> CommitmentState:
        judged = f"v{number}" if entry["kind"] in ("brief", "approach") else entry["version"]
        now = self.basis(entry["kind"], judged)
        changed = sum(1 for key, sha in entry["basis"].items() if now.get(key) != sha)
        changed += sum(1 for key in now if key not in entry["basis"])
        return CommitmentState(
            entry["kind"], entry["version"], entry["decision"], changed, bool(entry.get("migrated"))
        )

    def _latest(self, kind: str, number: int) -> CommitmentState | None:
        entries = [
            c for c in self._recorded() if c["kind"] == kind and version_number(c["version"]) <= number
        ]
        return self._state(entries[-1], number) if entries else None

    def commitment_states(self, number: int) -> tuple[CommitmentState, ...]:
        states = (self._latest(kind, number) for kind in self.profile.commitment_basis)
        return tuple(s for s in states if s is not None)

    def commit(self, kind: str, label: str, decision: str) -> Verdict:
        """Records a commitment on ``label``. Freeze and issue are refused unless the invariant holds."""
        version = read_version(self.root, label)
        runs = read_runs(self.root, label)
        verdict = {"freeze": self.hybrid_freeze, "issue": self.hybrid_issue}.get(kind)
        result = verdict(version, runs) if verdict else Verdict(True, ())
        if result.allowed:
            record = self.hybrid_record()
            record["commitments"].append(
                {"kind": kind, "version": label, "decision": decision, "basis": self.basis(kind, label)}
            )
            self.write_hybrid_record(record)
        return result

    # The derived view of one version

    def phase(self, version: Version, commitments: tuple[CommitmentState, ...]) -> str:
        current = {c.kind: c for c in commitments if not c.stale}
        if self.profile.make_and_test and "issue" in current:
            return self.profile.phase_labels["make_and_test"]
        frozen = current.get("freeze")
        if version.stage == "design_freeze" and frozen is not None and frozen.version == version.label:
            return self.profile.phase_labels["issue"]
        return self.profile.phase_labels[self.profile.phase_of_stage[version.stage]]

    def accepted_not_verified(self, label: str) -> tuple[str, ...]:
        items = [
            f"{d['requirement']} {ob}: accepted, not verified ({d['decision']})"
            for ob, d in self._dispositions(label, "accepted_not_verified").items()
        ]
        items += [
            f"{d.accepts_unproven} on {label}: accepted, not verified ({d.id}); names no requirement"
            for d in self.decisions()
            if d.accepts_unproven and d.version == label
        ]
        return tuple(items)

    def assess(self, label: str) -> Assessment:
        version = read_version(self.root, label)
        runs = read_runs(self.root, label)
        commitments = self.commitment_states(version.number)
        return Assessment(
            label=label,
            stage=version.stage,
            phase=self.phase(version, commitments),
            legacy_freeze=self.legacy_freeze(version, runs),
            legacy_issue=self.legacy_issue(version),
            hybrid_freeze=self.hybrid_freeze(version, runs),
            hybrid_issue=self.hybrid_issue(version, runs),
            commitments=commitments,
            accepted_not_verified=self.accepted_not_verified(label),
            findings=self.routed.get(label, ()),
        )


def _aggregate(runs: tuple[Run, ...]) -> str:
    worst = {run.worst for run in runs}
    return next((result for result in ("fail", "unknown") if result in worst), "pass")


def _sha_or_absent(path: Path) -> str:
    return sha256_file(path) if path.is_file() else "absent"
