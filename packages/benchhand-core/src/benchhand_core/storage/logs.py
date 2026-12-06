# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The storage log writer (spec 003, FR-065, FR-063; plan-review S5; analyze check S5; CWE-117, CWE-276,
CWE-532, CWE-59).

`create_log` makes one log file below `.benchhand/logs/`, such as a storage log or one of spec 004's job files
under `logs/jobs/`. It reaches the folder by `storage.paths`' no-follow walk from the project anchor, so a link at
`.benchhand`, at `logs/` or at a folder below it is refused with `storage.path_refused` and nothing is made where
it points (FR-063). `logs/` is made exactly 0700 when absent (FR-065). The file is created with `O_EXCL`,
never through a link, and made exactly 0600 by its handle, whatever the umask (FR-065).

`StorageLog.write` writes one line from a fixed message and typed fields (`storage.privacy.shown_line`); it
carries no free text. The message is a `LogMessage` member, from a closed registry. Counts, flags, approved enum
members, errno names and layout digests are written as they are; names and host paths one component at a time in
their shown shape, the home folder as `~`, unless a credential row recognises anything in any name of the line,
alone or read together, which removes every name of it. Any other value, a `str` among them, raises `TypeError`
at the call, so one call is one line and no field can forge another. A job's worker output is recorded only as
counts.

The home folder is never given: the writer takes it itself, once per line, from an absolute `HOME` or the
account's home, strictly resolved (bhn-gqey.11, FO1, C1). A `StorageLog` is made only by `create_log`, and its
`name` is the logs-relative name the walk just created, the one producer of `log_opened`'s `path`.

`logs/` is made exactly 0700 whatever the umask. Each other folder the walk makes, `.benchhand/` and a folder
below `logs/`, takes the umask's mode with owner read, write and search added, so a umask that masks the owner
can't leave a folder a log can't be made in: 0755 under a umask of 022, 0700 under one of 077 or 277. FR-065
asks 0700 of `logs/` alone. A folder that exists keeps its mode. A link or any other entry that isn't a regular
file at the log's own name is refused with `storage.path_refused`.

What this module doesn't do: it doesn't append to a log file that exists, which gives `FileExistsError`; each
log is a new file. It writes no rotation and no bound on a log's size. Credentials go by `storage.credentials`'
rows, inside `shown_line`. The audit log is spec 011's, with its own rules.
"""

from __future__ import annotations

import os
from types import TracebackType
from typing import Self

from benchhand_core.storage.paths import Folder, PathRefusal, ProjectAnchor, RootName, relative_parts
from benchhand_core.storage.privacy import Field, LogMessage, Name, shown_line

__all__ = ["LOG_FILE_MODE", "LogMessage", "StorageLog", "create_log"]

LOG_FILE_MODE = 0o600
"""Each log file's mode, exactly, whatever the umask (FR-065)."""

_LOG_MINT = object()
"""The key a `StorageLog` is made with; only `create_log` holds it (FO1)."""


class StorageLog:
    """One log file, open for writing; each line it writes is scrubbed by the rules of a finding."""

    def __init__(self, key: object, fd: int, name: Name) -> None:
        if key is not _LOG_MINT:
            raise TypeError("a storage log is made only by create_log")
        self._fd = fd
        self.name = name

    def write(self, message: LogMessage, /, **fields: Field) -> None:
        """One line: the fixed `message`, then each declared typed field, as `storage.privacy.shown_line` shows
        them, then a newline. A field is a whole typed value, never text or a fragment of streamed output; a
        bare `str` is refused."""
        self._line(shown_line(message, fields))

    def _line(self, text: str) -> None:
        view = memoryview((text + "\n").encode("utf-8"))
        while view:
            view = view[os.write(self._fd, view) :]

    def close(self) -> None:
        os.close(self._fd)

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self, kind: type[BaseException] | None, exc: BaseException | None, tb: TracebackType | None
    ) -> None:
        self.close()


def create_log(anchor: ProjectAnchor, path: str) -> StorageLog | PathRefusal:
    """The new log file at `path` below `.benchhand/logs/`, such as `storage.log` or `jobs/<job-id>.log`, each
    absent folder on the way made. A path breach, a link included, at a folder or at the file's own name, is a
    `PathRefusal` and nothing is made; an existing regular file raises `FileExistsError`. The log's `name` is
    minted from the walk's checked result for the file it created (C3)."""
    parts = relative_parts(path)
    if isinstance(parts, PathRefusal):
        return parts
    *folders, name = parts
    root = anchor.root(RootName.logs, create=True)
    if isinstance(root, PathRefusal):
        return root
    with root:
        held = root.folder("/".join(folders) if folders else None, create=True)
        if isinstance(held, PathRefusal):
            return held
        with held:
            fd = _created(held, name)
            if isinstance(fd, PathRefusal):
                return fd
            walked = held.walked_name(name)
            if isinstance(walked, PathRefusal):
                os.close(fd)
                return walked
    try:
        os.fchmod(fd, LOG_FILE_MODE)  # the create's mode passes through the umask; this one doesn't (FR-065)
    except BaseException:
        os.close(fd)
        raise
    return StorageLog(_LOG_MINT, fd, walked)


def _created(held: Folder, name: str) -> int | PathRefusal:
    """The new file `name` in `held`; at an existing name, a link or any other entry but a regular file is
    refused (FR-063), and a regular file raises `FileExistsError`."""
    try:
        return held.create(name, LOG_FILE_MODE)
    except FileExistsError:
        refused = held.collision(name)
        if refused is None:
            raise
        return refused
