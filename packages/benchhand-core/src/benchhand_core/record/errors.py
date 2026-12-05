# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Typed record errors. Each names the project-relative file and turns into findings with stable codes."""

from __future__ import annotations

from dataclasses import dataclass

from benchhand_contracts import ContractViolation

from benchhand_core.record.contracts import shown_location
from benchhand_core.record.finding import Finding, Severity, error

RECORD_VERSION = 3
SOURCE_VERSIONS = (1, 2)  # the prototype's record_version 2, and PR #319's record version 1 (the same format)
MESSAGE_LIMIT = 300


class RecordError(Exception):
    """A record document that cannot be read or written as its contract requires."""

    code = "record.error"

    def __init__(self, path: str, message: str, *, code: str | None = None) -> None:
        super().__init__(f"{path}: {message}")
        self.path = path
        self.message = message
        if code is not None:
            self.code = code

    def findings(self) -> list[Finding]:
        return [error(self.code, self.path, self.message)]


class RecordMissingError(RecordError):
    code = "record.missing"

    def __init__(self, path: str, message: str = "required record file is missing") -> None:
        super().__init__(path, message)


class RecordReadError(RecordError):
    """A file that is not readable as its format: YAML, CSV columns, decision front matter or file name."""

    code = "record.unreadable"


class AncestryUnprotectedError(RecordError):
    """A write refused because a folder from `/` down to it is one another local user could change (spec 003,
    FR-063; ADR-0025). Its message is the choke point's fixed one: no host path, at most an errno's name."""

    code = "storage.ancestry_unprotected"


class RecordTransactionError(RecordError):
    """The record transaction state stops a read or a write (spec 005, FR-081): a transaction that is open or was
    interrupted (`record.transaction_open`), a record that changed twice during a read (`record.read_inconsistent`),
    or a journal that can't be restored (`record.transaction_unrecoverable`). A read that meets one reports it alone
    and no validity. `cause`, when given, is the located error behind it, such as a refused restore target; its
    findings follow this one's."""

    def __init__(self, path: str, message: str, *, code: str, cause: RecordError | None = None) -> None:
        super().__init__(path, message, code=code)
        self.cause = cause

    def findings(self) -> list[Finding]:
        return [*super().findings(), *(self.cause.findings() if self.cause is not None else [])]


@dataclass(frozen=True)
class WorkLimit:
    """One of FR-041's work bounds: its registry entry (research R16), its value and what it counts, as its
    finding words it."""

    name: str
    value: int
    counted: str


class RecordTooLargeError(RecordError):
    """A document or folder past a work bound of FR-041, refused before the work past it. Its one finding names
    the path and the limit, and quotes nothing from the file."""

    code = "record.too_large"

    def __init__(self, path: str, limit: WorkLimit) -> None:
        super().__init__(path, f"{path} is past the limit of {limit.value:,} {limit.counted} ({limit.name})")
        self.limit = limit

    def findings(self) -> list[Finding]:
        return [error(self.code, self.path, self.message, subject=self.limit.name)]


class RecordVersionError(RecordError):
    code = "record.version_unsupported"

    def __init__(self, path: str, found: object) -> None:
        try:
            shown = "missing" if found is None else repr(found)[:40]
        except ValueError:  # an integer past Python's digit limit can't be written out
            shown = "a number too long to show"
        super().__init__(
            path,
            f"record_version {shown} is not supported; this release reads record_version {RECORD_VERSION}",
        )
        self.found = found

    def findings(self) -> list[Finding]:
        action = "Use the benchhand release that wrote this record; nothing was changed."
        return [
            Finding(
                code=self.code,
                severity=Severity.error,
                path=self.path,
                pointer="/record_version",
                message=self.message,
                action=action,
            )
        ]


class RecordSchemaError(RecordError):
    """A document that breaks its contract; each violation carries its document pointer and the location of
    the failing keyword in the contracts."""

    code = "record.schema"

    def __init__(self, path: str, violations: list[ContractViolation]) -> None:
        first = violations[0]
        super().__init__(path, f"{first.pointer or '/'}: {described(first)}")
        self.violations = violations

    def findings(self) -> list[Finding]:
        return [
            error(self.code, self.path, described(violation), pointer=violation.pointer)
            for violation in self.violations
        ]


class RecordColumnError(RecordError):
    """A CSV header that lacks a required column, or names a column that is not known or names one twice. Its
    finding is on the header, line 1, and has no pointer."""

    code = "record.csv_columns"

    def __init__(self, path: str, column: str, message: str) -> None:
        super().__init__(path, message)
        self.column = column

    def findings(self) -> list[Finding]:
        return [error(self.code, self.path, self.message, line=1, subject=self.column)]


class RecordRowWidthError(RecordError):
    """A CSV data row with fewer or more fields than the header; `index` counts data rows from 0."""

    code = "record.csv_row_width"

    def __init__(self, path: str, index: int, line: int, width: int, expected: int) -> None:
        super().__init__(path, f"row {index} (line {line}) has {width} fields; the header has {expected}")
        self.index = index
        self.line = line

    def findings(self) -> list[Finding]:
        at = f"/{self.index}"
        return [
            error(self.code, self.path, self.message, pointer=at, line=self.line, subject=str(self.index))
        ]


# The keywords whose jsonschema message names only what the schema asks for, never a value from the instance:
# `'x' is a required property` and `'b' is a dependency of 'a'`. Every other keyword's message quotes the
# instance (`'…' does not match '^…'`, `'…' is not of type 'integer'`, `Additional properties are not allowed
# ('…' was unexpected)`), so it is replaced by a fixed text (spec 005, FR-082). A violation without a schema
# location carries one of benchhand_contracts' own fixed messages, such as the NaN refusal.
_SCHEMA_ONLY_KEYWORDS = frozenset({"required", "dependentRequired"})
_UNDECLARED_KEYWORDS = frozenset({"additionalProperties", "unevaluatedProperties"})


class ValueFreeViolation(ContractViolation):
    """A violation whose message the record service wrote, naming a column or a rule and quoting no value, so
    `described` keeps it."""


def described(violation: ContractViolation) -> str:
    """`violation` as text that quotes no value of the instance, followed by the failing rule's location in the
    contracts. A refusal or finding that leaves the process uses this, never `violation.message`."""
    keyword = violation.schema_path.rsplit("/", 1)[-1]
    if (
        isinstance(violation, ValueFreeViolation)
        or not violation.schema_path
        or keyword in _SCHEMA_ONLY_KEYWORDS
    ):
        message = violation.message
    elif keyword in _UNDECLARED_KEYWORDS:
        message = "the object holds a property its contract doesn't declare"
    else:
        message = "the value doesn't match the field's rule"
    if len(message) > MESSAGE_LIMIT:
        message = message[: MESSAGE_LIMIT - 1] + "…"
    where = f" ({shown_location(violation.schema_path)})" if violation.schema_path else ""
    return f"{message}{where}"
