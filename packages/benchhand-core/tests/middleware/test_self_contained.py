# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""``non_local_refs`` names each reachable schema that breaks self-containment by its JSON Pointer, so a caller
can say where (spec 011, FR-070; research R19)."""

from __future__ import annotations

from benchhand_core.middleware.self_contained import ROOT, non_local_refs

REMOTE = {"$ref": "https://example.com/other.schema.json"}


def test_each_offending_schema_is_named_by_its_pointer() -> None:
    schema = {
        "$id": "https://example.com/bundle.schema.json",
        "properties": {"a/b": {"$ref": "#/x-hidden"}, "fine": {"$ref": "#/$defs/Fine"}},
        "x-hidden": dict(REMOTE),
        "$defs": {"Fine": {"type": "string"}, "Bad": {"items": dict(REMOTE)}},
    }

    assert non_local_refs(schema) == ["/$defs/Bad/items", "/x-hidden"]


def test_a_document_that_is_no_schema_object_is_named_at_its_root() -> None:
    assert non_local_refs([]) == [ROOT]
    assert non_local_refs({"$id": 5}) == [ROOT]
    assert non_local_refs({"$ref": "https://example.com/x"}) == [ROOT]
