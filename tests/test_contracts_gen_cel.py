# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The contracts_gen CEL targets of spec 002. The ``canonical`` cases cover the profile digest (FR-009, FR-010;
ADR-0020, "The JCS digest"): the committed JCS vector, the refusals of a manifest outside the FR-009 subset and
the depth bound of FR-048, each through both entry points. The RFC 8785 samples themselves are the shared
encoder's cases, in ``packages/benchhand-core/tests/middleware/test_digest.py``."""

from __future__ import annotations

import copy
import json
import math
from collections.abc import Callable
from pathlib import Path

import pytest
from benchhand_core.cel.profile import (
    LIMIT_EXCEEDED,
    MAX_JSON_DEPTH,
    MAX_JSON_DEPTH_CEILING,
    MAX_PROFILE_INTEGER,
    NOT_CANONICAL,
    ProfileRefused,
    profile_canonical_json,
    profile_digest,
)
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

_ENCODERS = pytest.mark.parametrize(
    "encode", [profile_canonical_json, profile_digest], ids=["bytes", "digest"]
)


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


def _with(pointer: tuple[str | int, ...], value: object) -> dict[str, JsonValue]:
    manifest = copy.deepcopy(_MANIFEST)
    parent: JsonValue = manifest
    for part in pointer[:-1]:
        parent = parent[part]  # type: ignore[index]
    parent[pointer[-1]] = value  # type: ignore[index]
    return manifest


def _with_options(options: dict[object, object]) -> dict[str, JsonValue]:
    return _with(("options",), options)


class _HostileInt(int):
    """An int that reads as small to ``abs`` and as out of range to ``int``, and shows a marker when printed."""

    def __abs__(self) -> int:
        return 0

    def __int__(self) -> int:
        return 2**60

    def __repr__(self) -> str:
        return "hostile-marker"

    __str__ = __repr__


class _HostileStr(str):
    """A non-ASCII str that claims to be ASCII, and shows a marker when printed."""

    __slots__ = ()

    def isascii(self) -> bool:
        return True

    def __repr__(self) -> str:
        return "hostile-marker"

    __str__ = __repr__


class _EqualsStr(type):
    """A metaclass whose classes compare equal to ``str``, so an ``in`` test on a tuple of types would admit them."""

    def __eq__(cls, other: object) -> bool:
        return other is str or type.__eq__(cls, other)

    __hash__ = type.__hash__


class _ListPosingAsStr(list, metaclass=_EqualsStr):  # type: ignore[type-arg]
    """A list subclass whose class equals ``str``, and which the encoder still writes as a list."""


class _UnboundedDepth(int):
    """An int bound that passes every range comparison and is never exceeded by a depth."""

    def __ge__(self, other: object) -> bool:
        return True

    def __le__(self, other: object) -> bool:
        return True

    def __lt__(self, other: object) -> bool:
        return False

    __hash__ = int.__hash__


_REFUSED: dict[str, tuple[dict[str, JsonValue], str, str]] = {
    "float": (_with(("extensions", 0, "version"), 1.5), "/extensions/0/version", "1.5"),
    "integral_float": (_with(("extensions", 0, "version"), 1.0), "/extensions/0/version", "1.0"),
    "nan": (_with(("extensions", 0, "version"), math.nan), "/extensions/0/version", "nan"),
    "non_ascii_string": (_with(("container",), "na\u00efve"), "/container", "\\u00ef"),
    "lone_surrogate": (_with(("container",), "a\ud800"), "/container", "\\ud800"),
    "non_ascii_key": (_with_options({"\u00e9t\u00e9": False}), "/options/*", "\\u00e9"),
    "lone_surrogate_key": (_with_options({"k\udc00": False}), "/options/*", "\\udc00"),
    "integer_key": (_with_options({12345: False}), "/options/*", "12345"),
    "none_key": (_with_options({None: False}), "/options/*", "None"),
    "tuple_key": (_with_options({("k", 6789): False}), "/options/*", "6789"),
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
    "hostile_int": (_with(("extensions", 0, "version"), _HostileInt(7)), "/extensions/0/version", "hostile"),
    "hostile_int_out_of_range": (
        _with(("extensions", 0, "version"), _HostileInt(2**60)),
        "/extensions/0/version",
        str(2**60),
    ),
    "hostile_str": (_with(("container",), _HostileStr("secret-\u00ef")), "/container", "secret"),
    "hostile_str_key": (_with_options({_HostileStr("secret-\u00ef"): False}), "/options/*", "secret"),
    "object_key": (_with_options({object(): False}), "/options/*", "object at"),
    "list_posing_as_str": (
        _with(("container",), _ListPosingAsStr(["secret-\u00ef"])),
        "/container",
        "secret",
    ),
}


def _refusal(encode: Callable[..., object], manifest: object, **bound: int) -> ProfileRefused:
    with pytest.raises(ProfileRefused) as refused:
        encode(manifest, MANIFEST_PATH, **bound)
    return refused.value


@_ENCODERS
@pytest.mark.parametrize(("manifest", "pointer", "raw"), list(_REFUSED.values()), ids=list(_REFUSED))
def test_canonical_refuses_a_manifest_outside_the_subset(
    encode: Callable[..., object], manifest: dict[str, JsonValue], pointer: str, raw: str
) -> None:
    refused = _refusal(encode, manifest)

    finding = refused.finding
    assert (finding.code, finding.severity, finding.path, finding.pointer) == (
        NOT_CANONICAL,
        Severity.error,
        MANIFEST_PATH,
        pointer,
    )
    shown = finding.model_dump_json() + str(refused)
    assert shown.isascii(), "a finding never quotes the refused value"
    assert raw not in shown, "a finding never quotes the refused value"
    assert "hostile" not in shown


_NAMED = "cross_type_numeric_comparisons"
"""An options key the schema names, so a pointer shows it rather than ``*``."""


@pytest.mark.parametrize(
    ("options", "pointer", "about_a_key"),
    [
        ({_NAMED: "\u00e9", "\u00f1": False}, f"/options/{_NAMED}", False),
        ({"\u00f1": False, _NAMED: "\u00e9"}, "/options/*", True),
        ({"\u00f1": "\u00e9"}, "/options/*", True),
        ({_NAMED: False, 1: "\u00e9"}, "/options/*", True),
    ],
    ids=[
        "value_before_later_key",
        "key_before_later_value",
        "key_before_its_value",
        "key_after_plain_member",
    ],
)
def test_canonical_refusal_follows_document_order_through_keys(
    options: dict[object, object], pointer: str, about_a_key: bool
) -> None:
    finding = _refusal(profile_digest, _with_options(options)).finding

    assert finding.pointer == pointer
    assert ("object key" in finding.message) is about_a_key


def test_canonical_refusal_names_the_first_value_in_document_order() -> None:
    manifest = _with(("container",), "\u00e9")
    manifest["extensions"] = [{"name": "math", "version": 2**60}]

    assert _refusal(profile_digest, manifest).finding.pointer == "/container"


def test_canonical_accepts_the_integer_bounds_and_booleans() -> None:
    manifest = _with(("extensions", 0, "version"), MAX_PROFILE_INTEGER)
    manifest["bounds"] = [-MAX_PROFILE_INTEGER, True, False]

    assert b'"version":9007199254740991' in profile_canonical_json(manifest, MANIFEST_PATH)
    assert b'"bounds":[-9007199254740991,true,false]' in profile_canonical_json(manifest, MANIFEST_PATH)


def _nested_to_depth(depth: int) -> dict[str, JsonValue]:
    """The test manifest with a chain of lists under ``deep``, so that the whole manifest is ``depth`` levels deep:
    the manifest object is level 1. Built without recursion, so any depth can be made."""
    chain: JsonValue = 0
    for _ in range(depth - 1):
        chain = [chain]
    manifest = copy.deepcopy(_MANIFEST)
    manifest["deep"] = chain
    return manifest


@_ENCODERS
def test_canonical_accepts_a_manifest_at_the_depth_bound(encode: Callable[..., object]) -> None:
    assert MAX_JSON_DEPTH == 64
    encode(_nested_to_depth(MAX_JSON_DEPTH), MANIFEST_PATH)


@_ENCODERS
@pytest.mark.parametrize("depth", [MAX_JSON_DEPTH + 1, 100_000], ids=["one_past", "100k"])
def test_canonical_refuses_a_manifest_past_the_depth_bound(encode: Callable[..., object], depth: int) -> None:
    refused = _refusal(encode, _nested_to_depth(depth))

    finding = refused.finding
    assert (finding.code, finding.severity, finding.path, finding.pointer) == (
        LIMIT_EXCEEDED,
        Severity.error,
        MANIFEST_PATH,
        None,
    )
    assert "64" in finding.message
    assert "cel.max_json_depth" in finding.message


@_ENCODERS
def test_canonical_depth_bound_is_the_one_given(encode: Callable[..., object]) -> None:
    encode(_nested_to_depth(10), MANIFEST_PATH, max_json_depth=10)
    assert _refusal(encode, _nested_to_depth(11), max_json_depth=10).finding.code == LIMIT_EXCEEDED


@pytest.mark.parametrize(
    "bound",
    [0, MAX_JSON_DEPTH_CEILING + 1, True, 10.0, _UnboundedDepth(10)],
    ids=["zero", "past_ceiling", "bool", "float", "int_subclass"],
)
def test_canonical_refuses_a_depth_bound_outside_its_range(bound: object) -> None:
    assert MAX_JSON_DEPTH_CEILING == 256
    with pytest.raises(ValueError, match="^max_json_depth must be an int from 1 to 256$"):
        profile_digest(_nested_to_depth(MAX_JSON_DEPTH_CEILING + 1), MANIFEST_PATH, max_json_depth=bound)  # type: ignore[arg-type]
