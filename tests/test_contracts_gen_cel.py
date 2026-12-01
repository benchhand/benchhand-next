# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The contracts_gen CEL targets of spec 002. The ``canonical`` cases cover the profile digest (FR-009, FR-010;
ADR-0020, "The JCS digest"): the committed JCS vector, the refusals of a manifest outside the FR-009 subset, and the
RFC 8785 samples run through the shared encoder the digest is built on."""

from __future__ import annotations

import copy
import json
import math
import struct
from collections.abc import Callable
from pathlib import Path

import pytest
import rfc8785
from benchhand_core.cel.profile import (
    MAX_PROFILE_INTEGER,
    NOT_CANONICAL,
    ProfileNotCanonical,
    profile_canonical_json,
    profile_digest,
)
from benchhand_core.middleware.digest import canonical_json
from benchhand_core.record.finding import Severity
from pydantic import JsonValue

JCS_VECTOR = Path(__file__).parent / "fixtures" / "cel" / "jcs-vector"
MANIFEST_PATH = "benchhand_contracts/cel/flow.gate.profile.json"

_MANIFEST: dict[str, JsonValue] = {
    "manifest_version": 1,
    "name": "flow.gate",
    "container": "",
    "options": {"cross_type_numeric_comparisons": False, "homogeneous_aggregate_literals": False},
    "extensions": [{"name": "math", "version": 1}, {"name": "sets", "version": 0}],
}


def _vector_manifest() -> JsonValue:
    return json.loads((JCS_VECTOR / "manifest.json").read_bytes())


def test_canonical_vector_reproduced_by_the_host() -> None:
    canonical = (JCS_VECTOR / "canonical.json").read_bytes()
    digest = (JCS_VECTOR / "sha256.txt").read_text(encoding="ascii").strip()

    assert profile_canonical_json(_vector_manifest(), MANIFEST_PATH) == canonical
    assert profile_digest(_vector_manifest(), MANIFEST_PATH) == digest
    assert not canonical.endswith(b"\n"), "the canonical bytes end at the closing brace (FR-010)"


def test_canonical_vector_covers_both_integer_bounds() -> None:
    manifest = _vector_manifest()
    assert isinstance(manifest, dict)
    bounds = manifest["bounds"]
    assert isinstance(bounds, dict)
    assert {MAX_PROFILE_INTEGER, -MAX_PROFILE_INTEGER} <= set(bounds.values())


def _with(pointer: tuple[str | int, ...], value: JsonValue) -> dict[str, JsonValue]:
    manifest = copy.deepcopy(_MANIFEST)
    parent: JsonValue = manifest
    for part in pointer[:-1]:
        parent = parent[part]  # type: ignore[index]
    parent[pointer[-1]] = value  # type: ignore[index]
    return manifest


def _with_key(key: str) -> dict[str, JsonValue]:
    manifest = copy.deepcopy(_MANIFEST)
    options = manifest["options"]
    assert isinstance(options, dict)
    options[key] = False
    return manifest


_REFUSED: dict[str, tuple[dict[str, JsonValue], str, str]] = {
    "float": (_with(("extensions", 0, "version"), 1.5), "/extensions/0/version", "1.5"),
    "integral_float": (_with(("extensions", 0, "version"), 1.0), "/extensions/0/version", "1.0"),
    "nan": (_with(("extensions", 0, "version"), math.nan), "/extensions/0/version", "nan"),
    "non_ascii_string": (_with(("container",), "na\u00efve"), "/container", "\\u00ef"),
    "lone_surrogate": (_with(("container",), "a\ud800"), "/container", "\\ud800"),
    "non_ascii_key": (_with_key("\u00e9t\u00e9"), "/options/*", "\\u00e9"),
    "lone_surrogate_key": (_with_key("k\udc00"), "/options/*", "\\udc00"),
    "two_to_the_53": (_with(("extensions", 1, "version"), 2**53), "/extensions/1/version", str(2**53)),
    "minus_two_to_the_53": (
        _with(("extensions", 1, "version"), -(2**53)),
        "/extensions/1/version",
        str(2**53),
    ),
    "two_to_the_53_plus_one": (
        _with(("extensions", 1, "version"), 2**53 + 1),
        "/extensions/1/version",
        str(2**53 + 1),
    ),
    "minus_two_to_the_53_plus_one": (
        _with(("extensions", 1, "version"), -(2**53 + 1)),
        "/extensions/1/version",
        str(2**53 + 1),
    ),
}


@pytest.mark.parametrize("encode", [profile_canonical_json, profile_digest], ids=["bytes", "digest"])
@pytest.mark.parametrize(("manifest", "pointer", "raw"), list(_REFUSED.values()), ids=list(_REFUSED))
def test_canonical_refuses_a_manifest_outside_the_subset(
    encode: Callable[[JsonValue, str], object], manifest: dict[str, JsonValue], pointer: str, raw: str
) -> None:
    with pytest.raises(ProfileNotCanonical) as refused:
        encode(manifest, MANIFEST_PATH)

    finding = refused.value.finding
    assert (finding.code, finding.severity, finding.path, finding.pointer) == (
        NOT_CANONICAL,
        Severity.error,
        MANIFEST_PATH,
        pointer,
    )
    shown = finding.model_dump_json() + str(refused.value)
    assert shown.isascii(), "a finding never quotes the refused value"
    assert raw not in shown, "a finding never quotes the refused value"


def test_canonical_refusal_names_the_first_value_in_document_order() -> None:
    manifest = _with(("container",), "\u00e9")
    manifest["extensions"] = [{"name": "math", "version": 2**60}]

    with pytest.raises(ProfileNotCanonical) as refused:
        profile_digest(manifest, MANIFEST_PATH)

    assert refused.value.finding.pointer == "/container"


def test_canonical_accepts_the_integer_bounds_and_booleans() -> None:
    manifest = _with(("extensions", 0, "version"), MAX_PROFILE_INTEGER)
    manifest["bounds"] = [-MAX_PROFILE_INTEGER, True, False]

    assert b'"version":9007199254740991' in profile_canonical_json(manifest, MANIFEST_PATH)
    assert b'"bounds":[-9007199254740991,true,false]' in profile_canonical_json(manifest, MANIFEST_PATH)


# RFC 8785, Appendix B, Table 1: each IEEE 754 double, as hex, and its JSON form. The shared encoder the profile
# digest is built on must write each exactly.
_RFC8785_NUMBER_SAMPLES = {
    "0000000000000000": "0",
    "8000000000000000": "0",
    "0000000000000001": "5e-324",
    "8000000000000001": "-5e-324",
    "7fefffffffffffff": "1.7976931348623157e+308",
    "ffefffffffffffff": "-1.7976931348623157e+308",
    "4340000000000000": "9007199254740992",
    "c340000000000000": "-9007199254740992",
    "4430000000000000": "295147905179352830000",
    "44b52d02c7e14af5": "9.999999999999997e+22",
    "44b52d02c7e14af6": "1e+23",
    "44b52d02c7e14af7": "1.0000000000000001e+23",
    "444b1ae4d6e2ef4e": "999999999999999700000",
    "444b1ae4d6e2ef4f": "999999999999999900000",
    "444b1ae4d6e2ef50": "1e+21",
    "3eb0c6f7a0b5ed8c": "9.999999999999997e-7",
    "3eb0c6f7a0b5ed8d": "0.000001",
    "41b3de4355555553": "333333333.3333332",
    "41b3de4355555554": "333333333.33333325",
    "41b3de4355555555": "333333333.3333333",
    "41b3de4355555556": "333333333.3333334",
    "41b3de4355555557": "333333333.33333343",
    "becbf647612f3696": "-0.0000033333333333333333",
    "43143ff3c1cb0959": "1424953923781206.2",
}


def _double(ieee754: str) -> float:
    return struct.unpack(">d", bytes.fromhex(ieee754))[0]


@pytest.mark.parametrize(
    ("ieee754", "expected"), _RFC8785_NUMBER_SAMPLES.items(), ids=list(_RFC8785_NUMBER_SAMPLES)
)
def test_canonical_json_writes_each_rfc8785_number_sample(ieee754: str, expected: str) -> None:
    assert canonical_json(_double(ieee754)) == expected.encode("ascii")


@pytest.mark.parametrize("ieee754", ["7fffffffffffffff", "7ff0000000000000"], ids=["nan", "infinity"])
def test_canonical_json_refuses_the_rfc8785_out_of_range_samples(ieee754: str) -> None:
    with pytest.raises(rfc8785.CanonicalizationError):
        canonical_json(_double(ieee754))


def test_canonical_json_sorts_the_rfc8785_property_sample() -> None:
    # RFC 8785, section 3.2.3: property names sort by their UTF-16 code units.
    sample = json.loads(
        '{"\\u20ac": "Euro Sign", "\\r": "Carriage Return", "\\ufb33": "Hebrew Letter Dalet With Dagesh",'
        ' "1": "One", "\\ud83d\\ude00": "Emoji: Grinning Face", "\\u0080": "Control",'
        ' "\\u00f6": "Latin Small Letter O With Diaeresis"}'
    )

    assert list(json.loads(canonical_json(sample)).values()) == [
        "Carriage Return",
        "One",
        "Control",
        "Latin Small Letter O With Diaeresis",
        "Euro Sign",
        "Emoji: Grinning Face",
        "Hebrew Letter Dalet With Dagesh",
    ]


def test_canonical_json_writes_the_rfc8785_utf8_sample() -> None:
    # RFC 8785, section 3.2.2's input and section 3.2.4's bytes.
    sample = json.loads(
        '{"numbers": [333333333.33333329, 1E30, 4.50, 2e-3, 0.000000000000000000000000001],'
        ' "string": "\\u20ac$\\u000F\\u000aA\'\\u0042\\u0022\\u005c\\\\\\"\\/",'
        ' "literals": [null, true, false]}'
    )

    assert canonical_json(sample) == bytes.fromhex(
        "7b 22 6c 69 74 65 72 61 6c 73 22 3a 5b 6e 75 6c 6c 2c 74 72"
        "75 65 2c 66 61 6c 73 65 5d 2c 22 6e 75 6d 62 65 72 73 22 3a"
        "5b 33 33 33 33 33 33 33 33 33 2e 33 33 33 33 33 33 33 2c 31"
        "65 2b 33 30 2c 34 2e 35 2c 30 2e 30 30 32 2c 31 65 2d 32 37"
        "5d 2c 22 73 74 72 69 6e 67 22 3a 22 e2 82 ac 24 5c 75 30 30"
        "30 66 5c 6e 41 27 42 5c 22 5c 5c 5c 5c 5c 22 2f 22 7d"
    )
