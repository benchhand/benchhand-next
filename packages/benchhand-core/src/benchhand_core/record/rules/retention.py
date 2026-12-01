# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""Axial retainers (FR-021): from the parts stage on, every press or locating fit in interfaces.yaml declares
what keeps it from walking along its axis. A running fit is a motion fit and needs none. A decision a retainer
cites is checked with every other decision reference, in rules/decisions.py.

A finding names the interface by its id and the fit by its key; it never quotes the fit designation or another
record text (FR-040).
"""

from __future__ import annotations

from collections.abc import Iterator

from benchhand_contracts.models.record.common_schema import Stage
from benchhand_contracts.models.record.drawing_schema import AxialRetainer, Type4

from benchhand_core.record import documents
from benchhand_core.record.finding import Finding, error, info, pointer
from benchhand_core.record.model import Interfaces
from benchhand_core.record.rules.assembly import TOO_LARGE_REASON, Inventory, Occurrence
from benchhand_core.record.store import RecordRead

INTERFACES = documents.INTERFACES.path
FROM_STAGE = Stage.parts
STAGES = list(Stage)
# "Press or slip" fits, in the record's fit vocabulary; running_fit is exempt.
RETAINED_FITS = ("press_fit", "locating_fit")
# Retainer types that are a separate piece of hardware, which must be a modelled occurrence.
HARDWARE = frozenset({Type4.circlip, Type4.set_screw, Type4.nut, Type4.pin, Type4.cap})

MISSING = "interfaces.axial_retainer_missing"
SELF = "interfaces.axial_retainer_self"
PART = "interfaces.axial_retainer_part"
CHECK = "axial-retainer check"

Retained = tuple[int, str, str, AxialRetainer | None]
"""(interface index, interface id, fit key, the fit's retainer) of one press or locating fit."""


def _retained(interfaces: Interfaces) -> Iterator[Retained]:
    for index, interface in enumerate(interfaces.interfaces):
        if interface.limits is None:
            continue
        for kind in RETAINED_FITS:
            if (fit := getattr(interface.limits, kind)) is not None:
                yield index, interface.id, kind, fit.axial_retainer


def _error(code: str, message: str, subject: str, *parts: str | int) -> Finding:
    return error(code, INTERFACES, message, pointer=pointer(*parts), subject=subject)


def _unresolved(retainer: AxialRetainer, placed: Inventory) -> list[str]:
    refs = [ref.root for ref in retainer.parts or []]
    return [ref for ref in refs if not isinstance(placed.resolve(ref), Occurrence)]


def _holds_itself(kind: str, retainer: AxialRetainer) -> bool:
    """A locating fit named as its own press-fit retainer; its parts are never resolved."""
    return retainer.type is Type4.press_fit and kind != "press_fit"


def _names_parts(fit: Retained) -> bool:
    """Whether the part-resolution check would resolve this fit's retainer parts."""
    _, _, kind, retainer = fit
    return retainer is not None and bool(retainer.parts) and not _holds_itself(kind, retainer)


def _hardware(fit: Retained, placed: Inventory | None) -> Finding | None:
    """Why a retainer's hardware is not modelled, or None when it is or `placed` gives no part to resolve."""
    index, interface_id, kind, retainer = fit
    if retainer is None:
        return None
    label = f"{interface_id} {kind} axial_retainer"
    where = ("interfaces", index, "limits", kind, "axial_retainer")
    missing = _unresolved(retainer, placed) if placed is not None and not placed.too_large else []
    if missing:
        message = f"{label}: parts {', '.join(missing)} do not resolve to one modelled occurrence each"
        return _error(PART, message, interface_id, *where)
    if retainer.type in HARDWARE and not retainer.parts:
        message = f"{label}: a {retainer.type.value} needs `parts` naming the modelled hardware occurrences"
        return _error(PART, message, interface_id, *where)
    return None


def _fit(fit: Retained, placed: Inventory | None) -> Finding | None:
    index, interface_id, kind, retainer = fit
    where = ("interfaces", index, "limits", kind)
    if retainer is None:
        message = (
            f"{interface_id} {kind} has no `axial_retainer`: declare the shoulder, circlip, set screw, nut, pin, "
            "cap, capture, press fit or adhesive that keeps it from walking along its axis"
        )
        return _error(MISSING, message, interface_id, *where)
    if _holds_itself(kind, retainer):
        message = (
            f"{interface_id} {kind}: a clearance or transition fit cannot be its own press-fit retainer; "
            "name the feature or hardware that holds it"
        )
        return _error(SELF, message, interface_id, *where, "axial_retainer")
    return _hardware(fit, placed)


def _skipped(fits: list[Retained], placed: Inventory | None) -> list[Finding]:
    """One `record.check_skipped` when assembly.yaml did not read or is past its size budget, and a retainer
    names parts to resolve."""
    if (placed is not None and not placed.too_large) or not any(_names_parts(fit) for fit in fits):
        return []
    why = f"{documents.ASSEMBLY.path} doesn't read" if placed is None else TOO_LARGE_REASON
    message = f"{CHECK} skipped for retainer parts: {why}, so no part resolves"
    return [info("record.check_skipped", documents.ASSEMBLY.path, message)]


def check(read: RecordRead, placed: Inventory | None) -> list[Finding]:
    """The axial-retainer findings on interfaces.yaml from the parts stage on; `placed` is the assembly's
    inventory, or None when assembly.yaml did not read."""
    if read.interfaces is None:
        return []
    fits = list(_retained(read.interfaces))
    if read.product is None:
        if not fits:
            return []
        message = f"{CHECK} skipped: {documents.PRODUCT.path} doesn't read, so the record's stage is unknown"
        return [info("record.check_skipped", documents.PRODUCT.path, message)]
    if STAGES.index(read.product.flow.stage) < STAGES.index(FROM_STAGE):
        return []
    findings = [finding for fit in fits if (finding := _fit(fit, placed)) is not None]
    return findings + _skipped(fits, placed)
