# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The one strict parser of a call's arguments (spec 011, FR-067, FR-069; research R4).

The chain parses the raw argument bytes an edge hands it, as the first step of dispatch, so a refusal here takes
the chain's audited path like any other dispatch refusal. The parsed value is plain ``dict`` and ``list``, as
``json.loads`` builds it: the form the contract validator checks and strict JSON mode accepts. A refusal's message
names no argument value."""

from __future__ import annotations

import json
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

_STRING = re.compile(r'"(?:[^"\\]|\\.)*"', re.DOTALL)
_BRACKET = re.compile(r"[\[\]{}]")


class ArgumentsRefused(ValueError):
    """Arguments the parser refuses: ``code`` is ``chain.validation.arguments_too_large`` or
    ``chain.validation.argument_not_json``, and ``message`` names no argument value."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def parse_arguments(raw: bytes) -> JsonObject:
    """The JSON object in the UTF-8 bytes ``raw``, refused when it passes the byte or depth bound, repeats a key,
    holds ``NaN`` or an infinity, or isn't one JSON object."""
    if len(raw) > MAX_ARGUMENTS_BYTES:
        _too_large(f"The arguments are {len(raw)} bytes, over the bound of {MAX_ARGUMENTS_BYTES} bytes.")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        _not_json("The arguments are not valid UTF-8.")
    if _depth_over_bound(text):
        _too_large(f"The arguments are nested deeper than {MAX_ARGUMENTS_DEPTH} levels.")
    try:
        value = json.loads(text, object_pairs_hook=_unique_keys, parse_constant=_no_constant)
    except ArgumentsRefused:
        raise
    except ValueError:
        _not_json("The arguments are not valid JSON.")
    if not isinstance(value, dict):
        _not_json("The arguments are not a JSON object.")
    return value


def _depth_over_bound(text: str) -> bool:
    """Whether the brackets outside strings nest deeper than the bound, counted before parsing, so a deep value
    never reaches the recursive parser."""
    depth = 0
    for bracket in _BRACKET.finditer(_STRING.sub("", text)):
        depth += 1 if bracket.group() in "[{" else -1
        if depth > MAX_ARGUMENTS_DEPTH:
            return True
    return False


def _unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    value = dict(pairs)
    if len(value) != len(pairs):
        _not_json("The arguments repeat a key in one object.")
    return value


def _no_constant(constant: str) -> NoReturn:
    _not_json(f"The arguments hold {constant}, which is not a JSON number.")


def _too_large(message: str) -> NoReturn:
    raise ArgumentsRefused(codes.VALIDATION_ARGUMENTS_TOO_LARGE, message)


def _not_json(message: str) -> NoReturn:
    raise ArgumentsRefused(codes.VALIDATION_ARGUMENT_NOT_JSON, message)
