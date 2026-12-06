# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""What a storage finding or a storage log line may show (spec 003, FR-065; plan-review S5; constitution X;
CWE-117, CWE-532).

A storage log line is a fixed message and typed fields; it carries no free text (bhn-gqey.3, phase 4). The
message is a `LogMessage` member, a closed registry. A field is an exact `int` or `bool`, a member of an enum in
`APPROVED_ENUMS`, an `ErrnoName`, a `Digest` that `storage.layout` built, a `Name` or a `HostPath`. Anything
else, a `str`, an `int` subclass, an unapproved enum or a subclass of a wrapper among them, raises `TypeError` at
the call, before anything is rendered.

A name is shown one component at a time: a component in its one shown shape that no credential row hits is
shown as itself, any other as `REMOVED`. A hit in a name's components read together, by `/` or by a blank,
removes every component but a digest. A host path is shown as `~/<components>` when its normalised components
lie under a spelling of the home folder; a path that holds `.` or `..` is refused when it is made.

- `home_spellings`, `canonical_home`: the home folder as it is given and as it resolves, so a home reached by a
  link is shown as `~` by either spelling.

Recognition only answers "is something here?"; no offset into a field or a name is ever computed, so no grammar
can move a boundary. A hit removes whole fields.
"""

from __future__ import annotations

import errno
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Final

from benchhand_contracts.models.common.finding_schema import Severity

from benchhand_core.storage import credentials

__all__ = [
    "APPROVED_ENUMS",
    "REMOVED",
    "Digest",
    "ErrnoName",
    "Field",
    "HostPath",
    "LogMessage",
    "Name",
    "canonical_home",
    "home_spellings",
    "shown_component",
    "shown_host_path",
    "shown_line",
    "shown_name",
]

REMOVED = "[removed]"
"""What a field or a name component is shown as when it can't be shown. It says nothing about why, and it is no
valid name component, so it can't be read as one."""


class LogMessage(Enum):
    """The closed registry of a storage log line's fixed messages. A message is a member, never a `str`; the
    registry grows with its callers, and no production caller writes a log yet."""

    log_opened = "storage.log_opened"
    path_refused = "storage.path_refused"
    state_reset = "storage.state_reset"
    job_output = "job.output"


APPROVED_ENUMS: Final[frozenset[type[Enum]]] = frozenset({Severity})
"""The enums whose members a log field may be, shown by value: each value is fixed in the code or a contract."""

_COMPONENT = re.compile(r"[A-Za-z0-9._][A-Za-z0-9._-]*(?: [A-Za-z0-9._-]+)*")
"""A name component in its one shown shape: ASCII letters, digits, `.`, `_`, `-` and single interior spaces,
not starting with `-`."""
_COMPONENT_MAX = 128
_HEX_RUN = re.compile(r"[0-9A-Fa-f]{32}")
_WORD_RUN = re.compile(r"[A-Za-z0-9_-]{40,}")
_DIGEST = re.compile(r"[0-9a-f]{32}|[0-9a-f]{64}")
_ERRNO = re.compile(r"E[A-Z0-9]{1,15}")
_FIELD_NAME = re.compile(r"[a-z][a-z0-9_]{0,31}")
_REMOVED_FIELD = "removed"
_DOTS = frozenset((".", ".."))
_JOINS = ("/", " ")
"""How a name's components are read together: as the path they spell, and as words."""


def canonical_home(home: Path) -> Path | None:
    """`home` resolved, every link in it followed; None when it can't be resolved, so no path is shown under it."""
    try:
        return home.resolve()
    except (OSError, RuntimeError):
        return None


def home_spellings(home: Path | None) -> tuple[Path, ...]:
    """The spellings of `home` a path may hold: as given, made absolute, and resolved, the longer first; none for
    no home or a home of `/`, which would show every path."""
    if home is None:
        return ()
    given = Path(os.path.abspath(home))
    found = dict.fromkeys(spelling for spelling in (given, canonical_home(given)) if spelling is not None)
    return tuple(sorted((spelling for spelling in found if spelling.parts[1:]), key=lambda p: -len(str(p))))


@dataclass(frozen=True, slots=True, repr=False)
class Digest:
    """A content digest at a layout position: exactly 32 or 64 lowercase hex digits, checked when it is made, and
    shown as itself. Only `storage.layout` makes one (its `_digest`); a pin holds every other module to that."""

    value: str

    def __post_init__(self) -> None:
        if not isinstance(self.value, str):
            raise TypeError("a digest is a str")
        if not _DIGEST.fullmatch(self.value):
            raise ValueError("a digest is 32 or 64 lowercase hex digits")

    def __repr__(self) -> str:
        return f"Digest(len={len(self.value)})"


@dataclass(frozen=True, slots=True, repr=False)
class ErrnoName:
    """An `errno` name, such as `ENOENT`, checked when it is made, and shown as itself."""

    value: str

    def __post_init__(self) -> None:
        if not isinstance(self.value, str) or not _ERRNO.fullmatch(self.value):
            raise ValueError("an errno name is E and up to 15 capitals or digits")
        if self.value not in errno.errorcode.values():
            raise ValueError("an errno name is one errno.errorcode holds")

    def __repr__(self) -> str:
        return f"ErrnoName(len={len(self.value)})"


@dataclass(frozen=True, slots=True, init=False, repr=False)
class Name:
    """A project-relative path or an id, as components split at `/`; a `Digest` stands for a layout position."""

    parts: tuple[str | Digest, ...]

    def __init__(self, *parts: str | Digest) -> None:
        split: list[str | Digest] = []
        for part in parts:
            if type(part) is Digest:
                split.append(part)
            elif type(part) is str:
                split.extend(part.split("/"))
            else:
                raise TypeError("a name takes str components or digests")
        object.__setattr__(self, "parts", tuple(split))

    def __repr__(self) -> str:
        return f"Name(len={len(self.parts)})"


@dataclass(frozen=True, slots=True, repr=False)
class HostPath:
    """An absolute host path with no `.` or `..` component, so its components are its normalised form and
    containment under the home folder is decided on them; shown as `~/<components>` under the home folder."""

    path: Path

    def __post_init__(self) -> None:
        if not isinstance(self.path, Path):
            raise TypeError("a host path is a Path")
        if not self.path.is_absolute() or _DOTS.intersection(self.path.parts):
            raise ValueError("a host path is absolute, with no . or .. component")

    def __repr__(self) -> str:
        return f"HostPath(len={len(self.path.parts)})"


Field = int | bool | Severity | ErrnoName | Digest | Name | HostPath
"""What a log line's field may be, by exact type. Anything else, a bare `str` among them, is refused."""


def _verdict(text: str) -> credentials.Verdict:
    return credentials.verdict(text)


def _blocked(found: credentials.Verdict) -> bool:
    return found.hit or found.over


def _component_shown(part: str) -> bool:
    """Whether a name component is in its shown shape and no row hits it."""
    if not 0 < len(part) <= _COMPONENT_MAX or not _COMPONENT.fullmatch(part):
        return False
    if _HEX_RUN.search(part) or any(_mixed(run.group()) for run in _WORD_RUN.finditer(part)):
        return False
    return not _blocked(_verdict(part))


def _mixed(run: str) -> bool:
    return any(char.isdigit() for char in run) and any(char.isalpha() for char in run)


def shown_component(part: str | Digest) -> str:
    """One name component: a digest as itself; a component in its shape that no row hits as itself; else
    `REMOVED`."""
    if type(part) is Digest:
        return part.value
    return part if isinstance(part, str) and _component_shown(part) else REMOVED


def _joined_hit(words: list[str]) -> bool:
    """Whether a row hits the components read together, by `/` and by a blank, or either scan passes its bound."""
    return len(words) > 1 and any(_blocked(_verdict(join.join(words))) for join in _JOINS)


def shown_name(*parts: str | Digest) -> str:
    """A name, one component at a time, joined by `/` (FR-065). A row's hit in the components read together, as
    the path they spell or as words, removes every component but a digest."""
    named = Name(*parts).parts
    together = _joined_hit([part for part in named if isinstance(part, str)])
    return "/".join(
        part.value if isinstance(part, Digest) else REMOVED if together else shown_component(part)
        for part in named
    )


def shown_host_path(path: Path, home: Path | None, *below: str | Digest) -> str | None:
    """`path`, then `below`, as `~/<components>` when `path`'s components start with a spelling of `home`'s; None
    elsewhere, and None for a `.` or `..` component, so containment is never decided on a lexical prefix."""
    words = [part for part in below if isinstance(part, str)]
    if _DOTS.intersection((*path.parts, *words)):
        return None
    for spelling in home_spellings(home):
        if path.parts[: len(spelling.parts)] == spelling.parts:
            parts = (*path.parts[len(spelling.parts) :], *below)
            return "/".join(("~", shown_name(*parts))) if parts else "~"
    return None


def _kind(value: object) -> str:
    """`typed` or `free` for a field by its exact type; `TypeError` for anything else (FR-065)."""
    kind = type(value)
    if kind in (int, bool, ErrnoName, Digest) or kind in APPROVED_ENUMS:
        return "typed"
    if kind in (Name, HostPath):
        return "free"
    raise TypeError(
        "a log field is an exact int or bool, an approved enum member, an errno name, a layout digest, a name or "
        "a host path"
    )


def _typed(value: object) -> str:
    """A typed field as it is shown, never scanned."""
    if type(value) is bool:
        return "true" if value else "false"
    if isinstance(value, Enum):
        return str(value.value)
    if isinstance(value, ErrnoName | Digest):
        return value.value
    return str(value)


def _checked(message: object, fields: Mapping[str, object]) -> list[tuple[str, object]]:
    if type(message) is not LogMessage:
        raise TypeError("a log message is a LogMessage member")
    checked: list[tuple[str, object]] = []
    for key, value in fields.items():
        if not _FIELD_NAME.fullmatch(key) or key == _REMOVED_FIELD:
            raise ValueError("a field name is a short lower-case identifier, and not `removed`")
        _kind(value)
        checked.append((key, value))
    return checked


def _words(value: object) -> list[str]:
    """A name's or host path's components, as given."""
    if isinstance(value, Name):
        return [part for part in value.parts if isinstance(part, str)]
    if isinstance(value, HostPath):
        return list(value.path.parts)
    return []


def _line_hit(checked: list[tuple[str, object]]) -> bool | None:
    """True when a row hits any name component, any name read together, or every name of the line read together
    in call order (G1); None when a scan passes its work bound, so the line can't be shown at all."""
    pieces = [word for _, value in checked for word in _words(value)]
    views = [*pieces, *(" ".join(pieces),) * (len(pieces) > 1)]
    for _, value in checked:
        words = _words(value)
        if len(words) > 1:
            views.extend(join.join(words) for join in _JOINS)
    verdicts = [_verdict(view) for view in views]
    if any(found.over for found in verdicts):
        return None
    return any(found.hit for found in verdicts)


def _free_shown(value: object, home: Path | None) -> str:
    if isinstance(value, HostPath):
        return shown_host_path(value.path, home) or REMOVED
    assert isinstance(value, Name)
    return shown_name(*value.parts)


def shown_line(message: LogMessage, fields: Mapping[str, object], home: Path | None) -> str:
    """One log line (FR-065): `message`'s value, then a TAB and `name=value` for each field in order, then
    `removed=<count>` when anything was shown as `REMOVED`. A row's hit in any name, alone or every name read
    together, removes every name of the line; a scan past its work bound removes the whole line."""
    checked = _checked(message, fields)
    hit = _line_hit(checked)
    if hit is None:
        return f"{REMOVED}\t{_REMOVED_FIELD}={len(checked) or 1}"
    shown: list[str] = [message.value]
    removed = 0
    for key, value in checked:
        if _kind(value) == "typed":
            text = _typed(value)
        elif hit:
            text = REMOVED
        else:
            text = _free_shown(value, home)
        removed += text.split("/").count(REMOVED)
        shown.append(f"{key}={text}")
    if removed:
        shown.append(f"{_REMOVED_FIELD}={removed}")
    return "\t".join(shown)
