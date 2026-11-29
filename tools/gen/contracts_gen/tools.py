# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The tool registry, ``tools/registry.json``, from the tools the normaliser lifted (spec 011, research R3).

Each tool's descriptor first passes the descriptor checks of ``benchhand_core.middleware.descriptors``, and
any finding fails generation. The registry then holds one entry per tool, sorted by name, and must validate
against the published ``tool/registry`` contract. An entry names the paths of the tool's bundled input and
output schemas, which the schema bundler writes beside the registry.
"""

from __future__ import annotations

import json
import posixpath
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from benchhand_contracts.validation import ContractValidator
from benchhand_core.middleware.descriptors import (
    DeclaredTool,
    ToolDescriptor,
    check_descriptors,
    defined_flags,
)
from pydantic import ValidationError

from .examples import contract_registry
from .normalise import LiftedTool
from .sources import REPO_ROOT, Contract

REGISTRY_FILE = "registry.json"
REGISTRY_CONTRACT = "tool/registry.schema.json"
FLAGS_FILE = REPO_ROOT / "packages" / "benchhand" / "src" / "benchhand" / "flags.yaml"


class ToolRegistryError(Exception):
    """A tool fails the descriptor checks, or the registry fails its contract."""


def write_tool_registry(
    tools: Sequence[LiftedTool], contracts: list[Contract], out_dir: Path, flags_file: Path = FLAGS_FILE
) -> None:
    """Check ``tools`` against the flags ``flags_file`` defines, and write ``registry.json`` into ``out_dir``."""
    by_path = {contract.rel_path: contract for contract in contracts}
    declared = [_declared(tool, by_path) for tool in tools]
    findings = check_descriptors(declared, defined_flags(flags_file))
    if findings:
        lines = [f"  {finding.code} {finding.path}: {finding.message}" for finding in findings]
        raise ToolRegistryError("the tool descriptors fail their checks:\n" + "\n".join(lines))
    entries = [_entry(tool, by_path) for tool in tools]
    registry = {"tools": sorted(entries, key=lambda entry: entry["descriptor"]["name"])}
    _check_registry(registry, contracts)
    out_dir.mkdir(parents=True, exist_ok=True)
    text = json.dumps(registry, indent=2, ensure_ascii=False) + "\n"
    (out_dir / REGISTRY_FILE).write_text(text, encoding="utf-8")


def _declared(tool: LiftedTool, by_path: dict[str, Contract]) -> DeclaredTool:
    contract = by_path[tool.rel_path]
    try:
        descriptor = ToolDescriptor.model_validate(tool.descriptor)
    except ValidationError as error:
        raise ToolRegistryError(
            f"{contract.source}: its x-tool is not a tool descriptor:\n{error}"
        ) from error
    payload = None if tool.payload_ref is None else _reference(tool.rel_path, tool.payload_ref, by_path)["id"]
    return DeclaredTool(descriptor, contract.source, _input_fields(tool, contract), payload)


def _input_fields(tool: LiftedTool, contract: Contract) -> list[str]:
    schema = contract.schema if tool.name is None else contract.schema["$defs"][tool.name]
    return list(schema.get("properties", {}))


def _entry(tool: LiftedTool, by_path: dict[str, Contract]) -> dict[str, Any]:
    name = tool.descriptor["name"]
    input_ref = "#" if tool.name is None else f"#/$defs/{tool.name}"
    if tool.payload_ref is None:  # the descriptor checks refuse it first
        raise ToolRegistryError(f"tool {name}: it names no payload contract")
    return {
        "descriptor": tool.descriptor,
        "input": _reference(tool.rel_path, input_ref, by_path),
        "payload": _reference(tool.rel_path, tool.payload_ref, by_path),
        "input_schema": f"{name}.input.schema.json",
        "output_schema": f"{name}.output.schema.json",
    }


def _reference(rel_path: str, ref: str, by_path: dict[str, Contract]) -> dict[str, Any]:
    """The published ``$id`` and ``x-version`` of the schema that ``ref``, relative to ``rel_path``, names."""
    file, _, fragment = ref.partition("#")
    target = by_path[
        posixpath.normpath(posixpath.join(posixpath.dirname(rel_path), file)) if file else rel_path
    ]
    schema_id = f"{target.schema_id}#{fragment}" if fragment else target.schema_id
    return {"id": schema_id, "version": target.schema.get("x-version")}


def _check_registry(registry: dict[str, Any], contracts: list[Contract]) -> None:
    schema_id = next(contract.schema_id for contract in contracts if contract.rel_path == REGISTRY_CONTRACT)
    validator = ContractValidator({"$ref": schema_id}, registry=contract_registry(contracts))
    errors = sorted(validator.iter_errors(registry), key=lambda error: list(error.absolute_path))
    if errors:
        lines = [f"  /{'/'.join(map(str, error.absolute_path))}: {error.message}" for error in errors]
        raise ToolRegistryError(f"{REGISTRY_FILE} fails {schema_id}:\n" + "\n".join(lines))
