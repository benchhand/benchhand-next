# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The occurrence resolver (spec 006 FR-002, FR-010, FR-037, FR-042, FR-051, FR-052's resolver half): each
occurrence's role, context group, sourcing, purchased-part class, filter category, stowed flag and identity.
Quickstart scenario 2's resolution cases, research R4's nesting and R5's category table."""

from __future__ import annotations

from typing import Any

import pytest
from benchhand_contracts.models.record.assembly_schema import ContextGroup, Role
from benchhand_contracts.models.record.part_schema import MakeBuy, PurchasedClass
from benchhand_core.record.model import Assembly, Part
from benchhand_core.record.rules.assembly import AssemblyTooLargeError, inventory
from benchhand_core.record.rules.roles import FilterCategory, ResolvedOccurrence, resolve_occurrences

MADE, BOUGHT, EXISTING, TOOL = "LMP-0001", "LMP-0002", "LMP-0003", "LMP-0004"
FILLER = "LMP-0009"  # placed in a subassembly that holds nothing else; it has no part record
DIMENSIONS = {
    "status": "known",
    "value": {"lower": 18, "upper": 40, "units": "mm"},
    "basis": "user_declared",
    "sources": [
        {"kind": "user", "reference": "Desk thickness the lamp clamps onto", "origin": "product owner"}
    ],
}


def part(pn: str, make_buy: str, **fields: object) -> Part:
    """A part record with only the required fields."""
    document = {
        "PN": pn,
        "rev": "A",
        "title": "Synthetic part",
        "material": "PETG",
        "process": "other",
        "finish": "As printed",
        "mass_target": None,
        "make_buy": make_buy,
    }
    if make_buy == "existing":
        document["existing"] = {"dimensions": DIMENSIONS}
    return Part.model_validate(document | fields)


PARTS = {
    MADE: part(MADE, "make"),
    BOUGHT: part(BOUGHT, "buy"),
    EXISTING: part(EXISTING, "existing"),
    TOOL: part(TOOL, "make"),
}


def occurrence(ident: str, pn: str, **fields: object) -> dict[str, Any]:
    return {"id": ident, "PN": pn, **fields}


def subassembly(ident: str, *refs: str, **fields: object) -> dict[str, Any]:
    """A subassembly of the occurrences `refs` names, or of one implicit FILLER when it names none."""
    members = {"occurrences": [f"@{ref}" for ref in refs]} if refs else {"parts": [FILLER]}
    return {"id": ident, "title": ident, **members, **fields}


def joint(ident: str, parent: str, child: str) -> dict[str, Any]:
    return {
        "id": ident,
        "type": "fixed",
        "parent": parent,
        "child": child,
        "axis": [0, 0, 1],
        "origin": [0, 0, 0],
        "min": 0,
        "max": 0,
        "nominal": 0,
    }


def resolve(record: dict[str, Any], parts: dict[str, Part] = PARTS) -> dict[str, ResolvedOccurrence]:
    assembly = Assembly.model_validate({"joints": [], **record})
    placed, _ = inventory(assembly, parts)
    return resolve_occurrences(assembly, parts, placed)


def one(pn: str, **fields: object) -> ResolvedOccurrence:
    """The resolution of a lone occurrence `a` of `pn` in subassembly `base`."""
    record = {"occurrences": [occurrence("a", pn, **fields)], "subassemblies": [subassembly("base", "a")]}
    return resolve(record)["a"]


# --------------------------------------------------------------------------- role (FR-002, research R4)


def test_a_made_part_with_no_role_is_product_and_an_existing_part_is_context() -> None:
    assert (one(MADE).role, one(EXISTING).role) == (Role.product, Role.context)


def test_an_occurrences_own_tooling_role_wins_over_its_parts_default() -> None:
    assert one(MADE, role="tooling").role is Role.tooling


def test_an_occurrences_own_role_wins_over_its_subassemblys() -> None:
    record = {
        "occurrences": [occurrence("a", MADE, role="kit"), occurrence("b", MADE)],
        "subassemblies": [subassembly("base", "a", "b", role="tooling")],
    }
    resolved = resolve(record)
    assert (resolved["a"].role, resolved["b"].role) == (Role.kit, Role.tooling)


NESTED = {
    "occurrences": [occurrence("deep", MADE), occurrence("mid", MADE), occurrence("own", MADE)],
    "subassemblies": [
        subassembly("fixture", role="context"),
        subassembly("frame", "mid", parent="fixture"),
        subassembly("unit", "deep", parent="frame"),
        subassembly("spares", "own", parent="frame", role="kit"),
    ],
}


def test_a_nested_subassembly_with_no_role_takes_its_nearest_stated_parents() -> None:
    resolved = resolve(NESTED)
    assert {ident: resolved[ident].role for ident in ("mid", "deep", "own")} == {
        "mid": Role.context,
        "deep": Role.context,
        "own": Role.kit,
    }


def test_an_implicit_occurrence_takes_its_subassemblys_role() -> None:
    record = {"subassemblies": [{"id": "jigs", "title": "Jigs", "parts": [MADE], "role": "tooling"}]}
    assert resolve(record)[MADE].role is Role.tooling


def test_a_subassembly_on_a_cycle_gives_only_the_role_it_states() -> None:
    record = {
        "occurrences": [occurrence("a", MADE), occurrence("b", MADE)],
        "subassemblies": [
            subassembly("left", "a", parent="right", role="tooling"),
            subassembly("right", "b", parent="left"),
        ],
    }
    resolved = resolve(record)
    assert (resolved["a"].role, resolved["b"].role) == (Role.tooling, Role.product)


# --------------------------------------------------------------------------- context group (FR-042)


def test_a_context_group_stated_on_the_occurrence_is_its_group() -> None:
    assert one(MADE, role="context", context_group="neighbours").context_group is ContextGroup.neighbours


def test_a_context_group_is_inherited_from_the_nearest_subassembly_that_states_one() -> None:
    record = {
        "occurrences": [occurrence("desk", EXISTING), occurrence("wall", MADE, role="context")],
        "subassemblies": [
            subassembly("room", context_group="mounting"),
            subassembly("furniture", "desk", "wall", parent="room"),
        ],
    }
    resolved = resolve(record)
    assert (resolved["desk"].context_group, resolved["wall"].context_group) == (
        ContextGroup.mounting,
        ContextGroup.mounting,
    )


def test_an_occurrences_own_context_group_wins_over_its_subassemblys() -> None:
    record = {
        "occurrences": [occurrence("desk", EXISTING, context_group="reference")],
        "subassemblies": [subassembly("room", "desk", context_group="mounting")],
    }
    assert resolve(record)["desk"].context_group is ContextGroup.reference


def test_with_no_group_stated_an_existing_part_is_existing_and_any_other_context_part_reference() -> None:
    assert one(EXISTING).context_group is ContextGroup.existing
    assert one(MADE, role="context").context_group is ContextGroup.reference
    assert one(BOUGHT, role="context").context_group is ContextGroup.reference


def test_an_occurrence_that_isnt_context_has_no_group() -> None:
    assert one(MADE, role="tooling", context_group="mounting").context_group is None


# --------------------------------------------------------------------------- sourcing and class (FR-037)


def test_a_bought_part_with_no_class_reads_other_and_a_stated_class_is_kept() -> None:
    fastener = {BOUGHT: part(BOUGHT, "buy", purchased_class="fasteners")}
    record = {"occurrences": [occurrence("a", BOUGHT)], "subassemblies": [subassembly("base", "a")]}
    assert one(BOUGHT).purchased_class is PurchasedClass.other
    assert resolve(record, fastener)["a"].purchased_class is PurchasedClass.fasteners


def test_sourcing_is_the_parts_make_buy_and_only_a_bought_part_has_a_class() -> None:
    found = [(one(pn).sourcing, one(pn).purchased_class) for pn in (MADE, BOUGHT, EXISTING)]
    assert found == [(MakeBuy.make, None), (MakeBuy.buy, PurchasedClass.other), (MakeBuy.existing, None)]


def test_a_pn_with_no_part_record_is_product_with_no_sourcing_and_no_category() -> None:
    found = resolve({"subassemblies": [{"id": "base", "title": "Base", "parts": [MADE]}]}, {})[MADE]
    assert (found.role, found.sourcing, found.purchased_class, found.category) == (
        Role.product,
        None,
        None,
        None,
    )


# --------------------------------------------------------------------------- filter category (FR-051, R5)


@pytest.mark.parametrize(
    ("pn", "fields", "category"),
    [
        pytest.param(MADE, {}, FilterCategory.made_parts, id="product-make"),
        pytest.param(BOUGHT, {}, FilterCategory.bought_components, id="product-buy"),
        pytest.param(MADE, {"role": "kit"}, FilterCategory.kit_items, id="kit"),
        pytest.param(BOUGHT, {"role": "tooling"}, FilterCategory.tooling, id="tooling"),
        pytest.param(EXISTING, {}, FilterCategory.existing_and_external, id="context-existing"),
        pytest.param(MADE, {"role": "context"}, FilterCategory.existing_and_external, id="context-reference"),
        pytest.param(
            MADE,
            {"role": "context", "context_group": "mounting"},
            FilterCategory.mounting,
            id="context-mounting",
        ),
        pytest.param(
            MADE,
            {"role": "context", "context_group": "neighbours"},
            FilterCategory.neighbours,
            id="context-neighbours",
        ),
    ],
)
def test_each_category_row_maps_to_its_one_category(
    pn: str, fields: dict[str, object], category: FilterCategory
) -> None:
    assert one(pn, **fields).category is category


def test_an_existing_part_resolved_to_product_maps_to_no_category() -> None:
    assert one(EXISTING, role="product").category is None


def test_a_pn_with_no_part_record_resolved_to_product_maps_to_no_category() -> None:
    record = {"occurrences": [occurrence("a", FILLER)], "subassemblies": [subassembly("base", "a")]}
    assert resolve(record)["a"].category is None


def test_an_existing_part_resolved_normally_is_existing_and_external() -> None:
    found = one(EXISTING)
    assert (found.role, found.context_group, found.category) == (
        Role.context,
        ContextGroup.existing,
        FilterCategory.existing_and_external,
    )


@pytest.mark.parametrize(
    ("fields", "category"),
    [
        pytest.param({"role": "kit"}, FilterCategory.kit_items, id="kit"),
        pytest.param({"role": "tooling"}, FilterCategory.tooling, id="tooling"),
        pytest.param({"role": "context"}, FilterCategory.existing_and_external, id="context-reference"),
        pytest.param(
            {"role": "context", "context_group": "mounting"}, FilterCategory.mounting, id="mounting"
        ),
    ],
)
def test_a_pn_with_no_part_record_and_a_non_product_role_takes_its_r5_row(
    fields: dict[str, object], category: FilterCategory
) -> None:
    record = {"occurrences": [occurrence("a", FILLER, **fields)], "subassemblies": [subassembly("base", "a")]}
    assert resolve(record)["a"].category is category


# --------------------------------------------------------------------------- stowed kit (FR-010, research R18)


def test_a_kit_occurrence_no_joint_names_is_stowed_and_one_a_joint_mounts_is_not() -> None:
    record = {
        "occurrences": [
            occurrence("body", MADE),
            occurrence("spare", BOUGHT, role="kit"),
            occurrence("key", BOUGHT, role="kit"),
        ],
        "subassemblies": [subassembly("base", "body", "spare", "key")],
        "joints": [joint("J-001", "@body", "@key")],
    }
    resolved = resolve(record)
    assert {ident: found.stowed for ident, found in resolved.items()} == {
        "body": False,
        "spare": True,
        "key": False,
    }


def test_a_kit_occurrence_named_as_a_joints_parent_end_is_not_stowed() -> None:
    record = {
        "occurrences": [occurrence("body", MADE), occurrence("key", BOUGHT, role="kit")],
        "subassemblies": [subassembly("base", "body", "key")],
        "joints": [joint("J-001", "@key", "@body")],
    }
    assert not resolve(record)["key"].stowed


def test_a_kit_pn_placed_once_and_named_bare_by_a_joint_is_not_stowed() -> None:
    record = {
        "subassemblies": [{"id": "base", "title": "Base", "parts": [MADE, TOOL], "role": "kit"}],
        "joints": [joint("J-001", MADE, TOOL)],
    }
    assert not any(found.stowed for found in resolve(record).values())


def test_a_bare_pn_placed_twice_names_no_occurrence_so_both_kit_copies_stay_stowed() -> None:
    record = {
        "occurrences": [
            occurrence("body", MADE),
            occurrence("first", BOUGHT, role="kit"),
            occurrence("second", BOUGHT, role="kit"),
        ],
        "subassemblies": [subassembly("base", "body", "first", "second")],
        "joints": [joint("J-001", "@body", BOUGHT)],
    }
    resolved = resolve(record)
    assert (resolved["first"].stowed, resolved["second"].stowed) == (True, True)


def test_no_product_context_or_tooling_occurrence_is_stowed() -> None:
    record = {
        "occurrences": [
            occurrence("body", MADE),
            occurrence("desk", EXISTING),
            occurrence("jig", MADE, role="tooling"),
        ],
        "subassemblies": [subassembly("base", "body", "desk", "jig")],
    }
    assert not any(found.stowed for found in resolve(record).values())


# --------------------------------------------------------------------------- identity (FR-052, SC-009)

SYNTHETIC = {
    "occurrences": [
        occurrence("left", BOUGHT),
        occurrence("right", BOUGHT),
        occurrence("desk", EXISTING),
        occurrence("jig", TOOL, role="tooling"),
    ],
    "subassemblies": [
        {"id": "base", "title": "Base", "parts": [MADE], "occurrences": ["@left", "@right"]},
        subassembly("bench", "desk", "jig", parent="base"),
    ],
}


def test_an_explicit_occurrence_is_pn_at_its_id_and_an_implicit_one_its_pn() -> None:
    assert {ident: found.identity for ident, found in resolve(SYNTHETIC).items()} == {
        MADE: MADE,
        "left": f"{BOUGHT}@left",
        "right": f"{BOUGHT}@right",
        "desk": f"{EXISTING}@desk",
        "jig": f"{TOOL}@jig",
    }


def test_two_resolutions_of_an_unchanged_record_are_equal() -> None:
    first, second = resolve(SYNTHETIC), resolve(SYNTHETIC)
    assert first == second
    assert all(found.category is not None for found in first.values())


def test_a_record_past_the_size_budget_is_refused() -> None:
    deep = [subassembly(f"s{index}", parent=f"s{index - 1}") for index in range(1, 40)]
    assembly = Assembly.model_validate({"joints": [], "subassemblies": [subassembly("s0"), *deep]})
    placed, _ = inventory(assembly, PARTS)
    with pytest.raises(AssemblyTooLargeError):
        resolve_occurrences(assembly, PARTS, placed)
