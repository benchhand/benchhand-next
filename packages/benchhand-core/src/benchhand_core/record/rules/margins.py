# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Clearance margins (FR-022): the margin above each clearance requirement's minimum. A distance at or above the
minimum but below minimum + margin is a margin warning, never a failure.

An interface's `margin_mm` overrides product.yaml `design.clearance_margin_mm`, and a product that states none gets
the contract's default, 0.1 mm. The contract rejects a malformed margin when a document is read, so validate
reports it as `record.schema` and this rule adds nothing for it (FR-026). `interfaces.margin_malformed` guards a
model the contract didn't check: that margin gets a finding and no default, and nothing raises.

A finding names the interface by its id and the margin by its field name (FR-040).
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Annotated

import pydantic
from benchhand_contracts.models.record.interfaces_schema import Interface
from benchhand_contracts.models.record.product_schema import Design

from benchhand_core.record import documents
from benchhand_core.record.finding import Finding, error, info, pointer
from benchhand_core.record.model import Interfaces, Product
from benchhand_core.record.store import RecordRead

DEFAULT_CLEARANCE_MARGIN_MM: float = Design.model_fields["clearance_margin_mm"].default
# The contract's interface id, its pattern included, to check an id on a model the contract didn't check.
INTERFACE_ID = pydantic.TypeAdapter(Annotated[str, *Interface.model_fields["id"].metadata])
MALFORMED = "interfaces.margin_malformed"
CHECK = "clearance-margin check"


@dataclass(frozen=True)
class ClearanceMargins:
    """The effective clearance margin of every clearance requirement. None is a malformed margin, which has a
    `interfaces.margin_malformed` finding and no default in its place."""

    default_mm: float | None
    by_interface: Mapping[str, float | None]
    """Each clearance interface's id to its `margin_mm`, else `default_mm`."""

    def for_interface(self, interface_id: str | None) -> float | None:
        """The margin of clearance interface `interface_id`; None names a global minimum, which has the default.
        Any other id raises KeyError."""
        if interface_id is None:
            return self.default_mm
        return self.by_interface[interface_id]


def _well_formed(value: object) -> bool:
    """A finite number of at least 0: math.isfinite raises OverflowError on an int beyond the float range."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return False
    try:
        return math.isfinite(value) and value >= 0
    except OverflowError:
        return False


def _verified_id(interface_id: object) -> str | None:
    """`interface_id` when it matches the contract's id pattern, else None."""
    try:
        return INTERFACE_ID.validate_python(interface_id, strict=True)
    except pydantic.ValidationError:
        return None


def _malformed(path: str, message: str, *parts: str | int, subject: str | None = None) -> Finding:
    return error(MALFORMED, path, message, pointer=pointer(*parts), subject=subject)


def _product_margin(product: Product | None) -> tuple[float | None, list[Finding]]:
    if product is None or product.design is None:
        return DEFAULT_CLEARANCE_MARGIN_MM, []
    value = product.design.clearance_margin_mm
    if _well_formed(value):
        return float(value), []
    message = "design.clearance_margin_mm must be a finite number of at least 0"
    return None, [_malformed(documents.PRODUCT.path, message, "design", "clearance_margin_mm")]


def clearance_margins(
    product: Product | None, interfaces: Interfaces | None
) -> tuple[ClearanceMargins, list[Finding]]:
    """The margins product.yaml `design.clearance_margin_mm` and each clearance interface's `margin_mm` give, and
    an `interfaces.margin_malformed` finding for each malformed one. `product` and `interfaces` are the read
    documents, or None when a document is absent."""
    default, findings = _product_margin(product)
    by_interface: dict[str, float | None] = {}
    for index, interface in enumerate(interfaces.interfaces if interfaces is not None else []):
        if interface.min_clearance_mm is None:
            continue
        value = interface.margin_mm
        if value is None:
            by_interface[interface.id] = default
        elif _well_formed(value):
            by_interface[interface.id] = float(value)
        else:
            where = ("interfaces", index, "margin_mm")
            subject = _verified_id(interface.id)
            message = f"{subject or f'interfaces/{index}'} margin_mm must be a finite number of at least 0"
            findings.append(_malformed(documents.INTERFACES.path, message, *where, subject=subject))
            by_interface[interface.id] = None
    return ClearanceMargins(default, MappingProxyType(by_interface)), findings


def check(read: RecordRead) -> list[Finding]:
    """The clearance-margin findings at any stage. With product.yaml unread, a clearance interface without its
    own `margin_mm` has no margin to resolve: one `record.check_skipped` names that."""
    if read.product is None:
        interfaces = read.interfaces.interfaces if read.interfaces is not None else []
        if not any(item.min_clearance_mm is not None and item.margin_mm is None for item in interfaces):
            return []
        message = (
            f"{CHECK} skipped for interfaces without margin_mm: {documents.PRODUCT.path} doesn't read, "
            "so the product margin is unknown"
        )
        return [info("record.check_skipped", documents.PRODUCT.path, message)]
    return clearance_margins(read.product, read.interfaces)[1]
