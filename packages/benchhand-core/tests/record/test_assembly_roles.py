# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The occurrence resolver (spec 006 FR-002, FR-010, FR-037, FR-042, FR-051, FR-052's resolver half): each
occurrence's role, context group, sourcing, purchased-part class, filter category, stowed flag and identity.
Quickstart scenario 2's resolution cases, research R4's nesting and R5's category table."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import pytest
from benchhand_contracts.models.record.assembly_schema import ContextGroup, Role
from benchhand_contracts.models.record.part_schema import MakeBuy, PurchasedClass
from benchhand_core.record.model import Assembly, Part
from benchhand_core.record.rules import nesting
from benchhand_core.record.rules.assembly import AssemblyTooLargeError, ComposedPlacement, inventory
from benchhand_core.record.rules.nesting import CYCLE
from benchhand_core.record.rules.roles import (
    FINAL_ASSEMBLY_LABEL,
    KIT_GROUP,
    MADE_GROUP,
    PRODUCT_GROUP,
    PURCHASED_GROUP,
    TOOLING_GROUP,
    FilterCategory,
    ResolvedOccurrence,
    TreeNode,
    TreePath,
    product_tree_groups,
    resolve_occurrences,
)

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


# --------------------------------------------------------------------------- tree paths (FR-013, FR-036 to FR-042)

INSERT, BOLT = "LMP-0005", "LMP-0006"
CLASSED = PARTS | {
    INSERT: part(INSERT, "buy", purchased_class="inserts"),
    BOLT: part(BOLT, "buy", purchased_class="fasteners"),
}


def trees(
    record: dict[str, Any], parts: dict[str, Part] = CLASSED
) -> tuple[dict[str, ResolvedOccurrence], tuple[TreePath, ...]]:
    """Each occurrence resolved, and the product tree's group paths."""
    assembly = Assembly.model_validate({"joints": [], **record})
    placed, _ = inventory(assembly, parts)
    resolved = resolve_occurrences(assembly, parts, placed)
    return resolved, product_tree_groups(assembly, placed, resolved)


def keys(path: TreePath | None) -> tuple[str, ...] | None:
    return None if path is None else tuple(node.key for node in path)


def test_tree_path_a_bought_part_with_no_class_is_under_purchased_other() -> None:
    found = one(BOUGHT)
    assert keys(found.product_path) == ("base", "[Purchased]", "[Other]")
    assert keys(found.scene_path) == ("[Product]", "base", "[Purchased]", "[Other]")


def test_tree_path_a_made_part_is_under_its_subassembly_then_made() -> None:
    assert keys(one(MADE).product_path) == ("base", "[Made]")


def test_tree_path_a_subassembly_with_no_bought_part_still_holds_made_then_purchased() -> None:
    record = {"occurrences": [occurrence("a", MADE)], "subassemblies": [subassembly("base", "a")]}
    _, groups = trees(record)
    assert [keys(path) for path in groups] == [("base",), ("base", "[Made]"), ("base", "[Purchased]")]


def test_tree_path_a_purchased_subgroup_with_no_part_has_no_node_and_the_rest_keep_fr_037s_order() -> None:
    record = {
        "occurrences": [occurrence("other", BOUGHT), occurrence("bolt", BOLT), occurrence("insert", INSERT)],
        "subassemblies": [subassembly("base", "other", "bolt", "insert")],
    }
    _, groups = trees(record)
    assert [keys(path) for path in groups] == [
        ("base",),
        ("base", "[Made]"),
        ("base", "[Purchased]"),
        ("base", "[Purchased]", "[Fasteners]"),
        ("base", "[Purchased]", "[Inserts]"),
        ("base", "[Purchased]", "[Other]"),
    ]


def test_tree_path_a_subgroups_label_is_its_bracketed_fr_037_name() -> None:
    bearing = {BOUGHT: part(BOUGHT, "buy", purchased_class="bearings_and_shafts")}
    record = {"occurrences": [occurrence("a", BOUGHT)], "subassemblies": [subassembly("base", "a")]}
    found, _ = trees(record, bearing)
    assert found["a"].product_path is not None
    assert found["a"].product_path[-1] == TreeNode("[Bearings and shafts]", "[Bearings and shafts]")


def test_tree_path_two_subassemblies_with_one_title_and_one_titled_made_stay_distinct_nodes() -> None:
    record = {
        "occurrences": [occurrence("a", MADE), occurrence("b", MADE), occurrence("c", MADE)],
        "subassemblies": [
            subassembly("left", "a", title="Arm"),
            subassembly("right", "b", title="Arm"),
            subassembly("odd", "c", title="[Made]"),
        ],
    }
    found, groups = trees(record)
    assert [found[ident].product_path for ident in ("a", "b", "c")] == [
        (TreeNode("left", "Arm"), MADE_GROUP),
        (TreeNode("right", "Arm"), MADE_GROUP),
        (TreeNode("odd", "[Made]"), MADE_GROUP),
    ]
    assert len(set(groups)) == len(groups) == 9


def final_assembly_record(*, marked: bool) -> dict[str, Any]:
    """`final` nests in `base`, holds the ring that joins them and has the child `arm`; each places its members."""
    marker: dict[str, object] = {"final_assembly": True} if marked else {}
    return {
        "occurrences": [
            occurrence("plate", MADE, placement={"translation_mm": [0, 0, 5]}),
            occurrence("ring", BOUGHT),
            occurrence("link", MADE, placement={"translation_mm": [1, 0, 0]}),
        ],
        "subassemblies": [
            subassembly("base", "plate", title="Base"),
            subassembly(
                "final",
                "ring",
                title="Joining",
                parent="base",
                placement={"translation_mm": [0, 0, 100]},
                **marker,
            ),
            subassembly("arm", "link", title="Arm", parent="final", placement={"translation_mm": [0, 20, 0]}),
        ],
    }


def test_tree_path_a_nested_final_assembly_is_labelled_where_the_record_nests_it() -> None:
    found, groups = trees(final_assembly_record(marked=True))
    final = TreeNode("final", FINAL_ASSEMBLY_LABEL)
    assert found["ring"].product_path == (
        TreeNode("base", "Base"),
        final,
        PURCHASED_GROUP,
        TreeNode("[Other]", "[Other]"),
    )
    assert found["link"].product_path == (TreeNode("base", "Base"), final, TreeNode("arm", "Arm"), MADE_GROUP)
    assert (TreeNode("base", "Base"), final, MADE_GROUP) in groups


def test_tree_path_the_final_assembly_marker_changes_no_composed_placement() -> None:
    def placements(marked: bool) -> Mapping[str, ComposedPlacement]:
        assembly = Assembly.model_validate({"joints": [], **final_assembly_record(marked=marked)})
        placed, _ = inventory(assembly, CLASSED)
        return placed.placements

    marked = placements(True)
    assert marked == placements(False)
    assert len(marked) == 3


def test_tree_path_a_context_occurrence_has_no_product_path_and_a_scene_path_under_context_and_its_group() -> (
    None
):
    record = {
        "occurrences": [occurrence("desk", EXISTING), occurrence("wall", MADE, role="context")],
        "subassemblies": [subassembly("base", "desk"), subassembly("room", "wall", context_group="mounting")],
    }
    found, _ = trees(record)
    assert (found["desk"].product_path, keys(found["desk"].scene_path)) == (None, ("[Context]", "[Existing]"))
    assert (found["wall"].product_path, keys(found["wall"].scene_path)) == (None, ("[Context]", "[Mounting]"))


def test_tree_path_a_tooling_occurrence_has_no_product_path_and_a_scene_path_under_tooling() -> None:
    found = one(MADE, role="tooling")
    assert (found.product_path, found.scene_path) == (None, (TOOLING_GROUP,))


def test_tree_path_an_empty_kit_gives_no_kit_node() -> None:
    record = {"occurrences": [occurrence("a", MADE)], "subassemblies": [subassembly("base", "a")]}
    _, groups = trees(record)
    assert not any(KIT_GROUP in path for path in groups)


def test_tree_path_a_kit_holds_made_then_purchased_under_its_own_node_after_the_subassemblies() -> None:
    record = {
        "occurrences": [occurrence("a", MADE), occurrence("spare", BOLT, role="kit")],
        "subassemblies": [subassembly("base", "a"), subassembly("spares", "spare", parent="base")],
    }
    found, groups = trees(record)
    assert keys(found["spare"].product_path) == ("[Kit]", "[Purchased]", "[Fasteners]")
    assert keys(found["spare"].scene_path) == ("[Product]", "[Kit]", "[Purchased]", "[Fasteners]")
    assert [keys(path) for path in groups][-4:] == [
        ("[Kit]",),
        ("[Kit]", "[Made]"),
        ("[Kit]", "[Purchased]"),
        ("[Kit]", "[Purchased]", "[Fasteners]"),
    ]


def test_tree_path_a_single_printed_parts_inserts_are_under_purchased_inserts() -> None:
    """US6: one printed part with two heat-set inserts, and the insert tool that sets them."""
    record = {
        "occurrences": [
            occurrence("body", MADE),
            occurrence("insert-1", INSERT),
            occurrence("insert-2", INSERT),
            occurrence("iron", TOOL, role="tooling"),
        ],
        "subassemblies": [subassembly("part", "body", "insert-1", "insert-2", "iron")],
    }
    found, groups = trees(record)
    assert [keys(found[ident].product_path) for ident in ("body", "insert-1", "insert-2")] == [
        ("part", "[Made]"),
        ("part", "[Purchased]", "[Inserts]"),
        ("part", "[Purchased]", "[Inserts]"),
    ]
    assert keys(found["iron"].scene_path) == ("[Tooling]",)
    assert [keys(path) for path in groups][-1] == ("part", "[Purchased]", "[Inserts]")


def test_tree_path_every_ancestor_of_a_built_subassembly_is_built_and_a_tooling_one_is_not() -> None:
    record = {
        "occurrences": [occurrence("desk", EXISTING), occurrence("link", MADE), occurrence("jig", MADE)],
        "subassemblies": [
            subassembly("room", "desk"),
            subassembly("frame", parent="room", role="context"),
            subassembly("arm", "link", parent="frame", role="product"),
            subassembly("jigs", "jig", role="tooling"),
        ],
    }
    found, groups = trees(record)
    assert keys(found["link"].product_path) == ("room", "frame", "arm", "[Made]")
    built = [keys(path) for path in groups if path[-1].key not in {"[Made]", "[Purchased]"}]
    assert built == [("room",), ("room", "frame"), ("room", "frame", "arm")]
    assert all(path[:depth] in groups for path in groups for depth in range(1, len(path)))


def test_tree_path_a_product_occurrence_with_no_part_record_has_no_product_path() -> None:
    record = {"occurrences": [occurrence("a", FILLER)], "subassemblies": [subassembly("base", "a")]}
    found, _ = trees(record)
    assert (found["a"].product_path, found["a"].scene_path) == (None, (PRODUCT_GROUP,))


def test_tree_path_a_subassembly_on_a_cycle_has_no_node_and_its_occurrences_no_product_path() -> None:
    """Neither the cycle's own occurrences nor a kit occurrence below it reach the product tree, so the cycle
    gives no `[Kit]` node; validate's one cycle finding is all the record gets."""
    record = {
        "occurrences": [
            occurrence("a", MADE),
            occurrence("b", MADE),
            occurrence("c", MADE),
            occurrence("spare", BOLT, role="kit"),
        ],
        "subassemblies": [
            subassembly("base", "c"),
            subassembly("left", "a", parent="right"),
            subassembly("right", "b", parent="left"),
            subassembly("spares", "spare", parent="left"),
        ],
    }
    found, groups = trees(record)
    assert [found[ident].product_path for ident in ("a", "b", "spare")] == [None, None, None]
    assert keys(found["spare"].scene_path) == ("[Product]",)
    assert {path[0].key for path in groups} == {"base"}
    assembly = Assembly.model_validate({"joints": [], **record})
    placed, _ = inventory(assembly, CLASSED)
    assert [finding.code for finding in nesting.check(assembly, placed)] == [CYCLE]


def test_tree_path_keys_and_paths_are_stable_when_the_record_is_reordered() -> None:
    record = final_assembly_record(marked=True)
    record["occurrences"] += [occurrence("spare", INSERT, role="kit"), occurrence("desk", EXISTING)]
    record["subassemblies"][0]["occurrences"] += ["@desk", "@spare"]
    reordered = {
        "occurrences": record["occurrences"][::-1],
        "subassemblies": [
            {**item, "occurrences": item["occurrences"][::-1]} for item in record["subassemblies"][::-1]
        ],
    }
    first, first_groups = trees(record)
    second, second_groups = trees(reordered)
    assert first == second
    assert set(first_groups) == set(second_groups)
    # base, final and arm each hold [Made] and [Purchased]; final adds [Other], the kit [Inserts].
    assert len(first_groups) == len(second_groups) == 14
