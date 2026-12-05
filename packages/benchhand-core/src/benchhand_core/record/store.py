# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Read and write a project's design/ record, validated against the record contracts on every read and write.

`read_record` is lenient: it reads every document it can and keeps each problem as a typed error, so
validation can report them all. `load_record` is strict: it raises the first error. `save_record` and
`save_document` validate every document before any file is touched, then replace each changed file
atomically. A saved file keeps the key order it had, and a file whose content is unchanged is not rewritten.
`save_document_text` writes one document's checked text inside the root, following no link (FR-080).
Its containment re-checks each held folder before the temporary file is created and again before the rename.
FR-080 asks that containment hold "while they use the file"; a process of the same user, or root, that moves an
already-open folder out of the root between those checks isn't refused. No other local user can: every write
here, the folders a walk makes and the flow lock included, runs under `storage.ancestry`'s choke point, which
refuses below any folder from `/` down that another local user could change (spec 003, FR-063; ADR-0025). The
checks are the cooperative bound for this user's own processes: they narrow that gap and do not close it.
"""

from __future__ import annotations

import contextlib
import errno
import io
import os
import re
import secrets
import stat
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pydantic
from benchhand_contracts import ContractViolation
from benchhand_contracts.base import ContractModel

from benchhand_core.record import contracts, documents
from benchhand_core.record.documents import DocumentSpec
from benchhand_core.record.errors import (
    RECORD_VERSION,
    AncestryUnprotectedError,
    RecordColumnError,
    RecordError,
    RecordMissingError,
    RecordReadError,
    RecordRowWidthError,
    RecordSchemaError,
    RecordTooLargeError,
    RecordVersionError,
    ValueFreeViolation,
    WorkLimit,
)
from benchhand_core.record.formats import (
    FormatError,
    KeyedCsv,
    KeyedRow,
    TooLarge,
    YamlBounds,
    join_front_matter,
    ordered_like,
    parse_csv,
    parse_csv_by_header,
    parse_yaml,
    render_csv,
    render_yaml,
    same,
    split_front_matter,
)
from benchhand_core.record.ignore import is_junk
from benchhand_core.record.limits import ENTRIES
from benchhand_core.record.model import (
    MANUFACTURING_DOCUMENTS,
    Assembly,
    BomRow,
    Decision,
    DecisionFrontMatter,
    Guideline,
    Interfaces,
    Part,
    Policy,
    Product,
    Record,
    Requirements,
    Trials,
    VerificationRow,
    as_json,
)
from benchhand_core.storage import ancestry
from benchhand_core.storage.fences import fd_fence, file_fence, pass_fence, shared_file_fence
from benchhand_core.storage.layout import ProjectLayout

DECISION_FILE = re.compile(r"(?P<id>DR-[0-9]{3})-(?P<slug>[a-z0-9]+(?:-[a-z0-9]+)*)\.md")
DECISION_ID = re.compile(r"DR-[0-9]{3}(?=-)")  # the id a decision file name starts with, whatever its slug

# FR-041's work bounds on the reads below, each the default of its registry entry (`record/limits.py`). Each
# default is an estimate well above the lamp-arm record.


def _work_limit(name: str, unit: str) -> WorkLimit:
    return WorkLimit(name, ENTRIES[name].default, unit)


MAX_MATRIX_BYTES = _work_limit("record.max_matrix_bytes", "bytes")
MAX_MATRIX_ROWS = _work_limit("record.max_matrix_rows", "rows")
MAX_BOM_BYTES = _work_limit("record.max_bom_bytes", "bytes")
MAX_BOM_ROWS = _work_limit("record.max_bom_rows", "rows")
MAX_DOCUMENT_BYTES = _work_limit("record.max_document_bytes", "bytes")
"""For every record file without a bound of its own."""
MAX_DOCUMENT_DEPTH = _work_limit("record.max_document_depth", "levels of nesting")
YAML_ALIASES = _work_limit("evidence.yaml_aliases", "aliases")
"""The alias bound validate and the assessment pass to the YAML reader."""
MAX_PART_FOLDERS = _work_limit("record.max_part_folders", "part folders")


def record_yaml_bounds() -> YamlBounds:
    """The bounds every record YAML document is parsed under, read from the constants above at each call."""
    return YamlBounds(MAX_DOCUMENT_BYTES.value, MAX_DOCUMENT_DEPTH.value, YAML_ALIASES.value)


def _yaml_limit(bound: str) -> WorkLimit:
    """The limit a YamlBounds field `bound` takes its value from."""
    return {"max_bytes": MAX_DOCUMENT_BYTES, "max_depth": MAX_DOCUMENT_DEPTH, "max_aliases": YAML_ALIASES}[
        bound
    ]


Document = ContractModel | list[ContractModel]


@dataclass(frozen=True)
class MatrixRow:
    """One verification.csv data row, read by header name whether or not it meets the row contract."""

    index: int  # its place among the data rows, from 0, as a finding's pointer counts it
    line: int  # the line the row starts on
    cells: dict[
        str, Any
    ]  # each cell that meets the row contract; none for a row with the wrong number of fields
    faulty: frozenset[str]  # the columns whose cell breaks the row contract
    model: (
        VerificationRow | None
    )  # the row, when it is contract-valid; only such a row counts toward coverage


@dataclass(frozen=True)
class VerificationMatrix:
    """verification.csv as read by header name: its header faults and every data row."""

    missing: tuple[str, ...]  # the required columns the header lacks
    unknown: tuple[str, ...]  # the header names that are no verification-row column
    duplicated: tuple[str, ...]  # the columns the header names more than once; their cells are ambiguous
    rows: tuple[MatrixRow, ...]


@dataclass
class RecordRead:
    """What `read_record` could read: each document that passed its contract, and every error met."""

    product: Product | None = None
    requirements: Requirements | None = None
    interfaces: Interfaces | None = None
    assembly: Assembly | None = None
    bom: list[BomRow] | None = None
    verification: list[VerificationRow] | None = None
    matrix: VerificationMatrix | None = (
        None  # every row of verification.csv, for the rules on a faulty matrix
    )
    parts: dict[str, Part] = field(default_factory=dict)
    decisions: dict[str, Decision] = field(default_factory=dict)
    # the ids of design/decisions/DR-###-*.md files that didn't read; each keeps its reader error
    unreadable_decisions: set[str] = field(default_factory=set)
    manufacturing: dict[str, ContractModel] = field(default_factory=dict)
    guidelines: dict[str, Guideline] = field(default_factory=dict)
    policy: Policy | None = None
    trials: Trials | None = None
    # design/parts holds more part folders than MAX_PART_FOLDERS, so no part.yaml was read
    parts_too_large: bool = False
    # the part folders whose part.yaml is past a work bound; each keeps its record.too_large, and no rule reports
    # its part number as unknown (FR-026)
    refused_parts: set[str] = field(default_factory=set)
    # the ids of design/decisions/DR-###-*.md files past a work bound; a citation of one is no unknown decision
    refused_decisions: set[str] = field(default_factory=set)
    # the path of every document or folder past a work bound, each with its one record.too_large (FR-026): a rule
    # never reads such a document as absent and never assumes its default
    refused_paths: set[str] = field(default_factory=set)
    errors: list[RecordError] = field(default_factory=list)

    def record(self) -> Record:
        """The complete record, or the first error (an unsupported record version first)."""
        if self.errors:
            versions = [error for error in self.errors if isinstance(error, RecordVersionError)]
            raise (versions or self.errors)[0]
        assert self.product is not None and self.requirements is not None and self.interfaces is not None
        assert self.assembly is not None and self.bom is not None and self.verification is not None
        return Record(
            product=self.product,
            requirements=self.requirements,
            interfaces=self.interfaces,
            assembly=self.assembly,
            bom=self.bom,
            verification=self.verification,
            parts=self.parts,
            decisions=self.decisions,
            manufacturing=self.manufacturing,
            guidelines=self.guidelines,
            policy=self.policy,
            trials=self.trials,
        )


# --- validation -----------------------------------------------------------------------------------------


def check_document(spec: DocumentSpec, data: Any) -> None:
    """Raise RecordSchemaError when `data` (a document's JSON, or the rows of a CSV file) breaks its
    contract; for product.yaml, RecordVersionError first when its record_version is not this release's."""
    if spec == documents.PRODUCT:
        check_version(spec.path, data)
    if spec.format == "csv":
        found = _row_violations(spec.contract, data)
    else:
        found = contracts.violations(spec.contract, data)
    if found:
        raise RecordSchemaError(spec.path, found)


def _row_violations(contract: str, rows: Any) -> list[ContractViolation]:
    if not isinstance(rows, list):
        return [ContractViolation(contracts.schema_id(contract), "", "", "rows must be a list")]
    found = []
    for index, row in enumerate(rows):
        for violation in contracts.violations(contract, row):
            found.append(
                ContractViolation(
                    violation.schema_id,
                    f"/{index}{violation.pointer}",
                    violation.schema_path,
                    violation.message,
                )
            )
    return found


def check_version(path: str, product: Any) -> None:
    found = product.get("record_version") if isinstance(product, dict) else None
    if isinstance(found, bool) or found != RECORD_VERSION:
        raise RecordVersionError(path, found)


def _check_decision_name(path: str, slug: str) -> None:
    if DECISION_FILE.fullmatch(f"DR-000-{slug}.md") is None:
        raise RecordReadError(
            path, f"slug {slug!r} is not lowercase words joined by -", code="decision.file_name"
        )


def _decision_front(path: str, data: Any) -> Any:
    found = contracts.violations(documents.DECISION_CONTRACT, data)
    if found:
        raise RecordSchemaError(path, found)
    return _model(path, documents.DECISION_CONTRACT, DecisionFrontMatter, data).root


def _model(path: str, contract: str, model: type[pydantic.BaseModel], data: Any, pointer: str = "") -> Any:
    """`data`, which meets its contract, as the contract's generated model. A model that refuses it anyway is
    a schema error of the file, not a crash."""
    try:
        return model.model_validate(data)
    except pydantic.ValidationError as error:
        schema_id = contracts.schema_id(contract)
        found = [
            ContractViolation(schema_id, pointer + _pointer(item["loc"]), "", item["msg"])
            for item in error.errors()
        ]
        raise RecordSchemaError(path, found) from error


def _pointer(parts: tuple[str | int, ...]) -> str:
    return "".join("/" + str(part).replace("~", "~0").replace("/", "~1") for part in parts)


# --- reading -----------------------------------------------------------------------------------------


_READ_CHUNK = 1024 * 1024  # the most one os-level read of a bounded file asks for


def _bounded_bytes(file: Path, path: str, limit: WorkLimit | None) -> bytes:
    """The bytes of `file`, refused past `limit` with RecordTooLargeError, by `bounded_read`."""
    with file.open("rb", buffering=0) as stream:
        return bounded_read(stream, path, limit)


def bounded_read(stream: io.FileIO, path: str, limit: WorkLimit | None) -> bytes:
    """The bytes of the open, unbuffered `stream`, refused past `limit` with RecordTooLargeError: early on the
    open file's size, then on the read itself. It asks for at most one byte past the limit in all, so a file
    that grows after the size check, or whose size is reported short, is never read further. With no limit, the
    whole file."""
    if limit is None:
        return stream.readall()
    if os.fstat(stream.fileno()).st_size > limit.value:
        raise RecordTooLargeError(path, limit)
    chunks: list[bytes] = []
    budget = limit.value + 1
    while budget > 0 and (chunk := stream.read(min(budget, _READ_CHUNK))):
        chunks.append(chunk)
        budget -= len(chunk)
    if budget <= 0:
        raise RecordTooLargeError(path, limit)
    return b"".join(chunks)


def _read_failure(failure: OSError) -> str:
    """A fixed message with the errno's symbolic name: the system's own text can name a host path."""
    name = errno.errorcode.get(failure.errno) if failure.errno is not None else None
    return f"cannot be read: the system refused it ({name})" if name else "cannot be read"


def _decoded(path: str, data: bytes) -> str:
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as error:
        raise RecordReadError(path, f"cannot read: {str(error)[:200]}") from error


def read_text(root: Path, path: str) -> str:
    """The file's text with its line endings as written; past the file's `byte_limit`, RecordTooLargeError."""
    return _bounded_text(root, path, byte_limit(path))


def byte_limit(path: str) -> WorkLimit:
    """The byte bound FR-041 sets on the record file at `path`: the matrix's, the BOM's, or a record YAML
    document's."""
    if path == documents.VERIFICATION.path:
        return MAX_MATRIX_BYTES
    if path == documents.BOM.path:
        return MAX_BOM_BYTES
    return MAX_DOCUMENT_BYTES


def _bounded_text(root: Path, path: str, limit: WorkLimit) -> str:
    try:
        data = _bounded_bytes(root / path, path, limit)
    except FileNotFoundError:
        raise RecordMissingError(path) from None
    except OSError as failure:
        raise RecordReadError(path, _read_failure(failure)) from None
    return _decoded(path, data)


def decoded_text(path: str, data: bytes) -> str:
    """The text of the record file `path` from `data`, its bytes as a caller's confined read gave them."""
    return _decoded(path, data)


def _optional_text(root: Path, path: str) -> str | None:
    """The text of an optional file, None when it is absent. STUB(bhn-cisl): the read still follows a link and
    opens a special file, as read_text does."""
    try:
        data = _bounded_bytes(root / path, path, byte_limit(path))
    except FileNotFoundError:
        return None
    except OSError as failure:
        raise RecordReadError(path, _read_failure(failure)) from None
    return _decoded(path, data)


def _parse(spec: DocumentSpec, text: str) -> Any:
    try:
        if spec.format == "csv":
            return parse_csv(text, contracts.schema(spec.contract), max_rows=MAX_BOM_ROWS.value)
        return parse_yaml(text, record_yaml_bounds())
    except TooLarge as refusal:
        limit = MAX_BOM_ROWS if refusal.bound == "max_rows" else _yaml_limit(refusal.bound)
        raise RecordTooLargeError(spec.path, limit) from None
    except FormatError as error:
        raise RecordReadError(spec.path, str(error)) from error


def read_document(root: Path, spec: DocumentSpec) -> Any:
    """One document as its model (a CSV file as a list of row models), checked against its contract;
    product.yaml also against the record version."""
    return document_from_text(spec, read_text(root, spec.path))


def document_from_text(spec: DocumentSpec, text: str) -> Any:
    """The document `text` (read from, or upgraded from, a file) as its model, checked as read_document does."""
    if spec == documents.VERIFICATION:
        matrix, errors = matrix_from_text(text)
        if errors:
            raise errors[0]
        return [row.model for row in matrix.rows if row.model is not None]
    data = _parse(spec, text)
    check_document(spec, data)
    if spec.format == "csv":
        return [
            _model(spec.path, spec.contract, spec.model, row, f"/{index}") for index, row in enumerate(data)
        ]
    return _model(spec.path, spec.contract, spec.model, data)


VERIFICATION_COLUMNS = tuple(field.alias or name for name, field in VerificationRow.model_fields.items())


def matrix_from_text(text: str) -> tuple[VerificationMatrix, list[RecordError]]:
    """verification.csv read by header name, and every fault met: one per header fault, one per row with the
    wrong number of fields, and the contract violations of each other row. Only unreadable CSV text raises, and a
    text past MAX_MATRIX_BYTES or MAX_MATRIX_ROWS, with RecordTooLargeError before any row is checked."""
    spec = documents.VERIFICATION
    if len(text.encode("utf-8", "surrogatepass")) > MAX_MATRIX_BYTES.value:
        raise RecordTooLargeError(spec.path, MAX_MATRIX_BYTES)
    schema = contracts.schema(spec.contract)
    try:
        table = parse_csv_by_header(text, schema, VERIFICATION_COLUMNS, max_rows=MAX_MATRIX_ROWS.value)
    except TooLarge:
        raise RecordTooLargeError(spec.path, MAX_MATRIX_ROWS) from None
    except FormatError as error:
        raise RecordReadError(spec.path, str(error)) from error
    errors = _column_errors(table)
    rows = []
    for index, row in enumerate(table.rows):
        rows.append(_matrix_row(index, row, table, errors))
    return VerificationMatrix(table.missing, table.unknown, table.duplicated, tuple(rows)), errors


PLAIN_HEADER_NAME = re.compile(r"[A-Za-z0-9_. -]{1,40}")


def _header_label(table: KeyedCsv, name: str) -> str:
    """How a finding names an unknown header name: the name itself when it is short and plain, otherwise its
    1-based position, so a finding never echoes a path, an escape or a long text from the file."""
    if PLAIN_HEADER_NAME.fullmatch(name):
        return name
    return f"column {table.header.index(name) + 1}"


def _column_errors(table: KeyedCsv) -> list[RecordError]:
    path = documents.VERIFICATION.path
    columns = ", ".join(VERIFICATION_COLUMNS)
    return [
        *(RecordColumnError(path, name, f"the required column {name} is missing") for name in table.missing),
        *(
            RecordColumnError(path, label, f"{label} is no verification matrix column; they are {columns}")
            for label in (_header_label(table, name) for name in table.unknown)
        ),
        *(
            RecordColumnError(
                path, name, f"the column {name} is named more than once, so its cells are ambiguous"
            )
            for name in table.duplicated
        ),
    ]


def _matrix_row(index: int, row: KeyedRow, table: KeyedCsv, errors: list[RecordError]) -> MatrixRow:
    """The row, with its faults added to `errors`. A row with the wrong number of fields has that one fault and
    shows the rules no cell, since which field is which is unknown. Every other row shows the rules only the
    cells that meet the row contract, so a rule never quotes a cell the contract refused."""
    spec = documents.VERIFICATION
    if row.width != len(table.header):
        errors.append(RecordRowWidthError(spec.path, index, row.line, row.width, len(table.header)))
        return MatrixRow(index, row.line, {}, frozenset(), None)
    found = _matrix_violations(row.cells, table)
    kept = [violation for violation in found if not _header_caused(violation, table)]
    model = None
    if kept:
        shown: list[ContractViolation] = [_value_free(index, violation, row.cells) for violation in kept]
        errors.append(RecordSchemaError(spec.path, shown))
    elif not found:
        try:
            model = _model(spec.path, spec.contract, VerificationRow, row.cells, f"/{index}")
        except RecordSchemaError as error:
            errors.append(error)
    faulty = frozenset(column for violation in kept if (column := _column(violation.pointer)) is not None)
    cells = {name: cell for name, cell in row.cells.items() if name not in faulty}
    return MatrixRow(index, row.line, cells, faulty, model)


def _matrix_violations(cells: dict[str, Any], table: KeyedCsv) -> list[ContractViolation]:
    """The row's contract violations, with each column the header lacks or names twice stated as null: it meets
    `required`, so the row contract doesn't repeat the header's fault, and its own violations are the header's.
    A blank optional cell, read as null, is left out: the contract counts it as absent, so a not_applicable row
    with a blank reason and decision lacks both rather than holding a decision of the wrong type."""
    required = contracts.schema(documents.VERIFICATION.contract)["required"]
    stated = {name: cell for name, cell in cells.items() if cell is not None or name in required}
    return contracts.violations(
        documents.VERIFICATION.contract, stated | dict.fromkeys(table.missing + table.duplicated)
    )


def _header_caused(violation: ContractViolation, table: KeyedCsv) -> bool:
    """Whether a column the header lacks or names twice causes `violation`: it is in that column, or it is on the
    whole row and its rule names that column, as a not_applicable row's reason-or-decision rule does. A whole-row
    `required` violation never is: such a column is stated as null, which meets `required`."""
    unusable = {*table.missing, *table.duplicated}
    column = _column(violation.pointer)
    if column is not None:
        return column in unusable
    rule = _rule(violation.schema_path)
    return not violation.schema_path.endswith("/required") and bool(_named_columns(rule) & unusable)


def _column(at: str) -> str | None:
    """The column a row pointer such as /criteria is in; None for the whole row."""
    return at.split("/")[1] if at else None


def _rule(schema_path: str) -> Any:
    """The part of the verification-row schema at `schema_path`; None when the path leads elsewhere."""
    resource, _, fragment = schema_path.partition("#")
    if resource != contracts.schema_id(documents.VERIFICATION.contract):
        return None
    node: Any = contracts.schema(documents.VERIFICATION.contract)
    for part in fragment.split("/")[1:]:
        key = part.replace("~1", "/").replace("~0", "~")
        node = node[int(key)] if isinstance(node, list) else node.get(key)
    return node


def _named_columns(rule: Any) -> set[str]:
    """The columns a schema rule names in its `properties` or `required`, at any depth."""
    if isinstance(rule, list):
        return set().union(*(_named_columns(item) for item in rule))
    if not isinstance(rule, dict):
        return set()
    named = set(rule.get("properties", {})) | set(rule.get("required", []))
    return named.union(*(_named_columns(value) for value in rule.values()))


def _value_free(index: int, violation: ContractViolation, cells: dict[str, Any]) -> ValueFreeViolation:
    """`violation` at its row, with a message that quotes no cell: the column it is in, or for a `required` rule
    the column the row lacks. The schema location names the rule."""
    column = _column(violation.pointer)
    if column is not None:
        message = f"the {column} cell breaks the row contract"
    elif violation.schema_path.endswith("/required"):
        required = _rule(violation.schema_path) or []
        lacking = [
            name for name in required if cells.get(name) is None and violation.message.startswith(f"'{name}'")
        ]
        message = f"the row lacks its {lacking[0]}" if lacking else "the row lacks a column its result needs"
    else:
        message = "the row breaks the row contract"
    return ValueFreeViolation(
        violation.schema_id, f"/{index}{violation.pointer}", violation.schema_path, message
    )


def read_decision(root: Path, file_name: str) -> Decision:
    _decision_match(file_name)  # a misnamed file is refused before it is read
    return decision_from_text(file_name, read_text(root, documents.decision_path(file_name)))


def _decision_match(file_name: str) -> re.Match[str]:
    """The name match of the decision file `file_name`, refused unless it is named DR-###-<slug>.md."""
    match = DECISION_FILE.fullmatch(file_name)
    if match is None:
        path = documents.decision_path(file_name)
        raise RecordReadError(path, "a decision record is named DR-###-<slug>.md", code="decision.file_name")
    return match


def decision_from_text(file_name: str, text: str) -> Decision:
    """The decision file `file_name` from `text` (its bytes as a caller's confined read gave them), checked as
    read_decision checks a file."""
    match = _decision_match(file_name)
    path = documents.decision_path(file_name)
    try:
        front, body = split_front_matter(text, record_yaml_bounds())
    except TooLarge as refusal:
        raise RecordTooLargeError(path, _yaml_limit(refusal.bound)) from None
    except FormatError as error:
        raise RecordReadError(path, str(error)) from error
    decision = Decision(slug=match["slug"], front=_decision_front(path, front), body=body)
    if decision.id != match["id"]:
        raise RecordReadError(
            path, f"front matter id {decision.id} does not match the file name", code="decision.id_mismatch"
        )
    return decision


def _misnamed_part(name: str, pn: str, names: list[str]) -> RecordReadError:
    """The error for parts/<name>/part.yaml whose PN is not its directory name; a PN another directory also
    holds is a duplicate."""
    path = documents.part(name).path
    others = [documents.part(other).path for other in names if other != name]
    if others:
        return RecordReadError(path, f"PN {pn} is also the PN of {', '.join(others)}", code="part.duplicate")
    return RecordReadError(path, f"directory name does not match PN {pn}", code="part.directory_mismatch")


def _scan(root: Path, directory: Path, pattern: str) -> list[Path]:
    """The files under `directory` that match `pattern`, in name order, without OS and tool junk."""
    return sorted(path for path in directory.glob(pattern) if not is_junk(path.relative_to(root)))


def _part_folders(root: Path, directory: Path, limit: int) -> list[str] | None:
    """The names of the folders in `directory`, without OS and tool junk, in name order: the ones the reader
    looks for a part.yaml in. None once the scan meets a folder past `limit`, which it doesn't read past. A
    directory that can't be listed holds none."""
    names: list[str] = []
    try:
        with os.scandir(directory) as entries:
            for entry in entries:
                if is_junk(Path(entry.path).relative_to(root)) or not entry.is_dir():
                    continue
                if len(names) >= limit:
                    return None
                names.append(entry.name)
    except OSError:
        return []
    return sorted(names)


class _Reader:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.read = RecordRead()

    def keep(self, error: RecordError) -> None:
        """Keep `error`; one past a work bound also names its path in `refused_paths`."""
        self.read.errors.append(error)
        if isinstance(error, RecordTooLargeError):
            self.read.refused_paths.add(error.path)

    def attempt(self, spec: DocumentSpec) -> Any:
        try:
            return read_document(self.root, spec)
        except RecordError as error:
            self.keep(error)
            return None

    def optional(self, spec: DocumentSpec) -> Any:
        """An optional document: None when it is absent. A file the system refuses to read gives a fixed
        message with the errno's name, never its own text, which can name a host path."""
        try:
            text = _optional_text(self.root, spec.path)
            return None if text is None else document_from_text(spec, text)
        except RecordError as error:
            self.keep(error)
            return None

    def verification(self) -> None:
        """The matrix, every row of it, and its faults; the strict rows only when it has no fault."""
        try:
            matrix, errors = matrix_from_text(read_text(self.root, documents.VERIFICATION.path))
        except RecordError as error:
            self.keep(error)
            return
        self.read.errors.extend(errors)
        self.read.matrix = matrix
        if not errors:
            self.read.verification = [row.model for row in matrix.rows if row.model is not None]

    def parts(self) -> None:
        directory = self.root / documents.PARTS_DIR
        if not directory.is_dir():
            self.read.errors.append(RecordMissingError(documents.PARTS_DIR, "parts directory is missing"))
            return
        names = _part_folders(self.root, directory, MAX_PART_FOLDERS.value)
        if names is None:
            self.keep(RecordTooLargeError(documents.PARTS_DIR, MAX_PART_FOLDERS))
            self.read.parts_too_large = True
            return
        found: dict[str, list[str]] = {}
        for name in names:
            part = self._part(name)
            if part is not None:
                found.setdefault(part.pn, []).append(name)
                if part.pn == name:
                    self.read.parts[name] = part
        for pn, names_of_pn in found.items():
            for name in names_of_pn:
                if name != pn:
                    self.read.errors.append(_misnamed_part(name, pn, names_of_pn))

    def _part(self, name: str) -> Part | None:
        """The part record in the part folder `name`; None when the folder has no part.yaml or it doesn't read. A
        part.yaml past its byte, depth or alias bound puts `name` in `refused_parts`."""
        spec = documents.part(name)
        try:
            text = _optional_text(self.root, spec.path)
            return None if text is None else document_from_text(spec, text)
        except RecordError as error:
            self.keep(error)
            if isinstance(error, RecordTooLargeError):
                self.read.refused_parts.add(name)
        return None

    def decisions(self) -> None:
        directory = self.root / documents.DECISIONS_DIR
        names = [path.name for path in _scan(self.root, directory, "DR-*.md")] if directory.is_dir() else []
        for file_name in names:
            try:
                decision = read_decision(self.root, file_name)
            except RecordError as error:
                self.keep(error)
                if (candidate := DECISION_ID.match(file_name)) is not None:
                    self.read.unreadable_decisions.add(candidate[0])
                    if isinstance(error, RecordTooLargeError):
                        self.read.refused_decisions.add(candidate[0])
                continue
            if decision.id in self.read.decisions:
                other = self.read.decisions[decision.id].file_name
                self.read.errors.append(
                    RecordReadError(
                        documents.decision_path(file_name),
                        f"{decision.id} is also the id of {other}",
                        code="decision.duplicate",
                    )
                )
                continue
            self.read.decisions[decision.id] = decision

    def manufacturing(self) -> None:
        for name in MANUFACTURING_DOCUMENTS:
            document = self.optional(documents.manufacturing(name))
            if document is not None:
                self.read.manufacturing[name] = document
        directory = self.root / documents.GUIDELINES_DIR
        for path in _scan(self.root, directory, "*.yaml") if directory.is_dir() else []:
            document = self.attempt(documents.guideline(path.stem))
            if document is not None:
                self.read.guidelines[path.stem] = document


def read_record(root: Path) -> RecordRead:
    """Every record document under `root/design` that reads and meets its contract, and every error met."""
    reader = _Reader(root)
    read = reader.read
    read.product = reader.attempt(documents.PRODUCT)
    read.requirements = reader.attempt(documents.REQUIREMENTS)
    read.interfaces = reader.attempt(documents.INTERFACES)
    read.assembly = reader.attempt(documents.ASSEMBLY)
    read.bom = reader.attempt(documents.BOM)
    reader.verification()
    read.policy = reader.optional(documents.POLICY)
    read.trials = reader.optional(documents.TRIALS)
    reader.parts()
    reader.decisions()
    reader.manufacturing()
    return read


def load_record(root: Path) -> Record:
    """The record of the project at `root`; raises the first RecordError (record_version problems first)."""
    if not (root / documents.DESIGN).is_dir():
        raise RecordMissingError(documents.DESIGN, "the project has no design/ directory")
    return read_record(root).record()


# --- writing -----------------------------------------------------------------------------------------


def _as_data(spec: DocumentSpec, document: Document) -> Any:
    if isinstance(document, list):
        return [as_json(row) for row in document]
    return as_json(document)


def _on_disk(root: Path, spec: DocumentSpec) -> Any:
    """What the file at `spec` states now, or None if it is absent or unreadable. The matrix is read by header
    name, so a file in another column order or with a byte-order mark that states the same rows is unchanged.
    design/trials.yaml is read only by `_refuse_past_bounds`, which refuses it past a work bound; it is never compared,
    so it always reaches save_document_text's no-follow walk. A file past a work bound is not absent: its
    RecordTooLargeError is raised, so a save never replaces a file it couldn't read."""
    if spec == documents.TRIALS:  # STUB(bhn-cisl): a guarded read lets trials compare as every document does
        _preflight_existing(root, spec)
        return None
    try:
        if spec == documents.VERIFICATION:
            matrix, errors = matrix_from_text(read_text(root, spec.path))
            return None if errors else [as_json(row.model) for row in matrix.rows if row.model is not None]
        return _parse(spec, read_text(root, spec.path))
    except RecordTooLargeError:
        raise
    except RecordError:
        return None


def _past_row_bounds(spec: DocumentSpec, text: str) -> None:
    """RecordTooLargeError when `text`, which is within its byte bound, is past a row, depth or alias bound. Any
    other fault of the text is not this check's: the contract checks name it."""
    try:
        if spec == documents.VERIFICATION:
            matrix_from_text(text)
        else:
            _parse(spec, text)
    except RecordTooLargeError:
        raise
    except RecordError:
        return


def _check_publishable(path: str, text: str, spec: DocumentSpec | None = None) -> None:
    """Refuse a `text` that the next read of `path` would refuse: past its byte bound with RecordTooLargeError,
    and, given its `spec`, on any error the reader raises when it reads `text` back. A save never writes a file
    it can't read back, since that leaves the record stuck."""
    limit = byte_limit(path)
    if len(text.encode("utf-8", "surrogatepass")) > limit.value:
        raise RecordTooLargeError(path, limit)
    if spec is not None:
        document_from_text(spec, text)


def _checked(spec: DocumentSpec, document: Document) -> Any:
    """`document` as data, after the checks that read no file: its contract, for a part that its directory
    is its PN, and for a CSV file that its rows render under its columns."""
    data = _as_data(spec, document)
    check_document(spec, data)
    if spec.model is Part and spec != documents.part(data["PN"]):
        message = f"PN {data['PN']} is saved as {spec.path}; a part directory is named after its PN"
        raise RecordError(spec.path, message, code="part.directory_mismatch")
    if spec.format != "yaml":
        _csv_text(spec, data)
    return data


def _csv_text(spec: DocumentSpec, data: Any) -> str:
    try:
        return render_csv(data, contracts.schema(spec.contract))
    except FormatError as error:
        raise RecordError(spec.path, str(error), code="record.csv_columns") from error


def _render(root: Path, spec: DocumentSpec, document: Document) -> str | None:
    """The new text of `spec`'s file, after `_checked`; None when the file already states it."""
    data = _checked(spec, document)
    current = _on_disk(root, spec)
    if current is not None and same(data, current):
        return None
    text = render_yaml(ordered_like(data, current)) if spec.format == "yaml" else _csv_text(spec, data)
    _check_publishable(spec.path, text, spec)
    return text


def _check_one_file_per_decision(root: Path, key: str, path: str) -> None:
    """Refuse to write `path` beside another DR file of the same id: renaming one is not a save."""
    directory = root / documents.DECISIONS_DIR
    others = sorted(
        other.name
        for other in (directory.glob(f"{key}-*.md") if directory.is_dir() else [])
        if DECISION_FILE.fullmatch(other.name) and documents.decision_path(other.name) != path
    )
    if others:
        message = f"{key} is also the id of {others[0]}; a slug changes by renaming that file, not by a save"
        raise RecordError(path, message, code="decision.duplicate")


def _checked_decision(key: str, decision: Decision) -> tuple[str, Any]:
    """The decision file's path and front matter as data, after checking its file name, its front matter and
    that its id is `key`. Reads no file."""
    path = documents.decision_path(f"{key}-{decision.slug}.md")
    _check_decision_name(path, decision.slug)
    front = as_json(decision.front)
    _decision_front(path, front)
    if front["id"] != key:
        message = f"front matter id {front['id']} is saved as {key}"
        raise RecordError(path, message, code="decision.id_mismatch")
    return path, front


def render_new_decision(decision: Decision) -> tuple[str, str]:
    """The path and text of a new decision file, after the checks of its file name and front matter. It reads
    no file: whether a file already holds the id is the caller's check, through a reader of its own."""
    path, front = _checked_decision(str(as_json(decision.front).get("id", "")), decision)
    return path, join_front_matter(front, decision.body)


def _render_decision(root: Path, key: str, decision: Decision) -> tuple[str, str | None]:
    """The decision file's path and new text (None when unchanged), after checking its front matter, that
    its id is `key`, the id the record holds it under, and that no other file holds that id. It compares with
    and merges into the file already at its path."""
    path, front = _checked_decision(key, decision)
    _check_one_file_per_decision(root, key, path)
    try:
        current_front, current_body = split_front_matter(read_text(root, path), record_yaml_bounds())
    except TooLarge as refusal:  # a file past a work bound is not absent, so it is never replaced
        raise RecordTooLargeError(path, _yaml_limit(refusal.bound)) from None
    except RecordTooLargeError:
        raise
    except (RecordError, FormatError):
        current_front, current_body = None, None
    if current_body == decision.body and same(front, current_front):
        return path, None
    text = join_front_matter(ordered_like(front, current_front), decision.body)
    _check_publishable(path, text)
    try:
        split_front_matter(text, record_yaml_bounds())
    except TooLarge as refusal:
        raise RecordTooLargeError(path, _yaml_limit(refusal.bound)) from None
    except FormatError as error:
        raise RecordReadError(path, str(error)) from error
    return path, text


def _record_documents(record: Record) -> list[tuple[DocumentSpec, Document]]:
    found: list[tuple[DocumentSpec, Document]] = [
        (documents.PRODUCT, record.product),
        (documents.REQUIREMENTS, record.requirements),
        (documents.INTERFACES, record.interfaces),
        (documents.ASSEMBLY, record.assembly),
        (documents.BOM, list(record.bom)),
        (documents.VERIFICATION, list(record.verification)),
    ]
    if record.policy is not None:
        found.append((documents.POLICY, record.policy))
    if record.trials is not None:
        found.append((documents.TRIALS, record.trials))
    found.extend((documents.manufacturing(name), document) for name, document in record.manufacturing.items())
    found.extend((documents.guideline(stem), document) for stem, document in record.guidelines.items())
    return found


def _record_files(root: Path, record: Record) -> list[tuple[str, str | None]]:
    files = [(spec.path, _render(root, spec, document)) for spec, document in _record_documents(record)]
    parts = [(documents.part(pn), part) for pn, part in record.parts.items()]
    files.extend((spec.path, _render(root, spec, part)) for spec, part in parts)
    files.extend(_render_decision(root, key, decision) for key, decision in record.decisions.items())
    return files


def _check_record(record: Record) -> None:
    """Every check of `save_record` that reads no file: each document's contract, each part's directory and
    each decision's file name, front matter and id."""
    for spec, document in _record_documents(record):
        _checked(spec, document)
    for pn, part in record.parts.items():
        _checked(documents.part(pn), part)
    for key, decision in record.decisions.items():
        _checked_decision(key, decision)


def _replace(root: Path, path: str, text: str) -> None:
    """Replace the file at `path` by `text`, through the no-follow write of `save_document_text` and under the
    choke point. A caller that writes a flow effect target holds `flow_lock`."""
    if path == documents.TRIALS.path:  # STUB(bhn-cisl): every document's preflight of its work bounds
        _save_text(root, documents.TRIALS, text)
        return
    with walk_to(root, path) as walk, ancestry.mutating(walk.held):
        _replace_through(list(walk.fds), list(walk.folders), walk.name, path, text)


def save_document(root: Path, spec: DocumentSpec, document: Document) -> None:
    """Write one YAML document or the rows of one CSV file, after the checks `save_record` makes of it. The
    checks that read no file come first, so a document that breaks its contract creates nothing. A flow effect
    target is then rendered and replaced under the flow lock, because rendering reads the live file: that
    creates the project folder and `.benchhand/flow/.lock` when missing."""
    _checked(spec, document)
    if _is_flow_effect_target(spec.path):
        _make_project(root)
    with _flow_locked(root, spec.path):
        text = _render(root, spec, document)
        if text is not None:
            _replace(root, spec.path, text)


def save_document_text(root: Path, spec: DocumentSpec, text: str) -> None:
    """Write `text` as `spec`'s file, after checking it as `read_document` does, so a text that breaks its
    contract is refused before any file is touched (FR-007). The text is written as it is, so its comments,
    key order and flow style stay.

    The file is reached from `root` one folder at a time without following a link, missing folders are
    created, and it is written through those folder handles: a private temporary file in its folder, flushed
    to disk, then renamed over it (FR-080). A link at any part, a target that is not a regular file or absent,
    or a folder no longer where the walk found it gives `record.path_refused`, and nothing outside `root` is
    read or changed. A replaced file keeps its permissions; a new one gets `NEW_DOCUMENT_MODE`."""
    _plain_parts(spec.path)
    _check_publishable(spec.path, text)
    document_from_text(spec, text)
    try:
        with _flow_locked(root, spec.path):
            _save_text(root, spec, text)
    except OSError as failure:  # the lock's folders, reached as the file's are
        raise RecordError(spec.path, _write_failure(failure)) from None


def _save_text(root: Path, spec: DocumentSpec, text: str) -> None:
    """`save_document_text`'s no-follow write, for a caller that holds the lock the file needs. The file it
    replaces is checked against the work bounds first, through the held folders."""
    try:
        with walk_to(root, spec.path) as walk:
            _refuse_past_bounds(list(walk.fds), list(walk.folders), walk.name, spec)
            with ancestry.mutating(walk.held):
                _replace_through(list(walk.fds), list(walk.folders), walk.name, spec.path, text)
    except OSError as failure:
        raise RecordError(spec.path, _write_failure(failure)) from None


# --- the flow write boundary's lock (spec 001, FR-061) ------------------------------------------------------
# A save of a file the flow write boundary also writes holds the boundary's flock from before it renders the
# file, or checks a decision id, through the replace, so between benchhand writers the boundary's hash check
# and its swap, and a save's checks and its replace, are each one critical section.

FLOW_FOLDER_MODE = 0o700  # .benchhand/flow/ is machine data of this user only
FLOW_LOCK_PATH = ProjectLayout(Path("/")).flow_lock.relative_to("/").as_posix()
# the record documents a flow write may change as its effect, besides its decision file (spec 001, FR-061)
FLOW_EFFECT_DOCUMENTS = frozenset({documents.PRODUCT.path, documents.POLICY.path, documents.TRIALS.path})


def _is_flow_effect_target(path: str) -> bool:
    return path in FLOW_EFFECT_DOCUMENTS or path.startswith(f"{documents.DECISIONS_DIR}/")


@contextlib.contextmanager
def flow_lock(root: Path | ancestry.Held) -> Iterator[None]:
    """Hold the exclusive flock on `.benchhand/flow/.lock`, waiting for it. `root` is the project folder's
    path or its chain from `/`, already held. The file is reached without following a link and created when
    missing, under the choke point; it names no owner and is never removed (spec 003, FR-070).

    Before it waits for the lock, the writer holds its intent: an exclusive flock on its handle of the flow
    folder, kept until it releases the lock. A reader passes that fence before it takes the lock shared
    (`flow_read_lock`), so once a writer waits, no new reader joins the ones it waits for."""
    with walk_to(root, FLOW_LOCK_PATH) as walk:
        with ancestry.mutating(walk.held):
            os.fchmod(walk.folder, FLOW_FOLDER_MODE)
        with fd_fence(walk.folder), file_fence(walk.held, walk.name):
            yield


def _flow_locked(root: Path, path: str) -> contextlib.AbstractContextManager[None]:
    return flow_lock(root) if _is_flow_effect_target(path) else contextlib.nullcontext()


@contextlib.contextmanager
def flow_read_lock(root: Path | ancestry.Held) -> Iterator[bool]:
    """Hold the flock on `.benchhand/flow/.lock` shared, waiting for it, and give True; give False, holding
    nothing, when the fence or a folder of its path is absent. A reader's lock: it creates nothing, changes no
    mode and opens the fence read-only, so a read-only project reads. Every writer holds `flow_lock`.

    The reader first waits out a writer that holds its intent on the flow folder, and holds nothing of that
    fence while it reads, so it yields to a writer that waits and never keeps one from declaring its intent.
    A caller never takes it again, or takes `flow_lock`, while it holds it: a writer that declared its intent
    in between would wait for this read while this read waits for it."""
    with contextlib.ExitStack() as stack:
        try:
            walk = stack.enter_context(walk_to(root, FLOW_LOCK_PATH, create=False))
        except FileNotFoundError:  # a folder of the fence's path is absent: no writer has run
            yield False
            return
        pass_fence(walk.folder)
        yield stack.enter_context(shared_file_fence(walk.folder, walk.name))


# --- no-follow containment (FR-080) -----------------------------------------------------------------------
# STUB(bhn-cisl): storage/paths.py's SafeRoot replaces this walk; the tests of save_document_text stay. The
# ancestry part is enforced here already: the walk starts from `/` (`ancestry.open_folder`) and every folder it
# makes, and every write through it, runs under `ancestry.mutating`.
# Every folder is held open and is checked to be still linked by name from the root down; the module
# docstring states the limit of that check.

NEW_DOCUMENT_MODE = 0o644  # a record file is text the project shares, like a file git checks out
_NEW_FOLDER = 0o755  # a folder the walk makes; not 0777, which a umask of 002 would leave group-writable
_PRIVATE_MODE = 0o600  # the temporary file, whatever the umask, until it is renamed into place
_FOLDER = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
_TEMPORARY = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC
# what a no-follow open of a folder that is a link gives: ELOOP (Linux), ENOTDIR (macOS), EMLINK (FreeBSD)
_LINK_ERRNOS = frozenset({errno.ELOOP, errno.ENOTDIR, errno.EMLINK})
_NOT_REGULAR = "is a symbolic link or not a regular file"


@dataclass(frozen=True)
class FolderWalk:
    """The folders from the root down to a file's folder, each held open, reached without following a link.
    STUB(bhn-cisl): storage/paths.py's SafeRoot replaces it."""

    fds: tuple[int, ...]  # the root, then each folder of `folders`
    folders: tuple[str, ...]
    name: str  # the file's name in the last folder
    path: str
    above: ancestry.Above  # the folders from `/` down to the root's parent, held while the walk is

    @property
    def folder(self) -> int:
        return self.fds[-1]

    @property
    def held(self) -> ancestry.Held:
        """Every folder from `/` down to the file's folder, for `ancestry.mutating`."""
        return self.above.join(self.fds, self.folders)

    def check_still_placed(self) -> None:
        _check_still_placed(list(self.fds), list(self.folders), self.path)


@contextlib.contextmanager
def walk_to(root: Path | ancestry.Held, path: str, *, create: bool = True) -> Iterator[FolderWalk]:
    """The folders of the project-relative `path` below `root`, opened one at a time without following a link.
    `root` is the project folder's path, reached from `/` (`ancestry.open_folder`), or its chain already held,
    which the walk borrows and so leaves open. A missing folder is created, 0755 before the umask, under the
    choke point, or with `create` off gives `FileNotFoundError`. A link at any folder gives `record.path_refused`,
    and a folder another local user could change, met by the walk or by a write in its body under
    `ancestry.mutating`, gives `storage.ancestry_unprotected`. Every handle the walk opens is closed on exit."""
    *folders, name = _plain_parts(path)
    if isinstance(root, Path):
        anchor: ancestry.Held | None = ancestry.open_folder(root)
        start = anchor
    else:
        anchor, start = None, root
    above = start.above()
    fds: list[int] = []
    try:
        fds.append(os.dup(start.fd))
        for index, folder in enumerate(folders):
            fds.append(_walk_into(above.join(tuple(fds), tuple(folders[:index])), folder, path, create))
        yield FolderWalk(tuple(fds), tuple(folders), name, path, above)
    except ancestry.Breach as breach:
        raise _breach_error(path, breach) from None
    finally:
        for fd in fds:
            os.close(fd)
        if anchor is not None:
            anchor.close()


def _breach_error(path: str, breach: ancestry.Breach) -> RecordError:
    """The `RecordError` of a breach the choke point raised: `record.path_refused` for a held folder moved, else
    its own code, `storage.ancestry_unprotected`, each with a fixed message that names no host path."""
    if breach.code is not None:
        return AncestryUnprotectedError(path, ancestry.describe(breach, "project folder"))
    if breach.above:
        shown = "a folder above the project folder"
    else:
        shown = "/".join(breach.parts) or "the project folder"
    return _path_refused(path, f"{shown} {breach.why}")


def _walk_into(held: ancestry.Held, folder: str, path: str, create: bool) -> int:
    """The next folder of `walk_to`, below the chain `held`; made when missing with `create`."""
    shown = "/".join((*held.names[held.anchor :], folder))
    if create:
        with ancestry.mutating(held):
            return _enter_folder(held.fd, folder, path, shown)
    fd = _open_folder(held.fd, folder, path, shown)
    if fd is None:
        raise FileNotFoundError(errno.ENOENT, "a folder of the path is missing")
    return fd


def _make_project(root: Path) -> None:
    """The project folder at `root` and every missing folder above it, made from `/` under the choke point."""
    ancestry.open_folder(root, make=ancestry.make_folder).close()


def _make_folders(root: Path, folder: str) -> None:
    """Every missing folder of the project-relative `folder`, made by `walk_to`'s walk."""
    with walk_to(root, f"{folder}/{_ANY_NAME}"):
        pass


_ANY_NAME = "entry"  # `walk_to` takes a file's path; `_make_folders` names a file it never opens


def _write_failure(failure: OSError) -> str:
    """A fixed message with the errno's symbolic name: the system's own text can name a host path."""
    name = errno.errorcode.get(failure.errno) if failure.errno is not None else None
    return f"cannot be written: the system refused it ({name})" if name else "cannot be written"


def _path_refused(path: str, message: str) -> RecordError:
    return RecordError(path, message, code="record.path_refused")


def _plain_parts(path: str) -> list[str]:
    """The parts of a document path. A DocumentSpec path is built by code, and a finding can't locate one with
    an empty, . or .. part, so such a path is a programming error, not a finding."""
    parts = path.split("/")
    if any(part in ("", ".", "..") or "\0" in part for part in parts):
        raise ValueError("a document path is relative, with no empty, . or .. part")
    return parts


def _open_folder(parent: int, name: str, path: str, shown: str) -> int | None:
    """The folder `name` below `parent`, opened without following a link; None when it does not exist."""
    try:
        return os.open(name, _FOLDER, dir_fd=parent)
    except FileNotFoundError:
        return None
    except OSError as failure:
        if failure.errno in _LINK_ERRNOS:
            raise _path_refused(path, f"{shown} is a symbolic link or not a folder") from None
        raise


def _enter_folder(parent: int, name: str, path: str, shown: str) -> int:
    """The folder `name` below `parent`, created when missing, opened without following a link."""
    fd = _open_folder(parent, name, path, shown)
    if fd is None:
        try:
            os.mkdir(name, _NEW_FOLDER, dir_fd=parent)
        except FileExistsError:
            pass  # made since the open looked; it is opened next
        fd = _open_folder(parent, name, path, shown)
    if fd is None:
        raise _path_refused(path, f"{shown} was removed while it was opened")
    return fd


def _target_mode(folder: int, name: str, path: str) -> int | None:
    """The permissions of the regular file `name` in `folder`, None when it is absent; refused otherwise."""
    try:
        status = os.stat(name, dir_fd=folder, follow_symlinks=False)
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(status.st_mode):
        raise _path_refused(path, "is a symbolic link or not a regular file")
    return stat.S_IMODE(status.st_mode)


def _check_still_placed(fds: list[int], folders: list[str], path: str) -> None:
    """Refuse when a folder held open is no longer the one its name in the folder before it points at, from
    the root down: one swapped for a link, or one moved away."""
    for index, (parent, name, held) in enumerate(zip(fds[:-1], folders, fds[1:], strict=True)):
        try:
            placed = os.stat(name, dir_fd=parent, follow_symlinks=False)
        except FileNotFoundError:
            placed = None
        opened = os.fstat(held)
        if placed is None or (placed.st_dev, placed.st_ino) != (opened.st_dev, opened.st_ino):
            shown = "/".join(folders[: index + 1])
            raise _path_refused(path, f"{shown} was moved or replaced while the file was written")


def _create_temporary(folder: int, name: str) -> tuple[str, int]:
    """A new, private file in `folder`, beside `name`: its name and its open handle."""
    temporary = f".{name}.{secrets.token_hex(8)}.tmp"
    return temporary, os.open(temporary, _TEMPORARY, _PRIVATE_MODE, dir_fd=folder)


def _write_private(fd: int, text: str) -> None:
    """Write `text` to the temporary file `fd`, which stays readable by its owner only."""
    os.fchmod(fd, _PRIVATE_MODE)
    data = memoryview(text.encode("utf-8"))
    while data:
        data = data[os.write(fd, data) :]


def _refuse_past_bounds(fds: list[int], folders: list[str], name: str, spec: DocumentSpec) -> None:
    """Preflight of the file `name` in the last folder of `fds`, before anything is replaced: RecordTooLargeError
    when it is past a work bound, so a save never replaces a file it couldn't read. The held folders are checked to
    be still under the root first, and only then is the file opened, without following a link, and found regular
    on the open descriptor. An absent file, or one this user may not read, is replaceable as it always was."""
    _check_still_placed(fds, folders, spec.path)
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK, dir_fd=fds[-1])
    except (FileNotFoundError, PermissionError):
        return
    except OSError as failure:
        if failure.errno in _LINK_ERRNOS | {errno.ENXIO}:
            raise _path_refused(spec.path, _NOT_REGULAR) from None
        raise
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise _path_refused(spec.path, _NOT_REGULAR)
        stream = os.fdopen(fd, "rb", buffering=0)
    except BaseException:
        os.close(fd)
        raise
    with stream:
        data = bounded_read(stream, spec.path, byte_limit(spec.path))
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return
    _past_row_bounds(spec, text)


def _preflight_existing(root: Path, spec: DocumentSpec) -> None:
    """`_refuse_past_bounds` for the file at `spec` as `save_record` meets it before its first replacement, walking
    from `root` without following a link and without creating a folder."""
    *folders, name = _plain_parts(spec.path)
    fds: list[int] = []
    try:
        fds.append(os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC))
        for index, folder in enumerate(folders):
            held = _open_folder(fds[-1], folder, spec.path, "/".join(folders[: index + 1]))
            if held is None:
                return
            fds.append(held)
        _refuse_past_bounds(fds, folders, name, spec)
    except OSError as failure:
        raise RecordError(spec.path, _read_failure(failure)) from None
    finally:
        for fd in fds:
            os.close(fd)


def _replace_through(fds: list[int], folders: list[str], name: str, path: str, text: str) -> None:
    """Replace `name` in the last folder of `fds` by `text`, through a temporary file and a rename. The file it
    replaces was checked before the save's first replacement; only the replacement text is checked here."""
    folder = fds[-1]
    mode = _target_mode(folder, name, path)
    _check_still_placed(fds, folders, path)
    temporary, fd = _create_temporary(folder, name)
    try:
        _write_private(fd, text)
        _check_still_placed(fds, folders, path)
        _target_mode(folder, name, path)
        os.fchmod(fd, NEW_DOCUMENT_MODE if mode is None else mode)
        os.fsync(fd)
        os.rename(temporary, name, src_dir_fd=folder, dst_dir_fd=folder)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(temporary, dir_fd=folder)
        raise
    finally:
        os.close(fd)
    os.fsync(folder)


def _flow_locked_save(root: Path) -> contextlib.AbstractContextManager[None]:
    """The flow lock a save holds from its checks that read live files through its last replace. It creates
    the project folder and `.benchhand/flow/.lock` when missing: a flock needs a file, and taking it after
    those checks would let a flow write publish the id they found free. STUB(bhn-cisl): the lock and the saves
    reach the project from `/` once each (the ancestry part is enforced here); storage/paths.py's SafeRoot gives
    them one handle (spec 003, FR-063)."""
    _make_project(root)
    return flow_lock(root)


def save_decision(root: Path, decision: Decision) -> None:
    """Write one decision record file. Its file name, front matter and id are checked first, which creates
    nothing; then, under the flow lock, that no other file holds its id, and the replace (`_flow_locked_save`
    says what the lock creates)."""
    key = str(as_json(decision.front).get("id", ""))
    _checked_decision(key, decision)
    with _flow_locked_save(root):
        path, text = _render_decision(root, key, decision)
        if text is not None:
            _replace(root, path, text)


def save_record(root: Path, record: Record) -> None:
    """Write every document of `record` under `root/design`. Every document is checked first, so a violation
    leaves every file as it was. Files the record does not hold are left alone; nothing is deleted. The checks
    that read no file come first and create nothing; the ones that read live files (whether a file already
    states its document, and that no other file holds a decision's id) and the replaces run under the flow
    lock, as the record holds flow effect targets (`_flow_locked_save` says what the lock creates)."""
    _check_record(record)
    with _flow_locked_save(root):
        files = _record_files(root, record)
        _make_folders(root, documents.PARTS_DIR)
        for path, text in files:
            if text is not None:
                _replace(root, path, text)
