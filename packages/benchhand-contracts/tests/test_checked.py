# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""benchhand_contracts.SchemaCheckedModel, the base of every schema-checked wrapper: a refusal holds no input
value or input-defined key on either failure path, the published schema judges the raw wire-form input before
pydantic coerces it, an instance passed back in is checked again, and ``to_wire`` gives back what was given,
with no null for an unset optional."""

from __future__ import annotations

import copy
import json
import traceback
from typing import Annotated, Any

import benchhand_contracts
import pytest
from benchhand_contracts import (
    ContractRefusal,
    Finding,
    ProvenanceStamp,
    ProviderManifest,
    SchemaCheckedModel,
    schema_at,
    violations,
)
from benchhand_contracts.models.common.finding_schema import BenchhandFinding, Severity
from benchhand_contracts.models.provider.manifest_schema import BenchhandProviderToml
from pydantic import Field, field_validator

SECRET = "hunter2"
URL_WITH_CREDENTIALS = f"https://user:{SECRET}@x/"  # gitleaks:allow (fake credential)
WRAPPERS = [
    wrapper
    for wrapper in (getattr(benchhand_contracts, name) for name in benchhand_contracts.__all__)
    if isinstance(wrapper, type)
    and issubclass(wrapper, SchemaCheckedModel)
    and wrapper is not SchemaCheckedModel
]
FINDING: dict[str, Any] = {
    "code": "record.schema",
    "severity": "error",
    "message": "bad",
    "path": "hw/x.yaml",
}


def _manifest() -> dict[str, Any]:
    (example,) = (
        example
        for example in schema_at(ProviderManifest.published_schema_id)["examples"]
        if example["environment"]["kind"] == "freecad"
    )
    return copy.deepcopy(example)


def _assert_value_free(refusal: ContractRefusal) -> None:
    shown = (
        str(refusal),
        repr(refusal),
        repr(refusal.errors()),
        refusal.json(),
        "".join(traceback.format_exception(refusal)),
    )
    for text in shown:
        assert SECRET not in text
    assert refusal.__cause__ is None
    assert refusal.__suppress_context__ is True


def test_every_wrapper_is_checked_hides_its_input_and_revalidates() -> None:
    assert {wrapper.__name__ for wrapper in WRAPPERS} >= {
        "Envelope",
        "Finding",
        "ProvenanceStamp",
        "ProviderManifest",
        "SealIntent",
        "VerificationRow",
    }
    for wrapper in WRAPPERS:
        assert wrapper.model_config.get("hide_input_in_errors") is True, wrapper
        assert wrapper.model_config.get("revalidate_instances") == "always", wrapper


def test_a_schema_refusal_holds_no_value_and_no_map_key() -> None:
    manifest: dict[str, Any] = _manifest() | {"timeouts": {SECRET: 0}}
    manifest["environment"]["addons"][0]["url"] = URL_WITH_CREDENTIALS
    # The validator's raw messages and pointers quote the value and the key; the wrapper's refusal must not.
    raw = violations(ProviderManifest.published_schema_id, manifest)
    assert SECRET in " ".join(f"{violation.pointer} {violation.message}" for violation in raw)
    with pytest.raises(ContractRefusal) as refused:
        ProviderManifest.model_validate(manifest)
    assert [(error["pointer"], error["rule"]) for error in refused.value.errors()] == [
        ("/environment/addons/0/url", "pattern"),
        ("/timeouts/*", "minimum"),
    ]
    _assert_value_free(refused.value)


def test_a_map_key_is_redacted_even_when_another_contract_declares_it_as_a_property() -> None:
    """message is a Finding property, but under timeouts it is a key the manifest's author chose."""
    with pytest.raises(ContractRefusal) as refused:
        ProviderManifest.model_validate(_manifest() | {"timeouts": {"message": 0}})
    assert [error["pointer"] for error in refused.value.errors()] == ["/timeouts/*"]


def test_a_refusal_raised_while_the_caller_handles_an_exception_shows_none_of_its_input() -> None:
    manifest = _manifest()
    manifest["environment"]["addons"][0]["url"] = "http://github.com/shaise/FreeCAD_SheetMetal"
    try:
        try:
            raise ValueError(f"the caller's own error, quoting {URL_WITH_CREDENTIALS}")
        except ValueError:
            ProviderManifest.model_validate(manifest)
    except ContractRefusal as refusal:
        assert isinstance(refusal.__context__, ValueError)  # Python keeps it; from None hides it
        _assert_value_free(refusal)
    else:
        pytest.fail("the manifest was accepted")


def test_a_schema_refusal_from_json_text_or_keywords_holds_no_value() -> None:
    manifest = _manifest()
    manifest["environment"]["addons"][0]["url"] = URL_WITH_CREDENTIALS
    with pytest.raises(ContractRefusal) as from_json:
        ProviderManifest.model_validate_json(json.dumps(manifest))
    _assert_value_free(from_json.value)
    with pytest.raises(ContractRefusal) as from_keywords:
        Finding(code="record.schema", severity=Severity.error, message="bad", path=f"../{SECRET}")
    _assert_value_free(from_keywords.value)


class _PydanticRefuses(ProviderManifest):
    """A wrapper whose own pydantic rules refuse a summary and a timeout that the schema accepts, to reach
    pydantic's failure path."""

    timeouts: dict[str, Annotated[int, Field(lt=0)]] | None = None

    @field_validator("summary")
    @classmethod
    def _no_summary(cls, value: str | None) -> str | None:
        raise ValueError(f"no summary such as {value}")


def test_a_pydantic_refusal_holds_no_value_and_no_map_key() -> None:
    manifest = _manifest() | {"summary": URL_WITH_CREDENTIALS, "timeouts": {SECRET: 60}}
    assert violations(ProviderManifest.published_schema_id, manifest) == []
    with pytest.raises(ContractRefusal) as refused:
        _PydanticRefuses.model_validate(manifest)
    assert [(error["pointer"], error["rule"]) for error in refused.value.errors()] == [
        ("/summary", "value_error"),
        ("/timeouts/*", "less_than"),
    ]
    _assert_value_free(refused.value)


def test_a_refusal_of_a_missing_field_names_it() -> None:
    with pytest.raises(ContractRefusal) as refused:
        Finding.model_validate({"code": "record.schema", "severity": "error", "subject": "LMP-0001"})
    assert refused.value.errors() == [
        {
            "pointer": "",
            "schema_path": f"{Finding.published_schema_id}#/required",
            "rule": "required message",
            "missing": "message",
        }
    ]


def test_a_string_for_an_integer_is_refused_before_pydantic_coerces_it() -> None:
    manifest = _manifest()
    manifest["protocol"]["min"] = "1"
    assert BenchhandProviderToml.model_validate(manifest).protocol.min == 1  # pydantic alone coerces it
    with pytest.raises(ContractRefusal, match="/protocol/min: type"):
        ProviderManifest.model_validate(manifest)
    finding = FINDING | {"line": "3"}
    assert BenchhandFinding.model_validate(finding).line == 3
    with pytest.raises(ContractRefusal, match="/line: type"):
        Finding.model_validate(finding)


def test_a_copy_updated_to_break_the_schema_is_refused_when_validated_again() -> None:
    valid = Finding.model_validate(FINDING)
    broken = valid.model_copy(update={"path": f"../{SECRET}"})  # model_copy runs no validation
    with pytest.raises(ContractRefusal, match="/path: not"):
        Finding.model_validate(broken)
    assert Finding.model_validate(valid).to_wire() == FINDING


def test_a_nested_dict_keyed_by_python_names_is_refused() -> None:
    """The wrappers take the wire form only: requires_python is the generated model's Python name for the
    contract's requires-python."""
    manifest = _manifest()
    manifest["environment"] = {
        "kind": "uv",
        "requires_python": ">=3.12",
        "dependencies": [f"{SECRET}==1.0"],
    }
    BenchhandProviderToml.model_validate(manifest)  # the generated model alone accepts either name
    with pytest.raises(ContractRefusal, match="/environment: oneOf") as refused:
        ProviderManifest.model_validate(manifest)
    _assert_value_free(refused.value)


def _examples() -> list[tuple[type[SchemaCheckedModel], Any]]:
    return [
        (wrapper, example)
        for wrapper in WRAPPERS
        for example in schema_at(wrapper.published_schema_id).get("examples", [])
    ]


@pytest.mark.parametrize(
    ("wrapper", "example"), _examples(), ids=lambda value: value.__name__ if isinstance(value, type) else ""
)
def test_an_example_round_trips_through_the_wire_form(
    wrapper: type[SchemaCheckedModel], example: Any
) -> None:
    built = wrapper.model_validate(example)
    assert built.to_wire() == example
    assert json.loads(built.to_wire_json()) == example
    assert violations(wrapper.published_schema_id, built.to_wire()) == []
    assert wrapper.model_validate(built).to_wire() == example  # a built instance validates as its wire form


def test_every_wrapper_has_an_example() -> None:
    assert {wrapper for wrapper, _ in _examples()} == set(WRAPPERS)


def test_a_root_model_wrapper_takes_its_wire_form_positionally() -> None:
    """ProvenanceStamp wraps a RootModel, which is built as ProvenanceStamp(wire_dict)."""
    examples = schema_at(ProvenanceStamp.published_schema_id)["examples"]
    for example in examples:
        assert ProvenanceStamp(example).to_wire() == example
    broken = copy.deepcopy(examples[0]) | {"call_id": SECRET}
    with pytest.raises(ContractRefusal) as refused:
        ProvenanceStamp(broken)
    _assert_value_free(refused.value)
