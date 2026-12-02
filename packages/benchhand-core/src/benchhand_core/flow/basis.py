# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""The named basis items of a brief or an approach, each with its sha256 (spec 001, FR-068 and FR-069).

A commitment records the sha256 of each named item of its basis, as ADR-0019 binds approved items. This module
gives those items for the brief and the approach, from the record a version was built from, as
`record/product`'s `basis_item` holds them:

- the brief: `requirement:<REQ id>`, the requirement without its verification plan, and
  `verification:<REQ id>`, that plan, for each requirement;
- the approach: `variant:chosen`, the chosen candidate and the selection's decision, as the version's own
  concept selection records them, never the latest variant decision; `scores:<candidate id>`, each candidate's
  preference scores; and `interface:<IF id>`, each interface.

Each item's sha256 is that of its RFC 8785 canonical JSON (`middleware.digest.canonical_sha256`): the value as
its file states it, so key order and formatting are no change. An absent value, such as a selection with no
recommendation, hashes as JSON null, so a value added later is a change.

The items of a freeze or an issue are the sealed files of its version and of the evidence it judged, by
project-relative path. Those are the sealed-version reader's, so this module doesn't give them.

The module reads no file: its caller gives the version's record.
"""

from __future__ import annotations

from typing import Any

from benchhand_contracts.models.record.product_schema import BasisItem

from benchhand_core.middleware.digest import canonical_sha256
from benchhand_core.record.model import Record, as_json

__all__ = ["approach_items", "brief_items"]


def _item(name: str, value: Any) -> BasisItem:
    return BasisItem(item=name, sha256=canonical_sha256(value))


def brief_items(record: Record) -> tuple[BasisItem, ...]:
    """The brief's basis items in `record`, a requirement and then its verification plan, in the record's order."""
    items: list[BasisItem] = []
    for requirement in as_json(record.requirements).get("requirements", []):
        rest = {key: value for key, value in requirement.items() if key != "verification"}
        items.append(_item(f"requirement:{requirement['id']}", rest))
        items.append(_item(f"verification:{requirement['id']}", requirement.get("verification")))
    return tuple(items)


def approach_items(record: Record) -> tuple[BasisItem, ...]:
    """The approach's basis items in `record`: `variant:chosen`, then each candidate's scores and each interface,
    in the record's order."""
    selection_model = record.manufacturing.get("selection")
    selection = as_json(selection_model) if selection_model is not None else {}
    chosen = {
        "candidate": (selection.get("recommendation") or {}).get("primary"),
        "decision": (selection.get("assessment") or {}).get("decision"),
    }
    items = [_item("variant:chosen", chosen)]
    for candidate in selection.get("candidates", []):
        items.append(_item(f"scores:{candidate['id']}", candidate.get("preference_scores")))
    for interface in as_json(record.interfaces).get("interfaces", []):
        items.append(_item(f"interface:{interface['id']}", interface))
    return tuple(items)
