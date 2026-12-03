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

Limit: a project's provider list doesn't narrow the user-authorized set yet. The spec has no selection field
(gap bhn-fw0s)."""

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
    them the read-only list of the locations it didn't authorize, each with its reason."""

    authorized: tuple[AuthorizedLocation, ...] = ()
    unauthorized: tuple[UnauthorizedLocation, ...] = ()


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


def provider_locations(layers: Sequence[ConfigLayer]) -> tuple[ProviderLocations, list[Finding]]:
    """The handoff from each layer's valid ``providers.manifests``, and a finding for each refused location. The
    user's layers authorize; a project location is handed over only as the user's location it resolves to."""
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
    return ProviderLocations(found, tuple(handoff.unauthorized)), handoff.findings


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
