# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The project authority rule of the ``providers`` table, and the loader's handoff to spec 010's discovery (spec
009, FR-061; spec 010, FR-074; security S1).

A project's ``benchhand.toml`` may select among the providers the user's file authorized and lower their
deadlines, but it can't register an executable manifest location by itself. Only a location that the user's file
names is authorized, and only once it resolves under its configured root: the directory of the user's file for a
relative path, the path's own directory for an absolute one. A location that only the project's file names, a
pin there included, stays unstarted: it goes on the unauthorized list with its reason and gives a finding, and is
never among the locations handed to discovery. So is a user location that leaves its root through ``..`` or a
link, or that can't be resolved. Entries count as one manifest file by its device and inode, not by how they
spell its path. A finding names the key, never the location or a host path (FR-065).

The handoff also carries the project's selection, ``providers.select``: the provider names a file narrows the
authorized providers to. It is an ordinary setting, so the project's value overrides the user's, and no key in
any file means no selection. The loader reads no manifest, so it can't tell which names exist: spec 010's
discovery applies the selection after precedence, by the registered manifest's name, and gives
``settings.provider_not_selectable`` and ``provider.unselected`` (spec 010, FR-043, FR-074; bead bhn-j2yg). A
selection only narrows and never authorizes: a project location stays unauthorized even when ``select`` names
its provider. It fails closed: a refused item is dropped and the key still counts as set in its file, a refusal
of the key as a whole, or of a table that holds it, selects none, and a file that exists but gave no layer
selects none, so a refusal never lets the layer below widen the selection (lead ruling, 2026-12-06). The merged
config's ``providers.select`` agrees with the handoff: a refused selection, or a file that gave no layer, stands
there as an empty list, never as the user's list or an absent key (PR #213 review r1, P1). ``uniqueItems`` holds
for what the loader hands on, since the TOML path refuses a repeated name as a refusal of the whole key and the
Ajv validators refuse it too, but a ``ProviderSettings`` built directly can keep a repeated name, a route no
consumer takes."""

from __future__ import annotations

import os
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Any

from benchhand_contracts import Finding

from benchhand_core.config.lines import KeyPath
from benchhand_core.config.oserror import errno_name
from benchhand_core.record.finding import Severity

if TYPE_CHECKING:
    from benchhand_core.config.load import ConfigLayer

_TABLE = "providers"
_KEY = "manifests"
MANIFESTS: KeyPath = (_TABLE, _KEY)
"""Where ``benchhand.toml`` lists the manifest locations: ``providers.manifests``."""
_SELECT_KEY = "select"
SELECT: KeyPath = (_TABLE, _SELECT_KEY)
"""Where ``benchhand.toml`` narrows the providers by name: ``providers.select``."""
SETTINGS_SELECT: KeyPath = (_SELECT_KEY,)
"""Where a document of the standalone ``provider/settings`` contract narrows the providers: its own ``select``."""

SETTINGS_PROVIDER_UNAUTHORIZED = "settings.provider_unauthorized"
"""A manifest location that only the project's file names, so it stays unstarted until the user's file names it."""
SETTINGS_PROVIDER_OUTSIDE_ROOT = "settings.provider_outside_root"
"""A location in the user's file that resolves outside its configured root, through ``..`` or a link."""
SETTINGS_PROVIDER_UNRESOLVED = "settings.provider_unresolved"
"""A location in the user's file that can't be resolved, such as a missing file, a link loop or a NUL, or one in a
project's file that the OS refuses for any reason but "not found", such as a NUL, a too-long name or a link loop."""
SETTINGS_PROVIDER_PIN_CONFLICT = "settings.provider_pin_conflict"
"""Entries of the user's file that name one manifest file with different pins, so neither pin authorizes it."""

_FIX = "run `benchhand provider trust <location>` to authorize it in the user's benchhand.toml"

_FileId = tuple[int, int]
"""A file's identity on the host: ``(st_dev, st_ino)``."""


class UnauthorizedReason(StrEnum):
    """Why the loader didn't authorize a manifest location."""

    PROJECT_ONLY = "project-only"
    """Only a project's file names it; a pin there authorizes nothing."""
    OUTSIDE_ROOT = "outside-root"
    """The user's file names it, but it resolves outside its configured root."""
    UNRESOLVED = "unresolved"
    """The user's file names it but it can't be resolved, or a project's file names a path the OS refuses for any
    reason but "not found" (a NUL, a too-long name, a link loop)."""
    CONFLICTING_PINS = "conflicting-pins"
    """The user's file names its manifest file more than once, with different pins: neither pin wins."""


@dataclass(frozen=True)
class AuthorizedLocation:
    """A manifest location the user's file names, resolved under its configured root. Discovery resolves it again
    at launch (spec 010, FR-074)."""

    location: str
    """The location as the user's file wrote it."""
    file: Path
    """The user's ``benchhand.toml``, which names it."""
    root: Path
    """The configured root, resolved: the user file's directory, or an absolute location's own directory."""
    path: Path
    """The manifest file, resolved under ``root``."""
    sha256: str | None = None
    """The pin of a ``PinnedManifest`` entry, which discovery compares with the manifest's bytes."""


@dataclass(frozen=True)
class UnauthorizedLocation:
    """A manifest location the loader didn't authorize (spec 010's ``UnauthorizedLocation``). Read-only: discovery
    reads no manifest there and starts nothing for it; the inspection lists it with the fix
    ``benchhand provider trust <location>``."""

    location: str
    """The location as the file wrote it."""
    file: Path
    """The ``benchhand.toml`` that names it."""
    display: str
    """How a finding names that file, never a full host path (FR-065)."""
    reason: UnauthorizedReason


@dataclass(frozen=True)
class ProviderLocations:
    """The loader's handoff to spec 010's discovery: the authorized locations, user file order, and apart from
    them the read-only list of the locations it didn't authorize, each with its reason, and the selection."""

    authorized: tuple[AuthorizedLocation, ...] = ()
    unauthorized: tuple[UnauthorizedLocation, ...] = ()
    selected: frozenset[str] | None = None
    """The provider names of ``providers.select``, the project's over the user's, which discovery applies by the
    registered manifest's name; ``None`` when no file sets the key, so every authorized provider is used. An
    empty set selects none. It narrows the authorized providers and authorizes none (spec 009, FR-061)."""


@dataclass(frozen=True)
class _Entry:
    """One item of ``providers.manifests``: where the file lists it, the location and its pin."""

    index: int
    """The item's index in the layer's values, after the contract check removed any refused item."""
    written: int
    """The item's index as the file wrote it, which a finding names."""
    location: str
    sha256: str | None


class _Refused(Exception):
    """A location the loader can't hand over: its reason, and the errno name when the OS refused it."""

    def __init__(self, reason: UnauthorizedReason, code: str = "") -> None:
        super().__init__(reason.value)
        self.reason = reason
        self.code = code


def without_project_manifests(data: dict[str, Any], *, in_project: bool) -> dict[str, Any]:
    """``data`` for the merge: a project's ``providers.manifests`` never reaches the merged config, so the merged
    ``providers.manifests`` is the user's list alone. The project's entries reach only the handoff."""
    table = data.get(_TABLE)
    if not in_project or not isinstance(table, dict) or _KEY not in table:
        return data
    kept = {key: value for key, value in table.items() if key != _KEY}
    return {**data, _TABLE: kept}


def layer_selection(layer: ConfigLayer, at: KeyPath = SELECT) -> frozenset[str] | None:
    """The provider names ``layer``'s file selects at ``at``, or ``None`` when it doesn't set that key. The
    contract check dropped each refused item, so what is left is selected. A file that wrote the key, or a table
    holding it, but has no list left there, because the contract refused it as a whole, selects none: a refusal
    is never absent (fail closed)."""
    items = _value_at(layer.values, at)
    if isinstance(items, list):
        return frozenset(item for item in items if isinstance(item, str))
    refused = any(_on_select(parts, at) for parts, _ in layer.refusals)
    written = any(parts[: len(at)] == at for parts in layer.positions)
    return frozenset() if refused or written else None


def with_closed_selection(
    data: dict[str, Any], layer: ConfigLayer | None, *, at: KeyPath | None
) -> dict[str, Any]:
    """``data`` for the merge with a refused selection at ``at`` standing as an empty list, so the merged config
    never shows the layer below's wider list in its place, as the handoff never does. ``at`` is None for a
    contract whose shape the loader doesn't know, which it leaves as it is."""
    if (
        at is None
        or layer is None
        or isinstance(_value_at(data, at), list)
        or layer_selection(layer, at) is None
    ):
        return data
    return closed_selection(data, at)


def closed_selection(data: dict[str, Any], at: KeyPath) -> dict[str, Any]:
    """``data`` with an empty list at ``at``, which selects none, keeping each table on the way or adding it: the
    merged config of a load with a file that gave no layer, which may have set the selection (fail closed)."""
    head, rest = str(at[0]), at[1:]
    if not rest:
        return {**data, head: []}
    below = data.get(head)
    return {**data, head: closed_selection(below if isinstance(below, dict) else {}, rest)}


def _value_at(data: Any, parts: KeyPath) -> Any:
    for part in parts:
        if not isinstance(data, dict) or part not in data:
            return None
        data = data[part]
    return data


def _on_select(parts: KeyPath, at: KeyPath) -> bool:
    """Whether a refusal at ``parts`` is of the selection at ``at``, an item of it, or a table that holds it."""
    return parts[: len(at)] == at[: len(parts)]


def _selection(layers: Sequence[ConfigLayer], *, unusable: bool, at: KeyPath) -> frozenset[str] | None:
    """The selection of the last layer that sets the key at ``at``, the project's over the user's. A file that
    exists but gave no layer may have set it, so then nothing is selected (fail closed)."""
    if unusable:
        return frozenset()
    selected: frozenset[str] | None = None
    for layer in layers:
        chosen = layer_selection(layer, at)
        selected = selected if chosen is None else chosen
    return selected


@dataclass
class _Handoff:
    """The handoff being built: the user's resolved entries by manifest file identity, in file order, and what was
    refused."""

    by_file: dict[_FileId, list[_Named]] = field(default_factory=dict)
    unauthorized: list[UnauthorizedLocation] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)

    def refuse(self, layer: ConfigLayer, entry: _Entry, reason: UnauthorizedReason, finding: Finding) -> None:
        self.unauthorized.append(_unauthorized(layer, entry, reason))
        self.findings.append(finding)


@dataclass(frozen=True)
class _Named:
    """One entry of the user's file and the location it resolved to."""

    layer: ConfigLayer
    entry: _Entry
    location: AuthorizedLocation


def provider_locations(
    layers: Sequence[ConfigLayer], *, unusable: bool = False, select_at: KeyPath = SELECT
) -> tuple[ProviderLocations, list[Finding]]:
    """The handoff from each layer's valid ``providers.manifests`` and the selection at ``select_at``, and a
    finding for each refused location. The user's layers authorize; a project location is handed over only as the
    user's location it resolves to. ``unusable`` says a file exists that gave no layer, so its selection is
    unknown."""
    handoff = _Handoff()
    for layer in (layer for layer in layers if not layer.in_project):
        for entry in _entries(layer):
            try:
                identity, found = _authorize(layer, entry)
            except _Refused as refused:
                handoff.refuse(layer, entry, refused.reason, _refused_finding(layer, entry, refused))
                continue
            handoff.by_file.setdefault(identity, []).append(_Named(layer, entry, found))
    authorized = [_one_pin(handoff, named) for named in handoff.by_file.values()]
    for layer in (layer for layer in layers if layer.in_project):
        for entry in _entries(layer):
            _select(handoff, layer, entry)
    found = tuple(location for location in authorized if location is not None)
    selected = _selection(layers, unusable=unusable, at=select_at)
    return ProviderLocations(found, tuple(handoff.unauthorized), selected), handoff.findings


def _select(handoff: _Handoff, layer: ConfigLayer, entry: _Entry) -> None:
    """A project entry: nothing when it resolves to a file the user's file names (authorized there, or refused
    there), an unresolved refusal for a path the OS refuses (an errno, not "not found"), else a project-only refusal,
    which includes an entry that escapes its root: that refusal has no errno, and the entry never reaches
    discovery."""
    try:
        identity: _FileId | None = _file_id(_resolve(layer.file.parent, entry.location)[1])
    except _Refused as refused:
        if refused.code and refused.code != "ENOENT":
            handoff.refuse(layer, entry, refused.reason, _refused_finding(layer, entry, refused))
            return
        identity = None
    if identity not in handoff.by_file:
        handoff.refuse(layer, entry, UnauthorizedReason.PROJECT_ONLY, _project_only_finding(layer, entry))


def _one_pin(handoff: _Handoff, named: list[_Named]) -> AuthorizedLocation | None:
    """The one authorized location for a manifest file the user's file names, perhaps more than once: the first
    pinned entry when any entry pins it, else the first entry, so an unpinned alias never drops a pin. Entries
    that pin it differently authorize nothing, and each entry naming the file gives a finding (fail closed)."""
    pinned = [one.location for one in named if one.location.sha256 is not None]
    if len({location.sha256 for location in pinned}) > 1:
        for one in named:
            finding = _pin_conflict_finding(one.layer, one.entry)
            handoff.refuse(one.layer, one.entry, UnauthorizedReason.CONFLICTING_PINS, finding)
        return None
    return (pinned or [named[0].location])[0]


def _entries(layer: ConfigLayer) -> Iterable[_Entry]:
    table = layer.values.get(_TABLE)
    items = table.get(_KEY) if isinstance(table, dict) else None
    for index, item in enumerate(items if isinstance(items, list) else []):
        written = layer.written_path((*MANIFESTS, index))[-1]
        written = written if isinstance(written, int) else index
        if isinstance(item, str):
            yield _Entry(index, written, item, None)
        elif isinstance(item, dict) and isinstance(item.get("path"), str):
            sha256 = item.get("sha256")
            yield _Entry(index, written, item["path"], sha256 if isinstance(sha256, str) else None)


def _authorize(layer: ConfigLayer, entry: _Entry) -> tuple[_FileId, AuthorizedLocation]:
    root, path = _resolve(layer.file.parent, entry.location)
    return _file_id(path), AuthorizedLocation(entry.location, layer.file, root, path, entry.sha256)


def _file_id(path: Path) -> _FileId:
    """The manifest file's identity, its device and inode, so that two spellings of one file, such as a hard link
    or a case variant on a case-insensitive file system, count as one file. Taken after the containment checks."""
    try:
        status = os.stat(path)
    except OSError as error:
        raise _Refused(UnauthorizedReason.UNRESOLVED, errno_name(error)) from None
    return status.st_dev, status.st_ino


def _resolve(holder: Path, location: str) -> tuple[Path, Path]:
    """The configured root of ``location`` and the manifest file, both resolved, the file strictly under the root.
    A relative location's root is ``holder``, the directory of the file that lists it, as the contract states
    (``Provider.Settings.ProviderSettings.manifests``: a path relative to the file that holds it; spec 010 research
    R13). An absolute one's root is its own manifest directory, and any ``..`` in it is refused (lead ruling,
    2026-12-02). Each part must exist: a missing file, a link loop or a NUL, which no OS path holds, is refused as
    unresolved."""
    if "\x00" in location:
        raise _Refused(UnauthorizedReason.UNRESOLVED, "EINVAL")
    written = Path(location)
    if written.is_absolute() and ".." in written.parts:
        raise _Refused(UnauthorizedReason.OUTSIDE_ROOT)
    try:
        root = (written.parent if written.is_absolute() else holder).resolve(strict=True)
        path = (holder / written).resolve(strict=True)
    except OSError as error:
        raise _Refused(UnauthorizedReason.UNRESOLVED, errno_name(error)) from None
    except RuntimeError:
        # Python 3.12 raises RuntimeError for a link loop; its message names the path, so it is never kept.
        raise _Refused(UnauthorizedReason.UNRESOLVED, "ELOOP") from None
    except ValueError:
        # A path the OS can't hold; the message can quote it, so it is never kept.
        raise _Refused(UnauthorizedReason.UNRESOLVED, "EINVAL") from None
    if path == root or not path.is_relative_to(root):
        raise _Refused(UnauthorizedReason.OUTSIDE_ROOT)
    return root, path


def _unauthorized(layer: ConfigLayer, entry: _Entry, reason: UnauthorizedReason) -> UnauthorizedLocation:
    return UnauthorizedLocation(entry.location, layer.file, layer.display, reason)


def _project_only_finding(layer: ConfigLayer, entry: _Entry) -> Finding:
    what = (
        f"{_key(entry)} names a provider manifest that the user's benchhand.toml doesn't authorize, so it stays "
        f"unstarted: {_FIX}"
    )
    return layer.finding(SETTINGS_PROVIDER_UNAUTHORIZED, Severity.warning, (*MANIFESTS, entry.index), what)


def _pin_conflict_finding(layer: ConfigLayer, entry: _Entry) -> Finding:
    what = (
        f"{_key(entry)} names a provider manifest that another entry pins differently, so neither pin authorizes "
        f"it and it stays unstarted: {_FIX}"
    )
    return layer.finding(SETTINGS_PROVIDER_PIN_CONFLICT, Severity.error, (*MANIFESTS, entry.index), what)


def _refused_finding(layer: ConfigLayer, entry: _Entry, refused: _Refused) -> Finding:
    parts = (*MANIFESTS, entry.index)
    if refused.reason is UnauthorizedReason.OUTSIDE_ROOT:
        what = (
            f"{_key(entry)} resolves outside its root, through .. or a link, so the provider stays unstarted"
        )
        return layer.finding(SETTINGS_PROVIDER_OUTSIDE_ROOT, Severity.error, parts, what)
    what = f"{_key(entry)} can't be resolved ({refused.code}), so the provider stays unstarted"
    return layer.finding(SETTINGS_PROVIDER_UNRESOLVED, Severity.error, parts, what)


def _key(entry: _Entry) -> str:
    return f"providers.manifests[{entry.written}]"
