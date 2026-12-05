# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The allowance fingerprint over raw documents: strict pointers, bounds and the document-set guard.

docs/contract/versioning.md, Allowed changes; review round 3 of PR #206 and the lead's re-plan.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

import pytest
from contracts_gen import breaking_fingerprint as bf
from contracts_gen.breaking_fingerprint import Unfingerprintable, Work, fingerprint
from contracts_gen.sources import REPO_ROOT, SCHEMAS_OUT, load_contracts
from hypothesis import given, settings
from hypothesis import strategies as st

WIDGET = "record/widget.schema.json"
LIB = "common/lib.schema.json"
LIB_REF = "../common/lib.schema.json"
TEXT = {"type": "string"}
FAULTS = (
    bf.NOT_A_POINTER,
    bf.BAD_ESCAPE,
    bf.BAD_ENCODING,
    bf.BAD_INDEX,
    bf.PAST_THE_END,
    bf.NO_MEMBER,
    bf.NOT_A_CONTAINER,
    bf.NOT_PUBLISHED,
)
FIXED_TEXTS = frozenset(
    (bf.TOO_LARGE, bf.TOO_DEEP, bf.TOO_MANY_BYTES, bf.NO_JSON, bf.OTHER_DOCUMENTS)
    + tuple(origin + fault for origin in (bf.IN_POINTER, bf.IN_REF) for fault in FAULTS)
)
"""Every text an unfingerprintable change can give."""
PROPERTY = settings(max_examples=200, deadline=None, database=None)
"""CI-fast, and nothing written into the repository."""


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def _digest(**sides: Any) -> str:
    """The documented fingerprint, computed here independently of the code under test."""
    return hashlib.sha256(_canonical(sides).encode("utf-8")).hexdigest()


def _refusal(old: Any, new: Any, pointer: str = "/properties/name", contract: str = WIDGET) -> str:
    with pytest.raises(Unfingerprintable) as raised:
        fingerprint(old, new, contract, pointer)
    return str(raised.value)


def _widget(name: Any, **defs: Any) -> dict[str, Any]:
    return {"properties": {"name": name}, "$defs": defs}


# Item 1: the fingerprint resolves over the raw documents, never the check's projection.


def test_a_root_ref_resolves_the_whole_raw_document_defs_included() -> None:
    contracts = {WIDGET: _widget({"$ref": "#"}, Unused=TEXT)}

    printed = fingerprint(contracts, contracts, WIDGET, "/properties/name")

    cycle = {"$ref": {"$ref": "#", "$cycle": f"{WIDGET}#"}}
    whole = {"properties": {"name": cycle}, "$defs": {"Unused": TEXT}}
    resolved = {"$ref": {"$ref": "#", "$resolved": whole}}
    assert printed == _digest(before=resolved, after=resolved)


def test_a_defs_change_behind_a_same_document_root_ref_changes_the_fingerprint() -> None:
    old = {WIDGET: _widget({"$ref": "#"}, Unused=TEXT)}
    tightened = {WIDGET: _widget({"$ref": "#"}, Unused={**TEXT, "maxLength": 5})}

    assert fingerprint(old, tightened, WIDGET, "/properties/name") != fingerprint(
        old, old, WIDGET, "/properties/name"
    )


def _redirected_to_lib_root(label: Any) -> dict[str, Any]:
    """The reviewer's round-3 case: the ``$ref`` now names another, new contract's root, whose root
    doesn't use the ``$defs`` entry that gets tightened."""
    lib = {"x-version": "1.0.0", "type": "string", "$defs": {"Label": label}}
    return {WIDGET: _widget({"$ref": LIB_REF}, Name=TEXT), LIB: lib}


def test_a_ref_redirected_to_another_contracts_root_is_refused_by_the_document_set_guard() -> None:
    old = {WIDGET: _widget({"$ref": "#/$defs/Name"}, Name=TEXT)}

    assert _refusal(old, _redirected_to_lib_root(TEXT)) == bf.OTHER_DOCUMENTS


def test_with_the_guard_lifted_tightening_a_defs_entry_at_that_root_changes_the_fingerprint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(bf, "_require_same_documents", lambda *_: None)
    old = {WIDGET: _widget({"$ref": "#/$defs/Name"}, Name=TEXT)}

    loose = fingerprint(old, _redirected_to_lib_root(TEXT), WIDGET, "/properties/name")
    tight = fingerprint(old, _redirected_to_lib_root({**TEXT, "maxLength": 5}), WIDGET, "/properties/name")

    assert loose != tight


# Item 4: the document-set guard.


def test_a_ref_into_a_contract_both_sides_read_is_fingerprinted() -> None:
    lib = {"$defs": {"L": TEXT}}
    old = {WIDGET: _widget({"$ref": f"{LIB_REF}#/$defs/L"}), LIB: lib}
    new = {WIDGET: _widget({"$ref": f"{LIB_REF}#/$defs/L", "minLength": 1}), LIB: lib}

    assert re.fullmatch(r"[0-9a-f]{64}", fingerprint(old, new, WIDGET, "/properties/name"))


def test_a_ref_into_a_contract_only_one_side_reads_is_refused() -> None:
    lib = {"$defs": {"L": TEXT}}
    old = {WIDGET: _widget(TEXT), LIB: lib}
    new = {WIDGET: _widget({"$ref": f"{LIB_REF}#/$defs/L"}), LIB: lib}

    assert _refusal(old, new) == bf.OTHER_DOCUMENTS
    assert _refusal(new, old) == bf.OTHER_DOCUMENTS


# Item 2: strict RFC 6901 pointers and fragments, one case per class of fault.

DEFS = {"A": {"type": "string", "anyOf": [TEXT]}}


@pytest.mark.parametrize(
    ("ref", "fault"),
    [
        ("#/$defs/A~2", bf.BAD_ESCAPE),
        ("#/$defs/A~", bf.BAD_ESCAPE),
        ("#/$defs/%zz", bf.BAD_ENCODING),
        ("#/$defs/%ff", bf.BAD_ENCODING),
        ("#/$defs/%C3", bf.BAD_ENCODING),
        ("#anchor", bf.NOT_A_POINTER),
        ("#/$defs/A/anyOf/00", bf.BAD_INDEX),
        ("#/$defs/A/anyOf/-0", bf.BAD_INDEX),
        ("#/$defs/A/anyOf/+0", bf.BAD_INDEX),
        ("#/$defs/A/anyOf/%200", bf.BAD_INDEX),
        ("#/$defs/A/anyOf/\u0660", bf.BAD_INDEX),
        ("#/$defs/A/anyOf/1", bf.PAST_THE_END),
        ("#/$defs/A/anyOf/" + "9" * 5000, bf.PAST_THE_END),
        ("#/$defs/Missing", bf.NO_MEMBER),
        ("#/$defs/A/type/x", bf.NOT_A_CONTAINER),
        ("missing.schema.json#/$defs/A", bf.NOT_PUBLISHED),
    ],
    ids=[
        "escape-2",
        "escape-end",
        "percent-not-hex",
        "percent-not-utf8",
        "percent-truncated-utf8",
        "not-a-pointer",
        "index-leading-zero",
        "index-sign",
        "index-plus",
        "index-space",
        "index-non-ascii-digit",
        "index-past-end",
        "index-huge",
        "missing-member",
        "non-container",
        "not-published",
    ],
)
def test_a_malformed_or_dangling_ref_fragment_is_refused_with_fixed_text(ref: str, fault: str) -> None:
    new = {WIDGET: _widget({"$ref": ref}, **DEFS)}

    assert _refusal({}, new) == bf.IN_REF + fault


def test_a_well_formed_escape_percent_escape_and_index_resolve() -> None:
    defs = {"a/b~c": {"anyOf": [TEXT, {"type": "integer"}]}, "é": TEXT}
    contracts = {
        WIDGET: {"properties": {"x": {"$ref": "#/$defs/a~1b~0c/anyOf/1"}, "y": {"$ref": "#/%24defs/%C3%A9"}}}
        | {"$defs": defs}
    }

    for name, target in (("x", {"type": "integer"}), ("y", TEXT)):
        resolved = {"$ref": {"$ref": contracts[WIDGET]["properties"][name]["$ref"], "$resolved": target}}
        printed = fingerprint(contracts, contracts, WIDGET, f"/properties/{name}")
        assert printed == _digest(before=resolved, after=resolved)


@pytest.mark.parametrize(
    ("pointer", "fault"),
    [
        ("properties", bf.NOT_A_POINTER),
        ("/properties/~2", bf.BAD_ESCAPE),
        ("/anyOf/01", bf.BAD_INDEX),
        ("/anyOf/" + "9" * 5000 + "/type", bf.PAST_THE_END),
        ("/nothing/here", bf.NO_MEMBER),
        ("/type/x", bf.NOT_A_CONTAINER),
    ],
    ids=["not-a-pointer", "escape", "index", "index-huge-midway", "missing-midway", "non-container"],
)
def test_a_malformed_change_pointer_is_refused_with_fixed_text(pointer: str, fault: str) -> None:
    contracts = {WIDGET: {"type": "object", "anyOf": [TEXT]}}

    assert _refusal(contracts, contracts, pointer) == bf.IN_POINTER + fault


def test_only_the_last_step_of_the_change_pointer_may_name_nothing_and_only_on_one_side() -> None:
    old = {WIDGET: {"anyOf": [TEXT]}}
    new = {WIDGET: {"anyOf": [TEXT, TEXT]}}

    assert fingerprint(old, new, WIDGET, "/anyOf/1") == _digest(after=TEXT)
    assert _refusal(old, old, "/anyOf/1") == bf.IN_POINTER + bf.NO_MEMBER


# Item 3: the bounds, enforced on a work counter while the resolved form is built.


def _diamond(levels: int, payload: str) -> dict[str, Any]:
    """``D<k>`` refers to ``D<k-1>`` twice, so the resolved form of ``D<levels>`` holds ``2**levels``
    copies of the payload; it is never built here."""
    defs: dict[str, Any] = {"D0": {"description": payload}}
    for level in range(1, levels + 1):
        defs[f"D{level}"] = {"allOf": [{"$ref": f"#/$defs/D{level - 1}"}] * 2}
    return {WIDGET: _widget({"$ref": f"#/$defs/D{levels}"}, **defs)}


def test_the_byte_bound_stops_a_diamond_before_its_payload_exists(monkeypatch: pytest.MonkeyPatch) -> None:
    budget, payload = 20_000, "x" * 1024
    monkeypatch.setattr(bf, "MAX_RESOLVED_BYTES", budget)
    contracts = _diamond(25, payload)  # 2**25 KiB in full, and 4 levels a step stays inside the depth bound
    work: list[Work] = []

    with pytest.raises(Unfingerprintable) as raised:
        fingerprint({}, contracts, WIDGET, "/properties/name", work)

    assert str(raised.value) == bf.TOO_MANY_BYTES
    [after] = work[1:]
    assert budget < after.bytes <= budget + len(json.dumps(payload))  # stopped at the charge past it
    assert after.nodes < 500  # about twenty payloads were visited, of 2**25


def _bounded_change() -> tuple[dict[str, Any], str]:
    """A change whose resolved after side holds a resolved, a cyclic and a raw ``$ref``, and its text."""
    defs = {"A": {"items": {"$ref": "#/$defs/A"}, "x": {"$ref": 7}}}
    cycle = {"$ref": "#/$defs/A", "$cycle": f"{WIDGET}#/$defs/A"}
    after = {
        "$ref": {"$ref": "#/$defs/A", "$resolved": {"items": {"$ref": cycle}, "x": {"$ref": {"$raw": 7}}}}
    }
    return {WIDGET: _widget({"$ref": "#/$defs/A"}, **defs)}, _canonical(after)


@pytest.mark.parametrize(
    ("bound", "limit", "text"),
    [
        ("MAX_RESOLVED_BYTES", len(_bounded_change()[1]), bf.TOO_MANY_BYTES),
        ("MAX_RESOLVED_NODES", 8, bf.TOO_LARGE),
        ("MAX_RESOLVED_DEPTH", 6, bf.TOO_DEEP),
    ],
    ids=["bytes", "nodes", "depth"],
)
def test_each_bound_allows_its_limit_and_refuses_one_past_it(
    monkeypatch: pytest.MonkeyPatch, bound: str, limit: int, text: str
) -> None:
    """The byte count is the exact length of the side's canonical JSON."""
    contracts, after = _bounded_change()
    old = {WIDGET: _widget(TEXT)}
    monkeypatch.setattr(bf, bound, limit)
    work: list[Work] = []
    printed = fingerprint(old, contracts, WIDGET, "/properties/name", work)
    assert printed == _digest(before=TEXT, after=json.loads(after))
    assert work[1].bytes == len(after)

    monkeypatch.setattr(bf, bound, limit - 1)

    assert _refusal(old, contracts) == text


def test_the_bounds_have_their_documented_defaults() -> None:
    assert (bf.MAX_RESOLVED_NODES, bf.MAX_RESOLVED_DEPTH, bf.MAX_RESOLVED_BYTES) == (100_000, 128, 4_194_304)


LARGEST_NODES = (58_163, "flow/view.schema.json")
LARGEST_BYTES = (1_272_585, "flow/view.schema.json")
"""The largest whole-document resolved form among the published contracts, by nodes and by canonical
bytes, and the contract it is, recorded so the margin to each bound is visible; update them when the
contracts change."""


def test_the_largest_published_contract_is_recorded_and_inside_every_bound() -> None:
    contracts = {contract.rel_path: contract.schema for contract in load_contracts(REPO_ROOT / SCHEMAS_OUT)}
    nodes, size = (0, ""), (0, "")
    for rel_path in contracts:
        work: list[Work] = []
        fingerprint(contracts, contracts, rel_path, "", work)
        nodes, size = max(nodes, (work[1].nodes, rel_path)), max(size, (work[1].bytes, rel_path))

    assert (nodes, size) == (LARGEST_NODES, LARGEST_BYTES)
    assert nodes[0] < bf.MAX_RESOLVED_NODES
    assert size[0] * 3 < bf.MAX_RESOLVED_BYTES


# Property tests over small generated schemas and pointers.

KEYS = st.text(alphabet="ab~/%$\u00e9\U0001d4b3", max_size=3).filter(lambda key: key != "$ref")
SCALARS = (
    st.none()
    | st.booleans()
    | st.integers(min_value=-1000, max_value=1000)
    | st.floats(allow_nan=False, allow_infinity=False, width=32)
    | st.text(max_size=4)
)
VALUES = st.recursive(
    SCALARS,
    lambda inner: st.lists(inner, max_size=3) | st.dictionaries(KEYS, inner, max_size=3),
    max_leaves=10,
)
"""Small JSON values, at most a few levels deep and three wide, with no ``$ref``."""
OBJECTS = st.dictionaries(KEYS, VALUES, max_size=3)


def _reordered(value: Any) -> Any:
    """``value`` with every object's keys in reverse order."""
    if isinstance(value, dict):
        return {key: _reordered(value[key]) for key in reversed(list(value))}
    if isinstance(value, list):
        return [_reordered(item) for item in value]
    return value


@PROPERTY
@given(target=VALUES, schema=VALUES)
def test_the_fingerprint_is_stable_and_independent_of_key_order(target: Any, schema: Any) -> None:
    contracts = {WIDGET: {"properties": {"name": {"$ref": "#/$defs/T"}, "s": schema}, "$defs": {"T": target}}}
    work: list[Work] = []

    printed = fingerprint(contracts, contracts, WIDGET, "/properties/name", work)

    assert fingerprint(contracts, contracts, WIDGET, "/properties/name") == printed
    reordered = _reordered(contracts)
    assert fingerprint(reordered, reordered, WIDGET, "/properties/name") == printed
    resolved = {"$ref": {"$ref": "#/$defs/T", "$resolved": target}}
    assert printed == _digest(before=resolved, after=resolved)
    assert work[1].bytes == len(_canonical(resolved))
    plain = fingerprint(contracts, contracts, WIDGET, "/properties/s")
    assert plain == _digest(before=schema, after=schema)


ROUTES = {
    "local": ("#/$defs/T", False),
    "local-root": ("#", False),
    "other-root": (LIB_REF, True),
    "other-def": (f"{LIB_REF}#/$defs/T", True),
}
"""How the change reaches the edited ``$defs`` entry ``T``, and whether ``T`` lives in the lib."""


def _routed(route: str, target: Any) -> dict[str, Any]:
    ref, in_lib = ROUTES[route]
    if in_lib:
        return {WIDGET: _widget({"$ref": ref}), LIB: {"$defs": {"T": target, "U": TEXT}}}
    return {WIDGET: _widget({"$ref": ref}, T=target, U=TEXT)}


@st.composite
def _edited(draw: st.DrawFn) -> tuple[dict[str, Any], dict[str, Any]]:
    """A target object and the same object with one value changed, one key added or one key removed."""
    target = draw(OBJECTS)
    edit = draw(st.sampled_from(["change", "add", "remove"] if target else ["add"]))
    if edit == "add":
        key = draw(KEYS.filter(lambda key: key not in target))
        return target, {**target, key: draw(VALUES)}
    key = draw(st.sampled_from(sorted(target)))
    if edit == "remove":
        return target, {name: value for name, value in target.items() if name != key}
    value = draw(VALUES.filter(lambda value: _canonical(value) != _canonical(target[key])))
    return target, {**target, key: value}


@PROPERTY
@given(edited=_edited(), route=st.sampled_from(sorted(ROUTES)))
def test_any_edit_to_the_resolved_content_changes_the_fingerprint(
    edited: tuple[dict[str, Any], dict[str, Any]], route: str
) -> None:
    before, after = edited
    old = _routed(route, before)

    assert fingerprint(old, _routed(route, after), WIDGET, "/properties/name") != fingerprint(
        old, old, WIDGET, "/properties/name"
    )


@PROPERTY
@given(target=OBJECTS)
def test_redirecting_to_another_defs_entry_with_the_same_content_changes_the_fingerprint(target: Any) -> None:
    old = {WIDGET: _widget({"$ref": "#/$defs/T"}, T=target, U=target)}
    new = {WIDGET: _widget({"$ref": "#/$defs/U"}, T=target, U=target)}

    assert fingerprint(old, new, WIDGET, "/properties/name") != fingerprint(
        old, old, WIDGET, "/properties/name"
    )


def _pointers(value: Any, prefix: str = "") -> list[str]:
    """The JSON pointer of every value in ``value``, escaped."""
    found = [prefix]
    if isinstance(value, dict):
        for key, item in value.items():
            found += _pointers(item, f"{prefix}/{key.replace('~', '~0').replace('/', '~1')}")
    elif isinstance(value, list):
        for index, item in enumerate(value):
            found += _pointers(item, f"{prefix}/{index}")
    return found


POINTER_TEXT = st.text(alphabet="/~01a$%Cf9 -+\u00e9", max_size=10)


@PROPERTY
@given(document=OBJECTS, data=st.data())
def test_any_pointer_gives_a_digest_or_a_fixed_refusal_and_never_raises(document: Any, data: Any) -> None:
    pointer = data.draw(st.sampled_from(_pointers(document)) | POINTER_TEXT)
    contracts = {WIDGET: {**document, "$ref": "#" + pointer}}
    try:
        as_ref = fingerprint(contracts, contracts, WIDGET, "/$ref")
        assert re.fullmatch(r"[0-9a-f]{64}", as_ref)
    except Unfingerprintable as error:
        assert str(error) in FIXED_TEXTS
    try:
        at_pointer = fingerprint({WIDGET: document}, {WIDGET: document}, WIDGET, pointer)
        assert re.fullmatch(r"[0-9a-f]{64}", at_pointer)
    except Unfingerprintable as error:
        assert str(error) in FIXED_TEXTS
