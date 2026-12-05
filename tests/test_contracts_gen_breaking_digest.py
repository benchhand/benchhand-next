# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The transition digest: whole doc-sets on both sides, the byte bound, and fixed-text refusals.

docs/contract/versioning.md, Allowed changes; the lead's round-4 re-scope of PR #206.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any

import pytest
from contracts_gen import breaking_allow, breaking_digest
from contracts_gen.breaking_allow import AllowlistError, load_allowances
from contracts_gen.breaking_digest import (
    AT_BASE,
    IN_TREE,
    Inapplicable,
    ReadFault,
    Side,
    read_blob,
    transition_digest,
    tree_side,
)
from contracts_gen.sources import REPO_ROOT, SCHEMAS_OUT, load_contracts
from hypothesis import assume, given, settings
from hypothesis import strategies as st

WIDGET = "record/widget.schema.json"
LIB = "common/lib.schema.json"
TEXT = {"type": "string"}
SECRET = "Zq7SECRETzq7"
PROPERTY = settings(max_examples=200, deadline=None, database=None)
"""CI-fast, and nothing written into the repository."""
CANONICAL_GROWTH = 6
"""Canonical JSON is at most this many times the bytes it was read from (docs/contract/versioning.md)."""


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def _digest(before: dict[str, Any], after: dict[str, Any]) -> str:
    """The documented digest, computed here independently of the code under test."""
    return hashlib.sha256(_canonical({"before": before, "after": after}).encode("utf-8")).hexdigest()


def _side(documents: dict[str, Any], where: str = IN_TREE, raw: dict[str, bytes] | None = None) -> Side:
    """A side that reads ``documents`` as JSON (or ``raw`` bytes), and compared the same documents."""
    raw = raw or {}

    def read(path: str) -> bytes:
        if path in raw:
            return raw[path]
        if path not in documents:
            raise ReadFault(breaking_digest.NOT_FOUND)
        return json.dumps(documents[path]).encode()

    return Side(where, read, documents)


def _refusal(before: Side, after: Side, contract: str = WIDGET) -> str:
    with pytest.raises(Inapplicable) as raised:
        transition_digest(contract, before, after)
    return str(raised.value)


def test_the_digest_is_over_both_whole_doc_sets_by_path() -> None:
    """The doc-set is transitive, holds every ``$ref`` string (one inside ``const`` too), and leaves out a
    document nothing names."""
    widget = {"properties": {"a": {"$ref": f"../{LIB}#/$defs/A"}, "b": {"$ref": "#/$defs/B"}}, "$defs": {}}
    lib = {"$defs": {"A": {"$ref": "units.schema.json"}, "C": {"const": {"$ref": "data.schema.json"}}}}
    docs = {
        WIDGET: widget,
        LIB: lib,
        "common/units.schema.json": TEXT,
        "common/data.schema.json": {"enum": [1]},
        "record/unrelated.schema.json": TEXT,
    }
    expected = {path: doc for path, doc in docs.items() if path != "record/unrelated.schema.json"}

    old, new = _side(docs, AT_BASE), _side({**docs, WIDGET: {**widget, "required": ["a"]}})

    assert transition_digest(WIDGET, old, new) == _digest(
        expected, {**expected, WIDGET: new.compared[WIDGET]}
    )


@pytest.mark.parametrize(
    "ref",
    [
        "../../outside.schema.json",
        "https://example.invalid/lib.schema.json",
        "/record/lib.schema.json",
        "lib.json#/$defs/A",
        ".hidden.schema.json",
    ],
)
def test_a_ref_to_a_path_that_is_not_a_published_contract_path_is_inapplicable(ref: str) -> None:
    docs = {WIDGET: {"properties": {"a": {"$ref": ref}}}}

    assert _refusal(_side(docs, AT_BASE), _side(docs)) == (
        "the contract at the base: a $ref names a path that isn't a published contract path"
    )


def test_a_missing_doc_set_member_is_inapplicable_with_fixed_text() -> None:
    old = {WIDGET: {"$ref": f"../{LIB}"}, LIB: TEXT}
    new = {WIDGET: {"$ref": f"../{LIB}"}}

    assert _refusal(_side(old, AT_BASE), _side(new)) == (
        "a document in its doc-set in the working tree: doesn't exist"
    )


@pytest.mark.parametrize(
    ("raw", "reason"),
    [
        (f'{{"a": 1, "a": "{SECRET}"}}'.encode(), breaking_digest.REPEATED_KEY),
        (b'{"a": -0}', breaking_digest.NOT_EXACT),
        (b'{"a": 1e5}', breaking_digest.NOT_EXACT),
        (b'{"a": 1.50}', breaking_digest.NOT_EXACT),
        (b'{"a": 1e400}', breaking_digest.NOT_EXACT),
        (b'{"a": NaN}', breaking_digest.NOT_EXACT),
        (b'{"a": ' + b"7" * 5000 + b"}", breaking_digest.NOT_JSON),
        (b"[" * 100_000 + b"]" * 100_000, breaking_digest.NOT_JSON),
        (f'{{"a": "{SECRET}"'.encode(), breaking_digest.NOT_JSON),
        (b"\xff\xfe" + SECRET.encode(), breaking_digest.NOT_UTF8),
    ],
    ids=[
        "repeated-key",
        "negative-zero",
        "exponent",
        "trailing-zero",
        "infinite",
        "nan",
        "long-integer",
        "deep",
        "not-json",
        "not-utf8",
    ],
)
def test_a_document_without_one_json_reading_is_inapplicable_with_fixed_text(raw: bytes, reason: str) -> None:
    docs = {WIDGET: TEXT}

    text = _refusal(_side(docs, AT_BASE), _side(docs, raw={WIDGET: raw}))

    assert text == f"the contract in the working tree: {reason}"
    assert SECRET not in text


def test_a_document_that_differs_from_what_the_comparator_compared_is_inapplicable() -> None:
    docs = {WIDGET: TEXT}
    raced = Side(IN_TREE, lambda _path: json.dumps({"type": "integer"}).encode(), docs)

    assert _refusal(_side(docs, AT_BASE), raced) == (
        "the contract in the working tree: it differs from what the comparator compared"
    )


# The byte bound, charged on the raw bytes before any decoding.


def _tree(tmp_path: Path, documents: dict[str, bytes]) -> None:
    for path, content in documents.items():
        target = tmp_path / SCHEMAS_OUT / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)


class _Recording(io.RawIOBase):
    """A file that records the size of every read asked of it."""

    def __init__(self, handle: Any, sizes: list[int]) -> None:
        self.handle, self.sizes = handle, sizes

    def read(self, size: int = -1, /) -> bytes:
        self.sizes.append(size)
        return self.handle.read(size)

    def fileno(self) -> int:
        return self.handle.fileno()

    def close(self) -> None:
        self.handle.close()
        super().close()


def test_the_byte_bound_refuses_before_decoding(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A document of ten times the bound is asked for one byte past the bound, once, and refused."""
    bound = 64
    big = json.dumps({"description": "x" * (10 * bound)}).encode()
    _tree(tmp_path, {WIDGET: big})
    sizes: list[int] = []
    monkeypatch.setattr(breaking_digest, "MAX_FILE_BYTES", bound)
    monkeypatch.setattr(
        breaking_digest, "os", _Os(fdopen=lambda fd, mode: _Recording(os.fdopen(fd, mode), sizes))
    )

    text = _refusal(_side({WIDGET: json.loads(big)}, AT_BASE), tree_side(tmp_path, {WIDGET: json.loads(big)}))

    assert sizes == [bound + 1]
    assert text == "the contract in the working tree: over the 64-byte bound"


def test_a_document_at_the_byte_bound_is_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    content = json.dumps({"description": "x" * 40}).encode()
    _tree(tmp_path, {WIDGET: content})
    docs = {WIDGET: json.loads(content)}
    monkeypatch.setattr(breaking_digest, "MAX_FILE_BYTES", len(content))
    assert transition_digest(WIDGET, _side(docs, AT_BASE), tree_side(tmp_path, docs)) == _digest(docs, docs)

    monkeypatch.setattr(breaking_digest, "MAX_FILE_BYTES", len(content) - 1)
    assert _refusal(_side(docs, AT_BASE), tree_side(tmp_path, docs)).endswith(
        f"over the {len(content) - 1}-byte bound"
    )


def _committed(tmp_path: Path, content: bytes) -> None:
    _tree(tmp_path, {WIDGET: content})
    for args in (
        ["init", "-q"],
        ["add", "."],
        ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "x"],
    ):
        subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True)


def test_the_base_side_reads_through_the_same_bound(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    content = json.dumps({"description": "x" * 640}).encode()
    _committed(tmp_path, content)
    assert read_blob(tmp_path, "HEAD", WIDGET) == content

    monkeypatch.setattr(breaking_digest, "MAX_FILE_BYTES", 64)
    with pytest.raises(ReadFault, match=r"^over the 64-byte bound$"):
        read_blob(tmp_path, "HEAD", WIDGET)
    with pytest.raises(ReadFault, match=r"^doesn't exist$"):
        read_blob(tmp_path, "HEAD", LIB)


def test_the_byte_bound_has_its_documented_default() -> None:
    assert (breaking_digest.MAX_FILE_BYTES, CANONICAL_GROWTH) == (1_048_576, 6)


LARGEST_FILE = (72_484, "record/manufacturing-capabilities.schema.json")
"""The largest published contract file, in bytes, recorded so the margin to the bound is visible; update it
when the contracts change."""


def test_every_published_contract_has_a_digest_and_the_largest_is_recorded() -> None:
    schemas = REPO_ROOT / SCHEMAS_OUT
    contracts = {contract.rel_path: contract.schema for contract in load_contracts(schemas)}
    side = tree_side(REPO_ROOT, contracts)

    for rel_path in contracts:
        assert re.fullmatch(r"[0-9a-f]{64}", transition_digest(rel_path, side, side))
    largest = max((len((schemas / rel_path).read_bytes()), rel_path) for rel_path in contracts)
    assert largest == LARGEST_FILE
    assert largest[0] * 10 < breaking_digest.MAX_FILE_BYTES


def test_canonical_json_grows_at_most_six_times_and_del_is_the_worst_case() -> None:
    raw = json.dumps({"a": "\x7f" * 1000}, ensure_ascii=False).encode()

    assert len(_canonical(json.loads(raw))) <= CANONICAL_GROWTH * len(raw)
    assert len(_canonical(json.loads(raw))) > (CANONICAL_GROWTH - 1) * len(raw)


# Read failures map to fixed text: the documents and the allowance files.


def _failing_fstat(_fd: int) -> Any:
    raise OSError(SECRET)


class _Os:
    """The ``os`` module as :mod:`breaking_digest` sees it, with some functions replaced, so that nothing
    outside the module under test sees the fault."""

    def __init__(self, **overrides: Any) -> None:
        self.overrides = overrides

    def __getattr__(self, name: str) -> Any:
        return self.overrides.get(name) or getattr(os, name)


class _FailingRead(io.RawIOBase):
    def __init__(self, handle: Any) -> None:
        self.handle = handle

    def read(self, size: int = -1, /) -> bytes:
        raise OSError(SECRET)

    def fileno(self) -> int:
        return self.handle.fileno()

    def close(self) -> None:
        self.handle.close()
        super().close()


def _inject(monkeypatch: pytest.MonkeyPatch, failure: str) -> None:
    if failure == "fstat":
        monkeypatch.setattr(breaking_digest, "os", _Os(fstat=_failing_fstat))
    else:
        failing = _Os(fdopen=lambda fd, mode: _FailingRead(os.fdopen(fd, mode)))
        monkeypatch.setattr(breaking_digest, "os", failing)


@pytest.mark.parametrize("failure", ["fstat", "read"])
def test_a_read_failure_on_a_document_gives_fixed_text(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    _tree(tmp_path, {WIDGET: json.dumps(TEXT).encode()})
    _inject(monkeypatch, failure)

    text = _refusal(_side({WIDGET: TEXT}, AT_BASE), tree_side(tmp_path, {WIDGET: TEXT}))

    assert text == "the contract in the working tree: can't be read"


@pytest.mark.parametrize("failure", ["fstat", "read"])
def test_a_read_failure_on_an_allowance_file_gives_fixed_text(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    (tmp_path / "record%2Fwidget.toml").write_text("[[allow]]\n")
    _inject(monkeypatch, failure)

    with pytest.raises(AllowlistError) as raised:
        load_allowances(tmp_path)

    assert str(raised.value) == "tools/gen/breaking-allow/record%2Fwidget.toml: can't be read"


def test_an_allowance_file_over_the_byte_bound_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "record%2Fwidget.toml").write_text("[[allow]]\n" + "#" * 100 + "\n")
    monkeypatch.setattr(breaking_digest, "MAX_FILE_BYTES", 64)

    with pytest.raises(AllowlistError, match=r"record%2Fwidget\.toml: over the 64-byte bound$"):
        load_allowances(tmp_path)


# Properties over small generated documents.

KEYS = st.text(alphabet="ab~/%$\u00e9\U0001d4b3", max_size=3).filter(
    lambda key: key not in ("$ref", "$dynamicRef")
)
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
"""Small JSON values, at most a few levels deep and three wide, with no reference keyword."""
OBJECTS = st.dictionaries(KEYS, VALUES, max_size=3)


def _reordered(value: Any) -> Any:
    """``value`` with every object's keys in reverse order."""
    if isinstance(value, dict):
        return {key: _reordered(value[key]) for key in reversed(list(value))}
    if isinstance(value, list):
        return [_reordered(item) for item in value]
    return value


def _doc_set(widget: Any, lib: Any) -> dict[str, Any]:
    return {WIDGET: {"properties": {"a": {"$ref": f"../{LIB}"}}, "x": widget}, LIB: lib}


@PROPERTY
@given(widget=VALUES, lib=OBJECTS)
def test_the_digest_is_stable_and_independent_of_key_order(widget: Any, lib: Any) -> None:
    docs = _doc_set(widget, lib)
    printed = transition_digest(WIDGET, _side(docs, AT_BASE), _side(docs))

    reordered = _reordered(docs)
    assert transition_digest(WIDGET, _side(reordered, AT_BASE), _side(reordered)) == printed
    assert printed == _digest(docs, docs)


@st.composite
def _edited(draw: st.DrawFn) -> tuple[Any, Any]:
    """An object and the same object with one value changed, one key added or one key removed."""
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
@given(
    edited=_edited(),
    other=OBJECTS,
    side=st.sampled_from(["before", "after"]),
    document=st.sampled_from([WIDGET, LIB]),
)
def test_any_edit_to_either_sides_doc_set_changes_the_digest(
    edited: tuple[Any, Any], other: Any, side: str, document: str
) -> None:
    original, changed = edited
    plain = _doc_set(original, other) if document == WIDGET else _doc_set(other, original)
    moved = _doc_set(changed, other) if document == WIDGET else _doc_set(other, changed)
    before, after = (moved, plain) if side == "before" else (plain, moved)

    assert transition_digest(WIDGET, _side(before, AT_BASE), _side(after)) != transition_digest(
        WIDGET, _side(plain, AT_BASE), _side(plain)
    )


@PROPERTY
@given(value=VALUES)
def test_canonical_json_is_within_the_growth_bound(value: Any) -> None:
    raw = json.dumps(value, ensure_ascii=False).encode()

    assert len(_canonical(value)) <= CANONICAL_GROWTH * len(raw)


POINTER_TEXT = st.text(alphabet="/~01a$%Cf9 -+\u00e9\x07\x7f\u2028\U0001d4b3", max_size=10)
ALLOWANCE = (
    'contract = "record/widget.schema.json"\nrule = "required-added"\nfrom_version = "1.0.0"\n'
    f'to_version = "1.1.0"\nfingerprint = "{"0" * 64}"\nreason = "r"\nruling = "p"\n'
)
POINTER_ERROR = f"allow.0.pointer: {breaking_allow.NOT_A_POINTER}"


def _is_rfc6901(pointer: str) -> bool:
    """Independently of the code: ``""`` or ``/``-prefixed, ``~`` only as ``~0`` or ``~1``, no control."""
    escapes_ok = all(pointer[i + 1 : i + 2] in ("0", "1") for i, char in enumerate(pointer) if char == "~")
    printable = not breaking_allow.CONTROL.search(pointer)
    return (pointer == "" or pointer.startswith("/")) and escapes_ok and printable


@PROPERTY
@given(pointer=POINTER_TEXT)
def test_a_generated_pointer_validates_or_gives_a_fixed_error_and_never_raises(pointer: str) -> None:
    string = breaking_allow._toml_string(pointer)
    assume(string is not None)
    content = f"[[allow]]\npointer = {string}\n{ALLOWANCE}".encode()
    try:
        [entry] = breaking_allow._parse_file("record%2Fwidget.toml", content)
    except AllowlistError as error:
        assert str(error) == f"tools/gen/breaking-allow/record%2Fwidget.toml: malformed: {POINTER_ERROR}"
        assert not _is_rfc6901(pointer)
    else:
        assert entry.allowance.pointer == pointer
        assert _is_rfc6901(pointer)
