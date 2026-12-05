# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Named, exact allowances for the breaking-change check (docs/contract/versioning.md, Allowed changes).

Each file under ``ALLOW_DIR`` holds the allowances for one contract, and each allowance names one
reported change by six match keys: the contract path, the JSON pointer, the rule ID, the ``x-version``
before and after, and the fingerprint, the digest of the contract's whole version transition: its document
and every document it references, on both sides (:mod:`contracts_gen.breaking_digest`). Two more keys,
``reason`` and ``ruling``, record why and who approved it. A reported change is allowed only by an
allowance that matches all six exactly; a contract whose transition has no digest takes none. An allowance
that matches no reported change is an error, so that none outlives the change it was written for. A
malformed file is an error too, never skipped, and its diagnostics are fixed text: they name the file, the
entry index and the key path, never a value read from it.

The allowance format is a tool-internal config of the contract generator, not a message or record
shape, so ADR-0017's "contracts/ is the only source of shapes" doesn't cover it (ADR-0017,
Consequences).
"""

from __future__ import annotations

import os
import re
import stat
import sys
import tomllib
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Self
from urllib.parse import quote

from pydantic import BaseModel, ConfigDict, ValidationError, field_validator, model_validator

from .breaking import BreakingChange, ContractReport, compare_contracts, contracts_against
from .breaking_digest import (
    CONTRACT,
    Inapplicable,
    ReadFault,
    Side,
    base_side,
    read_regular,
    resolve_commit,
    transition_digest,
    tree_side,
)
from .sources import SCHEMA_SUFFIX

ALLOW_DIR = "tools/gen/breaking-allow"
README = "README.md"
"""The one file in ``ALLOW_DIR`` that isn't an allowance file."""
ALLOW_SUFFIX = ".toml"
MAX_VERSION_DIGITS = 9
"""The most digits a part of an ``x-version`` may have, so a part never becomes a huge integer."""
VERSION_PART = rf"(0|[1-9][0-9]{{0,{MAX_VERSION_DIGITS - 1}}})"
VERSION = re.compile(rf"{VERSION_PART}\.{VERSION_PART}\.{VERSION_PART}")
"""An ``x-version``: MAJOR.MINOR.PATCH, with no pre-release or build part."""
POINTER = re.compile(r"(/([^~/]|~[01])*)*")
"""An RFC 6901 JSON pointer: ``""``, or ``/``-prefixed reference tokens whose only escapes are ``~0`` and
``~1``. Its syntax only: an allowance's pointer matches a report's by exact string."""
RULE = re.compile(r"[a-z][a-z0-9]*(-[a-z0-9]+)*")
FINGERPRINT = re.compile(r"[0-9a-f]{64}")
CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]")
"""Every C0 and C1 control character, DEL, and the line and paragraph separators: a superset of what
``str.splitlines`` breaks at."""
SAFE_KEY_PLACEHOLDER = "<unknown key>"
TOML_POSITION = re.compile(r"\(at line ([0-9]+), column ([0-9]+)\)$")
NOT_A_CONTRACT = "not a contract path below the schemas directory (*.schema.json)"
NOT_A_POINTER = (
    "a JSON pointer is empty or starts with '/', escapes '~' only as ~0 or ~1, and has no control character"
)
NOT_A_RULE = "not a rule ID (lowercase words joined by '-')"
NOT_A_VERSION = f"an x-version is MAJOR.MINOR.PATCH, each part at most {MAX_VERSION_DIGITS} digits"
NOT_A_FINGERPRINT = "a fingerprint is a sha256 digest: 64 lowercase hex digits"
NOT_ONE_LINE = "one line with no control character, not blank"
MAJOR_BUMP = "a major bump announces its breaking changes and needs no allowance"
NOT_HIGHER = "to_version must be higher than from_version"
NO_TABLE = "at least one [[allow]] table"
VALIDATOR_MESSAGES = frozenset(
    (NOT_A_CONTRACT, NOT_A_POINTER, NOT_A_RULE, NOT_A_VERSION, NOT_A_FINGERPRINT, NOT_ONE_LINE)
    + (MAJOR_BUMP, NOT_HIGHER, NO_TABLE)
)
"""The validators' own fixed messages: the only error text passed through as it is."""
NOT_TOML = "not valid TOML"
NOT_PARSED = "not valid TOML, or a value past what the TOML parser can read"

Key = tuple[str, str, str, str | None, str | None, str | None]
"""Contract path, JSON pointer, rule ID, from-version, to-version and fingerprint; a report's absent
version, and the digest of a transition that has none, is ``None``, which no allowance has."""


class AllowlistError(Exception):
    """An allowance file is malformed, misnamed, or repeats an allowance, or the directory isn't plain."""


class Allowance(BaseModel):
    """One reported change that the contract owner ruled harmless, for one version transition."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    contract: str
    """The published path below the schemas directory, as the report names it."""
    pointer: str
    """The exact JSON pointer of the reported change; ``""`` is the whole schema."""
    rule: str
    from_version: str
    to_version: str
    fingerprint: str
    """:func:`~contracts_gen.breaking_digest.transition_digest` of the contract's transition, as the check
    prints it for an unallowed change."""
    reason: str
    """One line: why the change refuses no instance that the old schema accepted."""
    ruling: str
    """The PR, review comment or decision that approved it."""

    @field_validator("contract")
    @classmethod
    def _is_contract(cls, value: str) -> str:
        if not CONTRACT.fullmatch(value) or "/." in value:
            raise ValueError(NOT_A_CONTRACT)
        return value

    @field_validator("pointer")
    @classmethod
    def _is_pointer(cls, value: str) -> str:
        if CONTROL.search(value) or not POINTER.fullmatch(value):
            raise ValueError(NOT_A_POINTER)
        return value

    @field_validator("rule")
    @classmethod
    def _is_rule(cls, value: str) -> str:
        if not RULE.fullmatch(value):
            raise ValueError(NOT_A_RULE)
        return value

    @field_validator("from_version", "to_version")
    @classmethod
    def _is_version(cls, value: str) -> str:
        if not VERSION.fullmatch(value):
            raise ValueError(NOT_A_VERSION)
        return value

    @field_validator("fingerprint")
    @classmethod
    def _is_fingerprint(cls, value: str) -> str:
        if not FINGERPRINT.fullmatch(value):
            raise ValueError(NOT_A_FINGERPRINT)
        return value

    @field_validator("reason", "ruling")
    @classmethod
    def _one_line(cls, value: str) -> str:
        if CONTROL.search(value) or not value.strip():
            raise ValueError(NOT_ONE_LINE)
        return value

    @model_validator(mode="after")
    def _one_minor_transition(self) -> Self:
        before, after = _parts(self.from_version), _parts(self.to_version)
        if after[0] != before[0]:
            raise ValueError(MAJOR_BUMP)
        if after <= before:
            raise ValueError(NOT_HIGHER)
        return self

    @property
    def key(self) -> Key:
        return (
            self.contract,
            self.pointer,
            self.rule,
            self.from_version,
            self.to_version,
            self.fingerprint,
        )


class AllowFile(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    allow: list[Allowance]

    @field_validator("allow")
    @classmethod
    def _not_empty(cls, value: list[Allowance]) -> list[Allowance]:
        if not value:
            raise ValueError(NO_TABLE)
        return value


KNOWN_KEYS = frozenset(Allowance.model_fields) | frozenset(AllowFile.model_fields)
FIXED_MESSAGES = {
    "missing": "missing",
    "extra_forbidden": "not an allowance key",
    "string_type": "not a string",
    "list_type": "not an array of tables",
    "model_type": "not a table",
}


@dataclass(frozen=True)
class Entry:
    file: str
    """The file name below ``ALLOW_DIR``."""
    index: int
    """The entry's place among the file's ``[[allow]]`` tables, from 0, as in the key path ``allow.0``."""
    allowance: Allowance


@dataclass(frozen=True)
class Verdict:
    reports: list[ContractReport]
    """The reports with the allowed changes taken out."""
    applied: list[tuple[Entry, BreakingChange]]
    unused: list[Entry]


@dataclass(frozen=True)
class Comparison:
    """Where each side reads its documents, and the reports comparing them."""

    before: Side
    after: Side
    reports: list[ContractReport]
    digests: dict[str, str | Inapplicable] = field(default_factory=dict)
    """Each contract's transition digest, or why it has none, once computed."""

    def key(self, report: ContractReport, change: BreakingChange) -> Key:
        digest = self.digest(report.rel_path)
        return (
            report.rel_path,
            change.pointer,
            change.rule,
            report.old_version,
            report.new_version,
            digest if isinstance(digest, str) else None,
        )

    def digest(self, contract: str) -> str | Inapplicable:
        """The contract's transition digest, or why it has none (fail closed)."""
        if contract not in self.digests:
            try:
                self.digests[contract] = transition_digest(contract, self.before, self.after)
            except Inapplicable as error:
                self.digests[contract] = error
        return self.digests[contract]


def allow_file_name(contract: str) -> str:
    """The file for ``contract``: its path without ``.schema.json``, percent-encoded, and ``.toml``.

    ``record/decision.schema.json`` is ``record%2Fdecision.toml``. Percent-encoding with no safe
    characters (``urllib.parse.quote(path, safe="")``) encodes ``/`` and ``%`` itself, so the mapping is
    injective and ``urllib.parse.unquote`` reverses it.
    """
    return quote(contract.removesuffix(SCHEMA_SUFFIX), safe="") + ALLOW_SUFFIX


def load_allowances(allow_dir: Path) -> list[Entry]:
    """Every allowance under ``allow_dir``; none when it doesn't exist.

    A path there that exists but isn't a directory, a symlink, and an entry that isn't a regular file are
    errors.
    """
    try:
        mode = os.lstat(allow_dir).st_mode
    except FileNotFoundError:
        return []
    except OSError as error:
        raise AllowlistError(f"{ALLOW_DIR}: can't be read") from error
    if stat.S_ISLNK(mode):
        raise AllowlistError(f"{ALLOW_DIR}: is a symlink, not a directory")
    if not stat.S_ISDIR(mode):
        raise AllowlistError(f"{ALLOW_DIR}: exists but is not a directory")
    entries: list[Entry] = []
    try:
        names = sorted(os.listdir(allow_dir))
    except OSError as error:
        raise AllowlistError(f"{ALLOW_DIR}: can't be listed") from error
    for name in names:
        content = _read_regular(allow_dir, name)
        if name != README:
            entries += _parse_file(_safe_name(name), content)
    _refuse_duplicates(entries)
    return entries


def apply_allowances(comparison: Comparison, entries: list[Entry]) -> Verdict:
    """Take each change that an entry matches exactly out of its report."""
    by_key = {entry.allowance.key: entry for entry in entries}
    used: set[Key] = set()
    remaining, applied = [], []
    for report in comparison.reports:
        kept = []
        for change in report.changes:
            entry = by_key.get(comparison.key(report, change))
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
        return _no_base(entries)
    commit = resolve_commit(repo_root, base)
    old, new = contracts_against(repo_root, commit)
    comparison = Comparison(
        base_side(repo_root, commit, old), tree_side(repo_root, new), compare_contracts(old, new)
    )
    verdict = apply_allowances(comparison, entries)
    _print_applied(verdict.applied)
    failed = _print_unallowed(comparison, verdict.reports, base)
    failed |= _print_unused(comparison, verdict.unused, base)
    if not failed:
        print(f"contracts: no unannounced breaking change since {base}")
    return 1 if failed else 0


def _no_base(entries: list[Entry]) -> int:
    """With nothing to compare: skip when there are no allowances, and fail when there are, since none
    of them can be checked against the change it names."""
    if entries:
        print(
            f"contracts: {ALLOW_DIR} holds {len(entries)} allowance(s), but there is no release tag "
            "reachable from HEAD and no --base to compare with, so no allowance can be checked against "
            "a change; tag a release or remove them",
            file=sys.stderr,
        )
        return 1
    print(
        f"contracts: no release tag reachable from HEAD and no allowances in {ALLOW_DIR}; "
        "skipping the breaking-change check"
    )
    return 0


def _read_regular(allow_dir: Path, name: str) -> bytes:
    """The bytes of regular file ``name``; a symlink or any other kind of entry is an error."""
    label = f"{ALLOW_DIR}/{_safe_name(name)}"
    if name != README and not name.endswith(ALLOW_SUFFIX):
        raise AllowlistError(f"{label}: not an allowance file (*{ALLOW_SUFFIX})")
    path = allow_dir / name
    try:
        mode = os.lstat(path).st_mode
    except OSError as error:
        raise AllowlistError(f"{label}: can't be read") from error
    if stat.S_ISLNK(mode):
        raise AllowlistError(f"{label}: is a symlink, not a regular file")
    if not stat.S_ISREG(mode):
        raise AllowlistError(f"{label}: not a regular file")
    try:
        return read_regular(path)
    except ReadFault as fault:
        raise AllowlistError(f"{label}: {fault}") from None


def _parse_file(name: str, content: bytes) -> list[Entry]:
    label = f"{ALLOW_DIR}/{name}"
    try:
        parsed = AllowFile.model_validate(tomllib.loads(content.decode("utf-8")))
    except UnicodeDecodeError as error:
        raise AllowlistError(f"{label}: malformed: not UTF-8 text") from error
    except tomllib.TOMLDecodeError as error:
        raise AllowlistError(f"{label}: malformed: {NOT_TOML}{_toml_position(error)}") from error
    except ValidationError as error:
        raise AllowlistError(f"{label}: malformed: {_validation_text(error)}") from error
    except (ValueError, RecursionError) as error:  # past the parser's integer or nesting limit
        raise AllowlistError(f"{label}: malformed: {NOT_PARSED}") from error
    for index, allowance in enumerate(parsed.allow):
        if allow_file_name(allowance.contract) != name:
            raise AllowlistError(
                f"{label}: allow.{index}.contract: belongs in the file named after its contract, not this one"
            )
    return [Entry(name, index, allowance) for index, allowance in enumerate(parsed.allow)]


def _toml_position(error: tomllib.TOMLDecodeError) -> str:
    """The line and column from a ``tomllib`` error, without its message, which can quote the file."""
    match = TOML_POSITION.search(str(error))
    return f" (line {match[1]}, column {match[2]})" if match else ""


def _validation_text(error: ValidationError) -> str:
    """Each pydantic error as ``<key path>: <fixed text>``; never its input or its own message."""
    parts = []
    for detail in error.errors(include_url=False, include_input=False, include_context=True):
        location = ".".join(_safe_key(part) for part in detail["loc"]) or "<file>"
        parts.append(f"{location}: {_fixed_message(detail)}")
    return "; ".join(parts)


def _fixed_message(detail: Any) -> str:
    """The text of a pydantic error: a validator's own fixed message, or one from ``FIXED_MESSAGES``;
    anything else, such as Python's own text, is ``invalid value``."""
    if detail["type"] == "value_error" and str(detail["ctx"]["error"]) in VALIDATOR_MESSAGES:
        return str(detail["ctx"]["error"])
    return FIXED_MESSAGES.get(detail["type"], "invalid value")


def _safe_key(part: str | int) -> str:
    if isinstance(part, int) or part in KNOWN_KEYS:
        return str(part)
    return SAFE_KEY_PLACEHOLDER


def _safe_name(name: str) -> str:
    """``name`` as printed: a file name with an unprintable character is shown as a placeholder."""
    return name if name.isprintable() and not CONTROL.search(name) else "<unprintable name>"


def _refuse_duplicates(entries: list[Entry]) -> None:
    seen: set[Key] = set()
    for entry in entries:
        if entry.allowance.key in seen:
            raise AllowlistError(
                f"{ALLOW_DIR}/{entry.file}: allow.{entry.index}: repeats an earlier allowance in the file"
            )
        seen.add(entry.allowance.key)


def _print_applied(applied: list[tuple[Entry, BreakingChange]]) -> None:
    for entry, change in applied:
        print(
            f"contracts: allowed by {ALLOW_DIR}/{entry.file}: {_describe(entry)}: {change.detail}; "
            f"reason: {entry.allowance.reason}; ruling: {entry.allowance.ruling}"
        )


def _print_unallowed(comparison: Comparison, reports: list[ContractReport], base: str) -> bool:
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
            hint = _hint(comparison, report, change)
            if hint:
                print(hint, file=sys.stderr)
    return failed


def _hint(comparison: Comparison, report: ContractReport, change: BreakingChange) -> str | None:
    """The keys an allowance for ``change`` needs, fingerprint included, when one can apply at all.

    Fixed text and the six keys, each an ASCII TOML basic string; no schema content. A change whose
    contract's transition has no digest, or whose pointer no TOML string can hold, gets fixed text and no
    keys.
    """
    if not _allowable(report):
        return None
    printed = comparison.digest(report.rel_path)
    if isinstance(printed, Inapplicable):
        return f"    no allowance can apply to this change: {printed}"
    names = ("contract", "pointer", "rule", "from_version", "to_version", "fingerprint")
    values = (report.rel_path, change.pointer, change.rule, report.old_version, report.new_version, printed)
    strings = [_toml_string(value or "") for value in values]
    if None in strings:
        return (
            "    no allowance can apply to this change: its pointer holds a lone surrogate, which TOML can't"
        )
    text = ", ".join(f"{name} = {string}" for name, string in zip(names, strings, strict=True))
    return f"    allowance keys for {ALLOW_DIR}/{allow_file_name(report.rel_path)}: {text}"


def _toml_string(value: str) -> str | None:
    """``value`` as an ASCII TOML basic string, or ``None`` for a lone surrogate, which TOML can't hold.

    ``"`` and ``\\`` are escaped, printable ASCII is kept, and every other character is a ``\\uXXXX`` or,
    past the Basic Multilingual Plane, a ``\\UXXXXXXXX`` escape.
    """
    parts = []
    for char in value:
        code = ord(char)
        if 0xD800 <= code <= 0xDFFF:
            return None
        if char in '"\\':
            parts.append("\\" + char)
        elif 0x20 <= code < 0x7F:
            parts.append(char)
        else:
            parts.append(f"\\u{code:04x}" if code <= 0xFFFF else f"\\U{code:08x}")
    return '"' + "".join(parts) + '"'


def _allowable(report: ContractReport) -> bool:
    """Whether an allowance can name a change in ``report``: both versions valid, one minor step."""
    old, new = report.old_version or "", report.new_version or ""
    if not (VERSION.fullmatch(old) and VERSION.fullmatch(new) and CONTRACT.fullmatch(report.rel_path)):
        return False
    return _parts(new)[0] == _parts(old)[0] and _parts(new) > _parts(old)


def _print_unused(comparison: Comparison, unused: list[Entry], base: str) -> bool:
    for entry in unused:
        print(
            f"contracts: {ALLOW_DIR}/{entry.file}: allow.{entry.index}: matches no change "
            f"reported since {base}: {_stale_cause(comparison, entry.allowance)}; update or remove it",
            file=sys.stderr,
        )
    return bool(unused)


def _stale_cause(comparison: Comparison, allowance: Allowance) -> str:
    """Why ``allowance`` matched nothing: the first of its keys that no reported change has."""
    report = next((r for r in comparison.reports if r.rel_path == allowance.contract), None)
    if report is None:
        return "the contract doesn't exist at the base"
    if report.old_version != allowance.from_version:
        return "from_version is not the contract's x-version at the base"
    if report.new_version != allowance.to_version:
        return "to_version is not the contract's x-version in the working tree"
    if not any((c.pointer, c.rule) == (allowance.pointer, allowance.rule) for c in report.changes):
        return "no change at that pointer with that rule"
    digest = comparison.digest(allowance.contract)
    if isinstance(digest, Inapplicable):
        return f"no allowance can apply to this change: {digest}"
    return (
        "the fingerprint differs: the contract, or a document it references, changed since the allowance "
        "was written, or the base holds other content; copy the fingerprint the check prints for the change"
    )


def _describe(entry: Entry) -> str:
    allowance = entry.allowance
    return (
        f"{allowance.contract} {allowance.pointer or '/'} {allowance.rule} "
        f"{allowance.from_version} -> {allowance.to_version}"
    )


def _parts(version: str) -> tuple[int, int, int]:
    major, minor, patch = (int(part) for part in version.split("."))
    return major, minor, patch
