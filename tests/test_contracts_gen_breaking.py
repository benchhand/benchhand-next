# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The breaking-change check in contracts_gen.breaking, against the rules in docs/contract/versioning.md."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest
from contracts_gen.breaking import check_against, compare, compare_contracts, last_release_tag
from contracts_gen.breaking_allow import allow_file_name, run_check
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
    [report] = check_against(released_repo, "v1.0.0")
    assert not report.allowed
    assert [change.rule for change in report.changes] == ["required-added"]

    _write_contract(released_repo, {**breaking, "x-version": "2.0.0"})
    [report] = check_against(released_repo, "v1.0.0")
    assert report.allowed


def test_removing_a_released_contract_is_breaking(released_repo: Path) -> None:
    (released_repo / SCHEMAS_OUT / "record" / "widget.schema.json").unlink()
    (released_repo / SCHEMAS_OUT / "record" / "other.schema.json").write_text(
        json.dumps({"$id": "https://example.invalid/other.schema.json", **OBJECT})
    )
    [report] = check_against(released_repo, "v1.0.0")
    assert not report.allowed
    assert [change.rule for change in report.changes] == ["schema-removed"]


def test_no_release_tag_means_nothing_to_compare(tmp_path: Path) -> None:
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "x")
    assert last_release_tag(tmp_path) is None


# The allowances (docs/contract/versioning.md, Allowed changes), on a synthetic allow directory.

WIDGET = "record/widget.schema.json"
REQUIRED_ADDED: dict[str, str] = {
    "contract": WIDGET,
    "pointer": "/required",
    "rule": "required-added",
    "from_version": "1.0.0",
    "to_version": "1.1.0",
    "reason": "every released widget has a kind",
    "ruling": "review of PR #1",
}


def _allow(allow_dir: Path, *entries: dict[str, str], name: str = "record-widget.toml") -> None:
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


def test_the_allow_file_is_named_after_the_contract_path() -> None:
    assert allow_file_name("record/decision.schema.json") == "record-decision.toml"
    assert allow_file_name(WIDGET) == "record-widget.toml"


def test_an_exact_allowance_allows_the_change_and_is_printed(
    released_repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _released_change(released_repo, required=["name", "kind"])
    _allow(released_repo / "allow", REQUIRED_ADDED)

    code, out, err = _run(released_repo, capsys)

    assert (code, err) == (0, "")
    assert (
        "contracts: allowed by tools/gen/breaking-allow/record-widget.toml: "
        "record/widget.schema.json /required required-added 1.0.0 -> 1.1.0: "
    ) in out
    assert "reason: every released widget has a kind; ruling: review of PR #1" in out


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("pointer", "/properties"),
        ("rule", "schema-constrained"),
        ("from_version", "1.0.1"),
        ("to_version", "1.2.0"),
    ],
)
def test_an_allowance_that_differs_in_one_key_allows_nothing(
    released_repo: Path, capsys: pytest.CaptureFixture[str], key: str, value: str
) -> None:
    _released_change(released_repo, required=["name", "kind"])
    _allow(released_repo / "allow", {**REQUIRED_ADDED, key: value})

    code, out, err = _run(released_repo, capsys)

    assert code == 1
    assert "allowed by" not in out
    assert "record/widget.schema.json: breaking change since v1.0.0" in err
    assert "  /required: required-added: " in err
    assert "matches no change reported since v1.0.0; remove it" in err


def test_an_allowance_that_matches_no_change_is_an_error(
    released_repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _released_change(released_repo, properties__extra={"type": "string"})  # a minor, compatible change
    _allow(released_repo / "allow", REQUIRED_ADDED)

    code, out, err = _run(released_repo, capsys)

    assert code == 1
    assert err == (
        "contracts: tools/gen/breaking-allow/record-widget.toml: the allowance "
        "record/widget.schema.json /required required-added 1.0.0 -> 1.1.0 "
        "matches no change reported since v1.0.0; remove it\n"
    )
    assert "no unannounced breaking change" not in out


def test_two_changes_with_one_allowed_are_still_unallowed(
    released_repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _released_change(released_repo, required=["name", "kind"], additionalProperties={"type": "string"})
    _allow(released_repo / "allow", REQUIRED_ADDED)

    code, out, err = _run(released_repo, capsys)

    assert code == 1
    assert "allowed by tools/gen/breaking-allow/record-widget.toml" in out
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
        ({**REQUIRED_ADDED, "severity": "low"}, "severity"),
        ({**REQUIRED_ADDED, "to_version": "1.1"}, "MAJOR.MINOR.PATCH"),
        ({**REQUIRED_ADDED, "to_version": "1.1.0-rc.1"}, "MAJOR.MINOR.PATCH"),
        ({**REQUIRED_ADDED, "to_version": "1.0.0"}, "must be higher"),
        ({**REQUIRED_ADDED, "to_version": "2.0.0"}, "needs no allowance"),
        ({**REQUIRED_ADDED, "pointer": "required"}, "JSON pointer"),
        ({**REQUIRED_ADDED, "reason": ""}, "reason"),
        ({**REQUIRED_ADDED, "contract": "record/other.schema.json"}, "belongs in record-other.toml"),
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
    ],
)
def test_a_malformed_allowance_file_is_an_error(
    released_repo: Path, capsys: pytest.CaptureFixture[str], entry: dict[str, str], message: str
) -> None:
    _released_change(released_repo, required=["name", "kind"])
    _allow(released_repo / "allow", REQUIRED_ADDED, entry)

    code, out, err = _run(released_repo, capsys)

    assert (code, out) == (1, "")
    assert err.startswith("contracts: tools/gen/breaking-allow/record-widget.toml: ")
    assert message in err


@pytest.mark.parametrize(
    ("write", "message"),
    [
        (lambda allow: (allow / "record-widget.toml").write_text("allow = []\n"), "malformed"),
        (lambda allow: (allow / "record-widget.toml").write_text("[[allow]\n"), "malformed"),
        (lambda allow: (allow / "record-widget.tml").write_text(""), "not an allowance file"),
        (lambda allow: _allow(allow, REQUIRED_ADDED, REQUIRED_ADDED), "repeats the allowance"),
    ],
    ids=["no-entries", "not-toml", "other-suffix", "duplicate"],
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


def test_with_no_release_tag_the_check_and_the_unused_entry_check_are_skipped(
    released_repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _allow(released_repo / "allow", REQUIRED_ADDED)  # matches nothing: there is no comparison

    assert _run(released_repo, capsys, base=None) == (
        0,
        "contracts: no release tag reachable from HEAD; skipping the breaking-change check, "
        "and the unused-entry check on 1 allowance(s) in tools/gen/breaking-allow\n",
        "",
    )


def test_with_no_release_tag_a_malformed_allowance_file_is_still_an_error(
    released_repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _allow(released_repo / "allow", {**REQUIRED_ADDED, "severity": "low"})

    code, out, err = _run(released_repo, capsys, base=None)

    assert (code, out) == (1, "")
    assert "severity" in err
