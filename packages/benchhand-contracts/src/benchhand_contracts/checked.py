# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""``SchemaCheckedModel``: the one base of every wrapper that holds a generated model to its published schema
(ADR-0017: every boundary validates at runtime).

A wrapper subclasses it ahead of the generated model and names its schema::

    class Finding(SchemaCheckedModel, BenchhandFinding):
        published_schema_id: ClassVar[str] = FINDING_SCHEMA_ID

Building or validating the wrapper runs the published schema on the input as it would go over the wire, before
pydantic coerces it, so ``"1"`` for an integer or a free-form timestamp is refused exactly as the Python and Ajv
validators refuse it. An instance passed to ``model_validate``, such as a ``model_copy(update=...)``, is validated
again from its wire form. As a field of another pydantic model a wrapper would be revalidated from all its
attributes, set or not, so no model declares one as a field type.

The input is the wire form only: object keys are the contract's names, such as ``requires-python``, at every
level. A nested dict keyed by the generated model's Python names is refused; a nested model object is turned
into its wire form first.

A refusal is a :class:`ContractRefusal`, never pydantic's ``ValidationError``. It names each failure by a JSON
pointer and the rule that failed, never by the value, and a key of a map in the pointer is written as ``*``.
The schema validator's messages quote the rejected value, and pydantic's errors carry the input, so either
could take a credential out of the process (spec 005, FR-082). ``to_wire`` gives the instance as the contract
has it, with an unset optional left out rather than written as ``null``."""

from __future__ import annotations

import json
from enum import Enum
from typing import Any, ClassVar, Self

from pydantic import BaseModel, ConfigDict, ValidationError, model_validator
from pydantic_core import to_jsonable_python

from .validation import ContractViolation, redacted_pointer, violations


class ContractRefusal(ValueError):
    """A wrapper refused its input. It holds no input value: ``violations`` keep only each failure's redacted
    pointer, its schema path, the rule that failed and, for a missing property, the property's name."""

    def __init__(self, schema_id: str, found: list[ContractViolation]) -> None:
        self.schema_id = schema_id
        self.violations = found
        super().__init__("; ".join(str(violation) for violation in found))

    def errors(self) -> list[dict[str, str | None]]:
        """Each failure as a dict of ``pointer``, ``schema_path``, ``rule`` and ``missing``."""
        return [
            {
                "pointer": violation.pointer,
                "schema_path": violation.schema_path,
                "rule": violation.message,
                "missing": violation.missing,
            }
            for violation in self.violations
        ]

    def json(self) -> str:
        """``errors()`` as JSON text."""
        return json.dumps(self.errors())


def _value_free(violation: ContractViolation) -> ContractViolation:
    """``violation`` with its redacted pointer and, for its message, the rule that failed."""
    if not violation.schema_path:
        rule = "finite number"  # A NaN or Infinity has no keyword in the schema.
    else:
        rule = violation.schema_path.rsplit("/", 1)[-1]
    if violation.missing is not None:
        rule = f"{rule} {violation.missing}"
    return ContractViolation(
        violation.schema_id, violation.public_pointer, violation.schema_path, rule, violation.missing
    )


def _wire(value: Any) -> Any:
    """``value`` as JSON would carry it: a model by ``to_wire``'s rules, an enum by its value, a tuple as a
    list. A plain string stays a string, and a dict keeps its keys, so the schema sees what the caller gave."""
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json", by_alias=True, exclude_unset=True, warnings=False)
    if isinstance(value, dict):
        return {key: _wire(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_wire(item) for item in value]
    if isinstance(value, Enum):
        return _wire(value.value)
    return to_jsonable_python(value)


class SchemaCheckedModel(BaseModel):
    """Refused with a :class:`ContractRefusal` unless the wire-form input matches the published schema at
    ``published_schema_id``. Put it first among the bases, before the generated model."""

    model_config = ConfigDict(hide_input_in_errors=True, revalidate_instances="always")
    published_schema_id: ClassVar[str]

    def __init__(self, /, *args: Any, **data: Any) -> None:
        # A wrapper over a RootModel, such as ProvenanceStamp, takes its root positionally.
        try:
            super().__init__(*args, **data)  # pyright: ignore[reportCallIssue]
        except ValidationError as error:
            refusal = self._refusal(error)
        else:
            return
        # From None, so a traceback shows neither pydantic's error nor an exception the caller is handling.
        raise refusal from None

    @classmethod
    def model_validate(cls, obj: Any, **options: Any) -> Self:
        # An instance, such as a model_copy(update=...), is validated again from its wire form: pydantic would
        # hand the before validator every attribute, set or not.
        wire = _wire(obj) if isinstance(obj, BaseModel) else obj
        try:
            return super().model_validate(wire, **options)
        except ValidationError as error:
            refusal = cls._refusal(error)
        raise refusal from None

    @classmethod
    def model_validate_json(cls, json_data: str | bytes | bytearray, **options: Any) -> Self:
        try:
            return super().model_validate_json(json_data, **options)
        except ValidationError as error:
            refusal = cls._refusal(error)
        raise refusal from None

    @classmethod
    def model_validate_strings(cls, obj: Any, **options: Any) -> Self:
        try:
            return super().model_validate_strings(obj, **options)
        except ValidationError as error:
            refusal = cls._refusal(error)
        raise refusal from None

    @classmethod
    def _refusal(cls, error: ValidationError) -> ContractRefusal:
        """``error`` without its input: the schema's own refusal when it raised one, else each of pydantic's
        failures by its redacted location and its error type."""
        for item in error.errors(include_url=False, include_input=False):
            raised = item.get("ctx", {}).get("error")
            if isinstance(raised, ContractRefusal):
                return ContractRefusal(raised.schema_id, raised.violations)
        found = [
            ContractViolation(
                cls.published_schema_id,
                redacted_pointer(cls.published_schema_id, item["loc"]),
                "",
                item["type"],
            )
            for item in error.errors(include_url=False, include_input=False, include_context=False)
        ]
        return ContractRefusal(cls.published_schema_id, found)

    @model_validator(mode="before")
    @classmethod
    def _matches_the_published_schema(cls, data: Any) -> Any:
        found = violations(cls.published_schema_id, _wire(data))
        if found:
            raise ContractRefusal(cls.published_schema_id, [_value_free(violation) for violation in found])
        return data

    def to_wire(self) -> dict[str, Any]:
        """The instance as the contract has it: JSON values under the contract's names, with only the fields
        that were given. An unset optional is left out, never written as ``null``."""
        return self.model_dump(mode="json", by_alias=True, exclude_unset=True)

    def to_wire_json(self) -> str:
        """``to_wire`` as JSON text."""
        return self.model_dump_json(by_alias=True, exclude_unset=True)
