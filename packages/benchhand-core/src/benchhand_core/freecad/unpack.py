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
import threading
import time
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import IO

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
    max_log_bytes: int = 64 * 1024
    """How much of an unpacking tool's output is kept, the end of it; the rest is dropped as it is read."""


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


class _Tail:
    """Reads a tool's output on a thread and keeps only its last ``limit`` bytes, so a tool that prints
    without end can't fill the disk or the memory through its log."""

    def __init__(self, stream: IO[bytes], limit: int) -> None:
        self._stream = stream
        self._limit = limit
        self._kept = b""
        self._thread = threading.Thread(target=self._read, daemon=True)
        self._thread.start()

    def _read(self) -> None:
        while block := self._stream.read(BLOCK_SIZE):
            self._kept = (self._kept + block)[-self._limit :]

    def text(self) -> str:
        self._thread.join(timeout=5)
        return self._kept.decode(errors="replace").strip()


def require_free_space(directory: Path, budget: UnpackBudget) -> None:
    """Refuse to start an extractor the disk can't hold. An external tool is allowed to write up to
    ``budget.max_bytes`` before it is stopped, so that much must be free first."""
    free = shutil.disk_usage(directory).free
    if free < budget.max_bytes:
        raise InstallError(
            f"only {free} bytes are free in {directory}, and unpacking may write up to {budget.max_bytes}; "
            "free some space, or point BENCHHAND_CACHE_DIR at a larger disk"
        )


def _run(argv: list[str], budget: UnpackBudget = DEFAULT_BUDGET) -> None:
    """Run a short tool whose output is small, such as mounting an image."""
    _run_tool(argv, budget)


def _run_limited(argv: list[str], watch: Path, budget: UnpackBudget, cwd: Path | None = None) -> None:
    """Run a tool that writes into ``watch``, and kill it, with everything it started, once ``watch`` holds
    more than ``budget`` allows. The check is made every ``budget.poll_seconds``, so what a tool writes
    between two checks is not limited: the archives are hash-pinned official releases (docs/freecad-install.md)."""
    _run_tool(argv, budget, watch=watch, cwd=cwd)
    check_tree(watch, budget)


def _run_tool(
    argv: list[str], budget: UnpackBudget, watch: Path | None = None, cwd: Path | None = None
) -> None:
    try:
        process = subprocess.Popen(
            argv,
            cwd=cwd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            start_new_session=os.name == "posix",
        )
    except OSError as error:
        raise InstallError(f"could not run {argv[0]}: {error}") from error
    assert process.stdout is not None
    tail = _Tail(process.stdout, budget.max_log_bytes)
    try:
        _wait(process, argv, watch, budget)
    finally:
        _kill(process)
    if process.returncode != 0:
        raise InstallError(
            f"{' '.join(argv[:2])} failed with status {process.returncode}: {tail.text()[-500:]}"
        )


def _wait(
    process: subprocess.Popen[bytes], argv: list[str], watch: Path | None, budget: UnpackBudget
) -> None:
    deadline = time.monotonic() + UNPACK_TIMEOUT_SECONDS
    while True:
        try:
            process.wait(timeout=budget.poll_seconds)
            return
        except subprocess.TimeoutExpired:
            pass
        if watch is not None:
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
    require_free_space(target, budget)
    archive.chmod(0o755)
    _run_limited([str(archive), "--appimage-extract"], target, budget, cwd=target)


def _unpack_dmg(archive: Path, target: Path, budget: UnpackBudget) -> None:
    """Mount the image read-only at a private mount point, copy the .app out and detach. The image's
    checksum was verified against the pinned sha256 already, so hdiutil doesn't verify it again."""
    require_free_space(target, budget)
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
        ],
        budget,
    )
    try:
        apps = sorted(mount.glob("*.app"))
        if not apps:
            raise InstallError(f"{archive.name} holds no .app bundle")
        _run_limited(["ditto", str(apps[0]), str(target / apps[0].name)], target, budget)
    finally:
        subprocess.run(
            ["hdiutil", "detach", str(mount), "-force"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        shutil.rmtree(mount, ignore_errors=True)


def _unpack_zip(archive: Path, target: Path, budget: UnpackBudget) -> None:
    """Extract member by member: check every path and the declared totals first, then count the entries
    and bytes as they are created, since a member can hold more than its header says and a file's parent
    directories are entries too."""
    try:
        with zipfile.ZipFile(archive) as bundle:
            members = bundle.infolist()
            _check_zip_listing(archive, members, budget)
            tally = _ZipTally(target.resolve())
            for member in members:
                _extract_member(bundle, member, tally, budget)
    except zipfile.BadZipFile as error:
        raise InstallError(f"{archive.name} is not a zip file: {error}") from error


def _parts(name: str) -> tuple[str, ...]:
    return tuple(part for part in PurePosixPath(name.replace("\\", "/")).parts if part != ".")


def _check_zip_listing(archive: Path, members: list[zipfile.ZipInfo], budget: UnpackBudget) -> None:
    created: set[tuple[str, ...]] = set()
    for member in members:
        if not _stays_inside(member.filename):
            raise InstallError(
                f"{archive.name} holds a path that leaves the install directory: {member.filename}"
            )
        parts = _parts(member.filename)
        created.update(parts[:depth] for depth in range(1, len(parts) + 1))
    _refuse_over(len(created), sum(member.file_size for member in members), budget)


@dataclass
class _ZipTally:
    """What the extraction has created so far: every directory, parents included, and every file."""

    root: Path
    entries: set[tuple[str, ...]] = field(default_factory=set)
    written: int = 0


def _extract_member(
    bundle: zipfile.ZipFile, member: zipfile.ZipInfo, tally: _ZipTally, budget: UnpackBudget
) -> None:
    parts = _parts(member.filename)
    destination = tally.root.joinpath(*parts)
    if not destination.resolve().is_relative_to(tally.root):
        raise InstallError(f"{member.filename} would be written outside the install directory")
    directory = destination if member.is_dir() else destination.parent
    directory.mkdir(parents=True, exist_ok=True)
    tally.entries.update(parts[:depth] for depth in range(1, len(parts) + 1))
    _refuse_over(len(tally.entries), tally.written, budget)
    if member.is_dir():
        return
    with bundle.open(member) as source, destination.open("wb") as out:
        while block := source.read(BLOCK_SIZE):
            tally.written += len(block)
            _refuse_over(0, tally.written, budget)
            out.write(block)


def _stays_inside(name: str) -> bool:
    """No absolute path, no .. and no drive in any component: on Windows ``a/C:/x`` would leave the target."""
    path = PurePosixPath(name.replace("\\", "/"))
    return not path.is_absolute() and ".." not in path.parts and not any(":" in part for part in path.parts)


def _unpack_7z(archive: Path, target: Path, budget: UnpackBudget) -> None:
    """With 7-Zip if there is one, else with bsdtar (macOS's tar and Windows 10's tar.exe read 7z)."""
    require_free_space(target, budget)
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
