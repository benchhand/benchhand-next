# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The logs zone the chain appends to: the chain log and the audit (spec 011, FR-034, FR-045, FR-068; plan.md,
Storage).

A call with a project writes under ``.benchhand/logs/`` in the project. A call with no project writes under
``logs/`` in the user state directory: the one the edge read from ``BENCHHAND_STATE_DIR``, or else the platform's
user state folder for ``benchhand`` (FR-045; spec 003, FR-042). Each folder below the anchor is opened by name
from its parent, without following a link, and made mode 0700 when missing, so that a link at any of them fails
the write instead of leading it elsewhere. A log file is opened the same way, and only a regular file with one
link is written."""

from __future__ import annotations

import contextlib
import errno
import os
import stat
from pathlib import Path

from benchhand_core.middleware.step import CallContext
from benchhand_core.storage.state import user_folders

PROJECT_LOGS = Path(".benchhand") / "logs"
"""The logs zone, relative to the project root."""
# STUB(bhn-p33n): spec 003's logs zone gives the folder.
STATE_LOGS = Path("logs")
"""The logs zone of a call with no project, relative to the user state directory (FR-045)."""

_DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC
_CREATE_RETRIES = 5
_LOG_FILE = os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
"""``O_NONBLOCK`` makes a FIFO in the log's place fail to open rather than wait for a reader."""


def open_logs_folder(context: CallContext, *inner: str) -> int:
    """The handle of the call's logs zone, or of the folder ``inner`` names inside it, each made when missing.
    Raises ``OSError`` when a folder can't be made or opened, or is a link."""
    if context.project_root is not None:
        anchor, parts = context.project_root, (*PROJECT_LOGS.parts, *inner)
    else:
        anchor, parts = user_folders(context.state_dir).state, (*STATE_LOGS.parts, *inner)
        os.makedirs(anchor, 0o700, exist_ok=True)
    folder = os.open(anchor, _DIRECTORY)
    for name in parts:
        try:
            opened = _open_folder(folder, name)
        finally:
            os.close(folder)
        folder = opened
    return folder


def open_log_file(folder: int, name: str, *, readable: bool = False) -> int:
    """The handle of the log file ``name`` in ``folder``, opened to append and made mode 0600 when missing; also
    to read when ``readable``. Raises ``OSError`` when it isn't a regular file with one link."""
    access = os.O_RDWR if readable else os.O_WRONLY
    log = _open_creating(folder, name, access)
    try:
        status = os.fstat(log)
        if not stat.S_ISREG(status.st_mode):
            raise OSError(errno.EINVAL, "the log is not a regular file")
        if status.st_nlink > 1:
            raise OSError(errno.EMLINK, "the log has another hard link")
    except BaseException:
        os.close(log)
        raise
    return log


def _open_creating(folder: int, name: str, access: int) -> int:
    """Open ``name`` in ``folder``, creating it. Two processes creating one file at once can make the open fail
    with ENOENT on macOS although the folder exists, so a missing file is tried a few more times."""
    for _ in range(_CREATE_RETRIES):
        try:
            return os.open(name, access | _LOG_FILE, 0o600, dir_fd=folder)
        except FileNotFoundError:
            continue
    return os.open(name, access | _LOG_FILE, 0o600, dir_fd=folder)


def _open_folder(parent: int, name: str) -> int:
    """The folder ``name`` in ``parent``, made when missing, opened only when it is no link."""
    with contextlib.suppress(FileExistsError):
        os.mkdir(name, 0o700, dir_fd=parent)
    return os.open(name, _DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
