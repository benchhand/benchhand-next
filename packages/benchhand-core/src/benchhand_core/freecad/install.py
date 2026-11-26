"""The managed FreeCAD download (ADR-0005).

It resolves the asset of a supported version for the host platform, downloads it into benchhand's cache
directory, checks its sha256 **before** anything is unpacked, unpacks it there and writes an install record
(``contracts/env/freecad-install``). Everything stays under the cache directory: a FreeCAD that is already on
the machine, such as /Applications/FreeCAD.app, is never read for this, written to or replaced.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import os
import shutil
import stat
import tempfile
import urllib.error
import urllib.request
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
    BenchhandFreecadVersionsToml,
    FreecadPlatform,
    FreecadVersion,
    PlatformName,
)

from .errors import InstallError
from .host import Host
from .unpack import DEFAULT_BUDGET, UnpackBudget, unpack
from .versions import asset_for, offered_versions, version_key

INSTALL_SCHEMA_ID = "https://benchhand.github.io/benchhand/contracts/env/freecad-install.schema.json"
RECORD_NAME = "install.json"
BLOCK_SIZE = 1024 * 1024
NETWORK_TIMEOUT_SECONDS = 60

Progress = Callable[[int, int | None], None]
"""Called with the bytes downloaded so far and the total, or None when the server doesn't say."""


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


def installs_root(host: Host) -> Path:
    return host.cache_dir / "freecad"


def staging_root(host: Host) -> Path:
    return host.cache_dir / "freecad" / ".staging"


def install_directory(host: Host, version: str) -> Path:
    """Where a version is installed: <cache>/freecad/<version>, as design plan D5 has it."""
    return installs_root(host) / version


class UnsafeCacheError(InstallError):
    """The cache directory could be changed by someone else, so what is in it can't be trusted to run."""


def cache_problem(host: Host) -> str | None:
    """Why the cache directory and its freecad directory can't be trusted to hold executables, or None.
    On POSIX each must be the user's own and not writable by group or others; a directory that doesn't
    exist yet is nothing to distrust. On Windows the cache is under %LOCALAPPDATA%, which the default ACL
    makes private to the user; benchhand does not verify the ACL (docs/freecad-install.md)."""
    for directory in (host.cache_dir, host.cache_dir / "freecad"):
        problem = _entry_problem(directory, directory=True)
        if problem is not None:
            return problem
    return None


def ancestor_problem(host: Host) -> str | None:
    """Why the places above the cache directory can't be trusted, or None. On POSIX another user who can
    replace any directory on the path, from the cache directory's parent up to /, can swap what the path
    names, whatever the cache's own mode is. Every ancestor must belong to the user or root, and must not be
    writable by group or others unless it has the sticky bit (as /tmp has), which stops them renaming
    entries they don't own. Ancestors that don't exist yet are skipped; they are created with the cache."""
    if os.name != "posix":
        return None
    for ancestor in host.cache_dir.resolve().parents:
        try:
            info = ancestor.stat()
        except FileNotFoundError:
            continue
        except OSError as error:
            return f"{ancestor} can't be read: {error}"
        if info.st_uid not in (0, os.getuid()):
            return f"{ancestor} is owned by neither you nor root"
        if info.st_mode & 0o022 and not info.st_mode & stat.S_ISVTX:
            mode = stat.S_IMODE(info.st_mode)
            return f"{ancestor} is writable by group or others without the sticky bit (mode {mode:04o})"
    return None


def _entry_problem(path: Path, *, directory: bool) -> str | None:
    if os.name != "posix":
        return None
    try:
        info = path.stat()
    except FileNotFoundError:
        return None
    except OSError as error:
        return f"{path} can't be read: {error}"
    if directory and not stat.S_ISDIR(info.st_mode):
        return f"{path} is not a directory"
    if info.st_uid != os.getuid():
        return f"{path} is owned by another user"
    if info.st_mode & 0o022:
        return f"{path} is writable by group or others (mode {stat.S_IMODE(info.st_mode):04o})"
    return None


def path_problem(host: Host, command: Path) -> str | None:
    """Why the resolved ``command`` can't be trusted: every directory from the cache directory down to the
    one that holds it, and the file itself, must pass the check of :func:`cache_problem`. A directory in
    the chain that another user can write to would let them swap the executable."""
    root = host.cache_dir.resolve()
    chain = [command, *command.parents]
    for path in chain:
        if path == root.parent:
            break
        problem = _entry_problem(path, directory=path != command)
        if problem is not None:
            return problem
    return None


def _private_cache(host: Host) -> None:
    """Create the directories for an install, private to the user, and refuse a cache that isn't."""
    for directory in (host.cache_dir, host.cache_dir / "freecad"):
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        problem = ancestor_problem(host) or cache_problem(host)
        if problem is not None:
            raise UnsafeCacheError(
                f"{problem}. Run `chmod go-w` on it, or point BENCHHAND_CACHE_DIR elsewhere."
            )


def _lstat(path: Path) -> os.stat_result:
    return path.lstat()


def prepare_staging(host: Host) -> Path:
    """The staging directory, checked, for the temporary directories of one install. It is where an
    archive is unpacked and an AppImage is run, so it must be the user's own, mode 0700, a real directory
    (not a link) inside the cache directory. It is created 0700 when absent. Raises :class:`UnsafeCacheError`."""
    staging = staging_root(host)
    try:
        info = _lstat(staging)
    except FileNotFoundError:
        staging.mkdir(mode=0o700)
        staging.chmod(0o700)
        info = _lstat(staging)
    except OSError as error:
        raise UnsafeCacheError(f"{staging} can't be read: {error}") from error
    problem = _staging_problem(staging, info, host)
    if problem is not None:
        raise UnsafeCacheError(f"{problem}. Remove it, or point BENCHHAND_CACHE_DIR elsewhere.")
    return staging


def _staging_problem(staging: Path, info: os.stat_result, host: Host) -> str | None:
    if stat.S_ISLNK(info.st_mode):
        return f"{staging} is a symbolic link"
    if not stat.S_ISDIR(info.st_mode):
        return f"{staging} is not a directory"
    if not staging.resolve().is_relative_to(host.cache_dir.resolve()):
        return f"{staging} is outside the cache directory"
    if os.name == "posix" and info.st_uid != os.getuid():
        return f"{staging} is owned by another user"
    if os.name == "posix" and stat.S_IMODE(info.st_mode) != 0o700:
        return f"{staging} has mode {stat.S_IMODE(info.st_mode):04o}, not 0700"
    return None


def _make_private(tree: Path) -> None:
    """Take group and other write permission off everything unpacked, so the install passes
    :func:`path_problem` whatever modes the archive carried. Links are left alone."""
    if os.name != "posix":
        return
    for directory, dirs, files in os.walk(tree):
        for name in (".", *dirs, *files):
            path = Path(directory) / name
            if not path.is_symlink():
                path.chmod(stat.S_IMODE(path.lstat().st_mode) & ~0o022)


def installed_freecads(host: Host) -> list[ManagedInstall]:
    """The managed installs that finished and can be trusted, newest version first. An install is left out
    when it has no valid record, its FreeCADCmd leaves its directory, or a directory on the way to the
    executable can be written by another user (see :func:`install_problems`)."""
    return [install for install, problem in _load_installs(host) if problem is None]


def install_problems(host: Host) -> list[str]:
    """Why each otherwise valid install is not trusted; empty when all are."""
    return [problem for _install, problem in _load_installs(host) if problem is not None]


def _load_installs(host: Host) -> list[tuple[ManagedInstall, str | None]]:
    root = installs_root(host)
    if ancestor_problem(host) is not None or cache_problem(host) is not None:
        return []
    loaded = [
        install for path in sorted(root.glob("*")) if (install := _read_install(path, root)) is not None
    ]
    loaded.sort(key=lambda install: version_key(install.record.version), reverse=True)
    return [(install, _trust_problem(install, host)) for install in loaded]


def _trust_problem(install: ManagedInstall, host: Host) -> str | None:
    command = verified_freecadcmd(install)
    return None if command is None else path_problem(host, command)


def _read_install(directory: Path, root: Path) -> ManagedInstall | None:
    if not _inside(directory, root):
        return None
    try:
        data = json.loads((directory / RECORD_NAME).read_text(encoding="utf-8"))
        validate(INSTALL_SCHEMA_ID, data)
    except (OSError, ValueError):
        return None
    install = ManagedInstall(FreecadInstall.model_validate(data), directory)
    ok = _inside(directory / RECORD_NAME, directory) and verified_freecadcmd(install) is not None
    return install if ok else None


def _inside(path: Path, root: Path) -> bool:
    """Whether ``path`` exists and, with every symbolic link followed, is within ``root``."""
    try:
        return path.resolve(strict=True).is_relative_to(root.resolve(strict=True))
    except OSError:
        return False


def verified_freecadcmd(install: ManagedInstall) -> Path | None:
    """The install's FreeCADCmd, resolved: a file that stays inside the install directory once every
    symbolic link is followed. The resolved path is the one to run, so a link swapped after this check
    isn't followed; what remains is the gap between this check and the launch."""
    command = install.freecadcmd
    if not _inside(command, install.directory):
        return None
    resolved = command.resolve(strict=True)
    return resolved if resolved.is_file() else None


def trusted_freecadcmd(install: ManagedInstall, host: Host) -> Path | None:
    """The resolved FreeCADCmd of ``install`` if it is contained and every directory down to it is trusted."""
    command = verified_freecadcmd(install)
    if command is None or ancestor_problem(host) or cache_problem(host) or path_problem(host, command):
        return None
    return command


def install_freecad(
    offer: Offer, host: Host, progress: Progress | None = None, budget: UnpackBudget = DEFAULT_BUDGET
) -> ManagedInstall:
    """Download, check, unpack and record ``offer`` under the cache directory, replacing an earlier install
    of the same version. An archive that unpacks to more than ``budget`` allows is refused. Raises
    :class:`InstallError`; a failed install leaves no install directory."""
    final = install_directory(host, offer.version.version)
    _private_cache(host)
    staging = Path(tempfile.mkdtemp(dir=prepare_staging(host), prefix=f"{final.name}-"))
    try:
        archive = staging / _archive_name(offer.asset.url)
        download(offer.asset.url, archive, offer.asset.sha256, progress)
        unpacked = staging / "install"
        unpacked.mkdir()
        unpack(archive, offer.asset.kind, unpacked, budget)
        archive.unlink()
        record = _write_record(offer, unpacked)
        _make_private(unpacked)
        final.parent.mkdir(mode=0o700, exist_ok=True)
        try:
            if final.exists():
                shutil.rmtree(final)
            os.replace(unpacked, final)
        except OSError as error:
            raise InstallError(f"could not move the install into {final}: {error}") from error
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    install = ManagedInstall(record, final)
    if trusted_freecadcmd(install, host) is None:  # a link that pointed into staging now points nowhere
        shutil.rmtree(final, ignore_errors=True)
        raise InstallError(f"the install at {final} failed its own check after it was moved into place")
    return install


def download(url: str, destination: Path, sha256: str, progress: Progress | None = None) -> None:
    """Fetch ``url`` to ``destination`` and check its sha256. A file that doesn't match is deleted."""
    if urlparse(url).scheme not in {"http", "https"}:
        raise InstallError(f"refusing to download {url}: only http and https URLs are fetched")
    digest = hashlib.sha256()
    try:
        with urllib.request.urlopen(url, timeout=NETWORK_TIMEOUT_SECONDS) as response:  # noqa: S310
            with destination.open("wb") as out:
                _copy(response, out, digest, progress)
    except (OSError, http.client.HTTPException) as error:  # URLError and HTTPError are OSErrors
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
    if total is not None and done != total:
        raise OSError(f"the transfer ended after {done} of {total} bytes")


def _archive_name(url: str) -> str:
    return PurePosixPath(urlparse(url).path).name or "download"


def locate_freecadcmd(root: Path) -> Path | None:
    """The FreeCADCmd of an unpacked install: a file called freecadcmd, in a directory called bin, nearest
    the top, that stays inside ``root`` once its symbolic links are followed. That is Contents/Resources/bin
    in an app bundle, usr/bin in an AppImage, bin on Windows."""
    return next(iter(_freecadcmd_candidates(root, contained=True)), None)


def _freecadcmd_candidates(root: Path, contained: bool) -> list[Path]:
    names = {"freecadcmd", "freecadcmd.exe"}
    found = [
        Path(directory) / name
        for directory, _dirs, files in os.walk(root)
        if Path(directory).name == "bin"
        for name in files
        if name.lower() in names
    ]
    found.sort(key=lambda path: len(path.parts))
    return [path for path in found if not contained or (_inside(path, root) and path.is_file())]


def _write_record(offer: Offer, unpacked: Path) -> FreecadInstall:
    freecadcmd = locate_freecadcmd(unpacked)
    if freecadcmd is None:
        escaping = bool(_freecadcmd_candidates(unpacked, contained=False))
        raise InstallError(
            f"{_archive_name(offer.asset.url)} unpacked, but "
            + (
                "its freecadcmd is a link that leaves the install directory"
                if escaping
                else "holds no bin/freecadcmd; its layout is not one benchhand knows"
            )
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
