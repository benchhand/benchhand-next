# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""How a finding names an OS error: by its errno name alone, never the OS's message, which can quote a host path
(spec 009, FR-065)."""

from __future__ import annotations

import errno


def errno_name(error: OSError) -> str:
    """The errno's symbolic name, such as ``ENOENT``, or the exception's type name when it has no known errno."""
    if error.errno is None:
        return type(error).__name__
    return errno.errorcode.get(error.errno, type(error).__name__)
