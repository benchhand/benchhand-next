# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Nothing tracked runs ``tsp install``, ``tsp init`` or a bare ``tsp``.

``contracts/osv-scanner.toml`` ignores the tar advisories in the lockfile because the only code that calls tar
is ``@typespec/compiler``'s package download, which ``tsp install`` and ``tsp init`` run and ``tsp compile``
doesn't. The ignore is honest only while no script, recipe, workflow or task here runs those commands, so this
test fails when one does."""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]

# `tsp` as a command word (not `main.tsp`, `tsp-output` or `@typespec/tsp`) followed by nothing, a command
# separator, an option, or one of the subcommands that download packages.
SHELL_RUN = re.compile(r"(?<![\w.\-])tsp(?=\s*$|\s*[;&|)]|\s+(?:install|init)\b|\s+-)")
# The same in Python source, where the command is an argv list: `[str(tsp), "install"]` or `[str(tsp)]`.
PYTHON_ARGV_RUN = re.compile(r"""\btsp\)?\s*,\s*["'](?:install|init)["']|\[\s*(?:str\()?tsp\)?\s*\]""")
# The tracked files that hold commands. Prose (docs, specs) and the prototype's reference tree may name the
# commands to forbid them.
SHELL_FILE = re.compile(r"(?:^|/)(?:justfile|mise\.toml)$|\.(?:sh|just|yml|yaml)$")
EXCLUDED = re.compile(r"^(?:reference|docs|specs|\.specify|tests/fixtures)/")


def tsp_runs(text: str, *, python: bool = False) -> list[str]:
    """The lines of ``text`` that run ``tsp`` without a subcommand, or with ``install`` or ``init``."""
    pattern = PYTHON_ARGV_RUN if python else SHELL_RUN
    joined = text.replace("\\\n", " ")
    return [
        line.strip()
        for line in joined.splitlines()
        if not line.lstrip().startswith("#") and pattern.search(line)
    ]


def tracked_files() -> list[Path]:
    listing = subprocess.run(
        ["git", "ls-files", "-z"], cwd=REPO_ROOT, capture_output=True, text=True, check=True
    ).stdout
    return [Path(name) for name in listing.split("\0") if name and not EXCLUDED.match(name)]


def commands_in(path: Path) -> list[str]:
    """The offending lines of one tracked file, or an empty list for a file that holds no commands."""
    text = (REPO_ROOT / path).read_text(encoding="utf-8", errors="replace")
    if path.name == "package.json":
        scripts = json.loads(text).get("scripts", {})
        return [line for command in scripts.values() for line in tsp_runs(str(command))]
    if path.suffix == ".py" and path.parts[0] != "tests":
        return tsp_runs(text, python=True)
    if SHELL_FILE.search(path.as_posix()):
        return tsp_runs(text)
    return []


@pytest.mark.parametrize(
    "line",
    [
        "tsp install",
        "pnpm exec tsp install --save-package-manager",
        "{{bin}}/tsp init",
        "cd contracts && npx tsp",
        "tsp --help",
        "tsp; echo done",
        "tsp \\\n  install",
    ],
)
def test_a_line_that_downloads_packages_or_has_no_subcommand_is_flagged(line: str) -> None:
    assert tsp_runs(line)


@pytest.mark.parametrize(
    "line",
    [
        "tsp compile . --warn-as-error",
        '../{{bin}}/tsp format --check "**/*.tsp"',
        "for tool in tsp jsonschema; do",
        "ls contracts/tsp-output",
        "# run tsp install once",
        "node main.tsp",
    ],
)
def test_a_line_that_compiles_formats_or_only_names_the_tool_is_not_flagged(line: str) -> None:
    assert not tsp_runs(line)


def test_python_argv_that_downloads_packages_is_flagged() -> None:
    assert tsp_runs('command = [str(tsp), "install"]', python=True)
    assert tsp_runs("command = [str(tsp)]", python=True)
    assert not tsp_runs('command = [str(tsp), "compile", "."]', python=True)


def test_the_checkout_has_files_to_scan() -> None:
    scanned = [path for path in tracked_files() if path.name == "justfile" or path.name == "emit.py"]
    assert {path.name for path in scanned} == {"justfile", "emit.py"}


def test_no_tracked_command_runs_tsp_install_or_tsp_without_a_subcommand() -> None:
    offenders = {path.as_posix(): lines for path in tracked_files() if (lines := commands_in(path))}
    assert not offenders, (
        "`tsp install`, `tsp init` and a bare `tsp` download packages through tar, whose advisories "
        f"contracts/osv-scanner.toml ignores on the grounds that nothing runs them: {offenders}"
    )
