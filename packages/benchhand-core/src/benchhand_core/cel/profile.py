# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The profile digest (spec 002, FR-009; ADR-0020, "The JCS digest"): the SHA-256 of an environment profile
manifest's RFC 8785 bytes. The generator and the host both take it from here, through spec 011's
``middleware.digest`` encoder, and the committed vector under ``tests/fixtures/cel/jcs-vector/`` fixes its output.

A manifest must stay inside the subset whose canonical bytes every adapter writes alike: no float, no string or
object key that isn't ASCII, and no integer beyond ±(2^53 - 1). One outside it is refused with
``cel.profile.not_canonical`` before any bytes are encoded."""

from __future__ import annotations

from benchhand_contracts.validation import redacted_pointer
from pydantic import JsonValue

from benchhand_core.middleware.digest import canonical_json, canonical_sha256
from benchhand_core.record.finding import Finding, error

PROFILE_SCHEMA_ID = "https://benchhand.github.io/benchhand/contracts/cel/profile.schema.json"
NOT_CANONICAL = "cel.profile.not_canonical"
MAX_PROFILE_INTEGER = 2**53 - 1
"""The largest magnitude of an integer in a manifest: I-JSON's safe range, which RFC 8785 (Appendix B, note 1)
recommends and ``middleware.digest`` enforces. 2^53 itself is refused, since a double can't tell it from
2^53 + 1."""


class ProfileNotCanonical(ValueError):
    """A manifest outside the FR-009 subset. ``finding`` is its ``cel.profile.not_canonical`` finding, which places
    the first such value by a redacted JSON pointer and never quotes it."""

    def __init__(self, finding: Finding) -> None:
        super().__init__(finding.message)
        self.finding = finding.model_copy(deep=True)


def profile_canonical_json(manifest: JsonValue, path: str) -> bytes:
    """The RFC 8785 bytes of the environment profile manifest ``manifest``, with no trailing newline. ``path``
    is the manifest's file, which a refusal names. Raises ``ProfileNotCanonical`` for a manifest outside the
    FR-009 subset."""
    _refuse_outside_subset(manifest, path)
    return canonical_json(manifest)


def profile_digest(manifest: JsonValue, path: str) -> str:
    """The profile digest of ``manifest``: the SHA-256 of its RFC 8785 bytes, as 64 lowercase hex digits.
    Raises ``ProfileNotCanonical`` as ``profile_canonical_json`` does."""
    _refuse_outside_subset(manifest, path)
    return canonical_sha256(manifest)


def _refuse_outside_subset(manifest: JsonValue, path: str) -> None:
    found = _first_outside_subset(manifest)
    if found is None:
        return
    parts, reason = found
    message = (
        f"The profile manifest holds {reason}. Its canonical JSON (RFC 8785) may hold only ASCII strings and "
        "integers no larger in magnitude than 2^53 - 1, so that every adapter writes the same bytes (FR-009)."
    )
    raise ProfileNotCanonical(
        error(NOT_CANONICAL, path, message, pointer=redacted_pointer(PROFILE_SCHEMA_ID, parts))
    )


def _first_outside_subset(manifest: JsonValue) -> tuple[tuple[str | int, ...], str] | None:
    """The path to the first value, in document order, outside the FR-009 subset, and what it is. A value under
    an object key that isn't ASCII counts as one. The walk keeps its own stack, so depth can't exhaust Python's."""
    stack: list[tuple[tuple[str | int, ...], JsonValue]] = [((), manifest)]
    while stack:
        parts, value = stack.pop()
        reason = _outside_subset(value)
        if reason is not None:
            return parts, reason
        if isinstance(value, dict):
            for key in value:
                if not key.isascii():
                    return (*parts, key), "an object key that isn't ASCII"
            stack.extend(((*parts, key), child) for key, child in reversed(value.items()))
        elif isinstance(value, list):
            stack.extend(((*parts, index), child) for index, child in reversed(list(enumerate(value))))
    return None


def _outside_subset(value: JsonValue) -> str | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, float):
        return "a number that isn't an integer"
    if isinstance(value, int) and abs(value) > MAX_PROFILE_INTEGER:
        return "an integer larger in magnitude than 2^53 - 1"
    if isinstance(value, str) and not value.isascii():
        return "a string that isn't ASCII"
    return None
