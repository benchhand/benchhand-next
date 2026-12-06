# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Runtime validation in benchhand_contracts.validation: a violation is typed and points at the bad value."""

from __future__ import annotations

import copy
import json
from collections.abc import Callable, Iterator
from importlib.resources import files
from typing import Any

import pytest
import yaml
from benchhand_contracts import (
    ContractViolation,
    UnknownSchemaError,
    schema_at,
    validate,
    validation,
    violations,
)
from referencing import Registry, Resource

CONTRACTS = "https://benchhand.github.io/benchhand/contracts/"
MANIFEST_ID = f"{CONTRACTS}provider/manifest.schema.json"
HOOK_KIND_ID = "https://benchhand.github.io/benchhand/contracts/provider/protocol.schema.json#/$defs/HookKind"


def _schema_text(rel_path: str) -> str:
    return (files("benchhand_contracts") / "schemas" / rel_path).read_text(encoding="utf-8")


def _resolve(document: Any, pointer: str) -> Any:
    for part in pointer.split("/")[1:]:
        part = part.replace("~1", "/").replace("~0", "~")
        document = document[int(part)] if isinstance(document, list) else document[part]
    return document


def _manifest_example() -> dict[str, Any]:
    return copy.deepcopy(json.loads(_schema_text("provider/manifest.schema.json"))["examples"][0])


def test_a_valid_instance_passes() -> None:
    validate(MANIFEST_ID, _manifest_example())
    validate(HOOK_KIND_ID, "kernel")


def test_a_violation_carries_the_instance_pointer_and_schema_path() -> None:
    manifest = _manifest_example()
    manifest["hooks"][0]["kind"] = "nonsense"
    with pytest.raises(ContractViolation) as caught:
        validate(MANIFEST_ID, manifest)
    assert caught.value.schema_id == MANIFEST_ID
    assert caught.value.pointer == "/hooks/0/kind"
    # schema_path is where the failing keyword is, past the $ref that led to it.
    resource, _, pointer = caught.value.schema_path.partition("#")
    protocol = json.loads(_schema_text("provider/protocol.schema.json"))
    assert resource == f"{CONTRACTS}provider/protocol.schema.json"
    assert _resolve(protocol, pointer) is protocol["$defs"]["HookKind"]["enum"]


def test_violations_lists_every_violation_with_the_most_relevant_first() -> None:
    manifest = _manifest_example()
    del manifest["name"]
    manifest["hooks"][0]["kind"] = "nonsense"
    found = violations(MANIFEST_ID, manifest)
    assert {violation.pointer for violation in found} == {"", "/hooks/0/kind"}
    with pytest.raises(ContractViolation) as caught:
        validate(MANIFEST_ID, manifest)
    assert (caught.value.pointer, caught.value.message) == (found[0].pointer, found[0].message)
    assert violations(MANIFEST_ID, _manifest_example()) == []


def test_of_two_violations_at_one_place_the_first_keyword_is_reported() -> None:
    # {"extra": 1, "path": ...} breaks both additionalProperties and required at the root. The validator reports
    # the keyword that comes first in the schema, so the published keyword order is part of the diagnostic. The
    # path keeps the finding's if/then (no path and no argument needs a subject) out of the comparison.
    finding_id = f"{CONTRACTS}common/finding.schema.json"
    instance = {"extra": 1, "path": "hw/product.yaml"}
    with pytest.raises(ContractViolation) as caught:
        validate(finding_id, instance)
    assert caught.value.pointer == ""
    assert caught.value.schema_path == f"{finding_id}#/additionalProperties"
    paths = [violation.schema_path.partition("#")[2] for violation in violations(finding_id, instance)]
    assert paths[0] == "/additionalProperties"
    assert set(paths[1:]) == {"/required"}


def test_an_unknown_schema_id_is_an_error() -> None:
    with pytest.raises(UnknownSchemaError):
        validate(f"{MANIFEST_ID}#/$defs/NoSuchDefinition", {})


def test_a_oneof_violation_is_listed_once() -> None:
    gate = {"kind": "gate", "status": "provisional", "gate": "layout_freeze", "stage": "nowhere"}
    front = {"id": "DR-021", "title": "Layout freeze", "date": "2026-11-21", **gate}
    found = violations(f"{CONTRACTS}record/decision.schema.json", front)
    listed = [(violation.pointer, violation.schema_path, violation.message) for violation in found]
    assert len(listed) == len(set(listed)) >= 1


def _uv_manifest(**environment: Any) -> dict[str, Any]:
    manifest = _manifest_example()
    assert manifest["environment"]["kind"] == "uv"
    manifest["environment"].update(environment)
    return manifest


def test_a_oneof_tie_descends_into_the_branch_that_its_kind_const_picks() -> None:
    # lock is in both the uv and the freecad branch, so best_match alone ties them and stops at the oneOf. Only
    # branches declare lock and path, so the public pointer masks them.
    manifest = _uv_manifest(lock={"path": "../requirements.txt", "sha256": "0" * 64})
    found = violations(MANIFEST_ID, manifest)
    assert [(violation.pointer, violation.public_pointer, violation.schema_path) for violation in found] == [
        (
            "/environment/lock/path",
            "/environment/*/*",
            f"{CONTRACTS}common/finding.schema.json#/$defs/ProjectPath/not",
        )
    ]


def test_a_oneof_whose_kind_picks_no_branch_is_reported_at_the_oneof() -> None:
    manifest = _uv_manifest(kind="conda", lock={"path": "../requirements.txt", "sha256": "0" * 64})
    found = violations(MANIFEST_ID, manifest)
    assert [(violation.pointer, violation.schema_path) for violation in found] == [
        ("/environment", f"{MANIFEST_ID}#/properties/environment/oneOf")
    ]


def test_a_oneof_tie_without_a_const_discriminator_is_reported_at_the_oneof() -> None:
    # Neither branch of quantity pins a property: a quantity with no value and no bounds fails both at its root.
    quantity = f"{CONTRACTS}common/quantity.schema.json#/$defs/quantity"
    found = violations(quantity, {"units": "mm"})
    assert [(violation.pointer, violation.schema_path) for violation in found] == [("", f"{quantity}/oneOf")]


def test_a_oneof_tie_follows_a_branch_ref_to_its_discriminator() -> None:
    # fact_open's branches are bare $refs; only fact_unknown pins status to unknown, and both fail at /reason.
    common = f"{CONTRACTS}record/common.schema.json"
    found = violations(f"{common}#/$defs/fact_open", {"status": "unknown", "reason": 7})
    assert [(violation.pointer, violation.schema_path) for violation in found] == [
        ("/reason", f"{common}#/$defs/text/type")
    ]


SYNTHETIC = f"{CONTRACTS}test/synthetic.schema.json"


def _synthetic_document(schema: dict[str, Any]) -> dict[str, Any]:
    return {"$schema": "https://json-schema.org/draft/2020-12/schema", "$id": SYNTHETIC, **schema}


@pytest.fixture
def synthetic(monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[[dict[str, Any]], str]]:
    """Package one more contract, at SYNTHETIC, for a schema shape no shipped contract has."""
    packaged = validation._registry()

    def register(schema: dict[str, Any]) -> str:
        registry = packaged.with_resource(SYNTHETIC, Resource.from_contents(_synthetic_document(schema)))
        monkeypatch.setattr(validation, "_registry", lambda: registry)
        validation._validator.cache_clear()
        validation._schema_locations.cache_clear()
        return SYNTHETIC

    yield register
    validation._validator.cache_clear()
    validation._schema_locations.cache_clear()


def _found(schema_id: str, instance: Any) -> list[tuple[str, str, str]]:
    return [
        (violation.pointer, violation.public_pointer, violation.schema_path)
        for violation in violations(schema_id, instance)
    ]


def _tagged(tags: dict[str, Any]) -> dict[str, Any]:
    # Each branch fails at /n/m alike, deeper than any tag, so best_match alone stops at the oneOf.
    nested = {"type": "object", "properties": {"m": {"type": "string"}}}
    return {
        "type": "object",
        "properties": {**{name: {"const": value} for name, value in tags.items()}, "n": nested},
    }


def test_a_oneof_with_a_false_branch_and_no_discriminator_is_reported_at_the_oneof(
    synthetic: Callable[[dict[str, Any]], str],
) -> None:
    schema_id = synthetic({"oneOf": [False, {"required": ["x"]}]})
    assert _found(schema_id, {}) == [("", "", f"{SYNTHETIC}#/oneOf")]


def test_consts_equal_as_json_numbers_pick_no_branch(synthetic: Callable[[dict[str, Any]], str]) -> None:
    # JSON Schema reads 1 and 1.0 as one value, so the tag v doesn't tell the branches apart.
    schema_id = synthetic({"oneOf": [_tagged({"v": 1}), _tagged({"v": 1.0})]})
    assert _found(schema_id, {"v": 1, "n": {"m": 7}}) == [("", "", f"{SYNTHETIC}#/oneOf")]


def test_tags_that_pick_different_branches_pick_none(synthetic: Callable[[dict[str, Any]], str]) -> None:
    schema_id = synthetic({"oneOf": [_tagged({"a": "x", "b": "y"}), _tagged({"a": "z", "b": "w"})]})
    assert _found(schema_id, {"a": "x", "b": "w", "n": {"m": 7}}) == [("", "", f"{SYNTHETIC}#/oneOf")]


def test_tags_that_together_pick_one_branch_descend_into_it(
    synthetic: Callable[[dict[str, Any]], str],
) -> None:
    schema_id = synthetic({"oneOf": [_tagged({"a": "x", "b": "y"}), _tagged({"a": "x", "b": "w"})]})
    assert _found(schema_id, {"a": "x", "b": "w", "n": {"m": 7}}) == [
        ("/n/m", "/*/*", f"{SYNTHETIC}#/oneOf/1/properties/n/properties/m/type")
    ]


def test_a_map_key_in_the_branch_a_discriminator_picks_is_redacted(
    synthetic: Callable[[dict[str, Any]], str],
) -> None:
    # Each branch gets its own entries dict: a violation's schema_path is found by the subschema's identity. Only
    # the branches declare entries, so it is masked with the map key below it.
    branches = [
        {
            "type": "object",
            "properties": {
                "kind": {"const": kind},
                "entries": {"type": "object", "additionalProperties": {"type": "integer"}},
            },
        }
        for kind in "ab"
    ]
    schema_id = synthetic({"oneOf": branches})
    assert _found(schema_id, {"kind": "a", "entries": {"hidden~/key": "bad"}}) == [
        (
            "/entries/hidden~0~1key",
            "/*/*",
            f"{SYNTHETIC}#/oneOf/0/properties/entries/additionalProperties/type",
        )
    ]


def test_a_ref_cycle_behind_a_branch_pins_nothing_and_ends() -> None:
    document = _synthetic_document({"$defs": {"a": {"$ref": "#/$defs/b"}, "b": {"$ref": "#/$defs/a"}}})
    resolver = Registry().with_resource(SYNTHETIC, Resource.from_contents(document)).resolver(SYNTHETIC)
    assert validation._pinned_properties({"$ref": "#/$defs/a"}, resolver) == {}


def test_violations_with_an_explicit_registry_judge_its_schemas_and_leave_the_default_alone() -> None:
    """A generator judges schemas it has just written: here record/common's text is an integer."""
    common = f"{CONTRACTS}record/common.schema.json"
    changed = json.loads(_schema_text("record/common.schema.json"))
    changed["$defs"]["text"] = {"type": "integer"}
    fresh = Registry().with_resource(common, Resource.from_contents(changed))
    text = f"{common}#/$defs/text"

    assert [(v.pointer, v.schema_path) for v in violations(text, "words", registry=fresh)] == [
        ("", f"{common}#/$defs/text/type")
    ]
    assert violations(text, 7, registry=fresh) == []
    assert [v.message for v in violations(text, "\ud800", registry=fresh)] == [validation.I_JSON_RULE]
    assert violations(text, "words") == []
    assert [v.schema_path for v in violations(text, 7)] == [f"{common}#/$defs/text/type"]


def test_violations_with_an_explicit_registry_redact_a_nested_dynamic_key() -> None:
    """The redactor reads the explicit registry: a map key is written as *, a key the map's value schema
    declares stays (owner decision A, bhn-mol-fvtx.3), and a declared property above the map stays."""
    nested = {
        "type": "object",
        "properties": {
            "groups": {
                "type": "object",
                "additionalProperties": {"type": "object", "properties": {"n": {"type": "integer"}}},
            }
        },
    }
    fresh = Registry().with_resource(SYNTHETIC, Resource.from_contents(_synthetic_document(nested)))
    (found,) = violations(SYNTHETIC, {"groups": {"private-key": {"n": "x"}}}, registry=fresh)
    assert (found.pointer, found.public_pointer, found.schema_path) == (
        "/groups/private-key/n",
        "/groups/*/n",
        f"{SYNTHETIC}#/properties/groups/additionalProperties/properties/n/type",
    )


def test_compiled_patterns_are_cached_within_a_bound() -> None:
    assert validation._ecmascript_regex.cache_info().maxsize == validation.PATTERN_CACHE_SIZE


def test_schema_at_returns_the_subschema_a_violation_names() -> None:
    manifest = _manifest_example()
    manifest["name"] = 7
    location, _, keyword = violations(MANIFEST_ID, manifest)[0].schema_path.rpartition("/")

    assert keyword in schema_at(location)
    assert schema_at(HOOK_KIND_ID) == _resolve(
        json.loads(_schema_text("provider/protocol.schema.json")), "/$defs/HookKind"
    )


def test_schema_at_returns_a_copy_that_validation_does_not_see() -> None:
    schema_at(HOOK_KIND_ID).clear()

    with pytest.raises(ContractViolation):
        validate(HOOK_KIND_ID, "not-a-hook-kind")


def test_schema_at_an_unknown_id_is_an_error() -> None:
    with pytest.raises(UnknownSchemaError):
        schema_at(f"{CONTRACTS}nothing.schema.json")
    with pytest.raises(UnknownSchemaError):
        schema_at(f"{HOOK_KIND_ID}/no/such/part")
    with pytest.raises(UnknownSchemaError):
        schema_at(f"{CONTRACTS}provider/settings.schema.json#/$defs/PinnedManifest/required/not-an-index")


SETTINGS_ID = f"{CONTRACTS}provider/settings.schema.json"
ROOT_SPELLINGS = {
    "the-id": SETTINGS_ID,
    "a-trailing-hash": SETTINGS_ID + "#",
    "an-upper-case-scheme": "HTTPS" + SETTINGS_ID.removeprefix("https") + "#",
    "an-empty-query": SETTINGS_ID + "?#",
    "empty-parameters": SETTINGS_ID + ";#",
    "a-leading-space": " " + SETTINGS_ID + "#",
    "a-leading-control": "\x01" + SETTINGS_ID + "#",
    "a-tab-inside": "https:\t" + SETTINGS_ID.removeprefix("https:") + "#",
    "a-line-feed-inside": "https:\n" + SETTINGS_ID.removeprefix("https:") + "#",
    "a-carriage-return": SETTINGS_ID + "\r#",
}
NOT_THE_ROOT = {
    "an-upper-case-scheme-without-a-hash": "HTTPS" + SETTINGS_ID.removeprefix("https"),
    "a-trailing-space": SETTINGS_ID + " #",
    "two-hashes": SETTINGS_ID + "##",
    "a-root-pointer-slash": SETTINGS_ID + "#/",
    "an-upper-case-host": SETTINGS_ID.replace("benchhand.github.io", "BENCHHAND.github.io") + "#",
    "a-dot-segment": SETTINGS_ID.replace("/provider/", "/provider/./") + "#",
}


@pytest.mark.parametrize("spelling", ROOT_SPELLINGS.values(), ids=ROOT_SPELLINGS.keys())
def test_root_schema_id_folds_each_spelling_the_validator_takes_for_the_root(spelling: str) -> None:
    """PR #213 review r2, P1: the validator takes a contract's ``$id`` in more than one spelling, so a table
    keyed by ``$id`` looks up ``root_schema_id``, which resolves as the validator does."""
    assert violations(spelling, {"select": ["Not_A_Name"]}) != []
    assert validation.root_schema_id(spelling) == SETTINGS_ID


@pytest.mark.parametrize("spelling", NOT_THE_ROOT.values(), ids=NOT_THE_ROOT.keys())
def test_root_schema_id_refuses_each_spelling_the_validator_refuses(spelling: str) -> None:
    with pytest.raises(UnknownSchemaError):
        violations(spelling, {})
    with pytest.raises(UnknownSchemaError):
        validation.root_schema_id(spelling)


def test_root_schema_id_of_a_part_of_a_contract_is_none() -> None:
    assert validation.root_schema_id(f"{CONTRACTS}config/benchhand.schema.json#/properties/providers") is None
    assert validation.root_schema_id(f"{SETTINGS_ID}#/$defs/PinnedManifest") is None


def _redacted(schema: dict[str, Any], *parts: str | int, union_labels: bool = False) -> str:
    document = _synthetic_document(schema)
    fresh = Registry().with_resource(SYNTHETIC, Resource.from_contents(document))
    return validation.redacted_pointer(SYNTHETIC, parts, registry=fresh, union_labels=union_labels)


def test_an_allof_conjunct_that_declares_a_key_keeps_it_while_a_map_key_stays_masked() -> None:
    """The envelope pattern: one conjunct declares ``job``, another is open and carries a map."""
    schema = {
        "allOf": [
            {
                "type": "object",
                "properties": {"job": {"type": "object", "properties": {"error": {"type": "string"}}}},
            },
            {
                "type": "object",
                "properties": {"tags": {"type": "object", "additionalProperties": {"type": "string"}}},
            },
        ]
    }
    assert _redacted(schema, "job", "error") == "/job/error"
    assert _redacted(schema, "tags", "customer-secret") == "/tags/*"
    assert _redacted(schema, "customer-secret") == "/*"


def test_a_key_open_in_one_oneof_branch_and_named_in_another_is_still_masked() -> None:
    """Which branch applies is unknown, so the key may be the instance's: fail closed."""
    schema = {
        "oneOf": [
            {"type": "object", "properties": {"kind": {"type": "string"}}},
            {"type": "object"},
        ]
    }
    assert _redacted(schema, "kind") == "/*"


def test_a_key_under_an_unresolvable_ref_is_masked() -> None:
    assert _redacted({"allOf": [{"$ref": "#/$defs/missing"}]}, "job") == "/*"


def _branches_split_on(key: str) -> dict[str, Any]:
    """Two alternatives for an object with ``key``: one names ``secret`` under it, the other takes any key there."""
    named = {"type": "object", "properties": {"secret": {"type": "string"}}}
    open_map = {"type": "object", "additionalProperties": {"type": "string"}}
    return {
        "oneOf": [
            {"type": "object", "properties": {key: named}},
            {"type": "object", "properties": {key: open_map}},
        ]
    }


def test_a_key_one_branch_below_a_property_names_and_another_maps_is_masked() -> None:
    """The branch is chosen a level up, so under the other branch the key is the instance's own; only the
    branches declare ``p``, so it is masked too."""
    schema = {"type": "object", "properties": {"wrap": _branches_split_on("p")}}
    assert _redacted(schema, "wrap", "p", "secret") == "/wrap/*/*"


def test_a_key_one_branch_in_an_array_item_names_and_another_maps_is_masked() -> None:
    schema = {"type": "object", "properties": {"list": {"type": "array", "items": _branches_split_on("p")}}}
    assert _redacted(schema, "list", 0, "p", "secret") == "/list/0/*/*"


def test_a_key_a_conjunct_below_a_property_declares_is_kept() -> None:
    open_map = {"type": "object", "additionalProperties": {"type": "string"}}
    declares = {"type": "object", "properties": {"job": {"type": "string"}}}
    schema = {
        "type": "object",
        "properties": {"list": {"type": "array", "items": {"allOf": [declares, open_map]}}},
    }
    assert _redacted(schema, "list", 0, "job") == "/list/0/job"
    assert _redacted(schema, "list", 0, "other") == "/list/0/*"


def test_below_a_key_no_schema_takes_every_key_is_masked() -> None:
    """The schema says nothing below the key, so a deeper key can't be matched to a declaration higher up."""
    schema = {"type": "object", "properties": {"name": {"type": "string"}}, "additionalProperties": False}
    assert _redacted(schema, "unknown", "name") == "/*/*"


def test_a_pydantic_union_tag_keeps_the_walk_at_the_union() -> None:
    """Pydantic puts the branch's class name in a location; past it the walk stays at the union, where a key
    declared beside the union is shown and a key only its branches declare is masked."""
    branch = {"type": "object", "properties": {"zone": {"type": "string"}}, "additionalProperties": False}
    schema = {
        "type": "object",
        "properties": {"time": {"type": "string"}},
        "additionalProperties": False,
        "oneOf": [branch, {**branch, "required": ["zone"]}],
    }
    assert _redacted(schema, "BenchhandEntry1", "time", union_labels=True) == "/*/time"
    assert _redacted(schema, "BenchhandEntry1", "zone", union_labels=True) == "/*/*"
    assert _redacted(schema, "not a tag", "time", union_labels=True) == "/*/*"


def test_in_an_instance_path_a_label_shaped_key_under_a_union_clears_the_walk() -> None:
    """An instance path holds no pydantic label, so a key no schema takes is the instance's own, however it
    looks, and a key below it can't be matched to a declaration at the union's depth."""
    schema = {
        "type": "object",
        "properties": {"name": {"type": "string"}},
        "additionalProperties": False,
        "oneOf": [{"required": ["name"]}, {"required": ["name"]}],
    }
    assert _redacted(schema, "Unknown1", "name") == "/*/*"
    assert _redacted(schema, "Unknown1", "name", union_labels=True) == "/*/name"


def test_a_violation_below_a_key_branches_split_on_has_the_key_masked_in_its_public_pointer() -> None:
    """The public pointer the validation middleware copies into a finding and its message. The tag picks the
    branch that maps keys under ``p``; the other branch names ``secret`` there, so the key stays masked, and so
    does ``p``, which only the branches declare."""
    named = {"type": "object", "properties": {"secret": {"type": "string"}}}
    open_map = {"type": "object", "additionalProperties": {"type": "string"}}
    wrap = {
        "oneOf": [
            {"type": "object", "properties": {"kind": {"const": "named"}, "p": named}},
            {"type": "object", "properties": {"kind": {"const": "open"}, "p": open_map}},
        ]
    }
    schema = {"type": "object", "properties": {"wrap": wrap}}
    fresh = Registry().with_resource(SYNTHETIC, Resource.from_contents(_synthetic_document(schema)))
    (found,) = violations(SYNTHETIC, {"wrap": {"kind": "open", "p": {"secret": 7}}}, registry=fresh)
    assert found.public_pointer == "/wrap/*/*"


def _named_or_implicitly_open(name: str) -> dict[str, Any]:
    """Two alternatives: one names ``name`` under ``properties``; the other asks only for ``id``, so with no
    ``type``, ``properties`` or ``additionalProperties`` it takes any other key, ``name`` included."""
    return {"anyOf": [{"type": "object", "properties": {name: {"type": "string"}}}, {"required": ["id"]}]}


def test_a_key_only_a_branch_names_is_masked_when_another_branch_is_implicitly_open() -> None:
    schema = {"type": "object", "properties": {"wrap": _named_or_implicitly_open("secret")}}
    assert _redacted(schema, "wrap", "secret") == "/wrap/*"


def test_a_violation_under_a_key_only_a_branch_names_has_the_key_masked_in_its_public_pointer() -> None:
    schema = {"type": "object", "properties": {"wrap": _named_or_implicitly_open("secret")}}
    fresh = Registry().with_resource(SYNTHETIC, Resource.from_contents(_synthetic_document(schema)))
    (found,) = violations(SYNTHETIC, {"wrap": {"id": 1, "secret": float("nan")}}, registry=fresh)
    assert found.public_pointer == "/wrap/*"


def test_a_key_only_a_branch_behind_a_ref_in_an_allof_names_is_masked() -> None:
    schema = {
        "type": "object",
        "properties": {"wrap": {"allOf": [{"$ref": "#/$defs/Tagged"}]}},
        "$defs": {"Tagged": _named_or_implicitly_open("secret")},
    }
    assert _redacted(schema, "wrap", "secret") == "/wrap/*"


def _two_parts() -> dict[str, Any]:
    """Two schemas a relative ``part.schema.json`` can mean: one beside the root, which declares ``secret``,
    and one beside an embedded resource, an open map that declares only ``shown``."""
    return {
        "type": "object",
        "properties": {
            "outer": {"$ref": "part.schema.json"},
            "inner": {"$id": "embedded/inner.schema.json", "$ref": "part.schema.json"},
        },
        "$defs": {
            "RootPart": {
                "$id": "part.schema.json",
                "type": "object",
                "properties": {"secret": {"type": "string"}},
            },
            "EmbeddedPart": {
                "$id": "embedded/part.schema.json",
                "type": "object",
                "properties": {"shown": {"type": "string"}},
                "additionalProperties": {"type": "string"},
            },
        },
    }


def test_a_relative_ref_resolves_against_the_embedded_id_in_scope() -> None:
    """Under ``inner`` the reference means the embedded open map, so ``secret`` there is a map key."""
    assert _redacted(_two_parts(), "outer", "secret") == "/outer/secret"
    assert _redacted(_two_parts(), "inner", "secret") == "/inner/*"
    assert _redacted(_two_parts(), "inner", "shown") == "/inner/shown"


def test_a_violation_under_an_embedded_resource_has_its_map_key_masked_in_its_public_pointer() -> None:
    fresh = Registry().with_resource(SYNTHETIC, Resource.from_contents(_synthetic_document(_two_parts())))
    (found,) = violations(SYNTHETIC, {"inner": {"secret": 7}}, registry=fresh)
    assert found.pointer == "/inner/secret"
    assert found.public_pointer == "/inner/*"


def test_below_an_id_that_is_no_string_every_key_is_masked() -> None:
    """The scope a relative reference would resolve in is unknown there, so nothing below is trusted."""
    schema = {
        "type": "object",
        "properties": {"inner": {"$id": 5, "properties": {"name": {"type": "string"}}}},
    }
    assert _redacted(schema, "inner", "name") == "/inner/*"


def _map_of_marked(keyword: str) -> dict[str, Any]:
    """An object whose values, under ``keyword``, are objects an ``allOf`` conjunct declares ``marker`` in."""
    value = {"allOf": [{"type": "object", "properties": {"marker": {"type": "string"}}}]}
    if keyword == "patternProperties":
        return {"type": "object", "patternProperties": {"^": value}}
    return {"type": "object", "additionalProperties": value}


@pytest.mark.parametrize("keyword", ["additionalProperties", "patternProperties"])
def test_a_violation_below_a_map_key_prints_a_key_the_value_schema_declares(keyword: str) -> None:
    """Owner decision A (bhn-mol-fvtx.3): the value schema's allOf conjunct declares ``marker``, so it prints;
    the map key, which the instance picks, stays masked."""
    fresh = Registry().with_resource(
        SYNTHETIC, Resource.from_contents(_synthetic_document(_map_of_marked(keyword)))
    )
    (found,) = violations(SYNTHETIC, {"k": {"marker": 7}}, registry=fresh)
    assert found.pointer == "/k/marker"
    assert found.public_pointer == "/*/marker"


@pytest.mark.parametrize("keyword", ["additionalProperties", "patternProperties"])
def test_a_key_the_map_value_schema_does_not_declare_stays_masked(keyword: str) -> None:
    schema = _map_of_marked(keyword)
    assert _redacted(schema, "private-key", "marker") == "/*/marker"
    assert _redacted(schema, "marker", "other") == "/*/*"
    assert _redacted(schema, "marker") == "/*"


def test_a_pattern_value_schema_applies_to_a_key_that_properties_also_names() -> None:
    """The validator applies every matching pattern next to the named property, so the walk must too."""
    schema = {
        "type": "object",
        "properties": {"known": True},
        "patternProperties": {"^": {"properties": {"marker": {"type": "string"}}}},
    }
    assert _redacted(schema, "known", "marker") == "/known/marker"
    assert _redacted(schema, "instance-key", "marker") == "/*/marker"
    assert _redacted(schema, "known", "other") == "/known/*"


def test_a_key_only_a_branch_of_a_map_value_schema_declares_stays_masked() -> None:
    value = {"oneOf": [{"type": "object", "properties": {"marker": {"type": "string"}}}, {"type": "object"}]}
    schema = {"type": "object", "additionalProperties": value}
    assert _redacted(schema, "k", "marker") == "/*/*"


def test_a_malformed_id_in_an_unused_anyof_branch_leaves_the_real_finding() -> None:
    """Entering that branch's scope fails, so the branch is dropped from the walk instead of raising."""
    schema = {
        "type": "object",
        "properties": {"n": {"type": "string"}},
        # The validator stops at the first branch that matches, so it never enters the malformed one.
        "anyOf": [True, {"$id": "http://[malformed"}],
    }
    fresh = Registry().with_resource(SYNTHETIC, Resource.from_contents(_synthetic_document(schema)))
    (found,) = violations(SYNTHETIC, {"n": 7}, registry=fresh)
    assert (found.public_pointer, found.schema_path) == ("/n", f"{SYNTHETIC}#/properties/n/type")


@pytest.mark.parametrize("ref", ["#/$defs/text/0", "#/$defs/number/x"])
def test_a_key_under_a_ref_that_traverses_a_scalar_is_masked(ref: str) -> None:
    schema = {"type": "object", "properties": {"a": {"$ref": ref}}, "$defs": {"text": "str", "number": 5}}
    assert _redacted(schema, "a", "k") == "/a/*"


def test_a_key_under_a_ref_into_a_schema_whose_id_is_no_string_is_masked() -> None:
    schema = {
        "type": "object",
        "properties": {"a": {"$ref": "#/$defs/odd/properties/k"}},
        "$defs": {"odd": {"$id": 5, "properties": {"k": {"properties": {"name": {"type": "string"}}}}}},
    }
    assert _redacted(schema, "a", "name") == "/a/*"


# A recursive YAML alias builds a list or mapping that holds itself. No JSON text can write one, so the walk
# that runs before the schema refuses it with the i-json rule at the container that repeats its ancestor.
COMMON_ID = f"{CONTRACTS}record/common.schema.json"  # its root accepts any JSON value


@pytest.mark.parametrize(
    ("text", "pointer", "public_pointer"),
    [("- &loop [*loop]", "/0/0", "/0/0"), ("a: &loop {b: *loop}", "/a/b", "/*/*")],
    ids=["list", "mapping"],
)
def test_a_container_that_holds_itself_is_refused_not_walked_forever(
    text: str, pointer: str, public_pointer: str
) -> None:
    instance = yaml.safe_load(text)
    (found,) = violations(COMMON_ID, instance)
    assert (found.pointer, found.public_pointer, found.schema_path, found.message) == (
        pointer,
        public_pointer,
        "",
        validation.I_JSON_RULE,
    )
    with pytest.raises(ContractViolation, match="i-json"):
        validate(COMMON_ID, instance)


def test_a_container_reached_twice_without_a_cycle_is_accepted() -> None:
    instance = yaml.safe_load("a: &shared {k: [1]}\nb: *shared\nc: [*shared, *shared]")
    assert instance["a"] is instance["b"]
    assert violations(COMMON_ID, instance) == []
    instance["a"]["k"].append(float("nan"))  # every path to the shared node is still walked
    (found,) = violations(COMMON_ID, instance)
    assert found.pointer == "/a/k/1"


DEEP = 100_000
"""Levels of nesting, past Python's default call-stack depth."""


def test_a_deep_instance_with_a_shared_leaf_is_walked_and_a_cycle_at_its_bottom_is_refused() -> None:
    shared: dict[str, Any] = {"k": "fine"}
    root: list[Any] = []
    level = root
    for _ in range(DEEP - 1):
        inner: list[Any] = [shared]
        level.append(inner)
        level = inner
    assert violations(COMMON_ID, root) == []
    level.append(root)
    (found,) = violations(COMMON_ID, root)
    assert (found.pointer, found.message) == ("/0" + "/1" * (DEEP - 1), validation.I_JSON_RULE)


# YAML builds containers JSON has no form for: !!omap and !!pairs give a list of tuples, which can alias back to
# the list, !!set gives a set, !!binary gives bytes, and a mapping key can be null, a number or a boolean. Each is
# refused with the i-json rule at the container, before a permissive schema could accept it or the walk could miss
# an edge through it.
@pytest.mark.parametrize(
    ("text", "pointer", "public_pointer"),
    [
        ("a: &loop !!omap [k: *loop]", "/a/0", "/*/0"),
        ("a: &loop !!pairs [k: *loop]", "/a/0", "/*/0"),
        ("a: !!set {k}", "/a", "/*"),
        ("a: [1, {null: &loop [*loop]}]", "/a/1", "/*/1"),
        ("a: {1: &loop [*loop]}", "/a", "/*"),
        ("a: {true: x}", "/a", "/*"),
        ("a: !!binary YQ==", "/a", "/*"),
    ],
    ids=["omap-cycle", "pairs-cycle", "set", "null-key", "integer-key", "boolean-key", "binary"],
)
def test_a_container_json_cannot_write_is_refused_at_the_container(
    text: str, pointer: str, public_pointer: str
) -> None:
    instance = yaml.safe_load(text)
    (found,) = violations(COMMON_ID, instance)
    assert (found.pointer, found.public_pointer, found.schema_path, found.message) == (
        pointer,
        public_pointer,
        "",
        validation.I_JSON_RULE,
    )
    with pytest.raises(ContractViolation, match="i-json"):
        validate(COMMON_ID, instance)
