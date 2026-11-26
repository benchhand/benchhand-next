"""The machine benchhand runs on: its platform name in freecad-versions.toml and its cache directory."""

from __future__ import annotations

import os
import platform
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from benchhand_contracts.models.env.freecad_versions_schema import PlatformName

CACHE_DIR_VARIABLE = "BENCHHAND_CACHE_DIR"
"""Overrides the cache directory, for a shared or a read-only home."""

_SYSTEMS = {"darwin": "macos", "linux": "linux", "win32": "windows"}
_X86_64 = {"x86_64", "amd64", "x64"}
_ARM64 = {"arm64", "aarch64"}


class UnsupportedPlatformError(RuntimeError):
    """No FreeCAD download exists for this operating system and architecture."""


@dataclass(frozen=True)
class Host:
    """The facts about a machine that FreeCAD lookup and install depend on. Tests build one by hand."""

    system: str
    """``macos``, ``linux`` or ``windows``; anything else when the OS is not one benchhand supports."""
    machine: str
    """The CPU architecture as ``platform.machine()`` gives it."""
    home: Path
    environ: Mapping[str, str]

    @classmethod
    def current(cls) -> Host:
        return cls(
            system=_SYSTEMS.get(sys.platform, sys.platform),
            machine=platform.machine(),
            home=Path.home(),
            environ=dict(os.environ),
        )

    @property
    def platform(self) -> PlatformName:
        """The platform name freecad-versions.toml uses: arm64 on macOS, aarch64 on Linux."""
        machine = self.machine.lower()
        if machine in _X86_64:
            architecture = "x86_64"
        elif machine in _ARM64:
            architecture = "arm64" if self.system == "macos" else "aarch64"
        else:
            architecture = machine
        try:
            return PlatformName(f"{self.system}-{architecture}")
        except ValueError:
            raise UnsupportedPlatformError(
                f"there is no FreeCAD download for {self.system} on {self.machine}"
            ) from None

    @property
    def cache_dir(self) -> Path:
        """Where benchhand keeps what it downloads."""
        override = self.environ.get(CACHE_DIR_VARIABLE)
        if override:
            return Path(override)
        if self.system == "macos":
            return self.home / "Library" / "Caches" / "benchhand"
        if self.system == "windows":
            local = self.environ.get("LOCALAPPDATA")
            return (Path(local) if local else self.home / "AppData" / "Local") / "benchhand" / "Cache"
        # Linux: design plan D5, ~/.local/share/benchhand, or under $XDG_DATA_HOME when that is set.
        xdg = self.environ.get("XDG_DATA_HOME")
        return (Path(xdg) if xdg else self.home / ".local" / "share") / "benchhand"
