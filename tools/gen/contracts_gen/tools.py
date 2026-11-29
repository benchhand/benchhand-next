# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The tool registry, ``tools/registry.json``, from the tools the normaliser lifted (spec 011, research R3).

Each tool's descriptor must validate against the ``tool/descriptor`` schema of the same run, and then passes the
descriptor checks of ``benchhand_core.middleware.descriptors`` as an instance of the model generated in that run,
so a contract change takes effect in one run. Any finding fails generation. The registry then holds one entry
per tool, sorted by name, and must validate against the published ``tool/registry`` contract. An entry names the
paths of the tool's bundled input and output schemas, which the schema bundler writes beside the registry.
"""

from __future__ import annotations

import importlib
import importlib.util
import json
import posixpath
import sys
import uuid
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from types import ModuleType
from typing import Any

from benchhand_contracts.validation import ContractValidator
from benchhand_core.middleware.descriptors import (
    DeclaredTool,
    check_descriptors,
    defined_flags,
)
from pydantic import BaseModel, ValidationError
from referencing import Registry

from .examples import contract_registry
from .normalise import LiftedTool
from .sources import REPO_ROOT, Contract

REGISTRY_FILE = "registry.json"
REGISTRY_CONTRACT = "tool/registry.schema.json"
DESCRIPTOR_CONTRACT = "tool/descriptor.schema.json"
DESCRIPTOR_MODULE = "tool.descriptor_schema"
FLAGS_FILE = REPO_ROOT / "packages" / "benchhand" / "src" / "benchhand" / "flags.yaml"


class ToolRegistryError(Exception):
    """A tool fails the descriptor checks, or the registry fails its contract."""


def write_tool_registry(
    tools: Sequence[LiftedTool],
    contracts: list[Contract],
    models_dir: Path,
    out_dir: Path,
    flags_file: Path = FLAGS_FILE,
) -> None:
    """Check ``tools`` against the contracts and models generated with them (``models_dir``) and the flags
    ``flags_file`` defines, and write ``registry.json`` into ``out_dir``."""
    by_path = {contract.rel_path: contract for contract in contracts}
    schemas = contract_registry(contracts)
    for tool in tools:
        _check_contract(tool.descriptor, by_path[DESCRIPTOR_CONTRACT], schemas, by_path[tool.rel_path].source)
    with _generated_descriptor_model(models_dir, by_path[DESCRIPTOR_CONTRACT]) as model:
        declared = [_declared(tool, model, by_path) for tool in tools]
        findings = check_descriptors(declared, defined_flags(flags_file))
    if findings:
        lines = [f"  {finding.code} {finding.path}: {finding.message}" for finding in findings]
        raise ToolRegistryError("the tool descriptors fail their checks:\n" + "\n".join(lines))
    entries = [_entry(tool, by_path) for tool in tools]
    registry = {"tools": sorted(entries, key=lambda entry: entry["descriptor"]["name"])}
    _check_contract(registry, by_path[REGISTRY_CONTRACT], schemas, REGISTRY_FILE)
    out_dir.mkdir(parents=True, exist_ok=True)
    text = json.dumps(registry, indent=2, ensure_ascii=False) + "\n"
    (out_dir / REGISTRY_FILE).write_text(text, encoding="utf-8")


@contextmanager
def _generated_descriptor_model(models_dir: Path, contract: Contract) -> Iterator[type[Any]]:
    """The root model of ``contract`` in the models package at ``models_dir``, imported under a name of its own,
    so the committed ``benchhand_contracts.models`` stays as it is."""
    package = f"_contracts_gen_models_{uuid.uuid4().hex}"
    spec = importlib.util.spec_from_file_location(
        package, models_dir / "__init__.py", submodule_search_locations=[str(models_dir)]
    )
    if spec is None or spec.loader is None:
        raise ToolRegistryError(f"{models_dir} is not a generated models package")
    writes_bytecode = sys.dont_write_bytecode
    sys.dont_write_bytecode = True  # no __pycache__ among the generated files
    try:
        sys.modules[package] = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(sys.modules[package])
        module = importlib.import_module(f"{package}.{DESCRIPTOR_MODULE}")
        yield _root_model(module, contract)
    finally:
        sys.dont_write_bytecode = writes_bytecode
        for name in [name for name in sys.modules if name == package or name.startswith(f"{package}.")]:
            del sys.modules[name]


def _root_model(module: ModuleType, contract: Contract) -> type[Any]:
    """The one model ``module`` defines for the root of ``contract``, not for one of its ``$defs``. Its name comes
    from the schema's title, which the run may have changed."""
    defs = set(contract.schema.get("$defs", {}))
    roots = [
        value
        for name, value in vars(module).items()
        if isinstance(value, type)
        and issubclass(value, BaseModel)
        and value.__module__ == module.__name__
        and name not in defs
    ]
    if len(roots) != 1:
        names = ", ".join(sorted(root.__name__ for root in roots)) or "none"
        raise ToolRegistryError(f"{contract.source}: expected one root model in its models, found {names}")
    return roots[0]


def _declared(tool: LiftedTool, model: type[Any], by_path: dict[str, Contract]) -> DeclaredTool:
    contract = by_path[tool.rel_path]
    try:
        descriptor = model.model_validate(tool.descriptor)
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


def _check_contract(instance: Any, contract: Contract, schemas: Registry, what: str) -> None:
    validator = ContractValidator({"$ref": contract.schema_id}, registry=schemas)
    errors = sorted(validator.iter_errors(instance), key=lambda error: list(error.absolute_path))
    if errors:
        lines = [f"  /{'/'.join(map(str, error.absolute_path))}: {error.message}" for error in errors]
        raise ToolRegistryError(f"{what} fails {contract.schema_id}:\n" + "\n".join(lines))
