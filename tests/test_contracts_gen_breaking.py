# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The breaking-change check in contracts_gen.breaking, against the rules in docs/contract/versioning.md."""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import tomllib
from pathlib import Path
from typing import Any
from urllib.parse import unquote

import pytest
from contracts_gen import breaking_fingerprint
from contracts_gen.breaking import compare, compare_contracts, contracts_against, last_release_tag
from contracts_gen.breaking_allow import allow_file_name, run_check
from contracts_gen.breaking_fingerprint import Unfingerprintable, fingerprint
from contracts_gen.sources import SCHEMAS_OUT
from jsonschema import Draft202012Validator

WIDGET_ID = "https://example.invalid/widget.schema.json"
OBJECT: dict[str, Any] = {
    "type": "object",
    "properties": {
        "name": {"type": "string", "maxLength": 40},
        "kind": {"enum": ["kernel", "check"]},
        "count": {"type": "integer", "minimum": 0},
    },
    "required": ["name"],
    "$defs": {"Name": {"type": "string"}},
}


def _with(**changes: Any) -> dict[str, Any]:
    schema = json.loads(json.dumps(OBJECT))
    for pointer, value in changes.items():
        *parents, key = pointer.split("__")
        node = schema
        for part in parents:
            node = node[part]
        if value is None:
            del node[key]
        else:
            node[key] = value
    return schema


@pytest.mark.parametrize(
    ("new", "rule", "pointer"),
    [
        (_with(properties__count=None), "property-removed", "/properties/count"),
        (_with(**{"$defs": {}}), "definition-removed", "/$defs/Name"),
        (_with(required=["name", "kind"]), "required-added", "/required"),
        (_with(properties__kind={"enum": ["kernel"]}), "enum-value-removed", "/properties/kind/enum"),
        (_with(properties__count={"type": "string"}), "type-narrowed", "/properties/count/type"),
        (
            _with(properties__name={"type": "string", "maxLength": 20}),
            "bound-tightened",
            "/properties/name/maxLength",
        ),
        (_with(additionalProperties=False), "schema-closed", "/additionalProperties"),
        (_with(additionalProperties={"type": "string"}), "schema-constrained", "/additionalProperties"),
    ],
    ids=lambda value: value if isinstance(value, str) and not value.startswith("/") else None,
)
def test_compare_reports_a_breaking_change(new: dict[str, Any], rule: str, pointer: str) -> None:
    assert [(change.rule, change.pointer) for change in compare(OBJECT, new)] == [(rule, pointer)]


@pytest.mark.parametrize(
    "new",
    [
        _with(properties__extra={"type": "string"}),
        _with(properties__kind={"enum": ["kernel", "check", "render"]}),
        _with(properties__name={"type": "string", "maxLength": 80}),
        _with(properties__count={"type": "number", "minimum": 0}),
        _with(required=[]),
        _with(**{"$defs": {"Name": {"type": "string"}, "Other": {"type": "integer"}}}),
        _with(description="documentation only"),
    ],
    ids=[
        "optional-property",
        "enum-widened",
        "bound-loosened",
        "type-widened",
        "required-dropped",
        "definition-added",
        "description",
    ],
)
def test_compare_accepts_a_compatible_change(new: dict[str, Any]) -> None:
    assert list(compare(OBJECT, new)) == []


COVERAGE: dict[str, Any] = {
    "type": "object",
    "properties": {"status": {"enum": ["pass", "fail", "unknown"]}, "reason": {"type": "string"}},
    "required": ["status"],
    "additionalProperties": False,
    "allOf": [{"if": {"properties": {"status": {"const": "unknown"}}}, "then": {"required": ["reason"]}}],
}


def _kind(kind: str, **properties: Any) -> dict[str, Any]:
    """An object told apart from the other branches of a oneOf by its required ``kind``."""
    return {
        "type": "object",
        "properties": {"kind": {"const": kind}, "size": {"type": "integer"}, **properties},
        "required": ["kind"],
        "additionalProperties": False,
    }


def _changes(old: dict[str, Any], new: dict[str, Any]) -> list[tuple[str, str]]:
    [report] = compare_contracts({"w.schema.json": old}, {"w.schema.json": new})
    return [(change.rule, change.pointer) for change in report.changes]


@pytest.mark.parametrize(
    ("old", "new", "instance", "rule", "pointer"),
    [
        (
            COVERAGE,
            {**COVERAGE, "allOf": [{**COVERAGE["allOf"][0], "else": {"required": ["reason"]}}]},
            {"status": "pass"},
            "schema-constrained",
            "/allOf/0/else",
        ),
        (
            {"oneOf": [{"type": "integer"}, {"type": "string"}]},
            {"oneOf": [{"type": "integer"}, {"type": "string"}, {"type": "number"}]},
            1,
            "unproven-change",
            "/oneOf",
        ),
        (
            {
                "oneOf": [{"$ref": "#/$defs/Count"}, {"type": "string"}],
                "$defs": {"Count": {"type": "integer"}},
            },
            {"oneOf": [{"$ref": "#/$defs/Count"}, {"type": "string"}], "$defs": {"Count": {}}},
            "text",
            "unproven-change",
            "/$defs/Count",
        ),
        (
            {"not": {"type": "string", "maxLength": 1}},
            {"not": {"type": "string"}},
            "ab",
            "unproven-change",
            "/not",
        ),
        (
            {"if": {"required": ["a"], "properties": {"a": {"const": 1}}}, "then": {"required": ["b"]}},
            {"if": {"required": ["a"]}, "then": {"required": ["b"]}},
            {"a": 2},
            "unproven-change",
            "/if",
        ),
        (
            {"type": "object", "additionalProperties": {"type": "string"}},
            {
                "type": "object",
                "properties": {"x": {"const": "y"}},
                "additionalProperties": {"type": "string"},
            },
            {"x": "z"},
            "const-changed",
            "/properties/x/const",
        ),
        (
            {"prefixItems": [{"type": "string"}]},
            {"prefixItems": [{"type": "string"}, {"type": "integer"}]},
            ["a", "b"],
            "unproven-change",
            "/prefixItems",
        ),
        (
            {"contains": {"type": "string"}, "minContains": 0},
            {"contains": {"type": "string"}},
            [1],
            "bound-tightened",
            "/minContains",
        ),
    ],
    ids=[
        "else-added",
        "overlapping-oneOf-branch",
        "oneOf-target-widened",
        "not-widened",
        "if-widened",
        "property-under-additionalProperties",
        "prefixItems-extended",
        "minContains-default",
    ],
)
def test_a_change_that_rejects_an_old_valid_instance_is_reported(
    old: dict[str, Any], new: dict[str, Any], instance: Any, rule: str, pointer: str
) -> None:
    assert Draft202012Validator(old).is_valid(instance)
    assert not Draft202012Validator(new).is_valid(instance)
    assert _changes(old, new) == [(rule, pointer)]


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ({"type": "integer", "oneOf": [{"minimum": 0}, {"maximum": -10}]}, {"type": "integer"}),
        (COVERAGE, {**COVERAGE, "allOf": []}),
        (
            {"oneOf": [{"type": "integer", "description": "a count"}, {"type": "string"}]},
            {"oneOf": [{"type": "integer", "description": "how many"}, {"type": "string"}]},
        ),
        (
            {"properties": {"n": {"$ref": "#/$defs/Count"}}, "$defs": {"Count": {"type": "integer"}}},
            {"properties": {"n": {"$ref": "#/$defs/Count"}}, "$defs": {"Count": {"type": "number"}}},
        ),
        (
            {
                "oneOf": [{"$ref": "#/$defs/A"}, {"$ref": "#/$defs/B"}],
                "$defs": {"A": _kind("a"), "B": _kind("b")},
            },
            {
                "oneOf": [{"$ref": "#/$defs/A"}, {"$ref": "#/$defs/B"}, {"$ref": "#/$defs/C"}],
                "$defs": {"A": _kind("a", size={"type": "number"}), "B": _kind("b"), "C": _kind("c")},
            },
        ),
    ],
    ids=[
        "oneOf-removed",
        "conditional-removed",
        "oneOf-description",
        "def-widened-outside-oneOf",
        "discriminated-oneOf-widened",
    ],
)
def test_a_widening_change_is_accepted(old: dict[str, Any], new: dict[str, Any]) -> None:
    assert _changes(old, new) == []


AMOUNT: dict[str, Any] = {
    "description": "an amount",
    "type": "object",
    "properties": {"value": {"type": "number"}, "units": {"enum": ["mm", "m"]}},
    "required": ["units"],
}
AMOUNT_USERS = [
    {"properties": {"a": {"$ref": "#/$defs/amount"}}},
    {"oneOf": [{"$ref": "#/$defs/amount"}, {"type": "string"}]},
]
BOX: dict[str, Any] = {
    "box": {
        "type": "object",
        "properties": {
            "wide": {"type": "number"},
            "narrow": {"type": "integer"},
            "a/b~c": {"type": "number"},
        },
    }
}
"""common/lib's definitions, which nested $refs point into."""


def _moved_amount(
    user: dict[str, Any],
    target: dict[str, Any],
    name: str = "amount",
    old_amount: dict[str, Any] = AMOUNT,
    fragment: str | None = None,
) -> list[tuple[str, str]]:
    """The changes when record/common's amount becomes a bare $ref to ``name`` in common/amount, which
    defines ``target``, or to ``fragment`` there when given. common/lib defines BOX for both sides."""
    old = {
        "record/common.schema.json": {"$defs": {"amount": old_amount}, **user},
        "common/lib.schema.json": {"$defs": BOX},
    }
    alias = {"$ref": f"../common/amount.schema.json#{fragment or f'/$defs/{name}'}"}
    new = {
        "record/common.schema.json": {"$defs": {"amount": alias}, **user},
        "common/amount.schema.json": {"$defs": {"amount": target}},
        "common/lib.schema.json": {"$defs": BOX},
    }
    return [
        (change.rule, change.pointer) for report in compare_contracts(old, new) for change in report.changes
    ]


@pytest.mark.parametrize("user", AMOUNT_USERS, ids=["property", "oneOf"])
def test_a_bare_ref_to_an_equal_definition_is_unchanged(user: dict[str, Any]) -> None:
    assert _moved_amount(user, {**AMOUNT, "description": "moved, and described again"}) == []


@pytest.mark.parametrize("user", AMOUNT_USERS, ids=["property", "oneOf"])
def test_a_bare_ref_to_a_definition_that_differs_in_one_keyword_is_reported(user: dict[str, Any]) -> None:
    changes = _moved_amount(user, {**AMOUNT, "required": ["units", "value"]})
    assert ("ref-changed", "/$defs/amount/$ref") in changes


@pytest.mark.parametrize("user", AMOUNT_USERS, ids=["property", "oneOf"])
def test_a_bare_ref_that_names_no_definition_is_reported(user: dict[str, Any]) -> None:
    assert _moved_amount(user, AMOUNT, name="missing") == [("ref-unresolved", "/$defs/amount/$ref")]


@pytest.mark.parametrize(("before", "after"), [(True, 1), (1, True), (1, 1.0), (0, False)])
def test_a_bare_ref_to_a_target_whose_value_differs_in_json_type_is_reported(before: Any, after: Any) -> None:
    """Python's == says True == 1 == 1.0; as JSON they are different values."""
    old_amount = {**AMOUNT, "properties": {**AMOUNT["properties"], "flag": {"const": before}}}
    target = {**AMOUNT, "properties": {**AMOUNT["properties"], "flag": {"const": after}}}
    changes = _moved_amount({}, target, old_amount=old_amount)
    assert ("ref-changed", "/$defs/amount/$ref") in changes


@pytest.mark.parametrize(
    ("old", "new", "rule", "pointer"),
    [
        ({"const": True}, {"const": 1}, "const-changed", "/const"),
        ({"const": 1}, {"const": 1.0}, "const-changed", "/const"),
        ({"enum": [True, "a"]}, {"enum": [1, "a"]}, "enum-value-removed", "/enum"),
        ({"not": {"const": False}}, {"not": {"const": 0}}, "unproven-change", "/not"),
    ],
)
def test_an_inline_value_that_differs_in_json_type_is_reported(
    old: dict[str, Any], new: dict[str, Any], rule: str, pointer: str
) -> None:
    assert [(change.rule, change.pointer) for change in compare(old, new)] == [(rule, pointer)]


def _moved_inline(target: dict[str, Any], fragment: str = "/$defs/amount") -> list[tuple[str, str]]:
    """The changes when record/widget's inline property ``a``, AMOUNT, becomes a bare $ref to
    ``fragment`` in common/amount, which defines ``target``."""
    old = {"record/widget.schema.json": {"type": "object", "properties": {"a": AMOUNT}}}
    alias = {"$ref": f"../common/amount.schema.json#{fragment}"}
    new = {
        "record/widget.schema.json": {"type": "object", "properties": {"a": alias}},
        "common/amount.schema.json": {"$defs": {"amount": target}},
    }
    return [
        (change.rule, change.pointer) for report in compare_contracts(old, new) for change in report.changes
    ]


def test_an_inline_schema_replaced_by_a_bare_ref_to_an_equal_definition_is_unchanged() -> None:
    assert _moved_inline({**AMOUNT, "description": "moved"}) == []


def test_an_inline_schema_replaced_by_a_bare_ref_to_a_different_definition_is_reported() -> None:
    changes = _moved_inline({**AMOUNT, "required": ["units", "value"]})
    assert ("ref-changed", "/properties/a/$ref") in changes


def test_an_inline_schema_replaced_by_a_dangling_bare_ref_is_reported() -> None:
    assert _moved_inline(AMOUNT, "/$defs/missing") == [("ref-unresolved", "/properties/a/$ref")]


def test_a_bare_ref_to_a_narrower_nested_target_is_reported() -> None:
    """The $refs inside both sides point into one definition, common/lib's box, at different properties:
    the old amount's value is box's number, the target's is box's integer."""
    old_amount = {
        **AMOUNT,
        "properties": {
            **AMOUNT["properties"],
            "value": {"$ref": "../common/lib.schema.json#/$defs/box/properties/wide"},
        },
    }
    target = {
        **AMOUNT,
        "properties": {
            **AMOUNT["properties"],
            "value": {"$ref": "lib.schema.json#/$defs/box/properties/narrow"},
        },
    }
    changes = _moved_amount({}, target, old_amount=old_amount)
    assert ("ref-changed", "/$defs/amount/$ref") in changes


def test_a_bare_ref_to_an_equal_nested_target_is_unchanged() -> None:
    """The alias names a property inside a definition, with an RFC 6901 escaped name."""
    new = {
        "record/widget.schema.json": {
            "$defs": {"n": {"$ref": "../common/lib.schema.json#/$defs/box/properties/a~1b~0c"}}
        },
        "common/lib.schema.json": {"$defs": BOX},
    }
    old = {"record/widget.schema.json": {"$defs": {"n": {"type": "number", "description": "n"}}}}
    assert [change.rule for report in compare_contracts(old, new) for change in report.changes] == []


def test_a_bare_ref_to_a_dangling_nested_target_is_reported() -> None:
    changes = _moved_amount({}, AMOUNT, fragment="/$defs/amount/properties/missing")
    assert changes == [("ref-unresolved", "/$defs/amount/$ref")]


def _aliased_branch(index: str) -> list[tuple[str, str]]:
    """The changes when record/widget's ``n``, a number, becomes a bare $ref to branch ``index`` of an
    eleven-branch anyOf in common/lib, whose every branch is a number."""
    branches = [{"type": "number"}] * 11
    old = {"record/widget.schema.json": {"$defs": {"n": {"type": "number"}}}}
    new = {
        "record/widget.schema.json": {
            "$defs": {"n": {"$ref": f"../common/lib.schema.json#/$defs/any/anyOf/{index}"}}
        },
        "common/lib.schema.json": {"$defs": {"any": {"anyOf": branches}}},
    }
    return [
        (change.rule, change.pointer) for report in compare_contracts(old, new) for change in report.changes
    ]


@pytest.mark.parametrize("index", ["0", "10"])
def test_a_bare_ref_to_an_array_index_resolves(index: str) -> None:
    assert _aliased_branch(index) == []


@pytest.mark.parametrize("index", ["00", "01", "-1"])
def test_a_bare_ref_to_an_index_outside_rfc_6901_is_dangling(index: str) -> None:
    """An RFC 6901 array index is 0 or digits without a leading zero, as Ajv reads it."""
    assert _aliased_branch(index) == [("ref-unresolved", "/$defs/n/$ref")]


def test_an_equal_alias_under_not_is_reported_as_a_change() -> None:
    """A limit, pinned so that changing it is deliberate: the equal-definition exemption doesn't reach
    under ``not``, a strict keyword that must match, so an equivalent alias there is reported."""
    old = {"record/widget.schema.json": {"not": {"type": "string"}}}
    new = {
        "record/widget.schema.json": {"not": {"$ref": "../common/lib.schema.json#/$defs/s"}},
        "common/lib.schema.json": {"$defs": {"s": {"type": "string"}}},
    }
    changes = [
        (change.rule, change.pointer) for report in compare_contracts(old, new) for change in report.changes
    ]
    assert changes == [("unproven-change", "/not")]


@pytest.mark.parametrize(
    ("before", "target", "rule"),
    [(True, True, "schema-constrained"), ({}, True, "ref-changed")],
    ids=["boolean-old", "boolean-target"],
)
def test_an_equal_alias_with_a_boolean_schema_is_reported_as_a_change(
    before: Any, target: Any, rule: str
) -> None:
    """A limit, pinned so that changing it is deliberate: the exemption compares object schemas only,
    so ``true`` or ``{}`` replaced by a bare $ref to ``true`` is reported."""
    old = {"record/widget.schema.json": {"type": "object", "properties": {"a": before}}}
    new = {
        "record/widget.schema.json": {
            "type": "object",
            "properties": {"a": {"$ref": "../common/lib.schema.json#/$defs/anything"}},
        },
        "common/lib.schema.json": {"$defs": {"anything": target}},
    }
    changes = [
        (change.rule, change.pointer) for report in compare_contracts(old, new) for change in report.changes
    ]
    assert [change_rule for change_rule, _ in changes] == [rule]


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)


def _write_contract(repo: Path, schema: dict[str, Any]) -> None:
    path = repo / SCHEMAS_OUT / "record" / "widget.schema.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(schema))


@pytest.fixture
def released_repo(tmp_path: Path) -> Path:
    """A repository whose published record/widget.schema.json was released as v1.0.0."""
    _git(tmp_path, "init", "-q")
    _write_contract(tmp_path, {"$id": WIDGET_ID, "x-version": "1.0.0", **OBJECT})
    _git(tmp_path, "add", ".")
    _git(tmp_path, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "release")
    _git(tmp_path, "tag", "v1.0.0")
    return tmp_path


def test_a_breaking_change_needs_a_major_bump_over_the_release_tag(released_repo: Path) -> None:
    assert last_release_tag(released_repo) == "v1.0.0"
    breaking = {"$id": WIDGET_ID, **_with(required=["name", "kind"])}

    _write_contract(released_repo, {**breaking, "x-version": "1.1.0"})
    [report] = _check_against(released_repo, "v1.0.0")
    assert not report.allowed
    assert [change.rule for change in report.changes] == ["required-added"]

    _write_contract(released_repo, {**breaking, "x-version": "2.0.0"})
    [report] = _check_against(released_repo, "v1.0.0")
    assert report.allowed


def _check_against(repo: Path, base: str) -> list[Any]:
    return compare_contracts(*contracts_against(repo, base))


def test_removing_a_released_contract_is_breaking(released_repo: Path) -> None:
    (released_repo / SCHEMAS_OUT / "record" / "widget.schema.json").unlink()
    (released_repo / SCHEMAS_OUT / "record" / "other.schema.json").write_text(
        json.dumps({"$id": "https://example.invalid/other.schema.json", **OBJECT})
    )
    [report] = _check_against(released_repo, "v1.0.0")
    assert not report.allowed
    assert [change.rule for change in report.changes] == ["schema-removed"]


def test_no_release_tag_means_nothing_to_compare(tmp_path: Path) -> None:
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "x")
    assert last_release_tag(tmp_path) is None


# The allowances (docs/contract/versioning.md, Allowed changes), on a synthetic allow directory.

WIDGET = "record/widget.schema.json"
WIDGET_FILE = "record%2Fwidget.toml"


def _fingerprint(**sides: Any) -> str:
    """The documented fingerprint, computed here independently of the code under test."""
    text = json.dumps(sides, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


REQUIRED_ADDED: dict[str, str] = {
    "contract": WIDGET,
    "pointer": "/required",
    "rule": "required-added",
    "from_version": "1.0.0",
    "to_version": "1.1.0",
    "fingerprint": _fingerprint(before=["name"], after=["name", "kind"]),
    "reason": "every released widget has a kind",
    "ruling": "review of PR #1",
}


def _allow(allow_dir: Path, *entries: dict[str, str], name: str = WIDGET_FILE) -> None:
    """Write ``entries`` as ``[[allow]]`` tables; a JSON string is a TOML basic string."""
    allow_dir.mkdir(exist_ok=True)
    tables = [
        "[[allow]]\n" + "".join(f"{key} = {json.dumps(value)}\n" for key, value in entry.items())
        for entry in entries
    ]
    (allow_dir / name).write_text("\n".join(tables))


def _released_change(repo: Path, version: str = "1.1.0", **changes: Any) -> None:
    _write_contract(repo, {"$id": WIDGET_ID, "x-version": version, **_with(**changes)})


def _run(repo: Path, capsys: pytest.CaptureFixture[str], base: str | None = "v1.0.0") -> tuple[int, str, str]:
    code = run_check(repo, base, repo / "allow")
    out, err = capsys.readouterr()
    return code, out, err


def test_the_allow_file_is_named_after_the_contract_path_percent_encoded() -> None:
    assert allow_file_name("record/decision.schema.json") == "record%2Fdecision.toml"
    assert allow_file_name(WIDGET) == WIDGET_FILE


def test_the_allow_file_name_is_injective_and_reversible() -> None:
    contracts = ["record/a-b.schema.json", "record/a/b.schema.json", "record/a%2Fb.schema.json"]
    names = [allow_file_name(contract) for contract in contracts]

    assert len(set(names)) == len(contracts)
    assert [unquote(name.removesuffix(".toml")) + ".schema.json" for name in names] == contracts


def test_an_exact_allowance_allows_the_change_and_is_printed(
    released_repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _released_change(released_repo, required=["name", "kind"])
    _allow(released_repo / "allow", REQUIRED_ADDED)

    code, out, err = _run(released_repo, capsys)

    assert (code, err) == (0, "")
    assert (
        f"contracts: allowed by tools/gen/breaking-allow/{WIDGET_FILE}: "
        "record/widget.schema.json /required required-added 1.0.0 -> 1.1.0: "
    ) in out
    assert "reason: every released widget has a kind; ruling: review of PR #1" in out


@pytest.mark.parametrize(
    ("key", "value", "cause"),
    [
        ("pointer", "/properties", "no change at that pointer with that rule"),
        ("rule", "schema-constrained", "no change at that pointer with that rule"),
        ("from_version", "1.0.1", "from_version is not the contract's x-version at the base"),
        ("to_version", "1.2.0", "to_version is not the contract's x-version in the working tree"),
        ("fingerprint", "0" * 64, "the fingerprint differs"),
    ],
)
def test_an_allowance_that_differs_in_one_key_allows_nothing(
    released_repo: Path, capsys: pytest.CaptureFixture[str], key: str, value: str, cause: str
) -> None:
    _released_change(released_repo, required=["name", "kind"])
    _allow(released_repo / "allow", {**REQUIRED_ADDED, key: value})

    code, out, err = _run(released_repo, capsys)

    assert code == 1
    assert "allowed by" not in out
    assert "record/widget.schema.json: breaking change since v1.0.0" in err
    assert "  /required: required-added: " in err
    assert f"matches no change reported since v1.0.0: {cause}" in err
    assert f'fingerprint = "{REQUIRED_ADDED["fingerprint"]}"' in err  # the hint for the change


def _commit(repo: Path, message: str) -> None:
    _git(repo, "add", ".")
    _git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", message)


def test_an_edit_to_the_before_side_invalidates_the_allowance(
    released_repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Another base with the same x-version but other content at the pointer can't reuse the ruling."""
    _released_change(released_repo, "1.0.0", required=None)
    _commit(released_repo, "other base, same version")
    _released_change(released_repo, required=["name", "kind"])
    _allow(released_repo / "allow", REQUIRED_ADDED)

    assert _run(released_repo, capsys)[0] == 0  # against v1.0.0, whose /required is ["name"]
    code, out, err = _run(released_repo, capsys, base="HEAD")

    assert code == 1
    assert "allowed by" not in out
    assert "the fingerprint differs" in err


def test_an_edit_to_the_after_side_invalidates_the_allowance(
    released_repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _released_change(released_repo, required=["name", "count"])  # same pointer, rule and versions
    _allow(released_repo / "allow", REQUIRED_ADDED)

    code, out, err = _run(released_repo, capsys)

    assert code == 1
    assert "allowed by" not in out
    assert "  /required: required-added: " in err
    assert "the fingerprint differs" in err


def test_an_unrelated_edit_elsewhere_in_the_contract_keeps_the_allowance(
    released_repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _released_change(
        released_repo,
        required=["name", "kind"],
        properties__name={"type": "string", "maxLength": 80, "description": "widened"},
    )
    _allow(released_repo / "allow", REQUIRED_ADDED)

    code, out, err = _run(released_repo, capsys)

    assert (code, err) == (0, "")
    assert "allowed by" in out


def test_the_printed_fingerprint_copied_into_an_allowance_makes_it_match(
    released_repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _released_change(released_repo, required=["name", "kind", "count"])

    code, _, err = _run(released_repo, capsys)
    assert code == 1
    hint = (
        f'  allowance keys for tools/gen/breaking-allow/{WIDGET_FILE}: contract = "{WIDGET}", '
        'pointer = "/required", rule = "required-added", from_version = "1.0.0", to_version = "1.1.0", '
        'fingerprint = "'
    )
    assert hint in err
    [printed] = re.findall(r'fingerprint = "([0-9a-f]{64})"', err)
    assert printed == _fingerprint(before=["name"], after=["name", "kind", "count"])

    _allow(released_repo / "allow", {**REQUIRED_ADDED, "fingerprint": printed})
    assert _run(released_repo, capsys)[0] == 0


def test_the_hint_carries_no_schema_content(released_repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _released_change(released_repo, required=["name", "kind"])

    _, _, err = _run(released_repo, capsys)
    [hint] = [line for line in err.splitlines() if "allowance keys" in line]

    assert "kind" not in hint


def test_an_absent_side_is_left_out_of_the_fingerprint(
    released_repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _released_change(released_repo, additionalProperties={"type": "string"})

    _, _, err = _run(released_repo, capsys)

    assert f'fingerprint = "{_fingerprint(after={"type": "string"})}"' in err


def test_an_allowance_that_matches_no_change_is_an_error(
    released_repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _released_change(released_repo, properties__extra={"type": "string"})  # a minor, compatible change
    _allow(released_repo / "allow", REQUIRED_ADDED)

    code, out, err = _run(released_repo, capsys)

    assert code == 1
    assert err == (
        f"contracts: tools/gen/breaking-allow/{WIDGET_FILE}: allow.0: "
        "matches no change reported since v1.0.0: no change at that pointer with that rule; "
        "update or remove it\n"
    )
    assert "no unannounced breaking change" not in out


def test_two_changes_with_one_allowed_are_still_unallowed(
    released_repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _released_change(released_repo, required=["name", "kind"], additionalProperties={"type": "string"})
    _allow(released_repo / "allow", REQUIRED_ADDED)

    code, out, err = _run(released_repo, capsys)

    assert code == 1
    assert "allowed by tools/gen/breaking-allow/record%2Fwidget.toml" in out
    assert "  /additionalProperties: schema-constrained: " in err
    assert "/required: required-added" not in err


def test_a_major_bump_allows_breaking_changes_without_allowances(
    released_repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _released_change(released_repo, "2.0.0", required=["name", "kind"])

    assert _run(released_repo, capsys) == (0, "contracts: no unannounced breaking change since v1.0.0\n", "")


def test_an_unannounced_change_with_no_allow_directory_fails(
    released_repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _released_change(released_repo, required=["name", "kind"])

    code, _, err = _run(released_repo, capsys)

    assert code == 1
    assert "  /required: required-added: " in err


@pytest.mark.parametrize(
    ("entry", "message"),
    [
        ({key: value for key, value in REQUIRED_ADDED.items() if key != "ruling"}, "ruling"),
        ({**REQUIRED_ADDED, "severity": "low"}, "allow.1.<unknown key>: not an allowance key"),
        ({**REQUIRED_ADDED, "to_version": "1.1"}, "MAJOR.MINOR.PATCH"),
        ({**REQUIRED_ADDED, "to_version": "1.1.0-rc.1"}, "MAJOR.MINOR.PATCH"),
        ({**REQUIRED_ADDED, "to_version": "1.0.0"}, "must be higher"),
        ({**REQUIRED_ADDED, "to_version": "2.0.0"}, "needs no allowance"),
        ({**REQUIRED_ADDED, "pointer": "required"}, "JSON pointer"),
        ({**REQUIRED_ADDED, "reason": ""}, "reason"),
        ({**REQUIRED_ADDED, "contract": "record/other.schema.json"}, "allow.1.contract: belongs in the file"),
        ({**REQUIRED_ADDED, "contract": "record/../widget.schema.json"}, "contract path"),
        ({**REQUIRED_ADDED, "rule": "Required Added"}, "rule ID"),
        ({**REQUIRED_ADDED, "fingerprint": "ABC"}, "sha256"),
        ({key: value for key, value in REQUIRED_ADDED.items() if key != "fingerprint"}, "fingerprint"),
    ],
    ids=[
        "missing-key",
        "unknown-key",
        "short-version",
        "pre-release",
        "no-transition",
        "major",
        "pointer",
        "blank-reason",
        "wrong-file",
        "contract-path",
        "rule-id",
        "fingerprint-form",
        "no-fingerprint",
    ],
)
def test_a_malformed_allowance_file_is_an_error(
    released_repo: Path, capsys: pytest.CaptureFixture[str], entry: dict[str, str], message: str
) -> None:
    _released_change(released_repo, required=["name", "kind"])
    _allow(released_repo / "allow", REQUIRED_ADDED, entry)

    code, out, err = _run(released_repo, capsys)

    assert (code, out) == (1, "")
    assert err.startswith(f"contracts: tools/gen/breaking-allow/{WIDGET_FILE}: ")
    assert message in err


SECRET = "Zq7SECRETzq7"
SECRET_NUMBER = 987654321


def _table(**overrides: str) -> str:
    """An ``[[allow]]`` table of REQUIRED_ADDED with ``overrides`` as raw TOML values."""
    keys = {key: json.dumps(value) for key, value in REQUIRED_ADDED.items()} | overrides
    return "[[allow]]\n" + "".join(f"{key} = {value}\n" for key, value in keys.items())


@pytest.mark.parametrize(
    "content",
    [
        _table(to_version=f'"1.1.0-{SECRET}"').encode(),
        _table(reason=f'"{SECRET}\\n{SECRET}"').encode(),
        _table(rule=str(SECRET_NUMBER)).encode(),
        _table(contract=json.dumps(f"{SECRET}/../x.schema.json")).encode(),
        _table(pointer=json.dumps(f"/{SECRET}\x1b")).encode(),
        f"allow = {SECRET}\n".encode(),
        f'[[allow]]\n"{SECRET}" = 1\n"{SECRET}" = 2\n'.encode(),
        f'[[allow]]\n"{SECRET}\\u0007" = 1\n'.encode(),
        b"\xff\xfe" + SECRET.encode(),
    ],
    ids=[
        "version",
        "reason",
        "wrong-type",
        "contract",
        "pointer",
        "not-toml",
        "toml-duplicate-key",
        "control-key",
        "not-utf8",
    ],
)
def test_an_error_never_echoes_a_rejected_value(
    released_repo: Path, capsys: pytest.CaptureFixture[str], content: bytes
) -> None:
    (released_repo / "allow").mkdir()
    (released_repo / "allow" / WIDGET_FILE).write_bytes(content)

    code, out, err = _run(released_repo, capsys)

    assert (code, out) == (1, "")
    assert err.startswith(f"contracts: tools/gen/breaking-allow/{WIDGET_FILE}: malformed: ")
    assert SECRET not in err
    assert str(SECRET_NUMBER) not in err
    assert "\x07" not in err
    assert "\x1b" not in err


def test_a_malformed_value_names_its_key_path(
    released_repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _allow(released_repo / "allow", REQUIRED_ADDED, {**REQUIRED_ADDED, "to_version": f"1.1.0-{SECRET}"})

    _, _, err = _run(released_repo, capsys)

    assert "allow.1.to_version: an x-version is MAJOR.MINOR.PATCH" in err


LONG_DIGITS = "7" * 5000
"""Past Python's 4300-digit limit for converting a string to an integer."""


@pytest.mark.parametrize(
    ("content", "text"),
    [
        (
            _table(rule=LONG_DIGITS),
            "malformed: not valid TOML, or a value past what the TOML parser can read",
        ),
        (
            f"a = {'[' * 5000}{']' * 5000}\n",
            "malformed: not valid TOML, or a value past what the TOML parser can read",
        ),
        (
            _table(to_version=f'"1.{LONG_DIGITS}.0"'),
            "malformed: allow.0.to_version: an x-version is MAJOR.MINOR.PATCH, each part at most 9 digits",
        ),
        (
            _table(from_version='"1.0.0"', to_version='"1.1234567890.0"'),
            "malformed: allow.0.to_version: an x-version is MAJOR.MINOR.PATCH, each part at most 9 digits",
        ),
    ],
    ids=["toml-integer", "toml-nesting", "version-part", "version-ten-digits"],
)
def test_a_value_past_a_parser_limit_gets_fixed_text(
    released_repo: Path, capsys: pytest.CaptureFixture[str], content: str, text: str
) -> None:
    (released_repo / "allow").mkdir()
    (released_repo / "allow" / WIDGET_FILE).write_text(content)

    code, out, err = _run(released_repo, capsys)

    assert (code, out) == (1, "")
    assert err == f"contracts: tools/gen/breaking-allow/{WIDGET_FILE}: {text}\n"


def test_a_nine_digit_version_part_is_still_a_version(
    released_repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _allow(released_repo / "allow", {**REQUIRED_ADDED, "to_version": "1.999999999.0"})

    _, _, err = _run(released_repo, capsys)

    assert "to_version: an x-version" not in err
    assert "to_version is not the contract's x-version in the working tree" in err


@pytest.mark.parametrize("key", ["reason", "ruling"])
@pytest.mark.parametrize(
    "char",
    [
        "\n",
        "\v",
        "\f",
        "\r",
        "\x1c",
        "\x1d",
        "\x1e",
        "\x85",
        "\u2028",
        "\u2029",
        "\x00",
        "\x1b",
        "\x7f",
        "\x9b",
        "\t",
    ],
)
def test_a_text_field_refuses_every_line_break_and_control_character(
    released_repo: Path, capsys: pytest.CaptureFixture[str], key: str, char: str
) -> None:
    _allow(released_repo / "allow", {**REQUIRED_ADDED, key: f"one{char}two"})

    code, out, err = _run(released_repo, capsys)

    assert (code, out) == (1, "")
    assert f"allow.0.{key}: one line with no control character" in err


def test_an_absent_allow_directory_means_no_allowances(
    released_repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _released_change(released_repo, properties__extra={"type": "string"})

    assert _run(released_repo, capsys)[0] == 0


def _symlinked_dir(allow: Path) -> None:
    real = allow.with_name("real-allow")
    _allow(real, REQUIRED_ADDED)
    allow.symlink_to(real, target_is_directory=True)


def _symlinked_file(allow: Path) -> None:
    allow.mkdir()
    _allow(allow.with_name("elsewhere"), REQUIRED_ADDED)
    (allow / WIDGET_FILE).symlink_to(allow.with_name("elsewhere") / WIDGET_FILE)


def _symlinked_readme(allow: Path) -> None:
    allow.mkdir()
    allow.with_name("README.md").write_text("# x\n")
    (allow / "README.md").symlink_to(allow.with_name("README.md"))


def _directory_entry(allow: Path) -> None:
    (allow / WIDGET_FILE).mkdir(parents=True)


def _fifo_entry(allow: Path) -> None:
    allow.mkdir()
    os.mkfifo(allow / WIDGET_FILE)


@pytest.mark.parametrize(
    ("make", "message"),
    [
        (lambda allow: allow.write_text(""), "exists but is not a directory"),
        (_symlinked_dir, "is a symlink"),
        (_symlinked_file, "is a symlink"),
        (_symlinked_readme, "is a symlink"),
        (_directory_entry, "not a regular file"),
        (_fifo_entry, "not a regular file"),
    ],
    ids=["dir-is-file", "symlinked-dir", "symlinked-file", "symlinked-readme", "dir-entry", "fifo-entry"],
)
def test_a_non_regular_allow_path_is_an_error(
    released_repo: Path, capsys: pytest.CaptureFixture[str], make: Any, message: str
) -> None:
    _released_change(released_repo, required=["name", "kind"])
    make(released_repo / "allow")

    for base in ("v1.0.0", None):
        code, out, err = _run(released_repo, capsys, base=base)
        assert (code, out) == (1, "")
        assert message in err


@pytest.mark.parametrize(
    ("write", "message"),
    [
        (lambda allow: (allow / WIDGET_FILE).write_text("allow = []\n"), "malformed"),
        (lambda allow: (allow / WIDGET_FILE).write_text("[[allow]\n"), "malformed: not valid TOML"),
        (lambda allow: (allow / "record-widget.tml").write_text(""), "not an allowance file"),
        (
            lambda allow: _allow(allow, REQUIRED_ADDED, REQUIRED_ADDED),
            "allow.1: repeats an earlier allowance",
        ),
        (
            lambda allow: _allow(allow, REQUIRED_ADDED, name="record-widget.toml"),
            "allow.0.contract: belongs in",
        ),
    ],
    ids=["no-entries", "not-toml", "other-suffix", "duplicate", "unencoded-name"],
)
def test_a_broken_allow_directory_is_an_error(
    released_repo: Path, capsys: pytest.CaptureFixture[str], write: Any, message: str
) -> None:
    _released_change(released_repo, required=["name", "kind"])
    (released_repo / "allow").mkdir()
    write(released_repo / "allow")

    code, out, err = _run(released_repo, capsys)

    assert (code, out) == (1, "")
    assert message in err


def test_the_readme_in_the_allow_directory_is_not_an_allowance(
    released_repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _released_change(released_repo, required=["name", "kind"])
    _allow(released_repo / "allow", REQUIRED_ADDED)
    (released_repo / "allow" / "README.md").write_text("# Allowances\n")

    assert _run(released_repo, capsys)[0] == 0


NO_TAG_WITH_ENTRIES = (
    "contracts: tools/gen/breaking-allow holds 1 allowance(s), but there is no release tag reachable "
    "from HEAD and no --base to compare with, so no allowance can be checked against a change; "
    "tag a release or remove them\n"
)
NO_TAG_SKIP = (
    "contracts: no release tag reachable from HEAD and no allowances in tools/gen/breaking-allow; "
    "skipping the breaking-change check\n"
)


def test_with_no_release_tag_and_an_allowance_the_check_fails(
    released_repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _allow(released_repo / "allow", REQUIRED_ADDED)  # there is no comparison to match it against

    assert _run(released_repo, capsys, base=None) == (1, "", NO_TAG_WITH_ENTRIES)


@pytest.mark.parametrize("readme", [False, True], ids=["no-directory", "readme-only"])
def test_with_no_release_tag_and_no_allowance_the_check_is_skipped(
    released_repo: Path, capsys: pytest.CaptureFixture[str], readme: bool
) -> None:
    if readme:
        (released_repo / "allow").mkdir()
        (released_repo / "allow" / "README.md").write_text("# Allowances\n")

    assert _run(released_repo, capsys, base=None) == (0, NO_TAG_SKIP, "")


def test_the_first_release_tag_turns_the_check_on(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _git(tmp_path, "init", "-q")
    _write_contract(tmp_path, {"$id": WIDGET_ID, "x-version": "1.0.0", **OBJECT})
    _commit(tmp_path, "before the first release")
    _released_change(tmp_path, required=["name", "kind"])
    _allow(tmp_path / "allow", REQUIRED_ADDED)

    assert _run(tmp_path, capsys, base=last_release_tag(tmp_path)) == (1, "", NO_TAG_WITH_ENTRIES)

    _git(tmp_path, "tag", "v1.0.0")
    code, out, err = _run(tmp_path, capsys, base=last_release_tag(tmp_path))
    assert (code, err) == (0, "")
    assert "allowed by" in out

    _allow(tmp_path / "allow", {**REQUIRED_ADDED, "fingerprint": "f" * 64})
    code, out, err = _run(tmp_path, capsys, base=last_release_tag(tmp_path))
    assert code == 1
    assert "the fingerprint differs" in err


def test_with_no_release_tag_a_malformed_allowance_file_is_still_an_error(
    released_repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _allow(released_repo / "allow", {**REQUIRED_ADDED, "severity": "low"})

    code, out, err = _run(released_repo, capsys, base=None)

    assert (code, out) == (1, "")
    assert "allow.0.<unknown key>: not an allowance key" in err


# The fingerprint hashes the resolved change (docs/contract/versioning.md, Allowed changes).

LIB = "common/lib.schema.json"


def _hint_keys(err: str) -> dict[str, str]:
    """The six keys of the one hint in ``err``, parsed as the TOML inline table they form."""
    [line] = [line for line in err.splitlines() if "allowance keys for" in line]
    return tomllib.loads("keys = {" + line.split(": ", 1)[1] + "}")["keys"]


def _ruled(err: str) -> dict[str, str]:
    return {**_hint_keys(err), "reason": "ruled harmless", "ruling": "review of PR #2"}


def _write_lib(repo: Path, defs: dict[str, Any]) -> None:
    path = repo / SCHEMAS_OUT / LIB
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"$id": "https://example.invalid/lib.schema.json", "x-version": "1.0.0", "$defs": defs})
    )


REF_NAME = {"$ref": "#/$defs/Name", "minLength": 1}
"""Not a bare ``$ref``, so the alias rule doesn't read a redirect as unchanged."""


def _redirect_to_new(repo: Path, label: dict[str, Any]) -> None:
    """The reviewer's case: the ``$ref`` moves to a definition that is new in this step."""
    defs: dict[str, Any] = {"$defs": {"Name": {"type": "string"}, "Label": label}}
    _released_change(repo, properties__name={"$ref": "#/$defs/Label", "minLength": 1}, **defs)


def _redirect_nested(repo: Path, label: dict[str, Any]) -> None:
    """The change is under a ``$ref`` under a ``$ref``: Label refers to Text, and Text is tightened."""
    defs: dict[str, Any] = {
        "$defs": {"Name": {"type": "string"}, "Label": {"$ref": "#/$defs/Text"}, "Text": label}
    }
    _released_change(repo, properties__name={"$ref": "#/$defs/Label", "minLength": 1}, **defs)


def _redirect_cross_file(repo: Path, label: dict[str, Any]) -> None:
    """The ``$ref`` moves to a definition in another, new contract, whose own ``$ref`` resolves there."""
    _released_change(repo, properties__name={"$ref": f"../{LIB}#/$defs/Label", "minLength": 1})
    _write_lib(repo, {"Label": {"$ref": "#/$defs/Text"}, "Text": label})


@pytest.mark.parametrize(
    "redirect",
    [_redirect_to_new, _redirect_nested],
    ids=["new-target", "nested"],
)
def test_tightening_the_target_of_a_ruled_ref_in_the_same_step_voids_the_allowance(
    released_repo: Path, capsys: pytest.CaptureFixture[str], redirect: Any
) -> None:
    _released_change(released_repo, "1.0.0", properties__name=REF_NAME)
    _commit(released_repo, "base: name refers to Name")
    redirect(released_repo, {"type": "string"})
    code, _, err = _run(released_repo, capsys, base="HEAD")
    assert code == 1
    _allow(released_repo / "allow", _ruled(err))
    assert _run(released_repo, capsys, base="HEAD")[0] == 0  # the ruling holds for what it ruled on

    redirect(released_repo, {"type": "string", "maxLength": 5})  # the target is new, so no other report
    code, out, err = _run(released_repo, capsys, base="HEAD")

    assert code == 1
    assert "allowed by" not in out
    assert "the fingerprint differs" in err


def test_a_ref_redirected_into_another_contract_takes_no_allowance(
    released_repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The before side reads only the widget, the after side the lib too: the document-set guard."""
    _released_change(released_repo, "1.0.0", properties__name=REF_NAME)
    _commit(released_repo, "base: name refers to Name")
    _redirect_cross_file(released_repo, {"type": "string"})

    code, out, err = _run(released_repo, capsys, base="HEAD")

    assert code == 1
    assert "allowed by" not in out
    assert (
        "no allowance can apply to this change: before and after reference different sets of contract "
        "documents, which needs a major x-version bump"
    ) in err
    assert "fingerprint = " not in err


def _resolved(ref: str, target: Any) -> dict[str, Any]:
    """The documented resolved form of a ``$ref`` keyword, written out independently of the code."""
    return {"$ref": {"$ref": ref, "$resolved": target}}


TEXT = {"type": "string"}


@pytest.mark.parametrize(
    ("new", "after"),
    [
        (
            {
                WIDGET: {
                    "properties": {"name": {"$ref": "#/$defs/A"}},
                    "$defs": {"A": {"$ref": "#/$defs/B"}, "B": TEXT},
                }
            },
            _resolved("#/$defs/A", _resolved("#/$defs/B", TEXT)),
        ),
        (
            {
                WIDGET: {"properties": {"name": {"$ref": f"../{LIB}#/$defs/L"}}},
                LIB: {"$defs": {"L": {"$ref": "#/$defs/M"}, "M": TEXT}},
            },
            _resolved(f"../{LIB}#/$defs/L", _resolved("#/$defs/M", TEXT)),
        ),
        (
            {
                WIDGET: {
                    "properties": {"name": {"$ref": "#/$defs/A"}},
                    "$defs": {"A": {"items": {"$ref": "#/$defs/A"}}},
                }
            },
            _resolved(
                "#/$defs/A",
                {"items": {"$ref": {"$ref": "#/$defs/A", "$cycle": f"{WIDGET}#/$defs/A"}}},
            ),
        ),
        (
            {
                WIDGET: {
                    "properties": {"name": {"$ref": {"$ref": "#/$defs/A", "$resolved": TEXT}}},
                    "$defs": {"A": TEXT},
                }
            },
            {"$ref": {"$raw": {**_resolved("#/$defs/A", TEXT), "$resolved": TEXT}}},
        ),
    ],
    ids=["nested", "cross-file", "cycle", "non-string-ref"],
)
def test_the_fingerprint_hashes_each_ref_replaced_by_its_resolved_target(new: Any, after: Any) -> None:
    """A cycle becomes a token naming the target it loops back to, so the fingerprint is stable; a
    ``$ref`` that isn't a string is kept apart from a resolved one."""
    printed = fingerprint(new, new, WIDGET, "/properties/name")

    assert printed == _fingerprint(before=after, after=after)
    assert fingerprint(new, new, WIDGET, "/properties/name") == printed


def test_each_side_resolves_against_its_own_revision() -> None:
    schema = {"properties": {"name": {"$ref": "#/$defs/A"}}}
    old = {WIDGET: {**schema, "$defs": {"A": {"type": "integer"}}}}
    new = {WIDGET: {**schema, "$defs": {"A": TEXT}}}

    printed = fingerprint(old, new, WIDGET, "/properties/name/$ref")

    resolved_before = {"$ref": "#/$defs/A", "$resolved": {"type": "integer"}}
    assert printed == _fingerprint(before=resolved_before, after={"$ref": "#/$defs/A", "$resolved": TEXT})


@pytest.mark.parametrize(
    "ref", ["#/$defs/Missing", "missing.schema.json#/$defs/A", "#anchor", "../../../outside.schema.json"]
)
def test_a_ref_that_does_not_resolve_fails_closed(ref: str) -> None:
    new = {WIDGET: {"properties": {"name": {"$ref": ref}}, "$defs": {"A": TEXT}}}

    with pytest.raises(Unfingerprintable, match=r"^its fingerprint can't be computed: a \$ref in the change"):
        fingerprint({}, new, WIDGET, "/properties/name")


def test_a_change_with_an_unresolved_ref_prints_no_fingerprint_and_takes_no_allowance(
    released_repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _released_change(released_repo, properties__name={"$ref": "#/$defs/Missing"})
    code, _, err = _run(released_repo, capsys)
    assert code == 1
    [(pointer, rule)] = re.findall(r"^  (/properties/name\S*): ([a-z-]+): ", err, re.MULTILINE)
    unresolved = "no allowance can apply to this change: its fingerprint can't be computed: a $ref"
    assert unresolved in err
    assert "fingerprint = " not in err

    raw = {"$ref": "#/$defs/Missing"}
    raw_sides = {"before": OBJECT["properties"]["name"], "after": raw}
    if pointer.endswith("/$ref"):
        raw_sides = {"after": raw["$ref"]}
    entry = {**REQUIRED_ADDED, "pointer": pointer, "rule": rule, "fingerprint": _fingerprint(**raw_sides)}
    _allow(released_repo / "allow", entry)
    code, out, err = _run(released_repo, capsys)

    assert code == 1
    assert "allowed by" not in out
    assert f"allow.0: matches no change reported since v1.0.0: {unresolved}" in err


@pytest.mark.parametrize(
    "case",
    [
        ("MAX_RESOLVED_NODES", 3, "node bound"),
        ("MAX_RESOLVED_DEPTH", 2, "depth bound"),
        ("MAX_RESOLVED_BYTES", len('["name","kind"]'), "byte bound"),
    ],
    ids=["nodes", "depth", "bytes"],
)
def test_a_resolved_change_past_a_bound_fails_closed(
    released_repo: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    case: tuple[str, int, str],
) -> None:
    """``["name", "kind"]`` is three nodes, two levels deep and 15 bytes: at the bound it is allowed, past
    it not."""
    bound, limit, text = case
    _released_change(released_repo, required=["name", "kind"])
    _allow(released_repo / "allow", REQUIRED_ADDED)
    monkeypatch.setattr(breaking_fingerprint, bound, limit)
    assert _run(released_repo, capsys)[0] == 0

    monkeypatch.setattr(breaking_fingerprint, bound, limit - 1)
    code, out, err = _run(released_repo, capsys)

    assert code == 1
    assert "allowed by" not in out
    assert (
        f"no allowance can apply to this change: its fingerprint can't be computed: the resolved change is over the {text}"
        in err
    )
    assert "fingerprint = " not in err


def test_the_resolved_form_bounds_have_their_documented_defaults() -> None:
    assert (
        breaking_fingerprint.MAX_RESOLVED_NODES,
        breaking_fingerprint.MAX_RESOLVED_DEPTH,
        breaking_fingerprint.MAX_RESOLVED_BYTES,
    ) == (100_000, 128, 4_194_304)


def test_a_copied_hint_for_a_non_bmp_pointer_is_valid_toml_and_matches(
    released_repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    key = 'q"\\\U0001d4b3'
    base: dict[str, Any] = {"properties": {**OBJECT["properties"], key: TEXT}}
    _released_change(released_repo, "1.0.0", **base)
    _commit(released_repo, "base with a non-BMP property name")
    changed: dict[str, Any] = {"properties": {**OBJECT["properties"], key: {"type": "integer"}}}
    _released_change(released_repo, **changed)
    code, _, err = _run(released_repo, capsys, base="HEAD")
    assert code == 1
    [line] = [line for line in err.splitlines() if "allowance keys for" in line]

    assert line.isascii()
    assert _hint_keys(err)["pointer"] == f"/properties/{key}/type"
    body = line.split(": ", 1)[1]
    (released_repo / "allow").mkdir()
    (released_repo / "allow" / WIDGET_FILE).write_text(f'allow = [{{{body}, reason = "r", ruling = "p"}}]\n')
    assert _run(released_repo, capsys, base="HEAD")[0] == 0


@pytest.mark.parametrize(
    ("content", "start"),
    [
        (
            _table(contract=json.dumps(f"record/{SECRET}.schema.json")),
            "allow.0.contract: belongs in the file",
        ),
        (_table(pointer=json.dumps(f"/{SECRET}")) * 2, "allow.1: repeats an earlier allowance"),
        (_table(pointer=json.dumps(f"/{SECRET}")), "allow.0: matches no change reported since v1.0.0"),
    ],
    ids=["wrong-file", "duplicate", "unused"],
)
def test_an_entry_error_names_only_the_file_and_the_index(
    released_repo: Path, capsys: pytest.CaptureFixture[str], content: str, start: str
) -> None:
    _released_change(released_repo, required=["name", "kind"])
    (released_repo / "allow").mkdir()
    (released_repo / "allow" / WIDGET_FILE).write_text(content)

    code, _, err = _run(released_repo, capsys)

    assert code == 1
    assert f"contracts: tools/gen/breaking-allow/{WIDGET_FILE}: {start}" in err
    assert SECRET not in err
