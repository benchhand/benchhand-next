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
from datetime import UTC, datetime, timedelta, timezone
from typing import Annotated, Any, cast

import benchhand_contracts
import pytest
from benchhand_contracts import (
    AuditEntry,
    ContractRefusal,
    Envelope,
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


def test_a_lone_surrogate_is_refused_by_the_i_json_rule_without_its_value() -> None:
    """A string that isn't I-JSON has no schema keyword; the refusal names the rule i-json and the pointer."""
    (example,) = [e for e in schema_at(Envelope.published_schema_id)["examples"] if "job" in e]
    broken = copy.deepcopy(example)
    broken["job"]["error"] = SECRET + "\ud800"
    with pytest.raises(ContractRefusal) as refused:
        Envelope.model_validate(broken)
    # job is declared by the envelope schema, so its key stays; only instance-chosen keys are masked.
    assert [(error["pointer"], error["rule"]) for error in refused.value.errors()] == [
        ("/job/error", "i-json")
    ]
    _assert_value_free(refused.value)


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
    # Only the environment union's branches declare addons and url, so they are masked as well.
    assert [(error["pointer"], error["rule"]) for error in refused.value.errors()] == [
        ("/environment/*/0/*", "pattern"),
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
    with pytest.raises(ContractRefusal, match="/environment: required requires-python") as refused:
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


def _with_timestamp(wrapper: type[SchemaCheckedModel], stamp: str) -> dict[str, Any]:
    """The wrapper's first example with a timestamp, with that timestamp set to ``stamp``: an audit entry's
    time, or an envelope job's createdAt."""
    examples = schema_at(wrapper.published_schema_id)["examples"]
    if wrapper is AuditEntry:
        return copy.deepcopy(examples[0]) | {"time": stamp}
    example = copy.deepcopy(next(example for example in examples if "job" in example))
    example["job"]["createdAt"] = stamp
    return example


TIMESTAMPS = [
    "2026-03-02T09:14:07Z",
    "2026-03-02T09:14:07.4Z",
    "2026-03-02T09:14:07.412Z",
    "2026-03-02T09:14:07.41200Z",
    "2026-03-02T09:14:07.412345+02:00",
]
# An envelope's job is a JobHandle, whose times are UTC with at most three fractional digits (spec 004 FR-058).
HANDLE_TIMESTAMPS = TIMESTAMPS[:3]


@pytest.mark.parametrize(
    ("wrapper", "stamp"),
    [(AuditEntry, stamp) for stamp in TIMESTAMPS] + [(Envelope, stamp) for stamp in HANDLE_TIMESTAMPS],
    ids=lambda value: value if isinstance(value, str) else value.__name__,
)
def test_a_timestamp_keeps_its_exact_string_on_the_wire(
    wrapper: type[SchemaCheckedModel], stamp: str
) -> None:
    # Fractional precisions 0, 1, 3, 5 and 6; pydantic alone would write each but the first as six digits.
    given = _with_timestamp(wrapper, stamp)
    built = [
        wrapper.model_validate(given),
        wrapper(cast(Any, given)) if wrapper is AuditEntry else wrapper(**given),
        wrapper.model_validate_json(json.dumps(given)),
    ]
    for instance in built:
        assert instance.to_wire() == given
        assert instance.to_wire_json() == json.dumps(given, separators=(",", ":"))
        assert wrapper.model_validate(instance).to_wire() == given
        assert wrapper.model_validate(instance.model_copy()).to_wire() == given


def test_a_timestamp_a_copy_changed_is_written_in_pydantics_form() -> None:
    entry = AuditEntry.model_validate(_with_timestamp(AuditEntry, "2026-03-02T09:14:07.412Z"))
    later = datetime(2026, 3, 2, 9, 14, 8, 412000, tzinfo=UTC)
    # Same instant, another offset: the accepted string no longer says what the field holds.
    elsewhere = datetime(2026, 3, 2, 11, 14, 7, 412000, tzinfo=timezone(timedelta(hours=2)))
    for changed, written in [
        (later, "2026-03-02T09:14:08.412000Z"),
        (elsewhere, "2026-03-02T11:14:07.412000+02:00"),
    ]:
        copied = entry.model_copy(update={"root": entry.root.model_copy(update={"time": changed})})
        assert copied.to_wire()["time"] == written
        assert AuditEntry.model_validate(copied).to_wire()["time"] == written


@pytest.mark.parametrize("stamp", ["2026-02-30T09:14:07Z", "2026-12-31T23:59:60Z"])
def test_a_timestamp_the_calendar_lacks_is_refused_without_its_value(stamp: str) -> None:
    """The stated limit: the schema's pattern checks the form, not the calendar, so the schema and Ajv accept
    this timestamp, and only the Python path refuses it, because no datetime exists for it."""
    given = _with_timestamp(AuditEntry, stamp) | {"call_id": SECRET}
    assert violations(AuditEntry.published_schema_id, given) == []
    with pytest.raises(ContractRefusal) as refused:
        AuditEntry.model_validate(given)
    # Pydantic tries each branch of the entry's union, so the refusal names the date's failure in one branch
    # and, under redacted pointers, the other branch's own field.
    assert "datetime_from_date_parsing" in {error["rule"] for error in refused.value.errors()}
    assert stamp not in refused.value.json()
    _assert_value_free(refused.value)


def test_a_built_stamp_is_a_valid_nested_provenance() -> None:
    entry = next(
        example
        for example in schema_at(AuditEntry.published_schema_id)["examples"]
        if "tool" in example.get("provenance", {})
    )
    stamp = ProvenanceStamp(entry["provenance"])
    for built in (
        AuditEntry.model_validate(entry | {"provenance": stamp}),
        AuditEntry(cast(Any, entry | {"provenance": stamp})),
    ):
        assert built.to_wire() == entry
    broken = ProvenanceStamp(entry["provenance"]).model_copy()
    broken.root.tool_sha256 = "0" * 64  # both identities: the stamp's oneOf refuses it inside the entry
    with pytest.raises(ContractRefusal, match="oneOf"):
        AuditEntry.model_validate(entry | {"provenance": broken})
