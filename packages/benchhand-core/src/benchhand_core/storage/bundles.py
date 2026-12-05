# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Bundles: the no-replace rename every publish rests on (spec 003, FR-008, research R2).

STUB(bhn-q6ve): this module holds only `rename_noreplace`, which spec 001's flow write boundary needs before
the bundle assembly, publish and verification land here. That bead extends this function; it doesn't replace
it.

A plain `rename` replaces an existing file, and an empty folder, so it can't give one winner. The no-replace
rename is `renameat2(RENAME_NOREPLACE)` on Linux and `renameatx_np(RENAME_EXCL)` on macOS, called through
`ctypes` relative to folder handles. Where neither call exists, or the file system doesn't support it, the
rename is refused with `storage.publish_unsupported`, and nothing falls back to a plain rename.
"""

from __future__ import annotations

import ctypes
import errno
import functools
import os
import sys
from collections.abc import Callable
from typing import Any

from benchhand_core.storage import ancestry

PUBLISH_UNSUPPORTED = "storage.publish_unsupported"

_RENAME_NOREPLACE = 1  # linux/fs.h
_RENAME_EXCL = 0x00000004  # macOS sys/stdio.h
# what a call that exists gives when the file system can't honour its flag
_UNSUPPORTED_ERRNOS = frozenset({errno.ENOSYS, errno.EINVAL, errno.ENOTSUP, errno.EOPNOTSUPP})

_Rename = Callable[[int, bytes, int, bytes], int]


class PublishUnsupportedError(OSError):
    """This system or file system has no no-replace rename; the publish is refused, never done plainly."""

    code = PUBLISH_UNSUPPORTED


def _bind(function: Any, flag: int) -> _Rename:
    def rename(src_dir_fd: int, src: bytes, dst_dir_fd: int, dst: bytes) -> int:
        return function(src_dir_fd, src, dst_dir_fd, dst, flag)

    return rename


@functools.cache
def _load() -> _Rename | None:
    """The platform's no-replace rename, or None where libc has neither call."""
    libc = ctypes.CDLL(None, use_errno=True)
    name, flag = (
        ("renameatx_np", _RENAME_EXCL) if sys.platform == "darwin" else ("renameat2", _RENAME_NOREPLACE)
    )
    function = getattr(libc, name, None)
    if function is None:
        return None
    function.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    function.restype = ctypes.c_int
    return _bind(function, flag)


def rename_noreplace(source: ancestry.Held, src: str, target: ancestry.Held, dst: str) -> None:
    """Rename `src` in the last folder of `source` to `dst` in the last folder of `target`, never over an existing
    `dst`, under `ancestry.mutating` with both chains: below a folder another local user could change it raises
    `ancestry.Breach` and nothing moves.

    An existing `dst`, a file or a folder, empty or not, gives `FileExistsError` and is left as it was. Any
    other failure gives `OSError` with its errno and no file name. A system without the call, or a file system
    that refuses its flag, gives `PublishUnsupportedError`."""
    rename = _load()
    if rename is None:
        raise PublishUnsupportedError(errno.ENOSYS, "no no-replace rename on this system")
    with ancestry.mutating(source, target):
        if rename(source.fd, os.fsencode(src), target.fd, os.fsencode(dst)) == 0:
            return
        failure = ctypes.get_errno()
    if failure == errno.EEXIST:
        raise FileExistsError(failure, os.strerror(failure))
    if failure in _UNSUPPORTED_ERRNOS:
        raise PublishUnsupportedError(failure, "the file system has no no-replace rename")
    raise OSError(failure, os.strerror(failure))
