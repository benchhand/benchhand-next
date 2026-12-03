# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""`benchhand flow migrate`: the opt-in move to the hybrid flow profile (spec 001, FR-075). A preview unless
`--apply DIGEST`, as `record migrate` is a dry run unless `--apply`: the preview prints its digest and the command
that applies it, and the apply refuses, changing nothing, unless the record still gives that same preview.

The command runs the same call as the `flow.migrate` tool body, `migration_surface.run_migration`, outside the
chain, as `record migrate` does; no edge-to-chain path exists yet (spec 011, FR-022)."""

from __future__ import annotations

import datetime
import shlex
from pathlib import Path

import typer
from benchhand_contracts import Finding, violations
from benchhand_core.flow.migration_surface import (
    MigrationArguments,
    MigrationCall,
    MigrationTarget,
    profile_unavailable,
    run_migration,
)

INPUT_SCHEMA_ID = "https://benchhand.github.io/benchhand/contracts/flow/migration.schema.json"
NOT_AVAILABLE = "not available"


def hybrid_target() -> MigrationTarget | None:
    """The loaded hybrid profile and the preview's facts, or None where they can't be loaded.

    STUB(bhn-fl87): the command line has no CEL host adapter or verified rule lists to load the hybrid profile
    with, so it answers None and the command fails closed with `flow.migration.profile_unavailable`."""
    return None


def _arguments(digest: str | None) -> MigrationArguments | None:
    """The tool's arguments for a preview, or for an apply of `digest`; None when the contract refuses them."""
    wire: dict[str, object] = {} if digest is None else {"apply": True, "preview_sha256": digest}
    if violations(INPUT_SCHEMA_ID, wire):
        return None
    return MigrationArguments.model_validate(wire)


def _finding_line(finding: Finding) -> list[str]:
    where = f"{finding.path or ''}{'#' + finding.pointer if finding.pointer else ''}"
    lines = [f"{finding.severity.value} {finding.code} {where}: {finding.message}"]
    if finding.action:
        lines.append(f"  fix: {finding.action}")
    return lines


def _listed(label: str, available: bool, values: list[str]) -> str:
    if not available:
        return f"{label}: {NOT_AVAILABLE}"
    return f"{label}: {', '.join(values) if values else 'none'}"


def _state_word(current: bool, stale: bool, unconfirmed: bool) -> str:
    if stale:
        return "stale"
    if unconfirmed:
        return "unconfirmed"
    return "current" if current else "not current"


def _sections(call: MigrationCall) -> list[str]:
    """The preview's sections, one line each, with a line for each commitment and state."""
    shown = call.result.preview
    phase = shown.phase.value
    lines = [f"phase: {f'{phase.label} ({phase.id})' if phase is not None else NOT_AVAILABLE}"]
    commitments = shown.commitments.value
    lines.append(f"commitments to add: {len(commitments) if commitments is not None else NOT_AVAILABLE}")
    for commitment in commitments or ():
        source = commitment.migrated_from or commitment.decision
        lines.append(f"  {commitment.kind.value} on {commitment.version} from {source}")
    judged = shown.states.value
    lines.append(
        f"commitment states: {NOT_AVAILABLE if judged is None else f'on {judged.version or "no version"}'}"
    )
    for state in judged.states if judged is not None else ():
        word = _state_word(state.current, state.stale, state.unconfirmed)
        lines.append(f"  {state.kind.value} {state.decision}: {word}")
    kept = [f"{gate.decision} ({gate.gate})" for gate in shown.kept]
    lines.append(_listed("gate decisions kept", True, kept))
    lines.append(
        _listed("failed versions", shown.failed_versions.available, shown.failed_versions.value or [])
    )
    checks = [str(check) for check in shown.expected_checks.value or ()]
    lines.append(_listed("newly expected checks", shown.expected_checks.available, checks))
    lines.append(_listed("unscoped acceptances", True, list(shown.unscoped_acceptances)))
    return lines


def render(call: MigrationCall, hw: str) -> list[str]:
    """The lines `benchhand flow migrate` prints for `call`, run on the hw/ directory the user named as `hw`."""
    shown = call.result.preview
    lines = [f"status: {shown.status.value}", f"digest: {shown.preview_sha256}", *_sections(call)]
    for finding in call.findings:
        lines += _finding_line(finding)
    if call.result.applied:
        lines.append("applied: the project runs under the hybrid flow profile")
    elif shown.status.value == "ready":
        lines.append(f"to apply: benchhand flow migrate --apply {shown.preview_sha256} {shlex.quote(hw)}")
    if not call.result.applied:
        lines.append(f"{'refused' if call.refused else shown.status.value}: nothing was changed")
    return lines


def run(hw: Path, digest: str | None) -> None:
    """Preview the move of the project whose hw/ directory is `hw`, or apply the preview of `digest`. Exit 2 on
    bad arguments, and 1 when the preview or the apply is refused."""
    arguments = _arguments(digest)
    if hw.absolute().name != "hw" or arguments is None:
        typer.echo(
            f"{hw}: expected the project's hw/ directory (--apply takes the digest the preview printed)",
            err=True,
        )
        raise typer.Exit(2)
    target = hybrid_target()
    if target is None:
        for line in [*_finding_line(profile_unavailable()), "refused: nothing was changed"]:
            typer.echo(line)
        raise typer.Exit(1)
    call = run_migration(hw.absolute().parent, arguments, target, today=datetime.date.today())
    for line in render(call, str(hw)):
        typer.echo(line)
    if call.refused or call.result.preview.status.value == "refused":
        raise typer.Exit(1)
