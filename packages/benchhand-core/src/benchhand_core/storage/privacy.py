# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""What a storage finding or a storage log line may show (spec 003, FR-065; plan-review S5; constitution X;
CWE-117, CWE-532).

A storage log line is a fixed message and typed fields; it carries no free text (bhn-gqey.3, phase 4). Every
field is a value a caller can't build from its own text (bhn-gqey.11):

- The message is a `LogMessage` member. Its value is a `_Spec`, the one place the line's keys and each key's
  field type are declared. A call must give exactly the declared keys, as exact `str`s, each with a value of
  exactly the declared type, or it raises `TypeError` with a fixed text before anything is rendered. The line
  writes the registry's own key, never the caller's. A spec with more than two name fields is refused at import.
- A `Digest` is made only by `storage.layout`, a `Name` only by the storage walk or layout, a `Count` only by a
  counter of this package's own, through a module-private key. An `ErrnoName` is the system's own name for an
  exact `int` errno number. A `HostPath` is an exact `PosixPath`, resolved strictly once, when it is made.
- A `bool` is shown as `true` or `false`; a member of an enum in `APPROVED_ENUMS` by its value, checked at import.

A name is shown one component at a time: a component in its one shown shape that no credential row hits is
shown as itself, any other as `REMOVED`. A name whose parts are, as a whole, no project-relative words (empty,
`.` or `..`, a `/`, `\\` or leading `~`, a control or format character, in any compatibility spelling) is one
`REMOVED`. A name's words, a refused name's too, and both the given and the resolved words of a host path, are
read together, alone, joined by `/` and by a blank, and across every ordered pair of the line's name runs; a hit
anywhere removes every name of the line. A host path is shown as `~/<components>` only when its strictly resolved
path lies under the home folder's strictly resolved snapshot, taken once per line from an absolute `HOME` (or the
account's home when `HOME` is unset); otherwise, and on any failure, it is `REMOVED`.

Recognition only answers "is something here?"; no offset into a field or a name is ever computed, so no grammar
can move a boundary. A hit removes whole fields.
"""

from __future__ import annotations

import errno
import os
import pwd
import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum, Flag
from pathlib import PosixPath
from typing import Final, final

from benchhand_contracts.models.common.finding_schema import Severity

from benchhand_core.storage import credentials
from benchhand_core.storage.layout import Digest

__all__ = [
    "APPROVED_ENUMS",
    "REMOVED",
    "Count",
    "Digest",
    "ErrnoName",
    "Field",
    "HostPath",
    "LogMessage",
    "Name",
    "shown_component",
    "shown_host_path",
    "shown_line",
    "shown_name",
]

REMOVED = "[removed]"
"""What a field or a name component is shown as when it can't be shown. It says nothing about why, and it is no
valid name component, so it can't be read as one."""

_NAME_MINT = object()
"""The key a `Name` is made with: only the storage walk (`paths`) and layout (`state`) hold it (FO3, C3)."""
_COUNT_MINT = object()
"""The key a `Count` is made with: only a counter this package owns holds it (C5)."""

_COMPONENT = re.compile(r"[A-Za-z0-9._][A-Za-z0-9._-]*(?: [A-Za-z0-9._-]+)*")
"""A name component in its one shown shape: ASCII letters, digits, `.`, `_`, `-` and single interior spaces,
not starting with `-`."""
_COMPONENT_MAX = 128
_PART_MAX = 64
_COUNT_MAX = 2**31 - 1
_HEX_RUN = re.compile(r"[0-9A-Fa-f]{32}")
_WORD_RUN = re.compile(r"[A-Za-z0-9_-]{40,}")
_ERRNO = re.compile(r"E[A-Z0-9]{1,15}")
_FIELD_NAME = re.compile(r"[a-z][a-z0-9_]{0,31}")
_MESSAGE_ID = re.compile(r"storage\.[a-z][a-z0-9_]*")
_ENUM_VALUE = re.compile(r"[a-z][a-z0-9_.-]*")
_REMOVED_FIELD = "removed"
_DOTS = frozenset((".", ".."))
_UNSHOWN_CATEGORIES = frozenset(("Cc", "Cf", "Zl", "Zp"))
_JOINS = ("/", " ")
"""How a name's components are read together: as the path they spell, and as words."""
_LABEL_SAMPLE = "".join(("Xq7", "Zr4", "Wm2", "Vk9") * 3)
"""A fixed mixed sample a declared key is read with at import: a key no row reads as a label for it."""


def _is_refused_word(part: str) -> bool:
    """Whether one part, as a whole, is no project-relative word: empty, `.` or `..`, holding `/` or `\\`,
    starting with `~`, holding a control, format or line separator, by itself or in its NFKC form."""
    if any(unicodedata.category(char) in _UNSHOWN_CATEGORIES for char in part):
        return True
    return any(
        form in _DOTS or not form or "/" in form or "\\" in form or form.startswith("~")
        for form in (part, unicodedata.normalize("NFKC", part))
    )


@final
class Name:
    """Project-relative words: the parts of a path below the project, as the walk or the layout has them; a
    `Digest` stands for a layout position. Made only by `storage.paths` and `storage.state`, from a checked walk
    or the layout (FO3, C3). `unwalked` holds a refusal's words past the walked prefix: read by the credential
    rows, never shown (one `REMOVED`). A name that is, as a whole, no project-relative words is one `REMOVED`."""

    __slots__ = ("_parts", "_refused", "_unwalked")
    _parts: tuple[str | Digest, ...]
    _unwalked: tuple[str, ...]
    _refused: bool

    def __init__(self, key: object, parts: tuple[str | Digest, ...], unwalked: tuple[str, ...] = ()) -> None:
        if key is not _NAME_MINT:
            raise TypeError("a name is made only by the storage walk or layout")
        if type(parts) is not tuple or type(unwalked) is not tuple:
            raise TypeError("a name's parts are a tuple")
        if not all(type(part) is str or type(part) is Digest for part in parts):
            raise TypeError("a name takes str components or digests")
        if not all(type(word) is str for word in unwalked):
            raise TypeError("a name's unwalked words are str")
        words = [part for part in parts if type(part) is str]
        refused = not parts or len(parts) + len(unwalked) > _PART_MAX or any(map(_is_refused_word, words))
        object.__setattr__(self, "_parts", parts)
        object.__setattr__(self, "_unwalked", unwalked)
        object.__setattr__(self, "_refused", refused)

    def __init_subclass__(cls, **kwargs: object) -> None:
        raise TypeError("a log field has no subclass")

    def __setattr__(self, name: str, value: object) -> None:
        raise AttributeError("a log field is immutable")

    def __delattr__(self, name: str) -> None:
        raise AttributeError("a log field is immutable")

    def _words(self) -> tuple[str, ...]:
        return (*(part for part in self._parts if type(part) is str), *self._unwalked)

    def __repr__(self) -> str:
        return f"Name(len={len(self._parts) + len(self._unwalked)})"

    __str__ = __repr__


@final
class ErrnoName:
    """The system's own name for an exact `int` errno number, such as `ENOENT`; never the caller's object."""

    __slots__ = ("_value",)
    _value: str

    def __init__(self, number: int) -> None:
        if type(number) is not int:
            raise TypeError("an errno name is made from an exact int errno number")
        name = errno.errorcode.get(number)
        if name is None:
            raise ValueError("an errno name is one errno.errorcode holds")
        object.__setattr__(self, "_value", name)

    def __init_subclass__(cls, **kwargs: object) -> None:
        raise TypeError("a log field has no subclass")

    def __setattr__(self, name: str, value: object) -> None:
        raise AttributeError("a log field is immutable")

    def __delattr__(self, name: str) -> None:
        raise AttributeError("a log field is immutable")

    def __eq__(self, other: object) -> bool:
        return type(other) is ErrnoName and other._value == self._value

    def __hash__(self) -> int:
        return hash((ErrnoName, self._value))

    def __repr__(self) -> str:
        return f"ErrnoName(len={len(self._value)})"

    __str__ = __repr__


@final
class Count:
    """A count a storage counter made, through the module-private key (C5); shown as its digits when it lies in
    0 to 2**31 - 1, else `REMOVED`. No `int` a caller holds, and no caller's sized object, is a count."""

    __slots__ = ("_value",)
    _value: int

    def __init__(self, key: object, value: int) -> None:
        if key is not _COUNT_MINT:
            raise TypeError("a count is made only by a storage counter")
        if type(value) is not int:
            raise TypeError("a count is an exact int")
        object.__setattr__(self, "_value", value)

    def __init_subclass__(cls, **kwargs: object) -> None:
        raise TypeError("a log field has no subclass")

    def __setattr__(self, name: str, value: object) -> None:
        raise AttributeError("a log field is immutable")

    def __delattr__(self, name: str) -> None:
        raise AttributeError("a log field is immutable")

    def __repr__(self) -> str:
        return "Count()"

    __str__ = __repr__


def _strictly_resolved(path: PosixPath) -> tuple[str, ...] | None:
    """`path`'s parts, every link followed, when every part of it exists; None on any failure (C2)."""
    try:
        return path.resolve(strict=True).parts
    except (OSError, RuntimeError):
        return None


@final
class HostPath:
    """An absolute host path, an exact `PosixPath`, resolved strictly once, when it is made (C2): a path that
    doesn't resolve, or holds `..`, is kept refused and shown as `REMOVED`, and the caller's path is never
    resolved again. Its given and its resolved words are both read by the credential rows (C4); only the
    resolved tail under the home folder is shown."""

    __slots__ = ("_given", "_resolved")
    _given: tuple[str, ...]
    _resolved: tuple[str, ...] | None

    def __init__(self, path: PosixPath) -> None:
        if type(path) is not PosixPath:
            raise TypeError("a host path is an exact PosixPath")
        given = path.parts
        usable = path.is_absolute() and not _DOTS.intersection(given)
        object.__setattr__(self, "_given", given)
        object.__setattr__(self, "_resolved", _strictly_resolved(path) if usable else None)

    def __init_subclass__(cls, **kwargs: object) -> None:
        raise TypeError("a log field has no subclass")

    def __setattr__(self, name: str, value: object) -> None:
        raise AttributeError("a log field is immutable")

    def __delattr__(self, name: str) -> None:
        raise AttributeError("a log field is immutable")

    def _runs(self) -> tuple[tuple[str, ...], ...]:
        """The given and the resolved words, each without the root."""
        return (self._given[1:], *(() if self._resolved is None else (self._resolved[1:],)))

    def __repr__(self) -> str:
        return f"HostPath(len={len(self._given)})"

    __str__ = __repr__


def _approved(enums: frozenset[type[Enum]]) -> frozenset[type[Enum]]:
    """`enums`, each checked at import: no `int`, `str` or `Flag` base, and every value a short exact literal."""
    for enum in enums:
        if issubclass(enum, int | str | Flag):
            raise TypeError("an approved enum has no int, str or flag base")
        if not all(type(member.value) is str and _ENUM_VALUE.fullmatch(member.value) for member in enum):
            raise ValueError("an approved enum's values are short lower-case literals")
    return enums


APPROVED_ENUMS: Final[frozenset[type[Enum]]] = _approved(frozenset({Severity}))
"""The enums whose members a log field may be, shown by value: each value is fixed in the code or a contract."""

_NAME_FIELDS: Final = frozenset({Name, HostPath})
_FIELD_TYPES: Final = frozenset({bool, Count, ErrnoName, Digest, Name, HostPath})
_NAME_FIELD_CAP = 2
"""At most two name fields per message, so the two orders of their runs read every split between them (12.2)."""


def _blocked(found: credentials.Verdict) -> bool:
    return found.hit or found.over


def _key_refused(key: object) -> bool:
    if type(key) is not str or not _FIELD_NAME.fullmatch(key) or key == _REMOVED_FIELD:
        return True
    if _HEX_RUN.search(key):
        return True
    return any(_blocked(credentials.verdict(join.join((key, _LABEL_SAMPLE)))) for join in ("=", " "))


@final
@dataclass(frozen=True, slots=True)
class _Spec:
    """One message: its id and its declared keys, each with the one field type it takes, in output order."""

    id: str
    fields: tuple[tuple[str, type], ...]

    def __post_init__(self) -> None:
        if type(self.id) is not str or not _MESSAGE_ID.fullmatch(self.id):
            raise ValueError("a log message id is storage. and a short lower-case identifier")
        keys = [key for key, _ in self.fields]
        if len(set(keys)) != len(keys) or any(map(_key_refused, keys)):
            raise ValueError("a log message declares each key once, as a short lower-case identifier")
        if not all(kind in _FIELD_TYPES or kind in APPROVED_ENUMS for _, kind in self.fields):
            raise TypeError("a log message declares only log field types")
        if sum(kind in _NAME_FIELDS for _, kind in self.fields) > _NAME_FIELD_CAP:
            raise ValueError("a log message has at most two name fields")

    @property
    def keys(self) -> frozenset[str]:
        return frozenset(key for key, _ in self.fields)


class LogMessage(Enum):
    """The closed registry of a storage log line's fixed messages and their declared keys. A message is a
    member, never a `str`; the registry grows with its callers, and no production caller writes a log yet."""

    log_opened = _Spec("storage.log_opened", (("path", Name),))
    path_refused = _Spec("storage.path_refused", (("path", Name), ("errno", ErrnoName)))
    path_refused_bare = _Spec("storage.path_refused", (("path", Name),))
    """A path refusal with no errno, such as an access refusal (Q3 b)."""


Field = bool | Count | Severity | ErrnoName | Digest | Name | HostPath
"""What a log line's field may be, by exact type; each key's declared type in its message decides."""


def _component_shown(part: str) -> bool:
    """Whether a name component is in its shown shape and no row hits it."""
    if not 0 < len(part) <= _COMPONENT_MAX or not _COMPONENT.fullmatch(part):
        return False
    if _HEX_RUN.search(part) or any(_mixed(run.group()) for run in _WORD_RUN.finditer(part)):
        return False
    return not _blocked(credentials.verdict(part))


def _mixed(run: str) -> bool:
    return any(char.isdigit() for char in run) and any(char.isalpha() for char in run)


def shown_component(part: str | Digest) -> str:
    """One name component: a digest as itself; an exact `str` in its shape that no row hits as itself; else
    `REMOVED`."""
    if type(part) is Digest:
        return part.value
    return str.__str__(part) if type(part) is str and _component_shown(part) else REMOVED


# --- the slices: validation, scan, render ------------------------------------------------------------------


def _validated(spec: _Spec, fields: Mapping[str, object]) -> tuple[object, ...]:
    """The values of `fields` in `spec`'s declared order, or a `TypeError` with a fixed text, raised outside any
    handler: a key not an exact `str`, a key set not exactly the declared one, or a value not of its key's
    declared exact type."""
    given = dict(fields.items())
    if not all(type(key) is str for key in given):
        raise TypeError("a log field's key is an exact str")
    if frozenset(given) != spec.keys:
        raise TypeError("a log line takes exactly its message's declared keys")
    values = tuple(given[key] for key, _ in spec.fields)
    if not all(type(value) is kind for value, (_, kind) in zip(values, spec.fields, strict=True)):
        raise TypeError("a log field is not of its key's declared type")
    return values


@dataclass(frozen=True, slots=True)
class _Scan:
    hit: bool
    over: bool
    work: int


def _runs(value: object) -> tuple[tuple[str, ...], ...]:
    if type(value) is Name:
        return (value._words(),)
    if type(value) is HostPath:
        return value._runs()
    return ()


def _views(runs: list[tuple[str, ...]]) -> list[str]:
    """Every word; each run read together; and every ordered pair of runs read together (FO4, 12.2)."""
    views = [word for run in runs for word in run]
    views.extend(join.join(run) for run in runs if len(run) > 1 for join in _JOINS)
    for first, run in enumerate(runs):
        for second, other in enumerate(runs):
            if first != second and run and other:
                views.extend(join.join((*run, *other)) for join in _JOINS)
    return views


def _scanned(values: tuple[object, ...]) -> _Scan:
    """Recognition only: whether a row hits any view of the line's name runs, refused names' words and a host
    path's given words included (FO5, C4), whether a scan passes its bound, and the work it took."""
    runs = [run for value in values for run in _runs(value)]
    verdicts = [credentials.verdict(view) for view in _views(runs)]
    return _Scan(
        any(found.hit for found in verdicts),
        any(found.over for found in verdicts),
        sum(found.work for found in verdicts),
    )


def _home_snapshot() -> tuple[str, ...] | None:
    """The home folder's strictly resolved parts, taken once per line (FO1, C1, C2): an absolute `HOME`, or the
    account's home when `HOME` is unset. None for a relative `HOME`, any lookup or resolution failure, or `/`."""
    home = os.environ.get("HOME")
    if home is None:
        try:
            home = pwd.getpwuid(os.getuid()).pw_dir
        except (KeyError, OSError):
            return None
    if not os.path.isabs(home):
        return None
    parts = _strictly_resolved(PosixPath(home))
    return parts if parts is not None and len(parts) > 1 else None


def _tail(host: HostPath, snapshot: tuple[str, ...] | None) -> tuple[str, ...] | None:
    """The resolved parts below the home snapshot; None when refused, with no snapshot, or outside it."""
    resolved = host._resolved
    if resolved is None or snapshot is None or resolved[: len(snapshot)] != snapshot:
        return None
    return resolved[len(snapshot) :]


def _name_text(name: Name, hit: bool) -> str:
    if name._refused:
        return REMOVED
    shown = [
        part.value if type(part) is Digest else REMOVED if hit else shown_component(part)
        for part in name._parts
    ]
    if name._unwalked:
        shown.append(REMOVED)
    return "/".join(shown)


def _flag(value: object, snapshot: tuple[str, ...] | None) -> str:
    return "true" if value is True else "false"


def _count(value: object, snapshot: tuple[str, ...] | None) -> str:
    assert type(value) is Count
    number = value._value
    return int.__repr__(number) if type(number) is int and 0 <= number <= _COUNT_MAX else REMOVED


def _errno(value: object, snapshot: tuple[str, ...] | None) -> str:
    assert type(value) is ErrnoName
    name = value._value
    return str.__str__(name) if type(name) is str and _ERRNO.fullmatch(name) else REMOVED


def _digest(value: object, snapshot: tuple[str, ...] | None) -> str:
    assert type(value) is Digest
    return shown_component(value)


def _name(value: object, snapshot: tuple[str, ...] | None) -> str:
    assert type(value) is Name
    return _name_text(value, hit=False)


def _host(value: object, snapshot: tuple[str, ...] | None) -> str:
    assert type(value) is HostPath
    tail = _tail(value, snapshot)
    if tail is None:
        return REMOVED
    return "/".join(("~", *map(shown_component, tail)))


_RENDER: Final = {
    bool: _flag,
    Count: _count,
    ErrnoName: _errno,
    Digest: _digest,
    Name: _name,
    HostPath: _host,
}


def _enum(value: object) -> str:
    assert isinstance(value, Enum)
    text = value.value
    return str.__str__(text) if type(text) is str and _ENUM_VALUE.fullmatch(text) else REMOVED


def _field_text(value: object, hit: bool, snapshot: tuple[str, ...] | None) -> str:
    kind = type(value)
    if kind in APPROVED_ENUMS:
        return _enum(value)
    if hit and kind in _NAME_FIELDS:
        return REMOVED
    return _RENDER[kind](value, snapshot)


def _rendered(spec: _Spec, values: tuple[object, ...], scan: _Scan, snapshot: tuple[str, ...] | None) -> str:
    """The line from exact `str` pieces only: the registry's id and keys, and each field's rendered text."""
    pieces = [spec.id]
    removed = 0
    for (key, _), value in zip(spec.fields, values, strict=True):
        text = _field_text(value, scan.hit, snapshot)
        removed += text.split("/").count(REMOVED)
        pieces.append("=".join((key, text)))
    if removed:
        pieces.append("=".join((_REMOVED_FIELD, int.__repr__(removed))))
    assert all(type(piece) is str for piece in pieces)
    return "\t".join(pieces)


def _shown(spec: _Spec, fields: Mapping[str, object]) -> str:
    if type(spec) is not _Spec:
        raise TypeError("a log message is a LogMessage member")
    values = _validated(spec, fields)
    scan = _scanned(values)
    if scan.over:
        return "\t".join((REMOVED, "=".join((_REMOVED_FIELD, int.__repr__(len(spec.fields) or 1)))))
    return _rendered(spec, values, scan, _home_snapshot())


def shown_line(message: LogMessage, fields: Mapping[str, object]) -> str:
    """One log line (FR-065): `message`'s id, then a TAB and `key=value` for each declared key in order, then
    `removed=<count>` when anything was shown as `REMOVED`. A row's hit in any name, alone or read together
    with the line's other name, removes every name of the line; a scan past its work bound removes the whole
    line. A call that doesn't match the message's declared keys and types raises `TypeError`."""
    if type(message) is not LogMessage:
        raise TypeError("a log message is a LogMessage member")
    return _shown(message.value, fields)


# --- the finding route ------------------------------------------------------------------------------------


def shown_name(name: Name) -> str:
    """A name, one component at a time, joined by `/` (FR-065). A row's hit in its words, alone or read
    together, removes every component but a digest; a name that is, as a whole, no project-relative words is one
    `REMOVED`, and a refusal's unwalked words are one `REMOVED`."""
    if type(name) is not Name:
        raise TypeError("a name is a Name")
    scan = _scanned((name,))
    return _name_text(name, scan.hit or scan.over)


def shown_host_path(host: HostPath, below: Name | None = None) -> str | None:
    """`host`, then `below`, as `~/<components>` when `host`'s strictly resolved path lies under the home
    folder's strictly resolved snapshot (FO1, FO2, C1, C2); None elsewhere, on any failure, for an inexact
    type, and for a refused `below`, so the finding names no host path."""
    if type(host) is not HostPath or (below is not None and (type(below) is not Name or below._refused)):
        return None
    tail = _tail(host, _home_snapshot())
    if tail is None:
        return None
    scan = _scanned((host,) if below is None else (host, below))
    blocked = scan.hit or scan.over
    shown = [REMOVED if blocked else shown_component(part) for part in tail]
    if below is not None:
        shown.append(_name_text(below, blocked))
    return "/".join(("~", *shown))
