# SPDX-FileCopyrightText: 2026 Sjors Robroek
#
# SPDX-License-Identifier: MPL-2.0

"""interfaces.yaml references to parts and occurrences: clearance pairs, fits, heat-set inserts, `@` ends."""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence

from benchhand_contracts.models.record import common_schema, drawing_schema, interfaces_schema
from benchhand_contracts.models.record.part_schema import MakeBuy

from benchhand_core.record import documents
from benchhand_core.record.finding import Finding, error, info, pointer
from benchhand_core.record.model import Interfaces, Part
from benchhand_core.record.rules.assembly import TOO_LARGE_REASON, Inventory, Occurrence

INTERFACES = documents.INTERFACES.path
FITS = ("press_fit", "running_fit", "locating_fit")
CHECK = "interface reference check"


Pair = frozenset[str]
PartRef = common_schema.Pn | common_schema.OccurrenceRef
Fit = drawing_schema.Fit1 | drawing_schema.Fit2


def _error(code: str, message: str, *parts: str | int) -> Finding:
    return error(code, INTERFACES, message, pointer=pointer(*parts))


def _pair(pair: Sequence[PartRef], placed: Inventory, *where: str | int) -> tuple[list[Finding], Pair | None]:
    """The findings on a two-reference pair, and the ids of its two occurrences when both resolve apart."""
    refs = [ref.root for ref in pair]
    findings: list[Finding] = []
    ends: list[Occurrence] = []
    for position, ref in enumerate(refs):
        found = placed.resolve(ref)
        if isinstance(found, str):
            findings.append(_error("interface.reference", found, *where, position))
        else:
            ends.append(found)
    if len(ends) == 2 and ends[0] == ends[1]:
        message = f"{refs[0]} and {refs[1]} are the same occurrence {ends[0].ref}"
        findings.append(_error("interface.pair", message, *where))
        return findings, None
    return findings, frozenset(end.id for end in ends) if len(ends) == 2 else None


def _fit(fit: Fit, placed: Inventory, *where: str | int) -> list[Finding]:
    if fit.pair is not None:
        return _pair(fit.pair, placed, *where, "pair")[0]
    findings: list[Finding] = []
    ends: list[Occurrence] = []
    for role in ("hole", "shaft"):
        endpoint: drawing_schema.FitEndpoint = getattr(fit, role)
        found = placed.endpoint(endpoint.pn, endpoint.occurrence)
        if isinstance(found, str):
            findings.append(_error("interface.reference", found, *where, role))
        else:
            ends.append(found)
    if len(ends) == 2 and ends[0] == ends[1]:
        message = f"hole and shaft are both on {ends[0].ref}"
        findings.append(_error("interface.pair", message, *where))
    return findings


def _limits(limits: interfaces_schema.Limits | None, placed: Inventory, index: int) -> list[Finding]:
    findings: list[Finding] = []
    if limits is None:
        return findings
    for kind in FITS:
        if (fit := getattr(limits, kind)) is not None:
            findings.extend(_fit(fit, placed, "interfaces", index, "limits", kind))
    for position, insert in enumerate(limits.heat_set or []):
        where = ("interfaces", index, "limits", "heat_set", position, "pair")
        findings.extend(_pair(insert.pair, placed, *where)[0])
    return findings


def _ends(interface: interfaces_schema.Interface, placed: Inventory, index: int) -> list[Finding]:
    """`from` and `to` are descriptive unless they start with @, which must name an occurrence."""
    findings: list[Finding] = []
    for end, ref in (("from", interface.from_), ("to", interface.to)):
        if ref.startswith("@") and isinstance(found := placed.resolve(ref), str):
            findings.append(_error("interface.reference", found, "interfaces", index, end))
    return findings


def _references_occurrences(interface: interfaces_schema.Interface) -> bool:
    """Whether `check` would resolve a reference of `interface` against the inventory: a pair, an `@` end, a
    fit or a heat-set insert. Descriptive `from` and `to` alone resolve nothing."""
    if interface.pair is not None or interface.from_.startswith("@") or interface.to.startswith("@"):
        return True
    limits = interface.limits
    return limits is not None and (
        any(getattr(limits, kind) is not None for kind in FITS) or bool(limits.heat_set)
    )


def check(interfaces: Interfaces, placed: Inventory) -> list[Finding]:
    """Every part and occurrence reference in interfaces.yaml resolves, and an occurrence pair has at most
    one clearance requirement. An inventory past the size budget skips the check, named once when some
    interface has a reference to resolve."""
    if placed.too_large:
        if not any(_references_occurrences(interface) for interface in interfaces.interfaces):
            return []
        message = f"{CHECK} skipped: {TOO_LARGE_REASON}, so no part resolves"
        return [info("record.check_skipped", documents.ASSEMBLY.path, message)]
    findings: list[Finding] = []
    clearances: dict[Pair, int] = {}
    for index, interface in enumerate(interfaces.interfaces):
        findings.extend(_ends(interface, placed, index))
        if interface.pair is not None:
            problems, pair = _pair(interface.pair, placed, "interfaces", index, "pair")
            findings.extend(problems)
            if pair is not None and pair in clearances:
                earlier = clearances[pair]
                message = f"{interface.id}: the pair already has a clearance at interfaces/{earlier}"
                findings.append(_error("interface.pair", message, "interfaces", index, "pair"))
            elif pair is not None:
                clearances[pair] = index
        findings.extend(_limits(interface.limits, placed, index))
    return findings


EXISTING_MISSING = "existing.interface_missing"
EXISTING_MESSAGE = "existing equipment has no interface joining it to a product part"


def _end_pn(ref: str, placed: Inventory | None) -> str | None:
    """The part number an interface end names: an `@` end through the inventory, any other as written. None
    when an `@` end resolves to nothing, so no part number is guessed."""
    if not ref.startswith("@"):
        return ref
    found = placed.resolve(ref) if placed is not None else None
    return found.pn if isinstance(found, Occurrence) else None


def existing_check(
    interfaces: Interfaces, parts: Mapping[str, Part], refused: Collection[str], placed: Inventory | None
) -> list[Finding]:
    """Each `existing` part has an interface whose `from` or `to` is a product part, which (as in #333) is any
    part that is not existing. An end that resolves to nothing, or names a part whose record was refused,
    leaves the part unjudged: interface.reference reports the first, and no guess stands in for either."""
    ends: dict[str, set[str | None]] = {
        pn: set() for pn, part in parts.items() if part.make_buy is MakeBuy.existing
    }
    for interface in interfaces.interfaces:
        named = {_end_pn(interface.from_, placed), _end_pn(interface.to, placed)}
        # an end that resolves to nothing might be any existing part, so it leaves every one of them unjudged
        for pn in ends if None in named else ends.keys() & named:
            ends[pn] |= named
    return [
        error(EXISTING_MISSING, documents.part(pn).path, EXISTING_MESSAGE, subject=pn)
        for pn, named in sorted(ends.items())
        if not any(end is None or end in refused or _is_product(end, parts) for end in named)
    ]


def _is_product(pn: str, parts: Mapping[str, Part]) -> bool:
    part = parts.get(pn)
    return part is not None and part.make_buy is not MakeBuy.existing
