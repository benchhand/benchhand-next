# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The flow loader (spec 001, FR-003 to FR-005; research R4 to R6).

`load_flow` reads flow.yaml and its fidelity rule list through the `FlowFiles` it is given, and reports every
independent issue in one pass, each with its path in the file, its line, its column and a caret. A file that
can't be composed into YAML nodes gives one structural finding with its line, and its checks stop there.

The loader opens no file itself. Its caller passes the reader, so confined reads (FR-062, bead `bhn-sbmn`) and the
size and depth bounds (FR-063, bead `bhn-jg26`) wrap it without a change here.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol

import yaml
from benchhand_contracts import violations

from benchhand_core.flow.cel import CelHostUnavailable, CelUnavailableError, FlowCel, ScopeSlot
from benchhand_core.flow.definition import (
    CheckedExpression,
    Flow,
    FlowLoad,
    LoadedFlow,
    LoadIssue,
    RuleListKind,
    VerifiedRuleList,
)
from benchhand_core.flow.expressions import FoundExpression, standalone_expressions
from benchhand_core.flow.locate import Location, YamlLocator, compose
from benchhand_core.record.contracts import shown_location
from benchhand_core.record.finding import pointer as json_pointer
from benchhand_core.record.formats import FormatError, parse_yaml

FLOW_FILE = "flow.yaml"
FLOW_SCHEMA = "https://benchhand.github.io/benchhand/contracts/flow/flow.schema.json"
RULES_SCHEMA = "https://benchhand.github.io/benchhand/contracts/flow/rules.schema.json"

NOT_YAML = "flow.load.not_yaml"
UNREADABLE = "flow.load.unreadable"
DUPLICATE_KEY = "flow.load.duplicate_key"
CONTRACT = "flow.load.contract"
DUPLICATE_GATE = "flow.load.duplicate_gate"
UNDECLARED_GATE = "flow.load.undeclared_gate"
REAPPROVAL_SCOPE = "flow.load.reapproval_scope_unsupported"
UNKNOWN_SLOT = "flow.load.unknown_slot"
EXPRESSION = "flow.load.expression_invalid"
NOT_BOOLEAN = "flow.load.expression_not_bool"
CEL_UNAVAILABLE = "flow.load.cel_unavailable"
FIDELITY_NONE = "flow.load.fidelity_none"
BUNDLE_UNVERIFIED = "flow.load.bundle_unverified"

# The slot of each standalone expression, by the top-level field of flow.yaml it is under (ScopeSlot's standalone
# values). An expression under any other field is a slot this loader doesn't know, and is refused.
SLOTS: Mapping[str, ScopeSlot] = {
    "gates": ScopeSlot.gate_requirement,
    "edges": ScopeSlot.edge_guard,
    "void_scope": ScopeSlot.void_scope,
    "stage_checks": ScopeSlot.stage_check,
    "reapproval_scope": ScopeSlot.approval_scope_selector,
}

_LITERAL_NONE = re.compile(r"""\s*[rR]?("{3}|'{3}|"|')none\1\s*""")
# The strict loader states the line of the key it refuses as "line N: …" (record/formats.py).
_STRICT_LINE = re.compile(r"line (\d+):")


class FlowFiles(Protocol):
    """The files of one flow: flow.yaml and the rule lists it names, by path relative to flow.yaml's folder."""

    def read(self, path: str) -> bytes:
        """The bytes of the file at `path`. Raises `OSError` when it can't be read."""
        ...


def _caret(location: Location | None) -> str:
    return "" if location is None else " " * (location.column - 1) + "^"


@dataclass
class _Document:
    """One parsed YAML file of the flow: its name, its data and where each value is."""

    file: str
    data: Any
    locator: YamlLocator

    def issue(self, code: str, at: str, message: str) -> LoadIssue:
        """An issue about the value at `at`, whose text the issue doesn't carry."""
        location = self.locator.at(at)
        return LoadIssue(code, self.file, at, location.line, location.column, None, _caret(location), message)

    def expression_issue(self, code: str, at: str, offset: int, message: str) -> LoadIssue:
        """An issue at `offset` in the standalone expression at `at`, with its source line as the excerpt."""
        location = self.locator.at_offset(at, offset)
        excerpt = self.locator.source_line(location.line)
        return LoadIssue(
            code, self.file, at, location.line, location.column, excerpt, _caret(location), message
        )


def _issue(code: str, file: str, location: Location | None, message: str) -> LoadIssue:
    line, column = (None, None) if location is None else (location.line, location.column)
    return LoadIssue(code, file, "", line, column, None, _caret(location), message)


def _structural_location(error: FormatError, text: str) -> Location:
    cause = error.__cause__
    if isinstance(cause, yaml.MarkedYAMLError):
        mark = cause.problem_mark or cause.context_mark
        if mark is not None:
            return Location(mark.line + 1, mark.column + 1)
    found = _STRICT_LINE.match(str(error))
    return Location(int(found.group(1)), 1) if found else Location(1, 1)


# STUB(bhn-8y9r): a YAML error becomes spec 008's read-error finding (FR-042); until then the strict loader's
# FormatError gives its line, and the finding carries no parser text (FR-064).
def _not_yaml(file: str, error: FormatError, text: str) -> list[LoadIssue]:
    try:
        root = compose(text)
    except yaml.YAMLError:
        root = None
    else:
        duplicates = YamlLocator(text, root).duplicates
        if duplicates:
            return [
                LoadIssue(
                    DUPLICATE_KEY,
                    file,
                    found.pointer,
                    found.location.line,
                    found.location.column,
                    None,
                    _caret(found.location),
                    f"{file} gives this key twice in one mapping",
                )
                for found in duplicates
            ]
    location = _structural_location(error, text)
    return [
        _issue(NOT_YAML, file, location, f"{file} can't be read as YAML, so nothing else in it is checked")
    ]


def _parse(file: str, raw: bytes) -> _Document | list[LoadIssue]:
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as error:
        location = Location(raw[: error.start].count(b"\n") + 1, 1)
        return [
            _issue(NOT_YAML, file, location, f"{file} isn't UTF-8 text, so nothing else in it is checked")
        ]
    try:
        data = parse_yaml(text)
    except FormatError as error:
        return _not_yaml(file, error, text)
    return _Document(file, data, YamlLocator(text, compose(text)))


def _read(files: FlowFiles, file: str) -> _Document | list[LoadIssue]:
    try:
        raw = files.read(file)
    except OSError:
        return [_issue(UNREADABLE, file, None, f"{file} can't be read")]
    return _parse(file, raw)


def _contract_issues(document: _Document, schema_id: str) -> list[LoadIssue]:
    issues = []
    for violation in violations(schema_id, document.data):
        rule = shown_location(violation.schema_path) or "its contract"
        lacks = f": it lacks {violation.missing}" if violation.missing else ""
        location = document.locator.at(violation.pointer)
        issues.append(
            LoadIssue(
                CONTRACT,
                document.file,
                violation.public_pointer,
                location.line,
                location.column,
                None,
                _caret(location),
                f"this value breaks {rule}{lacks}",
            )
        )
    return issues


def _entries(data: Any, name: str) -> list[tuple[int, dict[str, Any]]]:
    items = data.get(name) if isinstance(data, dict) else None
    return (
        [(index, item) for index, item in enumerate(items) if isinstance(item, dict)]
        if isinstance(items, list)
        else []
    )


def _gate_ids(document: _Document) -> list[LoadIssue]:
    first: dict[str, int] = {}
    issues = []
    for index, gate in _entries(document.data, "gates"):
        gate_id = gate.get("id")
        if not isinstance(gate_id, str):
            continue
        at = json_pointer("gates", index, "id")
        if gate_id in first:
            line = document.locator.at(json_pointer("gates", first[gate_id], "id")).line
            issues.append(document.issue(DUPLICATE_GATE, at, f"another gate has this id, at line {line}"))
        else:
            first[gate_id] = index
    return issues


def _edge_gates(document: _Document) -> list[LoadIssue]:
    declared = {gate.get("id") for _, gate in _entries(document.data, "gates")}
    return [
        document.issue(
            UNDECLARED_GATE,
            json_pointer("edges", index, "gate"),
            "this edge names a gate the flow doesn't declare",
        )
        for index, edge in _entries(document.data, "edges")
        if isinstance(edge.get("gate"), str) and edge["gate"] not in declared
    ]


def _reapproval_scope(document: _Document) -> list[LoadIssue]:
    if not isinstance(document.data, dict) or "reapproval_scope" not in document.data:
        return []
    message = (
        "reapproval_scope is refused until the approvals spec (the owner's item 16) delivers the scope it is "
        "checked against (FR-004; ledger 002-M11)"
    )
    return [document.issue(REAPPROVAL_SCOPE, json_pointer("reapproval_scope"), message)]


def _offset(text: str, line: int, column: int) -> int:
    lines = text.split("\n")
    return sum(len(before) + 1 for before in lines[: line - 1]) + column - 1


@dataclass
class _Expressions:
    """The standalone expressions of flow.yaml, checked once each against their slot's scope (FR-004)."""

    cel: FlowCel
    checked: list[CheckedExpression] = field(default_factory=list)

    def issues(self, document: _Document) -> list[LoadIssue]:
        issues: list[LoadIssue] = []
        for found in standalone_expressions(FLOW_SCHEMA, document.data):
            slot = SLOTS.get(found.pointer.split("/")[1])
            if slot is None:
                issues.append(
                    document.issue(
                        UNKNOWN_SLOT, found.pointer, "no slot of the flow takes an expression here"
                    )
                )
            elif slot is not ScopeSlot.approval_scope_selector:
                try:
                    issues.extend(self._check(document, found, slot))
                except CelUnavailableError:
                    return [*issues, _issue(CEL_UNAVAILABLE, document.file, None, _CEL_UNAVAILABLE_MESSAGE)]
        return issues

    def _check(self, document: _Document, found: FoundExpression, slot: ScopeSlot) -> list[LoadIssue]:
        result = self.cel.check(slot, found.text)
        issues = [
            document.expression_issue(
                EXPRESSION,
                found.pointer,
                _offset(found.text, issue.line, issue.column),
                f"this {slot.value} expression doesn't check: {issue.message}",
            )
            for issue in result.issues
        ]
        if not issues and result.output_type not in (None, "bool"):
            message = f"this {slot.value} expression gives {result.output_type}, not bool"
            issues.append(document.expression_issue(NOT_BOOLEAN, found.pointer, 0, message))
        if not issues and result.program is not None:
            self.checked.append(CheckedExpression(found.pointer, slot, result.program))
        return issues


_CEL_UNAVAILABLE_MESSAGE = (
    "no CEL checker of record is available, so the flow's expressions can't be checked and the flow doesn't "
    "load: spec 002's host adapter checks them"
)


def _rule_file(data: Any, kind: RuleListKind) -> str | None:
    rules = data.get("rules") if isinstance(data, dict) else None
    entry = rules.get(kind.value) if isinstance(rules, dict) else None
    file = entry.get("file") if isinstance(entry, dict) else None
    return file if isinstance(file, str) else None


def _none_outputs(document: _Document) -> list[LoadIssue]:
    rule = document.data.get("rule") if isinstance(document.data, dict) else None
    choices = _entries(rule, "match")
    return [
        document.issue(
            FIDELITY_NONE,
            json_pointer("rule", "match", index, "output"),
            'this output is the literal "none", the no-match value only a contributed fidelity list may give',
        )
        for index, choice in choices
        if isinstance(choice.get("output"), str) and _LITERAL_NONE.fullmatch(choice["output"])
    ]


def _fidelity(files: FlowFiles, flow: _Document) -> list[LoadIssue]:
    file = _rule_file(flow.data, RuleListKind.fidelity)
    if file is None:
        return []
    document = _read(files, file)
    if isinstance(document, list):
        return document
    return _contract_issues(document, RULES_SCHEMA) + _none_outputs(document)


def _bundles(document: _Document, bundles: Mapping[RuleListKind, VerifiedRuleList]) -> list[LoadIssue]:
    issues = []
    for kind in RuleListKind:
        if _rule_file(document.data, kind) is None:
            continue
        verified = bundles.get(kind)
        if (
            verified is None
            or verified.kind is not kind
            or verified.bundle.rule_list.kind.value != kind.value
        ):
            message = (
                f"the {kind.value} rule list has no bundle that spec 002's host verified, so it can't run (FR-005): "
                "run benchhand rules compile"
            )
            issues.append(document.issue(BUNDLE_UNVERIFIED, json_pointer("rules", kind.value), message))
    return issues


def _flow_checks(document: _Document) -> Iterable[LoadIssue]:
    # The checks over flow.yaml alone. Each reads the raw document, so each reports its issues even when another
    # check fails.
    # STUB(bhn-mol-g7o.4): once flow/flow 0.3.0 (bhn-mol-g7o.2) lands, the hybrid profile's checks join these as
    # further callables over the same document: every stage in exactly one phase (FR-066); the four commitments on
    # their gates, none dropped or moved, none with asks_user false (FR-027, FR-068, FR-074); and a
    # check_evidence entry that remaps an expected check's bundles (spec 001, "Engine regressions").
    checks: tuple[Callable[[_Document], list[LoadIssue]], ...] = (
        lambda flow: _contract_issues(flow, FLOW_SCHEMA),
        _gate_ids,
        _edge_gates,
        _reapproval_scope,
    )
    for check in checks:
        yield from check(document)


def _in_file_order(issues: Iterable[LoadIssue]) -> tuple[LoadIssue, ...]:
    return tuple(
        sorted(
            issues,
            key=lambda issue: (issue.file != FLOW_FILE, issue.file, issue.line or 0, issue.column or 0),
        )
    )


def load_flow(
    files: FlowFiles,
    *,
    cel: FlowCel | None = None,
    bundles: Mapping[RuleListKind, VerifiedRuleList] | None = None,
) -> FlowLoad:
    """Load flow.yaml from `files`, checking its expressions with `cel` and taking each rule list's verified bundle
    from `bundles`, keyed by kind. Every issue is reported, and the flow loads only when there is none.

    Without `cel`, the default `CelHostUnavailable` refuses the load with `flow.load.cel_unavailable`."""
    verified = {
        kind: VerifiedRuleList(rule_list.kind, rule_list.bundle.model_copy(deep=True))
        for kind, rule_list in (bundles or {}).items()
    }
    document = _read(files, FLOW_FILE)
    if isinstance(document, list):
        return FlowLoad(None, _in_file_order(document))
    expressions = _Expressions(CelHostUnavailable() if cel is None else cel)
    issues = [
        *_flow_checks(document),
        *expressions.issues(document),
        *_fidelity(files, document),
        *_bundles(document, verified),
    ]
    if issues:
        return FlowLoad(None, _in_file_order(issues))
    loaded = LoadedFlow(Flow.model_validate(document.data), tuple(expressions.checked), verified)
    return FlowLoad(loaded, ())
