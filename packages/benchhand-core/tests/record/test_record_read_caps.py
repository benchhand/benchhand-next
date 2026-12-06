# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The fixed caps on a record file read (spec 007, FR-041; ADR-0026; bead bhn-5wqf.9): a file past the byte cap, an
alias bomb and an over-deep document are each refused with `record.too_large` and the one limit they broke, before
any value is built. The caps are constants, not settings."""

from __future__ import annotations

from pathlib import Path

import pytest
from benchhand_core.record import documents, formats, store
from benchhand_core.record.errors import RecordTooLargeError
from benchhand_core.record.formats import TooLarge, parse_yaml
from benchhand_core.record.migrate.yaml_edit import Document

PRODUCT = documents.PRODUCT

ALIAS_BOMB = (
    "a: &a [x]\n"
    f"b: &b [{', '.join(['*a'] * 10)}]\n"
    f"c: &c [{', '.join(['*b'] * 10)}]\n"
    f"d: &d [{', '.join(['*c'] * 10)}]\n"
)
"""Ten aliases a line and four lines: an expansion of thousands of alias uses from a text of thirty."""


def _refusal(root: Path, text: str | bytes) -> RecordTooLargeError:
    """The refusal of reading the product document of `root` after `text` replaces it."""
    path = root / PRODUCT.path
    path.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))
    with pytest.raises(RecordTooLargeError) as caught:
        store.read_document(root, PRODUCT)
    return caught.value


def test_a_file_past_the_byte_cap_is_refused_unread(lamp_arm: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    parsed: list[str] = []
    monkeypatch.setattr(store, "parse_yaml", lambda text: parsed.append(text))

    refusal = _refusal(lamp_arm, b"#" * (formats.MAX_TEXT_BYTES + 1))

    assert (refusal.code, refusal.path) == ("record.too_large", PRODUCT.path)
    assert (refusal.limit.name, refusal.limit.value) == ("record.text_bytes", formats.MAX_TEXT_BYTES)
    assert parsed == []
    assert [(f.code, f.subject) for f in refusal.findings()] == [("record.too_large", "record.text_bytes")]


def test_an_alias_bomb_is_refused_before_it_expands(lamp_arm: Path) -> None:
    assert ALIAS_BOMB.count("*") < formats.MAX_YAML_ALIASES, "it is small as text and large only as expanded"

    refusal = _refusal(lamp_arm, ALIAS_BOMB)

    assert refusal.limit.name == "record.yaml_aliases"
    with pytest.raises(TooLarge) as loader:
        parse_yaml(ALIAS_BOMB)
    assert loader.value.bound == "max_aliases"


@pytest.mark.parametrize(
    "text",
    [
        "[" * (formats.MAX_YAML_DEPTH + 1) + "]" * (formats.MAX_YAML_DEPTH + 1) + "\n",
        "&root [*root]\n",
        "a: &a {b: *a}\n",
    ],
    ids=["nested-past-the-cap", "alias-to-its-own-list", "alias-back-to-its-own-mapping"],
)
def test_an_over_deep_document_is_refused_before_a_value_is_built(lamp_arm: Path, text: str) -> None:
    refusal = _refusal(lamp_arm, text)

    assert refusal.limit.name == "record.yaml_depth"
    with pytest.raises(TooLarge) as loader:
        parse_yaml(text)
    assert loader.value.bound == "max_depth"


def test_the_migration_editor_composes_under_the_same_caps() -> None:
    """The one bounded loader serves every YAML parse of project input, so a migration's targeted editor refuses
    the alias bomb too, as a format error, instead of composing it."""
    with pytest.raises(TooLarge):
        Document.parse(ALIAS_BOMB)
