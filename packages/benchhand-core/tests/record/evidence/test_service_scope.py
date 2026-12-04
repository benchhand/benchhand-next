# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The service-class table and its scope judgement (spec 007, FR-032, FR-033, SC-009; IR-049).

The oracle is service_scope.412b5d9.json, the prototype's `in_release_scope` answer and SERVICE_POLICY values at
release.toml reference_commit 412b5d9, written by capture_service_scope_412b5d9.py. The scope halves of
reference/skills/cad-record/tests/test_evidence.py:753, :756, :768, :782, :791 and :795 are ported below.
"""

from __future__ import annotations

import copy
import json
import shutil
import subprocess
from collections import defaultdict
from dataclasses import replace
from datetime import date
from importlib.resources import files
from pathlib import Path
from typing import Any

import pytest
import yaml
from benchhand_contracts.models.record.common_schema import ServiceClass
from benchhand_contracts.models.record.service_scope_schema import (
    BenchhandServiceClassTableServiceScopeYamlProvisional as ServiceScopeTable,
)
from benchhand_core.record import contracts
from benchhand_core.record.evidence import scope
from benchhand_core.record.evidence.assess import assess
from benchhand_core.record.evidence.reader import read_built_version
from benchhand_core.record.evidence.use_case import assess_use_case
from benchhand_core.record.evidence.view import RecordView, view
from benchhand_core.record.evidence.waivers import service_class
from benchhand_core.record.store import load_record

ORACLE = json.loads((Path(__file__).parent / "service_scope.412b5d9.json").read_text(encoding="utf-8"))
LEVELS: list[str] = ORACLE["levels"]
NO_CLASS: str = ORACLE["no_class"]
CLASSES = sorted(ORACLE["classes"])
RECORD_CLASSES = {member.value for member in ServiceClass} - {"unknown"}
REPO = Path(__file__).resolve().parents[5]
TABLE = REPO / "packages/benchhand-core/src/benchhand_core/record/evidence/data/service-scope.yaml"
# the generated contract artifacts, which may spell the classes out
GENERATED = tuple(
    f"packages/benchhand-contracts/src/benchhand_contracts/{kind}/"
    for kind in ("models", "schemas", "examples")
)
UNKNOWN_CLASS = "the service class is unknown"
TODAY = date(2026, 6, 1)

# reference/skills/cad-record/tests/test_evidence.py:54-58 and the levels of those obligations
CREEP = "engineering.creep"
STRENGTH = "engineering.strength"
TRIAL = {"family": "process.fdm.trial", "level": "physically_validated"}
EXPORT = {"family": "export.3mf", "level": "cad_valid"}


def shipped_data() -> dict[str, Any]:
    raw = (files("benchhand_core.record.evidence") / "data" / scope.TABLE_FILE).read_bytes()
    return yaml.safe_load(raw)


def table_of(data: Any) -> scope.ScopeTable:
    return scope.read_table(yaml.safe_dump(data).encode("utf-8"))


def obligation(family: str, level: str) -> dict[str, str]:
    return {"family": family, "level": level}


def with_class(record: RecordView, value: str) -> RecordView:
    use_case = {**record.use_case, "service_class": {"status": "known", "value": value}}
    return replace(record, product={**record.product, "use_case": use_case})


def finding_codes(root: Path) -> set[str]:
    record = load_record(root)
    built = read_built_version(root, record, "v1", shipped_guidelines=None)
    return {finding.code for finding in assess(record, built, TODAY).findings}


# --- the shipped table ------------------------------------------------------------------------------------------


def test_the_shipped_table_keeps_its_contract() -> None:
    data = shipped_data()
    assert contracts.violations(scope.CONTRACT, data) == []
    assert ServiceScopeTable.model_validate(data).always_in_scope == ["requirement.", "policy."]
    assert scope.shipped().findings == ()


def test_the_table_is_read_once_per_process() -> None:
    assert scope.shipped() is scope.shipped()


def test_the_class_keys_are_the_record_service_classes_without_unknown() -> None:
    assert set(scope.service_classes()) == RECORD_CLASSES
    assert len(scope.service_classes()) == len(RECORD_CLASSES)


@pytest.mark.parametrize("name", CLASSES)
def test_each_class_policy_equals_the_prototype(name: str) -> None:
    """FR-032: families, levels, claims and trial are SERVICE_POLICY's; waivers is false exactly where a waiver
    draws release.waiver_forbidden (evidence.py:568-577)."""
    captured = ORACLE["classes"][name]
    policy = scope.policy(name)
    assert policy is not None
    assert policy.families == (captured["family_prefixes"] or "all")
    assert [level.value for level in policy.levels] == captured["levels"]
    assert [level.value for level in policy.claims] == captured["claims"]
    assert policy.trial is captured["trial"]
    forbidden = any("release.waiver_forbidden" in codes for codes in captured["waivers"].values())
    assert policy.waivers is not forbidden
    if policy.waivers:
        physical = captured["waivers"]["physically_validated"]
        assert ("release.trial_not_permitted" in physical) is not policy.trial


def test_the_table_covers_the_prototype_classes() -> None:
    assert set(CLASSES) == set(scope.service_classes())


def test_a_policy_is_a_copy() -> None:
    policy = scope.policy("appearance_concept")
    assert policy is not None and isinstance(policy.families, list)
    policy.families.append("engineering.")
    assert not scope.in_scope(obligation(CREEP, "cad_valid"), "appearance_concept")


# --- the scope judgement ----------------------------------------------------------------------------------------


def test_the_scope_judgement_equals_the_prototype_for_every_family_level_and_class() -> None:
    """SC-009: every family required_checks emits, at every level, for every class and for no class."""
    differing = [
        (family, level, name, expected)
        for family, by_level in ORACLE["scope"].items()
        for level, by_class in by_level.items()
        for name, expected in by_class.items()
        if scope.in_scope(obligation(family, level), None if name == NO_CLASS else name) is not expected
    ]
    assert differing == []
    assert set(LEVELS) == {level for by_level in ORACLE["scope"].values() for level in by_level}


@pytest.mark.parametrize("name", CLASSES)
def test_requirement_and_policy_families_are_in_scope_for_every_class(name: str) -> None:
    for prefix in ("requirement.", "policy."):
        for level in LEVELS:
            assert scope.in_scope(obligation(f"{prefix}{level}", level), name)
            assert scope.in_scope(obligation(f"{prefix}any_family", level), name)


@pytest.mark.parametrize("unknown", [None, "", "unknown", "bespoke_class"])
def test_an_unknown_or_absent_class_keeps_every_obligation_in_scope(unknown: str | None) -> None:
    for family in ORACLE["scope"]:
        for level in LEVELS:
            assert scope.in_scope(obligation(family, level), unknown), (family, level)


def test_the_judgement_takes_the_obligation_model() -> None:
    from benchhand_contracts.models.record.common_schema import Obligation

    model = Obligation.model_validate(
        {"id": "engineering.creep@TST-0001", "family": CREEP, "subject": {"PN": "TST-0001"},
         "level": "simulation_supported", "stage": "analysis", "basis": "TST-0001"}
    )  # fmt: skip
    assert not scope.in_scope(model, "appearance_concept")
    assert scope.in_scope(model, "functional_demo")


# --- the ported reference cases ---------------------------------------------------------------------------------


def test_with_no_service_class_every_obligation_is_in_scope() -> None:
    """test_evidence.py:753, the scope half: an unknown class leaves nothing out of scope. Its
    release.service_class finding is release packaging's."""
    for item in (obligation(CREEP, "simulation_supported"), TRIAL, EXPORT):
        assert scope.in_scope(item, None)
        assert scope.in_scope(item, "unknown")


def test_an_appearance_release_leaves_physical_and_engineering_obligations_out_of_scope() -> None:
    """test_evidence.py:756: creep and strength, and a physical trial, are out of scope for an appearance release,
    and an approved requirement's evidence is always in scope."""
    for family in (CREEP, STRENGTH):
        assert not any(scope.in_scope(obligation(family, level), "appearance_concept") for level in LEVELS)
    assert not scope.in_scope(TRIAL, "appearance_concept")
    requirement = obligation("requirement.physically_validated", "physically_validated")
    assert scope.in_scope(requirement, "appearance_concept"), (
        "an approved requirement's evidence is always in scope"
    )


@pytest.mark.parametrize("name", CLASSES)
def test_the_3mf_export_is_in_scope_for_every_service_class(name: str) -> None:
    """test_evidence.py:768: export.3mf is a make-stage check that every class lists."""
    assert scope.in_scope(EXPORT, name)


def test_a_fit_prototype_owes_its_trial_and_may_waive_it_as_a_trial() -> None:
    """test_evidence.py:782, the scope half: the trial is in scope for fit_assembly, which permits a trial."""
    assert scope.in_scope(TRIAL, "fit_assembly")
    policy = scope.policy("fit_assembly")
    assert policy is not None and policy.trial and policy.waivers


def test_production_is_never_a_trial_and_safety_critical_takes_no_waiver() -> None:
    """test_evidence.py:791, as table values: the release findings themselves are release packaging's."""
    production, safety = scope.policy("production"), scope.policy("safety_critical")
    assert production is not None and not production.trial and production.waivers
    assert safety is not None and not safety.trial and not safety.waivers


def test_a_class_claims_only_its_levels() -> None:
    """test_evidence.py:795, as table values: an appearance release claims no engineering evidence."""
    appearance, working = scope.policy("appearance_concept"), scope.policy("working_prototype")
    assert appearance is not None and working is not None
    assert "simulation_supported" not in {level.value for level in appearance.claims}
    assert "cad_valid" in {level.value for level in appearance.claims}
    assert "simulation_supported" in {level.value for level in working.claims}


# --- a malformed table ------------------------------------------------------------------------------------------


def _without_production(data: dict[str, Any]) -> None:
    del data["classes"]["production"]


def _with_unknown(data: dict[str, Any]) -> None:
    data["classes"]["unknown"] = copy.deepcopy(data["classes"]["production"])


def _without_claims(data: dict[str, Any]) -> None:
    del data["classes"]["fit_assembly"]["claims"]


def _repeated_level(data: dict[str, Any]) -> None:
    data["classes"]["production"]["levels"] = ["cad_valid", "cad_valid"]


def _bad_prefix(data: dict[str, Any]) -> None:
    data["always_in_scope"] = ["Requirement."]


@pytest.mark.parametrize(
    "change", [_without_production, _with_unknown, _without_claims, _repeated_level, _bad_prefix]
)
def test_a_table_breaking_its_contract_or_classes_is_a_named_finding(change: Any) -> None:
    data = shipped_data()
    change(data)
    table = table_of(data)
    assert table.table is None
    assert [(f.code, f.severity.value, f.path) for f in table.findings] == [
        (scope.TABLE_REFUSED, "error", scope.TABLE_PATH)
    ]


@pytest.mark.parametrize("raw", [b"classes: [", b"\xff\xfe", b"a: 1\n---\nb: 2\n", b""])
def test_a_table_that_does_not_read_is_a_named_finding(raw: bytes) -> None:
    table = scope.read_table(raw)
    assert table.table is None
    assert [f.code for f in table.findings] == [scope.TABLE_REFUSED]


def test_a_missing_table_is_a_named_finding(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(scope, "files", lambda _package: tmp_path)
    table = scope.shipped.__wrapped__()
    assert table.table is None
    assert [f.code for f in table.findings] == [scope.TABLE_REFUSED]


def test_a_refused_table_keeps_every_obligation_in_scope_and_names_why(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    refused = scope.read_table(b"classes: [")
    monkeypatch.setattr(scope, "shipped", lambda: refused)
    assert scope.service_classes() == ()
    assert scope.policy("production") is None
    assert scope.in_scope(obligation(CREEP, "simulation_supported"), "appearance_concept")
    assert [f.code for f in scope.shipped().findings] == [scope.TABLE_REFUSED]


# --- the consumers (FR-033) -------------------------------------------------------------------------------------


def test_the_assessment_takes_its_class_list_from_the_table(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A class the table keys is known to the assessment; take it out of the table and the assessment reads it as
    unknown, while a class the table still keys stays known."""
    record = with_class(view(load_record(lamp_arm)), "production")
    assert service_class(record) == "production"
    assert UNKNOWN_CLASS not in assess_use_case(record).blocking
    data = shipped_data()
    _without_production(data)
    narrowed = scope.ScopeTable(ServiceScopeTable.model_validate(data))
    monkeypatch.setattr(scope, "shipped", lambda: narrowed)
    assert service_class(record) is None
    assert UNKNOWN_CLASS in assess_use_case(record).blocking
    fit = with_class(record, "fit_assembly")
    assert service_class(fit) == "fit_assembly"
    assert UNKNOWN_CLASS not in assess_use_case(fit).blocking


def test_the_assessment_names_a_refused_table(
    built: tuple[Path, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    root, _ = built
    assert scope.TABLE_REFUSED not in finding_codes(root)
    refused = scope.read_table(b"classes: [")
    monkeypatch.setattr(scope, "shipped", lambda: refused)
    assert scope.TABLE_REFUSED in finding_codes(root)


def test_no_second_service_class_list_exists_in_the_package_sources() -> None:
    """FR-033: outside the table and the generated contract artifacts, no package source names two classes."""
    git = shutil.which("git")
    assert git is not None
    pattern = "|".join(sorted(RECORD_CLASSES))
    found = subprocess.run(
        [git, "grep", "-I", "-o", "-w", "-E", pattern, "--", ":(glob)packages/*/src/**"],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
    )
    assert found.returncode in (0, 1), found.stderr
    named: dict[str, set[str]] = defaultdict(set)
    for line in found.stdout.splitlines():
        path, _, name = line.rpartition(":")
        named[path].add(name)
    assert str(TABLE.relative_to(REPO)) in named
    lists = {
        path
        for path, names in named.items()
        if len(names) > 1 and path != str(TABLE.relative_to(REPO)) and not path.startswith(GENERATED)
    }
    assert lists == set()
