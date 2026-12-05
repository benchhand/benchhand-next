# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Fences: advisory `fcntl.flock` locks held across one short step (spec 003, FR-069).

STUB(bhn-4npe): this module holds only the fences spec 001's flow lock takes: `file_fence` and
`shared_file_fence` on the regular file `.benchhand/flow/.lock` (003, FR-070), and `fd_fence` and `pass_fence`,
the writer-intent fence on the open handle of the flow folder. `file_fence` also holds spec 005's record
transaction lock `.benchhand/record-txn/lock` (005, FR-081), taken without waiting. The fences on spec 003's
own folders, the bounded wait FR-069 sets for every fence here and its refusal `storage.fence_busy` land with that
bead. Until then each fence here that waits does so without bound, so a live writer that stalls while it holds one
blocks every step that waits for it.

A fence is no lock file of the kind 003 FR-049 bans: it names no owner, guards no run, and goes away when its
process exits, so a crash leaves nothing to clear.
"""

from __future__ import annotations

import contextlib
import fcntl
import os
import stat
from collections.abc import Iterator

from benchhand_core.storage import ancestry

FENCE_MODE = 0o600  # the fence file holds no data; only its owner opens it
_OPEN = os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC


class FenceNotRegularError(OSError):
    """The fence's name holds a link or something other than a regular file."""


@contextlib.contextmanager
def file_fence(folder: ancestry.Held, name: str, *, wait: bool = True) -> Iterator[None]:
    """Hold an exclusive `flock` on the regular file `name` in the last folder of `folder`, waiting for it; with
    `wait` off, `BlockingIOError` when another open holds it.

    The file is created, mode `FENCE_MODE`, when it is missing, and opened without following a link, under
    `ancestry.mutating`: below a folder another local user could change it raises `ancestry.Breach` and nothing
    is made. A link or a file that isn't regular gives `FenceNotRegularError`. The file is never removed."""
    with ancestry.mutating(folder):
        fd = os.open(name, _OPEN, FENCE_MODE, dir_fd=folder.fd)
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise FenceNotRegularError("the fence is not a regular file")
            os.fchmod(fd, FENCE_MODE)
        except BaseException:
            os.close(fd)
            raise
    try:
        fcntl.flock(fd, fcntl.LOCK_EX if wait else fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            yield
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


_READ_OPEN = os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC


@contextlib.contextmanager
def shared_file_fence(folder_fd: int, name: str) -> Iterator[bool]:
    """Hold a shared `flock` on the regular file `name` in the folder `folder_fd`, waiting for it, and give True;
    give False, holding nothing, when the file is absent. A reader's fence: it opens the file read-only, creates
    nothing and changes no mode, so it needs no write access. A link or a file that isn't regular gives
    `FenceNotRegularError`."""
    try:
        fd = os.open(name, _READ_OPEN, dir_fd=folder_fd)
    except FileNotFoundError:
        yield False
        return
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise FenceNotRegularError("the fence is not a regular file")
        fcntl.flock(fd, fcntl.LOCK_SH)
        try:
            yield True
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


@contextlib.contextmanager
def fd_fence(fd: int) -> Iterator[None]:
    """Hold an exclusive `flock` on the open handle `fd`, a file's or a folder's, waiting for it. The handle is
    the caller's and stays open.

    STUB(bhn-4npe): the wait has no bound. FR-069's bounded wait and its refusal `storage.fence_busy` land with
    that bead."""
    fcntl.flock(fd, fcntl.LOCK_EX)
    try:
        yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)


def pass_fence(fd: int) -> None:
    """Wait while another open of the file or folder `fd` holds it under `fd_fence`, then hold nothing: a shared
    `flock` taken and released at once. Readers that pass don't wait for each other, and a reader that has
    passed doesn't hold the fence while it reads. Known limit, accepted under the single-user threat model
    (spec 003, FR-063): a writer taking `fd_fence` still waits for the passes in flight, each two system calls
    long, and `flock` promises no order among waiters, so no count bounds that step.

    STUB(bhn-4npe): the wait has no bound. A live writer that stalls after it takes `fd_fence` and before it
    takes the lock it guards keeps every reader waiting here, as a writer that stalls while it holds
    `.benchhand/flow/.lock` keeps readers waiting there. FR-069's bounded wait and its refusal
    `storage.fence_busy` land with that bead."""
    fcntl.flock(fd, fcntl.LOCK_SH)
    fcntl.flock(fd, fcntl.LOCK_UN)
