# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from benchhand_contracts import violations
from benchhand_contracts.models.common.finding_schema import BenchhandFinding
from benchhand_contracts.models.tool.descriptor_schema import (
    Access,
    BenchhandToolDescriptorProvisional,
    ExecutionMode,
    StageGateClass,
    ToolAnnotations,
)

CONTRACTS = "https://benchhand.github.io/benchhand/contracts/"
FINDING_ID = f"{CONTRACTS}common/finding.schema.json"


def assert_findings_match_contract(found: Sequence[BenchhandFinding]) -> None:
    """Each of ``found``, serialized as the chain sends it, matches common/finding.schema.json."""
    assert found
    for finding in found:
        assert violations(FINDING_ID, finding.model_dump(mode="json", exclude_unset=True)) == []


def encoded(arguments: Any) -> bytes:
    """The raw argument bytes an edge hands ``Chain.call`` for ``arguments``."""
    return json.dumps(arguments).encode("utf-8")


def tool_descriptor(
    name: str, access: Access = Access.read, flag: str | None = None
) -> BenchhandToolDescriptorProvisional:
    """A descriptor that passes the descriptor checks for ``access``."""
    read = access is Access.read
    return BenchhandToolDescriptorProvisional(
        name=name,
        title=name,
        description=f"The tool {name}.",
        access=access,
        stage_gate_class=StageGateClass.none,
        execution_mode=ExecutionMode.sync,
        phase=2,
        flag=flag,
        annotations=ToolAnnotations(read_only=read, destructive=False, idempotent=True, open_world=False),
    )


def write_registry(folder: Path, *descriptors: BenchhandToolDescriptorProvisional) -> Path:
    """A generated-registry folder: ``registry.json`` with one entry per descriptor, and each entry's bundled
    input and output schemas beside it. The input schema has one property, ``value``."""
    folder.mkdir(parents=True, exist_ok=True)
    entries = []
    for descriptor in descriptors:
        name = descriptor.name
        entries.append(
            {
                "descriptor": descriptor.model_dump(mode="json", exclude_none=True),
                "input": {"id": f"{CONTRACTS}tool/example.schema.json#/$defs/Input", "version": "0.1.0"},
                "payload": {"id": f"{CONTRACTS}tool/example.schema.json#/$defs/Payload", "version": "0.1.0"},
                "input_schema": f"{name}.input.schema.json",
                "output_schema": f"{name}.output.schema.json",
            }
        )
        input_schema = {"$id": f"{CONTRACTS}tools/{name}.input.schema.json", "properties": {"value": {}}}
        output_schema = {"$id": f"{CONTRACTS}tools/{name}.output.schema.json", "properties": {"payload": {}}}
        (folder / f"{name}.input.schema.json").write_text(json.dumps(input_schema))
        (folder / f"{name}.output.schema.json").write_text(json.dumps(output_schema))
    (folder / "registry.json").write_text(json.dumps({"tools": entries}))
    return folder
