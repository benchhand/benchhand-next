# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The project layout: the one source of every zone path (spec 003, research R13).

A project has three zones. `design/` holds the authored record, `releases/<REV>/` the releases, and
`.benchhand/` every piece of machine data. The prototype's record root `hw/` is named only when the
edge passes `legacy_record=True`, the value of the `record-migration` flag.

The layout names paths and touches nothing on disk. Opening them safely is `storage.paths`' work.
"""

from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import final

from benchhand_contracts import ContractViolation, validate
from benchhand_contracts.models.record.bundle_manifest_schema import BundleKind

_DIGEST_MINT = object()
"""The key a `Digest` is made with. Only this module holds it, and only `state_subfolder_digest` uses it
(bhn-gqey.11, finding 2): a digest exists only as a hex this module computed."""
_DIGEST_SHAPE = re.compile(r"[0-9a-f]{32}")


@final
class Digest:
    """A layout digest position, the state subfolder's name: 32 lowercase hex digits that this module computed,
    and shown in a log line or a finding as itself. Only `state_subfolder_digest` makes one; any other call, a
    copy by `dataclasses.replace` among them, is refused with a fixed text (bhn-gqey.11, finding 2, Q1, Q2)."""

    __slots__ = ("_value",)
    _value: str

    def __init__(self, key: object, value: str) -> None:
        if key is not _DIGEST_MINT:
            raise TypeError("a digest is made only by storage.layout")
        if type(value) is not str or not _DIGEST_SHAPE.fullmatch(value):
            raise ValueError("a digest is 32 lowercase hex digits")
        object.__setattr__(self, "_value", value)

    def __init_subclass__(cls, **kwargs: object) -> None:
        raise TypeError("a digest has no subclass")

    def __setattr__(self, name: str, value: object) -> None:
        raise AttributeError("a digest is immutable")

    def __delattr__(self, name: str) -> None:
        raise AttributeError("a digest is immutable")

    @property
    def value(self) -> str:
        return self._value

    def __eq__(self, other: object) -> bool:
        return type(other) is Digest and other._value == self._value

    def __hash__(self) -> int:
        return hash((Digest, self._value))

    def __repr__(self) -> str:
        return f"Digest(len={len(self._value)})"

    __str__ = __repr__


_DESIGN = "design"
_RELEASES = "releases"
_MACHINE = ".benchhand"
_LEGACY_RECORD = "hw"

_CONTRACTS = "https://benchhand.github.io/benchhand/contracts"
_JOB_ID = f"{_CONTRACTS}/jobs/job.schema.json#/$defs/JobId"
_DECISION = f"{_CONTRACTS}/record/common.schema.json#/$defs/decision"
_VERSION = f"{_CONTRACTS}/record/common.schema.json#/$defs/version"
_SHA256 = f"{_CONTRACTS}/record/common.schema.json#/$defs/sha256"
# The label claim's name carries the first 12 hex digits of the version manifest digest, its
# manifest_sha256 (data-model.md:113, research R9).
_SHA12 = re.compile(r"[0-9a-f]{12}")


def _component(value: str, what: str) -> str:
    """Return `value` if it names exactly one folder entry, so a joined path stays in its zone."""
    if not value or value in {".", ".."} or "/" in value or "\\" in value or "\0" in value:
        raise ValueError(f"{what} must be one path component, got {value!r}")
    return value


def _matching(value: str, schema: str, what: str) -> str:
    """Return `value` if it matches the contract scalar `schema`.

    A job id that matches `JobId` can't start with a dot, so no build folder can take the name of a
    `.seal-*` assembly or a `.removing-*` folder (FR-022, research R6).
    """
    try:
        validate(schema, value)
    except ContractViolation:
        raise ValueError(f"{what} must match {schema}, got {value!r}") from None
    return value


def _job(job_id: str) -> str:
    return _matching(job_id, _JOB_ID, "a job id")


def _label(label: str) -> str:
    return _matching(label, _VERSION, "a version label")


def _sha256(digest: str) -> str:
    return _matching(digest, _SHA256, "an object digest")


@dataclass(frozen=True)
class ProjectLayout:
    """Every zone path of one project, rooted at `root`."""

    root: Path
    legacy_record: bool = False

    # The authored zone and the releases zone.

    @property
    def design(self) -> Path:
        return self.root / _DESIGN

    @property
    def releases(self) -> Path:
        return self.root / _RELEASES

    def release(self, rev: str) -> Path:
        return self.releases / _component(rev, "a release revision")

    @property
    def legacy_root(self) -> Path | None:
        """The prototype record root `hw/`, read only, or None with the `record-migration` flag off."""
        return self.root / _LEGACY_RECORD if self.legacy_record else None

    # The machine zone, `.benchhand/`.

    @property
    def machine(self) -> Path:
        return self.root / _MACHINE

    @property
    def managed_gitignore(self) -> Path:
        return self.machine / ".gitignore"

    @property
    def managed_gitattributes(self) -> Path:
        return self.machine / ".gitattributes"

    @property
    def managed_files(self) -> tuple[Path, Path]:
        return (self.managed_gitignore, self.managed_gitattributes)

    @property
    def state_database(self) -> Path:
        """The default database path; the edge's state directory moves it out of the project (FR-042)."""
        return self.machine / "state.sqlite"

    # A state directory, the edge's state directory variable, outside every zone.

    def state_subfolder(self, state_dir: Path) -> Path:
        """`<state_dir>/<32 hex>/`, this project's subfolder of a state directory (FR-042, research R11).

        The name is the first 32 hex digits of the sha256 of `root`, so `root` must be the resolved absolute
        project path; the caller resolves it, because the layout touches nothing on disk.
        """
        if not self.root.is_absolute():
            raise ValueError(f"a state subfolder needs the resolved absolute project path, got {self.root!r}")
        return state_dir / state_subfolder_digest(self).value

    def state_project_file(self, state_dir: Path) -> Path:
        """`<state_dir>/<32 hex>/project`, which records the project path the subfolder belongs to (FR-042)."""
        return self.state_subfolder(state_dir) / "project"

    def moved_state_database(self, state_dir: Path) -> Path:
        """`<state_dir>/<32 hex>/state.sqlite`, the database a state directory moves out of the project."""
        return self.state_subfolder(state_dir) / self.state_database.name

    @property
    def sealed_root(self) -> Path:
        return self.machine / "sealed"

    def sealed(self, kind: BundleKind) -> Path:
        return self.sealed_root / BundleKind(kind).value

    def sealed_version(self, label: str) -> Path:
        return self.sealed(BundleKind.versions) / _label(label)

    def label_claim(self, label: str, sha12: str) -> Path:
        """`versions/<V>.<sha12>.claim.json`, the claim a seal takes on a label (research R9).

        `sha12` is the first 12 hex digits of the version manifest digest, the claim's `manifest_sha256`.
        """
        if not _SHA12.fullmatch(sha12):
            raise ValueError(f"a claim's digest prefix must be 12 lowercase hex digits, got {sha12!r}")
        return self.sealed(BundleKind.versions) / f"{_label(label)}.{sha12}.claim.json"

    @property
    def objects(self) -> Path:
        return self.machine / "objects"

    @property
    def object_files(self) -> Path:
        return self.objects / "sha256"

    def object_file(self, sha256: str) -> Path:
        return self.object_files / _sha256(sha256)

    @property
    def object_pins(self) -> Path:
        return self.objects / "pins"

    def object_pin(self, holder: str, sha256: str) -> Path:
        # STUB(research R4:74): the holder is a process identity, which has no contract yet, so only the
        # one-component guard keeps it inside pins/.
        return self.object_pins / _component(holder, "a pin holder") / _sha256(sha256)

    @property
    def staging(self) -> Path:
        return self.machine / "staging"

    def staged_build(self, job_id: str) -> Path:
        return self.staging / _job(job_id)

    def staged_build_manifest(self, job_id: str) -> Path:
        """`build.json`, the staged build's complete mark, written last (FR-022)."""
        return self.staged_build(job_id) / "build.json"

    def seal_intent(self, job_id: str) -> Path:
        """`seal.json`, written before the seal's commit point (FR-060, research R6)."""
        return self.staged_build(job_id) / "seal.json"

    def removing_build(self, job_id: str) -> Path:
        """`.removing-<job-id>/`, a stale build folder spec 004's start is removing; never a build (FR-022)."""
        return self.staging / f".removing-{_job(job_id)}"

    def staged_results(self, job_id: str) -> Path:
        return self.staged_build(job_id) / "results"

    def taken_results(self, job_id: str) -> Path:
        return self.staged_build(job_id) / "results.taken"

    def seal_assembly(self, pid: int, identity: str) -> Path:
        return self.staging / f".seal-{int(pid)}-{_component(identity, 'a seal identity')}"

    def work(self, unit: str) -> Path:
        return self.machine / "work" / _component(unit, "a work unit")

    @property
    def logs(self) -> Path:
        return self.machine / "logs"

    @property
    def audit_logs(self) -> Path:
        return self.logs / "audit"

    @property
    def job_logs(self) -> Path:
        return self.logs / "jobs"

    @property
    def rules(self) -> Path:
        return self.machine / "rules"

    @property
    def flow(self) -> Path:
        return self.machine / "flow"

    def flow_commit(self, decision_id: str) -> Path:
        return self.flow / "commits" / _matching(decision_id, _DECISION, "a decision id")

    @property
    def flow_lock(self) -> Path:
        return self.flow / ".lock"

    @property
    def jobs(self) -> Path:
        return self.machine / "jobs"

    def job_fence(self, job_id: str) -> Path:
        return self.jobs / f"{_job(job_id)}.fence"


def state_subfolder_digest(layout: ProjectLayout) -> Digest:
    """`layout`'s state subfolder name as a `Digest`: the first 32 hex digits of the sha256 of its resolved
    absolute root (FR-042, research R11), a layout digest position a finding shows as itself (FR-065)."""
    if not layout.root.is_absolute():
        raise ValueError("a state subfolder needs the resolved absolute project path")
    return Digest(_DIGEST_MINT, hashlib.sha256(os.fsencode(layout.root)).hexdigest()[:32])
