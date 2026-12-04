# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The service-class table and the scope judgement over it (IR-049; spec 007, FR-032 and FR-033).

The table is package data, data/service-scope.yaml, checked against contracts/record/service-scope.tsp
(Records.ServiceScope.ServiceScopeTable) each time it loads, and loaded once per process. It ports the
prototype's SERVICE_POLICY and `in_release_scope` (skills/cad-record/scripts/evidence.py at release.toml
reference_commit 412b5d9, lines 150-175 and 518-528). Every consumer takes its class list and dispositions
from here and keeps none of its own.

A table that does not read, breaks its contract or names other classes than the record's service classes
without `unknown` is refused with a named finding, never an exception. A refused table has no classes, so
every class reads as unknown and every obligation stays in scope: the refusal can only demand more, and the
finding names it.
"""

from __future__ import annotations

import functools
from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum
from importlib.resources import files
from typing import Any

from benchhand_contracts.models.record.common_schema import Obligation, ServiceClass
from benchhand_contracts.models.record.service_scope_schema import (
    BenchhandServiceClassTableServiceScopeYamlProvisional as ServiceScopeTable,
)
from benchhand_contracts.models.record.service_scope_schema import ServiceClassPolicy
from pydantic import ValidationError

from benchhand_core.record import contracts
from benchhand_core.record.errors import described
from benchhand_core.record.finding import Finding, error
from benchhand_core.record.formats import FormatError, parse_yaml

__all__ = [
    "CONTRACT",
    "TABLE_PATH",
    "TABLE_REFUSED",
    "ScopeTable",
    "in_scope",
    "policy",
    "read_table",
    "service_classes",
    "shipped",
]

CONTRACT = "service-scope"
TABLE_FILE = "service-scope.yaml"
# the path a refusal names: the table is package data, not a record file
TABLE_PATH = f"benchhand_core/record/evidence/data/{TABLE_FILE}"
TABLE_REFUSED = "evidence.scope_table_refused"

# the record's service classes a table must key, exactly: every one but unknown (FR-032)
_CLASSES = frozenset(member.value for member in ServiceClass if member is not ServiceClass.unknown)


@dataclass(frozen=True)
class ScopeTable:
    """A read service-class table: `table` when it was accepted, else None and the findings that refuse it."""

    table: ServiceScopeTable | None
    findings: tuple[Finding, ...] = ()

    @property
    def classes(self) -> tuple[str, ...]:
        """The service classes the table keys, in its order; none for a refused table."""
        if self.table is None:
            return ()
        return tuple(_value(key) for key in self.table.classes)

    def policy(self, service_class: str | None) -> ServiceClassPolicy | None:
        """A copy of the policy of `service_class`; None for an unknown or absent class or a refused table."""
        if self.table is None or service_class not in _CLASSES:
            return None
        found = self.table.classes.get(ServiceClass(service_class))
        return None if found is None else found.model_copy(deep=True)

    def in_scope(self, family: str, level: str, service_class: str | None) -> bool:
        """Whether a release of `service_class` must resolve an obligation of `family` at `level`
        (evidence.py:518-528)."""
        always = tuple(self.table.always_in_scope) if self.table is not None else ()
        if family.startswith(always):
            return True
        found = self.policy(service_class)
        if found is None or found.families == "all":
            return True
        return family.startswith(tuple(found.families)) and level in {_value(lv) for lv in found.levels}


def _value(member: Enum | str) -> str:
    return member.value if isinstance(member, Enum) else member


def _refused(message: str, pointer: str | None = None) -> ScopeTable:
    return ScopeTable(None, (error(TABLE_REFUSED, TABLE_PATH, message, pointer=pointer),))


def _class_problem(table: ServiceScopeTable) -> str | None:
    keys = {_value(key) for key in table.classes}
    missing, extra = sorted(_CLASSES - keys), sorted(keys - _CLASSES)
    if not missing and not extra:
        return None
    parts = [f"lacks {', '.join(missing)}" if missing else "", f"adds {', '.join(extra)}" if extra else ""]
    return (
        "the table's classes must be exactly the record's service classes other than unknown; it "
        + " and ".join(part for part in parts if part)
    )


def read_table(raw: bytes) -> ScopeTable:
    """The service-class table in `raw`, or a refusal with a named finding (FR-026): never an exception."""
    try:
        data: Any = parse_yaml(raw.decode("utf-8"))
    except (UnicodeDecodeError, FormatError) as problem:
        return _refused(f"the service-class table cannot be read: {problem}")
    found = contracts.violations(CONTRACT, data)
    if found:
        first = found[0]
        return _refused(
            f"the service-class table breaks {CONTRACT}: {described(first)}", first.pointer or None
        )
    try:
        table = ServiceScopeTable.model_validate(data)
    except ValidationError as problem:
        return _refused(f"the service-class table breaks {CONTRACT}: {problem.errors()[0]['msg']}")
    problem = _class_problem(table)
    return _refused(problem, "/classes") if problem else ScopeTable(table)


@functools.cache
def shipped() -> ScopeTable:
    """The shipped table, read and checked once per process."""
    try:
        raw = (files("benchhand_core.record.evidence") / "data" / TABLE_FILE).read_bytes()
    except OSError as problem:
        return _refused(
            f"the service-class table cannot be read: {problem.strerror or type(problem).__name__}"
        )
    return read_table(raw)


def service_classes() -> tuple[str, ...]:
    """The service classes of the shipped table: every consumer's class list (FR-033)."""
    return shipped().classes


def policy(service_class: str | None) -> ServiceClassPolicy | None:
    """A copy of the shipped table's policy of `service_class`; None for an unknown or absent class."""
    return shipped().policy(service_class)


def in_scope(obligation: Obligation | Mapping[str, Any], service_class: str | None) -> bool:
    """Whether a release of `service_class` must resolve `obligation` (the model or its schema form), by the
    shipped table. The requirement. and policy. families are always in scope; an unknown or absent class, or a
    refused table, keeps every obligation in scope (FR-032, FR-033)."""
    if isinstance(obligation, Obligation):
        family, level = obligation.family, _value(obligation.level)
    else:
        family, level = str(obligation["family"]), _value(obligation["level"])
    return shipped().in_scope(family, level, service_class)
