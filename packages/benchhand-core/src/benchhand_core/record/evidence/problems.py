# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Fixed wording for a read that fails, for every finding and reason the evidence service builds (spec 008
findings rules; spec 003 FR-063; spec 009 FR-065).

An `OSError` is named by its errno name alone; a `ValueError` by the form the bytes do not have. The exception's
own text is never shown: an `OSError`'s names the file, which can be a host path, and a `UnicodeDecodeError`'s or
a `JSONDecodeError`'s quotes the bytes it met or where.
"""

from __future__ import annotations

from benchhand_core.config.oserror import errno_name


def refused(error: OSError) -> str:
    """The system's refusal, by its errno name: `the system refused it (EACCES)`."""
    return f"the system refused it ({errno_name(error)})"


def read_problem(what: str, error: OSError | ValueError, *, form: str = "UTF-8 JSON") -> str:
    """Why `what`, a record-relative name, does not read: the system refused it, by its errno name, or its bytes
    are not `form`."""
    if isinstance(error, OSError):
        return f"{what} cannot be read: {refused(error)}"
    return f"{what} is not {form}"
