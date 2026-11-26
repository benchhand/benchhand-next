"""The managed FreeCAD download (ADR-0005).

It resolves the asset of a supported version for the host platform, downloads it into benchhand's cache
directory, checks its sha256 **before** anything is unpacked, unpacks it there and writes an install record
(``contracts/env/freecad-install``). Everything stays under the cache directory: a FreeCAD that is already on
the machine, such as /Applications/FreeCAD.app, is never read for this, written to or replaced.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import urllib.error
import urllib.request
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from http.client import HTTPResponse
from pathlib import Path, PurePosixPath
from typing import IO
from urllib.parse import urlparse

from benchhand_contracts import validate
from benchhand_contracts.models.env.freecad_install_schema import (
    BenchhandManagedFreecadInstallRecord as FreecadInstall,
)
from benchhand_contracts.models.env.freecad_versions_schema import (
    ArchiveKind,
    BenchhandFreecadVersionsToml,
    FreecadPlatform,
    FreecadVersion,
    PlatformName,
)

from .host import Host
from .versions import asset_for, offered_versions, version_key

INSTALL_SCHEMA_ID = "https://benchhand.github.io/benchhand/contracts/env/freecad-install.schema.json"
RECORD_NAME = "install.json"
BLOCK_SIZE = 1024 * 1024
NETWORK_TIMEOUT_SECONDS = 60
UNPACK_TIMEOUT_SECONDS = 1800

Progress = Callable[[int, int | None], None]
"""Called with the bytes downloaded so far and the total, or None when the server doesn't say."""


class InstallError(RuntimeError):
    """The download, its check or its unpacking failed. Nothing is left installed."""


class NotOfferedError(InstallError):
    """No supported version has a download for what was asked."""


@dataclass(frozen=True)
class Offer:
    """A version and its download for the host platform."""

    version: FreecadVersion
    asset: FreecadPlatform


@dataclass(frozen=True)
class ManagedInstall:
    """A FreeCAD that the managed download installed."""

    record: FreecadInstall
    directory: Path

    @property
    def freecadcmd(self) -> Path:
        return self.directory / self.record.freecadcmd


def resolve_offer(
    versions: BenchhandFreecadVersionsToml, platform: PlatformName, requested: str | None = None
) -> Offer:
    """The download to install: ``requested`` if it is supported, else the newest supported version that
    has a download for ``platform``. Only a supported version is offered, never a deprecated or removed one."""
    offered = offered_versions(versions)
    supported = ", ".join(entry.version for entry in offered) or "none"
    candidates = [entry for entry in offered if requested in (None, entry.version)]
    if not candidates:
        raise NotOfferedError(
            f"FreeCAD {requested} is not offered for download. Supported versions: {supported}."
        )
    for entry in candidates:
        asset = asset_for(entry, platform)
        if asset is not None:
            return Offer(entry, asset)
    raise NotOfferedError(
        f"No supported FreeCAD has a download for {platform.value}. Supported versions: {supported}."
    )


def install_directory(host: Host, version: str, platform: PlatformName) -> Path:
    return host.cache_dir / "freecad" / "installs" / f"{version}-{platform.value}"


def installed_freecads(host: Host) -> list[ManagedInstall]:
    """The managed installs that finished, newest version first. A directory without a valid install
    record is an install that was interrupted or damaged, and isn't listed."""
    root = host.cache_dir / "freecad" / "installs"
    found = [install for path in sorted(root.glob("*")) if (install := _read_install(path)) is not None]
    return sorted(found, key=lambda install: version_key(install.record.version), reverse=True)


def _read_install(directory: Path) -> ManagedInstall | None:
    try:
        data = json.loads((directory / RECORD_NAME).read_text(encoding="utf-8"))
        validate(INSTALL_SCHEMA_ID, data)
    except (OSError, ValueError):
        return None
    install = ManagedInstall(FreecadInstall.model_validate(data), directory)
    return install if install.freecadcmd.is_file() else None


def install_freecad(offer: Offer, host: Host, progress: Progress | None = None) -> ManagedInstall:
    """Download, check, unpack and record ``offer`` under the cache directory, replacing an earlier install
    of the same version. Raises :class:`InstallError`; a failed install leaves no install directory."""
    platform = asset_platform(offer)
    final = install_directory(host, offer.version.version, platform)
    staging_root = host.cache_dir / "freecad" / "staging"
    staging_root.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(dir=staging_root, prefix=f"{final.name}-"))
    try:
        archive = staging / _archive_name(offer.asset.url)
        download(offer.asset.url, archive, offer.asset.sha256, progress)
        unpacked = staging / "install"
        unpacked.mkdir()
        unpack(archive, offer.asset.kind, unpacked)
        archive.unlink()
        record = _write_record(offer, unpacked)
        final.parent.mkdir(parents=True, exist_ok=True)
        if final.exists():
            shutil.rmtree(final)
        os.replace(unpacked, final)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    return ManagedInstall(record, final)


def asset_platform(offer: Offer) -> PlatformName:
    return offer.asset.name


def download(url: str, destination: Path, sha256: str, progress: Progress | None = None) -> None:
    """Fetch ``url`` to ``destination`` and check its sha256. A file that doesn't match is deleted."""
    if urlparse(url).scheme not in {"http", "https"}:
        raise InstallError(f"refusing to download {url}: only http and https URLs are fetched")
    digest = hashlib.sha256()
    try:
        with urllib.request.urlopen(url, timeout=NETWORK_TIMEOUT_SECONDS) as response:  # noqa: S310
            with destination.open("wb") as out:
                _copy(response, out, digest, progress)
    except OSError as error:  # URLError and HTTPError are OSErrors
        destination.unlink(missing_ok=True)
        raise InstallError(f"could not download {url}: {error}") from error
    if digest.hexdigest() != sha256:
        destination.unlink(missing_ok=True)
        raise InstallError(
            f"the download of {url} has sha256 {digest.hexdigest()}, not the listed {sha256}; "
            "nothing was unpacked"
        )


def _copy(response: HTTPResponse, out: IO[bytes], digest: hashlib._Hash, progress: Progress | None) -> None:
    length = response.headers.get("Content-Length")
    total = int(length) if length and length.isdigit() else None
    done = 0
    while block := response.read(BLOCK_SIZE):
        out.write(block)
        digest.update(block)
        done += len(block)
        if progress is not None:
            progress(done, total)


def _archive_name(url: str) -> str:
    return PurePosixPath(urlparse(url).path).name or "download"


def unpack(archive: Path, kind: ArchiveKind, target: Path) -> None:
    """Unpack ``archive`` into the empty directory ``target``."""
    _UNPACKERS[kind](archive, target)


def _run(argv: list[str], cwd: Path | None = None) -> None:
    try:
        result = subprocess.run(
            argv, cwd=cwd, capture_output=True, text=True, timeout=UNPACK_TIMEOUT_SECONDS, check=False
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise InstallError(f"could not run {argv[0]}: {error}") from error
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()[-500:]
        raise InstallError(f"{' '.join(argv[:2])} failed with status {result.returncode}: {detail}")


def _unpack_appimage(archive: Path, target: Path) -> None:
    """An AppImage extracts itself, with no FUSE, into ./squashfs-root."""
    archive.chmod(0o755)
    _run([str(archive), "--appimage-extract"], cwd=target)


def _unpack_dmg(archive: Path, target: Path) -> None:
    """Mount the image read-only at a private mount point, copy the .app out and detach."""
    mount = Path(tempfile.mkdtemp(dir=target.parent, prefix="mount-"))
    _run(
        [
            "hdiutil",
            "attach",
            "-nobrowse",
            "-readonly",
            "-noautoopen",
            "-mountpoint",
            str(mount),
            str(archive),
        ]
    )
    try:
        apps = sorted(mount.glob("*.app"))
        if not apps:
            raise InstallError(f"{archive.name} holds no .app bundle")
        _run(["ditto", str(apps[0]), str(target / apps[0].name)])
    finally:
        subprocess.run(["hdiutil", "detach", str(mount), "-force"], capture_output=True, check=False)
        shutil.rmtree(mount, ignore_errors=True)


def _unpack_zip(archive: Path, target: Path) -> None:
    try:
        with zipfile.ZipFile(archive) as bundle:
            for name in bundle.namelist():
                if not _stays_inside(name):
                    raise InstallError(
                        f"{archive.name} holds a path that leaves the install directory: {name}"
                    )
            bundle.extractall(target)
    except zipfile.BadZipFile as error:
        raise InstallError(f"{archive.name} is not a zip file: {error}") from error


def _stays_inside(name: str) -> bool:
    path = PurePosixPath(name.replace("\\", "/"))
    return not path.is_absolute() and ".." not in path.parts and ":" not in path.parts[0]


def _unpack_7z(archive: Path, target: Path) -> None:
    """With 7-Zip if there is one, else with bsdtar (macOS's tar and Windows 10's tar.exe read 7z)."""
    for tool in ("7zz", "7z", "7za"):
        if shutil.which(tool):
            _run([tool, "x", "-y", f"-o{target}", str(archive)])
            return
    if _is_bsdtar(shutil.which("tar")):
        _run(["tar", "-xf", str(archive), "-C", str(target)])
        return
    raise InstallError(
        "no 7z extractor found: install 7-Zip (7zz, 7z or 7za on PATH) and run the install again"
    )


def _is_bsdtar(tar: str | None) -> bool:
    if tar is None:
        return False
    try:
        result = subprocess.run([tar, "--version"], capture_output=True, text=True, timeout=30, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return "bsdtar" in result.stdout


_UNPACKERS: dict[ArchiveKind, Callable[[Path, Path], None]] = {
    ArchiveKind.appimage: _unpack_appimage,
    ArchiveKind.dmg: _unpack_dmg,
    ArchiveKind.zip: _unpack_zip,
    ArchiveKind.field_7z: _unpack_7z,
}


def locate_freecadcmd(root: Path) -> Path | None:
    """The FreeCADCmd of an unpacked install: a file called freecadcmd, in a directory called bin, nearest
    the top. That is Contents/Resources/bin in an app bundle, usr/bin in an AppImage, bin on Windows."""
    names = {"freecadcmd", "freecadcmd.exe"}
    found = [
        Path(directory) / name
        for directory, _dirs, files in os.walk(root)
        if Path(directory).name == "bin"
        for name in files
        if name.lower() in names
    ]
    return min(found, key=lambda path: len(path.parts), default=None)


def _write_record(offer: Offer, unpacked: Path) -> FreecadInstall:
    freecadcmd = locate_freecadcmd(unpacked)
    if freecadcmd is None:
        raise InstallError(
            f"{_archive_name(offer.asset.url)} unpacked, but holds no bin/freecadcmd; "
            "its layout is not one benchhand knows"
        )
    data = {
        "version": offer.version.version,
        "platform": offer.asset.name.value,
        "kind": offer.asset.kind.value,
        "url": offer.asset.url,
        "sha256": offer.asset.sha256,
        "freecadcmd": freecadcmd.relative_to(unpacked).as_posix(),
        "installed_at": datetime.now(UTC).replace(microsecond=0).isoformat(),
    }
    validate(INSTALL_SCHEMA_ID, data)
    (unpacked / RECORD_NAME).write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return FreecadInstall.model_validate(data)
