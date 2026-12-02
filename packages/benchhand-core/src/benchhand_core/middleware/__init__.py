# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The middleware of the tool contract (spec 011): descriptor checks, and the chain every tool call passes."""

from benchhand_core.middleware.chain import BoundTool, Chain, ChainSlots, ToolBody
from benchhand_core.middleware.containment import InputOutsideRoots, NamedRoot
from benchhand_core.middleware.parse import ArgumentsRefused, parse_arguments
from benchhand_core.middleware.policy import (
    PolicyStep,
    StageAllowed,
    StageCheck,
    StageCheckUnavailable,
    StageDecision,
    StageRefused,
)
from benchhand_core.middleware.provenance import ProvenanceStep, ProviderHost, RegisteredProvider
from benchhand_core.middleware.registry import RegistryRefused, ToolRegistry, ToolSchemas
from benchhand_core.middleware.step import (
    CallContext,
    CallState,
    Envelope,
    InputHandle,
    JsonObject,
    RefusedArgument,
    ReportedInput,
    Step,
    Surface,
    ToolReport,
    ValidationStep,
)
from benchhand_core.middleware.validation import ContractValidation, InputModelMissing, ToolContractsMissing

__all__ = [
    "ArgumentsRefused",
    "BoundTool",
    "CallContext",
    "CallState",
    "Chain",
    "ChainSlots",
    "ContractValidation",
    "Envelope",
    "InputHandle",
    "InputModelMissing",
    "InputOutsideRoots",
    "JsonObject",
    "NamedRoot",
    "PolicyStep",
    "ProvenanceStep",
    "ProviderHost",
    "RefusedArgument",
    "RegisteredProvider",
    "RegistryRefused",
    "ReportedInput",
    "StageAllowed",
    "StageCheck",
    "StageCheckUnavailable",
    "StageDecision",
    "StageRefused",
    "Step",
    "Surface",
    "ToolBody",
    "ToolContractsMissing",
    "ToolRegistry",
    "ToolReport",
    "ToolSchemas",
    "ValidationStep",
    "parse_arguments",
]
