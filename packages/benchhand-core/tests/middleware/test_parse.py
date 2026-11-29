# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The strict parser of spec 011 (FR-067, FR-069; research R4): the byte and depth bounds, a repeated key, NaN and
the infinities are refused, and the value is plain ``dict`` and ``list``."""

from __future__ import annotations

import pytest
from benchhand_core.middleware import findings
from benchhand_core.middleware.parse import (
    MAX_ARGUMENTS_BYTES,
    MAX_ARGUMENTS_DEPTH,
    ArgumentsRefused,
    parse_arguments,
)

SEED = "seed-51c2"


def nested(levels: int) -> bytes:
    """An arguments object ``levels`` deep: the object itself, then arrays inside it."""
    return ('{"a":' + "[" * (levels - 1) + "]" * (levels - 1) + "}").encode()


def padded(size: int) -> bytes:
    """An arguments object of exactly ``size`` bytes."""
    frame = b'{"pad":""}'
    return frame[:-2] + b"x" * (size - len(frame)) + frame[-2:]


def refusal(raw: bytes) -> ArgumentsRefused:
    with pytest.raises(ArgumentsRefused) as refused:
        parse_arguments(raw)
    return refused.value


def test_the_value_is_plain_dict_and_list() -> None:
    value = parse_arguments(b'{"list": [1, {"inner": true}], "object": {"text": "x"}}')

    assert type(value) is dict
    assert type(value["list"]) is list
    assert type(value["list"][1]) is dict
    assert type(value["object"]) is dict
    assert value == {"list": [1, {"inner": True}], "object": {"text": "x"}}


def test_a_repeated_key_is_refused_as_not_json() -> None:
    refused = refusal(b'{"inner": {"a": 1, "a": 2}}')

    assert refused.code == findings.VALIDATION_ARGUMENT_NOT_JSON


@pytest.mark.parametrize("constant", ["NaN", "Infinity", "-Infinity"])
def test_nan_and_the_infinities_are_refused_as_not_json(constant: str) -> None:
    refused = refusal(f'{{"value": {constant}}}'.encode())

    assert refused.code == findings.VALIDATION_ARGUMENT_NOT_JSON


@pytest.mark.parametrize("raw", [b"[1, 2]", b'"text"', b"", b"{", b"\xff{}"])
def test_anything_but_one_json_object_is_refused_as_not_json(raw: bytes) -> None:
    assert refusal(raw).code == findings.VALIDATION_ARGUMENT_NOT_JSON


def test_the_byte_bound_admits_its_bound_and_refuses_one_byte_more() -> None:
    assert parse_arguments(padded(MAX_ARGUMENTS_BYTES))["pad"]

    assert refusal(padded(MAX_ARGUMENTS_BYTES + 1)).code == findings.VALIDATION_ARGUMENTS_TOO_LARGE


def test_the_depth_bound_admits_its_bound_and_refuses_one_level_more() -> None:
    assert parse_arguments(nested(MAX_ARGUMENTS_DEPTH))

    assert refusal(nested(MAX_ARGUMENTS_DEPTH + 1)).code == findings.VALIDATION_ARGUMENTS_TOO_LARGE


def test_brackets_inside_strings_count_no_depth() -> None:
    text = "[{" * MAX_ARGUMENTS_DEPTH + '\\"'

    assert parse_arguments(f'{{"text": "{text}"}}'.encode()) == {"text": text.replace('\\"', '"')}


def test_a_value_deeper_than_the_parser_can_recurse_is_refused_as_too_large() -> None:
    assert refusal(b'{"a":' + b"[" * 100_000 + b"]" * 100_000 + b"}").code == (
        findings.VALIDATION_ARGUMENTS_TOO_LARGE
    )


@pytest.mark.parametrize(
    "raw",
    [f'{{"{SEED}": 1, "{SEED}": 2}}'.encode(), f'{{"{SEED}": NaN}}'.encode(), f'["{SEED}"]'.encode()],
)
def test_a_refusal_names_no_argument_value(raw: bytes) -> None:
    refused = refusal(raw)

    assert SEED not in refused.message
    assert SEED not in str(refused)
