# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The registry's startup integrity checks (spec 011, FR-070; research R19; CWE-345): an invalid ``registry.json``,
a bundled schema that is missing, unreadable, outside the registry's folder or holds a non-local ``$ref``, and a
bundle whose ``$id`` or header differs from its entry each refuse the load with a finding that names the tool and
the check, and never a host path."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest
from benchhand_contracts.models.tool.descriptor_schema import Access
from benchhand_core.middleware import CallState, Envelope, RegistryRefused, ToolRegistry
from benchhand_core.middleware.registry import (
    REGISTRY_INVALID,
    SCHEMA_CONTRACT_MISMATCH,
    SCHEMA_ID_MISMATCH,
    SCHEMA_MISSING,
    SCHEMA_OUTSIDE_PACKAGE,
    SCHEMA_REF_NOT_LOCAL,
    SCHEMA_UNREADABLE,
    SCHEMA_VERSION_MISMATCH,
)
from benchhand_core.record.finding import Finding

from .conftest import tool_descriptor, write_registry

READ = "policy.get"
WRITE = "record.write"
INPUT = f"{READ}.input.schema.json"
OUTPUT = f"{READ}.output.schema.json"


def body(call: CallState) -> Envelope:
    raise AssertionError("no body runs at load")


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    return write_registry(tmp_path / "tools", tool_descriptor(READ), tool_descriptor(WRITE, Access.write))


def refusals(folder: Path) -> list[Finding]:
    with pytest.raises(RegistryRefused) as refused:
        ToolRegistry.load(
            dict.fromkeys([READ, WRITE], body), defined_flags=set(), enabled_flags=set(), folder=folder
        )
    for finding in refused.value.findings:
        assert str(folder.parent) not in f"{finding.path} {finding.message}"
    return refused.value.findings


def found(folder: Path) -> list[tuple[str, str | None, str | None]]:
    return [(finding.code, finding.subject, finding.path) for finding in refusals(folder)]


def edit(path: Path, change: dict[str, Any]) -> None:
    path.write_text(json.dumps(json.loads(path.read_text()) | change))


def test_the_written_registry_loads(folder: Path) -> None:
    registry = ToolRegistry.load(
        dict.fromkeys([READ, WRITE], body), defined_flags=set(), enabled_flags=set(), folder=folder
    )

    assert registry.schemas(READ).input_schema["$id"].endswith(f"tools/{INPUT}")


@pytest.mark.parametrize(
    "content",
    [
        pytest.param(b"{not json", id="not-json"),
        pytest.param(b'{"tools": [{"descriptor": {}}]}', id="entry-fails-the-model"),
        pytest.param(b'{"tools": [], "extra": 1}', id="unknown-member"),
    ],
)
def test_a_registry_that_is_not_json_or_fails_its_contract_is_refused(folder: Path, content: bytes) -> None:
    (folder / "registry.json").write_bytes(content)

    assert found(folder) == [(REGISTRY_INVALID, "registry.json", "registry.json")]


def test_a_schema_path_the_model_admits_but_the_published_contract_refuses_is_refused(folder: Path) -> None:
    """The generated model keeps the path pattern but drops its ``not``, so only the published JSON refuses ``..``."""
    registry = json.loads((folder / "registry.json").read_text())
    registry["tools"][0]["input_schema"] = f"../tools/{INPUT}"
    (folder / "registry.json").write_text(json.dumps(registry))

    assert found(folder) == [(REGISTRY_INVALID, "registry.json", "registry.json")]


def test_a_missing_registry_is_refused_with_the_errno_name(folder: Path) -> None:
    (folder / "registry.json").unlink()

    (finding,) = refusals(folder)

    assert (finding.code, finding.subject) == (REGISTRY_INVALID, "registry.json")
    assert "ENOENT" in finding.message


def test_a_missing_bundled_schema_is_refused(folder: Path) -> None:
    (folder / OUTPUT).unlink()

    assert found(folder) == [(SCHEMA_MISSING, READ, OUTPUT)]


def test_a_bundled_schema_linked_from_outside_the_folder_is_refused(folder: Path, tmp_path: Path) -> None:
    outside = tmp_path / "outside.json"
    outside.write_bytes((folder / INPUT).read_bytes())
    (folder / INPUT).unlink()
    (folder / INPUT).symlink_to(outside)

    assert found(folder) == [(SCHEMA_OUTSIDE_PACKAGE, READ, INPUT)]


def test_a_link_inside_the_folder_is_allowed(folder: Path) -> None:
    (folder / "copy.json").write_bytes((folder / INPUT).read_bytes())
    (folder / INPUT).unlink()
    (folder / INPUT).symlink_to(folder / "copy.json")

    ToolRegistry.load(
        dict.fromkeys([READ, WRITE], body), defined_flags=set(), enabled_flags=set(), folder=folder
    )


@pytest.mark.parametrize("content", [b"{not json", b"[]"], ids=["not-json", "not-an-object"])
def test_a_bundled_schema_that_is_not_a_json_object_is_refused(folder: Path, content: bytes) -> None:
    (folder / INPUT).write_bytes(content)

    assert found(folder) == [(SCHEMA_UNREADABLE, READ, INPUT)]


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads any file")
def test_an_unreadable_bundled_schema_is_refused_with_the_errno_name(folder: Path) -> None:
    (folder / INPUT).chmod(0)

    (finding,) = refusals(folder)

    assert (finding.code, finding.subject, finding.path) == (SCHEMA_UNREADABLE, READ, INPUT)
    assert "EACCES" in finding.message


@pytest.mark.parametrize(
    "properties",
    [
        pytest.param({"value": {"$ref": "https://example.com/other.schema.json"}}, id="remote-ref"),
        pytest.param({"value": {"$ref": "other.schema.json#/$defs/X"}}, id="relative-ref"),
        pytest.param(
            {"value": {"items": [{"$dynamicRef": "https://example.com/x"}]}}, id="dynamic-ref-in-a-list"
        ),
        pytest.param({"value": {"$id": "https://example.com/nested", "$ref": "#/$defs/X"}}, id="nested-id"),
    ],
)
def test_a_bundled_schema_with_a_non_local_reference_is_refused(
    folder: Path, properties: dict[str, Any]
) -> None:
    edit(folder / INPUT, {"properties": properties})

    assert found(folder) == [(SCHEMA_REF_NOT_LOCAL, READ, INPUT)]


def test_a_ref_key_inside_data_or_an_annotation_is_not_a_reference(folder: Path) -> None:
    data = {"$ref": "https://example.com/data"}
    value = {"const": data, "examples": [data], "default": data, "x-note": data, "$ref": "#/$defs/Local"}
    edit(folder / INPUT, {"properties": {"value": value}, "$defs": {"Local": {}}})

    ToolRegistry.load(
        dict.fromkeys([READ, WRITE], body), defined_flags=set(), enabled_flags=set(), folder=folder
    )


def test_a_bundled_schema_whose_id_differs_from_its_entry_is_refused(folder: Path) -> None:
    edit(
        folder / OUTPUT,
        {"$id": "https://benchhand.github.io/benchhand/contracts/tools/record.write.output.schema.json"},
    )

    assert found(folder) == [(SCHEMA_ID_MISMATCH, READ, OUTPUT)]


@pytest.mark.parametrize("file", [INPUT, OUTPUT])
def test_a_bundled_schema_whose_version_differs_from_its_entry_is_refused(folder: Path, file: str) -> None:
    edit(folder / file, {"x-version": "0.2.0"})

    assert found(folder) == [(SCHEMA_VERSION_MISMATCH, READ, file)]


@pytest.mark.parametrize(
    ("file", "key"), [(INPUT, "x-contract"), (OUTPUT, "x-contract"), (OUTPUT, "x-payload")]
)
def test_a_bundled_schema_whose_contract_differs_from_its_entry_is_refused(
    folder: Path, file: str, key: str
) -> None:
    header = json.loads((folder / file).read_text())[key]
    edit(folder / file, {key: header | {"version": "9.9.9"}})

    (finding,) = refusals(folder)

    assert (finding.code, finding.subject, finding.path) == (SCHEMA_CONTRACT_MISMATCH, READ, file)
    assert key in finding.message


def test_a_bundled_schema_with_no_header_is_refused_on_each_check(folder: Path) -> None:
    edit(folder / INPUT, {"x-version": None, "x-contract": None})

    assert found(folder) == [(SCHEMA_VERSION_MISMATCH, READ, INPUT), (SCHEMA_CONTRACT_MISMATCH, READ, INPUT)]


def test_every_failing_tool_is_named(folder: Path) -> None:
    (folder / INPUT).unlink()
    (folder / f"{WRITE}.output.schema.json").unlink()

    assert found(folder) == [
        (SCHEMA_MISSING, READ, INPUT),
        (SCHEMA_MISSING, WRITE, f"{WRITE}.output.schema.json"),
    ]
