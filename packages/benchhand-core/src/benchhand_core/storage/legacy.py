# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Read the prototype record root `hw/` where it lies, through its read-only `SafeRoot` (spec 003, FR-002,
FR-005, research R13).

`legacy_tree` opens `hw/` only when the layout names it, that is with `legacy_record`, the value of the
`record-migration` flag the edge decided. With the flag off it gives None and opens nothing under `hw/`. Every
read walks from the root's handle one part at a time without following a link (bhn-kumu), so a link anywhere in
the prototype tree is refused: `LegacyPathRefusedError`, which carries the `storage.path_refused` finding. The
root allows reads only, so nothing here can write under `hw/`.

Paths are project-relative, `hw/...`, as the evidence reader names them.
"""

from __future__ import annotations

import hashlib
import os
import stat
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Literal

from benchhand_core.storage.inside import FileOverCapError
from benchhand_core.storage.layout import ProjectLayout
from benchhand_core.storage.paths import PathRefusal, ProjectAnchor, RootName, SafeRoot

type EntryKind = Literal["file", "folder"]


class LegacyPathRefusedError(OSError):
    """A path under `hw/` that the walk refused: a link, or anything but a regular file or folder."""

    def __init__(self, refusal: PathRefusal) -> None:
        super().__init__(refusal.finding.message)
        self.refusal = refusal


class LegacyTree:
    """The folder `hw/`, held open, or an absent one (`root` None), from which every read finds nothing."""

    def __init__(self, root: SafeRoot | None, refused: PathRefusal | None = None) -> None:
        self._root = root
        self._refused = refused  # `hw/` itself was refused: every read raises it

    def _inner(self, rel: str) -> str | None:
        """`rel` below `hw/`, None for `hw` itself; a path elsewhere is a programming error."""
        top, _, inner = rel.partition("/")
        if top != "hw":
            raise ValueError(f"{rel} does not lie under hw/")
        return inner or None

    def _held(self) -> SafeRoot:
        if self._refused is not None:
            raise LegacyPathRefusedError(self._refused)
        if self._root is None:
            raise FileNotFoundError("the project has no hw/ folder")
        return self._root

    def _open(self, rel: str) -> int:
        inner = self._inner(rel)
        if inner is None:
            raise IsADirectoryError(rel)
        fd = self._held().open_file(inner)
        if isinstance(fd, PathRefusal):
            raise LegacyPathRefusedError(fd)
        return fd

    def read(self, rel: str, cap: int) -> bytes:
        """The bytes of the regular file `rel`, at most `cap` of them; past it, `FileOverCapError`."""
        fd = self._open(rel)
        try:
            chunks: list[bytes] = []
            size = 0
            while size <= cap:
                chunk = os.read(fd, cap + 1 - size)
                if not chunk:
                    break
                chunks.append(chunk)
                size += len(chunk)
        finally:
            os.close(fd)
        if size > cap:
            raise FileOverCapError(Path(rel), cap)
        return b"".join(chunks)

    def sha256(self, rel: str) -> str:
        """The sha256 of the regular file `rel`, streamed."""
        fd = self._open(rel)
        with os.fdopen(fd, "rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest()

    def kind(self, rel: str) -> EntryKind | None:
        """Whether `rel` is a regular file or a folder, None when it is absent."""
        inner = self._inner(rel)
        try:
            if inner is None:
                self._held()
                return "folder"
            found = self._held().stat(inner)
        except FileNotFoundError:
            return None
        if isinstance(found, PathRefusal):
            raise LegacyPathRefusedError(found)
        return "folder" if stat.S_ISDIR(found.st_mode) else "file"

    def names(self, rel: str) -> list[str]:
        """The entry names of the folder `rel`, in name order; `FileNotFoundError` when it is absent."""
        held = self._held().folder(self._inner(rel))
        if isinstance(held, PathRefusal):
            raise LegacyPathRefusedError(held)
        with held:
            return sorted(os.listdir(held.fd))


@contextmanager
def legacy_tree(layout: ProjectLayout) -> Iterator[LegacyTree | None]:
    """The prototype record `hw/` of `layout`, held for the block; None with `legacy_record` off, and then
    nothing under `hw/` is opened. A project with no `hw/`, or whose folder can't be opened, reads as empty."""
    if layout.legacy_root is None:
        yield None
        return
    try:
        anchor = ProjectAnchor.open(layout)
    except OSError:
        yield LegacyTree(None)
        return
    with anchor:
        try:
            root = anchor.root(RootName.legacy)
        except OSError:
            yield LegacyTree(None)
            return
        if isinstance(root, PathRefusal):
            yield LegacyTree(None, refused=root)
            return
        with root:
            yield LegacyTree(root)
