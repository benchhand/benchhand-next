# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The handover zip: its deterministic bytes and its publication in ``exports/`` (design-v8.7 §5 Release, step 3;
§10; VI-N2; bead bhn-hdcaj.6, M4.6).

:func:`write_zip` writes the entries, sorted by path, each dated 1980-01-01 00:00, with mode 0644, made on Unix and
deflated at level 9, so the same entries give the same bytes with the same zlib. :func:`publish_zip` writes it to a
temporary file in ``exports/``, syncs it, links it to its name and syncs ``exports/``. The link is create-only: a name
that something holds already is accepted only when its full sha256 equals the new zip's, and anything else there is
:class:`ZipConflict`, left as it is. ``exports/`` and the file are opened with no link followed, so nothing is written
through a link. The temporary name is removed on every outcome."""

from __future__ import annotations

import contextlib
import hashlib
import os
import secrets
import stat
import zipfile
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from benchhand_core.project.pause import pause
from benchhand_core.storage.atomic import sync_fd
from benchhand_core.storage.inside import open_folder_below

__all__ = ["EXPORTS", "Published", "ZipConflict", "publish_zip", "write_zip"]

EXPORTS = "exports"
_EPOCH = (1980, 1, 1, 0, 0, 0)
_MODE = (stat.S_IFREG | 0o644) << 16
_UNIX = 3
_LEVEL = 9
_CHUNK = 1 << 20
_NEW = os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC
_READ = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC


class ZipConflict(Exception):
    """``exports/<name>`` holds something other than the zip composed now: it is left as it is."""

    def __init__(self, name: str) -> None:
        super().__init__(
            f"{EXPORTS}/{name} holds other bytes than the zip composed now, so it is left as it is"
        )
        self.name = name


@dataclass(frozen=True)
class Published:
    """The zip in ``exports/``: its name, its sha256, and whether that name held the same bytes already."""

    name: str
    sha256: str
    existed: bool


def write_zip(out: BinaryIO, entries: Iterable[tuple[str, bytes]]) -> None:
    """Write the deterministic zip of ``entries``, (path, bytes) pairs, to ``out``, sorted by path."""
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=_LEVEL) as archive:
        for path, data in sorted(entries, key=lambda each: each[0]):
            info = zipfile.ZipInfo(path, date_time=_EPOCH)
            info.create_system = _UNIX
            info.external_attr = _MODE
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=_LEVEL)


def _sha256_fd(fd: int) -> str:
    digest = hashlib.sha256()
    os.lseek(fd, 0, os.SEEK_SET)
    while chunk := os.read(fd, _CHUNK):
        digest.update(chunk)
    return digest.hexdigest()


def _existing_sha256(folder: int, name: str) -> str | None:
    """The sha256 of the regular file ``name`` in ``folder``, None when it is anything else."""
    try:
        fd = os.open(name, _READ, dir_fd=folder)
    except OSError:
        return None
    try:
        return _sha256_fd(fd) if stat.S_ISREG(os.fstat(fd).st_mode) else None
    finally:
        os.close(fd)


def _temporary(folder: int, entries: Iterable[tuple[str, bytes]]) -> tuple[str, str]:
    """A synced temporary file in ``folder`` holding the zip of ``entries``: its name and its sha256."""
    name = f".release-{secrets.token_hex(8)}.zip.tmp"
    fd = os.open(name, _NEW, 0o644, dir_fd=folder)
    try:
        with os.fdopen(os.dup(fd), "w+b") as out:
            write_zip(out, entries)
            out.flush()
        sync_fd(fd)
        return name, _sha256_fd(fd)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(name, dir_fd=folder)
        raise
    finally:
        os.close(fd)


def publish_zip(project: Path, stem: str, entries: Iterable[tuple[str, bytes]]) -> Published:
    """Write the zip of ``entries`` to ``<project>/exports/<stem>-<sha8>.zip`` (the module's rules). Raises
    :class:`ZipConflict` when that name holds other bytes, and ``OSError`` when ``exports/`` is a link or can't be
    written."""
    folder = open_folder_below(project, [EXPORTS], create=True)
    if folder is None:  # create=True makes it
        raise FileNotFoundError(f"{EXPORTS}/ can't be made")
    try:
        temporary, sha256 = _temporary(folder, entries)
        name = f"{stem}-{sha256[:8]}.zip"
        try:
            existed = _link(folder, temporary, name, sha256)
        finally:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(temporary, dir_fd=folder)
        sync_fd(folder)
    finally:
        os.close(folder)
    pause("release.zip_linked")
    return Published(name, sha256, existed)


def _link(folder: int, temporary: str, name: str, sha256: str) -> bool:
    """Link ``temporary`` to ``name``, create-only; True when ``name`` held these very bytes already."""
    try:
        os.link(temporary, name, src_dir_fd=folder, dst_dir_fd=folder, follow_symlinks=False)
    except FileExistsError:
        if _existing_sha256(folder, name) == sha256:
            return True
        raise ZipConflict(name) from None
    return False
