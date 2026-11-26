"""The list of FreeCAD versions (freecad-versions.toml, ADR-0005)."""

from __future__ import annotations

import tomllib
from functools import cache
from importlib.resources import files
from pathlib import Path

from benchhand_contracts import validate
from benchhand_contracts.models.env.freecad_versions_schema import (
    BenchhandFreecadVersionsToml as FreecadVersions,
)
from benchhand_contracts.models.env.freecad_versions_schema import (
    FreecadPlatform,
    FreecadVersion,
    PlatformName,
    VersionStatus,
)

SCHEMA_ID = "https://benchhand.github.io/benchhand/contracts/env/freecad-versions.schema.json"
FILE_NAME = "freecad-versions.toml"

__all__ = [
    "FILE_NAME",
    "SCHEMA_ID",
    "FreecadPlatform",
    "FreecadVersion",
    "FreecadVersions",
    "VersionListError",
    "asset_for",
    "bundled_versions",
    "find_version",
    "load_versions",
    "offered_versions",
    "version_key",
]


class VersionListError(ValueError):
    """freecad-versions.toml is not a valid list: it breaks its contract, or repeats a version or a platform."""


@cache
def bundled_versions() -> FreecadVersions:
    """The list that ships with this release."""
    return load_versions(files("benchhand_core.freecad") / FILE_NAME)  # type: ignore[arg-type]


def load_versions(path: Path) -> FreecadVersions:
    """Read and check a version list. Raises :class:`VersionListError`."""
    try:
        data = tomllib.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as error:
        raise VersionListError(f"{path}: {error}") from error
    try:
        validate(SCHEMA_ID, data)
    except ValueError as error:
        raise VersionListError(f"{path}: {error}") from error
    versions = FreecadVersions.model_validate(data)
    _refuse_repeats(path, versions)
    return versions


def _refuse_repeats(path: Path, versions: FreecadVersions) -> None:
    seen: set[str] = set()
    for entry in versions.versions:
        if entry.version in seen:
            raise VersionListError(f"{path}: version {entry.version} is listed twice")
        seen.add(entry.version)
        names = [asset.name for asset in entry.platforms]
        if len(set(names)) != len(names):
            raise VersionListError(f"{path}: version {entry.version} lists a platform twice")


def version_key(version: str) -> tuple[int, ...]:
    """A sort key: 1.10.0 is newer than 1.9.0."""
    return tuple(int(part) for part in version.split("."))


def find_version(versions: FreecadVersions, version: str) -> FreecadVersion | None:
    return next((entry for entry in versions.versions if entry.version == version), None)


def offered_versions(versions: FreecadVersions) -> list[FreecadVersion]:
    """The versions the managed download offers, newest first: the supported ones."""
    offered = [entry for entry in versions.versions if entry.status is VersionStatus.supported]
    return sorted(offered, key=lambda entry: version_key(entry.version), reverse=True)


def asset_for(entry: FreecadVersion, platform: PlatformName) -> FreecadPlatform | None:
    return next((asset for asset in entry.platforms if asset.name is platform), None)
