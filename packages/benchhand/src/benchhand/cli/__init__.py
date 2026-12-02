# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The benchhand CLI package: `main` is the console script, `app` the Typer app (spec 009)."""

from benchhand.cli.app import app as cli_app


def main() -> None:
    """Run the CLI."""
    cli_app()


__all__ = ["cli_app", "main"]
