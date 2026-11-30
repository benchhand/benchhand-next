# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The common/quantity contract: the one quantity type and its unit table (spec 005, plan Contracts 1;
FR-049 to FR-051, FR-059, FR-061; SC-010, SC-014)."""

from __future__ import annotations

import json
import shutil
import subprocess
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from benchhand_contracts import violations

REPO_ROOT = Path(__file__).resolve().parents[1]
UI_SHARED = REPO_ROOT / "ui/shared"
PACKAGE = REPO_ROOT / "packages/benchhand-contracts/src/benchhand_contracts"
SCHEMAS = PACKAGE / "schemas"
EXAMPLES = PACKAGE / "examples"
QUANTITY = json.loads((SCHEMAS / "common/quantity.schema.json").read_text())
X_UNITS: dict[str, Any] = QUANTITY["$defs"]["units"]["x-units"]
RECORD_COMMON_ID = "https://benchhand.github.io/benchhand/contracts/record/common.schema.json"
QUANTITY_SHAPE = {"value", "lower", "upper", "units"}


def test_the_units_values_are_the_x_units_keys() -> None:
    assert sorted(QUANTITY["$defs"]["units"]["enum"]) == sorted(X_UNITS["units"])
    assert len(X_UNITS["units"]) == 40


def test_every_unit_has_a_listed_dimension_and_a_positive_factor() -> None:
    dimensions = set(QUANTITY["$defs"]["dimension"]["enum"])
    for unit, entry in X_UNITS["units"].items():
        assert entry["dimension"] in dimensions, unit
        assert entry["factor"] > 0, unit
        assert set(entry) <= {"dimension", "factor", "offset"}, unit
    assert [unit for unit, entry in X_UNITS["units"].items() if "offset" in entry] == ["deg_C"]


def test_every_dimension_has_exactly_one_canonical_unit_of_factor_one() -> None:
    dimensions = QUANTITY["$defs"]["dimension"]["enum"]
    assert len(dimensions) == 22
    assert sorted(X_UNITS["canonical"]) == sorted(dimensions)
    for dimension, unit in X_UNITS["canonical"].items():
        entry = X_UNITS["units"][unit]
        assert entry == {"dimension": dimension, "factor": 1}, dimension


ALIAS_CASES: list[tuple[str, Any, bool]] = [
    ("quantity", {"value": 3, "units": "mm"}, True),
    ("quantity", {"lower": 20, "upper": 60, "units": "deg_C"}, True),
    ("quantity", {"value": 3, "units": "furlong"}, False),
    ("quantity", {"value": 3, "lower": 1, "upper": 4, "units": "mm"}, False),
    ("units", "N_m", True),
    ("units", "Nm", False),
]
"""record/common's two aliases, with an instance and whether it is valid; both validators must agree."""


@pytest.mark.parametrize(("name", "instance", "valid"), ALIAS_CASES)
def test_record_common_aliases_validate_as_common_quantity(name: str, instance: Any, valid: bool) -> None:
    assert (violations(f"{RECORD_COMMON_ID}#/$defs/{name}", instance) == []) is valid


AJV_RUNNER = """
const [modulePath, casesJson] = process.argv.slice(1);
const validators = await import(modulePath);
const verdicts = JSON.parse(casesJson).map(([name, instance]) => validators["validate" + name](instance));
console.log(JSON.stringify(verdicts));
"""


@pytest.mark.skipif(
    shutil.which("node") is None or not (UI_SHARED / "node_modules/ajv").is_dir(),
    reason="needs node and `pnpm install` in ui/",
)
def test_record_common_aliases_give_the_same_verdicts_in_ajv() -> None:
    """The generated record/common Ajv validators for the aliases agree with the Python validator."""
    module = UI_SHARED / "contracts/record/common.validate.js"
    cases = [[name, instance] for name, instance, _ in ALIAS_CASES]
    output = subprocess.run(
        ["node", "--input-type=module", "-e", AJV_RUNNER, module.as_uri(), json.dumps(cases)],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert json.loads(output) == [valid for _, _, valid in ALIAS_CASES]


@pytest.mark.parametrize(
    "fixture",
    sorted((EXAMPLES / "record").glob("*.examples.json")),
    ids=lambda path: path.name,
)
def test_record_conformance_fixtures_still_hold(fixture: Path) -> None:
    """The record examples and their mutations keep their verdict through the record service's validator."""
    for case in json.loads(fixture.read_text())["cases"]:
        for instance in case["valid"]:
            assert violations(case["schema_id"], instance) == [], case["schema_id"]
        for invalid in case["invalid"]:
            assert violations(case["schema_id"], invalid["instance"]), (
                case["schema_id"],
                invalid["mutation"],
            )


def _quantity_copies(node: Any, pointer: str) -> Iterator[str]:
    """Pointers of each schema below ``node`` that restates the unit list or the quantity object."""
    if isinstance(node, list):
        for index, item in enumerate(node):
            yield from _quantity_copies(item, f"{pointer}/{index}")
        return
    if not isinstance(node, dict):
        return
    if isinstance(node.get("enum"), list) and set(node["enum"]) == set(X_UNITS["units"]):
        yield pointer
    if QUANTITY_SHAPE <= set(node.get("properties", {})):
        yield pointer
    for key, value in node.items():
        yield from _quantity_copies(value, f"{pointer}/{key}")


def test_quantity_and_units_are_defined_only_in_common_quantity() -> None:
    """SC-014: no published schema outside common/quantity defines either, apart from record/common's
    two bare-$ref aliases."""
    found = []
    for path in sorted(SCHEMAS.rglob("*.schema.json")):
        rel_path = path.relative_to(SCHEMAS).as_posix()
        if rel_path == "common/quantity.schema.json":
            continue
        schema = json.loads(path.read_text())
        definitions = schema.get("$defs", {})
        found += [f"{rel_path}{pointer}" for pointer in _quantity_copies(schema, "")]
        found += [f"{rel_path}#/$defs/{name}" for name in ("quantity", "units") if name in definitions]
    assert found == [
        "record/common.schema.json#/$defs/quantity",
        "record/common.schema.json#/$defs/units",
    ]
    definitions = json.loads((SCHEMAS / "record/common.schema.json").read_text())["$defs"]
    assert definitions["quantity"] == {"$ref": "../common/quantity.schema.json#/$defs/quantity"}
    assert definitions["units"] == {"$ref": "../common/quantity.schema.json#/$defs/units"}
