# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""record/assembly.schema.json's roles, context groups and subassembly nesting (spec 006 B1; FR-001, FR-011 to
FR-013, FR-042). The schema checks each field's shape. Validate checks what needs the whole record: an unknown
parent, a cycle, a second final assembly and a context group outside the context role."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from importlib.resources import files
from pathlib import Path
from typing import Any

import pytest
from benchhand_contracts import violations

ASSEMBLY_ID = "https://benchhand.github.io/benchhand/contracts/record/assembly.schema.json"
UI_SHARED = Path(__file__).resolve().parents[1] / "ui/shared"
ASSEMBLY_VALIDATOR = UI_SHARED / "contracts/record/assembly.validate.js"
ROLES = ["product", "context", "tooling", "kit"]
CONTEXT_GROUPS = ["mounting", "existing", "neighbours", "reference"]


def _assembly(*, occurrence: dict[str, object] | None = None, **subassembly: object) -> dict[str, Any]:
    """An assembly of one base subassembly and a nested arm subassembly with `subassembly`'s fields, which
    holds one occurrence with `occurrence`'s fields."""
    return {
        "occurrences": [{"id": "ring-base", "PN": "LMP-0011"} | (occurrence or {})],
        "subassemblies": [
            {"id": "base_sub", "title": "Base", "parts": ["LMP-0001"]},
            {"id": "arm_sub", "title": "Arm", "occurrences": ["@ring-base"]} | subassembly,
        ],
        "joints": [],
    }


def _pointers(document: dict[str, Any]) -> list[str]:
    return [violation.pointer for violation in violations(ASSEMBLY_ID, document)]


def test_an_assembly_without_the_new_fields_validates() -> None:
    assert _pointers(_assembly()) == []


@pytest.mark.parametrize("role", ROLES)
def test_an_occurrence_and_a_subassembly_take_each_role(role: str) -> None:
    assert _pointers(_assembly(occurrence={"role": role}, role=role)) == []


@pytest.mark.parametrize("group", CONTEXT_GROUPS)
def test_an_occurrence_and_a_subassembly_take_each_context_group(group: str) -> None:
    document = _assembly(
        occurrence={"role": "context", "context_group": group}, role="context", context_group=group
    )
    assert _pointers(document) == []


@pytest.mark.parametrize(
    ("document", "pointer"),
    [
        pytest.param(_assembly(occurrence={"role": "fixture"}), "/occurrences/0/role", id="occurrence-role"),
        pytest.param(_assembly(role="Product"), "/subassemblies/1/role", id="subassembly-role"),
        pytest.param(
            _assembly(occurrence={"context_group": "mount"}),
            "/occurrences/0/context_group",
            id="occurrence-context-group",
        ),
        pytest.param(
            _assembly(context_group="[Existing]"),
            "/subassemblies/1/context_group",
            id="subassembly-context-group",
        ),
    ],
)
def test_an_unknown_role_or_context_group_is_refused(document: dict[str, Any], pointer: str) -> None:
    assert _pointers(document) == [pointer]


def test_a_subassembly_nests_in_a_parent_with_its_own_placement() -> None:
    document = _assembly(
        parent="base_sub",
        placement={"translation_mm": [0, 0, 40], "rotation": {"axis": [0, 0, 1], "angle_deg": 90}},
    )
    assert _pointers(document) == []


@pytest.mark.parametrize(
    ("subassembly", "pointer"),
    [
        pytest.param({"parent": "Base sub"}, "/subassemblies/1/parent", id="parent-not-a-subassembly-id"),
        pytest.param({"parent": ""}, "/subassemblies/1/parent", id="empty-parent"),
        pytest.param(
            {"placement": {"translation_mm": "0 0 40"}},
            "/subassemblies/1/placement/translation_mm",
            id="placement-not-a-vector",
        ),
        pytest.param(
            {"placement": {"offset": [0, 0, 40]}}, "/subassemblies/1/placement", id="placement-unknown-key"
        ),
        pytest.param({"final_assembly": False}, "/subassemblies/1/final_assembly", id="final-assembly-false"),
        pytest.param(
            {"final_assembly": "yes"}, "/subassemblies/1/final_assembly", id="final-assembly-not-boolean"
        ),
    ],
)
def test_a_malformed_nesting_placement_or_final_assembly_marker_is_refused(
    subassembly: dict[str, Any], pointer: str
) -> None:
    assert _pointers(_assembly(**subassembly)) == [pointer]


def test_a_subassembly_is_marked_as_the_final_assembly() -> None:
    assert _pointers(_assembly(final_assembly=True)) == []


def _published_examples(contract: str) -> list[dict[str, Any]]:
    fixture = json.loads(
        files("benchhand_contracts").joinpath(f"examples/record/{contract}.examples.json").read_text()
    )
    [root] = [case for case in fixture["cases"] if "#" not in case["schema_id"]]
    return root["valid"]


def test_the_published_examples_show_an_existing_part_and_the_assembly_structure() -> None:
    parts = _published_examples("part")
    assemblies = _published_examples("assembly")
    subassemblies = [item for document in assemblies for item in document["subassemblies"]]
    occurrences = [item for document in assemblies for item in document.get("occurrences", [])]
    assert [part["PN"] for part in parts if part["make_buy"] == "existing"] == ["LMP-0012"]
    assert [item["id"] for item in subassemblies if {"role", "parent", "placement"} <= item.keys()] == [
        "arm_sub"
    ]
    assert [item["id"] for item in subassemblies if item.get("final_assembly")] == ["final"]
    assert [item["id"] for item in occurrences if item.get("role") == "kit"] == ["ring-spare"]
    part_id = "https://benchhand.github.io/benchhand/contracts/record/part.schema.json"
    assert [violations(part_id, part) for part in parts] == [[] for _ in parts]
    assert [violations(ASSEMBLY_ID, document) for document in assemblies] == [[] for _ in assemblies]


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_the_ajv_assembly_validator_agrees_on_the_new_fields() -> None:
    instances = [
        _assembly(
            occurrence={"role": "kit"},
            role="product",
            parent="base_sub",
            placement={"translation_mm": [0, 0, 40]},
        ),
        _assembly(final_assembly=True, context_group="reference"),
        _assembly(occurrence={"role": "fixture"}),
        _assembly(context_group="mount"),
        _assembly(parent="Base sub"),
        _assembly(final_assembly=False),
    ]
    script = (
        f"const {{ validate }} = await import({json.dumps(ASSEMBLY_VALIDATOR.as_uri())});\n"
        f"console.log(JSON.stringify({json.dumps(instances)}.map((instance) => validate(instance))));\n"
    )
    run = subprocess.run(
        ["node", "--input-type=module", "-e", script], capture_output=True, text=True, check=True
    )
    assert json.loads(run.stdout) == [True, True, False, False, False, False]


@pytest.mark.skipif(not (UI_SHARED / "node_modules/.bin/tsc").exists(), reason="needs `pnpm install` in ui/")
@pytest.mark.parametrize("contract", ["part", "assembly"])
def test_the_generated_typescript_type_takes_each_published_example(contract: str, tmp_path: Path) -> None:
    """Each published root example, the existing part's included, assigns to the contract's generated root type."""
    types = UI_SHARED / f"contracts/record/{contract}.ts"
    [root] = re.findall(r"^export (?:type|interface) (Benchhand\w+)", types.read_text(), re.M)[:1]
    examples = json.dumps(_published_examples(contract), indent=2)
    (tmp_path / "check.ts").write_text(
        f"import type {{ {root} }} from {json.dumps(types.with_suffix('.js').as_posix())};\n"
        f"export const examples: {root}[] = {examples};\n"
    )
    tsconfig = {
        "compilerOptions": {"module": "NodeNext", "strict": True, "noEmit": True},
        "files": ["check.ts"],
    }
    (tmp_path / "tsconfig.json").write_text(json.dumps(tsconfig))
    run = subprocess.run(
        [str(UI_SHARED / "node_modules/.bin/tsc"), "-p", str(tmp_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert run.returncode == 0, run.stdout + run.stderr
