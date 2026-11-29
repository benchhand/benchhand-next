# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The digests of spec 011 (research R5, FR-049): the sha256 of a JSON value in RFC 8785 (JCS) canonical JSON,
the arguments digest, and the sha256 of a file read in chunks. Specs 002, 003 and 004 reuse these.

Every digest is 64 lowercase hex digits. A value outside the I-JSON domain of RFC 8785 (a ``NaN``, an integer
beyond ±2^53, a type JSON has no form for) raises ``rfc8785.CanonicalizationError``, a ``ValueError``; the
validation step has refused such a value before it digests anything."""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from pathlib import Path

import rfc8785
from pydantic import JsonValue


def canonical_json(value: JsonValue) -> bytes:
    """The RFC 8785 canonical JSON bytes of ``value``."""
    return rfc8785.dumps(value)


def canonical_sha256(value: JsonValue) -> str:
    """The sha256 of the RFC 8785 bytes of ``value``."""
    return hashlib.sha256(canonical_json(value)).hexdigest()


def arguments_digest(arguments: Mapping[str, JsonValue], idempotency_key_field: str | None) -> str:
    """The sha256 of the validated arguments in RFC 8785 canonical JSON, less the descriptor's idempotency key
    field, so that a retry under another key gives the same digest (FR-049). Only the top-level field is left
    out; a nested field of the same name stays. ``idempotency_key_field`` is None for a descriptor with none."""
    kept = {name: value for name, value in arguments.items() if name != idempotency_key_field}
    return canonical_sha256(kept)


def file_sha256(path: Path) -> str:
    """The sha256 of the file's bytes, read in chunks so that a large file is never held in memory."""
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()
