# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Trials in hw/trials.yaml (spec 001, FR-073): each trial's revision and specimen must be bound to seals that
verify. The revision's manifest_sha256 must be the verified version digest of the trial's version. The specimen's
bundle must verify, have the sha256 that made_from names and be bound to that same version. A finding names the
trial by its id as the subject, and its pointer locates the field. It never quotes a sha256, a path or a version.

The seals come through TrialSeals. Stated limit: until bhn-sqtk serves seals from the verified reader,
validate() passes UNSERVED_SEALS, which reads every seal as absent, so every trial is refused as
trial.identity_unverified. That fails closed: a trial whose identity can't be verified never counts."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from enum import Enum
from typing import Protocol

from benchhand_contracts.models.record.trial_schema import Trial

from benchhand_core.record import documents
from benchhand_core.record.finding import Finding, error, pointer
from benchhand_core.record.model import Trials


@dataclass(frozen=True)
class VersionSeal:
    """A version whose sealed manifest verified, with its version digest."""

    sha256: str


@dataclass(frozen=True)
class BundleSeal:
    """A bundle whose seal verified: the sha256 of its manifest.json and the version digest it is bound to, None
    for a bundle bound to no version."""

    sha256: str
    version_manifest_sha256: str | None


class SealUnread(Enum):
    """Why a seal gave no verified sha256: there is none, or it failed verification."""

    absent = "absent"
    verification_failed = "verification_failed"


class TrialSeals(Protocol):
    """The seals the trial rule reads, each verified before it is returned."""

    def version_manifest(self, version: str) -> VersionSeal | SealUnread: ...

    def bundle_manifest(self, bundle: str) -> BundleSeal | SealUnread: ...


class _UnservedSeals:
    """No seal reader yet: every seal reads absent."""

    def version_manifest(self, version: str) -> VersionSeal | SealUnread:
        return SealUnread.absent

    def bundle_manifest(self, bundle: str) -> BundleSeal | SealUnread:
        return SealUnread.absent


UNSERVED_SEALS: TrialSeals = _UnservedSeals()  # STUB(bhn-sqtk): the verified reader serves TrialSeals


def _unread(index: int, trial_id: str, side: str, read: SealUnread, *at: str) -> Finding:
    location = pointer("trials", index, *at)
    if read is SealUnread.verification_failed:
        message = (
            f"the trial at trials/{index} binds its {side} to a seal that fails verification; "
            "a trial counts only on a seal that verifies"
        )
        code = "trial.seal_integrity"
    else:
        message = (
            f"the trial at trials/{index} binds its {side} to a seal that can't be read; "
            "a trial whose identity can't be verified never counts"
        )
        code = "trial.identity_unverified"
    return error(code, documents.TRIALS.path, message, pointer=location, subject=trial_id)


def _unknown(index: int, trial_id: str, side: str, reason: str, *at: str) -> Finding:
    message = f"the trial at trials/{index} names {reason}; a trial of an unknown {side} never counts"
    location = pointer("trials", index, *at)
    return error(f"trial.{side}_unknown", documents.TRIALS.path, message, pointer=location, subject=trial_id)


def _trial_findings(index: int, trial: Trial, seals: TrialSeals) -> Iterator[Finding]:
    version = seals.version_manifest(trial.version)
    if isinstance(version, SealUnread):
        yield _unread(index, trial.id, "revision", version, "revision")
    elif version.sha256 != trial.revision.manifest_sha256:
        reason = "a revision whose manifest_sha256 isn't the verified version digest of its version"
        yield _unknown(index, trial.id, "revision", reason, "revision", "manifest_sha256")
    made_from = trial.specimen.made_from
    bundle = seals.bundle_manifest(made_from.bundle)
    if isinstance(bundle, SealUnread):
        yield _unread(index, trial.id, "specimen", bundle, "specimen", "made_from")
    elif bundle.sha256 != made_from.manifest_sha256:
        reason = "a specimen whose bundle manifest sha256 isn't the verified sha256 of that bundle"
        yield _unknown(index, trial.id, "specimen", reason, "specimen", "made_from", "manifest_sha256")
    elif isinstance(version, VersionSeal) and bundle.version_manifest_sha256 != version.sha256:
        reason = "a specimen made from a bundle that isn't bound to the trial's version"
        yield _unknown(index, trial.id, "specimen", reason, "specimen", "made_from", "bundle")


def _duplicate_ids(trials: Trials) -> Iterator[Finding]:
    """One finding per trial id the file repeats, at its first repeat."""
    seen: set[str] = set()
    reported: set[str] = set()
    for index, trial in enumerate(trials.trials):
        if trial.id in seen and trial.id not in reported:
            reported.add(trial.id)
            message = f"the trial at trials/{index} repeats an earlier trial's id; each trial id appears once"
            location = pointer("trials", index, "id")
            yield error(
                "trial.duplicate_id", documents.TRIALS.path, message, pointer=location, subject=trial.id
            )
        seen.add(trial.id)


def check(trials: Trials, seals: TrialSeals) -> list[Finding]:
    """The trial findings on a contract-valid hw/trials.yaml, against `seals`."""
    findings = list(_duplicate_ids(trials))
    for index, trial in enumerate(trials.trials):
        findings.extend(_trial_findings(index, trial, seals))
    return findings
