# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The benchhand CLI package: `main` is the console script, `app` the Typer app (spec 009)."""

from benchhand.cli.app import app


def main() -> None:
    """Run the CLI."""
    app()


__all__ = ["app", "main"]
