# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Fences: advisory `fcntl.flock` locks held across one short step (spec 003, FR-069, FR-070).

A fence is a shared or an exclusive `flock` on an open handle of a folder that already exists, or of a regular
file that already exists, held across one short step and released by its holder or by its process's exit. It
creates no file, names no owner and guards no run, so it is no lock file of the kind FR-049 bans: the lease stays
the run guard and names its holder (FR-045). A crash leaves nothing to clear.

Each fence is named by a `ProjectLayout` member, `FenceName`'s value, and `hold` opens it through the project
anchor's walk of FR-063 (`storage.paths`): no part is followed through a link, and the handle is ``O_CLOEXEC``.

- `objects_fence`, `objects/`: shared by a writer from its first `put` to the removal of its pins, exclusive and
  non-blocking for a collection (FR-035);
- `staged_build_fence`, `staging/<job-id>/`: shared for each staged-result admission; exclusive for the seal's
  take, for a seal from its intent until its staging cleanup ends, for the build's final renew and its
  `build.json` write, and for a takeover of its `build:` lease; exclusive and non-blocking for recovery (FR-060);
- `sealed_versions_fence`, `sealed/versions/`: exclusive for a seal's final renew and publish, and for a
  takeover of a `seal:` lease (FR-047);
- `flow_lock`, the regular file `.benchhand/flow/.lock`, spec 001's flow lock (FR-070), which `make_flow_lock`
  creates once and nothing removes; and `flow`, spec 001's writer intent on the flow folder's handle.

A request either waits a bounded time, `FENCE_WAIT_MS`, and then refuses with `storage.fence_busy`, naming the
fence, or, made without waiting, takes one try and returns at once. The bound governs the moment the fence is
granted: a waiting request whose try takes the lock at or past its deadline releases it and refuses. A file
system whose lock call fails with ``ENOLCK`` or ``EOPNOTSUPP`` refuses with `storage.fence_unsupported`: the step
never runs unfenced. A refusal's finding holds a fixed message, the fence's name and at most an errno's symbolic
name: no record value, host path or system text. A file fence's entry is classified before it is opened, so a
link, a folder or a FIFO at its name is refused unopened.

`file_fence`, `shared_file_fence`, `fd_fence` and `pass_fence` are spec 001's flow lock's fences on handles its
own walk opened (`record.store.flow_lock`). They keep their callers' contract, a context manager that raises an
`OSError`, and raise `FenceError`, an `OSError` that carries the refusal.

What this module does not guard against (single-user threat model, FR-063):

- The lock is advisory: a process that doesn't ask for the fence isn't stopped by it.
- `flock` has no timeout, so the bounded wait retries a non-blocking request with a short backoff. `flock`
  promises no order among waiters either way: a request made later can take the fence first, and a stream of
  shared holders can keep an exclusive request out until its bound runs out.
- The lock belongs to the open file description. A child made by `fork` without an `exec` shares it and keeps
  the fence held after its parent dies; a child that execs doesn't, as the handle is ``O_CLOEXEC``.
- On a network file system the lock may be emulated or local to one host; one that refuses it is refused here.
"""

from __future__ import annotations

import contextlib
import errno
import fcntl
import os
import stat
import time
from collections.abc import Iterator
from dataclasses import dataclass
from enum import StrEnum
from types import TracebackType
from typing import Self

from benchhand_contracts import Finding
from benchhand_contracts.models.common.finding_schema import Severity

from benchhand_core.storage.layout import ProjectLayout
from benchhand_core.storage.paths import PATH_REFUSED, Folder, PathRefusal, ProjectAnchor, RootName, SafeRoot

__all__ = [
    "FENCE_BUSY",
    "FENCE_MODE",
    "FENCE_UNSUPPORTED",
    "FENCE_WAIT_MS",
    "FenceError",
    "FenceName",
    "FenceNotRegularError",
    "FenceRefusal",
    "Held",
    "fd_fence",
    "file_fence",
    "hold",
    "make_flow_lock",
    "pass_fence",
    "shared_file_fence",
]

FENCE_BUSY = "storage.fence_busy"
FENCE_UNSUPPORTED = "storage.fence_unsupported"

FENCE_WAIT_MS = 10_000  # STUB(bhn-mol-9jv.7): a lead estimate until FR-069 names it as storage.fence_wait_ms
FENCE_MODE = 0o600  # the fence file holds no data; only its owner opens it

_FIRST_PAUSE_S = 0.001
_LONGEST_PAUSE_S = 0.05
# The bounded wait's clock and pause, module names so a test can drive the wait without waiting.
_clock = time.monotonic
_pause = time.sleep

# What a lock call gives on a file system without the lock. ENOTSUP and EOPNOTSUPP are one value on Linux and
# two on macOS.
_UNSUPPORTED = frozenset({errno.ENOLCK, errno.EOPNOTSUPP, errno.ENOTSUP})
_SUBJECT = "project storage fence"
_PATH_SUBJECT = "project storage path"  # the subject of `storage.paths`' own `storage.path_refused`
_BUSY_ACTION = "Run the step again once the benchhand step that holds the fence has finished."
_UNSUPPORTED_ACTION = "Keep the project on a local file system that supports flock."

# O_NONBLOCK: an open never waits on a FIFO swapped in after the entry was classified; the handle is checked.
_OPEN = os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
_READ_OPEN = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC


class FenceName(StrEnum):
    """The fences, each by the `ProjectLayout` member that names its folder or file (FR-069, FR-070)."""

    objects_fence = "objects_fence"
    staged_build_fence = "staged_build_fence"
    sealed_versions_fence = "sealed_versions_fence"
    flow = "flow"
    flow_lock = "flow_lock"


# Each fence's root of FR-063, which `hold` walks to, and the layout member that names the root's folder.
_ROOTS: dict[FenceName, tuple[RootName, str]] = {
    FenceName.objects_fence: (RootName.objects, "objects"),
    FenceName.staged_build_fence: (RootName.staging, "staging"),
    FenceName.sealed_versions_fence: (RootName.sealed, "sealed_root"),
    FenceName.flow: (RootName.flow, "flow"),
    FenceName.flow_lock: (RootName.flow, "flow"),
}
_FILE_FENCES = frozenset({FenceName.flow_lock})


@dataclass(frozen=True)
class FenceRefusal:
    """A fence not taken: `storage.fence_busy` or `storage.fence_unsupported`, naming the fence. Returned by
    `hold`, never raised; the step doesn't run."""

    finding: Finding
    fence: FenceName
    errno: int | None = None  # the lock call's errno, for `storage.fence_unsupported`


class FenceError(OSError):
    """A fence of spec 001's flow lock not taken: an `OSError`, as its callers expect, carrying the refusal."""

    def __init__(self, refusal: FenceRefusal) -> None:
        super().__init__(refusal.errno or errno.EAGAIN, refusal.finding.message)
        self.refusal = refusal


class FenceNotRegularError(OSError):
    """The fence's name holds a link or something other than a regular file."""


def _refusal(code: str, fence: FenceName, error: int | None = None) -> FenceRefusal:
    if code == FENCE_BUSY:
        message = f"The fence {fence.value} stayed held past its bounded wait, so the step didn't run."
        action = _BUSY_ACTION
    else:
        name = errno.errorcode.get(error or 0, "unknown")
        message = f"The file system doesn't support the fence {fence.value}'s lock, so the step didn't run ({name})."
        action = _UNSUPPORTED_ACTION
    finding = Finding.model_validate(
        {"code": code, "severity": Severity.error, "subject": _SUBJECT, "message": message, "action": action}
    )
    return FenceRefusal(finding, fence, error)


def _path_refused(fence: FenceName, parts: tuple[str, ...], denied: int | None = None) -> PathRefusal:
    """`storage.path_refused` for the fence's own entry: one that isn't a regular file where a file fence lies, or,
    with `denied`, one this user can't open, or a folder on its path. Its message is fixed, names the fence and at
    most the errno's name."""
    if denied is None:
        message = f"The fence {fence.value}'s entry is not a regular file, so it wasn't used."
    else:
        name = errno.errorcode.get(denied, "unknown")
        message = (
            f"The fence {fence.value}'s entry, or a folder on its path, can't be opened, so it wasn't used ({name})."
        )
    finding = Finding.model_validate(
        {"code": PATH_REFUSED, "severity": Severity.error, "subject": _PATH_SUBJECT, "message": message}
    )
    return PathRefusal(finding, parts)


# --- the lock and its bounded wait -------------------------------------------------------------------------


def _try_lock(fd: int, operation: int) -> bool:
    """One non-blocking request for `operation`: True when taken, False while another open holds it."""
    try:
        fcntl.flock(fd, operation | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    return True


def _granted(fd: int, deadline: float) -> bool:
    """After a try that took the lock: True while the deadline hasn't passed. Once it has, the lock is released on
    `fd` at once, so a request descheduled during its try, or before this check, never holds the fence past its
    bound and the step doesn't run."""
    if _clock() < deadline:
        return True
    fcntl.flock(fd, fcntl.LOCK_UN)
    return False


def _wait_lock(fd: int, operation: int, fence: FenceName) -> bool | FenceRefusal:
    """Take `operation` on `fd` within `FENCE_WAIT_MS`, or give `storage.fence_busy`.

    The deadline governs the moment the fence is granted, not the moment of the try: the clock is read again
    after every try that takes the lock, the first one included, and a grant at or past the deadline is released
    and refused. The clock is also read after every pause, and a request that wakes at or past its deadline
    refuses without another try, however long the process slept."""
    deadline = _clock() + FENCE_WAIT_MS / 1000
    pause = _FIRST_PAUSE_S
    while True:
        if _try_lock(fd, operation):
            if _granted(fd, deadline):
                return True
            break
        left = deadline - _clock()
        if left <= 0:
            break
        _pause(min(pause, left))
        if _clock() >= deadline:
            break
        pause = min(pause * 2, _LONGEST_PAUSE_S)
    return _refusal(FENCE_BUSY, fence)


def _lock(fd: int, operation: int, fence: FenceName, *, wait: bool) -> bool | FenceRefusal:
    """Take `operation`, `LOCK_SH` or `LOCK_EX`, on `fd`: True when taken; False when `wait` is off and another
    open holds it; `storage.fence_busy` once `FENCE_WAIT_MS` has run out (`_wait_lock`); `storage.fence_unsupported`
    when the file system has no lock.

    A request without `wait` takes one try and keeps what it got: it has no bound, so no deadline to check its
    grant against. FR-069 asks of it only that it not wait (a collection that can't take its fence at once, and
    recovery's request): a holder that is descheduled after the try still holds the fence exclusively, and the
    step it guards is fenced however late it runs."""
    try:
        if not wait:
            return _try_lock(fd, operation)
        return _wait_lock(fd, operation, fence)
    except OSError as failure:
        if failure.errno in _UNSUPPORTED:
            return _refusal(FENCE_UNSUPPORTED, fence, failure.errno)
        raise


def _operation(exclusive: bool) -> int:
    return fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH


# --- the fences of FR-069, through the project anchor --------------------------------------------------------


class Held:
    """A fence taken: its handle stays locked until `release`, the end of a `with` block, or the process's exit.
    `folder` is the fenced folder, held with every folder from the anchor down, for the step to act through;
    None for a file fence."""

    def __init__(
        self, fence: FenceName, exclusive: bool, fd: int, folder: Folder | None, stack: contextlib.ExitStack
    ) -> None:
        self.fence = fence
        self.exclusive = exclusive
        self.fd = fd
        self.folder = folder
        self._stack = stack
        self._held = True

    def release(self) -> None:
        """Release the lock and close the handles; a second call does nothing."""
        if not self._held:
            return
        self._held = False
        with self._stack:
            fcntl.flock(self.fd, fcntl.LOCK_UN)

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self, kind: type[BaseException] | None, exc: BaseException | None, tb: TracebackType | None
    ) -> None:
        self.release()


def _place(
    layout: ProjectLayout, fence: FenceName, job_id: str | None
) -> tuple[RootName, str | None, tuple[str, ...]]:
    """The fence's root, its path below that root, None for the root itself, and its parts from the project
    anchor, from the layout's names."""
    if (fence is FenceName.staged_build_fence) != (job_id is not None):
        raise ValueError("a job id names the staged build's fence, and only it")
    root, base = _ROOTS[fence]
    named = layout.staged_build_fence(job_id) if job_id is not None else getattr(layout, fence.value)
    parts = named.relative_to(getattr(layout, base)).parts
    return root, "/".join(parts) or None, named.relative_to(layout.root).parts


def _open_fence_file(
    root: SafeRoot, fence: FenceName, name: str, parts: tuple[str, ...]
) -> int | PathRefusal:
    """The file fence's regular file `name`, classified before it is opened: the anchored no-follow lookup of the
    walk (`SafeRoot.stat`) refuses a link, a FIFO, a socket or a device, and a folder at any mode is refused here,
    so none of them is ever opened, replaced or removed. A regular file this user can't open, or one swapped for
    something unopenable between the lookup and the open, gives `storage.path_refused` naming the errno, never
    a raw `PermissionError`; one swapped for anything else is refused by the walk's open itself."""
    found = root.stat(name)
    if isinstance(found, PathRefusal):
        return found
    if not stat.S_ISREG(found.st_mode):
        return _path_refused(fence, parts)
    try:
        return root.open_file(name)
    except PermissionError as denied:
        return _path_refused(fence, parts, denied.errno)


def _open(
    root: SafeRoot, fence: FenceName, where: str | None, parts: tuple[str, ...]
) -> tuple[int, Folder | None] | PathRefusal:
    """The fence's handle, opened from `root` without following a link: its folder, or its regular file."""
    if fence in _FILE_FENCES:
        fd = _open_fence_file(root, fence, where or "", parts)
        return fd if isinstance(fd, PathRefusal) else (fd, None)
    folder = root.folder(where)
    return folder if isinstance(folder, PathRefusal) else (folder.fd, folder)


def _opened(
    anchor: ProjectAnchor, fence: FenceName, job_id: str | None, stack: contextlib.ExitStack
) -> tuple[int, Folder | None] | PathRefusal:
    """The fence's handle, walked to from `anchor`, with every handle it holds closed by `stack`. A folder on the
    fence's path, the fence's folder or its file this user can't open gives `storage.path_refused` naming the
    errno, never a raw `PermissionError`."""
    root_name, where, parts = _place(anchor.layout, fence, job_id)
    try:
        root = anchor.root(root_name)
        if isinstance(root, PathRefusal):
            return root
        stack.callback(root.close)
        opened = _open(root, fence, where, parts)
    except PermissionError as denied:
        return _path_refused(fence, parts, denied.errno)
    if isinstance(opened, PathRefusal):
        return opened
    fd, folder = opened
    if folder is None:
        stack.callback(os.close, fd)
    else:
        stack.callback(folder.close)
    return opened


def hold(
    anchor: ProjectAnchor,
    fence: FenceName,
    *,
    exclusive: bool,
    wait: bool = True,
    job_id: str | None = None,
) -> Held | FenceRefusal | PathRefusal | None:
    """Take the fence `fence` of `anchor`'s project, shared or `exclusive`; `job_id` names the staged build of
    `staged_build_fence`, and only of it.

    With `wait`, the request waits up to `FENCE_WAIT_MS`, then gives `storage.fence_busy`. Without it, the request
    takes one try and gives None at once while another open holds the fence. A file system without the lock gives
    `storage.fence_unsupported`. A link at any part of the fence's path gives the walk's `storage.path_refused`,
    and so does a flow lock entry that isn't a regular file, or a folder on the fence's path, its folder or its
    file that this user can't open.
    Nothing is created: an absent folder or file raises `FileNotFoundError`, like any walk of `storage.paths`.
    Only a `Held` holds the lock; with any other result, no handle stays open."""
    with contextlib.ExitStack() as stack:
        opened = _opened(anchor, fence, job_id, stack)
        if isinstance(opened, PathRefusal):
            return opened
        fd, folder = opened
        taken = _lock(fd, _operation(exclusive), fence, wait=wait)
        if taken is True:
            return Held(fence, exclusive, fd, folder, stack.pop_all())
        return taken or None


def make_flow_lock(anchor: ProjectAnchor) -> None | PathRefusal:
    """Create `.benchhand/flow/.lock`, the flow lock's regular file, mode `FENCE_MODE`, once (FR-070): an
    existing regular file is kept as it is, and nothing here or in `hold` removes it. The flow folder is made when
    absent. The file is created through the anchor's walk, exclusively, so a link at its name is never followed;
    an existing name is classified by the walk's anchored no-follow lookup before anything opens it, as `hold`
    does: a link, a folder at any mode or any other entry that isn't a regular file gives `storage.path_refused`
    and is neither opened, replaced nor removed, and a regular file this user can't open gives
    `storage.path_refused` naming the errno."""
    root = anchor.root(RootName.flow, create=True)
    if isinstance(root, PathRefusal):
        return root
    with root:
        name = anchor.layout.flow_lock.relative_to(anchor.layout.flow).as_posix()
        try:
            fd = root.create_file(name, FENCE_MODE)
        except FileExistsError:
            parts = anchor.layout.flow_lock.relative_to(anchor.layout.root).parts
            fd = _open_fence_file(root, FenceName.flow_lock, name, parts)
            if isinstance(fd, PathRefusal):
                return fd
            os.close(fd)
            return None
        if isinstance(fd, PathRefusal):
            return fd
        try:
            os.fchmod(fd, FENCE_MODE)
        finally:
            os.close(fd)
    return None


# --- spec 001's flow lock, on the handles its walk opened ----------------------------------------------------


def _wait_for(fd: int, operation: int, fence: FenceName) -> None:
    """Take `operation` on `fd` within the bounded wait, or raise its refusal as `FenceError`."""
    taken = _lock(fd, operation, fence, wait=True)
    if isinstance(taken, FenceRefusal):
        raise FenceError(taken)


@contextlib.contextmanager
def _locked(fd: int, operation: int, fence: FenceName) -> Iterator[None]:
    _wait_for(fd, operation, fence)
    try:
        yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)


def _regular_or_absent(folder_fd: int, name: str) -> bool:
    """Classify `name` in `folder_fd` before anything opens it, with a no-follow lookup: True for a regular file,
    False when it is absent, and `FenceNotRegularError` for a link, a folder at any mode, a FIFO, a socket or a
    device, none of which is opened. The open that follows checks its handle again, and doesn't wait on a FIFO
    swapped in meanwhile (``O_NONBLOCK``)."""
    try:
        found = os.stat(name, dir_fd=folder_fd, follow_symlinks=False)
    except FileNotFoundError:
        return False
    if not stat.S_ISREG(found.st_mode):
        raise FenceNotRegularError("the fence is not a regular file")
    return True


@contextlib.contextmanager
def file_fence(folder_fd: int, name: str, *, fence: FenceName = FenceName.flow_lock) -> Iterator[None]:
    """Hold an exclusive `flock` on the regular file `name` in the folder `folder_fd`, within the bounded wait.

    The file is created, mode `FENCE_MODE`, when it is missing, and opened without following a link. A link
    or a file that isn't regular gives `FenceNotRegularError`, before it is opened; a fence not taken,
    `FenceError`. The file is never removed."""
    _regular_or_absent(folder_fd, name)
    fd = os.open(name, _OPEN, FENCE_MODE, dir_fd=folder_fd)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise FenceNotRegularError("the fence is not a regular file")
        os.fchmod(fd, FENCE_MODE)
        with _locked(fd, fcntl.LOCK_EX, fence):
            yield
    finally:
        os.close(fd)


@contextlib.contextmanager
def shared_file_fence(folder_fd: int, name: str, *, fence: FenceName = FenceName.flow_lock) -> Iterator[bool]:
    """Hold a shared `flock` on the regular file `name` in the folder `folder_fd`, within the bounded wait, and
    give True; give False, holding nothing, when the file is absent. A reader's fence: it opens the file read-only,
    creates nothing and changes no mode, so it needs no write access. A link or a file that isn't regular gives
    `FenceNotRegularError`, before it is opened; a fence not taken, `FenceError`."""
    try:
        present = _regular_or_absent(folder_fd, name)
        fd = os.open(name, _READ_OPEN, dir_fd=folder_fd) if present else None
    except FileNotFoundError:  # removed between the lookup and the open
        fd = None
    if fd is None:
        yield False
        return
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise FenceNotRegularError("the fence is not a regular file")
        with _locked(fd, fcntl.LOCK_SH, fence):
            yield True
    finally:
        os.close(fd)


@contextlib.contextmanager
def fd_fence(fd: int, *, fence: FenceName = FenceName.flow) -> Iterator[None]:
    """Hold an exclusive `flock` on the open handle `fd`, a file's or a folder's, within the bounded wait, or
    raise `FenceError`. The handle is the caller's and stays open."""
    with _locked(fd, fcntl.LOCK_EX, fence):
        yield


def pass_fence(fd: int, *, fence: FenceName = FenceName.flow) -> None:
    """Wait while another open of the file or folder `fd` holds it under `fd_fence`, then hold nothing: a shared
    `flock` taken and released at once. Readers that pass don't wait for each other, and a reader that has
    passed doesn't hold the fence while it reads. A writer that holds the fence past the bounded wait gives
    `FenceError`, `storage.fence_busy`. Known limit, accepted under the single-user threat model (spec 003,
    FR-063): a writer taking `fd_fence` still waits for the passes in flight, each two system calls long, and
    `flock` promises no order among waiters, so no count bounds that step."""
    _wait_for(fd, fcntl.LOCK_SH, fence)
    fcntl.flock(fd, fcntl.LOCK_UN)
