# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Atomic file writes and durable folder creation (spec 003, FR-064; ADR-0026 decision 2).

`write_atomic` writes a temporary file in the target's folder, syncs it, renames it over the target and syncs
the folder, so a crash leaves the old bytes or the new ones, never a mix. Any failure before the rename, a full
disk included, publishes nothing and removes the temporary file. `make_dirs` creates each missing folder of a
path and syncs the parent of each one it creates, so a new folder is on disk before anything is written into it.

On macOS a sync is `F_FULLFSYNC`, since `fsync` there doesn't flush the drive's cache; where the file system
refuses it, plain `fsync` is used.
"""

from __future__ import annotations

import contextlib
import fcntl
import os
import secrets
import stat
from pathlib import Path

_TEMPORARY = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC
_FOLDER = os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC
_NEW_FILE_MODE = 0o666  # narrowed by the umask, as any file the user's tools create


def _sync(fd: int) -> None:
    """Flush the open file or folder `fd` to the disk."""
    full = getattr(fcntl, "F_FULLFSYNC", None)
    if full is not None:
        with contextlib.suppress(OSError):  # a file system without it: plain fsync below
            fcntl.fcntl(fd, full)
            return
    os.fsync(fd)


def sync_folder(folder: Path) -> None:
    """Flush the folder `folder`, so the names created, renamed or removed in it are on disk."""
    fd = os.open(folder, _FOLDER)
    try:
        _sync(fd)
    finally:
        os.close(fd)


def sync_folder_if_openable(folder: Path) -> None:
    """Flush the folder `folder` as `sync_folder` does, unless the user can't open it (EACCES or EPERM: one they
    can search but not read), which is skipped. Once it is open, any flush error raises."""
    try:
        fd = os.open(folder, _FOLDER)
    except PermissionError:
        return
    try:
        _sync(fd)
    finally:
        os.close(fd)


def _write_all(fd: int, data: bytes) -> None:
    view = memoryview(data)
    while view:
        view = view[os.write(fd, view) :]


def write_atomic(path: Path, data: bytes) -> None:
    """Replace `path` with `data` whole: a temporary file in the same folder, synced, renamed over `path`, then
    the folder synced. A replaced file keeps its permission bits; a new one gets the user's default. Any failure
    before the rename leaves `path` as it was and removes the temporary file, then raises."""
    folder = path.parent
    temporary = folder / f".{path.name}.{secrets.token_hex(8)}.tmp"
    fd = os.open(temporary, _TEMPORARY, _NEW_FILE_MODE)
    try:
        with contextlib.suppress(FileNotFoundError):
            os.fchmod(fd, stat.S_IMODE(os.stat(path).st_mode))
        _write_all(fd, data)
        _sync(fd)
    except BaseException:
        os.close(fd)
        temporary.unlink(missing_ok=True)
        raise
    os.close(fd)
    try:
        os.replace(temporary, path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
    sync_folder(folder)


def make_dirs(path: Path) -> None:
    """Create the folder `path` and each missing folder above it, top down, and sync the parent of each one
    created, so it is on disk before anything goes into it. A folder that already exists is left as it is; a
    file or anything else at one of the names raises `FileExistsError`."""
    missing: list[Path] = []
    current = path
    while not current.is_dir():
        missing.append(current)
        current = current.parent
    for folder in reversed(missing):
        try:
            folder.mkdir()
        except FileExistsError:
            if not folder.is_dir():  # another process made it first, or something else holds the name
                raise
        sync_folder(folder.parent)
