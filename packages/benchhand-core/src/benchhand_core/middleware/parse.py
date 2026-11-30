# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The one strict parser of a call's arguments (spec 011, FR-067, FR-069; research R4).

Dispatch parses the raw argument bytes an edge hands the chain once it has found the tool and checked the surface,
so a refusal here takes the chain's audited path like any other dispatch refusal. The parsed value is plain
``dict`` and ``list``, as ``json.loads`` builds it: the form the contract validator checks and strict JSON mode
accepts. A refusal's message names no argument value."""

from __future__ import annotations

import json
import math
import re
from typing import Any, NoReturn

from benchhand_core.middleware import findings as codes
from benchhand_core.middleware.step import JsonObject

MAX_ARGUMENTS_BYTES = 1024 * 1024
"""The byte bound on a call's arguments, registry entry ``chain.max_arguments_bytes`` (ceiling 16 MiB)."""
# STUB(bhn-ektj): spec 009's limit registry gives the value.
MAX_ARGUMENTS_DEPTH = 64
"""The depth bound on a call's arguments, registry entry ``chain.max_arguments_depth`` (ceiling 256). The
arguments object is level 1, and each object or array inside it adds a level."""
# STUB(bhn-ektj): spec 009's limit registry gives the value.

_SIGNIFICANT = re.compile(r'["\\\[\]{}]')
"""The characters the depth scan acts on; it skips every other character without a step of its own."""
_SURROGATE = re.compile("[\ud800-\udfff]")
"""A surrogate code point. The decoder joins an escaped pair into one code point, so any left is a lone one."""


class ArgumentsRefused(ValueError):
    """Arguments the parser refuses: ``code`` is ``chain.validation.arguments_too_large`` or
    ``chain.validation.argument_not_json``, and ``message`` names no argument value."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def parse_arguments(raw: bytes) -> JsonObject:
    """The JSON object in the UTF-8 bytes ``raw``. It is refused when it passes the byte or depth bound, repeats
    a key, holds ``NaN``, an infinity, a number that overflows to one, an integer longer than Python's digit
    limit or a lone surrogate, or isn't one JSON object."""
    if len(raw) > MAX_ARGUMENTS_BYTES:
        _too_large(f"The arguments are {len(raw)} bytes, over the bound of {MAX_ARGUMENTS_BYTES} bytes.")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        _not_json("The arguments are not valid UTF-8.")
    if _depth_over_bound(text):
        _too_large(f"The arguments are nested deeper than {MAX_ARGUMENTS_DEPTH} levels.")
    value = _decoded(text)
    if not isinstance(value, dict):
        _not_json("The arguments are not a JSON object.")
    if _holds_lone_surrogate(value):
        _not_json("The arguments hold a lone surrogate, which is not valid Unicode.")
    return value


def _depth_over_bound(text: str) -> bool:
    """Whether the brackets outside strings nest deeper than the bound, counted before parsing, so a deep value
    never reaches the recursive parser. One pass over the text: it tracks whether it is inside a string, which
    character an escape consumes, and the depth."""
    depth = 0
    in_string = False
    escaped = -1  # the index of the character the last backslash in a string escapes
    for match in _SIGNIFICANT.finditer(text):
        at, char = match.start(), match.group()
        if at == escaped:
            continue
        if in_string:
            if char == "\\":
                escaped = at + 1
            in_string = char != '"'
        elif char == '"':
            in_string = True
        elif char in "[{":
            depth += 1
            if depth > MAX_ARGUMENTS_DEPTH:
                return True
        elif char in "]}":
            depth -= 1
    return False


def _decoded(text: str) -> Any:
    try:
        return json.loads(
            text,
            object_pairs_hook=_unique_keys,
            parse_constant=_no_constant,
            parse_float=_finite_float,
            parse_int=_integer,
        )
    except ArgumentsRefused:
        raise
    except ValueError:
        _not_json("The arguments are not valid JSON.")


def _holds_lone_surrogate(value: Any) -> bool:
    """Whether a key or a string anywhere in ``value`` holds a lone surrogate, walked without recursion."""
    pending = [value]
    while pending:
        item = pending.pop()
        if isinstance(item, str):
            if _SURROGATE.search(item):
                return True
        elif isinstance(item, dict):
            pending.extend(item)
            pending.extend(item.values())
        elif isinstance(item, list):
            pending.extend(item)
    return False


def _unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    value = dict(pairs)
    if len(value) != len(pairs):
        _not_json("The arguments repeat a key in one object.")
    return value


def _no_constant(constant: str) -> NoReturn:
    _not_json(f"The arguments hold {constant}, which is not a JSON number.")


def _finite_float(text: str) -> float:
    value = float(text)
    if not math.isfinite(value):
        _not_json("The arguments hold a number too large to be finite.")
    return value


def _integer(text: str) -> int:
    try:
        return int(text)
    except ValueError:
        _not_json("The arguments hold an integer with more digits than the parser takes.")


def _too_large(message: str) -> NoReturn:
    raise ArgumentsRefused(codes.VALIDATION_ARGUMENTS_TOO_LARGE, message)


def _not_json(message: str) -> NoReturn:
    raise ArgumentsRefused(codes.VALIDATION_ARGUMENT_NOT_JSON, message)
