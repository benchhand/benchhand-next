# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The benchhand CLI. Most subcommands arrive with Phase 3 (ADR-0001)."""

from pathlib import Path
from typing import TYPE_CHECKING, Annotated

import typer

from benchhand.flags import (
    FLAGS_FILE,
    FLOW_MIGRATION,
    RECORD_MIGRATION,
    BooleanFlag,
    FlagDecisions,
    decide,
    file_provider,
)

if TYPE_CHECKING:
    from benchhand_core.record.migrate import Migration

app = typer.Typer(no_args_is_help=True, help="benchhand: agent-guided mechanical CAD.")
record = typer.Typer(no_args_is_help=True, help="Work on a project's hw/ record.")
app.add_typer(record, name="record")
flow = typer.Typer(no_args_is_help=True, help="Work on a project's flow profile.")
app.add_typer(flow, name="flow")


@app.callback()
def root() -> None:
    """benchhand: agent-guided mechanical CAD."""


@app.command()
def version() -> None:
    """Print the benchhand version."""
    from importlib.metadata import version as v

    typer.echo(v("benchhand"))


@record.callback()
def record_group(ctx: typer.Context) -> None:
    """Work on a project's hw/ record."""
    if not isinstance(ctx.obj, FlagDecisions):
        ctx.obj = decide(file_provider())


@record.command("migrate")
def record_migrate(
    ctx: typer.Context,
    hw: Annotated[Path | None, typer.Argument(help="The project's hw/ directory.")] = None,
    apply: Annotated[bool, typer.Option("--apply", help="Write the changes; else print them.")] = False,
    resume: Annotated[
        bool, typer.Option("--resume", help="With --apply: finish a stopped apply from its backup.")
    ] = False,
    undo: Annotated[
        Path | None,
        typer.Option("--undo", help="Put back the files an apply changed, from BACKUP.", metavar="BACKUP"),
    ] = None,
) -> None:
    """Experimental, not offered in this release: migrate a prototype record (record_version 2) to record
    version 3. Off unless the record-migration feature flag is on.

    A dry run unless --apply, which first backs up the files it changes to .benchhand/migrate-backups/. Stop
    every other process that writes under hw/ first."""
    decisions = ctx.find_object(FlagDecisions)
    if decisions is None or not decisions.record_migration:
        _refuse_disabled()
    from benchhand_core.record.migrate import migrate
    from benchhand_core.record.migrate import undo as undo_migration

    if undo is not None:
        if hw is not None or apply or resume:
            typer.echo("--undo BACKUP takes no HW, --apply or --resume", err=True)
            raise typer.Exit(2)
        _print_migration(undo_migration(undo), diffs=False, undoing=True)
        return
    if hw is None or hw.absolute().name != "hw" or (resume and not apply):
        typer.echo(f"{hw}: expected the project's hw/ directory (--resume needs --apply)", err=True)
        raise typer.Exit(2)
    result = migrate(hw.absolute().parent, apply=apply, resume=resume)
    _print_migration(result, diffs=not apply, undoing=False)


@flow.callback()
def flow_group(ctx: typer.Context) -> None:
    """Work on a project's flow profile."""
    if not isinstance(ctx.obj, FlagDecisions):
        ctx.obj = decide(file_provider())


@flow.command("migrate")
def flow_migrate(
    ctx: typer.Context,
    hw: Annotated[Path, typer.Argument(help="The project's hw/ directory.")],
    apply: Annotated[
        str | None,
        typer.Option(
            "--apply", help="Make the move the preview of DIGEST showed; else preview it.", metavar="DIGEST"
        ),
    ] = None,
) -> None:
    """Experimental, not offered in this release: move a project to the hybrid flow profile. Off unless the
    flow-migration feature flag is on.

    A preview unless --apply, which takes the digest the preview printed and changes nothing unless the record
    still gives that preview."""
    decisions = ctx.find_object(FlagDecisions)
    if decisions is None or not decisions.flow_migration:
        _refuse_disabled(FLOW_MIGRATION, "flow migrate")
    from benchhand.cli.flow_migrate import run

    run(hw, apply)


def _refuse_disabled(flag: BooleanFlag = RECORD_MIGRATION, command: str = "record migrate") -> None:
    """Print the feature.disabled finding for `command`, behind `flag`, and exit 1, as for any refusal."""
    typer.echo(
        f"error feature.disabled {flag.key}: benchhand {command} is not offered in this "
        "release; nothing was changed"
    )
    typer.echo(f'  fix: to try it anyway, set flags.{flag.key}.defaultVariant to "on" in {FLAGS_FILE}')
    raise typer.Exit(1)


def _print_migration(result: "Migration", *, diffs: bool, undoing: bool) -> None:
    """Print a Migration: the changes (with diffs on a dry run), the findings, and the counts; exit 1 on a
    refusal or a failure."""
    from benchhand_core.record.migrate import MigrationStatus

    for change in result.changes:
        typer.echo(f"# {change.path}: {', '.join(change.rules)}")
        if diffs:
            typer.echo(change.diff(), nl=False)
    for finding in (*result.findings, *result.remaining):
        where = f"{finding.path}{'#' + finding.pointer if finding.pointer else ''}"
        typer.echo(f"{finding.severity.value} {finding.code} {where}: {finding.message}")
        if finding.action:
            typer.echo(f"  fix: {finding.action}")
    if result.recovery is not None and not undoing:
        typer.echo(f"to undo: {result.recovery}")
    if undoing:
        shown = str(len(result.written))
    elif diffs:
        shown = str(len(result.changes))
    else:
        shown = f"{len(result.written)} of {len(result.changes)}"
    typer.echo(f"{result.status.value}: {shown} files")
    if result.status in (MigrationStatus.refused, MigrationStatus.failed) or result.refusals:
        raise typer.Exit(1)
