# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Named, exact allowances for the breaking-change check (docs/contract/versioning.md, Allowed changes).

Each file under ``ALLOW_DIR`` holds the allowances for one contract, and each allowance names one
reported change by five keys: the contract path, the JSON pointer, the rule ID, and the ``x-version``
before and after. A reported change is allowed only by an allowance that matches all five exactly. An
allowance that matches no reported change is an error, so that none outlives the transition it was
written for. A malformed file is an error too, never skipped.
"""

from __future__ import annotations

import re
import sys
import tomllib
from collections.abc import Iterable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from .breaking import BreakingChange, ContractReport, check_against
from .sources import SCHEMA_SUFFIX

ALLOW_DIR = "tools/gen/breaking-allow"
README = "README.md"
"""The one file in ``ALLOW_DIR`` that isn't an allowance file."""
ALLOW_SUFFIX = ".toml"
VERSION = re.compile(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")
"""An ``x-version``: MAJOR.MINOR.PATCH, with no pre-release or build part."""

Key = tuple[str, str, str, str | None, str | None]
"""Contract path, JSON pointer, rule ID, from-version and to-version; a report's absent version is
``None``, which no allowance has."""


class AllowlistError(Exception):
    """An allowance file is malformed, misnamed, or repeats an allowance."""


class Allowance(BaseModel):
    """One reported change that the contract owner ruled harmless, for one version transition."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    contract: str = Field(min_length=1)
    """The published path below the schemas directory, as the report names it."""
    pointer: str
    """The exact JSON pointer of the reported change; ``""`` is the whole schema."""
    rule: str = Field(min_length=1)
    from_version: str
    to_version: str
    reason: str = Field(min_length=1)
    """One line: why the change refuses no instance that the old schema accepted."""
    ruling: str = Field(min_length=1)
    """The PR, review comment or decision that approved it."""

    @field_validator("pointer")
    @classmethod
    def _is_pointer(cls, value: str) -> str:
        if value and not value.startswith("/"):
            raise ValueError("a JSON pointer is empty or starts with '/'")
        return value

    @field_validator("from_version", "to_version")
    @classmethod
    def _is_version(cls, value: str) -> str:
        if not VERSION.fullmatch(value):
            raise ValueError("an x-version is MAJOR.MINOR.PATCH")
        return value

    @field_validator("reason", "ruling")
    @classmethod
    def _one_line(cls, value: str) -> str:
        if "\n" in value or not value.strip():
            raise ValueError("one non-blank line")
        return value

    @model_validator(mode="after")
    def _one_minor_transition(self) -> Self:
        before, after = _parts(self.from_version), _parts(self.to_version)
        if after[0] != before[0]:
            raise ValueError("a major bump announces its breaking changes and needs no allowance")
        if after <= before:
            raise ValueError("to_version must be higher than from_version")
        return self

    @property
    def key(self) -> Key:
        return (self.contract, self.pointer, self.rule, self.from_version, self.to_version)


class AllowFile(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    allow: list[Allowance] = Field(min_length=1)


@dataclass(frozen=True)
class Entry:
    file: str
    """The file name below ``ALLOW_DIR``."""
    allowance: Allowance


@dataclass(frozen=True)
class Verdict:
    reports: list[ContractReport]
    """The reports with the allowed changes taken out."""
    applied: list[tuple[Entry, BreakingChange]]
    unused: list[Entry]


def allow_file_name(contract: str) -> str:
    """The file for ``contract``: its path without ``.schema.json``, ``/`` as ``-``, and ``.toml``.

    ``record/decision.schema.json`` is ``record-decision.toml``.
    """
    return contract.removesuffix(SCHEMA_SUFFIX).replace("/", "-") + ALLOW_SUFFIX


def load_allowances(allow_dir: Path) -> list[Entry]:
    """Every allowance under ``allow_dir``; none when it doesn't exist."""
    if not allow_dir.is_dir():
        return []
    entries: list[Entry] = []
    for path in sorted(allow_dir.iterdir()):
        if path.name == README:
            continue
        entries += _load_file(path)
    _refuse_duplicates(entries)
    return entries


def apply_allowances(reports: Iterable[ContractReport], entries: list[Entry]) -> Verdict:
    """Take each change that an entry matches exactly out of its report."""
    by_key = {entry.allowance.key: entry for entry in entries}
    used: set[Key] = set()
    remaining, applied = [], []
    for report in reports:
        kept = []
        for change in report.changes:
            key: Key = (report.rel_path, change.pointer, change.rule, report.old_version, report.new_version)
            entry = by_key.get(key)
            if entry is None:
                kept.append(change)
                continue
            used.add(entry.allowance.key)
            applied.append((entry, change))
        remaining.append(replace(report, changes=tuple(kept)))
    unused = [entry for entry in entries if entry.allowance.key not in used]
    return Verdict(remaining, applied, unused)


def run_check(repo_root: Path, base: str | None, allow_dir: Path) -> int:
    """The breaking-change check with its allowances; prints its findings and returns the exit code."""
    try:
        entries = load_allowances(allow_dir)
    except AllowlistError as error:
        print(f"contracts: {error}", file=sys.stderr)
        return 1
    if base is None:
        print(
            "contracts: no release tag reachable from HEAD; skipping the breaking-change check, "
            f"and the unused-entry check on {len(entries)} allowance(s) in {ALLOW_DIR}"
        )
        return 0
    verdict = apply_allowances(check_against(repo_root, base), entries)
    _print_applied(verdict.applied)
    failed = _print_unallowed(verdict.reports, base) | _print_unused(verdict.unused, base)
    if not failed:
        print(f"contracts: no unannounced breaking change since {base}")
    return 1 if failed else 0


def _load_file(path: Path) -> list[Entry]:
    if path.suffix != ALLOW_SUFFIX or not path.is_file():
        raise AllowlistError(f"{ALLOW_DIR}/{path.name}: not an allowance file (*{ALLOW_SUFFIX})")
    try:
        parsed = AllowFile.model_validate(tomllib.loads(path.read_text(encoding="utf-8")))
    except (tomllib.TOMLDecodeError, ValidationError, UnicodeDecodeError) as error:
        raise AllowlistError(f"{ALLOW_DIR}/{path.name}: malformed: {error}") from error
    for allowance in parsed.allow:
        if allow_file_name(allowance.contract) != path.name:
            raise AllowlistError(
                f"{ALLOW_DIR}/{path.name}: an allowance for {allowance.contract} belongs in "
                f"{allow_file_name(allowance.contract)}"
            )
    return [Entry(path.name, allowance) for allowance in parsed.allow]


def _refuse_duplicates(entries: list[Entry]) -> None:
    seen: set[Key] = set()
    for entry in entries:
        if entry.allowance.key in seen:
            raise AllowlistError(f"{ALLOW_DIR}/{entry.file}: repeats the allowance {_describe(entry)}")
        seen.add(entry.allowance.key)


def _print_applied(applied: list[tuple[Entry, BreakingChange]]) -> None:
    for entry, change in applied:
        print(
            f"contracts: allowed by {ALLOW_DIR}/{entry.file}: {_describe(entry)}: {change.detail}; "
            f"reason: {entry.allowance.reason}; ruling: {entry.allowance.ruling}"
        )


def _print_unallowed(reports: list[ContractReport], base: str) -> bool:
    failed = False
    for report in reports:
        if report.allowed:
            continue
        failed = True
        print(
            f"{report.rel_path}: breaking change since {base} without a major x-version bump "
            f"({report.old_version} -> {report.new_version}):",
            file=sys.stderr,
        )
        for change in report.changes:
            print(f"  {change.pointer or '/'}: {change.rule}: {change.detail}", file=sys.stderr)
    return failed


def _print_unused(unused: list[Entry], base: str) -> bool:
    for entry in unused:
        print(
            f"contracts: {ALLOW_DIR}/{entry.file}: the allowance {_describe(entry)} matches no change "
            f"reported since {base}; remove it",
            file=sys.stderr,
        )
    return bool(unused)


def _describe(entry: Entry) -> str:
    allowance = entry.allowance
    return (
        f"{allowance.contract} {allowance.pointer or '/'} {allowance.rule} "
        f"{allowance.from_version} -> {allowance.to_version}"
    )


def _parts(version: str) -> tuple[int, int, int]:
    major, minor, patch = (int(part) for part in version.split("."))
    return major, minor, patch
