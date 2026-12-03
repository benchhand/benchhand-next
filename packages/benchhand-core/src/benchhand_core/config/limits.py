# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The registry of named limits (spec 009, FR-071 to FR-074; ADR-0024; research R16).

Every tunable limit is a ``LimitEntry`` that its owner registers from its own module with one ``register()``
call. The owner's generated settings model gives the entry's default and its minimum (ADR-0017); the entry adds
its ceiling, its unit and whether a project's file may raise it. ``resolve_limits()`` walks the default, the
user's file, the project's file and the ``--limit`` values, in that order, and gives each limit's value and the
source that set it, with a finding for each value it refused or ignored. A finding never copies a refused
value."""

from __future__ import annotations

import importlib
import re
import threading
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from benchhand_contracts import Finding
from benchhand_contracts.base import ContractModel
from benchhand_contracts.models.config.limits_schema import LimitSource, LimitUnit

from benchhand_core.config.limit_owners import LIMIT_OWNERS
from benchhand_core.config.lines import KeyPath
from benchhand_core.config.load import ConfigLayer
from benchhand_core.record.finding import Severity

DEFAULT_CEILING_FACTOR = 16
"""An entry's ceiling is this many times its default unless it states its own (ADR-0024, decision 7)."""
DEPTH_CEILING = 256
"""A nesting depth's ceiling unless it states its own, well under Python's default recursion limit of 1,000
(ADR-0024, decision 7)."""

SETTINGS_LIMIT_OUT_OF_RANGE = "settings.limit_out_of_range"
"""A limit's value above its ceiling or below its minimum, at any layer. The layer below gives the value."""
SETTINGS_LIMIT_PROJECT_RAISE = "settings.limit_project_raise"
"""A project file's value above the value of the default and the user's file, for an entry a project may not
raise. It is ignored."""
SETTINGS_LIMIT_UNKNOWN = "settings.limit_unknown"
"""A ``--limit`` naming no entry."""

CLI_DISPLAY = "--limit"
"""How a finding names the command line as a source."""

_NAME = re.compile(r"[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*")
"""``<table>.<field>``, the limit's place in ``benchhand.toml``."""


class DuplicateLimitError(ValueError):
    """A second entry with a name the registry already holds."""


@dataclass(frozen=True)
class LimitEntry:
    """One registered limit (FR-071). ``settings`` is the owner's generated settings model; its field named by
    the part of ``name`` after the dot gives the default and the minimum. ``stated_ceiling`` is set only where
    the owner gives a ceiling other than the derived one, with its reason beside the entry."""

    name: str
    owner: str
    settings: type[ContractModel]
    unit: LimitUnit
    project_may_raise: bool = False
    stated_ceiling: int | None = None

    def __post_init__(self) -> None:
        if not _NAME.fullmatch(self.name):
            raise ValueError(f"limit name {self.name!r} isn't <table>.<field>")
        field_name = self.key_path[1]
        if field_name not in self.settings.model_fields:
            raise ValueError(f"limit {self.name}: {self.settings.__name__} has no field {field_name}")
        if not self.minimum <= self.default <= self.ceiling:
            raise ValueError(f"limit {self.name}: needs minimum <= default <= ceiling")

    @property
    def key_path(self) -> tuple[str, str]:
        """The limit's table and field in ``benchhand.toml``."""
        table, _, field_name = self.name.partition(".")
        return table, field_name

    @property
    def default(self) -> int:
        """The default of the owner's generated field."""
        value = self.settings.model_fields[self.key_path[1]].default
        if type(value) is not int:
            raise ValueError(f"limit {self.name}: the settings field's default isn't an integer")
        return value

    @property
    def minimum(self) -> int:
        """The lower bound of the owner's generated field, from its contract (ADR-0017)."""
        for bound in self.settings.model_fields[self.key_path[1]].metadata:
            # pydantic keeps Field(ge=...) and Field(gt=...) as annotated_types' Ge and Gt.
            ge, gt = getattr(bound, "ge", None), getattr(bound, "gt", None)
            if type(ge) is int:
                return ge
            if type(gt) is int:
                return gt + 1
        raise ValueError(f"limit {self.name}: the settings field has no integer minimum in its contract")

    @property
    def ceiling(self) -> int:
        """The stated ceiling, else ``DEPTH_CEILING`` for a depth and ``DEFAULT_CEILING_FACTOR`` times the
        default for any other limit. Read on each use, so a change to either constant moves every derived
        ceiling."""
        if self.stated_ceiling is not None:
            return self.stated_ceiling
        if self.unit is LimitUnit.levels:
            return DEPTH_CEILING
        return self.default * DEFAULT_CEILING_FACTOR

    def allows(self, value: int) -> bool:
        return self.minimum <= value <= self.ceiling


@dataclass(frozen=True)
class LimitValue:
    """A limit's value for one command, and the source that set it (FR-072). ``file`` names the file for the
    ``user`` and ``project`` sources, as a finding shows it (FR-065)."""

    name: str
    value: int
    source: LimitSource
    file: str | None = None


@dataclass(frozen=True)
class ResolvedLimits:
    """Each registered limit's value by name, and a finding for each value refused or ignored."""

    values: Mapping[str, LimitValue]
    findings: tuple[Finding, ...]


class LimitRegistry:
    """The registered limits by name. A second entry with one name is refused, so an owner's module that
    registers it fails at import. One lock guards every read and write of the entries, so a whole
    ``register()`` call is atomic across threads.

    ``owners`` names the modules that register here. Each read imports them first, once. An import that fails
    raises, and the next read tries again, so a reader never gets a registry without its owners' entries."""

    def __init__(self, owners: Sequence[str] = ()) -> None:
        self._entries: dict[str, LimitEntry] = {}
        self._lock = threading.Lock()
        self._owners = tuple(owners)
        self._owners_loaded = not self._owners
        # The owners' imports take a lock of their own, not ``_lock``: an owner calls ``register()`` while it
        # is imported, which takes ``_lock``. Holding ``_lock`` over the import would deadlock there, and also
        # against a thread that is importing the owner directly and waits on ``_lock`` in ``register()`` while
        # holding the owner's module lock. It is re-entrant, so an owner that reads the registry during its own
        # import gets the entries registered so far instead of blocking on itself.
        self._owners_lock = threading.RLock()

    def register(self, *entries: LimitEntry) -> None:
        """Add ``entries``, or none of them if any name is already held or repeats among them."""
        names = [entry.name for entry in entries]
        with self._lock:
            taken = sorted({name for name in names if name in self._entries or names.count(name) > 1})
            if taken:
                raise DuplicateLimitError(f"limit already registered: {', '.join(taken)}")
            self._entries.update((entry.name, entry) for entry in entries)

    def entries(self) -> tuple[LimitEntry, ...]:
        """Every entry, sorted by name: one snapshot taken under the lock, once the owners are imported."""
        self._load_owners()
        with self._lock:
            return tuple(self._entries[name] for name in sorted(self._entries))

    def key_paths(self) -> frozenset[KeyPath]:
        """Each entry's place in ``benchhand.toml``, for the loader's minimum rule (``load_config``)."""
        return frozenset(entry.key_path for entry in self.entries())

    def _load_owners(self) -> None:
        if self._owners_loaded:
            return
        with self._owners_lock:
            if self._owners_loaded:
                return
            for owner in self._owners:
                importlib.import_module(owner)
            self._owners_loaded = True


REGISTRY = LimitRegistry(LIMIT_OWNERS)
"""The one registry every owner registers in. It imports the modules of ``LIMIT_OWNERS`` before its first
read."""


def register(*entries: LimitEntry) -> None:
    """Register an owner's limits in ``REGISTRY``: the one call an owner makes, from its own module."""
    REGISTRY.register(*entries)


def resolve_limits(
    layers: Sequence[ConfigLayer],
    cli: Mapping[str, int] | None = None,
    *,
    registry: LimitRegistry = REGISTRY,
) -> ResolvedLimits:
    """Each registered limit's value from its default, the user's file, the project's file and ``cli``, the
    ``--limit`` values by name (FR-072). ``layers`` are ``LoadedConfig.layers``, each already checked against
    its contract. A value out of range is refused and the layer below gives the limit (FR-073); a project's
    raise of an entry without ``project_may_raise`` is ignored (FR-074)."""
    cli = dict(cli or {})
    user = [layer for layer in layers if not layer.in_project]
    project = [layer for layer in layers if layer.in_project]
    values: dict[str, LimitValue] = {}
    findings: list[Finding] = []
    entries = registry.entries()
    for entry in entries:
        walk = _Walk(entry)
        walk.files(user, LimitSource.user)
        walk.files(project, LimitSource.project)
        if entry.name in cli:
            walk.cli(cli[entry.name])
        values[entry.name] = walk.current
        findings.extend(walk.findings)
    known = {entry.name for entry in entries}
    findings.extend(_unknown(name) for name in cli if name not in known)
    return ResolvedLimits(values=values, findings=tuple(findings))


class _Walk:
    """One entry's value as each layer is applied over the ones below it."""

    def __init__(self, entry: LimitEntry) -> None:
        self.entry = entry
        self.current = LimitValue(entry.name, entry.default, LimitSource.default)
        self.findings: list[Finding] = []

    def files(self, layers: Iterable[ConfigLayer], source: LimitSource) -> None:
        for layer in layers:
            value = _value_at(layer.values, self.entry.key_path)
            if type(value) is not int:
                continue
            if not self.entry.allows(value):
                self.findings.append(
                    layer.finding(
                        SETTINGS_LIMIT_OUT_OF_RANGE, Severity.error, self.entry.key_path, self._range()
                    )
                )
            elif (
                source is LimitSource.project
                and value > self.current.value
                and not self.entry.project_may_raise
            ):
                self.findings.append(
                    layer.finding(
                        SETTINGS_LIMIT_PROJECT_RAISE,
                        Severity.warning,
                        self.entry.key_path,
                        self._kept_raise(),
                    )
                )
            else:
                self.current = LimitValue(self.entry.name, value, source, layer.display)

    def cli(self, value: int) -> None:
        if self.entry.allows(value):
            self.current = LimitValue(self.entry.name, value, LimitSource.cli)
            return
        self.findings.append(
            Finding(
                code=SETTINGS_LIMIT_OUT_OF_RANGE,
                severity=Severity.error,
                message=f"{CLI_DISPLAY}: {self._range()}",
                subject=CLI_DISPLAY,
            )
        )

    def _range(self) -> str:
        entry = self.entry
        return f"{entry.name} is out of range: it must be {entry.minimum} to {entry.ceiling} {entry.unit}"

    def _kept_raise(self) -> str:
        entry, current = self.entry, self.current
        below = current.file or current.source.value
        return (
            f"{entry.name} can't be raised by a project's file; "
            f"the value in force is {current.value} {entry.unit}, from {below}"
        )


def _unknown(name: str) -> Finding:
    shown = name if _NAME.fullmatch(name) else "the name given"
    return Finding(
        code=SETTINGS_LIMIT_UNKNOWN,
        severity=Severity.error,
        message=f"{CLI_DISPLAY}: {shown} is not a limit",
        subject=CLI_DISPLAY,
    )


def _value_at(values: Mapping[str, Any], key_path: tuple[str, str]) -> Any:
    table = values.get(key_path[0])
    return table.get(key_path[1]) if isinstance(table, dict) else None
