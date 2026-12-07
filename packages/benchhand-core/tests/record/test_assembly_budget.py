# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The assembly size budget (spec 006 FR-055; research R20, R21), the nesting depth only: `assembly.too_large`
comes from the parsed record before the inventory is built, and no reader gives a partial result after it. The
counts of occurrences, subassemblies, steps and retained-by ids have no limit (ADR-0026)."""

from __future__ import annotations

import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml
from benchhand_core.config.limits import DEPTH_CEILING
from benchhand_core.record.evidence.reader import read_built_version
from benchhand_core.record.rules import assembly as assembly_rules
from benchhand_core.record.rules import assembly_steps
from benchhand_core.record.rules.assembly import TOO_LARGE, AssemblyTooLargeError, SizeLimits, too_large
from benchhand_core.record.store import load_record
from benchhand_core.record.validate import validate

ASSEMBLY = "design/assembly.yaml"
PN = "LMP-0001"


def subassembly(ident: str, parts: int = 1, parent: str | None = None) -> dict[str, Any]:
    entry: dict[str, Any] = {"id": ident, "title": ident, "parts": [PN] * parts}
    if parent is not None:
        entry["parent"] = parent
    return entry


def chain(depth: int) -> list[dict[str, Any]]:
    """`depth` subassemblies, each nested in the one before: the last is `depth` levels deep."""
    return [subassembly(f"s{index}", parent=f"s{index - 1}" if index else None) for index in range(depth)]


def with_depth(depth: int) -> dict[str, Any]:
    return {"subassemblies": chain(depth), "joints": []}


def test_depth_holds_at_its_limit_and_is_refused_one_past_it() -> None:
    assert SizeLimits().max_depth == 32
    assert too_large(with_depth(32)) is None
    refusal = too_large(with_depth(33))
    assert refusal is not None
    assert (refusal.code, refusal.path, refusal.severity.value) == (TOO_LARGE, ASSEMBLY, "error")
    assert refusal.message == (
        "design/assembly.yaml nests subassemblies 33 levels deep, past the limit of 32 (assembly.max_depth)"
    )


def test_the_counts_of_an_assembly_have_no_limit() -> None:
    many = {
        "occurrences": [{"id": f"o{index}", "PN": PN} for index in range(6_000)],
        "subassemblies": [subassembly(f"s{index}", parts=0) for index in range(1_500)],
        "operations": [{"id": f"step{index}", "kind": "inspect"} for index in range(2_500)],
        "joints": [],
    }
    assert too_large(many) is None


def test_a_lower_limit_moves_the_bound_and_the_ceiling_caps_it() -> None:
    assert too_large(with_depth(10), SizeLimits(max_depth=10)) is None
    refusal = too_large(with_depth(11), SizeLimits(max_depth=10))
    assert refusal is not None and "11 levels deep, past the limit of 10" in refusal.message
    assert SizeLimits.ceiling("max_depth") == DEPTH_CEILING
    assert SizeLimits(max_depth=DEPTH_CEILING).max_depth == DEPTH_CEILING
    for value in (DEPTH_CEILING + 1, 0):
        with pytest.raises(ValueError, match=f"assembly.max_depth must be from 1 to {DEPTH_CEILING}"):
            SizeLimits(max_depth=value)


def test_a_deep_chain_is_refused_without_exhausting_the_stack() -> None:
    record = with_depth(1_000)
    before = sys.getrecursionlimit()
    sys.setrecursionlimit(200)
    try:
        refusal = too_large(record)
    finally:
        sys.setrecursionlimit(before)
    assert refusal is not None
    assert refusal.message.endswith("1,000 levels deep, past the limit of 32 (assembly.max_depth)")


def test_the_depth_is_the_longest_chain_not_the_subassembly_count() -> None:
    # s0 <- s1 <- s2 <- deep0 .. deep5 is 9 levels; three roots and a 2-level branch beside it are shallower.
    nested = [*chain(3), *(subassembly(f"root{index}") for index in range(3))]
    nested.append(subassembly("branch", parent="s0"))
    nested += [
        subassembly(f"deep{index}", parent=f"deep{index - 1}" if index else "s2") for index in range(6)
    ]
    record = {"subassemblies": nested, "joints": []}
    refusal = too_large(record, SizeLimits(max_depth=8))
    assert refusal is not None and "9 levels deep, past the limit of 8" in refusal.message
    assert too_large(record, SizeLimits(max_depth=9)) is None


def test_a_cycle_ends_the_depth_walk_and_counts_each_member_once() -> None:
    cycle = chain(5)
    cycle[0]["parent"] = "s4"
    assert too_large({"subassemblies": cycle, "joints": []}) is None
    tail = [subassembly(f"t{index}", parent=f"t{index - 1}" if index else "s4") for index in range(3)]
    record = {"subassemblies": [*cycle, *tail], "joints": []}
    assert too_large(record, SizeLimits(max_depth=8)) is None
    refusal = too_large(record, SizeLimits(max_depth=7))
    assert refusal is not None and "8 levels deep, past the limit of 7" in refusal.message


def test_a_repeated_id_never_shortens_a_chain() -> None:
    """A parentless second definition of the middle of a 33-level chain keeps the first one's link."""
    record = {"subassemblies": [*chain(33), subassembly("s16")], "joints": []}
    refusal = too_large(record)
    assert refusal is not None and "33 levels deep, past the limit of 32" in refusal.message


MALFORMED = {
    "parent a list": {"id": "a", "title": "a", "parent": []},
    "parent a mapping": {"id": "a", "title": "a", "parent": {"id": "b"}},
    "id a list": {"id": ["a"], "title": "a", "parent": "b"},
}


@pytest.mark.parametrize("entry", MALFORMED.values(), ids=MALFORMED.keys())
def test_a_malformed_link_in_a_raw_record_is_left_to_the_schema(entry: dict[str, Any]) -> None:
    raw = {"subassemblies": [entry, subassembly("b")], "joints": [], "operations": []}
    assert too_large(raw) is None
    assert assembly_steps.normalize(raw).items == ()


def nest_a_deep_chain(lamp_arm: Path) -> None:
    """33 subassemblies nested under the second one: past the depth limit."""
    file = lamp_arm / "design" / "assembly.yaml"
    record = yaml.safe_load(file.read_text(encoding="utf-8"))
    above = record["subassemblies"][1]["id"]
    for index in range(33):
        record["subassemblies"].append(subassembly(f"nested{index}", parent=above))
        above = f"nested{index}"
    file.write_text(yaml.safe_dump(record, sort_keys=False, allow_unicode=True), encoding="utf-8")


def test_validate_past_the_depth_gives_one_too_large_and_builds_no_inventory(
    lamp_arm: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    built: list[object] = []
    real: Callable[..., Any] = assembly_rules._build_inventory
    monkeypatch.setattr(assembly_rules, "_build_inventory", lambda *args: built.append(args) or real(*args))
    nest_a_deep_chain(lamp_arm)
    [refusal] = [item for item in validate(lamp_arm) if item.code.startswith(("assembly.", "existing."))]
    assert refusal.code == TOO_LARGE and "(assembly.max_depth)" in refusal.message
    assert not built


def test_the_built_version_reader_refuses_a_current_record_past_the_depth(lamp_arm: Path) -> None:
    nest_a_deep_chain(lamp_arm)
    with pytest.raises(AssemblyTooLargeError) as raised:
        read_built_version(lamp_arm, load_record(lamp_arm), "v1", shipped_guidelines=None)
    assert [item.code for item in raised.value.findings()] == [TOO_LARGE]
