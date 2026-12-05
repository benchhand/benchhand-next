# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The surface of the opt-in migration to the hybrid profile (spec 001, FR-075): the call that the `flow.migrate`
tool body runs over `migration.preview` and `migration.migrate`, with its result in the shape of the contract
flow/migration (ADR-0017).

A call previews by default and writes nothing. Its result carries `preview_sha256`, the digest that binds the whole
preview, the project the engine judged included, so a preview of one copy never authorizes another. An apply passes
that digest back. The call previews again, and refuses a digest that isn't the new preview's with
`flow.migration.preview_changed` and the new preview, writing nothing. Otherwise it hands that preview to
`migrate`, which judges it again under the flock and refuses with its own findings unless the record still gives
it and it shows every section (FR-075). A finding here is fixed text or the engine's own, never a record value or a
host path (FR-064).

STUB(bhn-bmzl): `NO_FACTS` answers None for every fact, so a preview through it shows the facts' sections as not
available and an apply refuses, until the activation builder implements `MigrationFacts`."""

from __future__ import annotations

import datetime
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, ClassVar

from benchhand_contracts import Finding
from benchhand_contracts.checked import SchemaCheckedModel
from benchhand_contracts.models.flow.migration_schema import (
    FlowMigrateArgumentsProvisional,
    MigrationResult,
)
from benchhand_contracts.models.record.decision_schema import CommitmentKind
from benchhand_contracts.models.record.product_schema import BasisItem, Commitment
from pydantic import BaseModel

from benchhand_core.flow.boundary import WriteBoundary
from benchhand_core.flow.decisions import RecordStoreDecisionWriter
from benchhand_core.flow.definition import Flow
from benchhand_core.flow.files import FlowFileError
from benchhand_core.flow.findings import PREVIEW_CHANGED, PROFILE_UNAVAILABLE
from benchhand_core.flow.migration import (
    JudgedCommitments,
    MigrationFacts,
    MigrationPreview,
    PreviewStatus,
    Unavailable,
    migrate,
    preview,
)
from benchhand_core.middleware.digest import canonical_sha256
from benchhand_core.record import documents
from benchhand_core.record.errors import RecordTooLargeError
from benchhand_core.record.finding import error
from benchhand_core.record.model import Record
from benchhand_core.storage.fences import FenceError

__all__ = [
    "NO_FACTS",
    "PROFILE_UNAVAILABLE",
    "RESULT_SCHEMA_ID",
    "CheckedMigrationResult",
    "MigrationArguments",
    "MigrationCall",
    "MigrationTarget",
    "profile_unavailable",
    "run_migration",
]

MigrationArguments = FlowMigrateArgumentsProvisional
"""The arguments of `flow.migrate`, the contract's input model."""

RESULT_SCHEMA_ID = (
    "https://benchhand.github.io/benchhand/contracts/flow/migration.schema.json#/$defs/MigrationResult"
)

_PRODUCT = documents.PRODUCT.path
_CHANGED = "the record changed after the preview, so the migration shows its preview again before it runs"
_NO_PROFILE = "the hybrid flow profile can't be loaded here yet, so the migration can't preview or run"


class CheckedMigrationResult(SchemaCheckedModel, MigrationResult):
    """A `flow.migrate` result, refused with a `ContractRefusal` unless it matches the published schema, whose
    `if`/`then`/`else` the generated model drops."""

    published_schema_id: ClassVar[str] = RESULT_SCHEMA_ID


@dataclass(frozen=True)
class MigrationTarget:
    """What the edge supplies: the loaded hybrid profile, and the facts the preview reads beyond the record."""

    flow: Flow
    facts: MigrationFacts


class _NoFacts:
    """A `MigrationFacts` that can supply no fact. STUB(bhn-bmzl): the activation builder replaces it."""

    def version_record(self, version: str) -> Record | None:
        return None

    def sealed_basis(self, kind: CommitmentKind, version: str) -> Sequence[BasisItem] | None:
        return None

    def commitment_states(self, commitments: Sequence[Commitment]) -> JudgedCommitments | None:
        return None

    def failed_versions(self) -> Sequence[str] | None:
        return None

    def newly_expected_checks(self) -> Sequence[str] | None:
        return None

    def migrated_gate_version(self, decision: str) -> str | None:
        return None


NO_FACTS: MigrationFacts = _NoFacts()


@dataclass(frozen=True)
class MigrationCall:
    """What one call did: the result, the call's own findings (the preview's, or the apply's), and whether an
    apply was refused, which is an apply that didn't make the move on a record that doesn't run under the hybrid
    profile already."""

    result: CheckedMigrationResult
    findings: tuple[Finding, ...]
    refused: bool = False


def profile_unavailable() -> Finding:
    """The refusal of a call made where the hybrid profile can't be loaded."""
    return error(PROFILE_UNAVAILABLE, _PRODUCT, _NO_PROFILE)


def _wire(model: BaseModel) -> Any:
    return model.model_dump(mode="json", by_alias=True, exclude_none=True)


def _section(value: object) -> dict[str, Any]:
    """A section: its value when available, and no value at all when it isn't, never an empty list."""
    if isinstance(value, Unavailable):
        return {"available": False}
    if isinstance(value, BaseModel):
        return {"available": True, "value": _wire(value)}
    if isinstance(value, JudgedCommitments):
        states = [_wire(state) for state in value.states]
        judged = {"states": states} if value.version is None else {"version": value.version, "states": states}
        return {"available": True, "value": judged}
    if not isinstance(value, tuple):
        raise TypeError("a preview section is a model, a judgment, a tuple or not available")
    return {
        "available": True,
        "value": [_wire(item) if isinstance(item, BaseModel) else item for item in value],
    }


def _preview_wire(judged: MigrationPreview) -> dict[str, Any]:
    """The preview as the contract has it, with `preview_sha256`, the digest of everything else it holds and the
    project the engine judged."""
    shown: dict[str, Any] = {
        "status": judged.status.value,
        "phase": _section(judged.phase),
        "commitments": _section(judged.commitments),
        "states": _section(judged.states),
        "kept": [{"decision": kept.decision, "gate": kept.gate} for kept in judged.kept],
        "failed_versions": _section(judged.failed_versions),
        "expected_checks": _section(judged.expected_checks),
        "unscoped_acceptances": list(judged.unscoped_acceptances),
        "findings": [finding.to_wire() for finding in judged.findings],
    }
    digest = canonical_sha256({"preview": shown, "project": judged.project})
    return {**shown, "preview_sha256": digest}


def _result(judged: MigrationPreview, *, applied: bool) -> CheckedMigrationResult:
    return CheckedMigrationResult.model_validate({"applied": applied, "preview": _preview_wire(judged)})


def _apply(
    root: Path, target: MigrationTarget, judged: MigrationPreview, today: datetime.date
) -> MigrationCall:
    """Hand `judged`, the preview the user's digest named, to the engine's migration."""
    boundary = WriteBoundary(root, RecordStoreDecisionWriter())
    try:
        outcome = migrate(boundary, target.flow, target.facts, judged, today=today)
    except FlowFileError as failure:
        return MigrationCall(_result(judged, applied=False), (failure.finding(),), refused=True)
    except RecordTooLargeError as failure:
        return MigrationCall(_result(judged, applied=False), tuple(failure.findings()), refused=True)
    except FenceError as failure:  # FR-069: the flow fence not taken, its own finding kept
        return MigrationCall(_result(judged, applied=False), (failure.refusal.finding,), refused=True)
    refused = not outcome.written and (
        outcome.findings or outcome.preview.status is not PreviewStatus.migrated
    )
    return MigrationCall(
        _result(outcome.preview, applied=outcome.written), outcome.findings, refused=bool(refused)
    )


def run_migration(
    root: Path, arguments: MigrationArguments, target: MigrationTarget, *, today: datetime.date
) -> MigrationCall:
    """Preview the move of the project at `root` to `target`'s hybrid profile, or, with `arguments.apply`, make it
    on the preview that `arguments.preview_sha256` names, dated `today`."""
    judged = preview(root, target.flow, target.facts)
    shown = _result(judged, applied=False)
    if not arguments.apply:
        return MigrationCall(shown, judged.findings)
    if arguments.preview_sha256 != shown.preview.preview_sha256:
        return MigrationCall(shown, (error(PREVIEW_CHANGED, _PRODUCT, _CHANGED),), refused=True)
    return _apply(root, target, judged, today)
