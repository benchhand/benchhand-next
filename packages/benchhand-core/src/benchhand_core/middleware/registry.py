# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The runtime tool registry (spec 011, FR-001, FR-007, FR-013, FR-064; data-model.md, "ToolRegistry
(runtime)").

It loads the generated ``registry.json`` and the bundled schemas beside it, runs the descriptor checks again, and
binds each tool body to its descriptor. A body with no descriptor is refused. An entry with no body is in no view.
Each surface has its own view: ``mcp`` and ``debug`` leave out admin descriptors, ``cli`` includes them, and every
view leaves out a tool whose flag is off, from the set of enabled flags the edge passes in once (research R15).
Every view and every schema it hands out is a copy, so no caller changes what the registry holds."""

from __future__ import annotations

import copy
import json
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from importlib.resources import files
from importlib.resources.abc import Traversable

from benchhand_contracts.models.tool.registry_schema import (
    BenchhandToolRegistryProvisional,
    ContractReference,
    ToolRegistryEntry,
)

from benchhand_core.middleware.chain import BoundTool, Chain, ChainSlots, ToolBody
from benchhand_core.middleware.descriptors import DeclaredTool, ToolDescriptor, check_descriptors
from benchhand_core.middleware.dispatch import surface_admits
from benchhand_core.middleware.step import JsonObject, Surface
from benchhand_core.record.finding import Finding, error

REGISTRY_FILE = "registry.json"
REGISTRY_FOLDER: Traversable = files("benchhand_contracts") / "tools"
"""The folder of the generated ``registry.json`` and the bundled schemas in the installed contracts package."""
BODY_WITHOUT_DESCRIPTOR = "tool.body_without_descriptor"


class RegistryRefused(Exception):
    """The registry refused to load; ``findings`` names each tool that failed."""

    def __init__(self, findings: Iterable[Finding]) -> None:
        self.findings = [finding.model_copy(deep=True) for finding in findings]
        lines = [f"  {finding.code} {finding.path}: {finding.message}" for finding in self.findings]
        super().__init__("the tool registry refused to load:\n" + "\n".join(lines))


@dataclass(frozen=True)
class ToolSchemas:
    """A tool's contracts as its registry entry names them, with the bundled schemas generated for the host."""

    input: ContractReference
    """The input contract's ``$id`` and ``x-version``."""
    payload: ContractReference
    """The payload contract's ``$id`` and ``x-version``."""
    input_schema: JsonObject
    """The bundled input schema, which validates the whole arguments object."""
    output_schema: JsonObject
    """The bundled output schema: the envelope with its payload narrowed."""


@dataclass(frozen=True)
class _Loaded:
    entry: ToolRegistryEntry
    schemas: ToolSchemas


class ToolRegistry:
    """The built tools, each bound to its body, with a view per surface."""

    def __init__(self, tools: Mapping[str, BoundTool], schemas: Mapping[str, ToolSchemas]) -> None:
        self._tools = {name: _copied(tool) for name, tool in tools.items()}
        self._schemas = copy.deepcopy(dict(schemas))

    @classmethod
    def load(
        cls,
        bodies: Mapping[str, ToolBody],
        *,
        defined_flags: Collection[str],
        enabled_flags: Collection[str],
        folder: Traversable = REGISTRY_FOLDER,
    ) -> ToolRegistry:
        """The registry in ``folder`` with ``bodies`` bound by tool name, checked against the flags flags.yaml
        defines and viewed through the flags the edge turned on. Raises ``RegistryRefused`` on a failed
        descriptor check or a body with no descriptor (FR-001, SC-001)."""
        registry = BenchhandToolRegistryProvisional.model_validate_json((folder / REGISTRY_FILE).read_bytes())
        loaded = [_Loaded(entry, _schemas(folder, entry)) for entry in registry.tools]
        findings = check_descriptors((_declared(tool) for tool in loaded), defined_flags)
        names = {tool.entry.descriptor.name for tool in loaded}
        findings.extend(_body_without_descriptor(name) for name in sorted(set(bodies) - names))
        if findings:
            raise RegistryRefused(findings)
        tools = {
            name: BoundTool(tool.entry.descriptor, bodies[name])
            for tool in loaded
            if (name := tool.entry.descriptor.name) in bodies and _flag_on(tool.entry, enabled_flags)
        }
        return cls(tools, {tool.entry.descriptor.name: tool.schemas for tool in loaded})

    def _tools_for_chain(self) -> dict[str, BoundTool]:
        """Copies of every flag-on tool, admin tools included, by name: what the chain is built over. Private:
        the registry hands a body only to the chain (FR-060). Dispatch, not this set, keeps an admin tool off
        ``mcp`` and ``debug`` (FR-064)."""
        return {name: _copied(tool) for name, tool in self._tools.items()}

    def view(self, surface: Surface) -> dict[str, ToolDescriptor]:
        """The descriptors ``surface`` may dispatch, by name, for listing them (an MCP ``tools/list``): ``mcp``
        and ``debug`` leave out admin descriptors. A view holds no body (FR-060)."""
        return {
            name: tool.descriptor.model_copy(deep=True)
            for name, tool in self._tools.items()
            if surface_admits(tool.descriptor, surface)
        }

    def schemas(self, tool_name: str) -> ToolSchemas:
        """A copy of the contracts and bundled schemas of the tool ``tool_name``."""
        return copy.deepcopy(self._schemas[tool_name])

    def chain(self, slots: ChainSlots | None = None) -> Chain:
        """The chain over the tools, whose validation step checks each tool against its schemas here. Raises
        ``InputModelMissing`` when no generated model answers a tool's input contract."""
        return Chain(self._tools_for_chain(), slots, schemas=self._schemas)


def _copied(tool: BoundTool) -> BoundTool:
    return BoundTool(tool.descriptor.model_copy(deep=True), tool.body)


def _schemas(folder: Traversable, entry: ToolRegistryEntry) -> ToolSchemas:
    return ToolSchemas(
        input=entry.input,
        payload=entry.payload,
        input_schema=json.loads((folder / entry.input_schema).read_bytes()),
        output_schema=json.loads((folder / entry.output_schema).read_bytes()),
    )


def _declared(tool: _Loaded) -> DeclaredTool:
    """The entry as the descriptor checks read it. Its findings point at the bundled input schema, relative to
    the registry's folder, because an entry carries no declaration path."""
    fields = list(tool.schemas.input_schema.get("properties", {}))
    return DeclaredTool(tool.entry.descriptor, tool.entry.input_schema, fields, tool.entry.payload.id)


def _flag_on(entry: ToolRegistryEntry, enabled: Collection[str]) -> bool:
    flag = entry.descriptor.flag
    return flag is None or flag in enabled


def _body_without_descriptor(name: str) -> Finding:
    message = f"tool {name}: a body is bound to a tool with no descriptor in the registry"
    return error(BODY_WITHOUT_DESCRIPTOR, REGISTRY_FILE, message, subject=name)
