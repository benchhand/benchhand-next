# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""A file's identity as an ``fstat`` of an open descriptor gives it, without reading a byte of it (spec 009,
FR-058; spec 011, FR-065).

The configuration loader keeps it with the bytes it read, and ``ToolReport.pre_read_unchanged`` compares it with
the descriptor its one contained open gives, so a file that is still the one read need not be read again. A file
renamed over the old one has a new inode, and an ordinary save changes the size or a timestamp. A rewrite that
keeps the inode and the size within one tick of the filesystem's timestamps goes unseen. The lead accepted that
limit under the single-user threat model (bhn-mol-fvtx.6, ruling of 2026-12-03)."""

from __future__ import annotations

import os

FileIdentity = tuple[int, int, int, int, int]
"""A file's device, inode, size, and modification and change times in nanoseconds."""


def file_identity(status: os.stat_result) -> FileIdentity:
    """The identity ``status``, an ``fstat`` of an open descriptor, gives its file."""
    return (status.st_dev, status.st_ino, status.st_size, status.st_mtime_ns, status.st_ctime_ns)
