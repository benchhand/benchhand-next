"""Unpacking a downloaded FreeCAD (ADR-0005), within a budget.

The pinned sha256 proves the download is the file FreeCAD published; it doesn't bound how much that file
unpacks to. Every unpacker therefore runs under an :class:`UnpackBudget`, a ceiling on the entries and the
bytes it may write. A zip is extracted member by member and counted as it is written. The other unpackers are
tools that write on their own, so a watcher measures the target while the tool runs and kills it at the
ceiling. Whatever the way, an archive over budget raises :class:`InstallError`, and the caller removes the
staging directory it unpacked into.
"""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import tempfile
import time
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from benchhand_contracts.models.env.freecad_versions_schema import ArchiveKind

from .errors import InstallError

UNPACK_TIMEOUT_SECONDS = 1800
BLOCK_SIZE = 1024 * 1024


@dataclass(frozen=True)
class UnpackBudget:
    """How much an archive may unpack to. The defaults are about three times FreeCAD 1.1.4's own size
    (2.7 GB and 38,000 entries as the macOS app bundle)."""

    max_bytes: int = 8 * 1024**3
    max_entries: int = 200_000
    poll_seconds: float = 1.0
    """How often the target is measured while an unpacking tool runs."""


DEFAULT_BUDGET = UnpackBudget()


def unpack(archive: Path, kind: ArchiveKind, target: Path, budget: UnpackBudget = DEFAULT_BUDGET) -> None:
    """Unpack ``archive`` into the empty directory ``target``, writing no more than ``budget`` allows."""
    _UNPACKERS[kind](archive, target, budget)


def check_tree(root: Path, budget: UnpackBudget) -> None:
    """Raise :class:`InstallError` if ``root`` holds more entries or bytes than ``budget`` allows. Links are
    counted as entries and never followed."""
    entries = size = 0
    for directory, dirs, files in os.walk(root):
        entries += len(dirs) + len(files)
        for name in files:
            try:
                size += os.lstat(os.path.join(directory, name)).st_size
            except OSError:
                continue
        _refuse_over(entries, size, budget)


def _refuse_over(entries: int, size: int, budget: UnpackBudget) -> None:
    if entries > budget.max_entries:
        raise InstallError(
            f"the archive unpacks to more than {budget.max_entries} entries; it was not installed"
        )
    if size > budget.max_bytes:
        raise InstallError(f"the archive unpacks to more than {budget.max_bytes} bytes; it was not installed")


def _run(argv: list[str]) -> None:
    """Run a short tool whose output is small, such as mounting an image."""
    try:
        result = subprocess.run(
            argv, capture_output=True, text=True, timeout=UNPACK_TIMEOUT_SECONDS, check=False
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise InstallError(f"could not run {argv[0]}: {error}") from error
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()[-500:]
        raise InstallError(f"{' '.join(argv[:2])} failed with status {result.returncode}: {detail}")


def _run_limited(argv: list[str], watch: Path, budget: UnpackBudget, cwd: Path | None = None) -> None:
    """Run a tool that writes into ``watch``, and kill it, with everything it started, once ``watch`` holds
    more than ``budget`` allows."""
    with tempfile.TemporaryFile() as log:
        try:
            process = subprocess.Popen(
                argv,
                cwd=cwd,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                start_new_session=os.name == "posix",
            )
        except OSError as error:
            raise InstallError(f"could not run {argv[0]}: {error}") from error
        try:
            _wait(process, argv, watch, budget)
        finally:
            _kill(process)
        if process.returncode != 0:
            log.seek(0)
            detail = log.read().decode(errors="replace").strip()[-500:]
            raise InstallError(f"{' '.join(argv[:2])} failed with status {process.returncode}: {detail}")
    check_tree(watch, budget)


def _wait(process: subprocess.Popen[bytes], argv: list[str], watch: Path, budget: UnpackBudget) -> None:
    deadline = time.monotonic() + UNPACK_TIMEOUT_SECONDS
    while True:
        try:
            process.wait(timeout=budget.poll_seconds)
            return
        except subprocess.TimeoutExpired:
            pass
        check_tree(watch, budget)
        if time.monotonic() > deadline:
            raise InstallError(f"{argv[0]} did not finish within {UNPACK_TIMEOUT_SECONDS} s")


def _kill(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is None:
        try:
            if os.name == "posix":
                os.killpg(process.pid, signal.SIGKILL)
            else:
                process.kill()
        except ProcessLookupError:
            pass
        process.wait()


def _unpack_appimage(archive: Path, target: Path, budget: UnpackBudget) -> None:
    """An AppImage extracts itself, with no FUSE, into ./squashfs-root."""
    archive.chmod(0o755)
    _run_limited([str(archive), "--appimage-extract"], target, budget, cwd=target)


def _unpack_dmg(archive: Path, target: Path, budget: UnpackBudget) -> None:
    """Mount the image read-only at a private mount point, copy the .app out and detach. The image's
    checksum was verified against the pinned sha256 already, so hdiutil doesn't verify it again."""
    mount = Path(tempfile.mkdtemp(dir=target.parent, prefix="mount-"))
    _run(
        [
            "hdiutil",
            "attach",
            "-nobrowse",
            "-noverify",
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
        _run_limited(["ditto", str(apps[0]), str(target / apps[0].name)], target, budget)
    finally:
        subprocess.run(["hdiutil", "detach", str(mount), "-force"], capture_output=True, check=False)
        shutil.rmtree(mount, ignore_errors=True)


def _unpack_zip(archive: Path, target: Path, budget: UnpackBudget) -> None:
    """Extract member by member: check every path and the declared totals first, then count the bytes as
    they are written, since a member can hold more than its header says."""
    try:
        with zipfile.ZipFile(archive) as bundle:
            members = bundle.infolist()
            _check_zip_listing(archive, members, budget)
            written = 0
            for member in members:
                written = _extract_member(bundle, member, target, written, budget)
    except zipfile.BadZipFile as error:
        raise InstallError(f"{archive.name} is not a zip file: {error}") from error


def _check_zip_listing(archive: Path, members: list[zipfile.ZipInfo], budget: UnpackBudget) -> None:
    for member in members:
        if not _stays_inside(member.filename):
            raise InstallError(
                f"{archive.name} holds a path that leaves the install directory: {member.filename}"
            )
    _refuse_over(len(members), sum(member.file_size for member in members), budget)


def _extract_member(
    bundle: zipfile.ZipFile, member: zipfile.ZipInfo, target: Path, written: int, budget: UnpackBudget
) -> int:
    destination = target.joinpath(*PurePosixPath(member.filename.replace("\\", "/")).parts)
    if member.is_dir():
        destination.mkdir(parents=True, exist_ok=True)
        return written
    destination.parent.mkdir(parents=True, exist_ok=True)
    with bundle.open(member) as source, destination.open("wb") as out:
        while block := source.read(BLOCK_SIZE):
            written += len(block)
            _refuse_over(0, written, budget)
            out.write(block)
    return written


def _stays_inside(name: str) -> bool:
    path = PurePosixPath(name.replace("\\", "/"))
    return not path.is_absolute() and ".." not in path.parts and ":" not in path.parts[0]


def _unpack_7z(archive: Path, target: Path, budget: UnpackBudget) -> None:
    """With 7-Zip if there is one, else with bsdtar (macOS's tar and Windows 10's tar.exe read 7z)."""
    for tool in ("7zz", "7z", "7za"):
        if shutil.which(tool):
            _run_limited([tool, "x", "-y", f"-o{target}", str(archive)], target, budget)
            return
    if _is_bsdtar(shutil.which("tar")):
        _run_limited(["tar", "-xf", str(archive), "-C", str(target)], target, budget)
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


_UNPACKERS: dict[ArchiveKind, Callable[[Path, Path, UnpackBudget], None]] = {
    ArchiveKind.appimage: _unpack_appimage,
    ArchiveKind.dmg: _unpack_dmg,
    ArchiveKind.zip: _unpack_zip,
    ArchiveKind.field_7z: _unpack_7z,
}
