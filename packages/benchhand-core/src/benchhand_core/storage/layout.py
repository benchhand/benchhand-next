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

from dataclasses import dataclass
from pathlib import Path

from benchhand_contracts.models.record.bundle_manifest_schema import BundleKind

_DESIGN = "design"
_RELEASES = "releases"
_MACHINE = ".benchhand"
_LEGACY_RECORD = "hw"


def _component(value: str, what: str) -> str:
    """Return `value` if it names exactly one folder entry, so a joined path stays in its zone."""
    if not value or value in {".", ".."} or "/" in value or "\\" in value or "\0" in value:
        raise ValueError(f"{what} must be one path component, got {value!r}")
    return value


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
        """The default database path; `BENCHHAND_STATE_DIR` moves it out of the project (FR-042)."""
        return self.machine / "state.sqlite"

    @property
    def sealed_root(self) -> Path:
        return self.machine / "sealed"

    def sealed(self, kind: BundleKind) -> Path:
        return self.sealed_root / BundleKind(kind).value

    @property
    def objects(self) -> Path:
        return self.machine / "objects"

    @property
    def object_files(self) -> Path:
        return self.objects / "sha256"

    @property
    def object_pins(self) -> Path:
        return self.objects / "pins"

    @property
    def staging(self) -> Path:
        return self.machine / "staging"

    def staged_build(self, job_id: str) -> Path:
        return self.staging / _component(job_id, "a job id")

    def staged_results(self, job_id: str) -> Path:
        return self.staged_build(job_id) / "results"

    def taken_results(self, job_id: str) -> Path:
        return self.staged_build(job_id) / "results.taken"

    def seal_assembly(self, pid: int, identity: str) -> Path:
        return self.staging / _component(f".seal-{int(pid)}-{identity}", "a seal assembly folder")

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
        return self.flow / "commits" / _component(decision_id, "a decision id")

    @property
    def flow_lock(self) -> Path:
        return self.flow / ".lock"

    @property
    def jobs(self) -> Path:
        return self.machine / "jobs"

    def job_fence(self, job_id: str) -> Path:
        return self.jobs / f"{_component(job_id, 'a job id')}.fence"
