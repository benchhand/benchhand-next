# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Read the prototype record root `hw/` where it lies, through its read-only `SafeRoot` (spec 003, FR-002,
FR-005, research R13).

`legacy_tree` opens `hw/` only when the layout names it, that is with `legacy_record`, the value of the
`record-migration` flag the edge decided. With the flag off it gives None and opens nothing under `hw/`. Every
read walks from the root's handle one part at a time without following a link (bhn-kumu). A path the walk refuses
for a link is resolved once: when its target stays inside `hw/`, the read walks that target, again through the
root (T006); a link whose target leaves `hw/` is refused: `LegacyPathRefusedError`, which carries the
`storage.path_refused` finding. The root allows reads only, so nothing here can write under `hw/`.

Paths are project-relative, `hw/...`, as the evidence reader names them.
"""

from __future__ import annotations

import hashlib
import os
import stat
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Literal

from benchhand_core.storage.inside import FileOverCapError
from benchhand_core.storage.layout import ProjectLayout
from benchhand_core.storage.paths import PathRefusal, ProjectAnchor, RootName, SafeRoot, relative_parts

type EntryKind = Literal["file", "folder"]


class LegacyPathRefusedError(OSError):
    """A path under `hw/` that the walk refused: a link, or anything but a regular file or folder."""

    def __init__(self, refusal: PathRefusal) -> None:
        super().__init__(refusal.finding.message)
        self.refusal = refusal


class LegacyTree:
    """The folder `hw/` at `path`, held open, or an absent one (`root` None), from which every read finds nothing.
    `unopened` keeps why a `hw/` that exists could not be opened, for a caller that must not read it as absent."""

    def __init__(
        self,
        root: SafeRoot | None,
        path: Path | None = None,
        refused: PathRefusal | None = None,
        unopened: OSError | None = None,
    ) -> None:
        self._root = root
        self._path = path
        self._refused = refused  # `hw/` itself was refused: every read raises it
        self.unopened = unopened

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

    def _contained(self, inner: str) -> str | None:
        """`inner` with its links resolved, below `hw/`, when its target stays inside `hw/`; None otherwise. Only a
        well-formed path is resolved (FR-063: no empty, `.` or `..` part and no backslash), so the resolved path
        differs from `inner` only through a link, and a malformed path stays refused."""
        if self._path is None or "\\" in inner or isinstance(relative_parts(inner), PathRefusal):
            return None
        base = os.path.realpath(self._path)
        target = os.path.realpath(os.path.join(base, inner))
        if not target.startswith(base + os.sep):
            return None
        return Path(target).relative_to(base).as_posix()

    def _at[T](self, inner: str, act: Callable[[SafeRoot, str], T | PathRefusal]) -> T:
        """`act` on `inner` through the root, or, when the walk refused it and its resolved target is another path
        inside `hw/`, on that target, through the root again. A refusal left raises `LegacyPathRefusedError`."""
        held = self._held()
        found = act(held, inner)
        if isinstance(found, PathRefusal):
            resolved = self._contained(inner)
            if resolved is None or resolved == inner:
                raise LegacyPathRefusedError(found)
            found = act(held, resolved)
            if isinstance(found, PathRefusal):
                raise LegacyPathRefusedError(found)
        return found

    def _open(self, rel: str) -> int:
        inner = self._inner(rel)
        if inner is None:
            raise IsADirectoryError(rel)
        return self._at(inner, SafeRoot.open_file)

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
            found = self._at(inner, SafeRoot.stat)
        except FileNotFoundError:
            return None
        return "folder" if stat.S_ISDIR(found.st_mode) else "file"

    def names(self, rel: str) -> list[str]:
        """The entry names of the folder `rel`, in name order; `FileNotFoundError` when it is absent."""
        inner = self._inner(rel)
        held = self._held().folder(None) if inner is None else self._at(inner, SafeRoot.folder)
        if isinstance(held, PathRefusal):
            raise LegacyPathRefusedError(held)
        with held:
            return sorted(os.listdir(held.fd))


def _unopened(failure: OSError) -> LegacyTree:
    """The empty tree of a `hw/` that could not be opened, keeping `failure` unless `hw/` is absent."""
    absent = isinstance(failure, (FileNotFoundError, NotADirectoryError))
    return LegacyTree(None, unopened=None if absent else failure)


@contextmanager
def legacy_tree(layout: ProjectLayout) -> Iterator[LegacyTree | None]:
    """The prototype record `hw/` of `layout`, held for the block; None with `legacy_record` off, and then
    nothing under `hw/` is opened. A project with no `hw/`, or whose folder can't be opened, reads as empty;
    the tree's `unopened` tells the second apart."""
    if layout.legacy_root is None:
        yield None
        return
    try:
        anchor = ProjectAnchor.open(layout)
    except OSError as failure:
        yield _unopened(failure)
        return
    with anchor:
        try:
            root = anchor.root(RootName.legacy)
        except OSError as failure:
            yield _unopened(failure)
            return
        if isinstance(root, PathRefusal):
            yield LegacyTree(None, refused=root)
            return
        with root:
            yield LegacyTree(root, layout.legacy_root)
