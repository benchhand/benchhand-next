# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Validate's work bounds (spec 007 FR-041, FR-026, FR-027): verification.csv's bytes and rows, each record YAML
document's bytes, nesting and aliases, and the part folders. Each bound refuses before the work past it is done,
with one `record.too_large` naming the document and the limit."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from benchhand_core.record import formats, store
from benchhand_core.record.finding import Finding
from benchhand_core.record.formats import TooLarge, parse_yaml
from benchhand_core.record.store import (
    MAX_DOCUMENT_BYTES,
    MAX_DOCUMENT_DEPTH,
    MAX_MATRIX_BYTES,
    MAX_MATRIX_ROWS,
    MAX_PART_FOLDERS,
    RECORD_YAML_BOUNDS,
    YAML_ALIASES,
)
from benchhand_core.record.validate import PART_CHECKS, validate

TOO_LARGE = "record.too_large"
SKIPPED = "record.check_skipped"
MATRIX = "hw/verification.csv"
HEADER = "requirement_id,method,criteria,result,evidence\n"


def _too_large(findings: list[Finding]) -> list[Finding]:
    return [finding for finding in findings if finding.code == TOO_LARGE]


def _refused_once(findings: list[Finding], path: str, limit: str) -> Finding:
    """The one `record.too_large` of `findings`, which is on `path` and names `limit`."""
    refusals = _too_large(findings)
    assert [(found.path, found.subject) for found in refusals] == [(path, limit)]
    assert limit in refusals[0].message
    return refusals[0]


def _no_second_fault(findings: list[Finding], path: str) -> bool:
    """Whether `path` has no finding but its refusal and the skips of checks that needed it (FR-026, FR-027)."""
    return not [found for found in findings if found.path == path and found.code not in (TOO_LARGE, SKIPPED)]


def _never_built(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail the test if a YAML value is built: a bound refused during the parse never reaches construction."""

    def built(*_: object) -> None:
        raise AssertionError("the YAML document was built")

    monkeypatch.setattr(formats._StrictLoader, "construct_document", built)


def _never_parsed_past(monkeypatch: pytest.MonkeyPatch, limit: int) -> None:
    """Fail the test if the YAML reader is handed a text over `limit` bytes: the read refuses it first."""

    def guarded(parse: Callable[..., Any]) -> Callable[..., Any]:
        def parse_within(text: str, *rest: Any) -> Any:
            assert len(text.encode()) <= limit, "an oversize text was parsed"
            return parse(text, *rest)

        return parse_within

    monkeypatch.setattr(store, "parse_yaml", guarded(store.parse_yaml))
    monkeypatch.setattr(store, "split_front_matter", guarded(store.split_front_matter))


def _nested(levels: int) -> str:
    return "[" * levels + "]" * levels


def _alias_bomb(levels: int, width: int) -> str:
    """The billion-laughs document: each level is a list of `width` aliases to the level below."""
    lines = ['l0: &l0 "lol"']
    for level in range(1, levels + 1):
        aliases = ", ".join([f"*l{level - 1}"] * width)
        lines.append(f"l{level}: &l{level} [{aliases}]")
    return "\n".join(lines) + "\n"


# --- the lamp-arm record (SC-007) ---------------------------------------------------------------------------


def test_the_lamp_arm_record_is_within_every_bound(lamp_arm: Path) -> None:
    assert _too_large(validate(lamp_arm)) == []


# --- verification.csv ---------------------------------------------------------------------------------------


def test_a_matrix_over_its_byte_limit_is_one_refusal_and_is_never_parsed(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cell = (
        "x" * MAX_MATRIX_BYTES.value
    )  # past the csv module's field limit too, so a parse would fail otherwise
    (lamp_arm / MATRIX).write_text(f'{HEADER}REQ-001,T,"{cell}",planned,\n', encoding="utf-8")

    def parsed(*_: object, **__: object) -> None:
        raise AssertionError("verification.csv was parsed")

    monkeypatch.setattr(store, "parse_csv_by_header", parsed)
    findings = validate(lamp_arm)
    refusal = _refused_once(findings, MATRIX, "record.max_matrix_bytes")
    assert refusal.message == f"{MATRIX} is past the limit of 4,194,304 bytes (record.max_matrix_bytes)"
    assert findings == [refusal]  # the matrix rules give nothing: no row of it counts toward coverage


def test_a_matrix_over_its_row_limit_is_one_refusal_and_no_row_past_it_is_read(lamp_arm: Path) -> None:
    rows = "REQ-001,T,x,planned,\n" * (MAX_MATRIX_ROWS.value + 1)
    unterminated = 'REQ-002,T,"never closed\n'  # strict CSV refuses this, so reading it would be unreadable
    (lamp_arm / MATRIX).write_text(HEADER + rows + unterminated, encoding="utf-8")
    findings = validate(lamp_arm)
    refusal = _refused_once(findings, MATRIX, "record.max_matrix_rows")
    assert findings == [refusal]


def test_a_matrix_at_its_row_limit_is_read(lamp_arm: Path) -> None:
    rows = "REQ-001,T,x,planned,\n" * MAX_MATRIX_ROWS.value
    (lamp_arm / MATRIX).write_text(HEADER + rows, encoding="utf-8")
    read = store.read_record(lamp_arm)
    assert read.matrix is not None and len(read.matrix.rows) == MAX_MATRIX_ROWS.value
    assert _too_large(validate(lamp_arm)) == []


def test_a_matrix_the_system_refuses_names_the_errno_and_no_host_path(lamp_arm: Path) -> None:
    (lamp_arm / MATRIX).unlink()
    (lamp_arm / MATRIX).mkdir()
    [finding] = [found for found in validate(lamp_arm) if found.path == MATRIX]
    assert finding.code == "record.unreadable"
    assert finding.message == "cannot be read: the system refused it (EISDIR)"


# --- record YAML documents ----------------------------------------------------------------------------------

YAML_DOCUMENTS = [
    "hw/interfaces.yaml",
    "hw/assembly.yaml",
    "hw/parts/LMP-0001/part.yaml",
    "hw/trials.yaml",
    "hw/decisions/DR-001-three-link-revolute-lamp-arm-layout.md",
]


def _front_matter(path: str, yaml_text: str) -> str:
    """`yaml_text` as the document at `path` holds it: a decision file's front matter, else the whole file."""
    return f"---\n{yaml_text}---\nBody.\n" if path.endswith(".md") else yaml_text


@pytest.fixture(params=YAML_DOCUMENTS)
def document(request: pytest.FixtureRequest) -> str:
    """The path of a record YAML document; a decision file holds its YAML as front matter."""
    path: str = request.param
    return path


def test_a_yaml_document_over_its_byte_limit_is_one_refusal_and_is_never_parsed(
    lamp_arm: Path, document: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    padding = "#" * MAX_DOCUMENT_BYTES.value
    (lamp_arm / document).write_text(_front_matter(document, f"{padding}\nkey: value\n"), encoding="utf-8")

    _never_parsed_past(monkeypatch, MAX_DOCUMENT_BYTES.value)
    findings = validate(lamp_arm)
    refusal = _refused_once(findings, document, "record.max_document_bytes")
    assert refusal.message == f"{document} is past the limit of 4,194,304 bytes (record.max_document_bytes)"
    assert _no_second_fault(findings, document)


def test_a_yaml_document_nested_past_its_limit_is_one_refusal_before_the_rest_is_parsed(
    lamp_arm: Path, document: str
) -> None:
    unclosed = (
        "[" * (MAX_DOCUMENT_DEPTH.value + 1) + "\n"
    )  # never closed: a whole parse would be invalid YAML
    (lamp_arm / document).write_text(_front_matter(document, f"key: {unclosed}"), encoding="utf-8")
    findings = validate(lamp_arm)
    _refused_once(findings, document, "record.max_document_depth")
    assert _no_second_fault(findings, document)


def test_an_alias_bomb_is_one_refusal_before_the_parse_ends(lamp_arm: Path, document: str) -> None:
    bomb = _alias_bomb(levels=9, width=10)  # 90 aliases in the text; 10^9 strings once expanded
    # the stray ] after it makes the whole text invalid YAML, so only a refusal before the parse ends is too_large
    (lamp_arm / document).write_text(_front_matter(document, bomb + "]\n"), encoding="utf-8")
    findings = validate(lamp_arm)
    _refused_once(findings, document, "evidence.yaml_aliases")
    assert _no_second_fault(findings, document)


@pytest.mark.parametrize(
    ("text", "bound"),
    [
        (_nested(MAX_DOCUMENT_DEPTH.value + 1), "max_depth"),
        (_alias_bomb(levels=9, width=10), "max_aliases"),
        ("#" * MAX_DOCUMENT_BYTES.value + "\n", "max_bytes"),
    ],
)
def test_the_yaml_reader_refuses_before_any_value_is_built(
    text: str, bound: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _never_built(monkeypatch)
    with pytest.raises(TooLarge) as refusal:
        parse_yaml(text, RECORD_YAML_BOUNDS)
    assert refusal.value.bound == bound


@pytest.mark.parametrize("levels", [1, MAX_DOCUMENT_DEPTH.value])
def test_nesting_up_to_its_limit_parses(levels: int) -> None:
    assert parse_yaml(_nested(levels), RECORD_YAML_BOUNDS) is not None


@pytest.mark.parametrize(
    ("aliases", "refused"), [(YAML_ALIASES.value, False), (YAML_ALIASES.value + 1, True)]
)
def test_the_alias_limit_counts_each_alias(aliases: int, refused: bool) -> None:
    text = "a: &a 1\nb: [" + ", ".join(["*a"] * aliases) + "]\n"
    if refused:
        with pytest.raises(TooLarge) as refusal:
            parse_yaml(text, RECORD_YAML_BOUNDS)
        assert refusal.value.bound == "max_aliases"
    else:
        assert len(parse_yaml(text, RECORD_YAML_BOUNDS)["b"]) == aliases


def test_an_alias_counts_the_depth_of_the_node_it_names() -> None:
    half = MAX_DOCUMENT_DEPTH.value // 2 + 1
    deep = "[" * half + "]" * half
    text = f"a: &deep {deep}\nb: " + "[" * (half - 1) + "*deep" + "]" * (half - 1) + "\n"
    with pytest.raises(TooLarge) as refusal:
        parse_yaml(text, RECORD_YAML_BOUNDS)
    assert refusal.value.bound == "max_depth"


def test_an_alias_inside_the_node_it_names_is_past_any_depth() -> None:
    with pytest.raises(TooLarge) as refusal:
        parse_yaml("a: &self [*self]\n", RECORD_YAML_BOUNDS)
    assert refusal.value.bound == "max_depth"


def test_without_bounds_the_yaml_reader_is_unbounded() -> None:
    """Every other caller of parse_yaml keeps its behaviour: the bounds are the caller's to pass."""
    assert len(parse_yaml(_nested(MAX_DOCUMENT_DEPTH.value + 1))) == 1


# --- part folders -------------------------------------------------------------------------------------------


def _add_part_folders(root: Path, total: int) -> None:
    parts = root / "hw/parts"
    have = sum(1 for entry in parts.iterdir() if entry.is_dir())
    for index in range(total - have):
        (parts / f"EXTRA-{index:05d}").mkdir()


def test_part_folders_past_their_limit_are_one_refusal_and_each_part_rule_is_skipped(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _add_part_folders(lamp_arm, MAX_PART_FOLDERS.value + 1)
    read_documents: list[str] = []
    read_document = store.read_document

    def spy(root: Path, spec: store.DocumentSpec) -> object:
        read_documents.append(spec.path)
        return read_document(root, spec)

    monkeypatch.setattr(store, "read_document", spy)
    findings = validate(lamp_arm)
    _refused_once(findings, "hw/parts", "record.max_part_folders")
    assert not [path for path in read_documents if path.startswith("hw/parts/")]
    skips = [found for found in findings if found.code == SKIPPED]
    assert [found.path for found in skips] == ["hw/parts"] * len(PART_CHECKS)
    assert [found.message.split(" skipped:")[0] for found in skips] == list(PART_CHECKS)
    assert len(findings) == 1 + len(PART_CHECKS)  # no unknown_part, no unused part folder, no BOM-row finding


def test_part_folders_at_their_limit_are_read(lamp_arm: Path) -> None:
    _add_part_folders(lamp_arm, MAX_PART_FOLDERS.value)
    assert (
        validate(lamp_arm) == []
    )  # the lamp-arm record's own verdict; a folder without part.yaml holds nothing
