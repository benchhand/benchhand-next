# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The profile digest (spec 002, FR-009; ADR-0020, "The JCS digest"): the SHA-256 of an environment profile
manifest's RFC 8785 bytes. The generator and the host both take it from here, through spec 011's
``middleware.digest`` encoder, and the committed vector under ``tests/fixtures/cel/jcs-vector/`` fixes its output.

A manifest must stay inside the subset whose canonical bytes every adapter writes alike: plain JSON values only
(``dict``, ``list``, ``str``, ``int``, ``bool`` and ``None``, never a subclass), no float, no string or object key
that isn't ASCII, and no integer beyond ±(2^53 - 1). One outside it is refused with ``cel.profile.not_canonical``.
A manifest nested deeper than its bound is refused with ``cel.limit.exceeded`` (FR-048). Both refusals come from
one iterative scan, before the recursive encoder sees the manifest.

Input is plain JSON values as produced by ``json.loads``. Objects with hostile ``__eq__``, metaclasses or
overridden dunders beyond these type checks are outside the threat model (single-user, spec 003 FR-063)."""

from __future__ import annotations

from dataclasses import dataclass

from benchhand_contracts.validation import redacted_pointer
from pydantic import JsonValue

from benchhand_core.middleware.digest import canonical_json, canonical_sha256
from benchhand_core.record.finding import Finding, error

PROFILE_SCHEMA_ID = "https://benchhand.github.io/benchhand/contracts/cel/profile.schema.json"
NOT_CANONICAL = "cel.profile.not_canonical"
LIMIT_EXCEEDED = "cel.limit.exceeded"
MAX_PROFILE_INTEGER = 2**53 - 1
"""The largest magnitude of an integer in a manifest: I-JSON's safe range, which RFC 8785 (Appendix B, note 1)
recommends and ``middleware.digest`` enforces. 2^53 itself is refused, since a double can't tell it from
2^53 + 1."""
MAX_JSON_DEPTH = 64
"""The nesting bound on a manifest, registry entry ``cel.max_json_depth`` (FR-048). The manifest object is level
1, and each object or array inside it adds a level."""
# STUB(bhn-ektj): spec 009's limit registry gives the value.
MAX_JSON_DEPTH_CEILING = 256
"""The ceiling of ``cel.max_json_depth`` (FR-048): no setting may raise the bound past it."""
# STUB(bhn-ektj): spec 009's limit registry gives the value.

_PLAIN_TYPES = (dict, list, str, int, bool, type(None))
"""The exact types of a manifest value. A subclass could override ``isascii``, ``__abs__`` or ``__int__``, so the
scan and the encoder would read different values. Each is matched by identity, never by ``==``, which a
metaclass could override."""


def _is_plain(value: object) -> bool:
    return any(type(value) is plain for plain in _PLAIN_TYPES)


def _is_container(value: object) -> bool:
    return type(value) is dict or type(value) is list


class ProfileRefused(ValueError):
    """A manifest the digest refuses. ``finding`` is ``cel.profile.not_canonical``, which places the first value
    outside the FR-009 subset by a redacted JSON pointer, or ``cel.limit.exceeded``, which names only the depth
    bound. Neither quotes a value of the manifest."""

    def __init__(self, finding: Finding) -> None:
        super().__init__(finding.message)
        self.finding = finding.model_copy(deep=True)


def profile_canonical_json(manifest: JsonValue, path: str, max_json_depth: int = MAX_JSON_DEPTH) -> bytes:
    """The RFC 8785 bytes of the environment profile manifest ``manifest``, with no trailing newline. ``path``
    is the manifest's file, which a refusal names. Raises ``ProfileRefused`` for a manifest outside the FR-009
    subset or nested deeper than ``max_json_depth``, and ``ValueError`` for a bound outside 1 to
    ``MAX_JSON_DEPTH_CEILING``."""
    _refuse(manifest, path, max_json_depth)
    return canonical_json(manifest)


def profile_digest(manifest: JsonValue, path: str, max_json_depth: int = MAX_JSON_DEPTH) -> str:
    """The profile digest of ``manifest``: the SHA-256 of its RFC 8785 bytes, as 64 lowercase hex digits.
    Raises as ``profile_canonical_json`` does."""
    _refuse(manifest, path, max_json_depth)
    return canonical_sha256(manifest)


@dataclass(frozen=True)
class _Member:
    """A value met on the scan: its path, whether it is an object member and under which key, and its nesting
    level, counted in containers. A key that isn't a string is ``*`` in ``parts``, so no raw key reaches
    ``redacted_pointer``, which would read an integer key as an array index and show it."""

    parts: tuple[str | int, ...]
    has_key: bool
    key: object
    value: object
    depth: int


@dataclass(frozen=True)
class _Outside:
    """The first value outside the subset: its redacted pointer and what it is, in fixed text."""

    pointer: str
    reason: str


_TOO_DEEP = _Outside("", "a nesting deeper than its bound")
"""The scan's result for a manifest past the depth bound, which ``_refuse`` reports as ``cel.limit.exceeded``."""


def _refuse(manifest: JsonValue, path: str, max_json_depth: int) -> None:
    if type(max_json_depth) is not int or not 1 <= max_json_depth <= MAX_JSON_DEPTH_CEILING:
        raise ValueError(f"max_json_depth must be an int from 1 to {MAX_JSON_DEPTH_CEILING}")
    found = _first_refusal(manifest, max_json_depth)
    if found is None:
        return
    if found is _TOO_DEEP:
        message = (
            f"The profile manifest is nested deeper than {max_json_depth} levels, the bound cel.max_json_depth "
            "(FR-048)."
        )
        raise ProfileRefused(error(LIMIT_EXCEEDED, path, message))
    message = (
        f"The profile manifest holds {found.reason}. Its canonical JSON (RFC 8785) may hold only plain JSON "
        "values, ASCII strings and integers no larger in magnitude than 2^53 - 1, so that every adapter writes "
        "the same bytes (FR-009)."
    )
    raise ProfileRefused(error(NOT_CANONICAL, path, message, pointer=found.pointer))


def _first_refusal(manifest: JsonValue, max_json_depth: int) -> _Outside | None:
    """The first refusal in document order: each member's key, then its value, then the members below it. The
    scan keeps its own stack and stops at the depth bound, so no depth can exhaust Python's stack."""
    stack = [_Member((), False, None, manifest, 0)]
    while stack:
        member = stack.pop()
        outside = _key_outside_subset(member) or _value_outside_subset(member)
        if outside is not None:
            return outside
        if _is_container(member.value):
            if member.depth + 1 > max_json_depth:
                return _TOO_DEEP
            stack.extend(reversed(_children(member)))
    return None


def _children(member: _Member) -> list[_Member]:
    depth = member.depth + 1
    value = member.value
    if type(value) is dict:
        return [
            _Member((*member.parts, _segment(key)), True, key, child, depth) for key, child in value.items()
        ]
    if type(value) is list:
        return [
            _Member((*member.parts, index), False, None, child, depth) for index, child in enumerate(value)
        ]
    return []


def _segment(key: object) -> str:
    return key if type(key) is str else "*"


def _key_outside_subset(member: _Member) -> _Outside | None:
    """An object key that isn't a plain ASCII string."""
    key = member.key
    if not member.has_key:
        return None
    if type(key) is not str:
        return _Outside(_pointer(member), "an object key that isn't a string")
    if not str.isascii(key):
        return _Outside(_pointer(member), "an object key that isn't ASCII")
    return None


def _value_outside_subset(member: _Member) -> _Outside | None:
    value = member.value
    if type(value) is float:
        return _Outside(_pointer(member), "a number that isn't an integer")
    if not _is_plain(value):
        return _Outside(_pointer(member), "a value that isn't a plain JSON value")
    if type(value) is int and not -MAX_PROFILE_INTEGER <= value <= MAX_PROFILE_INTEGER:
        return _Outside(_pointer(member), "an integer larger in magnitude than 2^53 - 1")
    if type(value) is str and not str.isascii(value):
        return _Outside(_pointer(member), "a string that isn't ASCII")
    return None


def _pointer(member: _Member) -> str:
    return redacted_pointer(PROFILE_SCHEMA_ID, member.parts)
