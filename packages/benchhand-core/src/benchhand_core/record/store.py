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
FR-080 asks that containment hold "while they use the file"; a process of the same user that moves an
already-open folder out of the root between those checks is outside the single-user threat model of spec
003's FR-063. The checks are the cooperative bound: they narrow that gap and do not close it.

Every store write is one `RecordTransaction` (spec 005, FR-006, FR-080, FR-081; data-model.md, Record transaction):
`save_record`, `save_document`, `save_document_text` and `save_decision` each run their checks and write their
files through one. The decisions this module takes where the spec leaves them open:

- **Where it lives.** Here, in the store: the transaction reuses the store's no-follow walk, its replace path and
  its bounded reads, which a second module would have to import back from this one.
- **Lock order.** A transaction whose targets include a flow effect target (`_is_flow_effect_target`: product.yaml,
  policy.yaml, trials.yaml or a file in decisions/), or that allocates a decision id, first takes spec 001's
  `.benchhand/flow/.lock` (`flow_lock`), waiting for it, as every save did before. Then it takes
  `.benchhand/record-txn/lock` without waiting; a held lock refuses with `record.busy`. Always in that order, never
  the reverse (bhn-6rao, for spec 012's FR-005): a writer only waits while it holds no record transaction lock.
  A transaction that needs no flow lock takes the record transaction lock alone, so live contention, a lock
  another writer holds, is `record.busy` before it waits for anything. A journal it then finds, with that lock
  its own, no live writer holds: since restoring it may replace a flow effect target, it releases the lock and
  takes both again, the flow lock first, and never nests the flow lock inside the other. Spec 001's write
  boundary, holding the flow lock, settles a journal first (`settle_journal`): it takes the record transaction
  lock without waiting too, so a live writer that holds it gives the boundary `record.busy` at once and nothing
  is published; with the lock free it restores, and refuses its publication when the journal can't be restored.
- **The next store open.** The store has no open object, so a write is the open: each transaction, under its
  locks and before its own work, settles what an earlier one left. It restores a journal's earlier bytes and
  reports `record.transaction_recovered` (info) in its `recovered` findings, which every save returns; `recover`
  does only that. A journal that can't be read, parsed, checked against its sizes and digests, or restored is
  never treated as absent: it refuses the write, and every later one, with `record.transaction_unrecoverable`.
- **Readers.** A reader takes no lock, needs no write access, creates nothing and never restores (FR-081). It
  can't tell a live writer's journal from one a killed writer left without taking the lock, so `read_record`
  reports any journal it finds when it starts as `record.transaction_open`: an open or interrupted transaction,
  either way not a committed state. A read that sees the generation or the journal change from its first file to
  its last reads once more, and on a second change reports `record.read_inconsistent`. Each is a
  `RecordTransactionError` alone in `RecordRead.errors`, with no document: `load_record` raises it, and
  `validate()` reports its findings alone, so the record is never reported valid.
- **The journal format** is this module's private recovery state, not a wire shape, so it has no contract:
  `journal/manifest.json` lists each target's record path with the size and sha256 of its earlier bytes (both null
  for an absent target), and `journal/<n>` holds the earlier bytes of the n-th entry. It is written in a
  `.journal-*` folder, flushed, and renamed to `journal`; it is deleted by a rename to `.discard-*`. Both
  leftovers are cleared by the next writer. `.benchhand/record-txn/` is recovery state, never a cache (plan M17).
- **Targets** are record files under design/. A folder a transaction created stays when it rolls back; every file it
  created is removed. Every folder a write creates, on the journal's side or a target's, has its parent flushed
  as it is made (`_enter_folder`). A folder a killed writer made may not be on disk even though the next writer
  finds it, so every transaction also flushes the journal's whole folder chain, the project folder, `.benchhand/`
  and `record-txn/`, before the first target is replaced, and each target's chain above its own folder, which its
  replace flushes, before the journal is deleted (`_flush_chain`).
- **The project folder.** Before its transaction, every save flushes each folder from the top of the project's file
  system down to the project folder, and makes any that is missing in place (`_anchor_project`). The proof
  `.benchhand/anchored` records the proven ancestry, each folder's device and inode from that top down, and is
  written under the record transaction lock, which also clears a dead writer's temporaries, once the transaction
  has checked the project folder is still the one the walk proved. The top is one it can prove: a mount that shows
  its file system from its root, or a btrfs subvolume from its own (`subvol=`), on Linux (`/proc/self/mountinfo`);
  on macOS, the Data volume's root for a folder a firmlink leads to (`/usr/share/firmlinks`), else the highest
  folder on the same device. A folder the user can search but not read is skipped only when the project folder
  holds a proof whose ancestry is the chain found now (PR #184 review r7, ruling D; ruling B; bhn-9qao r2 review).
- **Journal bounds.** `JournalLimits` carries `record.max_journal_entries` and `record.max_journal_bytes` in
  force. A caller that resolved them, from the user's and the project's files, passes `JournalLimits.resolved`;
  without one, every transaction, recovery included, and the boundary's settle of a journal take them from the
  project's own benchhand.toml (`journal_limits`, through `config.resolve_limits`, where a project may lower them
  and never raise them), and refuse when that file can't be read. The entry bound is checked before any earlier
  bytes are read, and the bytes left of the byte bound before each target is read, by the size of its no-follow
  handle. Recovery reads a journal within the same bounds.
- **Decision ids.** `next_decision_id` is the project's one allocator, which spec 001's write boundary and
  `allocate_decision_id` both call under the flow lock: the next free `DR-###` past every id a decision file
  starts with and every commit of the write boundary, so neither writer reuses an id the other published.
- **Stated limit.** The guarantees above hold between cooperating benchhand writers, which take these locks.
  A direct edit of a record file, or another process of the same user that replaces a folder of a target's or
  the journal's path while a transaction holds it, is outside them: such a process is outside the single-user
  threat model of spec 003's FR-063, and the no-follow walk and its re-checks narrow that gap without closing it.
"""

from __future__ import annotations

import contextlib
import errno
import hashlib
import io
import json
import os
import re
import secrets
import stat
import sys
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from types import TracebackType
from typing import Any

import pydantic
from benchhand_contracts import ContractViolation
from benchhand_contracts.base import ContractModel

from benchhand_core.config.limits import REGISTRY, ResolvedLimits, resolve_limits
from benchhand_core.config.load import (
    CONFIG_FILE,
    ConfigLayer,
    ConfigPaths,
    LoadedConfig,
    load_config,
)
from benchhand_core.record import contracts, documents
from benchhand_core.record.documents import DocumentSpec
from benchhand_core.record.errors import (
    RECORD_VERSION,
    RecordColumnError,
    RecordError,
    RecordMissingError,
    RecordReadError,
    RecordRowWidthError,
    RecordSchemaError,
    RecordTooLargeError,
    RecordTransactionError,
    RecordVersionError,
    ValueFreeViolation,
    WorkLimit,
)
from benchhand_core.record.finding import Finding, Severity, info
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
from benchhand_core.storage.fences import (
    FenceNotRegularError,
    fd_fence,
    file_fence,
    pass_fence,
    shared_file_fence,
)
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
    """Every record document under `root/design` that reads and meets its contract, and every error met, all of one
    committed state (FR-081): read once more when the transaction state changed from its first file to its last,
    and given up on the second change. A transaction open when a pass starts, a second change, or a transaction
    state that can't be read gives one `RecordTransactionError` and no document. It takes no lock and writes
    nothing."""
    try:
        for _ in range(READ_PASSES):
            before = _settled_state(root)
            read = _read_once(root)
            if _transaction_state(root) == before:
                return read
    except RecordTransactionError as refusal:
        return RecordRead(errors=[refusal])
    message = "the record changed twice while it was read, so no one state of it was read"
    return RecordRead(errors=[RecordTransactionError(TXN_GENERATION, message, code=READ_INCONSISTENT)])


def _read_once(root: Path) -> RecordRead:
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


def _record_paths(record: Record) -> list[str]:
    """The path of every file `save_record` may write for `record`, the transaction's targets."""
    paths = [spec.path for spec, _ in _record_documents(record)]
    paths.extend(documents.part(pn).path for pn in record.parts)
    paths.extend(
        documents.decision_path(f"{key}-{decision.slug}.md") for key, decision in record.decisions.items()
    )
    return paths


def save_document(
    root: Path, spec: DocumentSpec, document: Document, *, limits: JournalLimits | None = None
) -> list[Finding]:
    """Write one YAML document or the rows of one CSV file, after the checks `save_record` makes of it, as one
    `RecordTransaction`, and give what its start recovered. The checks that read no file come first, so a document
    that breaks its contract creates nothing. The document is then rendered under the transaction's locks, because
    rendering reads the live file: the save creates the project folder, and the locks their lock files, when
    missing."""
    _checked(spec, document)
    anchor = _anchor_project(root)  # STUB(bhn-cisl): follows a link
    with RecordTransaction(root, targets=[spec.path], limits=limits, anchor=anchor) as transaction:
        text = _render(root, spec, document)
        if text is not None:
            transaction.write(spec.path, text)
    return transaction.recovered


def save_document_text(
    root: Path, spec: DocumentSpec, text: str, *, limits: JournalLimits | None = None
) -> list[Finding]:
    """Write `text` as `spec`'s file, after checking it as `read_document` does, so a text that breaks its
    contract is refused before any file is touched (FR-007), and give what the transaction's start recovered. The
    text is written as it is, so its comments, key order and flow style stay.

    The file is reached from `root` one folder at a time without following a link, missing folders are
    created, and it is written through those folder handles: a private temporary file in its folder, flushed
    to disk, then renamed over it (FR-080). A link at any part, a target that is not a regular file or absent,
    or a folder no longer where the walk found it gives `record.path_refused`, and nothing outside `root` is
    read or changed. A replaced file keeps its permissions; a new one gets `NEW_DOCUMENT_MODE`. The file it
    replaces is checked against the work bounds first, under the transaction's locks."""
    _plain_parts(spec.path)
    _check_publishable(spec.path, text)
    document_from_text(spec, text)
    anchor = _anchor_project(root, create=False)  # STUB(bhn-cisl): follows a link
    with RecordTransaction(root, targets=[spec.path], limits=limits, anchor=anchor) as transaction:
        _preflight_existing(root, spec)
        transaction.write(spec.path, text)
    return transaction.recovered


# --- the flow write boundary's lock (spec 001, FR-061) ------------------------------------------------------
# A save of a file the flow write boundary also writes holds the boundary's flock from before it renders the
# file, or checks a decision id, through the replace, so between benchhand writers the boundary's hash check
# and its swap, and a save's checks and its replace, are each one critical section. The save's
# RecordTransaction takes it (`_writer_locks`).

FLOW_FOLDER_MODE = 0o700  # .benchhand/flow/ is machine data of this user only
FLOW_LOCK_PATH = ProjectLayout(Path("/")).flow_lock.relative_to("/").as_posix()
# the record documents a flow write may change as its effect, besides its decision file (spec 001, FR-061)
FLOW_EFFECT_DOCUMENTS = frozenset({documents.PRODUCT.path, documents.POLICY.path, documents.TRIALS.path})


def _is_flow_effect_target(path: str) -> bool:
    return path in FLOW_EFFECT_DOCUMENTS or path.startswith(f"{documents.DECISIONS_DIR}/")


@contextlib.contextmanager
def flow_lock(root: Path | int) -> Iterator[None]:
    """Hold the exclusive flock on `.benchhand/flow/.lock`, waiting for it. `root` is the project folder's
    path or a handle to it already open. The file is reached without following a link and created when
    missing; it names no owner and is never removed (spec 003, FR-070).

    Before it waits for the lock, the writer holds its intent: an exclusive flock on its handle of the flow
    folder, kept until it releases the lock. A reader passes that fence before it takes the lock shared
    (`flow_read_lock`), so once a writer waits, no new reader joins the ones it waits for."""
    with walk_to(root, FLOW_LOCK_PATH) as walk:
        os.fchmod(walk.folder, FLOW_FOLDER_MODE)
        with fd_fence(walk.folder), file_fence(walk.folder, walk.name):
            yield


@contextlib.contextmanager
def flow_read_lock(root: Path | int) -> Iterator[bool]:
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
# STUB(bhn-cisl): storage/paths.py's SafeRoot replaces this walk; the tests of save_document_text stay.
# Every folder is held open and is checked to be still linked by name from the root down; the module
# docstring states the limit of that check.

NEW_DOCUMENT_MODE = 0o644  # a record file is text the project shares, like a file git checks out
_PRIVATE_MODE = 0o600  # the temporary file, whatever the umask, until it is renamed into place
_FOLDER = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
_ROOT = os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC  # the project folder itself, opened by the caller's path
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

    @property
    def folder(self) -> int:
        return self.fds[-1]

    def check_still_placed(self) -> None:
        _check_still_placed(list(self.fds), list(self.folders), self.path)


@contextlib.contextmanager
def walk_to(root: Path | int, path: str, *, create: bool = True) -> Iterator[FolderWalk]:
    """The folders of the project-relative `path` below `root`, opened one at a time without following a link.
    `root` is the project folder's path, or a handle to it already open, which the walk duplicates and so
    leaves open. A missing folder is created, or with `create` off gives `FileNotFoundError`. A link at any
    folder gives `record.path_refused`. Every handle the walk opens is closed on exit."""
    *folders, name = _plain_parts(path)
    fds: list[int] = []
    try:
        fds.append(os.dup(root) if isinstance(root, int) else os.open(root, _ROOT))
        for index, folder in enumerate(folders):
            shown = "/".join(folders[: index + 1])
            opened = _enter_folder if create else _open_folder
            fd = opened(fds[-1], folder, path, shown)
            if fd is None:
                raise FileNotFoundError(errno.ENOENT, "a folder of the path is missing")
            fds.append(fd)
        yield FolderWalk(tuple(fds), tuple(folders), name, path)
    finally:
        for fd in fds:
            os.close(fd)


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
    """The folder `name` below `parent`, created when missing, opened without following a link. A folder it
    creates is linked durably: `parent` is flushed before it returns, so a file the caller then renames into the
    new folder, or a journal that lists one, never outlives the folder's own entry across a power loss."""
    fd = _open_folder(parent, name, path, shown)
    if fd is None:
        created = True
        try:
            os.mkdir(name, dir_fd=parent)
        except FileExistsError:  # another writer made it first, and links it
            created = False
        if created:
            os.fsync(parent)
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


def _write_private(fd: int, text: str | bytes) -> None:
    """Write `text` (as UTF-8 when it is text) to the temporary file `fd`, which stays readable by its owner only."""
    os.fchmod(fd, _PRIVATE_MODE)
    data = memoryview(text.encode("utf-8") if isinstance(text, str) else text)
    while data:
        data = data[os.write(fd, data) :]


def _open_regular(folder: int, name: str, path: str) -> io.FileIO | None:
    """The file `name` in `folder` opened for reading, None when it is absent: opened once without following a
    link and without blocking, and found regular on that handle. A link or a file that isn't regular gives
    `record.path_refused` before any read; any other refusal of the system is raised as it is."""
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK, dir_fd=folder)
    except FileNotFoundError:
        return None
    except OSError as failure:
        if failure.errno in _LINK_ERRNOS | {errno.ENXIO}:
            raise _path_refused(path, _NOT_REGULAR) from None
        raise
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise _path_refused(path, _NOT_REGULAR)
        return os.fdopen(fd, "rb", buffering=0)
    except BaseException:
        os.close(fd)
        raise


def _read_regular(folder: int, name: str, path: str, limit: WorkLimit) -> bytes | None:
    """The bytes of the file `name` in `folder`, None when it is absent, opened as `_open_regular` opens it and
    read through that handle within `limit` (RecordTooLargeError past it)."""
    stream = _open_regular(folder, name, path)
    if stream is None:
        return None
    with stream:
        return bounded_read(stream, path, limit)


def _refuse_past_bounds(fds: list[int], folders: list[str], name: str, spec: DocumentSpec) -> None:
    """Preflight of the file `name` in the last folder of `fds`, before anything is replaced: RecordTooLargeError
    when it is past a work bound, so a save never replaces a file it couldn't read. The held folders are checked to
    be still under the root first, and only then is the file read (`_read_regular`). An absent file, or one this
    user may not read, is replaceable as it always was."""
    _check_still_placed(fds, folders, spec.path)
    try:
        data = _read_regular(fds[-1], name, spec.path, byte_limit(spec.path))
    except PermissionError:
        return
    if data is None:
        return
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


def _replace_through(fds: list[int], folders: list[str], name: str, path: str, text: str | bytes) -> None:
    """Replace `name` in the last folder of `fds` by `text`, through a temporary file and a rename. The file it
    replaces was checked before the save's first replacement; only the replacement text is checked here. A
    restore passes the earlier bytes as they were."""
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
        _renamed(folder, temporary, name)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(temporary, dir_fd=folder)
        raise
    finally:
        os.close(fd)


def _renamed(folder: int, source: str, destination: str) -> None:
    """Rename `source` to `destination` in `folder`, then flush `folder`: the one rename of the journal lifecycle,
    so a target, the generation, the journal or its discard is on disk under its new name before any step that
    depends on it runs (PR #184 review r4, sweep (a))."""
    os.rename(source, destination, src_dir_fd=folder, dst_dir_fd=folder)
    os.fsync(folder)


def save_decision(root: Path, decision: Decision, *, limits: JournalLimits | None = None) -> list[Finding]:
    """Write one decision record file as one `RecordTransaction`, and give what its start recovered. Its file
    name, front matter and id are checked first, which creates nothing; then, under the transaction's locks, the
    flow lock first, that no other file holds its id, and the write. `limits` are the journal's effective bounds
    (`JournalLimits`), the registry defaults when not given."""
    key = str(as_json(decision.front).get("id", ""))
    target, _ = _checked_decision(key, decision)
    anchor = _anchor_project(root)  # STUB(bhn-cisl): follows a link
    with RecordTransaction(root, targets=[target], limits=limits, anchor=anchor) as transaction:
        path, text = _render_decision(root, key, decision)
        if text is not None:
            transaction.write(path, text)
    return transaction.recovered


def save_record(root: Path, record: Record, *, limits: JournalLimits | None = None) -> list[Finding]:
    """Write every document of `record` under `root/design` as one `RecordTransaction`, and give what its start
    recovered. Every document is checked first, so a violation leaves every file as it was. Files the record does
    not hold are left alone; nothing is deleted. The checks that read no file come first and create nothing; the
    ones that read live files (whether a file already states its document, that no other file holds a
    decision's id, and that the next read of each new text would accept it) run under the transaction's locks,
    the flow lock first, before its first write. A failure in any write restores every earlier byte and removes
    every file the save created (FR-006). Every folder it creates is linked durably (`_enter_folder`)."""
    _check_record(record)
    anchor = _anchor_project(root)  # STUB(bhn-cisl): follows a link
    with RecordTransaction(root, targets=_record_paths(record), limits=limits, anchor=anchor) as transaction:
        files = _record_files(root, record)
        _make_folder(root, documents.PARTS_DIR)
        for path, text in files:
            if text is not None:
                transaction.write(path, text)
    return transaction.recovered


def _make_folder(root: Path, path: str) -> None:
    """The folder at the project-relative `path` and every folder above it, created when missing without
    following a link, each new one linked durably (`_enter_folder`)."""
    try:
        with walk_to(root, path) as walk:
            os.close(_enter_folder(walk.folder, walk.name, path, path))
    except OSError as failure:
        raise RecordError(path, _write_failure(failure)) from None


_UNREADABLE = frozenset({errno.EACCES, errno.EPERM})  # a folder the user can search but not read
_MACHINE = ProjectLayout(Path("/")).machine.name
_ANCHORED = "anchored"
"""The proof, in the project folder's own `.benchhand/`, that a save flushed every folder from the top of the
project's file system down to the project folder (`_anchor_project`): the proven ancestry, each folder's device
and inode from the top down to the project folder, and its own inode (`_proof_text`), so a copy of it, or a
project moved since, is no proof."""
_PROOF_LIMIT = 1 << 16  # bytes a proof can hold; a longer one is no proof, and every save then proves again
_PROOF_HEAD = re.compile(r"benchhand anchored 2 ([0-9a-f]{16}) ([0-9]+)")
_PROOF_LINK = re.compile(r"([0-9]+) ([0-9]+) ([0-9a-f]{16})")
_PLATFORM = sys.platform
_MOUNTINFO = "/proc/self/mountinfo"  # Linux: each mount, its root in its file system, and where it is mounted
_FDINFO = "/proc/self/fdinfo"  # Linux: each open handle's mount id
_FIRMLINKS = (
    "/usr/share/firmlinks"  # macOS: each firmlink, a tab, and its target below the Data volume's root
)
_DATA_ROOT = "/System/Volumes/Data"  # macOS: where the Data volume, which firmlinks lead to, is mounted
_ESCAPES = {b"040": b" ", b"011": b"\t", b"012": b"\n", b"134": b"\\"}  # the kernel's escapes in mountinfo
_NO_PROJECT = "cannot be written: the project folder is missing, and a text save doesn't make it"
_REPLACED = (
    "cannot be written: the project folder was moved or replaced while the save started; retry the save"
)
_UNREADABLE_FOLDER = (
    "cannot be written: a folder above the project folder can't be read to save it to disk ({name}); make that "
    "folder readable once and retry, or, for a new folder that was never used, remove it and retry"
)
_UNPROVEN_TOP = (
    "benchhand can't confirm this folder's ancestors are saved; the project is inside a bind mount or an "
    "unreadable mount root"
)

type _Link = tuple[int, int, str]  # a folder of the chain: its device, its inode and its name


@dataclass(frozen=True)
class _Top:
    """The first folder of a save's walk, whether it is provably the top of its file system, and `walked`, the
    nearest folder that exists as the walk reaches it from the top (a macOS firmlink leads to the Data volume)."""

    folder: Path
    walked: Path
    proven: bool
    failure: OSError | None = None  # why it isn't, when the system said


@dataclass(frozen=True)
class _Mount:
    """One line of `/proc/self/mountinfo`: the device, the folder of the file system the mount shows at its mount
    point (`/` unless it is a bind mount of a subtree or a btrfs subvolume), the mount point, the file system's
    type and its super options."""

    device: tuple[int, int]
    root: bytes
    point: Path
    kind: bytes
    options: tuple[bytes, ...]

    @property
    def shows_top(self) -> bool:
        """Whether the mount shows its file system from a top: its root, or a btrfs subvolume's own root, whose
        root field is the `subvol=` it was mounted with. A bind mount of a subfolder of either is no top."""
        if self.root == b"/":
            return True
        subvolumes = [option[len(b"subvol=") :] for option in self.options if option.startswith(b"subvol=")]
        return self.kind == b"btrfs" and subvolumes == [self.root]


@dataclass(frozen=True)
class _Anchor:
    """What a save's walk proved before its transaction: the project folder's device and inode, and the ancestry
    to write as its proof under the transaction's locks, None when the proof there already matches."""

    project: tuple[int, int]
    ancestry: tuple[_Link, ...] | None


def _anchor_project(root: Path, *, create: bool = True) -> _Anchor:
    """Prove every folder from the top of the project's file system down to the project folder `root` is on disk
    before the save makes or writes anything inside it: the one rule every save follows (PR #184 review r5 to r7,
    ruling D; bhn-9qao, ruling B; r2 review, F2 and F3).

    The nearest folder that exists is opened first, then every folder from the top of its file system down to it
    is flushed, top-down, before any folder is made (`_top_of`, `_flush_down`). With `create`, each missing folder
    is then made in place, its holder flushed whether this save or another writer made it (`_make_in`), and the
    project folder flushed last. Without it, a missing `root` refuses up front. The transaction then checks the
    project folder is still the one proven, and writes the proof under its locks (`_settle_anchor`).

    A folder of the walk that can't be opened for read is skipped only on EACCES or EPERM, and only when the
    project folder holds a proof whose ancestry is the chain the walk finds now (`_proof_matches`): a project, or a
    folder above it, moved since its proof was written is proven again by a walk with no skip. So a writable
    project under a folder the user can search but not read saves (spec 009, FR-011), and a folder a save made and
    couldn't flush never does, in any process, since a crash before the proof leaves none. Every other errno,
    every flush error and the flush of `root` itself refuse. A proof is written only from a provably top folder
    (`_UNPROVEN_TOP`). A refusal is a fixed message with the errno's name. STUB(bhn-cisl): the folders down to the
    nearest one that exists are opened by their paths, following a link, as `Path.mkdir` did."""
    try:
        missing: list[str] = []
        top = root
        while top.parent != top and _entry_missing(top):
            missing.append(top.name)
            top = top.parent
        if missing and not create:
            raise RecordError(documents.DESIGN, _NO_PROJECT)
        return _anchor(Path(os.path.realpath(top, strict=True)), missing[::-1])
    except OSError as failure:
        raise RecordError(documents.DESIGN, _write_failure(failure)) from None


def _anchor(folder: Path, missing: list[str]) -> _Anchor:
    """`_anchor_project` from `folder`, the nearest folder that exists, which is to hold the folders `missing`,
    each inside the one before, the last the project folder."""
    fds = [_open_nearest(folder, making=bool(missing))]
    try:
        top = _top_of(fds[0], folder)
        chain = _chain(top.folder, top.walked)
        links = [_link(os.stat(path), path.name) for path in chain[:-1]]
        links.append(_link(os.fstat(fds[0]), chain[-1].name))
        proven = not missing and _proof_matches(fds[0], links)
        if not (proven or top.proven):
            raise RecordError(documents.DESIGN, _unproven(top.failure))
        _flush_down(chain, skip=proven)
        for name in missing:
            fds.append(_make_in(fds[-1], name))
            links.append(_link(os.fstat(fds[-1]), name))
        os.fsync(fds[-1])
        project = os.fstat(fds[-1])
        return _Anchor((project.st_dev, project.st_ino), None if proven else tuple(links))
    finally:
        for fd in fds:
            os.close(fd)


def _link(found: os.stat_result, name: str) -> _Link:
    return (found.st_dev, found.st_ino, name)


def _open_nearest(folder: Path, *, making: bool) -> int:
    """`folder` opened for read. One that is to hold a new folder and can't be read refuses with the fix."""
    try:
        return os.open(folder, _ROOT)
    except OSError as failure:
        if making and failure.errno in _UNREADABLE:
            raise RecordError(documents.DESIGN, _unreadable(failure)) from None
        raise


def _flush_down(chain: list[Path], *, skip: bool) -> None:
    """Flush each folder of `chain` but the last, top-down. One that can't be opened for read is skipped only on
    EACCES or EPERM, and only when the save may `skip`; otherwise it refuses with the fix, the top one with
    `_UNPROVEN_TOP`."""
    for index, folder in enumerate(chain[:-1]):
        try:
            fd = os.open(folder, _ROOT)
        except OSError as failure:
            if failure.errno not in _UNREADABLE:
                raise
            if skip:
                continue
            message = _unproven(failure) if index == 0 else _unreadable(failure)
            raise RecordError(documents.DESIGN, message) from None
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def _chain(top: Path, folder: Path) -> list[Path]:
    """`top`, then each folder below it down to `folder`, which is inside it."""
    chain = [top]
    for part in folder.relative_to(top).parts:
        chain.append(chain[-1] / part)
    return chain


def _make_in(holder: int, name: str) -> int:
    """The folder `name` in `holder`, made when missing, opened without following a link. `holder` is flushed
    whether this save made it or another writer did first, whose folder is kept as it is."""
    with contextlib.suppress(FileExistsError):
        os.mkdir(name, dir_fd=holder)
    os.fsync(holder)
    fd = _open_folder(holder, name, documents.DESIGN, "the project folder")
    if fd is None:
        raise _path_refused(documents.DESIGN, "the project folder was removed while it was made")
    return fd


# --- the proof: `.benchhand/anchored`


def _digest(salt: bytes, name: str) -> str:
    """A folder's name in a proof: salted and hashed, so the proof names no host path."""
    return hashlib.sha256(salt + os.fsencode(name)).hexdigest()[:16]


def _proof_text(salt: bytes, proof: int, ancestry: Iterable[_Link]) -> bytes:
    """Version 2 of the proof, the file `proof`: a head line with the salt and the file's own inode, then one line
    per folder of the proven ancestry, top-down, the project folder last: its device, its inode and its name's
    digest (`_digest`)."""
    lines = [f"benchhand anchored 2 {salt.hex()} {proof}"]
    lines += [f"{device} {inode} {_digest(salt, name)}" for device, inode, name in ancestry]
    return "".join(f"{line}\n" for line in lines).encode()


def _recorded(project: int) -> tuple[bytes, list[tuple[int, int, str]]] | None:
    """The salt and the ancestry of the project folder `project`'s proof: its `.benchhand/anchored`, reached
    without following a link, a regular file that names its own inode. None for anything else."""
    try:
        machine = os.open(_MACHINE, _FOLDER, dir_fd=project)
    except OSError:
        return None
    try:
        fd = os.open(_ANCHORED, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK, dir_fd=machine)
    except OSError:
        return None
    finally:
        os.close(machine)
    try:
        found = os.fstat(fd)
        text = os.read(fd, _PROOF_LIMIT + 1) if stat.S_ISREG(found.st_mode) else b""
    except OSError:
        return None
    finally:
        os.close(fd)
    return _parsed_proof(text, found.st_ino)


def _parsed_proof(text: bytes, inode: int) -> tuple[bytes, list[tuple[int, int, str]]] | None:
    lines = text.decode("ascii", errors="replace").split("\n")
    head = _PROOF_HEAD.fullmatch(lines[0])
    if len(text) > _PROOF_LIMIT or lines[-1] != "" or head is None or head[2] != str(inode):
        return None
    ancestry = []
    for line in lines[1:-1]:
        found = _PROOF_LINK.fullmatch(line)
        if found is None:
            return None
        ancestry.append((int(found[1]), int(found[2]), found[3]))
    return bytes.fromhex(head[1]), ancestry


def _proof_matches(project: int, links: list[_Link]) -> bool:
    """Whether the project folder `project` holds a proof whose ancestry ends with the chain `links` the walk
    finds now, by device and inode, and by name below the walk's first folder, which a bind mount names its own
    way. A project folder, or a folder above it, moved or renamed since the proof was written doesn't match."""
    recorded = _recorded(project)
    if recorded is None:
        return False
    salt, ancestry = recorded
    found = os.fstat(project)
    if not ancestry or ancestry[-1][:2] != (found.st_dev, found.st_ino) or len(links) > len(ancestry):
        return False
    tail = ancestry[len(ancestry) - len(links) :]
    return all(
        (device, inode) == (was[0], was[1]) and (index == 0 or _digest(salt, name) == was[2])
        for index, ((device, inode, name), was) in enumerate(zip(links, tail, strict=True))
    )


def _settle_anchor(walk: FolderWalk, anchor: _Anchor) -> None:
    """Under the transaction's locks, before its first write: refuse when the project folder the locks opened is
    not the one the save proved (r2 review, F1), clear what a writer that died writing the proof left, and write
    the proof when the walk proved the chain (`_write_proof`). `walk` holds the project folder, then `.benchhand/`.
    Only a writer that holds the record transaction lock writes a proof, so every temporary another finds is a
    dead writer's."""
    found = os.fstat(walk.fds[0])
    if (found.st_dev, found.st_ino) != anchor.project:
        raise RecordError(documents.DESIGN, _REPLACED)
    machine = walk.fds[1]
    for name in os.listdir(machine):
        if name.startswith(f".{_ANCHORED}.") and name.endswith(".tmp"):
            with contextlib.suppress(FileNotFoundError):
                os.unlink(name, dir_fd=machine)
    if anchor.ancestry is not None:
        _write_proof(machine, anchor.ancestry)


def _same_project(root: Path, anchor: _Anchor) -> None:
    """Refuse, before the transaction takes its locks, when the project folder at `root` is no longer the one the
    save proved (r2 review, F1), so a replacement gets no lock file either."""
    try:
        found = os.stat(root)
    except OSError as failure:
        raise RecordError(documents.DESIGN, _write_failure(failure)) from None
    if (found.st_dev, found.st_ino) != anchor.project:
        raise RecordError(documents.DESIGN, _REPLACED)


def _write_proof(machine: int, ancestry: Iterable[_Link]) -> None:
    """Write the proof into the project folder's `.benchhand/`, `machine`: a flushed temporary file, renamed to
    `anchored`, then `machine` flushed. A crash before that leaves no valid proof, which only makes the next save
    flush everything again, and its temporary, which the next writer clears."""
    temporary, fd = _create_temporary(machine, _ANCHORED)
    try:
        try:
            _write_private(fd, _proof_text(secrets.token_bytes(8), os.fstat(fd).st_ino, ancestry))
            os.fsync(fd)
        finally:
            os.close(fd)
        os.rename(temporary, _ANCHORED, src_dir_fd=machine, dst_dir_fd=machine)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(temporary, dir_fd=machine)
        raise
    os.fsync(machine)


# --- the top of the project's file system


def _top_of(fd: int, folder: Path) -> _Top:
    """The top of the file system that holds `folder`, open as `fd`: on Linux, its mount point from
    `/proc/self/mountinfo` (`_mount_top`); on macOS, the Data volume's root for a folder a firmlink leads to, or
    else the highest folder above it on the same device (`_mac_top`). Elsewhere, nothing is proven."""
    if _PLATFORM.startswith("linux"):
        return _mount_top(fd, folder)
    if _PLATFORM == "darwin":
        return _mac_top(folder)
    return _Top(_device_top(folder), folder, proven=False)


def _device_top(folder: Path) -> Path:
    device = os.stat(folder).st_dev
    while folder.parent != folder and os.stat(folder.parent).st_dev == device:
        folder = folder.parent
    return folder


def _mac_top(folder: Path) -> _Top:
    """macOS: `/`, a firmlink such as `/Users` and the Data volume's root share one device, so a walk up while the
    device holds would end at the sealed system volume. A folder a firmlink (`_FIRMLINKS`) leads to is walked on
    its Data volume path, from the Data volume's root, which is the top. A firmlinks file that can't be read or
    parsed refuses the save with `_UNPROVEN_TOP`."""
    try:
        with open(_FIRMLINKS, "rb") as table:
            links = _parsed_firmlinks(table.read(_PROOF_LIMIT + 1))
    except OSError as failure:
        raise RecordError(documents.DESIGN, _unproven(failure)) from None
    if links is None:
        raise RecordError(documents.DESIGN, _UNPROVEN_TOP)
    data = Path(_DATA_ROOT)
    for link, target in links:
        if folder.is_relative_to(link):
            return _Top(data, data / target / folder.relative_to(link), proven=True)
    if folder.is_relative_to(data):
        return _Top(data, folder, proven=True)
    return _Top(_device_top(folder), folder, proven=True)


def _parsed_firmlinks(text: bytes) -> list[tuple[Path, str]] | None:
    """The lines of `/usr/share/firmlinks`, each an absolute firmlink, a tab and its target relative to the Data
    volume's root. None when the file is empty, too long, or a line isn't that."""
    lines = text.split(b"\n")
    if len(text) > _PROOF_LIMIT or lines[-1] != b"" or len(lines) < 2:
        return None
    links = []
    for line in lines[:-1]:
        link, tab, target = os.fsdecode(line).partition("\t")
        parts = Path(target).parts
        if not (tab and link.startswith("/") and parts and not target.startswith("/") and ".." not in parts):
            return None
        links.append((Path(link), target))
    return links


def _mount_top(fd: int, folder: Path) -> _Top:
    """The mount point of the mount `fd` was opened through, proven the top of its file system only when the mount
    shows that file system from a top (`_Mount.shows_top`): a bind mount of a subtree doesn't. A mount that can't
    be read, found, parsed or matched to `folder`'s device proves nothing, and the walk then goes up while the
    device holds."""
    try:
        mount = _mount_of(fd)
    except OSError as failure:
        return _Top(_device_top(folder), folder, proven=False, failure=failure)
    device = os.fstat(fd).st_dev
    if (
        mount is None
        or mount.device != (os.major(device), os.minor(device))
        or not _on(folder, mount.point, device)
    ):
        return _Top(_device_top(folder), folder, proven=False)
    return _Top(mount.point, folder, proven=mount.shows_top)


def _on(folder: Path, point: Path, device: int) -> bool:
    """Whether `folder` is `point` or inside it, and `point` is on `device`."""
    try:
        return folder.is_relative_to(point) and os.stat(point).st_dev == device
    except OSError:
        return False


def _mount_of(fd: int) -> _Mount | None:
    """The `/proc/self/mountinfo` line of the mount `fd` was opened through, by the mount id its
    `/proc/self/fdinfo` entry gives. None when either can't be parsed or no line has that id."""
    with open(f"{_FDINFO}/{fd}", "rb") as info:
        ids = [line.split()[1] for line in info if line.startswith(b"mnt_id:") and len(line.split()) == 2]
    if len(ids) != 1:
        return None
    with open(_MOUNTINFO, "rb") as mounts:
        for line in mounts:
            fields = line.split(b" ")
            if fields[:1] == ids:
                return _parsed_mount(line)
    return None


def _parsed_mount(line: bytes) -> _Mount | None:
    """A whole mountinfo line as a `_Mount`, None when it doesn't parse: ten fields or more, ending with a
    newline, the optional fields closed by `-`, then exactly the file system's type, its source and its super
    options. Its paths and options escape a space, a tab, a newline and a backslash as three octal digits; any
    other backslash fails the parse."""
    fields = line.removesuffix(b"\n").split(b" ")
    dash = fields.index(b"-", 6) if b"-" in fields[6:] else -1
    if not line.endswith(b"\n") or dash < 0 or len(fields) != dash + 4 or not fields[dash + 1]:
        return None
    major, colon, minor = fields[2].partition(b":")
    if not (fields[0].isdigit() and fields[1].isdigit() and colon and major.isdigit() and minor.isdigit()):
        return None
    root, point, kind = (_unescaped(field) for field in (fields[3], fields[4], fields[dash + 1]))
    options = [_unescaped(option) for option in fields[dash + 3].split(b",")]
    if root is None or point is None or kind is None or None in options:
        return None
    if not (root.startswith(b"/") and point.startswith(b"/")):
        return None
    return _Mount(
        (int(major), int(minor)), root, Path(os.fsdecode(point)), kind, tuple(filter(None, options))
    )


def _unescaped(field: bytes) -> bytes | None:
    """`field` with the kernel's four escapes decoded; None when any other backslash is in it."""
    first, *rest = field.split(b"\\")
    decoded = [first]
    for part in rest:
        if part[:3] not in _ESCAPES:
            return None
        decoded += [_ESCAPES[part[:3]], part[3:]]
    return b"".join(decoded)


def _unreadable(failure: OSError) -> str:
    return _UNREADABLE_FOLDER.format(name=errno.errorcode.get(failure.errno or 0, "unknown"))


def _unproven(failure: OSError | None) -> str:
    name = errno.errorcode.get(failure.errno or 0) if failure is not None else None
    return f"{_UNPROVEN_TOP} ({name})" if name else _UNPROVEN_TOP


def _entry_missing(path: Path) -> bool:
    """Whether `path` has no directory entry, which only `lstat`'s ENOENT proves."""
    try:
        os.lstat(path)
    except FileNotFoundError:
        return True
    return False


def recover(root: Path, *, limits: JournalLimits | None = None) -> list[Finding]:
    """Open the store for writing and write nothing: settle what an interrupted transaction left, as every write
    does first, and give `record.transaction_recovered` when it restored one. It refuses, as every write then
    does, with `record.transaction_unrecoverable` when the journal can't be restored."""
    with RecordTransaction(root, limits=limits) as transaction:
        pass
    return transaction.recovered


# --- the record transaction (spec 005, FR-006, FR-080, FR-081) ----------------------------------------------
# The module docstring states the design: the lock order, what the next store open is, and what a reader reports.

TXN_FOLDER = f"{ProjectLayout(Path('/')).machine.relative_to('/').as_posix()}/record-txn"
TXN_LOCK = f"{TXN_FOLDER}/lock"
TXN_GENERATION = f"{TXN_FOLDER}/generation"
TXN_JOURNAL = f"{TXN_FOLDER}/journal"
TXN_FOLDER_MODE = 0o700  # recovery state of this user only
FLOW_COMMITS = ProjectLayout(Path("/")).flow_commit("DR-001").parent.relative_to("/").as_posix()

BUSY = "record.busy"
TRANSACTION_OPEN = "record.transaction_open"
TRANSACTION_RECOVERED = "record.transaction_recovered"
TRANSACTION_UNRECOVERABLE = "record.transaction_unrecoverable"
READ_INCONSISTENT = "record.read_inconsistent"

# The journal's bounds (ADR-0024): one save of the largest record the read bounds allow stays well inside each.
MAX_JOURNAL_ENTRIES = _work_limit("record.max_journal_entries", "entries")
MAX_JOURNAL_BYTES = _work_limit("record.max_journal_bytes", "bytes")
_GENERATION_LIMIT = WorkLimit("record.txn_generation_bytes", 32, "bytes")  # the counter's own format
READ_PASSES = 2  # a read, and the one more FR-081 allows when a transaction starts or commits during it

_LOCK_NAME = "lock"
_GENERATION_NAME = "generation"
_JOURNAL_NAME = "journal"
_MANIFEST_NAME = "manifest.json"
_STAGING_PREFIX = ".journal-"  # a journal being written; no target is touched until it is named `journal`
_DISCARD_PREFIX = ".discard-"  # a settled journal, renamed away in one step, then removed
_JOURNAL_FORMAT = "benchhand.record-txn.journal/1"
_GENERATION_TEXT = re.compile(rb"[0-9]{1,20}\n")
_SHA256_HEX = re.compile(r"[0-9a-f]{64}")
_DECISION_ONLY = re.compile(r"DR-[0-9]{3}")
_LAST_DECISION = 999

Earlier = tuple[
    str, bytes | None
]  # a target's record path, and its bytes before the transaction (None: absent)


@dataclass(frozen=True)
class JournalLimits:
    """The journal's two bounds in force for one command (ADR-0024; spec 009, FR-072 to FR-074): `entries`,
    `record.max_journal_entries`, and `total_bytes`, `record.max_journal_bytes`. `resolved` takes them from the
    loaded files and `config.resolve_limits`, where a project's file may lower each and never raise it, and refuses
    when they can't be known; `default` gives the registry defaults, read at each call."""

    entries: WorkLimit
    total_bytes: WorkLimit

    @classmethod
    def default(cls) -> JournalLimits:
        return cls(MAX_JOURNAL_ENTRIES, MAX_JOURNAL_BYTES)

    @classmethod
    def resolved(cls, loaded: LoadedConfig[Any], limits: ResolvedLimits) -> JournalLimits:
        """The effective bounds of `limits`, the values `resolve_limits` gave from the default, the layers of
        `loaded` and the command line. It fails closed, for the store and every caller that holds the user's file
        alike: a file of `loaded` that exists and gave no layer, or a journal bound that can't be applied
        (`journal_settings_refusal`), refuses with the loader's or the resolver's own finding, naming only the file,
        so no bound a file may have lowered is taken as its default (PR #184 review r5, P1)."""
        refusal = journal_settings_refusal(loaded, limits)
        if refusal is not None:
            raise RecordError(CONFIG_FILE, refusal.message, code=refusal.code)
        entries, total = (
            limits.values[limit.name].value for limit in (MAX_JOURNAL_ENTRIES, MAX_JOURNAL_BYTES)
        )
        return cls(
            WorkLimit(MAX_JOURNAL_ENTRIES.name, entries, MAX_JOURNAL_ENTRIES.counted),
            WorkLimit(MAX_JOURNAL_BYTES.name, total, MAX_JOURNAL_BYTES.counted),
        )


def journal_limits(root: Path) -> JournalLimits:
    """The journal's bounds in force for the project at `root` when a caller gives none: the registry defaults,
    lowered by the project's own benchhand.toml (`config.resolve_limits`; a project may lower each and never raise
    it, spec 009, FR-072 to FR-074). It fails closed through `JournalLimits.resolved`: a project file that exists
    and can't be read, parsed or checked, or a journal bound there that can't be applied, refuses the write with the
    loader's or the resolver's own finding, naming only the file, since a bound the project may have lowered is
    never taken as the default. A caller that also has the user's file, such as the CLI edge, loads both and passes
    `JournalLimits.resolved` of that load instead."""
    loaded = load_config(ConfigPaths(None, root / CONFIG_FILE), limit_paths=REGISTRY.key_paths())
    return JournalLimits.resolved(loaded, resolve_limits(loaded.layers))


def journal_settings_refusal(loaded: LoadedConfig[Any], resolved: ResolvedLimits) -> Finding | None:
    """Whether the journal bounds in force are known (spec 005, FR-081; spec 009, FR-063, FR-072 to FR-074): the
    first finding that leaves a journal bound unknown, or None. That is the loader's finding for a file that exists
    and gave no layer (`LoadedConfig.unusable`, the rule the CLI edge refuses a command on too), or a refused
    journal bound by `journal_bound_refusal`."""
    if loaded.unusable:
        return loaded.unusable[0]
    return journal_bound_refusal(loaded.layers, resolved)


def journal_bound_refusal(layers: Iterable[ConfigLayer], resolved: ResolvedLimits) -> Finding | None:
    """The one rule for a journal bound a file that was read sets but that can't be applied, for the store and the
    CLI edge alike: a value or key the loader refused at a journal bound, at a table or document that holds one,
    or anywhere in the `[record]` table, quoted, wrong-typed or malformed (PR #184 review r3); or a journal bound
    the registry refused as out of its range. Each is matched by its key path or limit name, never by a finding's
    text, and given as the loader's or the resolver's own finding. A refusal elsewhere in the file leaves the
    journal bounds as they resolve."""
    entries = [entry for entry in REGISTRY.entries() if entry.name in _JOURNAL_BOUNDS]
    for layer in layers:
        for parts, finding in layer.refusals:
            if any(_within_journal_settings(parts, entry.key_path) for entry in entries):
                return finding
    for entry in entries:
        for finding in resolved.by_limit.get(entry.name, ()):
            if finding.severity is Severity.error:
                return finding
    return None


_JOURNAL_BOUNDS = frozenset({MAX_JOURNAL_ENTRIES.name, MAX_JOURNAL_BYTES.name})


def _within_journal_settings(parts: tuple[str | int, ...], key_path: tuple[str, str]) -> bool:
    """Whether a refused value at `parts` is the journal bound at `key_path`, the document or table that holds
    it, or anything in that table."""
    return key_path[: len(parts)] == parts or parts[: len(key_path) - 1] == key_path[:-1]


class RecordTransaction:
    """Several record file writes as one (spec 005, FR-006, FR-081; data-model.md, Record transaction).

    Entering takes the writer locks (`_writer_locks`): the flow lock first when `targets` holds a flow effect
    target or the transaction `allocates` a decision id, then `.benchhand/record-txn/lock` without waiting, or
    `record.busy`. A transaction that needs no flow lock takes the record transaction lock alone, so it meets a
    live writer's lock as `record.busy` before it waits for anything; when it then finds a journal, which no live
    writer holds, it releases that lock and takes both again, the flow lock first, since the restore may replace a
    flow effect target. It then settles what an earlier transaction left, into `recovered`. The body reads what it
    needs and stages each
    file with `write`. A body that raises writes nothing. On a clean exit every staged target is resolved under
    the root without following a link and found a regular file or absent (`record.path_refused` otherwise), its
    earlier bytes or absence are journalled and flushed, within `limits` (`JournalLimits`; when not given, the
    project's own bounds, `journal_limits`, read when the transaction is made), the generation is bumped, each
    target is replaced whole
    through a temporary file and a rename, and then the generation is bumped, the journal deleted and the locks
    released. A failure in a write restores every earlier byte, removes every created file and deletes the
    journal before it is raised. A save passes the `anchor` its walk proved (`_anchor_project`): entering then
    refuses a project folder that is no longer that one, before and under the locks, and writes the proof under
    them (`_settle_anchor`)."""

    def __init__(
        self,
        root: Path,
        *,
        targets: Iterable[str] = (),
        allocates: bool = False,
        limits: JournalLimits | None = None,
        anchor: _Anchor | None = None,
    ) -> None:
        self.root = root
        self.allocates = allocates
        self.anchor = anchor
        self.flow = allocates or any(_is_flow_effect_target(path) for path in targets)
        self.limits = limits if limits is not None else journal_limits(root)
        self.recovered: list[Finding] = []
        self._writes: dict[str, str] = {}
        self._allocated: set[str] = set()
        self._stack = contextlib.ExitStack()
        self._walk: FolderWalk | None = None

    def __enter__(self) -> RecordTransaction:
        flow = self.flow
        if self.anchor is not None:
            _same_project(self.root, self.anchor)
        stack, walk = self._locked(flow)
        try:
            if not flow and _exists(walk.folder, _JOURNAL_NAME):
                # no live writer holds this journal: release, and never wait for the flow lock holding this one
                stack.close()
                flow = True
                stack, walk = self._locked(flow)
            self._settle(walk)
            self.recovered = _recover(self.root, walk, flow, self.limits)
        except BaseException:
            stack.close()
            raise
        self._walk, self._stack = walk, stack
        return self

    def _locked(self, flow: bool) -> tuple[contextlib.ExitStack, FolderWalk]:
        stack = contextlib.ExitStack()
        walk = stack.enter_context(_writer_locks(self.root, flow))
        return stack, walk

    def _settle(self, walk: FolderWalk) -> None:
        """A save's anchor, settled under the locks before the first write (`_settle_anchor`)."""
        if self.anchor is None:
            return
        try:
            _settle_anchor(walk, self.anchor)
        except OSError as failure:
            raise RecordError(documents.DESIGN, _write_failure(failure)) from None

    def __exit__(
        self, kind: type[BaseException] | None, value: BaseException | None, traceback: TracebackType | None
    ) -> None:
        with self._stack:
            if kind is None and self._writes:
                _apply(self.root, self._held(), self._writes, self.limits)

    def _held(self) -> FolderWalk:
        if self._walk is None:
            raise ValueError("a record transaction is used inside its with block")
        return self._walk

    def write(self, path: str, text: str) -> None:
        """Stage `text` as the record file at `path`, written when the transaction exits cleanly."""
        self._held()
        if not _is_record_path(path):
            raise ValueError("a record transaction writes record files only")
        if _is_flow_effect_target(path) and not self.flow:
            raise ValueError("a flow effect target is written by a transaction that names it in its targets")
        self._writes[path] = text

    def allocate_decision_id(self) -> str:
        """The next free `DR-###`, chosen under the locks by the project's one allocator (`next_decision_id`),
        also past every id this transaction allocated or claimed."""
        self._taken()
        found = next_decision_id(self.root, self._allocated)
        self._allocated.add(found)
        return found

    def claim_decision_id(self, decision_id: str) -> None:
        """Take the new decision id `decision_id` under the locks; a malformed or existing id is refused."""
        taken = self._taken()
        if _DECISION_ONLY.fullmatch(decision_id) is None:
            message = "a decision id is DR- and three digits"
            raise RecordError(documents.DECISIONS_DIR, message, code="decision.file_name")
        if decision_id in taken:
            message = f"{decision_id} is already taken"
            raise RecordError(documents.DECISIONS_DIR, message, code="decision.duplicate")
        self._allocated.add(decision_id)

    def _taken(self) -> set[str]:
        self._held()
        if not self.allocates:
            raise ValueError("a transaction that allocates a decision id says so when it is made")
        return _taken_decision_ids(self.root) | self._allocated


def _is_record_path(path: str) -> bool:
    try:
        _plain_parts(path)
    except ValueError:
        return False
    return path.startswith(f"{documents.DESIGN}/")


def next_decision_id(root: Path | int, also_taken: Iterable[str] = ()) -> str:
    """The project's one decision-id allocator (spec 001, FR-061; spec 005, FR-081; spec 012, FR-005), for a
    caller that holds the flow lock: spec 001's write boundary and every `RecordTransaction` that allocates. It
    gives one past every id a decision file starts with, every commit of the write boundary and `also_taken`, so
    neither writer reuses an id the other published. `root` is the project folder's path or a handle to it."""
    taken = _taken_decision_ids(root) | set(also_taken)
    number = max((int(taken_id.removeprefix("DR-")) for taken_id in taken), default=0) + 1
    if number > _LAST_DECISION:
        message = "every decision id up to DR-999 is taken"
        raise RecordError(documents.DECISIONS_DIR, message, code="decision.ids_exhausted")
    return f"DR-{number:03d}"


def _taken_decision_ids(root: Path | int) -> set[str]:
    """Every id a decision file name starts with, and every commit of spec 001's write boundary (FR-061), each
    folder listed without following a link."""
    taken = {
        found[0] for name in _listing(root, documents.DECISIONS_DIR) if (found := DECISION_ID.match(name))
    }
    return taken | {name for name in _listing(root, FLOW_COMMITS) if _DECISION_ONLY.fullmatch(name)}


def _listing(root: Path | int, path: str) -> list[str]:
    """The names in the folder at `path`, reached without following a link; none when it is absent."""
    try:
        with walk_to(root, path, create=False) as walk:
            fd = _open_folder(walk.folder, walk.name, path, path)
            if fd is None:
                return []
            try:
                return os.listdir(fd)
            finally:
                os.close(fd)
    except FileNotFoundError:
        return []
    except OSError as failure:
        raise RecordError(path, _read_failure(failure)) from None


# --- the reader's view of the transaction state


def _transaction_state(root: Path) -> tuple[bytes | None, bool]:
    """The generation's bytes (None when absent) and whether a journal is present, read without a lock, without
    write access and without creating anything. A link on the way, or a state that can't be read, gives a
    RecordTransactionError: a reader never takes an unknown state for a settled one."""
    try:
        with walk_to(root, TXN_LOCK, create=False) as walk:
            present = _exists(walk.folder, _JOURNAL_NAME)
            generation = _read_regular(walk.folder, _GENERATION_NAME, TXN_GENERATION, _GENERATION_LIMIT)
    except FileNotFoundError:
        return None, False
    except RecordError as refusal:
        raise RecordTransactionError(refusal.path, refusal.message, code=refusal.code) from None
    except OSError as failure:
        raise RecordTransactionError(
            TXN_FOLDER, _read_failure(failure), code=TRANSACTION_UNRECOVERABLE
        ) from None
    return generation, present


def _settled_state(root: Path) -> tuple[bytes | None, bool]:
    """The transaction state at the start of a read pass, refused with `record.transaction_open` when a journal
    is present: a writer holds it, or one was interrupted and the next write restores it."""
    state = _transaction_state(root)
    if state[1]:
        message = (
            "a record transaction is open or was interrupted, so the record is not read until it settles"
        )
        raise RecordTransactionError(TXN_JOURNAL, message, code=TRANSACTION_OPEN)
    return state


def _exists(folder: int, name: str) -> bool:
    try:
        os.stat(name, dir_fd=folder, follow_symlinks=False)
    except FileNotFoundError:
        return False
    return True


# --- the writer locks


@contextlib.contextmanager
def _writer_locks(root: Path, flow: bool) -> Iterator[FolderWalk]:
    """Hold spec 001's flow lock when `flow`, waiting for it, then the record transaction lock without waiting,
    always in that order (bhn-6rao); give the walk to `.benchhand/record-txn/`. A held record transaction lock
    gives `record.busy`. It creates both lock files when missing; the project folder is the caller's. STUB(bhn-cisl):
    the locks reopen the project by its path; storage/paths.py's SafeRoot gives them one handle (spec 003, FR-063)."""
    with contextlib.ExitStack() as stack:
        if flow:
            _hold(stack, flow_lock(root), FLOW_LOCK_PATH)
        walk = _hold(stack, _transaction_folder(root), TXN_LOCK)
        _hold(stack, file_fence(walk.folder, _LOCK_NAME, wait=False), TXN_LOCK)
        yield walk


@contextlib.contextmanager
def _transaction_folder(root: Path) -> Iterator[FolderWalk]:
    with walk_to(root, TXN_LOCK) as walk:
        os.fchmod(walk.folder, TXN_FOLDER_MODE)
        yield walk


def settle_journal(root: int, project: Path, limits: JournalLimits | None = None) -> list[Finding]:
    """For spec 001's write boundary, which holds the flow lock: settle what an interrupted record transaction
    left before the boundary reads its snapshot, as a transaction's start does, and give
    `record.transaction_recovered` when it restored one. `root` is the boundary's handle to the project folder,
    `project` its path, whose benchhand.toml gives the journal's bounds (`journal_limits`) when `limits` is None;
    it is read only when a journal is there to restore.

    It takes `.benchhand/record-txn/lock` without waiting, the flow lock already held: a held lock is a live
    writer that holds no flow lock, and gives `record.busy` at once, so the boundary never waits on a record
    lock while it holds the flow lock (bhn-6rao). It releases the lock again before it returns. A project
    without `.benchhand/record-txn/` has no journal, and nothing is created. A journal that can't be restored, or
    one past the bounds in force, refuses with `record.transaction_unrecoverable`, which the boundary then
    refuses its publication with; it never proceeds as if there were no journal."""
    with contextlib.ExitStack() as stack:
        try:
            walk = stack.enter_context(walk_to(root, TXN_LOCK, create=False))
        except FileNotFoundError:  # no record transaction ever ran here
            return []
        except OSError as failure:
            raise RecordError(TXN_LOCK, _write_failure(failure)) from None
        _hold(stack, file_fence(walk.folder, _LOCK_NAME, wait=False), TXN_LOCK)
        if limits is None:  # no journal: no bound is read, and `_recover` only clears leftovers
            limits = (
                journal_limits(project) if _exists(walk.folder, _JOURNAL_NAME) else JournalLimits.default()
            )
        return _recover(root, walk, True, limits)


def _hold[T](stack: contextlib.ExitStack, manager: contextlib.AbstractContextManager[T], path: str) -> T:
    """Enter `manager` on `stack`; a lock another open holds gives `record.busy`, and a refusal of the system a
    fixed message with its errno's name."""
    try:
        return stack.enter_context(manager)
    except BlockingIOError:
        raise RecordError(path, "another writer holds the record transaction lock", code=BUSY) from None
    except FenceNotRegularError:
        raise _path_refused(path, _NOT_REGULAR) from None
    except OSError as failure:
        raise RecordError(path, _write_failure(failure)) from None


# --- writing, committing and rolling back


def _apply(root: Path, walk: FolderWalk, writes: dict[str, str], limits: JournalLimits) -> None:
    """Write every staged file as one transaction, under the held locks. Every target's earlier bytes are read
    and journalled before the first write, within `limits`: the entry bound is checked before any earlier bytes
    are read, and the bytes left of the byte bound before each read; a failure from then on rolls every target
    back before it is raised. A failure to settle after the last write keeps the journal, so the next store open
    restores it."""
    if len(writes) > limits.entries.value:
        raise RecordTooLargeError(TXN_JOURNAL, limits.entries)
    entries: list[Earlier] = []
    remaining = limits.total_bytes.value
    for path in writes:
        earlier = _earlier(root, path, remaining, limits.total_bytes)
        remaining -= 0 if earlier is None else len(earlier)
        entries.append((path, earlier))
    _write_journal(walk.folder, entries, limits)
    attempted = 0
    try:
        _flush_journal_chain(walk)
        _bump_generation(walk)
        for path, text in writes.items():
            attempted += 1
            _write_target(root, path, text)
    except BaseException:
        _roll_back(root, walk, entries[:attempted])
        raise
    _settle(walk)


def _earlier(root: Path, path: str, remaining: int, limit: WorkLimit) -> bytes | None:
    """The bytes of the target at `path` before the transaction, None when it is absent. It is resolved under the
    root without following a link, and refused with `record.path_refused` unless it is a regular file (FR-080).
    A file larger than the `remaining` bytes of the journal's bound `limit`, by the size of its open handle, is
    refused with `record.too_large` before it is read."""
    try:
        with walk_to(root, path, create=False) as walk:
            walk.check_still_placed()
            stream = _open_regular(walk.folder, walk.name, path)
            if stream is None:
                return None
            with stream:
                if os.fstat(stream.fileno()).st_size > remaining:
                    raise RecordTooLargeError(TXN_JOURNAL, limit)
                data = bounded_read(stream, path, byte_limit(path))
    except FileNotFoundError:
        return None
    except OSError as failure:
        raise RecordError(path, _read_failure(failure)) from None
    if len(data) > remaining:  # it grew after its size was read
        raise RecordTooLargeError(TXN_JOURNAL, limit)
    return data


def _write_target(root: Path, path: str, text: str | bytes) -> None:
    """Replace the target at `path` whole, resolved again under the root without following a link, then flush
    every folder above its own (`_flush_chain`), before the journal that lists it can be deleted."""
    try:
        with walk_to(root, path) as walk:
            _replace_through(list(walk.fds), list(walk.folders), walk.name, path, text)
            _flush_chain(walk.fds[:-1])
    except OSError as failure:
        raise RecordError(path, _write_failure(failure)) from None


def _flush_chain(fds: Iterable[int]) -> None:
    """Flush each folder of `fds`, so every entry from the project folder down is on disk, whoever made it. A
    writer killed between a folder's mkdir and its parent's flush leaves a folder the next writer finds and so
    doesn't make (`_enter_folder`): only this flush, on every transaction, links it durably (PR #184 review
    r2)."""
    for fd in fds:
        os.fsync(fd)


def _flush_journal_chain(walk: FolderWalk) -> None:
    """Flush the journal's folder chain, the project folder, `.benchhand/` and `record-txn/`, once the journal is
    named and before the first target is replaced, so no power loss keeps a replaced target and loses the
    journal that restores it."""
    try:
        _flush_chain(walk.fds)
    except OSError as failure:
        raise RecordError(TXN_JOURNAL, _write_failure(failure)) from None


def _write_journal(folder: int, entries: list[Earlier], limits: JournalLimits) -> None:
    """Journal `entries` in `folder`, `.benchhand/record-txn/`: within `limits`, each file flushed, then the whole
    renamed to `journal` in one step and the folder flushed. A failure leaves no journal and nothing written."""
    manifest = _manifest_bytes(entries)
    if (
        len(manifest) + sum(len(earlier) for _, earlier in entries if earlier is not None)
        > limits.total_bytes.value
    ):
        raise RecordTooLargeError(TXN_JOURNAL, limits.total_bytes)
    staging = f"{_STAGING_PREFIX}{secrets.token_hex(8)}"
    try:
        os.mkdir(staging, TXN_FOLDER_MODE, dir_fd=folder)
        try:
            _fill_journal(folder, staging, entries, manifest)
            _renamed(folder, staging, _JOURNAL_NAME)
        except BaseException:
            _remove_flat_folder(folder, staging)
            raise
    except OSError as failure:
        raise RecordError(TXN_JOURNAL, _write_failure(failure)) from None


def _fill_journal(folder: int, staging: str, entries: list[Earlier], manifest: bytes) -> None:
    fd = os.open(staging, _FOLDER, dir_fd=folder)
    try:
        for index, (_, earlier) in enumerate(entries):
            if earlier is not None:
                _write_new(fd, str(index), earlier)
        _write_new(fd, _MANIFEST_NAME, manifest)
        os.fsync(fd)
    finally:
        os.close(fd)


def _manifest_bytes(entries: list[Earlier]) -> bytes:
    listed = [
        {
            "path": path,
            "size": None if earlier is None else len(earlier),
            "sha256": None if earlier is None else hashlib.sha256(earlier).hexdigest(),
        }
        for path, earlier in entries
    ]
    return json.dumps({"format": _JOURNAL_FORMAT, "entries": listed}).encode("utf-8")


def _write_new(folder: int, name: str, data: bytes) -> None:
    """A new private file `name` in `folder` holding `data`, flushed to disk."""
    fd = os.open(name, _TEMPORARY, _PRIVATE_MODE, dir_fd=folder)
    try:
        _write_private(fd, data)
        os.fsync(fd)
    finally:
        os.close(fd)


def _bump_generation(walk: FolderWalk) -> None:
    """Add one to `.benchhand/record-txn/generation`, replaced whole; an unreadable counter refuses the write."""
    try:
        data = _read_regular(walk.folder, _GENERATION_NAME, TXN_GENERATION, _GENERATION_LIMIT)
        if data is not None and _GENERATION_TEXT.fullmatch(data) is None:
            message = "the generation can't be read, so writes are refused until it is repaired by hand"
            raise RecordTransactionError(TXN_GENERATION, message, code=TRANSACTION_UNRECOVERABLE)
        number = 0 if data is None else int(data)
        text = f"{number + 1}\n"
        _replace_through(list(walk.fds), list(walk.folders), _GENERATION_NAME, TXN_GENERATION, text)
    except OSError as failure:
        raise RecordError(TXN_GENERATION, _write_failure(failure)) from None


def _settle(walk: FolderWalk) -> None:
    """Commit, or finish a roll-back: bump the generation, then delete the journal by renaming it away."""
    _bump_generation(walk)
    discard = f"{_DISCARD_PREFIX}{secrets.token_hex(8)}"
    try:
        _renamed(walk.folder, _JOURNAL_NAME, discard)
    except OSError as failure:
        raise RecordError(TXN_JOURNAL, _write_failure(failure)) from None
    _remove_flat_folder(walk.folder, discard)


def _roll_back(root: Path | int, walk: FolderWalk, entries: list[Earlier]) -> None:
    """Restore every earlier byte of the targets the transaction reached, `entries`, and remove every file it
    created, then settle; when that fails, the journal stays and `record.transaction_unrecoverable` refuses
    writes until a store open restores it."""
    _restore_all(root, entries)
    try:
        _settle(walk)
    except RecordError as refusal:
        raise _unrecoverable("the rolled-back journal can't be deleted", refusal) from None


def _restore_all(root: Path | int, entries: list[Earlier]) -> None:
    for path, earlier in entries:
        try:
            _restore(root, path, earlier)
        except RecordError as refusal:
            raise _unrecoverable("a file of the journal can't be restored", refusal) from None
        except OSError as failure:
            cause = RecordError(path, _write_failure(failure))
            raise _unrecoverable("a file of the journal can't be restored", cause) from None


def _restore(root: Path | int, path: str, earlier: bytes | None) -> None:
    """Put the target at `path` back as it was: its earlier bytes, replaced whole unless it holds them already,
    or, for a target that was absent, no file. It is resolved again under the root without following a link; a
    link or a file that isn't regular is refused with `record.path_refused`, and nothing outside the root is read
    or changed (FR-080).

    Every path flushes the target's folder chain before it returns, a target found already as it was included:
    a recovery killed after its rename or unlink and before that flush leaves the change in memory only, and the
    retry that finds it done must make it durable before the journal that undoes it can be deleted (PR #184
    review r3, P1)."""
    if earlier is not None:
        with walk_to(root, path) as walk:
            walk.check_still_placed()
            with contextlib.suppress(RecordTooLargeError):  # past its bound: not the earlier bytes
                if _read_regular(walk.folder, walk.name, path, byte_limit(path)) == earlier:
                    _flush_chain(walk.fds)
                    return
            _replace_through(list(walk.fds), list(walk.folders), walk.name, path, earlier)
            _flush_chain(walk.fds[:-1])
        return
    try:
        with walk_to(root, path, create=False) as walk:
            if _target_mode(walk.folder, walk.name, path) is not None:
                walk.check_still_placed()
                os.unlink(walk.name, dir_fd=walk.folder)
            _flush_chain(walk.fds)
    except FileNotFoundError:  # a folder of the path is gone: flush the part of the chain that is there
        _flush_present_chain(root, path)


def _flush_present_chain(root: Path | int, path: str) -> None:
    """Flush the folders of `path`'s chain from the root down to the last one that exists, each opened without
    following a link, so a folder removed since the journal was written is durably gone, and with it the target,
    before the journal is deleted."""
    *folders, _ = _plain_parts(path)
    fds = [os.dup(root) if isinstance(root, int) else os.open(root, _ROOT)]
    try:
        for index, folder in enumerate(folders):
            fd = _open_folder(fds[-1], folder, path, "/".join(folders[: index + 1]))
            if fd is None:
                break
            fds.append(fd)
        _flush_chain(fds)
    finally:
        for fd in fds:
            os.close(fd)


def _unrecoverable(message: str, cause: RecordError | None = None) -> RecordTransactionError:
    shown = f"{message}, so writes are refused until the journal is restored or removed by hand"
    return RecordTransactionError(TXN_JOURNAL, shown, code=TRANSACTION_UNRECOVERABLE, cause=cause)


def _remove_flat_folder(folder: int, name: str) -> None:
    """Remove the folder `name` in `folder` and the files in it, without following a link; a journal holds only
    files. A folder that can't be removed stays, and the next writer tries again."""
    try:
        fd = os.open(name, _FOLDER, dir_fd=folder)
        try:
            for entry in os.listdir(fd):
                os.unlink(entry, dir_fd=fd)
        finally:
            os.close(fd)
        os.rmdir(name, dir_fd=folder)
    except OSError:
        return


# --- recovery: the next store open


def _recover(root: Path | int, walk: FolderWalk, flow: bool, limits: JournalLimits) -> list[Finding]:
    """Under a writer's locks, before its own work: clear what an interrupted journal write or delete left, then
    restore a journal's earlier bytes and report it. A journal that can't be read or restored, or one past
    `limits`, is never treated as absent: it refuses with `record.transaction_unrecoverable`."""
    try:
        _clear_leftovers(walk)
        if not _exists(walk.folder, _JOURNAL_NAME):
            return []
        entries = _read_journal(walk.folder, limits)
    except OSError as failure:
        raise _unrecoverable(f"the journal {_read_failure(failure)}") from None
    if not flow and any(_is_flow_effect_target(path) for path, _ in entries):
        # a writer that found no journal took no flow lock, and another one left it since: start again
        raise RecordError(TXN_LOCK, "another writer left a record transaction as this one started", code=BUSY)
    _restore_all(root, entries)
    try:
        _settle(walk)
    except RecordError as refusal:
        raise _unrecoverable("the restored journal can't be deleted", refusal) from None
    message = (
        f"an interrupted record transaction was rolled back: {len(entries)} files are as they were before it"
    )
    return [info(TRANSACTION_RECOVERED, TXN_JOURNAL, message)]


def _clear_leftovers(walk: FolderWalk) -> None:
    """Flush the journal's folder chain, the project folder, `.benchhand/` and `record-txn/` (`_flush_chain`), then
    remove what an interrupted journal write or delete left in `record-txn/`: a staging folder, or a settled journal
    renamed away. The flush is unconditional and comes before any removal or restore, so the rename a writer killed
    before its flush made is on disk: no power loss then leaves `journal` naming a folder this removal half emptied
    (PR #184 review r4, P1), or keeps a part of a recovery's restores and loses the journal they finish (review r5,
    P1)."""
    _flush_chain(walk.fds)
    folder = walk.folder
    leftovers = [name for name in os.listdir(folder) if name.startswith((_STAGING_PREFIX, _DISCARD_PREFIX))]
    for name in leftovers:
        _remove_flat_folder(folder, name)


def _read_journal(folder: int, limits: JournalLimits) -> list[Earlier]:
    """The journal's entries, each checked against its manifest entry (FR-081), within `limits`. Any fault
    refuses."""
    try:
        fd = _open_folder(folder, _JOURNAL_NAME, TXN_JOURNAL, TXN_JOURNAL)
    except RecordError as refusal:
        raise _unrecoverable("the journal is not a folder", refusal) from None
    if fd is None:
        raise _unrecoverable("the journal is gone")
    try:
        manifest = _read_regular(fd, _MANIFEST_NAME, TXN_JOURNAL, limits.total_bytes)
        listed = _manifest_entries(manifest, limits)
        return [
            (path, _entry_bytes(fd, index, size, digest)) for index, (path, size, digest) in enumerate(listed)
        ]
    except RecordTransactionError:
        raise
    except RecordTooLargeError:
        raise _unrecoverable(_past(limits.total_bytes)) from None
    except RecordError as refusal:
        raise _unrecoverable("the journal's manifest can't be read", refusal) from None
    finally:
        os.close(fd)


def _manifest_entries(data: bytes | None, limits: JournalLimits) -> list[tuple[str, int | None, str | None]]:
    """The entries of the manifest `data`: a target path under the record root, and its earlier bytes' size and
    sha256, both None for a target that was absent. A manifest past the journal's bounds is refused."""
    try:
        manifest = json.loads(b"" if data is None else data)
    except (UnicodeDecodeError, ValueError):
        raise _unrecoverable("the journal's manifest can't be read") from None
    known = isinstance(manifest, dict) and manifest.get("format") == _JOURNAL_FORMAT
    listed = manifest.get("entries") if known else None
    if not isinstance(listed, list):
        raise _unrecoverable("the journal's manifest is not one this release writes")
    if len(listed) > limits.entries.value:
        raise _unrecoverable(_past(limits.entries))
    entries = [_manifest_entry(entry) for entry in listed]
    if len({path for path, _, _ in entries}) != len(entries):
        raise _unrecoverable("the journal's manifest names a file twice")
    if len(data or b"") + sum(size or 0 for _, size, _ in entries) > limits.total_bytes.value:
        raise _unrecoverable(_past(limits.total_bytes))
    return entries


def _past(limit: WorkLimit) -> str:
    """The journal past its bound `limit`, named by its registered name alone: the value in force can be one the
    project's benchhand.toml set, which a finding never quotes (PR #184 review r4, low)."""
    return f"the journal is past its bound {limit.name}"


def _manifest_entry(entry: Any) -> tuple[str, int | None, str | None]:
    if not isinstance(entry, dict) or set(entry) != {"path", "size", "sha256"}:
        raise _unrecoverable("an entry of the journal's manifest is malformed")
    path, size, digest = entry["path"], entry["size"], entry["sha256"]
    absent = size is None and digest is None
    held = (
        isinstance(size, int)
        and not isinstance(size, bool)
        and size >= 0
        and isinstance(digest, str)
        and _SHA256_HEX.fullmatch(digest) is not None
    )
    if not (isinstance(path, str) and _is_record_path(path)) or not (absent or held):
        raise _unrecoverable("an entry of the journal's manifest is malformed")
    return path, size, digest


def _entry_bytes(fd: int, index: int, size: int | None, digest: str | None) -> bytes | None:
    """The earlier bytes of entry `index`, read within its recorded size and checked against its sha256."""
    if size is None:
        return None
    damaged = "an entry of the journal is missing or damaged"
    try:
        data = _read_regular(fd, str(index), TXN_JOURNAL, WorkLimit(MAX_JOURNAL_BYTES.name, size, "bytes"))
    except RecordTooLargeError:
        raise _unrecoverable(damaged) from None
    if data is None or len(data) != size or hashlib.sha256(data).hexdigest() != digest:
        raise _unrecoverable(damaged)
    return data
