# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The logs zone the chain appends to: the chain log and the audit (spec 011, FR-034, FR-045, FR-068; plan.md,
Storage).

A call with a project writes under ``.benchhand/logs/`` in the project. A call with no project writes under
``logs/`` in the user state directory: the one the edge read from ``BENCHHAND_STATE_DIR``, or else the platform's
user state folder for ``benchhand`` (FR-045; spec 003, FR-042). Each folder below the anchor is opened by name
from its parent, without following a link, and made mode 0700 when missing, so that a link at any of them fails
the write instead of leading it elsewhere. A folder the call makes, and a private folder such as the audit's, is
set to mode 0700 through its handle, so neither the umask nor an earlier mode leaves it open (FR-068). A log file
is opened the same way, only a regular file with one link is written, and it is set to mode 0600 through its
handle. A mode that can't be set raises ``OSError``, and the write doesn't happen."""

from __future__ import annotations

import errno
import os
import stat
from pathlib import Path

from benchhand_core.middleware.step import CallContext
from benchhand_core.storage.layout import ProjectLayout
from benchhand_core.storage.state import user_folders

_LAYOUT = ProjectLayout(Path())
"""A layout rooted at the empty path, so that its zone paths are the parts below any anchor."""
PROJECT_LOGS = _LAYOUT.logs
"""The logs zone, relative to the project root (spec 003's layout)."""
AUDIT_LOGS = _LAYOUT.audit_logs
"""The audit folder inside it, relative to the project root (spec 003's layout)."""
STATE_LOGS = Path("logs")  # FR-045: fixed at <state>/logs/audit/, independent of the project layout.
"""The logs zone of a call with no project, relative to the user state directory (FR-045)."""

_DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC
_FOLDER_MODE = 0o700
_FILE_MODE = 0o600
_CREATE_RETRIES = 5
_LOG_FILE = os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
"""``O_NONBLOCK`` makes a FIFO in the log's place fail to open rather than wait for a reader."""


def open_logs_folder(context: CallContext, *private: str) -> int:
    """The handle of the call's logs zone, or of the private folder ``private`` names inside it, each made when
    missing; the private folders are set to mode 0700. Raises ``OSError`` when a folder can't be made, opened or
    set to its mode, or is a link."""
    if context.project_root is not None:
        anchor, zone = context.project_root, PROJECT_LOGS.parts
    else:
        # STUB(bhn-mol-fvtx.5): the MCP edge still has to resolve BENCHHAND_STATE_DIR into CallContext.state_dir;
        # until it does, a no-project MCP call writes under the platform user state folder.
        anchor, zone = user_folders(context.state_dir).state, STATE_LOGS.parts
        os.makedirs(anchor, _FOLDER_MODE, exist_ok=True)
    folder = os.open(anchor, _DIRECTORY)
    for index, name in enumerate((*zone, *private)):
        try:
            opened = _open_folder(folder, name, private=index >= len(zone))
        finally:
            os.close(folder)
        folder = opened
    return folder


def open_log_file(folder: int, name: str, *, readable: bool = False, create: bool = True) -> int:
    """The handle of the log file ``name`` in ``folder``, opened to append and set to mode 0600; also to read
    when ``readable``; made when missing unless ``create`` is False, when a missing file raises
    ``FileNotFoundError``. Raises ``OSError`` when it isn't a regular file with one link or its mode can't be
    set."""
    access = os.O_RDWR if readable else os.O_WRONLY
    if create:
        log = _open_creating(folder, name, access)
    else:
        log = os.open(name, access | (_LOG_FILE & ~os.O_CREAT), dir_fd=folder)
    try:
        status = os.fstat(log)
        if not stat.S_ISREG(status.st_mode):
            raise OSError(errno.EINVAL, "the log is not a regular file")
        if status.st_nlink > 1:
            raise OSError(errno.EMLINK, "the log has another hard link")
        _set_mode(log, status, _FILE_MODE)
    except BaseException:
        os.close(log)
        raise
    return log


def _open_creating(folder: int, name: str, access: int) -> int:
    """Open ``name`` in ``folder``, creating it. Two processes creating one file at once can make the open fail
    with ENOENT on macOS although the folder exists, so a missing file is tried a few more times."""
    for _ in range(_CREATE_RETRIES):
        try:
            return os.open(name, access | _LOG_FILE, _FILE_MODE, dir_fd=folder)
        except FileNotFoundError:
            continue
    return os.open(name, access | _LOG_FILE, _FILE_MODE, dir_fd=folder)


def _open_folder(parent: int, name: str, *, private: bool) -> int:
    """The folder ``name`` in ``parent``, made when missing, opened only when it is no link, and set to mode 0700
    when this call made it or it is ``private``."""
    made = True
    try:
        os.mkdir(name, _FOLDER_MODE, dir_fd=parent)
    except FileExistsError:
        made = False
    folder = os.open(name, _DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
    if made or private:
        try:
            _set_mode(folder, os.fstat(folder), _FOLDER_MODE)
        except BaseException:
            os.close(folder)
            raise
    return folder


def _set_mode(handle: int, status: os.stat_result, mode: int) -> None:
    """Set the open folder or file ``handle``, whose status is ``status``, to ``mode`` when it has another."""
    if stat.S_IMODE(status.st_mode) != mode:
        os.fchmod(handle, mode)
