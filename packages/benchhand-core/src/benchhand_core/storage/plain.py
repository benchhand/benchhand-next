# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The one reader of the plain files the tracking check reads itself (spec 003, FR-063, FR-071; bhn-gqey.2;
CWE-400, CWE-693).

Git keeps some of its state in plain files: `packed-refs`, `shallow`, the promisor marker
`objects/info/promisor`, the index (`storage.index`), and the `.gitattributes` files a view copies from the disk.
When the check reads one of them itself, or one of the managed files below `.benchhand/`, it reads it here and
nowhere else (a test scans the gate's modules for any other read). `read_plain`
opens the file with `O_RDONLY | O_NONBLOCK | O_NOFOLLOW | O_CLOEXEC`, relative to a folder the caller holds open
when it has one, so a FIFO with no writer can't stall the open and a link is never followed. `fstat` must then
show a regular file, and at most the caller's limit is read, one byte more refuses. An absent file is `None`.
Every other outcome is `PlainRefused`, whose `reason` is fixed text: the `errno` name of a failed open, `fstat` or
read (`ELOOP` for a link), or one of `NOT_REGULAR` and `TOO_LARGE`. No path and no byte of the file reaches it.
`read_head` reads a managed file the caller opened through `storage.paths`, which refuses a link or anything but a
regular file on the way down: at most one byte past the caller's limit, so a longer file reads as different.

The bound (ADR-0024; spec 003's limits table, research R18). STUB(bhn-mol-9jv.9): spec 009's registry has no
entry for it yet; that task swaps the constant for its registry entry, as for `storage.git`'s bounds.

| Bound | Constant | Default | Ceiling |
|---|---|---|---|
| bytes of one of git's plain files the check reads | `PLAIN_FILE_LIMIT` | 16 MiB | 256 MiB |

A `.gitattributes` file is read up to `storage.git.GIT_OUTPUT_LIMIT`, the bound of the same file read from the
index, so a view holds it whole from either source.
"""

from __future__ import annotations

import errno
import os
import stat
from pathlib import Path

__all__ = ["NOT_REGULAR", "PLAIN_FILE_LIMIT", "TOO_LARGE", "PlainRefused", "read_head", "read_plain"]

# STUB(bhn-mol-9jv.9): the bytes of one of git's plain files (`packed-refs`, `shallow`, a promisor marker) the
# check reads; default 16 MiB, ceiling 256 MiB. Spec 009's registry has no entry for it yet (ADR-0024).
PLAIN_FILE_LIMIT = 16 * 1024 * 1024

NOT_REGULAR = "not a regular file"
TOO_LARGE = "larger than the check reads"

_FLAGS = os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_CLOEXEC
_CHUNK = 65536


class PlainRefused(Exception):
    """A plain file the check can't read as one; `reason` is fixed text, an `errno` name or `NOT_REGULAR` or
    `TOO_LARGE`."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def _errno(error: OSError) -> PlainRefused:
    return PlainRefused(errno.errorcode.get(error.errno or 0, "EIO"))


def _bounded(fd: int, limit: int) -> bytes:
    """The bytes of the regular file open at `fd`, at most `limit`; more is `TOO_LARGE`."""
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        raise PlainRefused(NOT_REGULAR)
    chunks: list[bytes] = []
    size = 0
    while chunk := os.read(fd, min(_CHUNK, limit + 1 - size)):
        chunks.append(chunk)
        size += len(chunk)
        if size > limit:
            raise PlainRefused(TOO_LARGE)
    return b"".join(chunks)


def read_head(fd: int, limit: int) -> bytes:
    """At most `limit + 1` bytes of the regular file open at `fd`, from where it stands: enough to tell a file of
    up to `limit` bytes from a longer one, which the caller then takes for different (bhn-gqey.4, invariant 5).
    The caller opened it without following a link (`storage.paths`); an error reading it is `PlainRefused`."""
    chunks: list[bytes] = []
    size = 0
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise PlainRefused(NOT_REGULAR)
        while size <= limit and (chunk := os.read(fd, min(_CHUNK, limit + 1 - size))):
            chunks.append(chunk)
            size += len(chunk)
    except OSError as error:
        raise _errno(error) from None
    return b"".join(chunks)


def read_plain(path: str | Path, *, dir_fd: int | None = None, limit: int | None = None) -> bytes | None:
    """The bytes of the regular file at `path` (relative to the folder open at `dir_fd`, when given), at most
    `limit` (`PLAIN_FILE_LIMIT` when None); None when nothing is there. Anything else is `PlainRefused`."""
    cap = PLAIN_FILE_LIMIT if limit is None else limit
    try:
        fd = os.open(path, _FLAGS, dir_fd=dir_fd)
    except FileNotFoundError:
        return None
    except OSError as error:
        raise _errno(error) from None
    try:
        return _bounded(fd, cap)
    except OSError as error:
        raise _errno(error) from None
    finally:
        os.close(fd)
