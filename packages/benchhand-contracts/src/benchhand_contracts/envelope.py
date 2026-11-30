# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""``Envelope``: the generated model of ``schemas/envelope/envelope.schema.json`` that also checks the schema's
own rules when it is built.

datamodel-code-generator drops the schema's ``allOf`` of ``if``/``then`` rules, so the generated
``BenchhandMcpToolResultEnvelopeProvisional`` accepts a cold result with no ``warm_reason``, a refusal with
no reason, a job handle on a result that isn't pending, or a verdict on one that isn't ok. This subclass runs
the published schema on every envelope it builds, so no envelope that breaks the contract leaves the process
(ADR-0017: every boundary validates at runtime)."""

from __future__ import annotations

from typing import ClassVar

from .checked import SchemaCheckedModel
from .models.envelope.envelope_schema import BenchhandMcpToolResultEnvelopeProvisional

ENVELOPE_SCHEMA_ID = "https://benchhand.github.io/benchhand/contracts/envelope/envelope.schema.json"


class Envelope(SchemaCheckedModel, BenchhandMcpToolResultEnvelopeProvisional):
    """A tool result envelope, refused with a ``ContractRefusal`` unless it matches the published
    schema."""

    published_schema_id: ClassVar[str] = ENVELOPE_SCHEMA_ID
