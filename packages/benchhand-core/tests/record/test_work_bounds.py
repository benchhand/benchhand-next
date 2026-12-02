# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Validate's work bounds (spec 007 FR-041, FR-026, FR-027): verification.csv's bytes and rows, each record YAML
document's bytes, nesting and aliases, and the part folders. Each bound refuses before the work past it is done,
with one `record.too_large` naming the document and the limit.

Every test but the two that use the `default_limits` fixture runs under small limits, set in store where the
reader reads them, each still above the lamp-arm record: the behaviour at a bound doesn't depend on its size, and
full-size inputs would cost minutes. One test pins the real defaults against research R16."""

from __future__ import annotations

import io
import os
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace, TracebackType
from typing import Any

import pytest
import yaml
from benchhand_core.record import documents, formats, store
from benchhand_core.record.errors import RecordTooLargeError, WorkLimit
from benchhand_core.record.finding import Finding
from benchhand_core.record.formats import TooLarge, YamlBounds, parse_yaml
from benchhand_core.record.validate import PART_CHECKS, validate

LIMIT_NAMES = (
    "MAX_MATRIX_BYTES",
    "MAX_MATRIX_ROWS",
    "MAX_DOCUMENT_BYTES",
    "MAX_DOCUMENT_DEPTH",
    "YAML_ALIASES",
    "MAX_PART_FOLDERS",
)
DEFAULTS = {name: getattr(store, name) for name in LIMIT_NAMES}  # read at import, before any test lowers them

# The small limits the tests run under: each keeps its registry name and unit.
MAX_MATRIX_BYTES = WorkLimit("record.max_matrix_bytes", 4 * 1024, "bytes")
MAX_MATRIX_ROWS = WorkLimit("record.max_matrix_rows", 10, "rows")  # the lamp-arm matrix has 7
MAX_DOCUMENT_BYTES = WorkLimit("record.max_document_bytes", 64 * 1024, "bytes")  # its largest file is ~20 KiB
MAX_DOCUMENT_DEPTH = WorkLimit("record.max_document_depth", 16, "levels of nesting")
YAML_ALIASES = WorkLimit("evidence.yaml_aliases", 20, "aliases")
MAX_PART_FOLDERS = WorkLimit("record.max_part_folders", 16, "part folders")  # it has 11
SMALL = {
    "MAX_MATRIX_BYTES": MAX_MATRIX_BYTES,
    "MAX_MATRIX_ROWS": MAX_MATRIX_ROWS,
    "MAX_DOCUMENT_BYTES": MAX_DOCUMENT_BYTES,
    "MAX_DOCUMENT_DEPTH": MAX_DOCUMENT_DEPTH,
    "YAML_ALIASES": YAML_ALIASES,
    "MAX_PART_FOLDERS": MAX_PART_FOLDERS,
}
RECORD_YAML_BOUNDS = YamlBounds(MAX_DOCUMENT_BYTES.value, MAX_DOCUMENT_DEPTH.value, YAML_ALIASES.value)


@pytest.fixture
def default_limits() -> None:
    """Requested by a test that runs under the real limits."""


@pytest.fixture(autouse=True)
def small_limits(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    if "default_limits" in request.fixturenames:
        return
    for name, limit in SMALL.items():
        monkeypatch.setattr(store, name, limit)


@pytest.mark.usefixtures("default_limits")
def test_the_default_limits_are_research_r16s() -> None:
    shown = {name: (limit.name, limit.value) for name, limit in DEFAULTS.items()}
    assert shown == {
        "MAX_MATRIX_BYTES": ("record.max_matrix_bytes", 4_194_304),
        "MAX_MATRIX_ROWS": ("record.max_matrix_rows", 10_000),
        "MAX_DOCUMENT_BYTES": ("record.max_document_bytes", 4_194_304),
        "MAX_DOCUMENT_DEPTH": ("record.max_document_depth", 64),
        "YAML_ALIASES": ("evidence.yaml_aliases", 1_000),
        "MAX_PART_FOLDERS": ("record.max_part_folders", 5_000),
    }
    assert store.record_yaml_bounds() == YamlBounds(4_194_304, 64, 1_000)


def test_the_small_limits_reach_the_reader() -> None:
    """The fixture's limits are the ones the reader applies, so each test below exercises a real bound."""
    assert store.record_yaml_bounds() == RECORD_YAML_BOUNDS
    assert store.byte_limit(documents.VERIFICATION.path) is MAX_MATRIX_BYTES
    assert store.byte_limit(documents.INTERFACES.path) is MAX_DOCUMENT_BYTES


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


@pytest.mark.usefixtures("default_limits")
def test_the_lamp_arm_record_is_within_every_bound(lamp_arm: Path) -> None:
    assert _too_large(validate(lamp_arm)) == []


def test_the_lamp_arm_record_is_within_the_small_limits(lamp_arm: Path) -> None:
    """So each test below sees only the fault it sets up."""
    assert validate(lamp_arm) == []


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
    assert refusal.message == f"{MATRIX} is past the limit of 4,096 bytes (record.max_matrix_bytes)"
    assert findings == [refusal]  # the matrix rules give nothing: no row of it counts toward coverage


def test_a_matrix_over_its_row_limit_is_one_refusal_and_no_record_past_it_is_parsed(lamp_arm: Path) -> None:
    rows = "REQ-001,T,x,planned,\n" * MAX_MATRIX_ROWS.value
    # straight after the last row the bound allows; strict CSV refuses it, so parsing it would be unreadable
    unterminated = 'REQ-002,T,"never closed\n'
    (lamp_arm / MATRIX).write_text(HEADER + rows + "\n" + unterminated, encoding="utf-8")
    findings = validate(lamp_arm)
    refusal = _refused_once(findings, MATRIX, "record.max_matrix_rows")
    assert findings == [refusal]


def test_a_matrix_at_its_row_limit_is_read(lamp_arm: Path) -> None:
    rows = "REQ-001,T,x,planned,\n" * MAX_MATRIX_ROWS.value
    (lamp_arm / MATRIX).write_text(HEADER + rows + "\r\n\n", encoding="utf-8")  # blank lines are no rows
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
    assert refusal.message == f"{document} is past the limit of 65,536 bytes (record.max_document_bytes)"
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


BOMB = _alias_bomb(levels=3, width=4)
"""12 aliases in the text, under YAML_ALIASES; once expanded, 4 + 20 + 84 alias uses, past it. Only the count of
the expanded document refuses it, as it refuses the billion-laughs document under the real limit."""


def test_an_alias_bomb_is_one_refusal_before_the_parse_ends(lamp_arm: Path, document: str) -> None:
    assert BOMB.count("*") < YAML_ALIASES.value
    # the stray ] after it makes the whole text invalid YAML, so only a refusal before the parse ends is too_large
    (lamp_arm / document).write_text(_front_matter(document, BOMB + "]\n"), encoding="utf-8")
    findings = validate(lamp_arm)
    _refused_once(findings, document, "evidence.yaml_aliases")
    assert _no_second_fault(findings, document)


@pytest.mark.parametrize(
    ("text", "bound"),
    [
        (_nested(MAX_DOCUMENT_DEPTH.value + 1), "max_depth"),
        (BOMB, "max_aliases"),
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


# --- the byte bound on the read itself ----------------------------------------------------------------------


class _CountedStream:
    """An opened file that counts the bytes read from it."""

    def __init__(self, stream: Any) -> None:
        self.stream = stream
        self.total = 0

    def __enter__(self) -> _CountedStream:
        return self

    def __exit__(
        self, kind: type[BaseException] | None, value: BaseException | None, trace: TracebackType | None
    ) -> None:
        self.stream.close()

    def fileno(self) -> int:
        return self.stream.fileno()

    def read(self, size: int = -1) -> bytes:
        chunk: bytes = self.stream.read(size)
        self.total += len(chunk)
        return chunk


def _count_reads(monkeypatch: pytest.MonkeyPatch, target: Path) -> list[_CountedStream]:
    """Each opening of `target`, counting the bytes read from it. Its stream must be unbuffered, so that what
    the reader asks for is what the system reads."""
    opened: list[_CountedStream] = []
    real_open = Path.open

    def open_counted(self: Path, *args: Any, **named: Any) -> Any:
        stream = real_open(self, *args, **named)
        if self != target:
            return stream
        assert isinstance(stream, io.FileIO), "the read goes through a buffer"
        opened.append(_CountedStream(stream))
        return opened[-1]

    monkeypatch.setattr(Path, "open", open_counted)
    return opened


@pytest.mark.parametrize("path", ["hw/interfaces.yaml", MATRIX])
def test_a_file_whose_size_is_reported_short_is_refused_one_byte_past_its_limit(
    lamp_arm: Path, path: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A file that grows after its size is taken: the read itself stops one byte past the limit and refuses."""
    (lamp_arm / path).write_bytes(b"#" * (2 * MAX_DOCUMENT_BYTES.value))
    opened = _count_reads(monkeypatch, lamp_arm / path)
    monkeypatch.setattr(os, "fstat", lambda _fd: SimpleNamespace(st_size=0))
    findings = validate(lamp_arm)
    monkeypatch.undo()
    limit = MAX_MATRIX_BYTES if path == MATRIX else MAX_DOCUMENT_BYTES
    _refused_once(findings, path, limit.name)
    assert [stream.total for stream in opened] == [limit.value + 1]


def test_a_yaml_document_of_exactly_its_byte_limit_is_read(lamp_arm: Path) -> None:
    path = lamp_arm / "hw/interfaces.yaml"
    text = path.read_text(encoding="utf-8")
    path.write_text(text + "#" * (MAX_DOCUMENT_BYTES.value - len(text.encode())), encoding="utf-8")
    assert path.stat().st_size == MAX_DOCUMENT_BYTES.value
    assert validate(lamp_arm) == []


def test_bom_csv_has_no_byte_bound(lamp_arm: Path) -> None:
    """FR-041 bounds the matrix, the record YAML documents and the part folders, not bom.csv."""
    bom = lamp_arm / "hw/bom.csv"
    header, first, *_ = bom.read_text(encoding="utf-8").splitlines()
    title = "t" * 100_000  # under the csv module's field limit
    cells = first.split(",")
    row = ",".join([*cells[:4], title, *cells[5:]])
    rows = [row] * (MAX_DOCUMENT_BYTES.value // len(row) + 1)
    bom.write_text("\n".join([header, *rows]) + "\n", encoding="utf-8")
    assert bom.stat().st_size > MAX_DOCUMENT_BYTES.value
    read = store.read_record(lamp_arm)
    assert read.bom is not None and len(read.bom) == len(rows)
    assert not [error for error in read.errors if error.path == "hw/bom.csv"]


# --- part folders -------------------------------------------------------------------------------------------


def _add_part_folders(root: Path, total: int) -> None:
    parts = root / "hw/parts"
    have = sum(1 for entry in parts.iterdir() if entry.is_dir())
    for index in range(total - have):
        (parts / f"EXTRA-{index:05d}").mkdir()


def _read_paths(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The record path of every file the reader reads, in order."""
    paths: list[str] = []
    bounded_bytes = store._bounded_bytes

    def spy(file: Path, path: str, limit: Any) -> bytes:
        paths.append(path)
        return bounded_bytes(file, path, limit)

    monkeypatch.setattr(store, "_bounded_bytes", spy)
    return paths


def test_part_folders_past_their_limit_are_one_refusal_and_each_part_rule_is_skipped(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _add_part_folders(lamp_arm, MAX_PART_FOLDERS.value + 1)
    read_paths = _read_paths(monkeypatch)
    findings = validate(lamp_arm)
    _refused_once(findings, "hw/parts", "record.max_part_folders")
    assert not [path for path in read_paths if path.startswith("hw/parts/")]
    skips = [found for found in findings if found.code == SKIPPED]
    assert [found.path for found in skips] == ["hw/parts"] * len(PART_CHECKS)
    assert [found.message.split(" skipped:")[0] for found in skips] == list(PART_CHECKS)
    assert len(findings) == 1 + len(PART_CHECKS)  # no unknown_part, no unused part folder, no BOM-row finding


def test_past_the_part_folder_limit_product_drawing_findings_still_hold(lamp_arm: Path) -> None:
    product = lamp_arm / "hw/product.yaml"
    text = product.read_text(encoding="utf-8")
    product.write_text(
        text.replace("general_tolerance_policy: machining", "general_tolerance_policy: unlisted")
    )
    _add_part_folders(lamp_arm, MAX_PART_FOLDERS.value + 1)
    findings = validate(lamp_arm)
    assert [found.code for found in findings if found.path == "hw/product.yaml"] == ["drawing.policy"]


class _ScanThenAdd:
    """os.scandir of the parts folder, which adds one more part folder as soon as the scan is over: a folder
    made between the reader's count and its reads."""

    def __init__(self, entries: Any, late: Callable[[], None]) -> None:
        self.entries = entries
        self.late = late

    def __enter__(self) -> Iterator[os.DirEntry[str]]:
        return self.entries.__enter__()

    def __exit__(
        self, kind: type[BaseException] | None, value: BaseException | None, trace: TracebackType | None
    ) -> None:
        self.entries.__exit__(kind, value, trace)
        self.late()

    def __iter__(self) -> Iterator[os.DirEntry[str]]:
        return iter(self.entries)


def test_a_part_folder_made_after_the_scan_is_never_read(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _add_part_folders(lamp_arm, MAX_PART_FOLDERS.value)
    parts = lamp_arm / "hw/parts"
    late = parts / "ZZZ-LATE"
    real_scandir = os.scandir

    def add_late() -> None:
        if not late.exists():
            late.mkdir()
            (late / "part.yaml").write_bytes((parts / "LMP-0001/part.yaml").read_bytes())

    def scandir(path: Any = ".") -> Any:
        entries = real_scandir(path)
        return _ScanThenAdd(entries, add_late) if Path(path) == parts else entries

    monkeypatch.setattr(os, "scandir", scandir)
    read_paths = _read_paths(monkeypatch)
    validate(lamp_arm)
    assert late.exists()
    assert "hw/parts/ZZZ-LATE/part.yaml" not in read_paths
    assert len([path for path in read_paths if path.startswith("hw/parts/")]) <= MAX_PART_FOLDERS.value


@pytest.mark.parametrize(
    "pn", ["LMP-0001", "LMP-0011"]
)  # placed by a subassembly's parts list; by occurrences
def test_a_part_refused_as_too_large_is_never_reported_unknown(lamp_arm: Path, pn: str) -> None:
    path = documents.part(pn).path
    (lamp_arm / path).write_text("#" * (MAX_DOCUMENT_BYTES.value + 1), encoding="utf-8")
    findings = validate(lamp_arm)
    refusal = _refused_once(findings, path, "record.max_document_bytes")
    assert not [found for found in findings if found.code.endswith("unknown_part")]
    assert findings == [refusal]  # its one finding (FR-026)


def test_part_folders_at_their_limit_are_read(lamp_arm: Path) -> None:
    _add_part_folders(lamp_arm, MAX_PART_FOLDERS.value)
    assert (
        validate(lamp_arm) == []
    )  # the lamp-arm record's own verdict; a folder without part.yaml holds nothing


# --- a refused decision or policy is never read as absent (FR-026) -------------------------------------------

PROFILE_DECISION = "hw/decisions/DR-010-flow-profile.md"  # product.yaml's flow profile cites DR-010
POLICY = "hw/policy.yaml"
OVERSIZE = "#" * (MAX_DOCUMENT_BYTES.value + 1)
TOO_DEEP = _nested(MAX_DOCUMENT_DEPTH.value + 1)


def _faults(findings: list[Finding]) -> list[Finding]:
    """Every finding but the info ones, which name a skipped check."""
    return [found for found in findings if found.severity.value != "info"]


def test_a_refused_decision_is_never_reported_unknown(lamp_arm: Path) -> None:
    (lamp_arm / PROFILE_DECISION).write_text(OVERSIZE, encoding="utf-8")
    findings = validate(lamp_arm)
    refusal = _refused_once(findings, PROFILE_DECISION, "record.max_document_bytes")
    assert findings == [refusal]


def _trial_citing(decision: str) -> str:
    made_from = {"bundle": "hw/checks/v3/x", "manifest_sha256": "1" * 64}
    trial = {
        "id": "TRL-001",
        "requirement": "REQ-001",
        "version": "v3",
        "revision": {"id": "A", "manifest_sha256": "0" * 64},
        "specimen": {"id": "unit 1", "made_from": made_from},
        "conditions": "11 N static load for 10 minutes",
        "observed": "no crack",
        "result": "pass",
        "decision": decision,
    }
    return yaml.safe_dump({"trials": [trial]}, sort_keys=False)


def test_a_trial_citing_a_refused_decision_has_the_findings_of_one_citing_a_readable_one(
    lamp_arm: Path,
) -> None:
    (lamp_arm / "hw/trials.yaml").write_text(_trial_citing("DR-010"), encoding="utf-8")
    readable = [found for found in validate(lamp_arm) if found.path == "hw/trials.yaml"]
    assert readable  # the unsealed version still gives findings, so the comparison isn't of two empty lists
    (lamp_arm / PROFILE_DECISION).write_text(OVERSIZE, encoding="utf-8")
    findings = validate(lamp_arm)
    _refused_once(findings, PROFILE_DECISION, "record.max_document_bytes")
    assert [found for found in findings if found.path == "hw/trials.yaml"] == readable
    assert not [found for found in findings if found.code == "decision.reference"]


@pytest.mark.parametrize(
    ("text", "limit"),
    [(OVERSIZE, "record.max_document_bytes"), (f"default: {TOO_DEEP}\n", "record.max_document_depth")],
    ids=["bytes", "depth"],
)
def test_a_refused_policy_assumes_no_gate_mode(lamp_arm: Path, text: str, limit: str) -> None:
    """With no policy, an approved gate without an approval blocks (mode ask). A refused policy's mode is unknown,
    so the gate-approval check is skipped, and the refusal is the one fault."""
    gate = {"id": "DR-021", "title": "Parts", "date": "2026-11-21", "kind": "gate", "status": "approved"}
    gate |= {"gate": "parts", "stage": "parts"}
    decision = f"---\n{yaml.safe_dump(gate, sort_keys=False)}---\n\n# Parts\n"
    (lamp_arm / "hw/decisions/DR-021-parts.md").write_text(decision, encoding="utf-8")
    (lamp_arm / POLICY).write_text(text, encoding="utf-8")
    findings = validate(lamp_arm)
    refusal = _refused_once(findings, POLICY, limit)
    assert _faults(findings) == [refusal]
    skipped = [(found.code, found.path) for found in findings if found.severity.value == "info"]
    assert skipped == [(SKIPPED, POLICY)]


@pytest.mark.parametrize(
    ("text", "limit"),
    [(OVERSIZE, "record.max_document_bytes"), (f"default: {TOO_DEEP}\n", "record.max_document_depth")],
    ids=["bytes", "depth"],
)
def test_a_refused_policy_still_reports_a_key_gate_decision_through_channel_auto(
    lamp_arm: Path, text: str, limit: str
) -> None:
    gate = {"id": "DR-021", "title": "Freeze", "date": "2026-11-21", "kind": "gate", "status": "approved"}
    gate |= {"gate": "design_freeze", "stage": "design_freeze", "approval": {"channel": "auto"}}
    decision = f"---\n{yaml.safe_dump(gate, sort_keys=False)}---\n\n# Freeze\n"
    (lamp_arm / "hw/decisions/DR-021-freeze.md").write_text(decision, encoding="utf-8")
    (lamp_arm / POLICY).write_text(text, encoding="utf-8")
    findings = validate(lamp_arm)
    refusal = _refused_once(findings, POLICY, limit)
    key = [found for found in findings if found.code == "decision.key_gate_auto"]
    assert len(key) == 1
    assert refusal in findings
    assert {found.code for found in _faults(findings)} == {refusal.code, key[0].code}


# --- a save never replaces a file it couldn't read ---------------------------------------------------------


@pytest.mark.parametrize("text", [OVERSIZE, f"{TOO_DEEP}\n"], ids=["bytes", "depth"])
def test_save_document_over_a_refused_file_is_refused_and_keeps_its_bytes(lamp_arm: Path, text: str) -> None:
    record = store.load_record(lamp_arm)
    target = lamp_arm / documents.INTERFACES.path
    target.write_text(text, encoding="utf-8")
    before = target.read_bytes()
    with pytest.raises(RecordTooLargeError) as refused:
        store.save_document(lamp_arm, documents.INTERFACES, record.interfaces)
    assert refused.value.code == TOO_LARGE and refused.value.path == documents.INTERFACES.path
    assert target.read_bytes() == before


@pytest.mark.parametrize("front", [OVERSIZE, f"key: {TOO_DEEP}\n"], ids=["bytes", "depth"])
def test_save_decision_over_a_refused_file_is_refused_and_keeps_its_bytes(lamp_arm: Path, front: str) -> None:
    record = store.load_record(lamp_arm)
    target = lamp_arm / PROFILE_DECISION
    target.write_text(f"---\n{front}---\nBody.\n", encoding="utf-8")
    before = target.read_bytes()
    with pytest.raises(RecordTooLargeError) as refused:
        store.save_decision(lamp_arm, record.decisions["DR-010"])
    assert refused.value.code == TOO_LARGE and refused.value.path == PROFILE_DECISION
    assert target.read_bytes() == before
