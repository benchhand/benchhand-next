# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The flow loader (spec 001, US2, FR-003 to FR-005 and FR-007; SC-003): the prototype flow loads clean on the
syntax-only stand-in, and each refusal is reported with its path, line, column and caret, all in one pass."""

from __future__ import annotations

from pathlib import Path

import pytest
from benchhand_core.flow import loader
from benchhand_core.flow.cel import CelHostUnavailable, CelUnavailableError, ScopeSlot
from benchhand_core.flow.definition import FlowLoad, LoadIssue, RuleListKind, VerifiedRuleList
from benchhand_core.flow.loader import load_flow
from benchhand_core.flow.records import read_evaluation_record

from .conftest import FolderFiles, SyntaxOnlyCel, verified_bundles


def _seed(folder: Path, file: str, old: str, new: str) -> str:
    """Replace the one occurrence of `old` in `file`, and give the file's new text."""
    path = folder / file
    text = path.read_text(encoding="utf-8")
    assert text.count(old) == 1, old
    text = text.replace(old, new)
    path.write_text(text, encoding="utf-8")
    return text


def _where(text: str, needle: str) -> tuple[int, int]:
    """The 1-based line and column where the one occurrence of `needle` starts."""
    assert text.count(needle) == 1, needle
    before = text[: text.index(needle)]
    return before.count("\n") + 1, len(before) - (before.rfind("\n") + 1) + 1


def _load(folder: Path, bundles: dict[RuleListKind, VerifiedRuleList] | None = None) -> FlowLoad:
    return load_flow(
        FolderFiles(folder), cel=SyntaxOnlyCel(), bundles=verified_bundles() if bundles is None else bundles
    )


def _only(load: FlowLoad, code: str) -> LoadIssue:
    assert load.flow is None
    assert [issue.code for issue in load.issues] == [code], load.issues
    return load.issues[0]


def _located(issue: LoadIssue, file: str, pointer: str, at: tuple[int, int]) -> None:
    assert (issue.file, issue.pointer, (issue.line, issue.column)) == (file, pointer, at)
    assert issue.caret == " " * (at[1] - 1) + "^"
    finding = issue.finding()
    assert (finding.path, finding.pointer, finding.line, finding.column) == (file, pointer, *at)


def test_the_prototype_flow_loads_clean_on_the_stand_in(flow_folder: Path) -> None:
    cel = SyntaxOnlyCel()
    load = load_flow(FolderFiles(flow_folder), cel=cel, bundles=verified_bundles())
    assert load.issues == ()
    assert load.flow is not None
    assert [gate.id for gate in load.flow.flow.gates][:2] == ["intent", "variant"]
    # Every standalone expression is checked once, against its slot: 42 gate requirements, 5 guards, the VOID scope.
    slots = [slot for slot, _ in cel.checked]
    assert (slots.count(ScopeSlot.gate_requirement), slots.count(ScopeSlot.edge_guard)) == (42, 5)
    assert slots.count(ScopeSlot.void_scope) == 1
    assert len(load.flow.expressions) == len(cel.checked)
    assert load.flow.program("/void_scope") is not None
    assert set(load.flow.rule_lists) == set(RuleListKind)


def test_a_duplicate_key_is_refused_with_its_location(flow_folder: Path) -> None:
    text = _seed(flow_folder, "flow.yaml", "    stage: release\n", "    stage: release\n    stage: release\n")
    issue = _only(_load(flow_folder), loader.DUPLICATE_KEY)
    line, _ = _where(text, "    stage: release\n    stage: release\n")
    _located(issue, "flow.yaml", "/gates/3/stage", (line + 1, 5))


def test_two_gates_with_one_id_are_refused_with_the_second_located(flow_folder: Path) -> None:
    text = _seed(flow_folder, "flow.yaml", "  - id: variant\n", "  - id: intent\n")
    _seed(flow_folder, "flow.yaml", "gate: variant}", "gate: intent}")
    issue = _only(_load(flow_folder), loader.DUPLICATE_GATE)
    line, _ = _where(text, "  - id: intent\n    stage: concept")
    _located(issue, "flow.yaml", "/gates/1/id", (line, 9))
    assert "intent" not in issue.message and issue.excerpt is None


def test_an_edge_naming_an_undeclared_gate_is_refused(flow_folder: Path) -> None:
    text = _seed(flow_folder, "flow.yaml", "gate: variant}", "gate: concept_gate}")
    issue = _only(_load(flow_folder), loader.UNDECLARED_GATE)
    _located(issue, "flow.yaml", "/edges/3/gate", _where(text, "concept_gate"))


def test_a_literal_none_output_of_the_flows_fidelity_list_is_refused(flow_folder: Path) -> None:
    text = _seed(flow_folder, "fidelity.celpolicy", """output: '"F0"'""", """output: '"none"'""")
    issue = _only(_load(flow_folder), loader.FIDELITY_NONE)
    _located(issue, "fidelity.celpolicy", "/rule/match/3/output", _where(text, """'"none"'"""))


def test_a_guard_syntax_error_and_an_undeclared_gate_are_reported_together(flow_folder: Path) -> None:
    # SC-003: one load reports both, each with its location.
    _seed(flow_folder, "flow.yaml", "guard: record.use_case.present}", "guard: record.use_case.present &&}")
    text = _seed(flow_folder, "flow.yaml", "gate: variant}", "gate: concept_gate}")
    load = _load(flow_folder)
    assert [issue.code for issue in load.issues] == [loader.EXPRESSION, loader.UNDECLARED_GATE]
    guard, edge = load.issues
    line, column = _where(text, "record.use_case.present &&")
    # cel-expr-python reports the error at the end of the expression, past the `&&`.
    _located(guard, "flow.yaml", "/edges/0/guard", (line, column + len("record.use_case.present &&")))
    assert guard.excerpt == text.splitlines()[line - 1]
    _located(edge, "flow.yaml", "/edges/3/gate", _where(text, "concept_gate"))


def test_an_error_in_a_folded_block_scalar_lands_on_its_own_source_line(flow_folder: Path) -> None:
    text = _seed(flow_folder, "flow.yaml", "  && has(stage.built_on) &&", "  && has(stage.built_on) & &")
    issue = _only(_load(flow_folder), loader.EXPRESSION)
    line, column = _where(text, "& &")
    assert (issue.pointer, issue.line) == ("/void_scope", line)
    assert issue.excerpt == text.splitlines()[line - 1]
    assert issue.column is not None and column <= issue.column <= column + 2


def test_a_file_that_isnt_yaml_gives_one_structural_finding_with_its_line(flow_folder: Path) -> None:
    text = _seed(
        flow_folder,
        "flow.yaml",
        "  dispatch: {file: dispatch.celpolicy, rules_version: 1}",
        "  dispatch: {file: [",
    )
    issue = _only(_load(flow_folder), loader.NOT_YAML)
    line, _ = _where(text, "  rigor: {file")
    assert issue.line == line
    assert issue.excerpt is None and "dispatch" not in issue.message


def test_without_a_cel_host_the_load_is_refused(flow_folder: Path) -> None:
    load = load_flow(FolderFiles(flow_folder), bundles=verified_bundles())
    assert load.flow is None
    assert [issue.code for issue in load.issues] == [loader.CEL_UNAVAILABLE]
    with pytest.raises(CelUnavailableError):
        CelHostUnavailable().eval(object(), {})


def test_a_rule_list_without_a_verified_bundle_is_refused(flow_folder: Path) -> None:
    bundles = verified_bundles()
    del bundles[RuleListKind.dispatch]
    bundles[RuleListKind.rigor] = bundles[RuleListKind.fidelity]  # bound to another list
    load = _load(flow_folder, bundles)
    assert [(issue.code, issue.pointer) for issue in load.issues] == [
        (loader.BUNDLE_UNVERIFIED, "/rules/dispatch"),
        (loader.BUNDLE_UNVERIFIED, "/rules/rigor"),
    ]
    assert load.flow is None


def test_a_flow_that_sets_the_reapproval_scope_is_refused_naming_the_approvals_spec(
    flow_folder: Path,
) -> None:
    text = _seed(flow_folder, "flow.yaml", "\nrules:\n", '\nreapproval_scope: "true"\n\nrules:\n')
    issue = _only(_load(flow_folder), loader.REAPPROVAL_SCOPE)
    _located(issue, "flow.yaml", "/reapproval_scope", _where(text, '"true"'))
    assert "approvals spec" in issue.message


def test_a_value_that_breaks_the_flow_contract_is_located_without_its_text(flow_folder: Path) -> None:
    text = _seed(flow_folder, "flow.yaml", "{from: ground, to: intent,", "{from: ground, to: nowhere,")
    issue = _only(_load(flow_folder), loader.CONTRACT)
    _located(issue, "flow.yaml", "/edges/0/to", _where(text, "nowhere"))
    assert "nowhere" not in issue.message


@pytest.mark.skip(
    reason="type checks need spec 002's host adapter, which the stand-in can't replace (bead bhn-fl87)"
)
def test_a_requirement_that_gives_a_number_is_refused(flow_folder: Path) -> None:
    text = _seed(flow_folder, "flow.yaml", "- record.frozen.present\n", "- record.made_parts.size()\n")
    issue = _only(_load(flow_folder), loader.NOT_BOOLEAN)
    _located(issue, "flow.yaml", "/gates/3/requires/human/1", _where(text, "record.made_parts.size()"))


def test_a_malformed_record_gives_findings_before_any_evaluation(lamp_arm: Path) -> None:
    assert read_evaluation_record(lamp_arm).record is not None
    product = lamp_arm / "hw" / "product.yaml"
    product.write_text(product.read_text(encoding="utf-8").replace("record_version: 3", "record_version: [3"))
    read = read_evaluation_record(lamp_arm)
    assert read.record is None
    assert [finding.path for finding in read.findings] == ["hw/product.yaml"]
